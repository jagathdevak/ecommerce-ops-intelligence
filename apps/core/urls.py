"""URL routing definitions for the Core Operations Intelligence Dashboard."""

from django.urls import path

from apps.core import views

app_name = "core"

urlpatterns = [
    path("", views.system_overview, name="system_overview"),
    path("sales/", views.sales_revenue, name="sales_revenue"),
    path("profitability/", views.profitability, name="profitability"),
    path("orders/", views.orders_fulfilment, name="orders_fulfilment"),
    path("products/", views.products_categories, name="products_categories"),
    path("inventory/", views.inventory_intelligence, name="inventory_intelligence"),
    path("customers/", views.customers_segments, name="customers_segments"),
    path("returns/", views.returns_analysis, name="returns_analysis"),
    path("analyst/", views.ai_analyst, name="ai_analyst"),
    path("data-exchange/", views.data_exchange, name="data_exchange"),
    path("data-exchange/export/<str:export_key>/", views.export_dataset_csv, name="export_dataset_csv"),
]
