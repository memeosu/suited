"""The coach's poker tools as an MCP server, so any MCP client can use the engine directly.

The tools are the ones the hand coach calls (``coach.tools.Toolbox``), running the same engine
code with the same limits: exact or simulated equity, range sizes, the heads-up push/fold
equilibrium, and a search of the rules and strategy library. ``review_hand`` is left out: it
needs a finished hand from a game, and an MCP client has none.

Run it over stdio (what desktop clients launch)::

    pokerapi-mcp                      # or: python -m pokerapi.mcp_server
    pokerapi-mcp --http --port 8765   # Streamable HTTP at http://127.0.0.1:8765/mcp

Needs the ``[mcp]`` extra. Nothing here calls a model or the network: every answer is computed.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .coach.tools import MAX_STACK_BB, MIN_STACK_BB, SEARCH_DOCS_SPEC, TOOL_SPECS, Toolbox

log = logging.getLogger("pokerapi.mcp")

INSTRUCTIONS = (
    "Poker study tools backed by a real engine: equity of hands and ranges, range sizes, the "
    "heads-up push/fold Nash equilibrium, and a library of rules and strategy articles. Use the "
    "tools for every number rather than estimating. For analysis and education with play money; "
    "do not use them to help with real-money gambling."
)

# Every tool only reads: it computes an answer and changes nothing.
READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)

_DESCRIPTIONS = {
    spec["function"]["name"]: spec["function"]["description"]
    for spec in [*TOOL_SPECS, SEARCH_DOCS_SPEC]
}


def _call(toolbox: Toolbox, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one coach tool. A bad input comes back to the client as a tool error it can read."""
    output, is_error = toolbox.run(name, args)
    if is_error:
        raise ToolError(output.get("error", "the tool failed"))
    return output


def build_server(retriever: Any | None = None) -> MCPServer:
    """The server, with ``search_docs`` only when a retriever is given."""
    toolbox = Toolbox(None, retriever=retriever)
    server = MCPServer(name="poker-equity-engine", instructions=INSTRUCTIONS)

    @server.tool(description=_DESCRIPTIONS["equity"], annotations=READ_ONLY)
    def equity(
        players: Annotated[
            list[str],
            Field(
                min_length=2,
                max_length=4,
                description="2 to 4 entries, each a hand such as 'AsKd' or a range such as "
                "'TT+, AKs'.",
            ),
        ],
        board: Annotated[
            str, Field(description="'' before the flop, or 3 to 5 cards such as 'Td7c2h'.")
        ] = "",
    ) -> dict[str, Any]:
        return _call(toolbox, "equity", {"players": players, "board": board})

    @server.tool(description=_DESCRIPTIONS["parse_range"], annotations=READ_ONLY)
    def parse_range(
        range: Annotated[str, Field(description="A range such as 'TT+, AKs, A5o'.")],  # noqa: A002
    ) -> dict[str, Any]:
        return _call(toolbox, "parse_range", {"range": range})

    @server.tool(description=_DESCRIPTIONS["pushfold_chart"], annotations=READ_ONLY)
    def pushfold_chart(
        stack_bb: Annotated[
            float,
            Field(
                ge=MIN_STACK_BB,
                le=MAX_STACK_BB,
                description="Effective stack in big blinds, from 1 to 50.",
            ),
        ],
        hand: Annotated[
            str, Field(description="A hand class such as 'K9o' or 'AA', or '' for the summary.")
        ] = "",
    ) -> dict[str, Any]:
        return _call(toolbox, "pushfold_chart", {"stack_bb": stack_bb, "hand": hand})

    if retriever is not None:

        @server.tool(description=_DESCRIPTIONS["search_docs"], annotations=READ_ONLY)
        def search_docs(
            query: Annotated[
                str,
                Field(
                    min_length=3,
                    max_length=200,
                    description="Words to look for, such as 'short all-in reopen betting'.",
                ),
            ],
        ) -> dict[str, Any]:
            return _call(toolbox, "search_docs", {"query": query})

    return server


def load_retriever() -> Any | None:
    """The document search over the bundled corpus, or None (with a warning) if it cannot load."""
    try:
        from .rag.search import Retriever

        return Retriever.from_bundle()
    except Exception as exc:  # the engine tools still work without the library
        log.warning("search_docs is off: %s", exc)
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The poker engine's tools as an MCP server.")
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP, not stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default 8765)")
    parser.add_argument("--no-docs", action="store_true", help="leave out search_docs")
    args = parser.parse_args(argv)
    # Logs go to stderr: over stdio, stdout carries the protocol.
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(name)s: %(message)s")
    server = build_server(None if args.no_docs else load_retriever())
    if args.http:
        server.run("streamable-http", host=args.host, port=args.port)
    else:
        server.run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
