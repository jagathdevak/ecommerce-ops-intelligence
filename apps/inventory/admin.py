from django.contrib import admin
from apps.inventory.models import InventoryRecord, StockMovement


@admin.register(InventoryRecord)
class InventoryRecordAdmin(admin.ModelAdmin):
    list_display = ("product", "quantity_on_hand", "reorder_point", "safety_stock", "last_restocked_at", "updated_at")
    search_fields = ("product__sku", "product__name")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("product", "movement_type", "quantity_delta", "reference_code", "recorded_at")
    list_filter = ("movement_type", "recorded_at")
    search_fields = ("product__sku", "reference_code")