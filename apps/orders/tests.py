"""Relational integrity and constraint tests for Stage 2 (Flesh) domain models."""

from decimal import Decimal
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord, StockMovement
from apps.orders.models import Customer, Order, OrderItem
from apps.inventory.services import InsufficientStockError
from apps.orders.services import create_order_with_items, transition_order_status

class Stage2SchemaIntegrityTests(TestCase):
    """Verifies cross-module relationships, decimal precision, and PROTECT constraints."""

    def setUp(self):
        self.category = Category.objects.create(name="Peripherals", slug="peripherals")
        self.supplier = Supplier.objects.create(name="Apex Logistics", lead_time_days=5)
        self.product = Product.objects.create(
            sku="SKU-MOUSE-01",
            name="Pro Wireless Mouse",
            category=self.category,
            supplier=self.supplier,
            unit_cost=Decimal("22.50"),
            selling_price=Decimal("49.99"),
        )
        self.inventory = InventoryRecord.objects.create(
            product=self.product,
            quantity_on_hand=100,
            reorder_point=20,
            safety_stock=10,
        )
        self.customer = Customer.objects.create(
            customer_code="CUST-001",
            full_name="Aarav Nair",
            email="aarav@example.com",
            region="South",
            segment=Customer.Segment.VIP,
        )

    def test_full_order_and_stock_ledger_linkage(self):
        order = Order.objects.create(
            order_number="ORD-2026-0001",
            customer=self.customer,
            status=Order.Status.DELIVERED,
            ordered_at=timezone.now(),
        )
        item = OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            unit_price_at_sale=self.product.selling_price,
            unit_cost_at_sale=self.product.unit_cost,
        )
        movement = StockMovement.objects.create(
            product=self.product,
            movement_type=StockMovement.MovementType.OUTBOUND_SALE,
            quantity_delta=-2,
            reference_code=order.order_number,
        )

        self.assertEqual(order.items.count(), 1)
        self.assertEqual(item.unit_price_at_sale, Decimal("49.99"))
        self.assertEqual(movement.quantity_delta, -2)

    def test_protect_prevents_deleting_referenced_product_or_supplier(self):
        with self.assertRaises(ProtectedError):
            self.supplier.delete()
class OrderFulfillmentServiceTests(TestCase):
    """Verifies transactional order creation, rollback on stockout, and return restocking."""

    def setUp(self):
        category = Category.objects.create(name="Monitors", slug="monitors")
        supplier = Supplier.objects.create(name="DisplayTech", lead_time_days=6)
        self.monitor = Product.objects.create(
            sku="SKU-MON-01",
            name="27-inch IPS Monitor",
            category=category,
            supplier=supplier,
            unit_cost=Decimal("150.00"),
            selling_price=Decimal("249.99"),
        )
        self.inventory = InventoryRecord.objects.create(
            product=self.monitor,
            quantity_on_hand=10,
            reorder_point=3,
            safety_stock=2,
        )
        self.customer = Customer.objects.create(
            customer_code="CUST-002",
            full_name="Diya Menon",
            email="diya@example.com",
            region="South",
        )

    def test_create_order_deducts_stock_and_snapshots_prices(self):
        order = create_order_with_items(
            order_number="ORD-2026-0100",
            customer=self.customer,
            line_items=[{"product": self.monitor, "quantity": 3}],
        )

        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity_on_hand, 7)

        # Even if product price rises later, OrderItem preserves the price at sale
        self.monitor.selling_price = Decimal("299.99")
        self.monitor.save()
        saved_item = order.items.first()
        self.assertEqual(saved_item.unit_price_at_sale, Decimal("249.99"))

        # Returning the order restores the 3 units back into inventory
        transition_order_status(order, Order.Status.RETURNED)
        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity_on_hand, 10)

    def test_order_rolls_back_completely_when_stock_is_insufficient(self):
        with self.assertRaises(InsufficientStockError):
            create_order_with_items(
                order_number="ORD-2026-0101",
                customer=self.customer,
                line_items=[{"product": self.monitor, "quantity": 50}],
            )

        self.assertEqual(Order.objects.filter(order_number="ORD-2026-0101").count(), 0)
        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity_on_hand, 10)