"""The only place the evals import pokerapi (the coach and its document search) from, so the names
used stay in one file."""

from __future__ import annotations

from pokerapi.coach import agent, context, grounding, llm, tools
from pokerapi.coach import verify as coach_verify
from pokerapi.rag import bundle as rag_bundle
from pokerapi.rag import embed as rag_embed
from pokerapi.rag import rerank as rag_rerank
from pokerapi.rag import search as rag_search

HandContext = context.HandContext
LiveHandError = context.LiveHandError
build_context = context.build_context
hand_summary = context.hand_summary
redact_view = context.redact_view

check_numbers = grounding.check_numbers
extract_percentages = grounding.extract_percentages
grounded_values = grounding.grounded_values

ChatClient = llm.ChatClient
ChatResponse = llm.ChatResponse
ToolCallRequest = llm.ToolCallRequest
OpenAICompatClient = llm.OpenAICompatClient
DIALECTS = llm.DIALECTS
TOOL_SPECS = tools.TOOL_SPECS
run_coach = agent.run_coach
ENGINES = ("loop", "graph")


def coach_runner(engine: str = "loop"):
    """The coach loop for an engine name. The graph needs the [graph] extra (LangGraph)."""
    if engine == "loop":
        return agent.run_coach
    if engine == "graph":
        from pokerapi.coach import agent_graph

        return agent_graph.run_coach_graph
    raise ValueError(f"engine must be one of {ENGINES}, got {engine!r}")


def revise_prompt(engine: str) -> str:
    """Prompt text an engine adds beyond the system prompt: the graph's revision request."""
    if engine == "graph":
        from pokerapi.coach import agent_graph

        return agent_graph.REVISE_PROMPT
    return ""


CoachResult = agent.CoachResult
SYSTEM_PROMPT = agent.SYSTEM_PROMPT
DOCS_PROMPT = agent.DOCS_PROMPT
system_prompt = agent.system_prompt
DEFAULT_MODEL = agent.DEFAULT_MODEL
Retriever = rag_search.Retriever
LLMReranker = rag_rerank.LLMReranker
RERANK_MODEL = rag_rerank.RERANK_MODEL
load_bundle = rag_bundle.load_bundle
source_text = rag_search.source_text
verify = coach_verify
get_embedder = rag_embed.get_embedder
