"""
HTTP Request/Response handlers for the Core Operations Dashboard (Stage 5).
Delegates health checks, analytics aggregation, and AI Q&A to decoupled services.
"""

from datetime import date

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from apps.ai_agent.agent import ask_agent
from apps.analytics.services import (
    get_customers_segments_analytics,
    get_inventory_intelligence_analytics,
    get_orders_fulfilment_analytics,
    get_overview_dashboard_data,
    get_products_categories_analytics,
    get_profitability_analytics,
    get_returns_analysis_analytics,
    get_sales_analytics,
    get_sales_profit_filter_options,
)
from apps.catalog.models import Category, Product, Supplier
from apps.core.services import get_system_health_status
from apps.orders.models import Customer, Order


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


def _parse_date_range(request: HttpRequest, service_filters: dict, warnings: list[str]) -> tuple[str, str]:
    """Shared ISO date range validator returning clean raw string values for form controls."""
    raw_date_from = request.GET.get("date_from", "").strip()
    raw_date_to = request.GET.get("date_to", "").strip()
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

    return raw_date_from, raw_date_to


def _parse_sales_profit_filters(request: HttpRequest) -> tuple[dict, dict, list[str]]:
    """
    Validates GET parameters (date_from, date_to, category, product) for Sales,
    Profitability, and Returns Analysis.
    """
    warnings: list[str] = []
    service_filters: dict = {}

    raw_date_from, raw_date_to = _parse_date_range(request, service_filters, warnings)
    raw_category = request.GET.get("category", "").strip()
    raw_product = request.GET.get("product", "").strip().upper()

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


def _parse_orders_filters(request: HttpRequest) -> tuple[dict, dict, list[str]]:
    """Validates GET parameters (date_from, date_to, status, segment) for Orders & Fulfilment."""
    warnings: list[str] = []
    service_filters: dict = {}

    raw_date_from, raw_date_to = _parse_date_range(request, service_filters, warnings)
    raw_status = request.GET.get("status", "").strip().upper()
    raw_segment = request.GET.get("segment", "").strip().upper()

    valid_statuses = set(Order.Status.values)
    valid_segments = set(Customer.Segment.values)

    if raw_status:
        if raw_status in valid_statuses:
            service_filters["status"] = raw_status
        else:
            warnings.append("Unknown order status filter ignored.")
            raw_status = ""

    if raw_segment:
        if raw_segment in valid_segments:
            service_filters["segment"] = raw_segment
        else:
            warnings.append("Unknown customer segment filter ignored.")
            raw_segment = ""

    form_values = {
        "date_from": raw_date_from,
        "date_to": raw_date_to,
        "status": raw_status,
        "segment": raw_segment,
        "has_active_filters": bool(service_filters),
    }
    return service_filters, form_values, warnings


def _parse_products_filters(request: HttpRequest) -> tuple[dict, dict, list[str]]:
    """Validates GET parameters (category, supplier, q) for Products & Categories."""
    warnings: list[str] = []
    service_filters: dict = {}

    raw_category = request.GET.get("category", "").strip()
    raw_supplier = request.GET.get("supplier", "").strip()
    raw_q = request.GET.get("q", "").strip()[:64]

    if raw_category:
        if Category.objects.filter(slug=raw_category).exists():
            service_filters["category"] = raw_category
        else:
            warnings.append("Unknown category filter ignored.")
            raw_category = ""

    if raw_supplier:
        if raw_supplier.isdigit() and Supplier.objects.filter(id=int(raw_supplier)).exists():
            service_filters["supplier"] = int(raw_supplier)
        else:
            warnings.append("Unknown supplier filter ignored.")
            raw_supplier = ""

    if raw_q:
        service_filters["q"] = raw_q

    form_values = {
        "category": raw_category,
        "supplier": raw_supplier,
        "q": raw_q,
        "has_active_filters": bool(service_filters),
    }
    return service_filters, form_values, warnings


def _parse_inventory_filters(request: HttpRequest) -> tuple[dict, dict, list[str]]:
    """Validates GET parameters (category, stock_status, q) for Inventory Intelligence."""
    warnings: list[str] = []
    service_filters: dict = {}

    raw_category = request.GET.get("category", "").strip()
    raw_stock_status = request.GET.get("stock_status", "").strip().upper()
    raw_q = request.GET.get("q", "").strip()[:64]

    if raw_category:
        if Category.objects.filter(slug=raw_category).exists():
            service_filters["category"] = raw_category
        else:
            warnings.append("Unknown category filter ignored.")
            raw_category = ""

    if raw_stock_status:
        if raw_stock_status in {"LOW", "HEALTHY", "OUT"}:
            service_filters["stock_status"] = raw_stock_status
        else:
            warnings.append("Unknown stock status filter ignored.")
            raw_stock_status = ""

    if raw_q:
        service_filters["q"] = raw_q

    form_values = {
        "category": raw_category,
        "stock_status": raw_stock_status,
        "q": raw_q,
        "has_active_filters": bool(service_filters),
    }
    return service_filters, form_values, warnings


