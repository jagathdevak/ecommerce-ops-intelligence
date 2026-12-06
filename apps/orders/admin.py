from django.contrib import admin
from apps.orders.models import Customer, Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 1


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("customer_code", "full_name", "email", "region", "segment", "created_at")
    list_filter = ("segment", "region")
    search_fields = ("customer_code", "full_name", "email")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "customer", "status", "ordered_at", "shipped_at", "delivered_at")
    list_filter = ("status", "ordered_at")
    search_fields = ("order_number", "customer__customer_code", "customer__full_name")
    inlines = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ("order", "product", "quantity", "unit_price_at_sale", "unit_cost_at_sale")
    search_fields = ("order__order_number", "product__sku")