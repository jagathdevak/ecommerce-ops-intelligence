"""Automated tests for Stage 3 & Stage 5 Operations Intelligence Engine."""

from datetime import date, timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone

from apps.analytics.services import (
    get_inventory_intelligence_analytics,
    get_operations_snapshot,
    get_orders_fulfilment_analytics,
    get_products_categories_analytics,
    get_profitability_analytics,
    get_sales_analytics,
)
from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord
from apps.orders.models import Customer, Order, OrderItem
from apps.orders.services import create_order_with_items, transition_order_status


class OperationsAnalyticsTests(TestCase):
    """Verifies revenue, margin %, excluded cancelled orders, SLA hours, and low-stock alerts."""

    def setUp(self):
        cat_audio = Category.objects.create(name="Audio", slug="audio")
        supplier = Supplier.objects.create(name="SoundWave", lead_time_days=3)
        self.headset = Product.objects.create(
            sku="SKU-HEAD-01",
            name="Studio Headset",
            category=cat_audio,
            supplier=supplier,
            unit_cost=Decimal("40.00"),
            selling_price=Decimal("100.00"),
        )
        InventoryRecord.objects.create(
            product=self.headset,
            quantity_on_hand=5,
            reorder_point=4,
            safety_stock=2,
        )
        self.customer = Customer.objects.create(
            customer_code="CUST-010",
            full_name="Rohan Varma",
            email="rohan@example.com",
            region="West",
            segment=Customer.Segment.VIP,
        )

    def test_operations_snapshot_computes_margins_slas_and_alerts(self):
        ordered_time = timezone.now() - timedelta(hours=24)

        order_1 = create_order_with_items(
            order_number="ORD-9001",
            customer=self.customer,
            line_items=[{"product": self.headset, "quantity": 2}],
            ordered_at=ordered_time,
        )
        transition_order_status(order_1, Order.Status.DELIVERED)

        order_2 = create_order_with_items(
            order_number="ORD-9002",
            customer=self.customer,
            line_items=[{"product": self.headset, "quantity": 1}],
        )
        transition_order_status(order_2, Order.Status.CANCELLED)

        snapshot = get_operations_snapshot()
        fin = snapshot["financials"]

        self.assertEqual(fin["order_count"], 1)
        self.assertEqual(fin["total_revenue"], Decimal("200.00"))
        self.assertEqual(fin["total_cogs"], Decimal("80.00"))
        self.assertEqual(fin["gross_profit"], Decimal("120.00"))
        self.assertEqual(fin["gross_margin_pct"], Decimal("60.00"))
        self.assertEqual(snapshot["low_stock_count"], 1)
        self.assertGreaterEqual(snapshot["sla"]["avg_delivery_hours"], 23.9)


