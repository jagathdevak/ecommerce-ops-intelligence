"""Automated unit tests for Stage 3 (Muscles) Inventory Services."""

from decimal import Decimal
from django.test import TestCase

from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord, StockMovement
from apps.inventory.services import (
    InsufficientStockError,
    get_low_stock_items,
    record_stock_movement,
)


class InventoryServiceTests(TestCase):
    """Verifies atomic stock updates, oversell protection, and reorder alerts."""

    def setUp(self):
        category = Category.objects.create(name="Keyboards", slug="keyboards")
        supplier = Supplier.objects.create(name="KeyCorp", lead_time_days=4)
        self.product = Product.objects.create(
            sku="SKU-KEY-01",
            name="Mechanical TKL Keyboard",
            category=category,
            supplier=supplier,
            unit_cost=Decimal("45.00"),
            selling_price=Decimal("89.99"),
        )
        self.inventory = InventoryRecord.objects.create(
            product=self.product,
            quantity_on_hand=25,
            reorder_point=15,
            safety_stock=5,
        )

    def test_inbound_and_outbound_movements_update_balance_and_ledger(self):
        record_stock_movement(
            product=self.product,
            movement_type=StockMovement.MovementType.INBOUND_RESTOCK,
            quantity_delta=10,
            reference_code="PO-1001",
        )
        record_stock_movement(
            product=self.product,
            movement_type=StockMovement.MovementType.OUTBOUND_SALE,
            quantity_delta=-22,
            reference_code="ORD-5001",
        )

        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity_on_hand, 13)
        self.assertEqual(StockMovement.objects.filter(product=self.product).count(), 2)

        # 13 on hand is below reorder_point of 15, so it should trigger a low-stock alert
        low_stock = list(get_low_stock_items())
        self.assertEqual(len(low_stock), 1)
        self.assertEqual(low_stock[0].product.sku, "SKU-KEY-01")

    def test_insufficient_stock_raises_error_and_leaves_balance_unchanged(self):
        with self.assertRaises(InsufficientStockError):
            record_stock_movement(
                product=self.product,
                movement_type=StockMovement.MovementType.OUTBOUND_SALE,
                quantity_delta=-999,
            )

        self.inventory.refresh_from_db()
        self.assertEqual(self.inventory.quantity_on_hand, 25)
        self.assertEqual(StockMovement.objects.count(), 0)