"""Automated tests for Stage 3 (Muscles) Operations Intelligence Engine."""

from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone

from apps.analytics.services import get_operations_snapshot
from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord
from apps.orders.models import Customer, Order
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

        # Valid order for 2 units -> Revenue $200, COGS $80, Profit $120 (60% margin)
        # Stock drops from 5 -> 3 (now <= reorder_point of 4, triggering low-stock alert)
        order_1 = create_order_with_items(
            order_number="ORD-9001",
            customer=self.customer,
            line_items=[{"product": self.headset, "quantity": 2}],
            ordered_at=ordered_time,
        )
        transition_order_status(order_1, Order.Status.DELIVERED)

        # Cancelled order should be excluded from revenue & profit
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