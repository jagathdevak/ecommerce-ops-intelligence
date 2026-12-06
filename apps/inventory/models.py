"""
Domain Models for Warehouse & Stock Inventory (Stage 2: Flesh).
Tracks current SKU stock snapshots alongside an immutable StockMovement audit ledger.
"""

from django.core.validators import MinValueValidator
from django.db import models
from apps.catalog.models import Product


class InventoryRecord(models.Model):
    """Current stock snapshot and replenishment thresholds for a single SKU."""

    product = models.OneToOneField(
        Product,
        on_delete=models.CASCADE,
        related_name="inventory",
    )
    quantity_on_hand = models.PositiveIntegerField(
        default=0,
        help_text="Physical units currently available in warehouse.",
    )
    reorder_point = models.PositiveIntegerField(
        default=20,
        validators=[MinValueValidator(0)],
        help_text="Stock threshold that triggers a replenishment alert.",
    )
    safety_stock = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(0)],
        help_text="Minimum buffer stock held to prevent stockouts during supplier lead time.",
    )
    last_restocked_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["product__sku"]

    def __str__(self) -> str:
        return f"{self.product.sku} | On Hand: {self.quantity_on_hand} (ROP: {self.reorder_point})"


class StockMovement(models.Model):
    """Immutable audit log of every inventory inflow, outflow, or adjustment."""

    class MovementType(models.TextChoices):
        INBOUND_RESTOCK = "INBOUND_RESTOCK", "Inbound Restock"
        OUTBOUND_SALE = "OUTBOUND_SALE", "Outbound Sale"
        CUSTOMER_RETURN = "CUSTOMER_RETURN", "Customer Return"
        ADJUSTMENT = "ADJUSTMENT", "Inventory Adjustment"

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    movement_type = models.CharField(
        max_length=24,
        choices=MovementType.choices,
        db_index=True,
    )
    quantity_delta = models.IntegerField(
        help_text="Positive for stock added (+), negative for stock removed (-).",
    )
    reference_code = models.CharField(
        max_length=64,
        blank=True,
        help_text="Optional PO number, Order ID, or audit ticket reference.",
    )
    notes = models.CharField(max_length=255, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-recorded_at"]

    def __str__(self) -> str:
        sign = "+" if self.quantity_delta > 0 else ""
        return f"[{self.product.sku}] {self.movement_type}: {sign}{self.quantity_delta}"