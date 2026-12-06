"""
Deterministic Response Generator for the Operations Intelligence Agent (Stage 4B).
Formats structured tool outputs into clear business briefings without inventing numbers.
"""

SUPPORTED_TOPICS_HELP = (
    "I can currently answer read-only questions about:\n"
    "1. Total sales, revenue, COGS, and gross profit margins\n"
    "2. Order counts, fulfillment status breakdown, and delivery SLA hours\n"
    "3. Top-selling products (e.g., 'What are the top 3 selling products?')\n"
    "4. Low-stock products and reorder deficits\n"
    "5. Current inventory levels (all products or a specific SKU like 'SKU-MSE-101')\n"
    "6. Product return rates\n"
    "7. Customer segment and regional distribution"
)


def format_fallback_response(reason: str, matched_tools: list[str] | None = None) -> str:
    """Builds a transparent fallback response for ambiguous, unsupported, or invalid queries."""
    lines = [reason]
    if matched_tools and len(matched_tools) > 1:
        lines.append(
            "Please ask about one specific metric at a time so I can give an exact report."
        )
    lines.append("")
    lines.append(SUPPORTED_TOPICS_HELP)
    return "\n".join(lines)


def format_tool_response(tool_name: str, result: dict) -> str:
    """Dispatches structured tool dictionaries to their corresponding text formatter."""
    formatters = {
        "get_sales_and_revenue": _fmt_sales_and_revenue,
        "get_order_status_summary": _fmt_order_status_summary,
        "get_top_selling_products": _fmt_top_selling_products,
        "get_low_stock_products": _fmt_low_stock_products,
        "get_inventory_levels": _fmt_inventory_levels,
        "get_product_return_rates": _fmt_product_return_rates,
        "get_customer_summary": _fmt_customer_summary,
    }
    formatter = formatters.get(tool_name)
    if not formatter:
        return format_fallback_response(f"No formatter registered for tool '{tool_name}'.")
    return formatter(result)


def _fmt_sales_and_revenue(data: dict) -> str:
    if not data.get("has_data"):
        return "No valid order records are available in the database yet, so total revenue is $0.00."

    fin = data["financials"]
    lines = [
        "Sales & Financial Performance Summary:",
        f"- Valid Orders: {fin['order_count']} ({fin['units_sold']} units sold)",
        f"- Total Revenue: ${fin['total_revenue']}",
        f"- Total COGS: ${fin['total_cogs']}",
        f"- Gross Profit: ${fin['gross_profit']} ({fin['gross_margin_pct']}% margin)",
        f"- Average Order Value: ${fin['avg_order_value']}",
    ]
    if data.get("categories"):
        lines.append("Category Breakdown:")
        for cat in data["categories"]:
            lines.append(
                f"  * {cat['category_name']}: ${cat['revenue']} revenue "
                f"({cat['units_sold']} units, ${cat['gross_profit']} profit)"
            )
    return "\n".join(lines)


def _fmt_order_status_summary(data: dict) -> str:
    if not data.get("has_data"):
        return "There are currently 0 orders recorded in the database."

    sla = data["sla"]
    lines = [
        f"Order Status & Fulfillment Summary (Total Orders: {data['total_orders']}):",
    ]
    for status, count in data["counts_by_status"].items():
        lines.append(f"- {status}: {count}")
    lines.append(f"- Open Fulfillment Backlog (Pending/Processing): {sla['backlog_count']}")
    lines.append(
        f"- Average Delivery Time: {sla['avg_delivery_hours']} hours "
        f"(across {sla['delivered_count']} delivered orders)"
    )
    return "\n".join(lines)


def _fmt_top_selling_products(data: dict) -> str:
    if not data.get("has_data"):
        return "No valid product sales data is available yet to rank top-selling products."

    lines = [f"Top Selling Products (Top {len(data['products'])}):"]
    for idx, prod in enumerate(data["products"], start=1):
        lines.append(
            f"{idx}. [{prod['sku']}] {prod['name']} ({prod['category']}) — "
            f"{prod['units_sold']} units sold, ${prod['revenue']} revenue"
        )
    return "\n".join(lines)


def _fmt_low_stock_products(data: dict) -> str:
    if not data.get("has_inventory_records"):
        return "No inventory records exist in the database yet to evaluate low-stock risks."

    if data["low_stock_count"] == 0:
        return "All active products are currently above their reorder points (0 low-stock alerts)."

    lines = [f"Low-Stock Reorder Alerts ({data['low_stock_count']} SKU(s) at or below reorder point):"]
    for item in data["alerts"]:
        lines.append(
            f"- [{item['sku']}] {item['name']}: {item['quantity_on_hand']} on hand "
            f"(reorder point: {item['reorder_point']}, deficit: {item['deficit']} units) "
            f"— Supplier: {item['supplier_name']} ({item['lead_time_days']}d lead time)"
        )
    return "\n".join(lines)


def _fmt_inventory_levels(data: dict) -> str:
    queried_sku = data.get("queried_sku")
    if not data.get("has_data"):
        if queried_sku:
            return f"No active inventory record was found for SKU '{queried_sku}'."
        return "No active inventory records are currently stored in the database."

    lines = [
        f"Current Inventory Levels ({data['total_skus']} SKU(s), "
        f"{data['total_units_on_hand']} total units on hand):"
    ]
    for rec in data["records"]:
        flag = " [LOW STOCK]" if rec["is_low_stock"] else ""
        lines.append(
            f"- [{rec['sku']}] {rec['name']} ({rec['category']}): "
            f"{rec['quantity_on_hand']} units (reorder point: {rec['reorder_point']}){flag}"
        )
    return "\n".join(lines)


def _fmt_product_return_rates(data: dict) -> str:
    if not data.get("has_order_data"):
        return "No non-cancelled order data is available yet to calculate product return rates."

    if data["total_returned_units"] == 0:
        return (
            "Across all active order history, 0 units have been returned "
            "(0.00% return rate across all products)."
        )

    lines = [f"Product Return Rate Summary (Total Returned Units: {data['total_returned_units']}):"]
    for item in data["products"]:
        lines.append(
            f"- [{item['sku']}] {item['name']}: {item['returned_units']}/"
            f"{item['total_ordered_units']} units returned ({item['return_rate_pct']}%)"
        )
    return "\n".join(lines)


def _fmt_customer_summary(data: dict) -> str:
    if not data.get("has_data"):
        return "There are currently 0 customer profiles recorded in the database."

    lines = [f"Customer Distribution Summary (Total Customers: {data['total_customers']}):"]
    lines.append("By Segment:")
    for seg in data["by_segment"]:
        lines.append(f"  * {seg['segment']}: {seg['count']}")
    lines.append("By Region:")
    for reg in data["by_region"]:
        lines.append(f"  * {reg['region']}: {reg['count']}")
    return "\n".join(lines)