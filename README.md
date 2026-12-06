# E-Commerce Operations Intelligence & Decision Support System

A modular monolith Django application designed for real-time e-commerce operations intelligence, inventory governance, order lifecycle state management, and read-only natural-language decision support.

---

## Key Capabilities

* **Modular Monolith Architecture**: Clean separation of concerns across six dedicated Django apps (`core`, `catalog`, `inventory`, `orders`, `analytics`, and `ai_agent`) with strict service-layer boundaries.
* **Financial Precision & Referential Integrity**: Uses `Decimal` fields with `ROUND_HALF_UP` quantization for all revenue, COGS, gross profit, and margin calculations, backed by `PROTECT` foreign-key constraints to safeguard historical audit trails.
* **Transactional Inventory & Order Lifecycle Engine**: Atomic stock movements (`StockMovement` audit ledger), low-stock reorder threshold detection, and validated order status transitions (`PENDING` $\rightarrow$ `PROCESSING` $\rightarrow$ `SHIPPED` $\rightarrow$ `DELIVERED` / `CANCELLED` / `RETURNED`).
* **Local-First Operations Intelligence Agent (`apps/ai_agent/`)**: Zero external API dependencies. Uses weighted phrase intent recognition, regex parameter extraction (`SKU-...`, `top N`), explicit ambiguity/unsupported fallbacks, and 7 strictly read-only, non-PII business tools.
* **Full-Screen Executive Web Dashboard**: Responsive dark-mode operations interface with live financial KPI cards, delivery SLA tracking, category performance rollups, low-stock reorder alerts, an interactive read-only AI Analyst console, and pure-CSS ambient motion (zero JS animation dependencies).

---

## Project Structure

```text
projectaproto/
├── config/                     # Project settings, root URL routing, WSGI/ASGI entrypoints
├── apps/
│   ├── core/                   # System health checks, executive dashboard views, smoke & UI tests
│   ├── catalog/                # Categories, suppliers (with lead times), and product SKUs
│   ├── inventory/              # Current stock records, reorder points, safety stock, and stock ledger
│   ├── orders/                 # Customer profiles, orders, line items, and lifecycle state transitions
│   ├── analytics/              # Financial KPIs, category rollups, fulfillment SLA metrics, and snapshots
│   └── ai_agent/               # Local rule-based intent router, read-only tool registry, and responder
├── templates/
│   └── base.html               # Full-screen operations dashboard & AI analyst console UI
├── static/
│   └── css/                    # Static stylesheet assets
├── manage.py
└── README.md
```

---

## Quick Start (Local Setup)

1. **Clone the repository and navigate to the project root:**
   ```powershell
   git clone [https://github.com/jagathdevak/ecommerce-ops-intelligence.git](https://github.com/jagathdevak/ecommerce-ops-intelligence.git)
   cd ecommerce-ops-intelligence
   ```

2. **Create and activate a Python virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install dependencies and apply database migrations:**
   ```powershell
   pip install django
   python manage.py migrate
   ```

4. **Seed realistic operations demo data:**
   ```powershell
   python manage.py seed_demo_data
   ```
   *(Populates 3 categories, 2 suppliers, 5 products, 3 customer profiles, inventory records, and 4 lifecycle orders.)*

5. **Run the development server:**
   ```powershell
   python manage.py runserver
   ```
   Open **`http://127.0.0.1:8000/`** in your browser to access the Operations Intelligence Dashboard, or **`http://127.0.0.1:8000/admin/`** for the Django Admin panel.

---

## Read-Only Operations Analyst Agent

The local agent (`apps/ai_agent/agent.py`) answers natural-language operations questions exclusively through 7 validated, read-only tools in `apps/ai_agent/tools.py`:

| Tool Name | Purpose | Example Prompt |
| :--- | :--- | :--- |
| `get_sales_and_revenue` | Total valid orders, units sold, revenue, COGS, gross profit, margin %, AOV, and category breakdown | *"Show total revenue and profit margin"* |
| `get_order_status_summary` | Order counts by lifecycle status, open backlog, and average delivery SLA hours | *"Give me an order status summary"* |
| `get_top_selling_products` | Ranks active SKUs by units sold and revenue (`limit` validated `1..25`) | *"List top 3 selling products"* |
| `get_low_stock_products` | Active SKUs at or below `reorder_point` with deficit units and supplier lead time | *"Which products are running low on stock?"* |
| `get_inventory_levels` | Current stock levels across all active SKUs or a specific validated SKU | *"Check inventory level for SKU-MSE-101"* |
| `get_product_return_rates` | Per-SKU return rate percentages calculated from `RETURNED` vs. non-cancelled orders | *"What are our product return rates?"* |
| `get_customer_summary` | Non-PII customer distribution grouped by segment and geographic region | *"Summarize customer segments and regions"* |

---

## Verification & Automated Testing

Run Django's system check and full automated test suite (18 tests covering database health, catalog/inventory/order transactions, analytics KPIs, empty/seeded AI agent behavior, argument validation, read-only integrity, and dashboard views):

```powershell
python manage.py check
python manage.py test
```

---

## Development Roadmap

* **Stage 1 (Skeleton)**: Modular monolith scaffolding, settings, core health checks, and smoke tests.
* **Stage 2 (Flesh)**: Normalized relational schema across `catalog`, `inventory`, and `orders` with `PROTECT` integrity and `Decimal` precision.
* **Stage 3 (Muscles)**: Transactional inventory/order services and `analytics` KPI/SLA aggregation engine.
* **Stage 4A & 4B (Intelligence)**: Demo data seeder (`seed_demo_data`) and local rule-based, read-only Operations Analyst Agent (`16/16` tests verified).
* **Stage 5 (Skin — Current)**: Full-screen Operations Intelligence Web Dashboard & interactive AI Analyst console (`18/18` tests verified).
* **Stage 6 (Planned)**: Optional LLM function-calling adapter (Gemini API) plugged directly into `execute_tool()` with automatic fallback to the local rule-based router.
