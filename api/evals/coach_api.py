"""The only place the evals import the coach package from, so the names used stay in one file."""

from __future__ import annotations

from pokerapi.coach import agent, context, grounding, llm, tools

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
TOOL_SPECS = tools.TOOL_SPECS
run_coach = agent.run_coach
CoachResult = agent.CoachResult
SYSTEM_PROMPT = agent.SYSTEM_PROMPT
DEFAULT_MODEL = agent.DEFAULT_MODEL
