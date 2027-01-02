"""A provider-neutral chat model: one ``complete`` call in, one ``ChatResponse`` out.

The coach talks to any OpenAI-compatible chat completions API. The default is DeepSeek. The
rest of the coach only sees these dataclasses, so tests can use a scripted client and the
evals can reuse the same adapter.

Thinking mode is on by default for the DeepSeek models. Their replies then carry a
``reasoning_content`` field, and the API rejects a request with tools unless every earlier
assistant message is sent back with that field. So it is kept in ``assistant_message``. It is
never shown to the user and never checked for numbers.

Open-weight models (gpt-oss, Llama, Qwen) served by Ollama, vLLM or the Hugging Face router use
the ``"open"`` dialect: plain OpenAI request options, ``reasoning_effort`` (``none`` turns it off),
and their reasoning (``reasoning`` or ``reasoning_content``) recorded but not sent back, since
those servers do not need it and some reject unknown message fields.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Literal, Protocol

import openai

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
HF_ROUTER_BASE_URL = "https://router.huggingface.co/v1"
OLLAMA_BASE_URL = "http://localhost:11434/v1"

Dialect = Literal["deepseek", "gemini", "open"]
DIALECTS: tuple[str, ...] = ("deepseek", "gemini", "open")

# Open-model servers take low, medium or high. The coach's "max" is the highest they have.
_OPEN_EFFORT = {"low": "low", "medium": "medium", "high": "high", "max": "high"}


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict | None  # None when the model's arguments are not a JSON object
    raw_arguments: str


@dataclass
class ChatResponse:
    text: str  # assistant text, "" if none
    tool_calls: list[ToolCallRequest]
    finish_reason: str  # "stop" | "tool_calls" | "length" | "content_filter" | other
    # The message to append to the history, in OpenAI format. It carries reasoning_content
    # when the model returned one, because the API needs it back on later requests.
    assistant_message: dict[str, Any]
    input_tokens: int
    output_tokens: int
    model: str
    cache_hit_tokens: int = 0
    reasoning: str = ""  # for recording only: never shown to the user, never grounded


class ChatClient(Protocol):
    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        response_format: dict[str, Any] | None = None,
        thinking: bool = True,
        effort: str | None = None,
        timeout: float | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> ChatResponse: ...


def parse_arguments(raw: str) -> dict | None:
    """The tool arguments as a dict. Empty means none; anything that is not an object is None."""
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _extra(obj: Any, name: str) -> Any:
    """An attribute the SDK keeps as an extra field (DeepSeek adds some), or None."""
    value = getattr(obj, name, None)
    if value is None:
        value = (getattr(obj, "model_extra", None) or {}).get(name)
    return value


def _count(usage: Any, name: str) -> int:
    return int(_extra(usage, name) or 0) if usage is not None else 0


def _cache_hits(usage: Any) -> int:
    """Cached input tokens: DeepSeek's own field, or the OpenAI-standard
    ``prompt_tokens_details.cached_tokens`` that vLLM and others report."""
    hits = _count(usage, "prompt_cache_hit_tokens")
    if hits or usage is None:
        return hits
    details = _extra(usage, "prompt_tokens_details")
    if details is None:
        return 0
    if isinstance(details, dict):
        return int(details.get("cached_tokens") or 0)
    return int(getattr(details, "cached_tokens", 0) or 0)


def _gemini_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tool specs as Gemini takes them. A tool with no parameters goes without the key, since
    Gemini has rejected an empty parameter object. The caller's list and specs are not changed."""
    specs = []
    for spec in tools:
        function = spec.get("function", {})
        if "parameters" in function and not function["parameters"].get("properties"):
            function = {k: v for k, v in function.items() if k != "parameters"}
            spec = {**spec, "function": function}
        specs.append(spec)
    return specs


