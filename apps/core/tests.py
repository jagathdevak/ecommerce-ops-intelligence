"""Automated smoke, navigation, service, and dashboard integration tests for the Core module."""

import json
import re
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
from django.urls import resolve, reverse
from django.utils import timezone
from django.utils.html import escape

from apps.analytics.services import get_overview_dashboard_data, get_recent_orders
from apps.catalog.models import Product
from apps.core.services import get_system_health_status
from apps.core.views import NAV_ITEMS
from apps.inventory.models import InventoryRecord, StockMovement
from apps.orders.models import Customer, Order, OrderItem


class CoreSkeletonSmokeTests(TestCase):
    """Verifies foundational services and routing remain intact."""

    def test_system_health_service_returns_connected_status(self):
        status = get_system_health_status()
        self.assertTrue(status["database_connected"])
        self.assertIn("apps.core.apps.CoreConfig", status["registered_modules"])

    def test_system_overview_route_returns_200(self):
        response = self.client.get(reverse("core:system_overview"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Core Infrastructure Status")


class Milestone1NavigationAndLayoutTests(TestCase):
    """Verifies multi-page URL resolution, shared layout inheritance, and navigation state."""

    EXPECTED_ROUTES = (
        ("core:system_overview", "/", "Overview", "dashboard/overview.html"),
        ("core:sales_revenue", "/sales/", "Sales & Revenue", "dashboard/sales_revenue.html"),
        ("core:profitability", "/profitability/", "Profitability", "dashboard/profitability.html"),
        ("core:orders_fulfilment", "/orders/", "Orders & Fulfilment", "dashboard/orders_fulfilment.html"),
        ("core:products_categories", "/products/", "Products & Categories", "dashboard/products_categories.html"),
        ("core:inventory_intelligence", "/inventory/", "Inventory Intelligence", "dashboard/inventory_intelligence.html"),
        ("core:customers_segments", "/customers/", "Customers & Segments", "dashboard/customers_segments.html"),
        ("core:returns_analysis", "/returns/", "Returns Analysis", "dashboard/returns_analysis.html"),
        ("core:ai_analyst", "/analyst/", "AI Operations Analyst", "dashboard/ai_analyst.html"),
    )

    def test_all_nine_routes_resolve_and_render_with_shared_sidebar(self):
        self.assertEqual(len(NAV_ITEMS), 9)
        for url_name, expected_path, label, expected_template in self.EXPECTED_ROUTES:
            with self.subTest(url_name=url_name):
                resolved_path = reverse(url_name)
                self.assertEqual(resolved_path, expected_path)
                match = resolve(expected_path)
                self.assertEqual(match.view_name, url_name)

                response = self.client.get(resolved_path)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "base.html")
                self.assertTemplateUsed(response, expected_template)
                self.assertContains(response, "Core Infrastructure Status")
                self.assertContains(response, escape(label))
                self.assertContains(response, 'class="nav-link active"')
                for nav_item in NAV_ITEMS:
                    self.assertContains(response, f'href="{reverse(nav_item["url_name"])}"')


class Milestone2OverviewServiceAndEmptyStateTests(TestCase):
    """Verifies Milestone 2 analytics services on an empty database."""

    def test_overview_services_handle_empty_database_safely(self):
        self.assertEqual(get_recent_orders(), [])

        data = get_overview_dashboard_data()
        self.assertEqual(data["financials"]["total_revenue"], Decimal("0.00"))
        self.assertEqual(data["financials"]["gross_profit"], Decimal("0.00"))
        self.assertEqual(data["financials"]["gross_margin_pct"], Decimal("0.00"))
        self.assertEqual(data["financials"]["avg_order_value"], Decimal("0.00"))
        self.assertEqual(data["financials"]["order_count"], 0)
        self.assertEqual(data["sla"]["avg_delivery_hours"], 0.0)
        self.assertEqual(data["low_stock_count"], 0)
        self.assertEqual(data["returns"]["returned_count"], 0)
        self.assertEqual(data["returns"]["non_cancelled_count"], 0)
        self.assertEqual(data["returns"]["return_rate_pct"], Decimal("0.00"))
        self.assertEqual(data["recent_orders"], [])
        self.assertFalse(data["revenue_profit_chart"]["has_data"])

        response = self.client.get(reverse("core:system_overview"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No valid order revenue recorded yet")
        self.assertContains(response, "No orders recorded in the database yet")


class Milestone3SalesAndProfitabilityViewTests(TestCase):
    """Verifies Sales & Revenue and Profitability views, GET filters, JSON charts, and read-only integrity."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_sales_revenue_page_unfiltered_and_filtered(self):
        before_orders = Order.objects.count()
        response = self.client.get(reverse("core:sales_revenue"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        self.assertContains(response, "$2224.76")
        self.assertContains(response, "$741.59")
        self.assertContains(response, "Peripherals")

        match = re.search(
            r'<script id="sales-charts-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        charts = json.loads(match.group(1))
        self.assertTrue(charts["trend"]["has_data"])
        self.assertEqual(charts["category"]["revenue"], [1219.83, 559.98, 444.95])

        filtered = self.client.get(reverse("core:sales_revenue"), {"category": "peripherals"})
        self.assertEqual(filtered.status_code, 200)
        self.assertContains(filtered, "$1219.83")
        self.assertNotContains(filtered, "$2224.76")
        self.assertEqual(Order.objects.count(), before_orders)

    def test_profitability_page_unfiltered_filtered_and_invalid_filter_handling(self):
        response = self.client.get(reverse("core:profitability"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        self.assertContains(response, "$1221.76")
        self.assertContains(response, "54.92%")
        self.assertContains(response, "$1003.00")

        match = re.search(
            r'<script id="profitability-charts-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        charts = json.loads(match.group(1))
        self.assertTrue(charts["rev_cogs_profit"]["has_data"])
        self.assertEqual(charts["rev_cogs_profit"]["gross_profit"], [715.83, 249.98, 255.95])

        bad_date = self.client.get(reverse("core:profitability"), {"date_from": "not-a-date"})
        self.assertEqual(bad_date.status_code, 200)
        self.assertContains(bad_date, escape("Invalid 'Date From' ignored"))


class Milestone4OperationalViewsTests(TestCase):
    """Verifies Orders & Fulfilment, Products & Categories, and Inventory Intelligence views."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_orders_fulfilment_page_renders_non_pii_ledger_and_json_charts(self):
        response = self.client.get(reverse("core:orders_fulfilment"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        self.assertContains(response, "27.0 hrs")
        match = re.search(
            r'<script id="orders-charts-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        charts = json.loads(match.group(1))
        self.assertTrue(charts["status_pipeline"]["has_data"])

        for customer in Customer.objects.all():
            self.assertNotIn(customer.full_name, html)
            self.assertNotIn(customer.email, html)

    def test_products_categories_and_inventory_intelligence_pages(self):
        prod_resp = self.client.get(reverse("core:products_categories"), {"q": "SKU-MON-301"})
        self.assertEqual(prod_resp.status_code, 200)
        self.assertContains(prod_resp, "SKU-MON-301")
        self.assertContains(prod_resp, "$559.98")

        inv_resp = self.client.get(reverse("core:inventory_intelligence"), {"stock_status": "LOW"})
        self.assertEqual(inv_resp.status_code, 200)
        html = inv_resp.content.decode("utf-8")
        self.assertContains(inv_resp, "SKU-MON-301")
        self.assertContains(inv_resp, "Reorder Alert")

        match = re.search(
            r'<script id="inventory-charts-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        charts = json.loads(match.group(1))
        self.assertTrue(charts["stock_vs_rop"]["has_data"])


class OperationsDashboardViewTests(TestCase):
    """Verifies Stage 5 Overview KPIs, charts, recent orders, KPI links, and read-only AI Q&A."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_overview_service_computes_accurate_kpis_returns_and_chart_data(self):
        data = get_overview_dashboard_data()

        self.assertEqual(data["financials"]["total_revenue"], Decimal("2224.76"))
        self.assertEqual(data["financials"]["gross_profit"], Decimal("1221.76"))
        self.assertEqual(data["financials"]["gross_margin_pct"], Decimal("54.92"))
        self.assertEqual(data["financials"]["avg_order_value"], Decimal("741.59"))
        self.assertEqual(data["financials"]["order_count"], 3)
        self.assertEqual(data["sla"]["avg_delivery_hours"], 27.0)
        self.assertEqual(data["low_stock_count"], 3)

        self.assertEqual(data["returns"]["returned_count"], 0)
        self.assertEqual(data["returns"]["non_cancelled_count"], 3)
        self.assertEqual(data["returns"]["return_rate_pct"], Decimal("0.00"))

        chart = data["revenue_profit_chart"]
        self.assertTrue(chart["has_data"])
        self.assertEqual(
            chart["labels"],
            ["Peripherals", "Monitors & Displays", "Audio & Streaming"],
        )
        self.assertEqual(chart["revenue"], [1219.83, 559.98, 444.95])
        self.assertEqual(chart["gross_profit"], [715.83, 249.98, 255.95])

    def test_return_rate_calculation_with_recorded_return_order(self):
        customer = Customer.objects.first()
        product = Product.objects.first()
        returned_order = Order.objects.create(
            order_number="ORD-RET-TEST-01",
            customer=customer,
            status=Order.Status.RETURNED,
            ordered_at=timezone.now(),
        )
        OrderItem.objects.create(
            order=returned_order,
            product=product,
            quantity=1,
            unit_price_at_sale=product.selling_price,
            unit_cost_at_sale=product.unit_cost,
        )

        data = get_overview_dashboard_data()
        self.assertEqual(data["returns"]["returned_count"], 1)
        self.assertEqual(data["returns"]["non_cancelled_count"], 4)
        self.assertEqual(data["returns"]["return_rate_pct"], Decimal("25.00"))
        self.assertEqual(data["financials"]["total_revenue"], Decimal("2224.76"))

    def test_recent_orders_single_query_and_zero_pii_exposure(self):
        with self.assertNumQueries(1):
            recent = get_recent_orders(limit=6)

        self.assertEqual(len(recent), 4)
        for row in recent:
            self.assertNotIn("full_name", row)
            self.assertNotIn("email", row)
            self.assertIn("order_number", row)
            self.assertIn("order_value", row)
            self.assertIn("item_units", row)

    def test_dashboard_renders_clickable_kpis_chart_json_and_non_pii_recent_orders(self):
        response = self.client.get(reverse("core:system_overview"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        self.assertContains(response, "$2224.76")
        self.assertContains(response, "$1221.76")
        self.assertContains(response, "54.92%")
        self.assertContains(response, "$741.59")
        self.assertContains(response, "27.0 hrs")
        self.assertContains(response, "0.00%")
        self.assertContains(response, "SKU-MON-301")

        expected_kpi_targets = (
            ('data-kpi="revenue"', reverse("core:sales_revenue")),
            ('data-kpi="profit"', reverse("core:profitability")),
            ('data-kpi="aov"', reverse("core:sales_revenue")),
            ('data-kpi="sla"', reverse("core:orders_fulfilment")),
            ('data-kpi="inventory"', reverse("core:inventory_intelligence")),
            ('data-kpi="returns"', reverse("core:returns_analysis")),
        )
        for kpi_attr, target_url in expected_kpi_targets:
            self.assertIn(f'href="{target_url}" class="card kpi-link" {kpi_attr}', html)

        match = re.search(
            r'<script id="overview-rev-profit-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        parsed_chart = json.loads(match.group(1))
        self.assertTrue(parsed_chart["has_data"])
        self.assertEqual(parsed_chart["revenue"], [1219.83, 559.98, 444.95])

        for customer in Customer.objects.all():
            self.assertNotIn(customer.full_name, html)
            self.assertNotIn(customer.email, html)

    def test_dashboard_post_queries_ai_agent_read_only(self):
        before_counts = (
            Product.objects.count(),
            InventoryRecord.objects.count(),
            StockMovement.objects.count(),
            Order.objects.count(),
        )
        response = self.client.post(
            reverse("core:system_overview"),
            {"question": "Which products are running low on stock?"},
        )
        after_counts = (
            Product.objects.count(),
            InventoryRecord.objects.count(),
            StockMovement.objects.count(),
            Order.objects.count(),
        )
        self.assertEqual(before_counts, after_counts)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "get_low_stock_products")
        self.assertContains(response, "Low-Stock Reorder Alerts")


class Milestone5CustomersAndReturnsViewTests(TestCase):
    """Verifies Customers & Segments and Returns Analysis views, non-PII compliance, and charts."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_customers_segments_page_renders_non_pii_cohorts_and_charts(self):
        response = self.client.get(reverse("core:customers_segments"))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        self.assertContains(response, "$2224.76")
        match = re.search(
            r'<script id="customers-charts-data" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        charts = json.loads(match.group(1))
        self.assertTrue(charts["segment_revenue"]["has_data"])

        for customer in Customer.objects.all():
            self.assertNotIn(customer.full_name, html)
            self.assertNotIn(customer.email, html)

    def test_returns_analysis_page_reflects_zero_and_recorded_returns(self):
        response = self.client.get(reverse("core:returns_analysis"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "0.00%")
        self.assertContains(response, "Zero recorded RETURNED orders exist")

        # Record a return order and verify /returns/ reflects it
        customer = Customer.objects.first()
        product = Product.objects.get(sku="SKU-MON-301")
        ret_order = Order.objects.create(
            order_number="ORD-M5-RET-VIEW",
            customer=customer,
            status=Order.Status.RETURNED,
            ordered_at=timezone.now(),
        )
        OrderItem.objects.create(
            order=ret_order,
            product=product,
            quantity=1,
            unit_price_at_sale=product.selling_price,
            unit_cost_at_sale=product.unit_cost,
        )

        updated = self.client.get(reverse("core:returns_analysis"))
        self.assertEqual(updated.status_code, 200)
        self.assertContains(updated, "25.00%")
        self.assertContains(updated, "ORD-M5-RET-VIEW")
        self.assertContains(updated, "Small Sample")


class AdminThemeAndDataExchangeTests(TestCase):
    """Verifies custom dark Django Admin theme, schema-validated SQL/CSV uploads, and CSV exports."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_custom_dark_admin_template_renders(self):
        response = self.client.get("/admin/login/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/base_site.html")
        self.assertContains(response, "Ops Intelligence")
        self.assertContains(response, "--body-bg: #090e1a")

    def test_sql_insert_upload_validates_schema_and_imports_atomically(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        sql_payload = (
            b"INSERT INTO catalog_product (sku, name, category_slug, supplier_name, unit_cost, selling_price, initial_stock) "
            b"VALUES ('SKU-SQL-999', 'SQL Uploaded Dock', 'peripherals', 'Apex Precision Ltd', 45.00, 99.00, 14);"
        )
        upload = SimpleUploadedFile("new_products.sql", sql_payload, content_type="application/sql")
        response = self.client.post(
            reverse("core:data_exchange"),
            {"dataset": "products", "data_file": upload},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Schema Validated")
        prod = Product.objects.get(sku="SKU-SQL-999")
        self.assertEqual(prod.inventory.quantity_on_hand, 14)

    def test_invalid_schema_upload_rolls_back_completely(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        before_count = Product.objects.count()
        bad_csv = SimpleUploadedFile(
            "bad.csv",
            b"sku,name,category_slug,supplier_name,unit_cost,selling_price\n"
            b"SKU-GOOD-1,Good Item,peripherals,Apex Precision Ltd,10.00,20.00\n"
            b"SKU-BAD-2,Bad Item,non-existent-cat,Apex Precision Ltd,10.00,20.00\n",
            content_type="text/csv",
        )
        response = self.client.post(
            reverse("core:data_exchange"),
            {"dataset": "products", "data_file": bad_csv},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Transaction Rolled Back")
        self.assertEqual(Product.objects.count(), before_count)

    def test_csv_exports_stream_clean_non_pii_data(self):
        for export_key in ("products", "inventory", "orders", "profitability", "stock_movements"):
            with self.subTest(export_key=export_key):
                resp = self.client.get(reverse("core:export_dataset_csv", args=[export_key]))
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
                body = resp.content.decode("utf-8")
                for customer in Customer.objects.all():
                    self.assertNotIn(customer.full_name, body)
                    self.assertNotIn(customer.email, body)



class Milestone6AIAnalystWorkspaceTests(TestCase):
    """Verifies dedicated AI Operations Analyst session memory, PRG safety, diagnostics, and clear action."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_ai_analyst_workspace_session_history_diagnostics_and_clear(self):
        url = reverse("core:ai_analyst")
        before_counts = (
            Product.objects.count(),
            InventoryRecord.objects.count(),
            StockMovement.objects.count(),
            Customer.objects.count(),
            Order.objects.count(),
        )

        # 1. Initial GET renders prompt library and registered tools
        initial = self.client.get(url)
        self.assertEqual(initial.status_code, 200)
        self.assertContains(initial, "Read-Only Guardrail Active")
        self.assertContains(initial, "get_low_stock_products")

        # 2. First valid question redirects via PRG (302 -> 200) and records SUCCESS turn
        r1 = self.client.post(url, {"action": "ask", "question": "Show total revenue and profit margin"}, follow=True)
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, "Status: SUCCESS")
        self.assertContains(r1, "$2224.76")

        # 3. Subsequent GET refresh does NOT duplicate the prior turn
        r_refresh = self.client.get(url)
        self.assertEqual(r_refresh.status_code, 200)
        self.assertEqual(len(self.client.session["ai_analyst_history"]), 1)

        # 4. Second unsupported question records fallback turn while preserving prior turn
        r2 = self.client.post(url, {"action": "ask", "question": "What is the weather forecast in Kochi?"}, follow=True)
        self.assertEqual(r2.status_code, 200)
        self.assertContains(r2, "Status: UNSUPPORTED")
        self.assertContains(r2, "Show total revenue and profit margin")
        self.assertEqual(len(self.client.session["ai_analyst_history"]), 2)

        # 5. Clear action redirects via PRG and resets session transcript
        r3 = self.client.post(url, {"action": "clear"}, follow=True)
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(self.client.session["ai_analyst_history"], [])
        self.assertContains(r3, "No questions asked in this session yet")

        # 6. Zero database mutations occurred
        after_counts = (
            Product.objects.count(),
            InventoryRecord.objects.count(),
            StockMovement.objects.count(),
            Customer.objects.count(),
            Order.objects.count(),
        )
        self.assertEqual(before_counts, after_counts)
