"""Automated tests for Stage 3 & Stage 5 Operations Intelligence Engine."""

from datetime import date, timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone

from apps.analytics.services import (
    get_operations_snapshot,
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

        # Product 1: High revenue, weak margin (cost $80 vs price $100 -> 20% margin)
        self.cam = Product.objects.create(
            sku="SKU-CAM-01",
            name="4K Webcam",
            category=self.cat_video,
            supplier=supplier,
            unit_cost=Decimal("80.00"),
            selling_price=Decimal("100.00"),
        )
        # Product 2: Strong margin (cost $20 vs price $80 -> 75% margin)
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

        # Multi-item Order 1 on 2026-05-10 (tests no order_count inflation across 2 line items)
        self.day_1 = timezone.make_aware(timezone.datetime(2026, 5, 10, 12, 0))
        order_1 = create_order_with_items(
            order_number="ORD-M3-01",
            customer=self.customer,
            line_items=[
                {"product": self.cam, "quantity": 3},  # Rev $300, COGS $240, Profit $60
                {"product": self.mic, "quantity": 1},  # Rev $80,  COGS $20,  Profit $60
            ],
            ordered_at=self.day_1,
        )
        transition_order_status(order_1, Order.Status.DELIVERED)

        # Order 2 on 2026-05-15 with historical price/cost snapshot override
        self.day_2 = timezone.make_aware(timezone.datetime(2026, 5, 15, 14, 0))
        order_2 = Order.objects.create(
            order_number="ORD-M3-02",
            customer=self.customer,
            status=Order.Status.SHIPPED,
            ordered_at=self.day_2,
        )
        # Historical snapshot: sold at promo $70 instead of current $80, cost $15 instead of $20
        OrderItem.objects.create(
            order=order_2,
            product=self.mic,
            quantity=2,
            unit_price_at_sale=Decimal("70.00"),  # Rev $140
            unit_cost_at_sale=Decimal("15.00"),   # COGS $30 -> Profit $110
        )

        # Returned order should NOT inflate valid revenue or gross profit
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
        # Valid orders: ORD-M3-01 (2 line items) + ORD-M3-02 (1 line item) = 2 distinct orders (NOT 3!)
        self.assertEqual(sales["kpis"]["order_count"], 2)
        self.assertEqual(sales["kpis"]["units_sold"], 6)
        self.assertEqual(sales["kpis"]["total_revenue"], Decimal("520.00"))
        self.assertEqual(sales["kpis"]["avg_order_value"], Decimal("260.00"))

        prof = get_profitability_analytics()
        # Total COGS = $240 + $20 + $30 = $290.00; Gross Profit = $520 - $290 = $230.00
        self.assertEqual(prof["kpis"]["total_revenue"], Decimal("520.00"))
        self.assertEqual(prof["kpis"]["total_cogs"], Decimal("290.00"))
        self.assertEqual(prof["kpis"]["gross_profit"], Decimal("230.00"))
        self.assertEqual(prof["kpis"]["gross_margin_pct"], Decimal("44.23"))

        # Identify high-revenue / weak-margin product (SKU-CAM-01: 20.00% < 44.23% benchmark)
        by_sku = {r["sku"]: r for r in prof["profit_by_product"]}
        self.assertTrue(by_sku["SKU-CAM-01"]["below_portfolio_margin"])
        self.assertEqual(by_sku["SKU-CAM-01"]["margin_pct"], Decimal("20.00"))
        self.assertFalse(by_sku["SKU-MIC-01"]["below_portfolio_margin"])
        self.assertEqual(by_sku["SKU-MIC-01"]["margin_pct"], Decimal("77.27"))

    def test_combined_date_category_and_product_filters(self):
        # Filter to Audio category from 2026-05-12 onward -> only ORD-M3-02 (2x SKU-MIC-01 @ $70/$15)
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
