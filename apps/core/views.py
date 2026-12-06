"""
HTTP Request/Response handlers for the Core module.
Delegates all system checks and business logic to services.py.
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from apps.core.services import get_system_health_status


def system_overview(request: HttpRequest) -> HttpResponse:
    """Renders the foundational skeleton status page."""
    status_context = get_system_health_status()
    return render(request, "base.html", context=status_context)