def parse_response(resp: Any, requested_model: str, *, echo_reasoning: bool = True) -> ChatResponse:
    """Convert an OpenAI-style chat completion into a ``ChatResponse``.

    ``echo_reasoning`` puts the model's reasoning in ``assistant_message`` so it goes back on
    later requests (DeepSeek requires that). Off, it is only recorded.
    """
    if not resp.choices:
        # An empty reply ends the turn with no text rather than failing the request.
        return ChatResponse(
            text="",
            tool_calls=[],
            finish_reason="stop",
            assistant_message={"role": "assistant", "content": ""},
            input_tokens=_count(getattr(resp, "usage", None), "prompt_tokens"),
            output_tokens=_count(getattr(resp, "usage", None), "completion_tokens"),
            model=getattr(resp, "model", None) or requested_model,
        )
    choice = resp.choices[0]
    msg = choice.message
    text = msg.content or ""
    raw_calls = list(msg.tool_calls or [])
    calls = [
        ToolCallRequest(
            # Some servers leave the id out; a tool result needs one to point back at its call.
            id=raw.id or f"call_{index}",
            name=raw.function.name,
            arguments=parse_arguments(raw.function.arguments or ""),
            raw_arguments=raw.function.arguments or "",
        )
        for index, raw in enumerate(raw_calls)
    ]
    reasoning = _extra(msg, "reasoning_content") or _extra(msg, "reasoning") or ""

    message: dict[str, Any] = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = []
        for raw, c in zip(raw_calls, calls, strict=True):
            entry: dict[str, Any] = {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": c.raw_arguments},
            }
            # Gemini's thought signature must go back unchanged on later turns, or it refuses.
            extra = _extra(raw, "extra_content")
            if extra is not None:
                entry["extra_content"] = extra
            message["tool_calls"].append(entry)
    if reasoning and echo_reasoning:
        message["reasoning_content"] = reasoning
    message_extra = _extra(msg, "extra_content")
    if message_extra is not None:
        message["extra_content"] = message_extra

    usage = getattr(resp, "usage", None)
    return ChatResponse(
        text=text,
        tool_calls=calls,
        finish_reason=choice.finish_reason or "stop",
        assistant_message=message,
        input_tokens=_count(usage, "prompt_tokens"),
        output_tokens=_count(usage, "completion_tokens"),
        model=getattr(resp, "model", None) or requested_model,
        cache_hit_tokens=_cache_hits(usage),
        reasoning=reasoning,
    )


