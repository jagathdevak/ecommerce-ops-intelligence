"""
Transparent Rule-Based Intent Recognizer & Argument Extractor (Stage 4B).
Maps natural-language business questions to registered read-only tools and detects ambiguity.
"""

from dataclasses import dataclass, field
import re


SKU_EXTRACT_PATTERN = re.compile(r"\b(SKU-[A-Za-z0-9\-_]{2,30})\b", re.IGNORECASE)
TOP_N_PATTERN = re.compile(r"\btop\s+(\d{1,2})\b", re.IGNORECASE)
TOP_SELLING_REGEX = re.compile(
    r"\b(top|best|highest)\s+(\d{1,2}\s+)?(selling|popular|products)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class IntentMatch:
    """Structured result of intent classification."""

    status: str  # "MATCHED", "AMBIGUOUS", or "UNSUPPORTED"
    tool_name: str | None = None
    arguments: dict = field(default_factory=dict)
    matched_tools: list[str] = field(default_factory=list)
    reason: str = ""


# Each entry maps a tool name to weighted trigger phrases (longer/more specific phrases score higher)
INTENT_RULES: dict[str, tuple[str, ...]] = {
    "get_sales_and_revenue": (
        "total sales",
        "revenue",
        "gross profit",
        "profit margin",
        "margin",
        "earnings",
        "sales performance",
        "how much did we sell",
    ),
    "get_order_status_summary": (
        "order status",
        "order count",
        "how many orders",
        "orders summary",
        "pending orders",
        "delivered orders",
        "fulfillment",
        "sla",
        "delivery time",
    ),
    "get_top_selling_products": (
        "top selling",
        "top-selling",
        "best selling",
        "best-selling",
        "most popular",
        "highest selling",
        "top products",
    ),
    "get_low_stock_products": (
        "low stock",
        "low-stock",
        "reorder",
        "running low",
        "out of stock",
        "stock alert",
        "shortage",
        "restock",
    ),
    "get_inventory_levels": (
        "inventory level",
        "inventory levels",
        "current inventory",
        "current stock",
        "stock level",
        "stock levels",
        "how much stock",
        "on hand",
        "warehouse stock",
    ),
    "get_product_return_rates": (
        "return rate",
        "return rates",
        "returned products",
        "most returned",
        "returns",
        "refund rate",
    ),
    "get_customer_summary": (
        "customer segment",
        "customer segments",
        "customer region",
        "customer regions",
        "customers summary",
        "customer breakdown",
        "how many customers",
        "customer distribution",
    ),
}


def recognize_intent(question: str) -> IntentMatch:
    """
    Scores the user's question against INTENT_RULES and extracts safe tool parameters.
    Flags ambiguous queries when two or more distinct tools tie for the highest score.
    """
    if not isinstance(question, str) or not question.strip():
        return IntentMatch(
            status="UNSUPPORTED",
            reason="Empty or invalid question provided.",
        )

    normalized = " ".join(question.lower().strip().split())

    # Extract optional SKU parameter (e.g., "Check inventory for SKU-MSE-101")
    sku_match = SKU_EXTRACT_PATTERN.search(question)
    extracted_sku = sku_match.group(1).upper() if sku_match else None

    # Extract optional Top-N parameter (e.g., "Show top 3 selling products")
    top_n_match = TOP_N_PATTERN.search(normalized)
    extracted_limit = int(top_n_match.group(1)) if top_n_match else None

    scores: dict[str, int] = {}
    for tool_name, phrases in INTENT_RULES.items():
        score = 0
        for phrase in phrases:
            if phrase in normalized:
                score += len(phrase.split())
        if score > 0:
            scores[tool_name] = score

    # Support parameterized phrases like "top 2 selling products"
    if "get_top_selling_products" not in scores and TOP_SELLING_REGEX.search(normalized):
        scores["get_top_selling_products"] = 2

    # If user explicitly asks about a specific SKU without mentioning returns/sales, route to inventory
    if extracted_sku and not scores:
        return IntentMatch(
            status="MATCHED",
            tool_name="get_inventory_levels",
            arguments={"sku": extracted_sku},
            matched_tools=["get_inventory_levels"],
        )

    if not scores:
        return IntentMatch(
            status="UNSUPPORTED",
            reason="No supported operations analytics intent matched your question.",
        )

    max_score = max(scores.values())
    top_tools = sorted([tool for tool, sc in scores.items() if sc == max_score])

    if len(top_tools) > 1:
        return IntentMatch(
            status="AMBIGUOUS",
            matched_tools=top_tools,
            reason=f"Your question matches multiple topics equally: {', '.join(top_tools)}.",
        )

    chosen_tool = top_tools[0]
    arguments: dict = {}
    if chosen_tool == "get_inventory_levels" and extracted_sku:
        arguments["sku"] = extracted_sku
    elif chosen_tool == "get_top_selling_products" and extracted_limit is not None:
        arguments["limit"] = extracted_limit

    return IntentMatch(
        status="MATCHED",
        tool_name=chosen_tool,
        arguments=arguments,
        matched_tools=top_tools,
    )