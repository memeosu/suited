"""The four tools the coach may call. Each runs real engine code on the bound hand.

Tools return JSON-friendly dicts. Bad input never raises: it comes back as ``{"error": ...}``
with ``is_error`` set, so the model can correct itself and try again.
"""

from __future__ import annotations

import functools
import logging
from typing import TYPE_CHECKING, Any

from pokerengine.cards import CardError, parse_cards
from pokerengine.equity import equity
from pokerengine.habits import match_habits
from pokerengine.opponent import read_hand
from pokerengine.ranges import HAND_CLASSES, class_index, hand_class, parse_range, range_percent
from pokerengine.review import review_hand
from pokerengine.solver.pushfold import solve_pushfold

from ..rag.search import source_text
from .citations import Source
from .context import HandContext, describe_made_hand

if TYPE_CHECKING:
    from ..rag.rerank import LLMReranker
    from ..rag.search import Reranker, Retriever

log = logging.getLogger("pokerapi.coach")

EQUITY_ITERATIONS = 20_000
MIN_STACK_BB = 1.0
MAX_STACK_BB = 50.0
MAX_RANGE_TEXT = 500
DEFAULT_TOP_K = 4


def _function(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOL_SPECS: list[dict[str, Any]] = [
    _function(
        "review_hand",
        "Review the finished hand from the person's side: their equity at each street against "
        "any two cards and against a strong starting range, and whether each call was above, "
        "below or close to its price. Takes no arguments.",
        {},
        [],
    ),
    _function(
        "equity",
        "Equity of 2 to 4 players, each a hand or a range, on an optional board. Exact when the "
        "enumeration is small, otherwise a seeded simulation. Returns equity from 0 to 1 per "
        "player and the method used. With a board, made_hands names each single hand's made "
        "hand and draws on it, such as 'High Card, with a flush draw' (null for a range).",
        {
            "players": {
                "type": "array",
                "items": {"type": "string"},
                "description": "2 to 4 entries. Each is a hand such as 'AsKd' or a range such "
                "as 'TT+, AKs'.",
            },
            "board": {
                "type": "string",
                "description": "'' before the flop, or 3 to 5 cards such as 'Td7c2h'.",
            },
        },
        ["players", "board"],
    ),
    _function(
        "parse_range",
        "Size and contents of a range: the number of starting-hand combos, the percent of all "
        "1326 combos, and the hand classes it contains.",
        {"range": {"type": "string", "description": "A range such as 'TT+, AKs, A5o'."}},
        ["range"],
    ),
    _function(
        "pushfold_chart",
        "Heads-up push/fold Nash equilibrium at an effective stack. push_frequency is how often "
        "the small blind shoves; call_frequency is how often the big blind calls that shove. "
        "With a hand class, returns that class's frequencies. With '', returns the percent of "
        "hands pushed and called and the classes at 50% or more.",
        {
            "stack_bb": {
                "type": "number",
                "description": "Effective stack in big blinds, from 1 to 50.",
            },
            "hand": {
                "type": "string",
                "description": "A hand class such as 'K9o' or 'AA', or '' for the summary.",
            },
        },
        ["stack_bb", "hand"],
    ),
]

SEARCH_DOCS_SPEC = _function(
    "search_docs",
    "Search the library of rules, poker terms and strategy articles and the app's glossary. "
    "Returns the best matching passages, each with a ref such as S1. Use it for rules, terms and "
    "strategy ideas. It does not give numbers: use the other tools for those.",
    {
        "query": {
            "type": "string",
            "minLength": 3,
            "maxLength": 200,
            "description": "Words to look for, such as 'short all-in reopen betting'.",
        },
    },
    ["query"],
)

READ_OPPONENT_SPEC = _function(
    "read_opponent",
    "The computer's likely hand, worked out from its published rules and what it did in this "
    "hand, never from its cards: on each street, how wide its range was, its most likely hand "
    "classes and the made hands it likely held. Then each of your decisions priced against "
    "that range: your equity, the call price, and the average chips each option would have "
    "won (fold, check, call, and bets or raises at about a third, two thirds and the full pot, "
    "with the computer's reply from its rules). Use it for any question about whether a "
    "decision was right or what to do differently. Takes no arguments.",
    {},
    [],
)

MATCH_HABITS_SPEC = _function(
    "match_habits",
    "Patterns in the person's play across every finished hand of this match so far: how often "
    "they fold, call or raise in common spots, how hands ended, net chips, the biggest losses, "
    "and how many calls were below the price. Use it for questions about their game in "
    "general, habits or leaks. Takes no arguments.",
    {},
    [],
)

# The four engine tools, and the same list with search_docs for a coach that has a library.
DOC_TOOL_SPECS: list[dict[str, Any]] = [*TOOL_SPECS, SEARCH_DOCS_SPEC]
HAND_TOOL_SPECS: list[dict[str, Any]] = [READ_OPPONENT_SPEC, MATCH_HABITS_SPEC]


def tool_specs(with_docs: bool, with_opponent: bool = False) -> list[dict[str, Any]]:
    """The tools to offer the model: search_docs only when a retriever is there to answer it,
    and read_opponent and match_habits only for a hand against the computer."""
    specs = DOC_TOOL_SPECS if with_docs else TOOL_SPECS
    return [*specs, *HAND_TOOL_SPECS] if with_opponent else specs


_SCHEMAS: dict[str, dict[str, Any]] = {
    spec["function"]["name"]: spec["function"]["parameters"]
    for spec in [*DOC_TOOL_SPECS, *HAND_TOOL_SPECS]
}


class ToolInputError(ValueError):
    """The arguments do not match the tool's schema or limits."""


def _check_arguments(schema: dict[str, Any], args: dict[str, Any]) -> None:
    props = schema["properties"]
    missing = [k for k in schema["required"] if k not in args]
    if missing:
        raise ToolInputError(f"missing argument(s): {', '.join(missing)}")
    extra = sorted(set(args) - set(props))
    if extra:
        raise ToolInputError(f"unexpected argument(s): {', '.join(extra)}")
    for key, value in args.items():
        kind = props[key]["type"]
        if kind == "string":
            ok = isinstance(value, str)
            low, high = props[key].get("minLength", 0), props[key].get("maxLength")
            if ok and (len(value) < low or (high is not None and len(value) > high)):
                raise ToolInputError(f"{key} must be {low} to {high} characters")
        elif kind == "number":
            ok = isinstance(value, int | float) and not isinstance(value, bool)
        elif kind == "array":
            ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        else:  # pragma: no cover - the schemas above only use these three kinds
            ok = False
        if not ok:
            wanted = {"string": "a string", "number": "a number", "array": "a list of strings"}
            wanted = wanted[kind]
            raise ToolInputError(f"{key} must be {wanted}")


@functools.lru_cache(maxsize=32)
def _solve_pushfold(stack_bb: float) -> dict[str, Any]:
    # Cached per stack: the solve takes a moment and the answer never changes.
    return solve_pushfold(stack_bb).as_dict()


def _made_hand(entry: str, board: list[int]) -> str | None:
    """The made hand of one exact two-card hand on the board, or None for a range."""
    try:
        hole = parse_cards(entry.replace(" ", ""))
    except CardError:
        return None
    return describe_made_hand(hole, board) if len(hole) == 2 else None


class Toolbox:
    """The tools bound to one hand. Results are cached per hand where they are expensive.

    Without a hand (``ctx`` None, as in the MCP server) ``review_hand`` is not offered: the other
    tools answer general study questions and need no hand.
    """

    def __init__(
        self,
        ctx: HandContext | None,
        retriever: Retriever | None = None,
        top_k: int = DEFAULT_TOP_K,
        reranker: Reranker | LLMReranker | None = None,
    ) -> None:
        self._ctx = ctx
        self._review: dict[str, Any] | None = None
        self._retriever = retriever
        self._top_k = top_k
        self._reranker = reranker
        # Refs are numbered in the order passages are first returned, and never reused.
        self._refs: dict[str, str] = {}  # chunk_id -> ref
        self._sources: dict[str, Source] = {}  # ref -> the passage it names
        self._handlers = {
            "equity": self._equity,
            "parse_range": self._parse_range,
            "pushfold_chart": self._pushfold_chart,
        }
        self._read: dict[str, Any] | None = None
        self._habits: dict[str, Any] | None = None
        if ctx is not None:
            self._handlers["review_hand"] = self._review_hand
            if ctx.computer_style is not None:
                self._handlers["read_opponent"] = self._read_opponent
                self._handlers["match_habits"] = self._match_habits
        if retriever is not None:
            self._handlers["search_docs"] = self._search_docs

    @property
    def sources(self) -> dict[str, Source]:
        """Every passage returned so far in this run, by ref."""
        return dict(self._sources)

    def run(self, name: str, args: Any) -> tuple[dict[str, Any], bool]:
        """(output, is_error) for one tool call. Never raises."""
        if name not in self._handlers:
            return {"error": f"unknown tool {name!r}"}, True
        if not isinstance(args, dict):
            return {"error": "arguments must be a JSON object"}, True
        try:
            _check_arguments(_SCHEMAS[name], args)
            return self._handlers[name](args), False
        except ValueError as exc:  # ToolInputError, CardError and RangeError are ValueErrors
            return {"error": str(exc)}, True
        except Exception:
            log.exception("coach tool %s failed", name)
            return {"error": "the tool failed on these inputs"}, True

    def _review_hand(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self._ctx is not None
        if self._review is None:
            self._review = review_hand(self._ctx.final_view, self._ctx.decision_views)
        return self._review

    def _read_opponent(self, args: dict[str, Any]) -> dict[str, Any]:
        ctx = self._ctx
        assert ctx is not None and ctx.computer_style is not None
        if self._read is None:
            self._read = read_hand(
                ctx.final_view, ctx.decision_views, ctx.computer_moves, ctx.computer_style
            )
        return self._read

    def _match_habits(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self._ctx is not None
        if self._habits is None:
            self._habits = match_habits(self._ctx.match_hands)
        return self._habits

    def _equity(self, args: dict[str, Any]) -> dict[str, Any]:
        players = args["players"]
        if not 2 <= len(players) <= 4:
            raise ToolInputError("players needs 2 to 4 entries")
        if any(len(p) > MAX_RANGE_TEXT for p in players):
            raise ToolInputError(f"each player entry must be {MAX_RANGE_TEXT} characters or fewer")
        res = equity(
            players,
            board=args["board"],
            method="auto",
            iterations=EQUITY_ITERATIONS,
            seed=0,
        ).as_dict()
        board = parse_cards(args["board"]) if args["board"].strip() else []
        out = {
            "players": res["players"],
            "board": "".join(res["board"]),
            "equity": res["equity"],
            "win": res["win"],
            "tie": res["tie"],
            "stderr": res["stderr"],
            "method": res["method"],
            "samples": res["samples"],
        }
        if len(board) >= 3:
            out["made_hands"] = [_made_hand(p, board) for p in players]
        return out

    def _parse_range(self, args: dict[str, Any]) -> dict[str, Any]:
        text = args["range"]
        if len(text) > MAX_RANGE_TEXT:
            raise ToolInputError(f"range must be {MAX_RANGE_TEXT} characters or fewer")
        combos = parse_range(text)
        present = {hand_class(a, b) for a, b in combos}
        return {
            "combos": len(combos),
            "percent": round(range_percent(combos), 2),
            "classes": [c for c in HAND_CLASSES if c in present],
        }

    def _pushfold_chart(self, args: dict[str, Any]) -> dict[str, Any]:
        stack = float(args["stack_bb"])
        if not MIN_STACK_BB <= stack <= MAX_STACK_BB:
            raise ToolInputError(
                f"stack_bb must be from {MIN_STACK_BB:g} to {MAX_STACK_BB:g}, got {stack:g}"
            )
        solved = _solve_pushfold(stack)
        hand = args["hand"].strip()
        if hand:
            label = HAND_CLASSES[class_index(hand)]  # RangeError for anything but a class
            return {
                "stack_bb": stack,
                "hand": label,
                "push_frequency": solved["push"][label],
                "call_frequency": solved["call"][label],
            }
        return {
            "stack_bb": stack,
            "push_percent": round(solved["push_percent"], 2),
            "call_percent": round(solved["call_percent"], 2),
            "push_classes": [c for c in HAND_CLASSES if solved["push"][c] >= 0.5],
            "call_classes": [c for c in HAND_CLASSES if solved["call"][c] >= 0.5],
        }

    def _search_docs(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self._retriever is not None
        hits = self._retriever.search(
            args["query"], k=self._top_k, method="hybrid", reranker=self._reranker
        )
        results = []
        for hit in hits:
            source = self._source_for(hit.chunk)
            results.append(
                {
                    "ref": source.ref,
                    "title": source.title,
                    "section": source.section,
                    "url": source.url,
                    "text": source.text,
                }
            )
        return {"results": results}

    def _source_for(self, chunk: Any) -> Source:
        ref = self._refs.get(chunk.chunk_id)
        if ref is None:
            ref = f"S{len(self._refs) + 1}"
            self._refs[chunk.chunk_id] = ref
            assert self._retriever is not None
            self._sources[ref] = Source(
                ref=ref,
                chunk_id=chunk.chunk_id,
                title=chunk.doc_title,
                section=chunk.section,
                url=chunk.url,
                # The hit chunk and the next piece of its section: the text the model reads,
                # and the text the citation verifier and the judge check against.
                text=source_text(self._retriever, chunk.chunk_id),
            )
        return self._sources[ref]
