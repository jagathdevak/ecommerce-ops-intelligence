"""
HTTP Request/Response handlers for the Core Operations Dashboard (Stage 5).
Delegates health checks, analytics aggregation, and AI Q&A to decoupled services.
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.ai_agent.agent import ask_agent
from apps.analytics.services import (
    get_overview_dashboard_data,
    get_profitability_analytics,
    get_sales_analytics,
    get_sales_profit_filter_options,
)
from apps.catalog.models import Category, Product
from apps.core.services import get_system_health_status


NAV_ITEMS = (
    {"key": "overview", "label": "Overview", "url_name": "core:system_overview"},
    {"key": "sales", "label": "Sales & Revenue", "url_name": "core:sales_revenue"},
    {"key": "profitability", "label": "Profitability", "url_name": "core:profitability"},
    {"key": "orders", "label": "Orders & Fulfilment", "url_name": "core:orders_fulfilment"},
    {"key": "products", "label": "Products & Categories", "url_name": "core:products_categories"},
    {"key": "inventory", "label": "Inventory Intelligence", "url_name": "core:inventory_intelligence"},
    {"key": "customers", "label": "Customers & Segments", "url_name": "core:customers_segments"},
    {"key": "returns", "label": "Returns Analysis", "url_name": "core:returns_analysis"},
    {"key": "analyst", "label": "AI Operations Analyst", "url_name": "core:ai_analyst"},
)

SAMPLE_PROMPTS = (
    "Show total revenue and profit margin",
    "Which products are running low on stock?",
    "Give me an order status summary",
    "List top 3 selling products",
    "Check inventory level for SKU-MSE-101",
    "Summarize customer segments and regions",
)


def _base_context(active_nav: str) -> dict:
    """Builds shared navigation and infrastructure health context for all dashboard views."""
    health_context = get_system_health_status()
    return {
        **health_context,
        "nav_items": NAV_ITEMS,
        "active_nav": active_nav,
    }


def _parse_sales_profit_filters(request: HttpRequest) -> tuple[dict, dict, list[str]]:
    """
    Validates GET parameters (date_from, date_to, category, product) for Sales & Profitability.
    Returns (service_filters, raw_form_values, validation_warnings).
    """
    warnings: list[str] = []
    service_filters: dict = {}

    raw_date_from = request.GET.get("date_from", "").strip()
    raw_date_to = request.GET.get("date_to", "").strip()
    raw_category = request.GET.get("category", "").strip()
    raw_product = request.GET.get("product", "").strip().upper()

    parsed_from = None
    parsed_to = None

    if raw_date_from:
        try:
            parsed_from = date.fromisoformat(raw_date_from)
            service_filters["date_from"] = parsed_from
        except ValueError:
            warnings.append("Invalid 'Date From' ignored; expected YYYY-MM-DD.")
            raw_date_from = ""

    if raw_date_to:
        try:
            parsed_to = date.fromisoformat(raw_date_to)
            service_filters["date_to"] = parsed_to
        except ValueError:
            warnings.append("Invalid 'Date To' ignored; expected YYYY-MM-DD.")
            raw_date_to = ""

    if parsed_from and parsed_to and parsed_from > parsed_to:
        warnings.append("'Date From' cannot be after 'Date To'; date filter ignored.")
        service_filters.pop("date_from", None)
        service_filters.pop("date_to", None)
        raw_date_from = ""
        raw_date_to = ""

    if raw_category:
        if Category.objects.filter(slug=raw_category).exists():
            service_filters["category"] = raw_category
        else:
            warnings.append("Unknown category filter ignored.")
            raw_category = ""

    if raw_product:
        product_qs = Product.objects.filter(sku=raw_product)
        if raw_category:
            product_qs = product_qs.filter(category__slug=raw_category)
        if product_qs.exists():
            service_filters["product"] = raw_product
        else:
            warnings.append("Product SKU did not match the active category filter and was cleared.")
            raw_product = ""

    form_values = {
        "date_from": raw_date_from,
        "date_to": raw_date_to,
        "category": raw_category,
        "product": raw_product,
        "has_active_filters": bool(service_filters),
    }
    return service_filters, form_values, warnings


def system_overview(request: HttpRequest) -> HttpResponse:
    """Renders the main Overview dashboard and handles inline read-only AI Q&A."""
    overview_data = get_overview_dashboard_data()

    question = ""
    agent_response = None

    if request.method == "POST":
        question = request.POST.get("question", "").strip()
        agent_response = ask_agent(question)

    context = {
        **_base_context("overview"),
        **overview_data,
        "sample_prompts": SAMPLE_PROMPTS,
        "question": question,
        "agent_response": agent_response,
    }
    return render(request, "dashboard/overview.html", context=context)


def sales_revenue(request: HttpRequest) -> HttpResponse:
    """Renders the filtered Sales & Revenue intelligence dashboard."""
    service_filters, form_values, filter_warnings = _parse_sales_profit_filters(request)
    analytics = get_sales_analytics(service_filters)
    filter_options = get_sales_profit_filter_options(selected_category=form_values["category"])

    context = {
        **_base_context("sales"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "revenue_by_date": analytics["revenue_by_date"],
        "revenue_by_category": analytics["revenue_by_category"],
        "revenue_by_product": analytics["revenue_by_product"],
        "sales_by_status": analytics["sales_by_status"],
        "charts": analytics["charts"],
        "filters": form_values,
        "filter_options": filter_options,
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/sales_revenue.html", context=context)


def profitability(request: HttpRequest) -> HttpResponse:
    """Renders the filtered Profitability & Margin governance dashboard."""
    service_filters, form_values, filter_warnings = _parse_sales_profit_filters(request)
    analytics = get_profitability_analytics(service_filters)
    filter_options = get_sales_profit_filter_options(selected_category=form_values["category"])

    context = {
        **_base_context("profitability"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "profit_by_category": analytics["profit_by_category"],
        "profit_by_product": analytics["profit_by_product"],
        "charts": analytics["charts"],
        "filters": form_values,
        "filter_options": filter_options,
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/profitability.html", context=context)


def _render_milestone_shell(
    request: HttpRequest,
    *,
    active_nav: str,
    page_heading: str,
    page_description: str,
    milestone_label: str,
    planned_scope: str,
) -> HttpResponse:
    """Renders a structured route shell connected to the shared layout."""
    context = {
        **_base_context(active_nav),
        "page_heading": page_heading,
        "page_description": page_description,
        "milestone_label": milestone_label,
        "route_path": request.path,
        "planned_scope": planned_scope,
    }
    return render(request, "dashboard/_milestone_placeholder.html", context=context)


def orders_fulfilment(request: HttpRequest) -> HttpResponse:
    return _render_milestone_shell(
        request,
        active_nav="orders",
        page_heading="Orders & Fulfilment",
        page_description="Order lifecycle pipeline, open backlog, and delivery SLA performance",
        milestone_label="Scheduled: Milestone 4",
        planned_scope="Order status donut chart, order volume trend, fulfilment stage breakdown, delivery SLA metrics, and order ledger.",
    )


def products_categories(request: HttpRequest) -> HttpResponse:
    return _render_milestone_shell(
        request,
        active_nav="products",
        page_heading="Products & Categories",
        page_description="SKU catalog performance, category comparisons, and supplier lead-time context",
        milestone_label="Scheduled: Milestone 4",
        planned_scope="Product catalog, top sellers by units and revenue, category comparisons, and SKU performance matrix.",
    )


def inventory_intelligence(request: HttpRequest) -> HttpResponse:
    return _render_milestone_shell(
        request,
        active_nav="inventory",
        page_heading="Inventory Intelligence",
        page_description="Stock on hand, reorder thresholds, safety buffers, and StockMovement audit history",
        milestone_label="Scheduled: Milestone 4",
        planned_scope="Stock vs. reorder point chart, category inventory distribution, stock movement analysis, and searchable SKU table.",
    )


def customers_segments(request: HttpRequest) -> HttpResponse:
    return _render_milestone_shell(
        request,
        active_nav="customers",
        page_heading="Customers & Segments",
        page_description="Non-PII cohort distribution, regional footprint, and segment order behavior",
        milestone_label="Scheduled: Milestone 5",
        planned_scope="Customer segment distribution, regional distribution, segment order/revenue comparison without exposing PII.",
    )


def returns_analysis(request: HttpRequest) -> HttpResponse:
    return _render_milestone_shell(
        request,
        active_nav="returns",
        page_heading="Returns Analysis",
        page_description="Product and category return rates backed strictly by recorded return orders",
        milestone_label="Scheduled: Milestone 5",
        planned_scope="Return counts, product/category return rates, small-sample disclosures, and returned order records.",
    )


def ai_analyst(request: HttpRequest) -> HttpResponse:
    return _render_milestone_shell(
        request,
        active_nav="analyst",
        page_heading="AI Operations Analyst",
        page_description="Dedicated read-only natural-language decision support workspace",
        milestone_label="Scheduled: Milestone 6",
        planned_scope="Session-bounded conversation history, prompt library, tool/status diagnostics, and read-only guardrails via ask_agent().",
    )
