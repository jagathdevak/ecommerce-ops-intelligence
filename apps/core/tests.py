"""Automated smoke tests for the Core module Skeleton."""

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