class Milestone3SalesAndProfitabilityServiceTests(TestCase):
    """
    Tests historical price/cost snapshots, multi-item order count non-duplication,
    date/category/product filter combinations, and zero-denominator handling.
    """

    def setUp(self):
        self.cat_audio = Category.objects.create(name="Audio", slug="audio")
        self.cat_video = Category.objects.create(name="Video", slug="video")
        supplier = Supplier.objects.create(name="Apex Supply", lead_time_days=4)

        self.cam = Product.objects.create(
            sku="SKU-CAM-01",
            name="4K Webcam",
            category=self.cat_video,
            supplier=supplier,
            unit_cost=Decimal("80.00"),
            selling_price=Decimal("100.00"),
        )
        self.mic = Product.objects.create(
            sku="SKU-MIC-01",
            name="Condenser Mic",
            category=self.cat_audio,
            supplier=supplier,
            unit_cost=Decimal("20.00"),
            selling_price=Decimal("80.00"),
        )
        InventoryRecord.objects.create(product=self.cam, quantity_on_hand=30, reorder_point=5, safety_stock=2)
        InventoryRecord.objects.create(product=self.mic, quantity_on_hand=30, reorder_point=5, safety_stock=2)

        self.customer = Customer.objects.create(
            customer_code="CUST-M3",
            full_name="Meera Nair",
            email="meera@example.com",
            region="South",
            segment=Customer.Segment.RETAIL,
        )

        self.day_1 = timezone.make_aware(timezone.datetime(2026, 5, 10, 12, 0))
        order_1 = create_order_with_items(
            order_number="ORD-M3-01",
            customer=self.customer,
            line_items=[
                {"product": self.cam, "quantity": 3},
                {"product": self.mic, "quantity": 1},
            ],
            ordered_at=self.day_1,
        )
        transition_order_status(order_1, Order.Status.DELIVERED)

        self.day_2 = timezone.make_aware(timezone.datetime(2026, 5, 15, 14, 0))
        order_2 = Order.objects.create(
            order_number="ORD-M3-02",
            customer=self.customer,
            status=Order.Status.SHIPPED,
            ordered_at=self.day_2,
        )
        OrderItem.objects.create(
            order=order_2,
            product=self.mic,
            quantity=2,
            unit_price_at_sale=Decimal("70.00"),
            unit_cost_at_sale=Decimal("15.00"),
        )

        order_ret = Order.objects.create(
            order_number="ORD-M3-RET",
            customer=self.customer,
            status=Order.Status.RETURNED,
            ordered_at=self.day_2,
        )
        OrderItem.objects.create(
            order=order_ret,
            product=self.cam,
            quantity=1,
            unit_price_at_sale=Decimal("100.00"),
            unit_cost_at_sale=Decimal("80.00"),
        )

    def test_sales_and_profitability_use_historical_snapshots_without_duplication(self):
        sales = get_sales_analytics()
        self.assertEqual(sales["kpis"]["order_count"], 2)
        self.assertEqual(sales["kpis"]["units_sold"], 6)
        self.assertEqual(sales["kpis"]["total_revenue"], Decimal("520.00"))
        self.assertEqual(sales["kpis"]["avg_order_value"], Decimal("260.00"))

        prof = get_profitability_analytics()
        self.assertEqual(prof["kpis"]["total_revenue"], Decimal("520.00"))
        self.assertEqual(prof["kpis"]["total_cogs"], Decimal("290.00"))
        self.assertEqual(prof["kpis"]["gross_profit"], Decimal("230.00"))
        self.assertEqual(prof["kpis"]["gross_margin_pct"], Decimal("44.23"))

        by_sku = {r["sku"]: r for r in prof["profit_by_product"]}
        self.assertTrue(by_sku["SKU-CAM-01"]["below_portfolio_margin"])
        self.assertEqual(by_sku["SKU-CAM-01"]["margin_pct"], Decimal("20.00"))
        self.assertFalse(by_sku["SKU-MIC-01"]["below_portfolio_margin"])
        self.assertEqual(by_sku["SKU-MIC-01"]["margin_pct"], Decimal("77.27"))

    def test_combined_date_category_and_product_filters(self):
        filters = {
            "date_from": date(2026, 5, 12),
            "date_to": date(2026, 5, 20),
            "category": "audio",
            "product": "SKU-MIC-01",
        }
        sales = get_sales_analytics(filters)
        self.assertEqual(sales["kpis"]["order_count"], 1)
        self.assertEqual(sales["kpis"]["units_sold"], 2)
        self.assertEqual(sales["kpis"]["total_revenue"], Decimal("140.00"))
        self.assertEqual(sales["kpis"]["avg_order_value"], Decimal("140.00"))

        prof = get_profitability_analytics(filters)
        self.assertEqual(prof["kpis"]["total_cogs"], Decimal("30.00"))
        self.assertEqual(prof["kpis"]["gross_profit"], Decimal("110.00"))
        self.assertEqual(prof["kpis"]["gross_margin_pct"], Decimal("78.57"))

    def test_zero_denominator_filter_window_returns_safe_zeros(self):
        empty_filters = {
            "date_from": date(2025, 1, 1),
            "date_to": date(2025, 1, 31),
        }
        sales = get_sales_analytics(empty_filters)
        self.assertFalse(sales["has_data"])
        self.assertEqual(sales["kpis"]["order_count"], 0)
        self.assertEqual(sales["kpis"]["total_revenue"], Decimal("0.00"))
        self.assertEqual(sales["kpis"]["avg_order_value"], Decimal("0.00"))

        prof = get_profitability_analytics(empty_filters)
        self.assertFalse(prof["has_data"])
        self.assertEqual(prof["kpis"]["gross_margin_pct"], Decimal("0.00"))


class Milestone4OperationalServicesTests(TestCase):
    """Tests Orders & Fulfilment, Products & Categories, and Inventory Intelligence services."""

    def setUp(self):
        self.cat_periph = Category.objects.create(name="Peripherals", slug="peripherals")
        self.supplier = Supplier.objects.create(
            name="KeyTech", lead_time_days=5, reliability_score=Decimal("98.50")
        )
        self.keyboard = Product.objects.create(
            sku="SKU-KEY-10",
            name="Tactile Keyboard",
            category=self.cat_periph,
            supplier=self.supplier,
            unit_cost=Decimal("50.00"),
            selling_price=Decimal("120.00"),
        )
        InventoryRecord.objects.create(
            product=self.keyboard,
            quantity_on_hand=12,
            reorder_point=10,
            safety_stock=4,
        )
        self.vip_customer = Customer.objects.create(
            customer_code="CUST-M4-VIP",
            full_name="Ananya Menon",
            email="ananya@example.com",
            region="South",
            segment=Customer.Segment.VIP,
        )

        # Create order for 3 units -> stock drops 12 -> 9 (now <= reorder_point 10!)
        ordered_at = timezone.now() - timedelta(hours=18)
        order = create_order_with_items(
            order_number="ORD-M4-001",
            customer=self.vip_customer,
            line_items=[{"product": self.keyboard, "quantity": 3}],
            ordered_at=ordered_at,
        )
        transition_order_status(order, Order.Status.DELIVERED)

    def test_orders_fulfilment_analytics_non_pii_and_sla(self):
        data = get_orders_fulfilment_analytics({"segment": "VIP"})
        self.assertEqual(data["kpis"]["total_orders"], 1)
        self.assertEqual(data["kpis"]["delivered_count"], 1)
        self.assertEqual(data["kpis"]["backlog_count"], 0)
        self.assertGreaterEqual(data["kpis"]["avg_delivery_hours"], 17.9)

        self.assertEqual(len(data["order_ledger"]), 1)
        row = data["order_ledger"][0]
        self.assertEqual(row["order_number"], "ORD-M4-001")
        self.assertEqual(row["order_value"], Decimal("360.00"))
        self.assertNotIn("full_name", row)
        self.assertNotIn("email", row)

    def test_products_categories_and_inventory_intelligence_analytics(self):
        prod_data = get_products_categories_analytics({"category": "peripherals"})
        self.assertEqual(prod_data["kpis"]["total_skus"], 1)
        self.assertEqual(prod_data["kpis"]["total_revenue"], Decimal("360.00"))
        self.assertEqual(prod_data["catalog_rows"][0]["lead_time_days"], 5)

        inv_data = get_inventory_intelligence_analytics({"stock_status": "LOW"})
        self.assertEqual(inv_data["kpis"]["tracked_skus"], 1)
        self.assertEqual(inv_data["kpis"]["total_units_on_hand"], 9)
        self.assertEqual(inv_data["kpis"]["total_stock_value"], Decimal("450.00"))
        self.assertEqual(inv_data["kpis"]["low_stock_count"], 1)
        self.assertEqual(inv_data["inventory_rows"][0]["deficit"], 1)
        self.assertEqual(inv_data["recent_movements"][0]["quantity_delta"], -3)


