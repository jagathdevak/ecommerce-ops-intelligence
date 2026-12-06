"""Automated smoke and dashboard integration tests for the Core module."""

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.services import get_system_health_status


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


class OperationsDashboardViewTests(TestCase):
    """Verifies Stage 5 dashboard KPI rendering and interactive AI agent POST queries."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_data")

    def test_dashboard_displays_live_seeded_kpis_and_alerts(self):
        response = self.client.get(reverse("core:system_overview"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "$2224.76")
        self.assertContains(response, "SKU-MON-301")

    def test_dashboard_post_queries_ai_agent_read_only(self):
        response = self.client.post(
            reverse("core:system_overview"),
            {"question": "Which products are running low on stock?"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "get_low_stock_products")
        self.assertContains(response, "Low-Stock Reorder Alerts")