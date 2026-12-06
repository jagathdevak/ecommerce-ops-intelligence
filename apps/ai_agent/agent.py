"""
Operations Intelligence Agent Orchestrator (Stage 4B).
Connects Question Input -> Intent Recognition -> Tool Selection -> Read-Only Execution -> Response.
"""

from dataclasses import dataclass, field
from apps.ai_agent.intent import IntentMatch, recognize_intent
from apps.ai_agent.responder import format_fallback_response, format_tool_response
from apps.ai_agent.tools import TOOL_REGISTRY, ToolValidationError


@dataclass(frozen=True)
class AgentResponse:
    """Structured output returned by the Operations Intelligence Agent."""

    question: str
    status: str  # "SUCCESS", "AMBIGUOUS", "UNSUPPORTED", or "INVALID_ARGUMENT"
    tool_used: str | None
    arguments: dict = field(default_factory=dict)
    data: dict | None = None
    answer: str = ""
    is_fallback: bool = False


def execute_tool(tool_name: str, arguments: dict | None = None) -> dict:
    """
    Safely executes a registered read-only tool by name with validated keyword arguments.
    Raises ToolValidationError if the tool name is unknown or arguments are invalid.
    """
    if tool_name not in TOOL_REGISTRY:
        raise ToolValidationError(f"Unknown or unauthorized tool requested: '{tool_name}'.")

    tool_fn = TOOL_REGISTRY[tool_name]
    safe_args = arguments or {}

    try:
        return tool_fn(**safe_args)
    except TypeError as exc:
        raise ToolValidationError(f"Invalid arguments for tool '{tool_name}': {exc}") from exc


def ask_agent(question: str) -> AgentResponse:
    """
    Main entry point for the local rule-based Operations Analyst Agent.
    Processes a natural-language question into a grounded, read-only response.
    """
    clean_question = question if isinstance(question, str) else ""
    match: IntentMatch = recognize_intent(clean_question)

    if match.status != "MATCHED" or not match.tool_name:
        return AgentResponse(
            question=clean_question,
            status=match.status,
            tool_used=None,
            arguments={},
            data=None,
            answer=format_fallback_response(match.reason, match.matched_tools),
            is_fallback=True,
        )

    try:
        tool_result = execute_tool(match.tool_name, match.arguments)
    except ToolValidationError as exc:
        return AgentResponse(
            question=clean_question,
            status="INVALID_ARGUMENT",
            tool_used=match.tool_name,
            arguments=match.arguments,
            data=None,
            answer=format_fallback_response(str(exc)),
            is_fallback=True,
        )

    answer_text = format_tool_response(match.tool_name, tool_result)

    return AgentResponse(
        question=clean_question,
        status="SUCCESS",
        tool_used=match.tool_name,
        arguments=match.arguments,
        data=tool_result,
        answer=answer_text,
        is_fallback=False,
    )