class OpenAICompatClient:
    """Any OpenAI-compatible chat completions API. Default: DeepSeek.

    ``dialect`` says which request options the API takes: ``"deepseek"`` (its thinking switch),
    ``"gemini"`` (Google's OpenAI-compatible endpoint, which takes ``reasoning_effort``) or
    ``"open"`` (open-weight models on Ollama, vLLM or the Hugging Face router).
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEEPSEEK_BASE_URL,
        timeout: float = 60.0,
        dialect: Dialect = "deepseek",
    ) -> None:
        if dialect not in DIALECTS:
            raise ValueError(f"dialect must be one of {', '.join(DIALECTS)}, got {dialect!r}")
        # One retry at most: every attempt is a paid call and the caller has a deadline.
        self._client = openai.OpenAI(
            api_key=api_key, base_url=base_url, timeout=timeout, max_retries=1
        )
        self._dialect = dialect

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        response_format: dict[str, Any] | None = None,
        thinking: bool = True,
        effort: str | None = None,
        timeout: float | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> ChatResponse:
        """One model call. With ``on_text`` the reply is streamed, and each piece of answer text
        is passed to it as it arrives; the returned response is the same either way."""
        gemini = self._dialect == "gemini"
        kwargs: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": max_tokens}
        if self._dialect == "open":
            # "none" turns thinking off on Ollama. Leaving it out would give the server's default,
            # and Qwen3's default is to think. gpt-oss cannot turn reasoning off.
            if not thinking:
                kwargs["reasoning_effort"] = "none"
            elif effort:
                kwargs["reasoning_effort"] = _OPEN_EFFORT.get(effort, effort)
        elif gemini:
            # Gemini has no thinking switch: "none" turns thinking off.
            if not thinking:
                kwargs["reasoning_effort"] = "none"
            elif effort:
                kwargs["reasoning_effort"] = effort
        else:
            kwargs["extra_body"] = {"thinking": {"type": "enabled" if thinking else "disabled"}}
            # Effort only applies while thinking is on; DeepSeek ignores it otherwise.
            if thinking and effort:
                kwargs["reasoning_effort"] = effort
        if tools:
            kwargs["tools"] = _gemini_tools(tools) if gemini else tools
            kwargs["tool_choice"] = "auto"
        if response_format is not None:
            kwargs["response_format"] = response_format
        # Only a per-call timeout overrides the client's own; None keeps the client default.
        if timeout is not None:
            kwargs["timeout"] = timeout
        if on_text is not None:
            kwargs["stream"] = True
            kwargs["stream_options"] = {"include_usage": True}
            return parse_response(
                _collect(self._client.chat.completions.create(**kwargs), on_text),
                model,
                echo_reasoning=self._dialect != "open",
            )
        resp = self._client.chat.completions.create(**kwargs)
        return parse_response(resp, model, echo_reasoning=self._dialect != "open")


def _collect(stream: Any, on_text: Callable[[str], None]) -> Any:
    """Join a streamed reply into the shape of a whole one, for ``parse_response``.

    Answer text is passed to ``on_text`` piece by piece. Reasoning is kept but never passed on.
    Tool calls arrive in pieces keyed by index and are joined in the order they start;
    a piece with a new id starts a new call.
    """
    text: list[str] = []
    reasoning: list[str] = []
    calls: list[dict[str, Any]] = []
    open_calls: dict[int | None, dict[str, Any]] = {}
    finish = None
    usage = None
    model = None
    message_extra = None
    for chunk in stream:
        model = getattr(chunk, "model", None) or model
        if getattr(chunk, "usage", None) is not None:
            usage = chunk.usage
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        delta = choice.delta
        if delta is not None:
            if delta.content:
                text.append(delta.content)
                on_text(delta.content)
            # DeepSeek streams reasoning_content; Ollama and vLLM stream reasoning.
            piece = _extra(delta, "reasoning_content") or _extra(delta, "reasoning")
            if piece:
                reasoning.append(piece)
            message_extra = _extra(delta, "extra_content") or message_extra
            for part in delta.tool_calls or []:
                index = getattr(part, "index", None)
                slot = open_calls.get(index)
                # A new id, or a new name after a call's arguments, starts a new call even at
                # an index already in use: some providers send each whole call at index 0.
                name = part.function.name if part.function is not None else None
                if (
                    slot is None
                    or (part.id and slot["id"] and part.id != slot["id"])
                    or (name and slot["name"] and slot["arguments"])
                ):
                    slot = {"id": "", "name": "", "arguments": "", "extra": None}
                    calls.append(slot)
                    open_calls[index] = slot
                if part.id:
                    slot["id"] = part.id
                if part.function is not None:
                    slot["name"] += part.function.name or ""
                    slot["arguments"] += part.function.arguments or ""
                slot["extra"] = _extra(part, "extra_content") or slot["extra"]
        if choice.finish_reason:
            finish = choice.finish_reason
    tool_calls = [
        SimpleNamespace(
            id=c["id"],
            function=SimpleNamespace(name=c["name"], arguments=c["arguments"]),
            extra_content=c["extra"],
        )
        for c in calls
    ]
    message = SimpleNamespace(
        content="".join(text),
        tool_calls=tool_calls or None,
        reasoning_content="".join(reasoning) or None,
        extra_content=message_extra,
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason=finish or "stop")],
        usage=usage,
        model=model,
    )
