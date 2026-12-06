"""
Business Logic Layer for Customers & Order Fulfillment (Stage 3: Muscles).
Coordinates transactional order creation, price/cost snapshotting, and inventory deduction.
"""

from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Product
from apps.inventory.models import StockMovement
from apps.inventory.services import record_stock_movement
from apps.orders.models import Customer, Order, OrderItem


class InvalidOrderTransitionError(Exception):
    """Raised when an invalid order status transition or empty order is attempted."""


@transaction.atomic
def create_order_with_items(
    order_number: str,
    customer: Customer,
    line_items: list[dict],
    ordered_at=None,
) -> Order:
    """
    Creates an Order, snapshots unit_price and unit_cost for each OrderItem,
    and deducts warehouse stock atomically. Rolls back completely if any SKU lacks stock.

    line_items format: [{"product": <Product instance>, "quantity": <int>}, ...]
    """
    if not line_items:
        raise InvalidOrderTransitionError("Cannot create an order with zero line items.")

    order = Order.objects.create(
        order_number=order_number,
        customer=customer,
        status=Order.Status.PENDING,
        ordered_at=ordered_at or timezone.now(),
    )

    for entry in line_items:
        product: Product = entry["product"]
        quantity: int = entry["quantity"]

        if quantity <= 0:
            raise InvalidOrderTransitionError(f"Quantity for {product.sku} must be positive.")

        OrderItem.objects.create(
            order=order,
            product=product,
            quantity=quantity,
            unit_price_at_sale=product.selling_price,
            unit_cost_at_sale=product.unit_cost,
        )

        record_stock_movement(
            product=product,
            movement_type=StockMovement.MovementType.OUTBOUND_SALE,
            quantity_delta=-quantity,
            reference_code=order.order_number,
            notes=f"Order fulfillment deduction for {order.order_number}",
        )

    return order


@transaction.atomic
def transition_order_status(order: Order, new_status: str) -> Order:
    """
    Transitions an order's fulfillment status, records SLA timestamps, and
    restocks inventory if an active order is cancelled or returned.
    """
    if order.status == new_status:
        return order

    if order.status in (Order.Status.CANCELLED, Order.Status.RETURNED):
        raise InvalidOrderTransitionError(
            f"Cannot transition order {order.order_number} out of terminal status {order.status}."
        )

    now = timezone.now()

    if new_status == Order.Status.SHIPPED and not order.shipped_at:
        order.shipped_at = now
    elif new_status == Order.Status.DELIVERED:
        if not order.shipped_at:
            order.shipped_at = now
        if not order.delivered_at:
            order.delivered_at = now
    elif new_status in (Order.Status.CANCELLED, Order.Status.RETURNED):
        movement_type = (
            StockMovement.MovementType.CUSTOMER_RETURN
            if new_status == Order.Status.RETURNED
            else StockMovement.MovementType.ADJUSTMENT
        )
        for item in order.items.select_related("product"):
            record_stock_movement(
                product=item.product,
                movement_type=movement_type,
                quantity_delta=item.quantity,
                reference_code=order.order_number,
                notes=f"Stock restored due to order {new_status.lower()}",
            )

    order.status = new_status
    order.save()
    return order