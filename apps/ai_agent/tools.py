"""
Read-Only Business Tool Registry for the Operations Intelligence Agent (Stage 4B).
Every tool strictly reads from existing services or Django ORM aggregations—never mutating state.
"""

import re
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce

from apps.analytics.services import (
    VALID_ORDER_STATUSES,
    get_category_performance,
    get_financial_kpis,
    get_fulfillment_sla_metrics,
)
from apps.inventory.models import InventoryRecord
from apps.inventory.services import get_low_stock_items
from apps.orders.models import Customer, Order, OrderItem


SKU_PATTERN = re.compile(r"^[A-Za-z0-9\-_]{2,40}$")


class ToolValidationError(ValueError):
    """Raised when an invalid or unsafe argument is passed to an agent tool."""


def _validate_positive_int(value, field_name: str, max_val: int = 50) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > max_val:
        raise ToolValidationError(
            f"Invalid '{field_name}': must be an integer between 1 and {max_val}."
        )
    return value


def _validate_sku(sku: str | None) -> str | None:
    if sku is None:
        return None
    if not isinstance(sku, str) or not SKU_PATTERN.match(sku.strip()):
        raise ToolValidationError(
            "Invalid 'sku': must be 2-40 alphanumeric characters, hyphens, or underscores."
        )
    return sku.strip().upper()


def tool_get_sales_and_revenue() -> dict:
    """Tool 1: Summarizes total sales, revenue, gross profit, margin %, and category breakdown."""
    kpis = get_financial_kpis()
    categories = get_category_performance()
    return {
        "tool": "get_sales_and_revenue",
        "has_data": kpis["order_count"] > 0,
        "financials": kpis,
        "categories": categories,
    }


def tool_get_order_status_summary() -> dict:
    """Tool 2: Counts orders across every lifecycle status plus average delivery SLA hours."""
    total_orders = Order.objects.count()
    status_rows = (
        Order.objects.values("status")
        .annotate(count=Count("id"))
        .order_by("status")
    )
    counts_by_status = {row["status"]: row["count"] for row in status_rows}
    sla = get_fulfillment_sla_metrics()

    return {
        "tool": "get_order_status_summary",
        "has_data": total_orders > 0,
        "total_orders": total_orders,
        "counts_by_status": counts_by_status,
        "sla": sla,
    }


