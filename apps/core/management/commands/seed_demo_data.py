"""
Management command to populate realistic E-Commerce Operations demo data.
Run with: python manage.py seed_demo_data
"""

from datetime import timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord, StockMovement
from apps.inventory.services import record_stock_movement
from apps.orders.models import Customer, Order
from apps.orders.services import create_order_with_items, transition_order_status


class Command(BaseCommand):
    help = "Seeds realistic catalog, inventory, and order data for analytics and AI agent testing."

    def handle(self, *args, **options):
        if Product.objects.exists():
            self.stdout.write(self.style.WARNING("Demo data already exists. Skipping seed."))
            return

        now = timezone.now()

        # 1. Categories
        cat_peripherals = Category.objects.create(name="Peripherals", slug="peripherals")
        cat_audio = Category.objects.create(name="Audio & Streaming", slug="audio-streaming")
        cat_displays = Category.objects.create(name="Monitors & Displays", slug="monitors-displays")

        # 2. Suppliers
        sup_apex = Supplier.objects.create(
            name="Apex Precision Ltd", lead_time_days=4, reliability_score=Decimal("97.50")
        )
        sup_nova = Supplier.objects.create(
            name="NovaTech Supply Co", lead_time_days=9, reliability_score=Decimal("88.00")
        )

        # 3. Products & Initial Stock
        catalog_specs = [
            ("SKU-MSE-101", "Pro Wireless Gaming Mouse", cat_peripherals, sup_apex, "24.00", "59.99", 45, 15, 8),
            ("SKU-KBD-102", "Mechanical RGB Keyboard", cat_peripherals, sup_apex, "48.00", "109.99", 14, 15, 6),
            ("SKU-MIC-201", "USB Condenser Studio Mic", cat_audio, sup_nova, "35.00", "84.99", 8, 12, 5),
            ("SKU-HDS-202", "7.1 Surround Esports Headset", cat_audio, sup_nova, "42.00", "94.99", 32, 10, 5),
            ("SKU-MON-301", "27-Inch 165Hz IPS Monitor", cat_displays, sup_nova, "155.00", "279.99", 6, 8, 4),
        ]

        products = {}
        for sku, name, cat, sup, cost, price, init_qty, rop, safety in catalog_specs:
            prod = Product.objects.create(
                sku=sku,
                name=name,
                category=cat,
                supplier=sup,
                unit_cost=Decimal(cost),
                selling_price=Decimal(price),
            )
            InventoryRecord.objects.create(
                product=prod,
                quantity_on_hand=0,
                reorder_point=rop,
                safety_stock=safety,
            )
            record_stock_movement(
                product=prod,
                movement_type=StockMovement.MovementType.INBOUND_RESTOCK,
                quantity_delta=init_qty,
                reference_code="PO-INIT-2026",
                notes="Initial warehouse stock load",
            )
            products[sku] = prod

        # 4. Customers
        c1 = Customer.objects.create(
            customer_code="CUST-101",
            full_name="Aarav Nair",
            email="aarav.nair@example.com",
            region="South",
            segment=Customer.Segment.VIP,
        )
        c2 = Customer.objects.create(
            customer_code="CUST-102",
            full_name="Meera Krishnan",
            email="meera.k@example.com",
            region="West",
            segment=Customer.Segment.WHOLESALE,
        )
        c3 = Customer.objects.create(
            customer_code="CUST-103",
            full_name="Rohan Varma",
            email="rohan.v@example.com",
            region="North",
            segment=Customer.Segment.RETAIL,
        )

        # 5. Orders (Delivered, Shipped, Pending, and 1 Cancelled)
        o1 = create_order_with_items(
            order_number="ORD-2026-1001",
            customer=c2,
            line_items=[
                {"product": products["SKU-MSE-101"], "quantity": 10},
                {"product": products["SKU-KBD-102"], "quantity": 4},
            ],
            ordered_at=now - timedelta(hours=36),
        )
        transition_order_status(o1, Order.Status.DELIVERED)

        o2 = create_order_with_items(
            order_number="ORD-2026-1002",
            customer=c1,
            line_items=[
                {"product": products["SKU-MON-301"], "quantity": 2},
                {"product": products["SKU-MIC-201"], "quantity": 3},
            ],
            ordered_at=now - timedelta(hours=18),
        )
        transition_order_status(o2, Order.Status.DELIVERED)

        o3 = create_order_with_items(
            order_number="ORD-2026-1003",
            customer=c3,
            line_items=[
                {"product": products["SKU-HDS-202"], "quantity": 2},
                {"product": products["SKU-MSE-101"], "quantity": 3},
            ],
            ordered_at=now - timedelta(hours=4),
        )
        transition_order_status(o3, Order.Status.PROCESSING)

        o4 = create_order_with_items(
            order_number="ORD-2026-1004",
            customer=c3,
            line_items=[{"product": products["SKU-HDS-202"], "quantity": 1}],
            ordered_at=now - timedelta(hours=2),
        )
        transition_order_status(o4, Order.Status.CANCELLED)

        self.stdout.write(self.style.SUCCESS("Successfully seeded demo catalog, inventory, and orders!"))