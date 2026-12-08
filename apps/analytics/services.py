"""
Operations Intelligence & Analytics Engine (Stage 3 & Stage 5).
Aggregates financial KPIs, category performance, fulfillment SLAs, inventory risk alerts,
recent order summaries, Overview payloads, and filtered Sales & Profitability analytics.
"""

from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Avg, Count, DecimalField, DurationField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from apps.catalog.models import Category, Product
from apps.inventory.services import get_low_stock_items
from apps.orders.models import Customer, Order, OrderItem


VALID_ORDER_STATUSES = (
    Order.Status.PENDING,
    Order.Status.PROCESSING,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
)


def DecimalField_high_precision():
    return DecimalField(max_digits=14, decimal_places=2)


def _quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _compute_margin_pct(revenue: Decimal, gross_profit: Decimal) -> Decimal:
    if revenue > Decimal("0.00"):
        return ((gross_profit / revenue) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    return Decimal("0.00")


def _build_filtered_order_item_queryset(filters: dict | None = None, *, valid_only: bool = True):
    """
    Applies validated date_from, date_to, category (slug), and product (sku) filters
    directly onto OrderItem without fan-out joins.
    """
    filters = filters or {}
    qs = OrderItem.objects.all()
    if valid_only:
        qs = qs.filter(order__status__in=VALID_ORDER_STATUSES)

    date_from = filters.get("date_from")
    date_to = filters.get("date_to")
    category_slug = filters.get("category")
    product_sku = filters.get("product")

    if isinstance(date_from, date):
        start_dt = timezone.make_aware(datetime.combine(date_from, time.min))
        qs = qs.filter(order__ordered_at__gte=start_dt)
    if isinstance(date_to, date):
        end_dt = timezone.make_aware(datetime.combine(date_to, time.max))
        qs = qs.filter(order__ordered_at__lte=end_dt)
    if category_slug:
        qs = qs.filter(product__category__slug=category_slug)
    if product_sku:
        qs = qs.filter(product__sku=product_sku)

    return qs


def get_sales_profit_filter_options(selected_category: str = "") -> dict:
    """Returns valid Category and Product choices for Sales & Profitability filter bars."""
    categories = list(Category.objects.order_by("name").values("slug", "name"))
    products_qs = Product.objects.select_related("category").order_by("sku")
    if selected_category:
        products_qs = products_qs.filter(category__slug=selected_category)
    products = list(
        products_qs.values("sku", "name", category_slug=F("category__slug"))
    )
    return {
        "categories": categories,
        "products": products,
    }


def get_financial_kpis() -> dict:
    """
    Computes core financial metrics from valid (non-cancelled, non-returned) orders.
    Uses historical price/cost snapshots stored on OrderItem.
    """
    valid_orders = Order.objects.filter(status__in=VALID_ORDER_STATUSES)
    valid_items = OrderItem.objects.filter(order__status__in=VALID_ORDER_STATUSES)

    line_revenue_expr = ExpressionWrapper(
        F("quantity") * F("unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )
    line_cost_expr = ExpressionWrapper(
        F("quantity") * F("unit_cost_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    totals = valid_items.aggregate(
        total_revenue=Coalesce(Sum(line_revenue_expr), Decimal("0.00")),
        total_cogs=Coalesce(Sum(line_cost_expr), Decimal("0.00")),
        units_sold=Coalesce(Sum("quantity"), 0),
    )

    revenue = _quantize_money(totals["total_revenue"])
    cogs = _quantize_money(totals["total_cogs"])
    gross_profit = _quantize_money(revenue - cogs)
    margin_pct = _compute_margin_pct(revenue, gross_profit)

    order_count = valid_orders.count()
    avg_order_value = (
        _quantize_money(revenue / Decimal(order_count))
        if order_count > 0
        else Decimal("0.00")
    )

    return {
        "order_count": order_count,
        "units_sold": totals["units_sold"],
        "total_revenue": revenue,
        "total_cogs": cogs,
        "gross_profit": gross_profit,
        "gross_margin_pct": margin_pct,
        "avg_order_value": avg_order_value,
    }


def get_category_performance() -> list[dict]:
    """Returns revenue, units sold, and gross profit grouped by product category."""
    valid_items = OrderItem.objects.filter(order__status__in=VALID_ORDER_STATUSES)

    rows = (
        valid_items.values(category_name=F("product__category__name"))
        .annotate(
            units_sold=Coalesce(Sum("quantity"), 0),
            revenue=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F("quantity") * F("unit_price_at_sale"),
                        output_field=DecimalField_high_precision(),
                    )
                ),
                Decimal("0.00"),
            ),
            cogs=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F("quantity") * F("unit_cost_at_sale"),
                        output_field=DecimalField_high_precision(),
                    )
                ),
                Decimal("0.00"),
            ),
        )
        .order_by("-revenue")
    )

    results = []
    for row in rows:
        rev = _quantize_money(row["revenue"])
        profit = _quantize_money(rev - row["cogs"])
        results.append(
            {
                "category_name": row["category_name"],
                "units_sold": row["units_sold"],
                "revenue": rev,
                "gross_profit": profit,
            }
        )
    return results