def _parse_customers_filters(request: HttpRequest) -> tuple[dict, dict, list[str]]:
    """Validates GET parameters (segment, region) for Customers & Segments."""
    warnings: list[str] = []
    service_filters: dict = {}

    raw_segment = request.GET.get("segment", "").strip().upper()
    raw_region = request.GET.get("region", "").strip()

    valid_segments = set(Customer.Segment.values)
    valid_regions = set(Customer.objects.values_list("region", flat=True).distinct())

    if raw_segment:
        if raw_segment in valid_segments:
            service_filters["segment"] = raw_segment
        else:
            warnings.append("Unknown customer segment filter ignored.")
            raw_segment = ""

    if raw_region:
        if raw_region in valid_regions:
            service_filters["region"] = raw_region
        else:
            warnings.append("Unknown region filter ignored.")
            raw_region = ""

    form_values = {
        "segment": raw_segment,
        "region": raw_region,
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


def orders_fulfilment(request: HttpRequest) -> HttpResponse:
    """Renders the filtered Orders & Fulfilment pipeline dashboard (Milestone 4)."""
    service_filters, form_values, filter_warnings = _parse_orders_filters(request)
    analytics = get_orders_fulfilment_analytics(service_filters)

    context = {
        **_base_context("orders"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "status_breakdown": analytics["status_breakdown"],
        "daily_volume": analytics["daily_volume"],
        "order_ledger": analytics["order_ledger"],
        "charts": analytics["charts"],
        "filters": form_values,
        "status_choices": Order.Status.choices,
        "segment_choices": Customer.Segment.choices,
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/orders_fulfilment.html", context=context)


def products_categories(request: HttpRequest) -> HttpResponse:
    """Renders the filtered Products & Categories catalog intelligence dashboard (Milestone 4)."""
    service_filters, form_values, filter_warnings = _parse_products_filters(request)
    analytics = get_products_categories_analytics(service_filters)

    context = {
        **_base_context("products"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "category_summary": analytics["category_summary"],
        "catalog_rows": analytics["catalog_rows"],
        "top_by_revenue": analytics["top_by_revenue"],
        "top_by_units": analytics["top_by_units"],
        "charts": analytics["charts"],
        "filters": form_values,
        "categories": list(Category.objects.order_by("name").values("slug", "name")),
        "suppliers": list(Supplier.objects.order_by("name").values("id", "name", "lead_time_days")),
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/products_categories.html", context=context)


def inventory_intelligence(request: HttpRequest) -> HttpResponse:
    """Renders the filtered Inventory Intelligence & StockMovement audit dashboard (Milestone 4)."""
    service_filters, form_values, filter_warnings = _parse_inventory_filters(request)
    analytics = get_inventory_intelligence_analytics(service_filters)

    context = {
        **_base_context("inventory"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "inventory_rows": analytics["inventory_rows"],
        "category_distribution": analytics["category_distribution"],
        "movement_summary": analytics["movement_summary"],
        "recent_movements": analytics["recent_movements"],
        "charts": analytics["charts"],
        "filters": form_values,
        "categories": list(Category.objects.order_by("name").values("slug", "name")),
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/inventory_intelligence.html", context=context)


def customers_segments(request: HttpRequest) -> HttpResponse:
    """Renders the non-PII Customers & Segments cohort intelligence dashboard (Milestone 5)."""
    service_filters, form_values, filter_warnings = _parse_customers_filters(request)
    analytics = get_customers_segments_analytics(service_filters)
    regions = list(Customer.objects.order_by("region").values_list("region", flat=True).distinct())

    context = {
        **_base_context("customers"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "segment_breakdown": analytics["segment_breakdown"],
        "region_breakdown": analytics["region_breakdown"],
        "cohort_rows": analytics["cohort_rows"],
        "charts": analytics["charts"],
        "filters": form_values,
        "segment_choices": Customer.Segment.choices,
        "regions": regions,
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/customers_segments.html", context=context)


def returns_analysis(request: HttpRequest) -> HttpResponse:
    """Renders the filtered Returns Analysis dashboard backed by recorded returns (Milestone 5)."""
    service_filters, form_values, filter_warnings = _parse_sales_profit_filters(request)
    analytics = get_returns_analysis_analytics(service_filters)
    filter_options = get_sales_profit_filter_options(selected_category=form_values["category"])

    context = {
        **_base_context("returns"),
        "analytics": analytics,
        "kpis": analytics["kpis"],
        "category_returns": analytics["category_returns"],
        "product_returns": analytics["product_returns"],
        "returned_orders_ledger": analytics["returned_orders_ledger"],
        "charts": analytics["charts"],
        "filters": form_values,
        "filter_options": filter_options,
        "filter_warnings": filter_warnings,
    }
    return render(request, "dashboard/returns_analysis.html", context=context)


ANALYST_PROMPT_GROUPS = (
    {
        "category": "Revenue & Profitability",
        "prompts": (
            "Show total revenue and profit margin",
            "List top 3 selling products",
        ),
    },
    {
        "category": "Inventory & Stock Risk",
        "prompts": (
            "Which products are running low on stock?",
            "Check inventory level for SKU-MSE-101",
        ),
    },
    {
        "category": "Orders & Customer Cohorts",
        "prompts": (
            "Give me an order status summary",
            "Summarize customer segments and regions",
        ),
    },
)

ANALYST_SESSION_KEY = "ai_analyst_history"
MAX_ANALYST_HISTORY = 12


def ai_analyst(request: HttpRequest) -> HttpResponse:
    """
    Renders the dedicated read-only AI Operations Analyst workspace (Milestone 6).
    Maintains a session-bounded conversation transcript with tool & status diagnostics.
    """
    from django.utils import timezone
    from apps.ai_agent.tools import TOOL_REGISTRY

    history: list[dict] = list(request.session.get(ANALYST_SESSION_KEY, []))
    question = ""
    latest_turn = None

    if request.method == "POST":
        action = request.POST.get("action", "ask").strip().lower()
        if action == "clear":
            request.session[ANALYST_SESSION_KEY] = []
            request.session.modified = True
        else:
            question = request.POST.get("question", "").strip()
            agent_resp = ask_agent(question)
            latest_turn = {
                "question": agent_resp.question or "(Empty prompt)",
                "status": agent_resp.status,
                "tool_used": agent_resp.tool_used or "none",
                "arguments": agent_resp.arguments,
                "answer": agent_resp.answer,
                "is_fallback": agent_resp.is_fallback,
                "asked_at": timezone.now().strftime("%H:%M:%S"),
            }
            history.append(latest_turn)
            request.session[ANALYST_SESSION_KEY] = history[-MAX_ANALYST_HISTORY:]
            request.session.modified = True
        return redirect("core:ai_analyst")

    registered_tools = [
        {
            "name": name,
            "doc": (fn.__doc__ or "Read-only operations query tool.").strip().splitlines()[0],
        }
        for name, fn in TOOL_REGISTRY.items()
    ]

    context = {
        **_base_context("analyst"),
        "history": history,
        "latest_turn": latest_turn,
        "question": question,
        "prompt_groups": ANALYST_PROMPT_GROUPS,
        "registered_tools": registered_tools,
        "max_history": MAX_ANALYST_HISTORY,
    }
    return render(request, "dashboard/ai_analyst.html", context=context)


def data_exchange(request: HttpRequest) -> HttpResponse:
    """
    Renders the Schema-Validated SQL/CSV/JSON Data Import & CSV Export Center.
    Validates uploaded schemas atomically and provides downloadable sample templates.
    """
    from apps.core.data_exchange import (
        DATASET_SCHEMAS,
        SchemaValidationError,
        validate_and_import_dataset,
    )

    selected_dataset = request.POST.get("dataset", "products")
    import_result = None
    import_errors: list[str] = []

    if request.method == "POST":
        uploaded_file = request.FILES.get("data_file")
        if not uploaded_file:
            import_errors = ["Please choose a .csv, .json, or .sql file to upload."]
        elif uploaded_file.size > 2 * 1024 * 1024:
            import_errors = ["Uploaded file exceeds the 2 MB safety limit."]
        else:
            try:
                import_result = validate_and_import_dataset(
                    dataset_key=selected_dataset,
                    filename=uploaded_file.name,
                    raw_bytes=uploaded_file.read(),
                )
            except SchemaValidationError as exc:
                import_errors = exc.errors

    context = {
        **_base_context("data_exchange"),
        "schemas": DATASET_SCHEMAS,
        "selected_dataset": selected_dataset,
        "import_result": import_result,
        "import_errors": import_errors,
    }
    return render(request, "dashboard/data_exchange.html", context=context)


def export_dataset_csv(request: HttpRequest, export_key: str) -> HttpResponse:
    """Streams a clean, non-PII CSV export for real-world reporting and spreadsheet workflows."""
    from django.http import Http404
    from apps.core.data_exchange import generate_csv_export

    try:
        filename, csv_content = generate_csv_export(export_key)
    except ValueError as exc:
        raise Http404(str(exc))

    response = HttpResponse(csv_content, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