def tool_get_top_selling_products(limit: int = 5) -> dict:
    """Tool 3: Ranks active products by valid units sold and total revenue."""
    clean_limit = _validate_positive_int(limit, "limit", max_val=25)

    valid_items = OrderItem.objects.filter(order__status__in=VALID_ORDER_STATUSES)
    rows = (
        valid_items.values(
            sku=F("product__sku"),
            name=F("product__name"),
            category=F("product__category__name"),
        )
        .annotate(
            units_sold=Coalesce(Sum("quantity"), 0),
            revenue=Coalesce(
                Sum(
                    ExpressionWrapper(
                        F("quantity") * F("unit_price_at_sale"),
                        output_field=DecimalField(max_digits=14, decimal_places=2),
                    )
                ),
                Decimal("0.00"),
            ),
        )
        .order_by("-units_sold", "-revenue")[:clean_limit]
    )

    products = [
        {
            "sku": r["sku"],
            "name": r["name"],
            "category": r["category"],
            "units_sold": r["units_sold"],
            "revenue": r["revenue"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        }
        for r in rows
    ]

    return {
        "tool": "get_top_selling_products",
        "has_data": len(products) > 0,
        "limit": clean_limit,
        "products": products,
    }


def tool_get_low_stock_products() -> dict:
    """Tool 4: Lists active products at or below reorder_point with restock deficit calculation."""
    total_records = InventoryRecord.objects.filter(product__is_active=True).count()
    low_items = list(get_low_stock_items())

    alerts = [
        {
            "sku": rec.product.sku,
            "name": rec.product.name,
            "quantity_on_hand": rec.quantity_on_hand,
            "reorder_point": rec.reorder_point,
            "safety_stock": rec.safety_stock,
            "deficit": max(0, rec.reorder_point - rec.quantity_on_hand),
            "supplier_name": rec.product.supplier.name,
            "lead_time_days": rec.product.supplier.lead_time_days,
        }
        for rec in low_items
    ]

    return {
        "tool": "get_low_stock_products",
        "has_inventory_records": total_records > 0,
        "low_stock_count": len(alerts),
        "alerts": alerts,
    }


def tool_get_inventory_levels(sku: str | None = None) -> dict:
    """Tool 5: Checks current stock levels for all active SKUs or a specific validated SKU."""
    clean_sku = _validate_sku(sku)

    qs = InventoryRecord.objects.select_related("product", "product__category").filter(
        product__is_active=True
    )
    if clean_sku:
        qs = qs.filter(product__sku=clean_sku)

    records = [
        {
            "sku": rec.product.sku,
            "name": rec.product.name,
            "category": rec.product.category.name,
            "quantity_on_hand": rec.quantity_on_hand,
            "reorder_point": rec.reorder_point,
            "is_low_stock": rec.quantity_on_hand <= rec.reorder_point,
        }
        for rec in qs.order_by("product__sku")
    ]

    return {
        "tool": "get_inventory_levels",
        "queried_sku": clean_sku,
        "has_data": len(records) > 0,
        "total_skus": len(records),
        "total_units_on_hand": sum(r["quantity_on_hand"] for r in records),
        "records": records,
    }


def tool_get_product_return_rates() -> dict:
    """Tool 6: Calculates return rate % per SKU from RETURNED vs non-cancelled orders."""
    non_cancelled = OrderItem.objects.exclude(order__status=Order.Status.CANCELLED)
    rows = (
        non_cancelled.values(sku=F("product__sku"), name=F("product__name"))
        .annotate(
            total_ordered_units=Coalesce(Sum("quantity"), 0),
            returned_units=Coalesce(
                Sum("quantity", filter=Q(order__status=Order.Status.RETURNED)),
                0,
            ),
        )
        .filter(total_ordered_units__gt=0)
        .order_by("-returned_units", "sku")
    )

    items = []
    total_returned = 0
    for r in rows:
        ret = r["returned_units"]
        tot = r["total_ordered_units"]
        total_returned += ret
        rate = ((Decimal(ret) / Decimal(tot)) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        items.append(
            {
                "sku": r["sku"],
                "name": r["name"],
                "total_ordered_units": tot,
                "returned_units": ret,
                "return_rate_pct": rate,
            }
        )

    return {
        "tool": "get_product_return_rates",
        "has_order_data": len(items) > 0,
        "total_returned_units": total_returned,
        "products": items,
    }


def tool_get_customer_summary() -> dict:
    """Tool 7: Summarizes non-PII customer distribution across segments and regions."""
    total_customers = Customer.objects.count()
    segments = list(
        Customer.objects.values("segment")
        .annotate(count=Count("id"))
        .order_by("-count", "segment")
    )
    regions = list(
        Customer.objects.values("region")
        .annotate(count=Count("id"))
        .order_by("-count", "region")
    )

    return {
        "tool": "get_customer_summary",
        "has_data": total_customers > 0,
        "total_customers": total_customers,
        "by_segment": segments,
        "by_region": regions,
    }


TOOL_REGISTRY = {
    "get_sales_and_revenue": tool_get_sales_and_revenue,
    "get_order_status_summary": tool_get_order_status_summary,
    "get_top_selling_products": tool_get_top_selling_products,
    "get_low_stock_products": tool_get_low_stock_products,
    "get_inventory_levels": tool_get_inventory_levels,
    "get_product_return_rates": tool_get_product_return_rates,
    "get_customer_summary": tool_get_customer_summary,
}