def get_fulfillment_sla_metrics() -> dict:
    """Computes open fulfillment backlog and average delivery time in hours."""
    backlog_count = Order.objects.filter(
        status__in=(Order.Status.PENDING, Order.Status.PROCESSING)
    ).count()

    delivered = Order.objects.filter(
        status=Order.Status.DELIVERED,
        delivered_at__isnull=False,
    ).annotate(
        delivery_duration=ExpressionWrapper(
            F("delivered_at") - F("ordered_at"),
            output_field=DurationField(),
        )
    )

    avg_duration = delivered.aggregate(avg_time=Avg("delivery_duration"))["avg_time"]
    avg_delivery_hours = round(avg_duration.total_seconds() / 3600, 1) if avg_duration else 0.0

    return {
        "backlog_count": backlog_count,
        "delivered_count": delivered.count(),
        "avg_delivery_hours": avg_delivery_hours,
    }


def get_customer_segment_breakdown() -> list[dict]:
    """Returns customer count grouped by customer segment."""
    return list(
        Customer.objects.values("segment")
        .annotate(customer_count=Count("id", distinct=True))
        .order_by("segment")
    )


def get_return_summary() -> dict:
    """
    Computes order-level return count and return rate percentage.
    Denominator uses non-cancelled orders to align with product return-rate definitions.
    """
    non_cancelled_count = Order.objects.exclude(status=Order.Status.CANCELLED).count()
    returned_count = Order.objects.filter(status=Order.Status.RETURNED).count()

    if non_cancelled_count > 0:
        return_rate_pct = (
            (Decimal(returned_count) / Decimal(non_cancelled_count)) * Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        return_rate_pct = Decimal("0.00")

    return {
        "returned_count": returned_count,
        "non_cancelled_count": non_cancelled_count,
        "return_rate_pct": return_rate_pct,
    }


def get_recent_orders(limit: int = 6) -> list[dict]:
    """
    Retrieves the most recent orders in a single annotated ORM query (zero N+1 queries).
    Exposes strictly non-PII attributes (order reference, status, timestamps, segment, region).
    """
    safe_limit = max(1, min(int(limit), 25))
    line_value_expr = ExpressionWrapper(
        F("items__quantity") * F("items__unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    orders_qs = (
        Order.objects.select_related("customer")
        .annotate(
            item_units=Coalesce(Sum("items__quantity"), 0),
            order_value=Coalesce(Sum(line_value_expr), Decimal("0.00")),
        )
        .order_by("-ordered_at")[:safe_limit]
    )

    results = []
    for order in orders_qs:
        results.append(
            {
                "order_number": order.order_number,
                "ordered_at": order.ordered_at,
                "status": order.status,
                "status_label": order.get_status_display(),
                "customer_code": order.customer.customer_code,
                "segment": order.customer.segment,
                "region": order.customer.region,
                "item_units": order.item_units,
                "order_value": _quantize_money(order.order_value),
            }
        )
    return results


def get_operations_snapshot() -> dict:
    """Master decision-support payload combining financial, inventory, and SLA intelligence."""
    low_stock_qs = get_low_stock_items()
    return {
        "financials": get_financial_kpis(),
        "categories": get_category_performance(),
        "sla": get_fulfillment_sla_metrics(),
        "segments": get_customer_segment_breakdown(),
        "low_stock_count": low_stock_qs.count(),
        "low_stock_items": list(low_stock_qs[:10]),
    }


def get_overview_dashboard_data() -> dict:
    """
    Builds the complete Stage 5 Overview dashboard payload by reusing
    get_operations_snapshot(), get_return_summary(), and get_recent_orders().
    """
    snapshot = get_operations_snapshot()
    returns = get_return_summary()
    recent_orders = get_recent_orders(limit=6)
    categories = snapshot["categories"]

    revenue_profit_chart = {
        "labels": [row["category_name"] for row in categories],
        "revenue": [float(row["revenue"]) for row in categories],
        "gross_profit": [float(row["gross_profit"]) for row in categories],
        "has_data": len(categories) > 0,
    }

    return {
        "snapshot": snapshot,
        "financials": snapshot["financials"],
        "sla": snapshot["sla"],
        "categories": categories,
        "low_stock_items": snapshot["low_stock_items"],
        "low_stock_count": snapshot["low_stock_count"],
        "returns": returns,
        "recent_orders": recent_orders,
        "revenue_profit_chart": revenue_profit_chart,
    }


def get_sales_analytics(filters: dict | None = None) -> dict:
    """
    Computes filtered Sales & Revenue intelligence using historical unit_price_at_sale.
    Valid financial metrics include only VALID_ORDER_STATUSES (PENDING, PROCESSING, SHIPPED, DELIVERED).
    Status breakdown includes all statuses matching the active filters for full pipeline visibility.
    """
    valid_items = _build_filtered_order_item_queryset(filters, valid_only=True)
    all_items = _build_filtered_order_item_queryset(filters, valid_only=False)

    line_rev_expr = ExpressionWrapper(
        F("quantity") * F("unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    totals = valid_items.aggregate(
        total_revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
        units_sold=Coalesce(Sum("quantity"), 0),
        order_count=Count("order_id", distinct=True),
    )

    total_revenue = _quantize_money(totals["total_revenue"])
    units_sold = totals["units_sold"]
    order_count = totals["order_count"]
    avg_order_value = (
        _quantize_money(total_revenue / Decimal(order_count))
        if order_count > 0
        else Decimal("0.00")
    )

    # 1. Revenue by date (historical ordered_at trend)
    date_rows = (
        valid_items.annotate(order_date=TruncDate("order__ordered_at"))
        .values("order_date")
        .annotate(
            revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            units_sold=Coalesce(Sum("quantity"), 0),
            order_count=Count("order_id", distinct=True),
        )
        .order_by("order_date")
    )
    revenue_by_date = []
    for row in date_rows:
        if row["order_date"] is not None:
            revenue_by_date.append(
                {
                    "date": row["order_date"].isoformat(),
                    "revenue": _quantize_money(row["revenue"]),
                    "units_sold": row["units_sold"],
                    "order_count": row["order_count"],
                }
            )

    # 2. Revenue by category (with share %)
    cat_rows = (
        valid_items.values(
            category_name=F("product__category__name"),
            category_slug=F("product__category__slug"),
        )
        .annotate(
            revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            units_sold=Coalesce(Sum("quantity"), 0),
            order_count=Count("order_id", distinct=True),
        )
        .order_by("-revenue", "category_name")
    )
    revenue_by_category = []
    for row in cat_rows:
        rev = _quantize_money(row["revenue"])
        share_pct = (
            ((rev / total_revenue) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if total_revenue > Decimal("0.00")
            else Decimal("0.00")
        )
        revenue_by_category.append(
            {
                "category_name": row["category_name"],
                "category_slug": row["category_slug"],
                "revenue": rev,
                "units_sold": row["units_sold"],
                "order_count": row["order_count"],
                "share_pct": share_pct,
            }
        )

    # 3. Revenue by product (ranked)
    prod_rows = (
        valid_items.values(
            sku=F("product__sku"),
            product_name=F("product__name"),
            category_name=F("product__category__name"),
        )
        .annotate(
            revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            units_sold=Coalesce(Sum("quantity"), 0),
            order_count=Count("order_id", distinct=True),
        )
        .order_by("-revenue", "sku")
    )
    revenue_by_product = []
    for row in prod_rows:
        rev = _quantize_money(row["revenue"])
        units = row["units_sold"]
        avg_realized_price = (
            _quantize_money(rev / Decimal(units)) if units > 0 else Decimal("0.00")
        )
        revenue_by_product.append(
            {
                "sku": row["sku"],
                "product_name": row["product_name"],
                "category_name": row["category_name"],
                "revenue": rev,
                "units_sold": units,
                "order_count": row["order_count"],
                "avg_realized_price": avg_realized_price,
            }
        )

    # 4. Sales by order status (includes valid vs excluded breakdown)
    status_label_map = dict(Order.Status.choices)
    status_rows = (
        all_items.values(status=F("order__status"))
        .annotate(
            revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            units_sold=Coalesce(Sum("quantity"), 0),
            order_count=Count("order_id", distinct=True),
        )
        .order_by("-revenue", "status")
    )
    sales_by_status = []
    for row in status_rows:
        st = row["status"]
        sales_by_status.append(
            {
                "status": st,
                "status_label": status_label_map.get(st, st),
                "is_valid_financial": st in VALID_ORDER_STATUSES,
                "order_count": row["order_count"],
                "units_sold": row["units_sold"],
                "revenue": _quantize_money(row["revenue"]),
            }
        )

    charts = {
        "trend": {
            "labels": [r["date"] for r in revenue_by_date],
            "revenue": [float(r["revenue"]) for r in revenue_by_date],
            "orders": [r["order_count"] for r in revenue_by_date],
            "has_data": len(revenue_by_date) > 0,
        },
        "category": {
            "labels": [r["category_name"] for r in revenue_by_category],
            "revenue": [float(r["revenue"]) for r in revenue_by_category],
            "share_pct": [float(r["share_pct"]) for r in revenue_by_category],
            "has_data": len(revenue_by_category) > 0,
        },
        "product": {
            "labels": [f"{r['sku']} — {r['product_name']}" for r in revenue_by_product],
            "revenue": [float(r["revenue"]) for r in revenue_by_product],
            "units": [r["units_sold"] for r in revenue_by_product],
            "has_data": len(revenue_by_product) > 0,
        },
    }

    return {
        "kpis": {
            "total_revenue": total_revenue,
            "order_count": order_count,
            "units_sold": units_sold,
            "avg_order_value": avg_order_value,
        },
        "revenue_by_date": revenue_by_date,
        "revenue_by_category": revenue_by_category,
        "revenue_by_product": revenue_by_product,
        "sales_by_status": sales_by_status,
        "charts": charts,
        "has_data": order_count > 0,
    }


def get_profitability_analytics(filters: dict | None = None) -> dict:
    """
    Computes filtered Profitability & Margin intelligence using historical
    unit_price_at_sale and unit_cost_at_sale snapshots on valid OrderItems.
    """
    valid_items = _build_filtered_order_item_queryset(filters, valid_only=True)

    line_rev_expr = ExpressionWrapper(
        F("quantity") * F("unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )
    line_cost_expr = ExpressionWrapper(
        F("quantity") * F("unit_cost_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    totals = valid_items.aggregate(
        total_revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
        total_cogs=Coalesce(Sum(line_cost_expr), Decimal("0.00")),
        units_sold=Coalesce(Sum("quantity"), 0),
        order_count=Count("order_id", distinct=True),
    )

    total_revenue = _quantize_money(totals["total_revenue"])
    total_cogs = _quantize_money(totals["total_cogs"])
    gross_profit = _quantize_money(total_revenue - total_cogs)
    gross_margin_pct = _compute_margin_pct(total_revenue, gross_profit)

    # 1. Profit by category
    cat_rows = (
        valid_items.values(
            category_name=F("product__category__name"),
            category_slug=F("product__category__slug"),
        )
        .annotate(
            revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            cogs=Coalesce(Sum(line_cost_expr), Decimal("0.00")),
            units_sold=Coalesce(Sum("quantity"), 0),
        )
        .order_by("-revenue", "category_name")
    )
    profit_by_category = []
    for row in cat_rows:
        rev = _quantize_money(row["revenue"])
        cogs = _quantize_money(row["cogs"])
        profit = _quantize_money(rev - cogs)
        margin_pct = _compute_margin_pct(rev, profit)
        profit_share_pct = (
            ((profit / gross_profit) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if gross_profit > Decimal("0.00")
            else Decimal("0.00")
        )
        profit_by_category.append(
            {
                "category_name": row["category_name"],
                "category_slug": row["category_slug"],
                "units_sold": row["units_sold"],
                "revenue": rev,
                "cogs": cogs,
                "gross_profit": profit,
                "margin_pct": margin_pct,
                "profit_share_pct": profit_share_pct,
            }
        )

    # 2. Profit by product (ordered by gross profit desc, flagging weak-margin high-revenue items)
    prod_rows = (
        valid_items.values(
            sku=F("product__sku"),
            product_name=F("product__name"),
            category_name=F("product__category__name"),
        )
        .annotate(
            revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            cogs=Coalesce(Sum(line_cost_expr), Decimal("0.00")),
            units_sold=Coalesce(Sum("quantity"), 0),
        )
        .order_by("-revenue", "sku")
    )
    profit_by_product = []
    for row in prod_rows:
        rev = _quantize_money(row["revenue"])
        cogs = _quantize_money(row["cogs"])
        profit = _quantize_money(rev - cogs)
        margin_pct = _compute_margin_pct(rev, profit)
        units = row["units_sold"]
        profit_per_unit = (
            _quantize_money(profit / Decimal(units)) if units > 0 else Decimal("0.00")
        )
        margin_gap_pct = (margin_pct - gross_margin_pct).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        profit_by_product.append(
            {
                "sku": row["sku"],
                "product_name": row["product_name"],
                "category_name": row["category_name"],
                "units_sold": units,
                "revenue": rev,
                "cogs": cogs,
                "gross_profit": profit,
                "margin_pct": margin_pct,
                "profit_per_unit": profit_per_unit,
                "margin_gap_pct": margin_gap_pct,
                "below_portfolio_margin": margin_pct < gross_margin_pct,
            }
        )

    profit_ranked_products = sorted(
        profit_by_product,
        key=lambda r: (r["gross_profit"], r["margin_pct"]),
        reverse=True,
    )

    charts = {
        "rev_cogs_profit": {
            "labels": [r["category_name"] for r in profit_by_category],
            "revenue": [float(r["revenue"]) for r in profit_by_category],
            "cogs": [float(r["cogs"]) for r in profit_by_category],
            "gross_profit": [float(r["gross_profit"]) for r in profit_by_category],
            "has_data": len(profit_by_category) > 0,
        },
        "category_margin": {
            "labels": [r["category_name"] for r in profit_by_category],
            "margin_pct": [float(r["margin_pct"]) for r in profit_by_category],
            "has_data": len(profit_by_category) > 0,
        },
        "product_profit": {
            "labels": [f"{r['sku']} — {r['product_name']}" for r in profit_ranked_products],
            "gross_profit": [float(r["gross_profit"]) for r in profit_ranked_products],
            "margin_pct": [float(r["margin_pct"]) for r in profit_ranked_products],
            "has_data": len(profit_ranked_products) > 0,
        },
        "profit_distribution": {
            "labels": [r["category_name"] for r in profit_by_category if r["gross_profit"] > Decimal("0.00")],
            "gross_profit": [float(r["gross_profit"]) for r in profit_by_category if r["gross_profit"] > Decimal("0.00")],
            "has_data": any(r["gross_profit"] > Decimal("0.00") for r in profit_by_category),
        },
    }

    return {
        "kpis": {
            "total_revenue": total_revenue,
            "total_cogs": total_cogs,
            "gross_profit": gross_profit,
            "gross_margin_pct": gross_margin_pct,
            "units_sold": totals["units_sold"],
            "order_count": totals["order_count"],
        },
        "profit_by_category": profit_by_category,
        "profit_by_product": profit_ranked_products,
        "charts": charts,
        "has_data": totals["order_count"] > 0,
    }
