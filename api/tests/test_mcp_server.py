"""The MCP server, through a real MCP client connected in-process (no network, no model)."""

from __future__ import annotations

import anyio
import pytest

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402

from pokerapi.coach.tools import Toolbox  # noqa: E402
from pokerapi.mcp_server import build_server, load_retriever, main  # noqa: E402


def _session(server, script):
    """Run ``script(client)`` against ``server`` and return what it returns."""

    async def go():
        async with Client(server) as client:
            return await script(client)

    return anyio.run(go)


async def _names(client):
    return [t.name for t in (await client.list_tools()).tools]


def test_the_engine_tools_are_listed_read_only_and_review_hand_is_not():
    async def script(client):
        return (await client.list_tools()).tools

    tools = _session(build_server(), script)
    assert [t.name for t in tools] == ["equity", "parse_range", "pushfold_chart"]
    for tool in tools:
        assert tool.annotations.read_only_hint is True
        assert tool.description
    stack = next(t for t in tools if t.name == "pushfold_chart").input_schema["properties"]
    assert stack["stack_bb"]["minimum"] == 1 and stack["stack_bb"]["maximum"] == 50


def test_search_docs_is_offered_only_with_a_retriever():
    retriever = load_retriever()
    assert retriever is not None
    names = _session(build_server(retriever), _names)
    assert names[-1] == "search_docs"

    async def search(client):
        return await client.call_tool("search_docs", {"query": "short all-in reopen betting"})

    result = _session(build_server(retriever), search)
    assert not result.is_error
    hits = result.structured_content["results"]
    assert hits and hits[0]["ref"] == "S1" and hits[0]["text"]


def test_tool_results_are_the_coach_tools_results():
    direct, _ = Toolbox(None).run("equity", {"players": ["AsAh", "KdKc"], "board": ""})

    async def script(client):
        return await client.call_tool("equity", {"players": ["AsAh", "KdKc"]})

    result = _session(build_server(), script)
    assert not result.is_error
    assert result.structured_content == direct
    assert result.structured_content["method"] == "exact"
    assert 0.81 < result.structured_content["equity"][0] < 0.82


def test_pushfold_and_parse_range_answer_through_the_client():
    async def script(client):
        chart = await client.call_tool("pushfold_chart", {"stack_bb": 10, "hand": "AA"})
        size = await client.call_tool("parse_range", {"range": "TT+"})
        return chart, size

    chart, size = _session(build_server(), script)
    assert chart.structured_content == {
        "stack_bb": 10.0,
        "hand": "AA",
        "push_frequency": 1.0,
        "call_frequency": 1.0,
    }
    assert size.structured_content["combos"] == 30


@pytest.mark.parametrize(
    ("name", "args", "message"),
    [
        ("parse_range", {"range": "nonsense"}, "cannot parse"),
        ("pushfold_chart", {"stack_bb": 99, "hand": ""}, "stack_bb"),
        ("equity", {"players": ["AsAh"]}, "players"),
        ("equity", {"players": ["AsAh", "AsKd"], "board": ""}, "Error"),
    ],
)
def test_bad_input_is_a_tool_error_the_client_can_read(name, args, message):
    async def script(client):
        return await client.call_tool(name, args)

    result = _session(build_server(), script)
    assert result.is_error
    assert message in result.content[0].text


def test_the_toolbox_without_a_hand_refuses_review_hand():
    output, is_error = Toolbox(None).run("review_hand", {})
    assert is_error and "unknown tool" in output["error"]


def test_main_rejects_unknown_flags():
    with pytest.raises(SystemExit):
        main(["--nope"])
