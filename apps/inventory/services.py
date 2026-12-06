"""
Business Logic Layer for Warehouse & Stock Inventory (Stage 3: Muscles).
Enforces atomic stock updates, prevents negative inventory, and logs every movement.
"""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.catalog.models import Product
from apps.inventory.models import InventoryRecord, StockMovement


class InsufficientStockError(Exception):
    """Raised when an outbound stock request exceeds available quantity on hand."""


@transaction.atomic
def record_stock_movement(
    product: Product,
    movement_type: str,
    quantity_delta: int,
    reference_code: str = "",
    notes: str = "",
) -> StockMovement:
    """
    Atomically updates InventoryRecord.quantity_on_hand and creates an immutable
    StockMovement ledger entry in a single database transaction.
    """
    if quantity_delta == 0:
        raise ValueError("quantity_delta cannot be zero.")

    # Lock the inventory row until the transaction finishes to prevent race conditions
    inventory, _ = InventoryRecord.objects.select_for_update().get_or_create(
        product=product,
        defaults={"quantity_on_hand": 0},
    )

    new_quantity = inventory.quantity_on_hand + quantity_delta
    if new_quantity < 0:
        raise InsufficientStockError(
            f"Insufficient stock for {product.sku}: requested {abs(quantity_delta)}, "
            f"available {inventory.quantity_on_hand}."
        )

    inventory.quantity_on_hand = new_quantity
    if movement_type == StockMovement.MovementType.INBOUND_RESTOCK and quantity_delta > 0:
        inventory.last_restocked_at = timezone.now()
    inventory.save()

    return StockMovement.objects.create(
        product=product,
        movement_type=movement_type,
        quantity_delta=quantity_delta,
        reference_code=reference_code,
        notes=notes,
    )


def get_low_stock_items():
    """
    Returns InventoryRecord queryset where quantity_on_hand is at or below reorder_point,
    ordered by most critical deficit first.
    """
    return (
        InventoryRecord.objects.select_related("product", "product__supplier", "product__category")
        .filter(product__is_active=True, quantity_on_hand__lte=F("reorder_point"))
        .order_by("quantity_on_hand")
    )