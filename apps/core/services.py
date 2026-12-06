"""
Business Logic Layer for the Core module.
Strictly separated from HTTP views and HTML templates.
"""

from django.conf import settings
from django.db import connection


def get_system_health_status() -> dict:
    """
    Verifies foundational skeleton components (database connectivity,
    environment mode, and active engine) without exposing secrets.
    """
    db_engine = settings.DATABASES["default"]["ENGINE"].split(".")[-1]

    try:
        connection.ensure_connection()
        database_connected = True
    except Exception:
        database_connected = False

    return {
        "system_name": "E-Commerce Operations Intelligence & Decision Support System",
        "architecture_stage": "Stage 1: Skeleton (Foundational Architecture)",
        "debug_mode": settings.DEBUG,
        "database_engine": db_engine,
        "database_connected": database_connected,
        "registered_modules": [
            app for app in settings.INSTALLED_APPS if app.startswith("apps.")
        ],
    }