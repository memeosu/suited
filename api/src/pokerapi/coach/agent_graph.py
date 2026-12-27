"""The coach's tool loop as a LangGraph state machine, with one revision step the plain loop lacks.

A prototype beside ``agent.run_coach``: same arguments, same ``CoachResult``, picked with
``COACH_ENGINE=graph``. The graph is::

    agent ──tool calls──▶ tools ──▶ agent
      │  └──empty reply──▶ agent (once)
      └──final text──▶ check ──grounded──▶ END
                         └──unverified %──▶ revise ──▶ agent   (at most ``max_revisions``)

``check`` runs the same percentage guard the plain loop runs at the end. When the draft states a
percentage no tool, summary or question supports, ``revise`` sends the draft back with the
numbers named and asks for a rewrite that gets them from the tools or drops them. A revision is a
model call, so it counts against ``max_rounds`` and the deadline like any other.

With ``on_event`` the answer is streamed as in the plain loop. The draft is streamed before
``check`` has seen it, so ``revise`` takes it back with a ``reset`` and the rewrite is streamed in
its place.

The graph is compiled once. What changes per question (client, toolbox, limits) travels in the
run's ``context``, so nodes stay plain functions and the state holds only data.

LangGraph is an optional dependency (``pip install -e '.[graph]'``); importing this module
without it raises ImportError, and the route falls back to the plain loop.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from .agent import (
    DEFAULT_MODEL,
    REFUSAL_MESSAGE,
    WRAP_UP_RESERVE_SECONDS,
    AnswerStream,
    CoachResult,
    ToolCall,
    build_messages,
    finish_result,
    run_tool_calls,
    wrap_up,
)
from .citations import resolve_citations
from .context import HandContext
from .grounding import check_numbers
from .llm import ChatClient, ChatResponse
from .tools import DEFAULT_TOP_K, Toolbox, tool_specs

if TYPE_CHECKING:
    from ..rag.search import Reranker, Retriever

DEFAULT_MAX_REVISIONS = 1

REVISE_PROMPT = (
    "Your answer states {numbers}, and no tool result, the hand summary or the question gives "
    "{that}. Call a tool for any number you need, or leave the number out. Then write the whole "
    "answer again, following the same rules."
)


@dataclass
class Deps:
    """What the nodes need for one question that is not state: fixed for the whole run."""

    client: ChatClient
    toolbox: Toolbox
    tools: list[dict[str, Any]]
    grounding: list[Any]  # the hand summary, the question and the earlier turns
    model: str
    max_rounds: int
    max_tokens: int
    thinking: bool
    effort: str
    deadline: float | None
    clock: Callable[[], float]
    max_revisions: int
    stream: AnswerStream


class State(TypedDict):
    messages: list[dict[str, Any]]
    last: ChatResponse | None  # the most recent model reply
    text: str
    finish: str
    refused: bool
    retrying: bool  # the last round was empty and the next is its single retry
    rounds: int
    input_tokens: int
    output_tokens: int
    cache_hit_tokens: int
    reasoning: list[str]
    calls: list[ToolCall]
    revisions: int
    draft: str  # the answer before the latest revision, kept in case the rewrite comes back empty
    next: str  # where ``agent`` goes next: "tools", "agent", "check" or END


# ---------------------------------------------------------------- nodes


def agent_node(state: State, runtime: Runtime[Deps]) -> dict[str, Any]:
    """One model call, and where to go next, written to ``next`` for ``route_after_agent``."""
    d = runtime.context
    if state["rounds"] >= d.max_rounds:
        # Out of model calls while the model still wanted one: the wrap-up answers from what exists.
        return {"finish": "max_rounds", "next": END}
    timeout: float | None = None
    if d.deadline is not None:
        remaining = d.deadline - d.clock()
        if remaining <= 1 or (state["calls"] and remaining < WRAP_UP_RESERVE_SECONDS):
            return {"finish": "deadline", "next": END}  # the text so far, or the wrap-up
        timeout = min(60.0, remaining)
    response = d.client.complete(
        model=d.model,
        messages=list(state["messages"]),
        tools=d.tools,
        max_tokens=d.max_tokens,
        thinking=d.thinking,
        effort=d.effort if d.thinking else None,
        timeout=timeout,
        **d.stream.options,
    )
    update: dict[str, Any] = {
        "last": response,
        "rounds": state["rounds"] + 1,
        "input_tokens": state["input_tokens"] + response.input_tokens,
        "output_tokens": state["output_tokens"] + response.output_tokens,
        "cache_hit_tokens": state["cache_hit_tokens"] + response.cache_hit_tokens,
        "reasoning": state["reasoning"] + ([response.reasoning] if response.reasoning else []),
        "text": response.text,
        "finish": response.finish_reason,
        "retrying": False,
    }
    length = response.finish_reason == "length"
    if response.finish_reason == "content_filter":
        update.update(refused=True, text=REFUSAL_MESSAGE, next=END)
        return update
    if response.tool_calls or not response.text.strip():
        d.stream.reset()  # text that came with tool calls, or blank text, is not the answer
    if not response.tool_calls and not response.text.strip() and not length:
        # An empty reply is asked again once. A reply cut off at the length limit is not: the
        # same request would be cut off the same way.
        if state["retrying"]:
            update["next"] = END
        else:
            update.update(retrying=True, next="agent")
    elif response.tool_calls and not length:
        update["next"] = "tools"
    else:
        update["next"] = "check"
    return update


def route_after_agent(state: State) -> Literal["tools", "agent", "check", "__end__"]:
    return state["next"]


def tools_node(state: State, runtime: Runtime[Deps]) -> dict[str, Any]:
    last = state["last"]
    assert last is not None
    runtime.context.stream.tools(last.tool_calls)
    # The assistant turn goes back exactly as the model produced it, reasoning included.
    new_calls, tool_messages = run_tool_calls(runtime.context.toolbox, last.tool_calls)
    return {
        "messages": [*state["messages"], last.assistant_message, *tool_messages],
        "calls": [*state["calls"], *new_calls],
    }


def _unverified(state: State, d: Deps) -> list[str]:
    text, _, _ = resolve_citations(state["text"], d.toolbox.sources)
    return check_numbers(text, [*d.grounding, *(c.output for c in state["calls"])])


def route_after_check(state: State, runtime: Runtime[Deps]) -> Literal["revise", "__end__"]:
    d = runtime.context
    if state["finish"] == "length":
        return END  # a cut-off answer would be cut off again
    if state["revisions"] >= d.max_revisions or state["rounds"] >= d.max_rounds:
        return END
    if d.deadline is not None and d.deadline - d.clock() <= 1:
        return END
    return "revise" if _unverified(state, d) else END


def check_node(state: State) -> dict[str, Any]:
    return {}  # the decision is in ``route_after_check``; this node is where the graph branches


def revise_node(state: State, runtime: Runtime[Deps]) -> dict[str, Any]:
    d = runtime.context
    last = state["last"]
    assert last is not None
    d.stream.reset()  # the draft is about to be rewritten
    numbers = _unverified(state, d)
    listed = ", ".join(numbers)
    prompt = REVISE_PROMPT.format(numbers=listed, that="it" if len(numbers) == 1 else "them")
    return {
        "messages": [
            *state["messages"],
            last.assistant_message,
            {"role": "user", "content": prompt},
        ],
        "revisions": state["revisions"] + 1,
        "draft": state["text"],
    }


def build_graph():
    graph = StateGraph(State, context_schema=Deps)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("check", check_node)
    graph.add_node("revise", revise_node)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_agent)
    graph.add_edge("tools", "agent")
    graph.add_conditional_edges("check", route_after_check)
    graph.add_edge("revise", "agent")
    return graph.compile()


COACH_GRAPH = build_graph()


# ---------------------------------------------------------------- entry point


def run_coach_graph(
    client: ChatClient,
    *,
    ctx: HandContext,
    question: str,
    history: Sequence[dict[str, Any]] = (),
    model: str = DEFAULT_MODEL,
    max_rounds: int = 6,
    max_tokens: int = 4000,
    thinking: bool = True,
    effort: str = "high",
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    retriever: Retriever | None = None,
    top_k: int = DEFAULT_TOP_K,
    reranker: Reranker | None = None,
    max_revisions: int = DEFAULT_MAX_REVISIONS,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> CoachResult:
    """``run_coach`` as a graph, with up to ``max_revisions`` rewrites of an ungrounded answer.

    ``on_event`` hears the same events as in ``run_coach``, plus a ``reset`` before a rewrite.
    """
    if max_rounds < 1:
        raise ValueError("max_rounds must be at least 1")
    stream = AnswerStream(on_event)
    toolbox = Toolbox(ctx, retriever=retriever, top_k=top_k, reranker=reranker)
    summary, messages = build_messages(ctx, question, history, with_docs=retriever is not None)
    deps = Deps(
        client=client,
        toolbox=toolbox,
        tools=tool_specs(
            with_docs=retriever is not None, with_opponent=ctx.computer_style is not None
        ),
        grounding=[summary, question, *(turn["content"] for turn in history)],
        model=model,
        max_rounds=max_rounds,
        max_tokens=max_tokens,
        thinking=thinking,
        effort=effort,
        deadline=deadline,
        clock=clock,
        max_revisions=max_revisions,
        stream=stream,
    )
    start: State = {
        "messages": messages,
        "last": None,
        "text": "",
        "finish": "",
        "refused": False,
        "retrying": False,
        "rounds": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_hit_tokens": 0,
        "reasoning": [],
        "calls": [],
        "revisions": 0,
        "draft": "",
        "next": "",
    }
    # Each round is at most three steps (agent, then tools, or check and revise), plus slack.
    end: State = COACH_GRAPH.invoke(
        start, context=deps, config={"recursion_limit": 3 * max_rounds + 10}
    )
    text, finish, refused = end["text"], end["finish"], end["refused"]
    if end["revisions"] and not text.strip() and end["draft"].strip():
        text = end["draft"]  # the rewrite came back empty: keep the draft rather than nothing
    rounds = end["rounds"]
    tokens = [end["input_tokens"], end["output_tokens"], end["cache_hit_tokens"]]
    if not refused and not text.strip() and rounds:
        wrapped = wrap_up(
            client,
            ctx=ctx,
            question=question,
            history=history,
            calls=end["calls"],
            with_docs=retriever is not None,
            model=model,
            deadline=deadline,
            clock=clock,
            stream=stream.options,
        )
        if wrapped is not None:
            rounds += 1
            tokens[0] += wrapped.input_tokens
            tokens[1] += wrapped.output_tokens
            tokens[2] += wrapped.cache_hit_tokens
            if wrapped.finish_reason == "content_filter":
                refused, text, finish = True, REFUSAL_MESSAGE, "content_filter"
            elif wrapped.text.strip():
                text, finish = wrapped.text, "wrap_up"
    return finish_result(
        text,
        finish=finish,
        refused=refused,
        calls=end["calls"],
        toolbox=toolbox,
        checks_citations=retriever is not None,
        grounding_sources=deps.grounding,
        model=model,
        input_tokens=tokens[0],
        output_tokens=tokens[1],
        cache_hit_tokens=tokens[2],
        rounds=rounds,
        reasoning=end["reasoning"],
    )
