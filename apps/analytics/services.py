"""
Operations Intelligence & Analytics Engine (Stage 3: Muscles).
Aggregates financial KPIs, category performance, fulfillment SLAs, and inventory risk alerts.
"""

from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce

from apps.inventory.services import get_low_stock_items
from apps.orders.models import Customer, Order, OrderItem


VALID_ORDER_STATUSES = (
    Order.Status.PENDING,
    Order.Status.PROCESSING,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
)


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

    revenue: Decimal = totals["total_revenue"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    cogs: Decimal = totals["total_cogs"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    gross_profit: Decimal = (revenue - cogs).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if revenue > Decimal("0.00"):
        margin_pct = ((gross_profit / revenue) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        margin_pct = Decimal("0.00")

    order_count = valid_orders.count()
    avg_order_value = (
        (revenue / Decimal(order_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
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


def DecimalField_high_precision():
    from django.db.models import DecimalField

    return DecimalField(max_digits=14, decimal_places=2)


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
        rev = row["revenue"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        profit = (rev - row["cogs"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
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
    """Returns customer count and valid order count grouped by customer segment."""
    return list(
        Customer.objects.values("segment")
        .annotate(customer_count=Count("id", distinct=True))
        .order_by("segment")
    )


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