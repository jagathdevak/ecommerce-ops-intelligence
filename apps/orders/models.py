"""
Domain Models for Customers & Order Fulfillment (Stage 2: Flesh).
Captures customer segmentation, order SLA timestamps, and price/cost snapshots at sale.
"""

from decimal import Decimal
from django.core.validators import MinValueValidator
from django.db import models
from apps.catalog.models import Product


class Customer(models.Model):
    """Customer profile supporting regional and RFM cohort analytics."""

    class Segment(models.TextChoices):
        RETAIL = "RETAIL", "Retail Consumer"
        VIP = "VIP", "VIP / Loyalty"
        WHOLESALE = "WHOLESALE", "Wholesale / B2B"

    customer_code = models.CharField(max_length=40, unique=True, db_index=True)
    full_name = models.CharField(max_length=160)
    email = models.EmailField(unique=True)
    region = models.CharField(max_length=80, db_index=True)
    segment = models.CharField(
        max_length=20,
        choices=Segment.choices,
        default=Segment.RETAIL,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["customer_code"]

    def __str__(self) -> str:
        return f"[{self.customer_code}] {self.full_name} ({self.segment})"


class Order(models.Model):
    """Order header tracking fulfillment status and delivery SLA timestamps."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Fulfillment"
        PROCESSING = "PROCESSING", "Processing / Packing"
        SHIPPED = "SHIPPED", "Shipped"
        DELIVERED = "DELIVERED", "Delivered"
        CANCELLED = "CANCELLED", "Cancelled"
        RETURNED = "RETURNED", "Returned"

    order_number = models.CharField(max_length=50, unique=True, db_index=True)
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    ordered_at = models.DateTimeField(db_index=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ordered_at"]

    def __str__(self) -> str:
        return f"Order {self.order_number} [{self.status}]"


class OrderItem(models.Model):
    """Line item snapshotting unit price and unit cost at the exact moment of purchase."""

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="order_items",
    )
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price_at_sale = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="Actual selling price charged per unit when the order was placed.",
    )
    unit_cost_at_sale = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="Procurement cost per unit at the time of sale for accurate margin tracking.",
    )

    class Meta:
        unique_together = ("order", "product")

    def __str__(self) -> str:
        return f"{self.order.order_number} -> {self.product.sku} (x{self.quantity})"