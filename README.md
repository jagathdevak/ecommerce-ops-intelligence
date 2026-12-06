# E-Commerce Operations Intelligence & Decision Support System (Project A)

A modular monolith software architecture built with Python and Django, designed for operational analytics, inventory intelligence, and decision support.

## Architecture Philosophy
Built incrementally across five engineering stages:
1. **Skeleton (Current Stage):** Modular folder layout, environment configuration, routing, database connection, and base templates.
2. **Flesh:** Core domain data models and database schema.
3. **Muscles:** Operational business logic, ETL pipelines, and service-layer rules.
4. **Nerves / Brain:** Predictive intelligence, anomaly detection, and decision-support algorithms.
5. **Skin:** Interactive executive dashboards and data visualizations.

## Directory Structure
- `config/` — Central Django project settings, master URL router, and ASGI/WSGI gateways.
- `apps/core/` — Foundational system module (`services.py` business logic separated from `views.py`).
- `templates/` — Global HTML layout templates.
- `static/` — Global CSS and client-side assets.

## Local Setup (Windows PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py runserver
