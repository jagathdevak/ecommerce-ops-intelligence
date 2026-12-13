# E-Commerce Operations Intelligence Suite

An end-to-end **Django 5** operational analytics, inventory governance, data exchange, and read-only AI decision-support platform built with a dark-navy/cyan SaaS theme, strict non-PII compliance, and atomic database transactions.

---

## Key Features

### 1. Nine Operational Analytics Dashboards
* **Overview (`/`):** Live KPI cards, infrastructure health badge, top-selling SKUs, reorder alerts, and inline read-only AI Q&A.
* **Sales & Revenue (`/sales/`):** Interactive GET filters (date range, category, product SKU) with Chart.js revenue trends and status breakdowns.
* **Profitability (`/profitability/`):** Realized gross profit and margin analytics powered by historical `unit_cost_at_sale` and `unit_price_at_sale` snapshots.
* **Orders & Fulfilment (`/orders/`):** Order lifecycle pipeline (`PENDING`, `PROCESSING`, `SHIPPED`, `DELIVERED`, `CANCELLED`, `RETURNED`), delivery SLA hours, and non-PII order ledger.
* **Products & Categories (`/products/`):** Catalog performance, supplier lead times, stock levels, and unit economics.
* **Inventory Intelligence (`/inventory/`):** Stock health statuses (`LOW`, `HEALTHY`, `OUT`), reorder-point deficits, stock valuation, and immutable `StockMovement` audit logs.
* **Customers & Segments (`/customers/`):** Privacy-safe cohort analytics across `RETAIL`, `VIP`, and `WHOLESALE` segments and regions—zero personal names or emails exposed.
* **Returns Analysis (`/returns/`):** Recorded `RETURNED` order and unit rates calculated against non-cancelled denominators with small-sample disclosures.
* **AI Operations Analyst (`/analyst/`):** Dedicated conversational decision-support workspace with session-bounded PRG (Post/Redirect/Get) history, a 1-click prompt library, registered read-only tools directory, and diagnostic status badges.

### 2. Schema-Validated Data Import & Export Center (`/data-exchange/`)
* **Multi-Format Atomic Upload:** Upload `.csv`, `.json`, or SQL `INSERT INTO ... VALUES (...);` scripts across 6 relational schemas (`categories`, `suppliers`, `products`, `inventory`, `customers`, `orders`).
* **Strict Validation & Rollback:** Validates column headers, data types, and foreign-key references inside `transaction.atomic()`—if any row fails, zero partial rows are committed.
* **One-Click CSV Exports:** Download clean UTF-8, non-PII CSV reports for Products, Inventory Alerts, Orders Ledger, Unit Economics, and Stock Movements.

### 3. Custom Dark-Theme Django Admin (`/admin/`)
* Styled in `#090e1a` dark navy and `#38bdf8` cyan to match the main analytics suite, complete with header navigation pills back to the dashboard and Data Exchange.

### 4. Security & Data Integrity Guardrails
* **Atomic Concurrency Control:** `transaction.atomic()` and `select_for_update()` row locking prevent negative inventory and race conditions.
* **Strict Non-PII Policy:** Customer full names and email addresses are stripped from all dashboards, CSV exports, and AI agent answers.
* **Read-Only AI Execution:** Natural-language queries dispatch strictly to an allowlisted `TOOL_REGISTRY` (`ask_agent()`) with zero database write permissions.

---

## Tech Stack
* **Backend:** Python 3.12+, Django 5
* **Frontend:** Django Templates, Custom Dark-Glass CSS, Chart.js 4.4 (`json_script`)
* **Database:** SQLite (dev) / PostgreSQL-ready Django ORM
* **Testing:** `django.test` suite (41 automated unit, service, view, and integration tests)

---

## Quick Start

```powershell
# 1. Activate your virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Apply migrations and seed demo data
python manage.py migrate
python manage.py seed_demo_data

# 3. Run the 41-test verification suite
python manage.py test

# 4. Start the local server
python manage.py runserver