class Milestone5CustomersAndReturnsServiceTests(TestCase):
    """Tests non-PII Customers & Segments and recorded-only Returns Analysis services."""

    def setUp(self):
        from apps.analytics.services import (
            get_customers_segments_analytics,
            get_returns_analysis_analytics,
        )
        self.get_customers = get_customers_segments_analytics
        self.get_returns = get_returns_analysis_analytics

        cat = Category.objects.create(name="Audio", slug="audio")
        sup = Supplier.objects.create(name="WaveCorp", lead_time_days=3)
        self.mic = Product.objects.create(
            sku="SKU-M5-MIC",
            name="Studio Mic",
            category=cat,
            supplier=sup,
            unit_cost=Decimal("30.00"),
            selling_price=Decimal("100.00"),
        )
        InventoryRecord.objects.create(product=self.mic, quantity_on_hand=50, reorder_point=5, safety_stock=2)

        self.vip = Customer.objects.create(
            customer_code="CUST-M5-VIP",
            full_name="Kavya Iyer",
            email="kavya@example.com",
            region="South",
            segment=Customer.Segment.VIP,
        )
        self.retail = Customer.objects.create(
            customer_code="CUST-M5-RET",
            full_name="Arjun Das",
            email="arjun@example.com",
            region="North",
            segment=Customer.Segment.RETAIL,
        )

        # VIP valid order: 4 units = $400
        o1 = create_order_with_items(
            order_number="ORD-M5-01",
            customer=self.vip,
            line_items=[{"product": self.mic, "quantity": 4}],
        )
        transition_order_status(o1, Order.Status.DELIVERED)

        # Retail returned order: 1 unit = $100
        o2 = create_order_with_items(
            order_number="ORD-M5-02",
            customer=self.retail,
            line_items=[{"product": self.mic, "quantity": 1}],
        )
        transition_order_status(o2, Order.Status.RETURNED)

        # Retail cancelled order (excluded from return denominator): 2 units
        o3 = create_order_with_items(
            order_number="ORD-M5-03",
            customer=self.retail,
            line_items=[{"product": self.mic, "quantity": 2}],
        )
        transition_order_status(o3, Order.Status.CANCELLED)

    def test_customers_segments_non_pii_and_accurate_spend(self):
        data = self.get_customers()
        self.assertEqual(data["kpis"]["total_customers"], 2)
        self.assertEqual(data["kpis"]["active_buyers"], 1)
        self.assertEqual(data["kpis"]["valid_orders"], 1)
        self.assertEqual(data["kpis"]["total_revenue"], Decimal("400.00"))
        self.assertEqual(data["kpis"]["avg_revenue_per_customer"], Decimal("200.00"))

        for row in data["cohort_rows"]:
            self.assertNotIn("full_name", row)
            self.assertNotIn("email", row)

    def test_returns_analysis_recorded_returns_and_small_sample_flag(self):
        data = self.get_returns()
        # 1 returned out of 2 non-cancelled orders (o3 cancelled excluded) = 50.00%
        self.assertEqual(data["kpis"]["returned_orders"], 1)
        self.assertEqual(data["kpis"]["non_cancelled_orders"], 2)
        self.assertEqual(data["kpis"]["order_return_rate_pct"], Decimal("50.00"))
        # 1 returned unit out of 5 non-cancelled units = 20.00%
        self.assertEqual(data["kpis"]["returned_units"], 1)
        self.assertEqual(data["kpis"]["unit_return_rate_pct"], Decimal("20.00"))
        self.assertEqual(data["kpis"]["returned_value"], Decimal("100.00"))
        self.assertTrue(data["product_returns"][0]["is_small_sample"])
