"""URL routing definitions for the Core module."""

from django.urls import path
from apps.core.views import system_overview

app_name = "core"

urlpatterns = [
    path("", system_overview, name="system_overview"),
]