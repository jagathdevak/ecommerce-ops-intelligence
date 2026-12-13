"""
Operations Intelligence & Analytics Engine (Stage 3 & Stage 5).
Aggregates financial KPIs, category performance, fulfillment SLAs, inventory risk alerts,
recent order summaries, Overview payloads, and filtered Sales, Profitability, Orders,
Products/Categories, and Inventory Intelligence analytics.
"""

from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Avg, Count, DecimalField, DurationField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord, StockMovement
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


def get_orders_fulfilment_analytics(filters: dict | None = None) -> dict:
    """
    Computes filtered Orders & Fulfilment pipeline analytics (Milestone 4).
    Supports date_from, date_to, status, and customer segment filters.
    Returns strictly non-PII customer identifiers (customer_code, segment, region).
    """
    filters = filters or {}
    orders_qs = Order.objects.select_related("customer")

    date_from = filters.get("date_from")
    date_to = filters.get("date_to")
    status_filter = filters.get("status")
    segment_filter = filters.get("segment")

    if isinstance(date_from, date):
        orders_qs = orders_qs.filter(
            ordered_at__gte=timezone.make_aware(datetime.combine(date_from, time.min))
        )
    if isinstance(date_to, date):
        orders_qs = orders_qs.filter(
            ordered_at__lte=timezone.make_aware(datetime.combine(date_to, time.max))
        )
    if status_filter:
        orders_qs = orders_qs.filter(status=status_filter)
    if segment_filter:
        orders_qs = orders_qs.filter(customer__segment=segment_filter)

    total_orders = orders_qs.count()
    backlog_count = orders_qs.filter(
        status__in=(Order.Status.PENDING, Order.Status.PROCESSING)
    ).count()
    in_transit_count = orders_qs.filter(status=Order.Status.SHIPPED).count()
    delivered_qs = orders_qs.filter(status=Order.Status.DELIVERED)
    delivered_count = delivered_qs.count()

    delivered_with_ts = delivered_qs.filter(delivered_at__isnull=False).annotate(
        delivery_duration=ExpressionWrapper(
            F("delivered_at") - F("ordered_at"),
            output_field=DurationField(),
        )
    )
    avg_duration = delivered_with_ts.aggregate(avg_time=Avg("delivery_duration"))["avg_time"]
    avg_delivery_hours = round(avg_duration.total_seconds() / 3600, 1) if avg_duration else 0.0

    # Status pipeline breakdown
    status_label_map = dict(Order.Status.choices)
    status_rows = (
        orders_qs.values("status")
        .annotate(order_count=Count("id"))
        .order_by("-order_count", "status")
    )
    status_breakdown = []
    for row in status_rows:
        st = row["status"]
        cnt = row["order_count"]
        share_pct = (
            ((Decimal(cnt) / Decimal(total_orders)) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if total_orders > 0
            else Decimal("0.00")
        )
        status_breakdown.append(
            {
                "status": st,
                "status_label": status_label_map.get(st, st),
                "order_count": cnt,
                "share_pct": share_pct,
            }
        )

    # Daily order volume trend
    volume_rows = (
        orders_qs.annotate(order_date=TruncDate("ordered_at"))
        .values("order_date")
        .annotate(
            total_orders=Count("id"),
            delivered_orders=Count("id", filter=Q(status=Order.Status.DELIVERED)),
        )
        .order_by("order_date")
    )
    daily_volume = []
    for row in volume_rows:
        if row["order_date"] is not None:
            daily_volume.append(
                {
                    "date": row["order_date"].isoformat(),
                    "total_orders": row["total_orders"],
                    "delivered_orders": row["delivered_orders"],
                }
            )

    # Single-pass annotated non-PII order ledger (limit 25, zero N+1 queries)
    line_value_expr = ExpressionWrapper(
        F("items__quantity") * F("items__unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )
    ledger_qs = (
        orders_qs.annotate(
            item_units=Coalesce(Sum("items__quantity"), 0),
            order_value=Coalesce(Sum(line_value_expr), Decimal("0.00")),
        )
        .order_by("-ordered_at")[:25]
    )

    order_ledger = []
    for order in ledger_qs:
        sla_hours = None
        if order.delivered_at and order.ordered_at:
            sla_hours = round((order.delivered_at - order.ordered_at).total_seconds() / 3600, 1)
        order_ledger.append(
            {
                "order_number": order.order_number,
                "ordered_at": order.ordered_at,
                "delivered_at": order.delivered_at,
                "status": order.status,
                "status_label": order.get_status_display(),
                "customer_code": order.customer.customer_code,
                "segment": order.customer.segment,
                "segment_label": order.customer.get_segment_display(),
                "region": order.customer.region,
                "item_units": order.item_units,
                "order_value": _quantize_money(order.order_value),
                "sla_hours": sla_hours,
            }
        )

    charts = {
        "status_pipeline": {
            "labels": [r["status_label"] for r in status_breakdown],
            "counts": [r["order_count"] for r in status_breakdown],
            "has_data": len(status_breakdown) > 0,
        },
        "volume_trend": {
            "labels": [r["date"] for r in daily_volume],
            "total_orders": [r["total_orders"] for r in daily_volume],
            "delivered_orders": [r["delivered_orders"] for r in daily_volume],
            "has_data": len(daily_volume) > 0,
        },
    }

    return {
        "kpis": {
            "total_orders": total_orders,
            "backlog_count": backlog_count,
            "in_transit_count": in_transit_count,
            "delivered_count": delivered_count,
            "avg_delivery_hours": avg_delivery_hours,
        },
        "status_breakdown": status_breakdown,
        "daily_volume": daily_volume,
        "order_ledger": order_ledger,
        "charts": charts,
        "has_data": total_orders > 0,
    }


def get_products_categories_analytics(filters: dict | None = None) -> dict:
    """
    Computes SKU catalog, category performance, and supplier lead-time intelligence (Milestone 4).
    Aggregates OrderItem rollups separately by product_id to prevent join multiplication.
    """
    filters = filters or {}
    products_qs = Product.objects.select_related("category", "supplier", "inventory")

    category_slug = filters.get("category")
    supplier_id = filters.get("supplier")
    search_query = filters.get("q", "").strip()

    if category_slug:
        products_qs = products_qs.filter(category__slug=category_slug)
    if supplier_id:
        products_qs = products_qs.filter(supplier_id=supplier_id)
    if search_query:
        products_qs = products_qs.filter(
            Q(sku__icontains=search_query) | Q(name__icontains=search_query)
        )

    products = list(products_qs.order_by("sku"))
    product_ids = [p.id for p in products]

    line_rev_expr = ExpressionWrapper(
        F("quantity") * F("unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )
    line_cost_expr = ExpressionWrapper(
        F("quantity") * F("unit_cost_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    sales_by_product_id = {}
    if product_ids:
        sales_rows = (
            OrderItem.objects.filter(
                product_id__in=product_ids,
                order__status__in=VALID_ORDER_STATUSES,
            )
            .values("product_id")
            .annotate(
                units_sold=Coalesce(Sum("quantity"), 0),
                revenue=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
                cogs=Coalesce(Sum(line_cost_expr), Decimal("0.00")),
                order_count=Count("order_id", distinct=True),
            )
        )
        for row in sales_rows:
            sales_by_product_id[row["product_id"]] = row

    catalog_rows = []
    category_accumulator: dict[str, dict] = {}
    active_sku_count = 0
    total_catalog_revenue = Decimal("0.00")

    for prod in products:
        if prod.is_active:
            active_sku_count += 1
        sales = sales_by_product_id.get(prod.id, {})
        units_sold = sales.get("units_sold", 0)
        revenue = _quantize_money(sales.get("revenue", Decimal("0.00")))
        cogs = _quantize_money(sales.get("cogs", Decimal("0.00")))
        gross_profit = _quantize_money(revenue - cogs)
        margin_pct = _compute_margin_pct(revenue, gross_profit)
        total_catalog_revenue += revenue

        list_margin_pct = _compute_margin_pct(
            prod.selling_price, prod.selling_price - prod.unit_cost
        )
        on_hand = prod.inventory.quantity_on_hand if hasattr(prod, "inventory") else 0

        catalog_rows.append(
            {
                "sku": prod.sku,
                "name": prod.name,
                "category_name": prod.category.name,
                "category_slug": prod.category.slug,
                "supplier_name": prod.supplier.name,
                "lead_time_days": prod.supplier.lead_time_days,
                "reliability_score": prod.supplier.reliability_score,
                "unit_cost": prod.unit_cost,
                "selling_price": prod.selling_price,
                "list_margin_pct": list_margin_pct,
                "is_active": prod.is_active,
                "on_hand": on_hand,
                "units_sold": units_sold,
                "revenue": revenue,
                "gross_profit": gross_profit,
                "realized_margin_pct": margin_pct,
            }
        )

        cat_key = prod.category.slug
        if cat_key not in category_accumulator:
            category_accumulator[cat_key] = {
                "category_name": prod.category.name,
                "category_slug": cat_key,
                "sku_count": 0,
                "units_sold": 0,
                "revenue": Decimal("0.00"),
                "gross_profit": Decimal("0.00"),
            }
        category_accumulator[cat_key]["sku_count"] += 1
        category_accumulator[cat_key]["units_sold"] += units_sold
        category_accumulator[cat_key]["revenue"] += revenue
        category_accumulator[cat_key]["gross_profit"] += gross_profit

    category_summary = sorted(
        category_accumulator.values(),
        key=lambda r: (r["revenue"], r["category_name"]),
        reverse=True,
    )
    for cat_row in category_summary:
        cat_row["revenue"] = _quantize_money(cat_row["revenue"])
        cat_row["gross_profit"] = _quantize_money(cat_row["gross_profit"])
        cat_row["margin_pct"] = _compute_margin_pct(cat_row["revenue"], cat_row["gross_profit"])

    top_by_revenue = sorted(
        catalog_rows, key=lambda r: (r["revenue"], r["units_sold"], r["sku"]), reverse=True
    )[:6]
    top_by_units = sorted(
        catalog_rows, key=lambda r: (r["units_sold"], r["revenue"], r["sku"]), reverse=True
    )[:6]

    charts = {
        "category_comparison": {
            "labels": [r["category_name"] for r in category_summary],
            "revenue": [float(r["revenue"]) for r in category_summary],
            "gross_profit": [float(r["gross_profit"]) for r in category_summary],
            "has_data": len(category_summary) > 0,
        },
        "top_products_revenue": {
            "labels": [f"{r['sku']} — {r['name']}" for r in top_by_revenue],
            "revenue": [float(r["revenue"]) for r in top_by_revenue],
            "units": [r["units_sold"] for r in top_by_revenue],
            "has_data": len(top_by_revenue) > 0,
        },
    }

    return {
        "kpis": {
            "total_skus": len(catalog_rows),
            "active_skus": active_sku_count,
            "category_count": len(category_summary),
            "total_revenue": _quantize_money(total_catalog_revenue),
        },
        "category_summary": category_summary,
        "catalog_rows": catalog_rows,
        "top_by_revenue": top_by_revenue,
        "top_by_units": top_by_units,
        "charts": charts,
        "has_data": len(catalog_rows) > 0,
    }


def get_inventory_intelligence_analytics(filters: dict | None = None) -> dict:
    """
    Computes warehouse stock health, reorder deficits, inventory valuation,
    category stock distribution, and StockMovement audit history (Milestone 4).
    """
    filters = filters or {}
    records_qs = InventoryRecord.objects.select_related(
        "product", "product__category", "product__supplier"
    ).filter(product__is_active=True)

    category_slug = filters.get("category")
    stock_status = filters.get("stock_status")
    search_query = filters.get("q", "").strip()

    if category_slug:
        records_qs = records_qs.filter(product__category__slug=category_slug)
    if search_query:
        records_qs = records_qs.filter(
            Q(product__sku__icontains=search_query) | Q(product__name__icontains=search_query)
        )
    if stock_status == "OUT":
        records_qs = records_qs.filter(quantity_on_hand=0)
    elif stock_status == "LOW":
        records_qs = records_qs.filter(quantity_on_hand__lte=F("reorder_point"))
    elif stock_status == "HEALTHY":
        records_qs = records_qs.filter(quantity_on_hand__gt=F("reorder_point"))

    records = list(records_qs.order_by("quantity_on_hand", "product__sku"))

    total_units_on_hand = 0
    total_stock_value = Decimal("0.00")
    low_stock_count = 0
    out_of_stock_count = 0

    category_stock_map: dict[str, dict] = {}
    inventory_rows = []

    for rec in records:
        prod = rec.product
        on_hand = rec.quantity_on_hand
        rop = rec.reorder_point
        safety = rec.safety_stock
        is_out = on_hand == 0
        is_low = on_hand <= rop
        deficit = max(0, rop - on_hand)
        stock_value = _quantize_money(Decimal(on_hand) * prod.unit_cost)

        total_units_on_hand += on_hand
        total_stock_value += stock_value
        if is_out:
            out_of_stock_count += 1
        if is_low:
            low_stock_count += 1

        status_code = "OUT" if is_out else ("LOW" if is_low else "HEALTHY")
        status_label = (
            "Out of Stock" if is_out else ("Reorder Alert" if is_low else "Healthy Buffer")
        )

        inventory_rows.append(
            {
                "sku": prod.sku,
                "product_name": prod.name,
                "category_name": prod.category.name,
                "supplier_name": prod.supplier.name,
                "lead_time_days": prod.supplier.lead_time_days,
                "quantity_on_hand": on_hand,
                "reorder_point": rop,
                "safety_stock": safety,
                "deficit": deficit,
                "stock_value": stock_value,
                "status_code": status_code,
                "status_label": status_label,
                "last_restocked_at": rec.last_restocked_at,
            }
        )

        cat_name = prod.category.name
        if cat_name not in category_stock_map:
            category_stock_map[cat_name] = {
                "category_name": cat_name,
                "sku_count": 0,
                "units_on_hand": 0,
                "stock_value": Decimal("0.00"),
            }
        category_stock_map[cat_name]["sku_count"] += 1
        category_stock_map[cat_name]["units_on_hand"] += on_hand
        category_stock_map[cat_name]["stock_value"] += stock_value

    category_distribution = sorted(
        category_stock_map.values(),
        key=lambda r: (r["units_on_hand"], r["category_name"]),
        reverse=True,
    )
    for item in category_distribution:
        item["stock_value"] = _quantize_money(item["stock_value"])

    # StockMovement audit breakdown (filtered by category/search if provided)
    movements_qs = StockMovement.objects.select_related("product", "product__category")
    if category_slug:
        movements_qs = movements_qs.filter(product__category__slug=category_slug)
    if search_query:
        movements_qs = movements_qs.filter(
            Q(product__sku__icontains=search_query) | Q(product__name__icontains=search_query)
        )

    movement_label_map = dict(StockMovement.MovementType.choices)
    movement_rows = (
        movements_qs.values("movement_type")
        .annotate(
            event_count=Count("id"),
            net_units=Coalesce(Sum("quantity_delta"), 0),
        )
        .order_by("-event_count", "movement_type")
    )
    movement_summary = [
        {
            "movement_type": row["movement_type"],
            "movement_label": movement_label_map.get(row["movement_type"], row["movement_type"]),
            "event_count": row["event_count"],
            "net_units": row["net_units"],
        }
        for row in movement_rows
    ]

    recent_movements = [
        {
            "sku": mv.product.sku,
            "product_name": mv.product.name,
            "movement_type": mv.movement_type,
            "movement_label": mv.get_movement_type_display(),
            "quantity_delta": mv.quantity_delta,
            "reference_code": mv.reference_code or "—",
            "notes": mv.notes,
            "recorded_at": mv.recorded_at,
        }
        for mv in movements_qs.order_by("-recorded_at")[:12]
    ]

    charts = {
        "stock_vs_rop": {
            "labels": [r["sku"] for r in inventory_rows],
            "on_hand": [r["quantity_on_hand"] for r in inventory_rows],
            "reorder_point": [r["reorder_point"] for r in inventory_rows],
            "safety_stock": [r["safety_stock"] for r in inventory_rows],
            "has_data": len(inventory_rows) > 0,
        },
        "category_stock": {
            "labels": [r["category_name"] for r in category_distribution],
            "units": [r["units_on_hand"] for r in category_distribution],
            "has_data": len(category_distribution) > 0,
        },
    }

    return {
        "kpis": {
            "tracked_skus": len(inventory_rows),
            "total_units_on_hand": total_units_on_hand,
            "total_stock_value": _quantize_money(total_stock_value),
            "low_stock_count": low_stock_count,
            "out_of_stock_count": out_of_stock_count,
        },
        "inventory_rows": inventory_rows,
        "category_distribution": category_distribution,
        "movement_summary": movement_summary,
        "recent_movements": recent_movements,
        "charts": charts,
        "has_data": len(inventory_rows) > 0,
    }


def get_customers_segments_analytics(filters: dict | None = None) -> dict:
    """
    Computes non-PII Customers & Segments cohort intelligence (Milestone 5).
    Supports segment and region filters. Aggregates Order and OrderItem rollups
    separately by customer_id to prevent Cartesian join duplication.
    Never exposes full_name or email.
    """
    filters = filters or {}
    customers_qs = Customer.objects.all()

    segment_filter = filters.get("segment")
    region_filter = filters.get("region")

    if segment_filter:
        customers_qs = customers_qs.filter(segment=segment_filter)
    if region_filter:
        customers_qs = customers_qs.filter(region=region_filter)

    customers = list(customers_qs.order_by("customer_code"))
    customer_ids = [c.id for c in customers]

    line_rev_expr = ExpressionWrapper(
        F("quantity") * F("unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    stats_by_customer_id: dict[int, dict] = {}
    if customer_ids:
        valid_item_rows = (
            OrderItem.objects.filter(
                order__customer_id__in=customer_ids,
                order__status__in=VALID_ORDER_STATUSES,
            )
            .values(customer_id=F("order__customer_id"))
            .annotate(
                valid_orders=Count("order_id", distinct=True),
                units_purchased=Coalesce(Sum("quantity"), 0),
                total_spend=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
            )
        )
        for row in valid_item_rows:
            stats_by_customer_id[row["customer_id"]] = row

    segment_label_map = dict(Customer.Segment.choices)
    segment_acc: dict[str, dict] = {}
    region_acc: dict[str, dict] = {}
    cohort_rows = []

    total_valid_orders = 0
    total_valid_revenue = Decimal("0.00")
    active_buyer_count = 0

    for cust in customers:
        stats = stats_by_customer_id.get(cust.id, {})
        valid_orders = stats.get("valid_orders", 0)
        units_purchased = stats.get("units_purchased", 0)
        total_spend = _quantize_money(stats.get("total_spend", Decimal("0.00")))
        avg_order_value = (
            _quantize_money(total_spend / Decimal(valid_orders))
            if valid_orders > 0
            else Decimal("0.00")
        )

        if valid_orders > 0:
            active_buyer_count += 1
        total_valid_orders += valid_orders
        total_valid_revenue += total_spend

        seg_code = cust.segment
        seg_label = segment_label_map.get(seg_code, seg_code)
        if seg_code not in segment_acc:
            segment_acc[seg_code] = {
                "segment": seg_code,
                "segment_label": seg_label,
                "customer_count": 0,
                "valid_orders": 0,
                "units_purchased": 0,
                "revenue": Decimal("0.00"),
            }
        segment_acc[seg_code]["customer_count"] += 1
        segment_acc[seg_code]["valid_orders"] += valid_orders
        segment_acc[seg_code]["units_purchased"] += units_purchased
        segment_acc[seg_code]["revenue"] += total_spend

        reg_name = cust.region
        if reg_name not in region_acc:
            region_acc[reg_name] = {
                "region": reg_name,
                "customer_count": 0,
                "valid_orders": 0,
                "revenue": Decimal("0.00"),
            }
        region_acc[reg_name]["customer_count"] += 1
        region_acc[reg_name]["valid_orders"] += valid_orders
        region_acc[reg_name]["revenue"] += total_spend

        cohort_rows.append(
            {
                "customer_code": cust.customer_code,
                "segment": seg_code,
                "segment_label": seg_label,
                "region": reg_name,
                "valid_orders": valid_orders,
                "units_purchased": units_purchased,
                "total_spend": total_spend,
                "avg_order_value": avg_order_value,
            }
        )

    total_customers = len(customers)
    total_valid_revenue = _quantize_money(total_valid_revenue)
    avg_revenue_per_customer = (
        _quantize_money(total_valid_revenue / Decimal(total_customers))
        if total_customers > 0
        else Decimal("0.00")
    )

    segment_breakdown = sorted(
        segment_acc.values(),
        key=lambda r: (r["revenue"], r["customer_count"], r["segment"]),
        reverse=True,
    )
    for seg_row in segment_breakdown:
        seg_row["revenue"] = _quantize_money(seg_row["revenue"])
        seg_row["avg_spend_per_customer"] = (
            _quantize_money(seg_row["revenue"] / Decimal(seg_row["customer_count"]))
            if seg_row["customer_count"] > 0
            else Decimal("0.00")
        )
        seg_row["revenue_share_pct"] = (
            ((seg_row["revenue"] / total_valid_revenue) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if total_valid_revenue > Decimal("0.00")
            else Decimal("0.00")
        )

    region_breakdown = sorted(
        region_acc.values(),
        key=lambda r: (r["revenue"], r["customer_count"], r["region"]),
        reverse=True,
    )
    for reg_row in region_breakdown:
        reg_row["revenue"] = _quantize_money(reg_row["revenue"])
        reg_row["customer_share_pct"] = (
            ((Decimal(reg_row["customer_count"]) / Decimal(total_customers)) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if total_customers > 0
            else Decimal("0.00")
        )

    cohort_ranked = sorted(
        cohort_rows,
        key=lambda r: (r["total_spend"], r["valid_orders"], r["customer_code"]),
        reverse=True,
    )

    charts = {
        "segment_revenue": {
            "labels": [r["segment_label"] for r in segment_breakdown],
            "revenue": [float(r["revenue"]) for r in segment_breakdown],
            "customers": [r["customer_count"] for r in segment_breakdown],
            "has_data": len(segment_breakdown) > 0,
        },
        "region_distribution": {
            "labels": [r["region"] for r in region_breakdown],
            "customers": [r["customer_count"] for r in region_breakdown],
            "revenue": [float(r["revenue"]) for r in region_breakdown],
            "has_data": len(region_breakdown) > 0,
        },
    }

    return {
        "kpis": {
            "total_customers": total_customers,
            "active_buyers": active_buyer_count,
            "valid_orders": total_valid_orders,
            "total_revenue": total_valid_revenue,
            "avg_revenue_per_customer": avg_revenue_per_customer,
        },
        "segment_breakdown": segment_breakdown,
        "region_breakdown": region_breakdown,
        "cohort_rows": cohort_ranked,
        "charts": charts,
        "has_data": total_customers > 0,
    }


def get_returns_analysis_analytics(filters: dict | None = None) -> dict:
    """
    Computes product, category, and order-level return rates backed strictly by
    recorded RETURNED orders (Milestone 5).
    Excludes CANCELLED orders from return-rate denominators and flags small sample sizes (< 10 units).
    Never exposes customer PII.
    """
    filters = filters or {}
    non_cancelled_items = _build_filtered_order_item_queryset(filters, valid_only=False).exclude(
        order__status=Order.Status.CANCELLED
    )
    returned_items = non_cancelled_items.filter(order__status=Order.Status.RETURNED)

    line_rev_expr = ExpressionWrapper(
        F("quantity") * F("unit_price_at_sale"),
        output_field=DecimalField_high_precision(),
    )

    overall_non_cancelled = non_cancelled_items.aggregate(
        non_cancelled_orders=Count("order_id", distinct=True),
        non_cancelled_units=Coalesce(Sum("quantity"), 0),
    )
    overall_returned = returned_items.aggregate(
        returned_orders=Count("order_id", distinct=True),
        returned_units=Coalesce(Sum("quantity"), 0),
        returned_value=Coalesce(Sum(line_rev_expr), Decimal("0.00")),
    )

    non_cancelled_orders = overall_non_cancelled["non_cancelled_orders"]
    non_cancelled_units = overall_non_cancelled["non_cancelled_units"]
    returned_orders = overall_returned["returned_orders"]
    returned_units = overall_returned["returned_units"]
    returned_value = _quantize_money(overall_returned["returned_value"])

    order_return_rate_pct = (
        ((Decimal(returned_orders) / Decimal(non_cancelled_orders)) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if non_cancelled_orders > 0
        else Decimal("0.00")
    )
    unit_return_rate_pct = (
        ((Decimal(returned_units) / Decimal(non_cancelled_units)) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if non_cancelled_units > 0
        else Decimal("0.00")
    )

    # Category return breakdown
    cat_rows = (
        non_cancelled_items.values(
            category_name=F("product__category__name"),
            category_slug=F("product__category__slug"),
        )
        .annotate(
            non_cancelled_units=Coalesce(Sum("quantity"), 0),
            returned_units=Coalesce(
                Sum("quantity", filter=Q(order__status=Order.Status.RETURNED)), 0
            ),
            returned_orders=Count(
                "order_id", filter=Q(order__status=Order.Status.RETURNED), distinct=True
            ),
            returned_value=Coalesce(
                Sum(line_rev_expr, filter=Q(order__status=Order.Status.RETURNED)),
                Decimal("0.00"),
            ),
        )
        .order_by("-returned_units", "category_name")
    )
    category_returns = []
    for row in cat_rows:
        nc_units = row["non_cancelled_units"]
        ret_units = row["returned_units"]
        ret_rate = (
            ((Decimal(ret_units) / Decimal(nc_units)) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if nc_units > 0
            else Decimal("0.00")
        )
        category_returns.append(
            {
                "category_name": row["category_name"],
                "category_slug": row["category_slug"],
                "non_cancelled_units": nc_units,
                "returned_units": ret_units,
                "returned_orders": row["returned_orders"],
                "returned_value": _quantize_money(row["returned_value"]),
                "return_rate_pct": ret_rate,
                "is_small_sample": nc_units < 10,
            }
        )

    # Product return breakdown
    prod_rows = (
        non_cancelled_items.values(
            sku=F("product__sku"),
            product_name=F("product__name"),
            category_name=F("product__category__name"),
        )
        .annotate(
            non_cancelled_units=Coalesce(Sum("quantity"), 0),
            returned_units=Coalesce(
                Sum("quantity", filter=Q(order__status=Order.Status.RETURNED)), 0
            ),
            returned_orders=Count(
                "order_id", filter=Q(order__status=Order.Status.RETURNED), distinct=True
            ),
            returned_value=Coalesce(
                Sum(line_rev_expr, filter=Q(order__status=Order.Status.RETURNED)),
                Decimal("0.00"),
            ),
        )
        .order_by("-returned_units", "-non_cancelled_units", "sku")
    )
    product_returns = []
    for row in prod_rows:
        nc_units = row["non_cancelled_units"]
        ret_units = row["returned_units"]
        ret_rate = (
            ((Decimal(ret_units) / Decimal(nc_units)) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if nc_units > 0
            else Decimal("0.00")
        )
        product_returns.append(
            {
                "sku": row["sku"],
                "product_name": row["product_name"],
                "category_name": row["category_name"],
                "non_cancelled_units": nc_units,
                "returned_units": ret_units,
                "returned_orders": row["returned_orders"],
                "returned_value": _quantize_money(row["returned_value"]),
                "return_rate_pct": ret_rate,
                "is_small_sample": nc_units < 10,
            }
        )

    # Recorded RETURNED orders ledger (non-PII, matching active filters)
    returned_order_ids = list(
        returned_items.values_list("order_id", flat=True).distinct()
    )
    returned_orders_ledger = []
    if returned_order_ids:
        ret_orders_qs = (
            Order.objects.select_related("customer")
            .filter(id__in=returned_order_ids)
            .annotate(
                item_units=Coalesce(Sum("items__quantity"), 0),
                order_value=Coalesce(
                    Sum(
                        ExpressionWrapper(
                            F("items__quantity") * F("items__unit_price_at_sale"),
                            output_field=DecimalField_high_precision(),
                        )
                    ),
                    Decimal("0.00"),
                ),
            )
            .order_by("-ordered_at")[:25]
        )
        for ord_obj in ret_orders_qs:
            returned_orders_ledger.append(
                {
                    "order_number": ord_obj.order_number,
                    "ordered_at": ord_obj.ordered_at,
                    "customer_code": ord_obj.customer.customer_code,
                    "segment": ord_obj.customer.segment,
                    "region": ord_obj.customer.region,
                    "item_units": ord_obj.item_units,
                    "order_value": _quantize_money(ord_obj.order_value),
                }
            )

    charts = {
        "category_return_rate": {
            "labels": [r["category_name"] for r in category_returns],
            "return_rate_pct": [float(r["return_rate_pct"]) for r in category_returns],
            "returned_units": [r["returned_units"] for r in category_returns],
            "has_data": len(category_returns) > 0,
        },
        "product_return_rate": {
            "labels": [f"{r['sku']} — {r['product_name']}" for r in product_returns],
            "return_rate_pct": [float(r["return_rate_pct"]) for r in product_returns],
            "returned_units": [r["returned_units"] for r in product_returns],
            "has_data": len(product_returns) > 0,
        },
    }

    return {
        "kpis": {
            "returned_orders": returned_orders,
            "non_cancelled_orders": non_cancelled_orders,
            "order_return_rate_pct": order_return_rate_pct,
            "returned_units": returned_units,
            "unit_return_rate_pct": unit_return_rate_pct,
            "returned_value": returned_value,
        },
        "category_returns": category_returns,
        "product_returns": product_returns,
        "returned_orders_ledger": returned_orders_ledger,
        "charts": charts,
        "has_data": non_cancelled_orders > 0,
    }
