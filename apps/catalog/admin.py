from django.contrib import admin
from apps.catalog.models import Category, Product, Supplier


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "created_at")
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name",)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "lead_time_days", "reliability_score", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "contact_email")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "category", "supplier", "unit_cost", "selling_price", "is_active")
    list_filter = ("category", "supplier", "is_active")
    search_fields = ("sku", "name")