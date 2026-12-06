"""
HTTP Request/Response handlers for the Core Operations Dashboard (Stage 5: Skin).
Delegates health checks, analytics aggregation, and AI Q&A to decoupled services.
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.ai_agent.agent import ask_agent
from apps.analytics.services import get_operations_snapshot
from apps.core.services import get_system_health_status


SAMPLE_PROMPTS = (
    "Show total revenue and profit margin",
    "Which products are running low on stock?",
    "Give me an order status summary",
    "List top 3 selling products",
    "Check inventory level for SKU-MSE-101",
    "Summarize customer segments and regions",
)


def system_overview(request: HttpRequest) -> HttpResponse:
    """Renders the live Operations Intelligence Dashboard and handles read-only AI Q&A."""
    health_context = get_system_health_status()
    snapshot = get_operations_snapshot()

    question = ""
    agent_response = None

    if request.method == "POST":
        question = request.POST.get("question", "").strip()
        agent_response = ask_agent(question)

    context = {
        **health_context,
        "snapshot": snapshot,
        "financials": snapshot["financials"],
        "sla": snapshot["sla"],
        "categories": snapshot["categories"],
        "low_stock_items": snapshot["low_stock_items"],
        "low_stock_count": snapshot["low_stock_count"],
        "sample_prompts": SAMPLE_PROMPTS,
        "question": question,
        "agent_response": agent_response,
    }
    return render(request, "base.html", context=context)