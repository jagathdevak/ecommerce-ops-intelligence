"""
Central Django Settings for Project A:
E-Commerce Operations Intelligence & Decision Support System.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 1. BASE DIRECTORY RESOLUTION
# Resolve points to: C:\Users\jagat\projectaproto
BASE_DIR = Path(__file__).resolve().parent.parent

# 2. LOAD ENVIRONMENT VARIABLES FROM .env
load_dotenv(BASE_DIR / ".env")

# 3. CORE SECURITY SETTINGS
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-fallback-key-for-dev-only")

# Convert string "True"/"False" from .env into a real Python boolean
DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() == "true"

# Split comma-separated hostnames into a Python list
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]

# 4. APPLICATION MODULE REGISTRATION (Modular Monolith)
INSTALLED_APPS = [
    # Built-in Django system modules
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Project A domain modules
    "apps.core.apps.CoreConfig",
    "apps.catalog.apps.CatalogConfig",
    "apps.inventory.apps.InventoryConfig",
    "apps.orders.apps.OrdersConfig",
    "apps.analytics.apps.AnalyticsConfig",
    "apps.ai_agent.apps.AiAgentConfig",

]

# 5. MIDDLEWARE PIPELINE (Request/Response security & session hooks)
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# 6. MASTER URL ROUTING & SERVER GATEWAYS
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# 7. PRESENTATION LAYER: TEMPLATES CONFIGURATION
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],  # Global templates folder
        "APP_DIRS": True,                   # Also look inside each app's templates/ folder
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# 8. DATABASE CONFIGURATION (SQLite default, clean PostgreSQL path)
DB_ENGINE = os.getenv("DB_ENGINE", "sqlite3").lower()

if DB_ENGINE == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME", "projectaproto"),
            "USER": os.getenv("DB_USER", ""),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / os.getenv("DB_NAME", "db.sqlite3"),
        }
    }

# 9. PASSWORD VALIDATION
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# 10. INTERNATIONALIZATION & TIMEZONE
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# 11. STATIC ASSETS (CSS, JS, Images)
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

# 12. DEFAULT PRIMARY KEY TYPE
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"