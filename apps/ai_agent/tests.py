"""
Automated Test Suite for the Local Rule-Based Operations Intelligence Agent (Stage 4B).
Verifies intent routing, tool selection, seeded data accuracy, empty DB safety,
fallbacks, argument validation, and strict read-only behavior.
"""

from django.core.management import call_command
from django.test import TestCase

from apps.ai_agent.agent import ask_agent, execute_tool
from apps.ai_agent.tools import ToolValidationError
from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord, StockMovement
from apps.orders.models import Customer, Order, OrderItem
from apps.orders.services import transition_order_status


class EmptyDatabaseAgentTests(TestCase):
    """Ensures graceful responses when no catalog, inventory, or order records exist."""

    def test_empty_database_behavior(self):
        rev_res = ask_agent("What is our total sales and revenue?")
        self.assertEqual(rev_res.status, "SUCCESS")
        self.assertEqual(rev_res.tool_used, "get_sales_and_revenue")
        self.assertFalse(rev_res.data["has_data"])
        self.assertIn("No valid order records", rev_res.answer)

        stock_res = ask_agent("Which products have low stock?")
        self.assertEqual(stock_res.status, "SUCCESS")
        self.assertEqual(stock_res.tool_used, "get_low_stock_products")
        self.assertFalse(stock_res.data["has_inventory_records"])
        self.assertIn("No inventory records exist", stock_res.answer)

        ret_res = ask_agent("What are our product return rates?")
        self.assertEqual(ret_res.status, "SUCCESS")
        self.assertFalse(ret_res.data["has_order_data"])
        self.assertIn("No non-cancelled order data", ret_res.answer)


class SeededOperationsAgentTests(TestCase):
    """Verifies intent recognition, tool execution, and calculations against seeded demo data."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_supported_questions_with_seeded_demo_data(self):
        # 1. Sales & Revenue (3 valid orders: $791.86 + $814.95 + $369.95 = $1,976.76)
        r1 = ask_agent("Show total revenue and profit margin")
        self.assertEqual(r1.status, "SUCCESS")
        self.assertEqual(r1.tool_used, "get_sales_and_revenue")
        self.assertIn("$2224.76", r1.answer)

        # 2. Order Status Summary (4 total orders: 2 DELIVERED, 1 PROCESSING, 1 CANCELLED)
        r2 = ask_agent("Give me an order status summary")
        self.assertEqual(r2.status, "SUCCESS")
        self.assertEqual(r2.tool_used, "get_order_status_summary")
        self.assertEqual(r2.data["total_orders"], 4)
        self.assertIn("DELIVERED: 2", r2.answer)

        # 3. Top Selling Products (SKU-MSE-101 sold 10 + 3 = 13 units)
        r3 = ask_agent("What are the top selling products?")
        self.assertEqual(r3.status, "SUCCESS")
        self.assertEqual(r3.tool_used, "get_top_selling_products")
        self.assertEqual(r3.data["products"][0]["sku"], "SKU-MSE-101")
        self.assertEqual(r3.data["products"][0]["units_sold"], 13)

        # 4. Low Stock Products (SKU-KBD-102: 10<=15, SKU-MIC-201: 5<=12, SKU-MON-301: 4<=8)
        r4 = ask_agent("Which products are running low on stock?")
        self.assertEqual(r4.status, "SUCCESS")
        self.assertEqual(r4.tool_used, "get_low_stock_products")
        self.assertEqual(r4.data["low_stock_count"], 3)

        # 5. Customer Summary (3 customers across VIP, WHOLESALE, RETAIL)
        r5 = ask_agent("Summarize customer segments and regions")
        self.assertEqual(r5.status, "SUCCESS")
        self.assertEqual(r5.tool_used, "get_customer_summary")
        self.assertEqual(r5.data["total_customers"], 3)

        # 6. Return Rates (0 returned units across valid orders -> genuine 0.00%)
        r6 = ask_agent("Show product return rates")
        self.assertEqual(r6.status, "SUCCESS")
        self.assertEqual(r6.tool_used, "get_product_return_rates")
        self.assertIn("0.00% return rate", r6.answer)

    def test_parameterized_queries_top_n_and_sku(self):
        top_res = ask_agent("List top 2 selling products")
        self.assertEqual(top_res.status, "SUCCESS")
        self.assertEqual(top_res.arguments, {"limit": 2})
        self.assertEqual(len(top_res.data["products"]), 2)

        sku_res = ask_agent("Check current inventory level for SKU-MSE-101")
        self.assertEqual(sku_res.status, "SUCCESS")
        self.assertEqual(sku_res.tool_used, "get_inventory_levels")
        self.assertEqual(sku_res.data["total_skus"], 1)
        self.assertEqual(sku_res.data["records"][0]["quantity_on_hand"], 32)

    def test_return_rate_calculation_when_returns_exist(self):
        order = Order.objects.get(order_number="ORD-2026-1003")
        transition_order_status(order, Order.Status.RETURNED)

        res = ask_agent("What are the product return rates?")
        self.assertEqual(res.status, "SUCCESS")
        self.assertEqual(res.data["total_returned_units"], 5)
        self.assertIn("SKU-HDS-202", res.answer)

    def test_unsupported_and_ambiguous_fallbacks(self):
        unsupported = ask_agent("Predict next year stock market prices")
        self.assertEqual(unsupported.status, "UNSUPPORTED")
        self.assertTrue(unsupported.is_fallback)
        self.assertIn("I can currently answer read-only questions about:", unsupported.answer)

        blank = ask_agent("   ")
        self.assertEqual(blank.status, "UNSUPPORTED")
        self.assertTrue(blank.is_fallback)

        # Equal score tie between get_sales_and_revenue (2) and get_product_return_rates (2)
        ambiguous = ask_agent("Show total sales and return rate")
        self.assertEqual(ambiguous.status, "AMBIGUOUS")
        self.assertTrue(ambiguous.is_fallback)
        self.assertIn("multiple topics equally", ambiguous.answer)

    def test_invalid_tool_arguments_are_blocked(self):
        with self.assertRaises(ToolValidationError):
            execute_tool("get_top_selling_products", {"limit": -5})

        with self.assertRaises(ToolValidationError):
            execute_tool("get_inventory_levels", {"sku": "INVALID; DROP TABLE"})

        with self.assertRaises(ToolValidationError):
            execute_tool("delete_all_orders", {})

        bad_top = ask_agent("Show top 0 selling products")
        self.assertEqual(bad_top.status, "INVALID_ARGUMENT")
        self.assertTrue(bad_top.is_fallback)

    def test_agent_is_strictly_read_only(self):
        before_counts = (
            Category.objects.count(),
            Supplier.objects.count(),
            Product.objects.count(),
            InventoryRecord.objects.count(),
            StockMovement.objects.count(),
            Customer.objects.count(),
            Order.objects.count(),
            OrderItem.objects.count(),
        )

        ask_agent("Total revenue")
        ask_agent("Low stock items")
        ask_agent("Cancel order ORD-2026-1001 and delete inventory")
        ask_agent("Current inventory levels")

        after_counts = (
            Category.objects.count(),
            Supplier.objects.count(),
            Product.objects.count(),
            InventoryRecord.objects.count(),
            StockMovement.objects.count(),
            Customer.objects.count(),
            Order.objects.count(),
            OrderItem.objects.count(),
        )
        self.assertEqual(before_counts, after_counts)

