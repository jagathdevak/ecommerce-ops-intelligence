"""
Real-World Schema-Validated Data Import & CSV Export Engine.
Supports CSV, JSON, and SQL INSERT INTO uploads with strict schema/type validation,
atomic rollback on errors, and transactional inventory/order consistency.
"""

import csv
import io
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.analytics.services import (
    get_inventory_intelligence_analytics,
    get_orders_fulfilment_analytics,
    get_products_categories_analytics,
    get_profitability_analytics,
)
from apps.catalog.models import Category, Product, Supplier
from apps.inventory.models import InventoryRecord, StockMovement
from apps.inventory.services import record_stock_movement
from apps.orders.models import Customer, Order
from apps.orders.services import create_order_with_items, transition_order_status


DATASET_SCHEMAS = {
    "categories": {
        "label": "Categories (Catalog)",
        "required_columns": ["name"],
        "optional_columns": ["slug", "description"],
        "sample_csv": "name,slug,description\nNetworking,networking,Routers switches and access points\n",
        "sample_sql": "INSERT INTO catalog_category (name, slug, description) VALUES ('Networking', 'networking', 'Routers switches and access points');\n",
    },
    "suppliers": {
        "label": "Suppliers (Vendors)",
        "required_columns": ["name", "lead_time_days"],
        "optional_columns": ["contact_email", "reliability_score", "is_active"],
        "sample_csv": "name,lead_time_days,contact_email,reliability_score\nHyperLink Logistics,4,orders@hyperlink.example.com,97.50\n",
        "sample_sql": "INSERT INTO catalog_supplier (name, lead_time_days, contact_email, reliability_score) VALUES ('HyperLink Logistics', 4, 'orders@hyperlink.example.com', 97.50);\n",
    },
    "products": {
        "label": "Products & Initial Stock (SKUs)",
        "required_columns": ["sku", "name", "category_slug", "supplier_name", "unit_cost", "selling_price"],
        "optional_columns": ["initial_stock", "reorder_point", "safety_stock", "is_active"],
        "sample_csv": "sku,name,category_slug,supplier_name,unit_cost,selling_price,initial_stock,reorder_point,safety_stock\nSKU-NET-501,WiFi 7 Mesh Router,networking,HyperLink Logistics,95.00,189.99,25,8,4\n",
        "sample_sql": "INSERT INTO catalog_product (sku, name, category_slug, supplier_name, unit_cost, selling_price, initial_stock, reorder_point, safety_stock) VALUES ('SKU-NET-501', 'WiFi 7 Mesh Router', 'networking', 'HyperLink Logistics', 95.00, 189.99, 25, 8, 4);\n",
    },
    "inventory": {
        "label": "Inventory Stock Adjustments & Thresholds",
        "required_columns": ["sku", "quantity_delta"],
        "optional_columns": ["movement_type", "reorder_point", "safety_stock", "reference_code", "notes"],
        "sample_csv": "sku,quantity_delta,movement_type,reorder_point,safety_stock,reference_code,notes\nSKU-MSE-101,30,INBOUND_RESTOCK,15,5,PO-2026-88,Quarterly replenishment\n",
        "sample_sql": "INSERT INTO inventory_stockmovement (sku, quantity_delta, movement_type, reference_code, notes) VALUES ('SKU-MSE-101', 30, 'INBOUND_RESTOCK', 'PO-2026-88', 'Quarterly replenishment');\n",
    },
    "customers": {
        "label": "Customers (CRM Cohorts)",
        "required_columns": ["customer_code", "full_name", "email", "region", "segment"],
        "optional_columns": [],
        "sample_csv": "customer_code,full_name,email,region,segment\nCUST-501,Rohan Kulkarni,rohan.k@example.com,West,VIP\n",
        "sample_sql": "INSERT INTO orders_customer (customer_code, full_name, email, region, segment) VALUES ('CUST-501', 'Rohan Kulkarni', 'rohan.k@example.com', 'West', 'VIP');\n",
    },
    "orders": {
        "label": "Orders & Line Items (Transactional)",
        "required_columns": ["order_number", "customer_code", "sku", "quantity"],
        "optional_columns": ["status", "ordered_at"],
        "sample_csv": "order_number,customer_code,sku,quantity,status,ordered_at\nORD-2026-901,CUST-501,SKU-NET-501,2,DELIVERED,2026-12-10T10:30:00Z\n",
        "sample_sql": "INSERT INTO orders_order (order_number, customer_code, sku, quantity, status) VALUES ('ORD-2026-901', 'CUST-501', 'SKU-NET-501', 2, 'DELIVERED');\n",
    },
}


class SchemaValidationError(Exception):
    """Raised when uploaded file structure or row values fail schema validation."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _parse_bool(val, default: bool = True) -> bool:
    if val is None or str(val).strip() == "":
        return default
    norm = str(val).strip().lower()
    if norm in {"1", "true", "yes", "y"}:
        return True
    if norm in {"0", "false", "no", "n"}:
        return False
    raise ValueError(f"Invalid boolean '{val}'")


def _parse_decimal(val, field_name: str, min_val: Decimal = Decimal("0.00")) -> Decimal:
    try:
        dec = Decimal(str(val).strip())
    except (InvalidOperation, AttributeError):
        raise ValueError(f"'{field_name}' must be a valid decimal number (got '{val}')")
    if dec < min_val:
        raise ValueError(f"'{field_name}' must be >= {min_val} (got {dec})")
    return dec


def _parse_int(val, field_name: str, min_val: int | None = None) -> int:
    try:
        num = int(str(val).strip())
    except (ValueError, TypeError):
        raise ValueError(f"'{field_name}' must be an integer (got '{val}')")
    if min_val is not None and num < min_val:
        raise ValueError(f"'{field_name}' must be >= {min_val} (got {num})")
    return num


def _parse_sql_insert_records(raw_text: str) -> list[dict]:
    """
    Parses SQL INSERT INTO table (col1, col2, ...) VALUES (...), (...); statements
    into normalized dictionaries for schema validation.
    """
    pattern = re.compile(
        r"INSERT\s+INTO\s+[`\"\[\w\.]+[`\"\]]?\s*\(([^)]+)\)\s*VALUES\s*(.+?);",
        re.IGNORECASE | re.DOTALL,
    )
    matches = list(pattern.finditer(raw_text))
    if not matches:
        raise SchemaValidationError(
            ["No valid SQL 'INSERT INTO table (columns) VALUES (...);' statements found."]
        )

    records: list[dict] = []
    for match in matches:
        cols = [c.strip().strip('`"[]').lower() for c in match.group(1).split(",")]
        values_blob = match.group(2).strip()

        # Split top-level tuple groups "(...), (...)"
        tuples: list[str] = []
        depth = 0
        in_quote = False
        buf = []
        for ch in values_blob:
            if ch == "'" and (not buf or buf[-1] != "\\"):
                in_quote = not in_quote
            if not in_quote:
                if ch == "(":
                    if depth == 0:
                        buf = []
                    else:
                        buf.append(ch)
                    depth += 1
                    continue
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        tuples.append("".join(buf))
                        continue
            if depth > 0:
                buf.append(ch)

        for tup in tuples:
            row_reader = csv.reader([tup], quotechar="'", skipinitialspace=True)
            vals = next(row_reader)
            if len(vals) != len(cols):
                raise SchemaValidationError(
                    [f"SQL column count ({len(cols)}) does not match value count ({len(vals)}) in tuple ({tup})."]
                )
            row_dict = {}
            for col, raw_v in zip(cols, vals):
                cleaned = raw_v.strip()
                if cleaned.upper() == "NULL":
                    cleaned = ""
                row_dict[col] = cleaned
            records.append(row_dict)

    return records


def parse_uploaded_records(filename: str, raw_bytes: bytes) -> list[dict]:
    """Parses CSV, JSON, or SQL INSERT file bytes into normalized lower-case key dicts."""
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SchemaValidationError(["File must be UTF-8 encoded text (CSV, JSON, or SQL)."])

    lower_name = filename.lower().strip()
    if lower_name.endswith(".json"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SchemaValidationError([f"Invalid JSON syntax: {exc}"])
        if not isinstance(parsed, list) or not all(isinstance(r, dict) for r in parsed):
            raise SchemaValidationError(["JSON upload must be a top-level list of row objects."])
        return [{str(k).strip().lower(): v for k, v in row.items()} for row in parsed]

    if lower_name.endswith(".sql"):
        return _parse_sql_insert_records(text)

    if lower_name.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise SchemaValidationError(["CSV file is missing a header row."])
        rows = []
        for raw_row in reader:
            if not any(v is not None and str(v).strip() != "" for v in raw_row.values()):
                continue
            rows.append(
                {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items() if k is not None}
            )
        return rows

    raise SchemaValidationError(
        ["Unsupported file extension. Please upload a .csv, .json, or .sql file."]
    )


def validate_and_import_dataset(dataset_key: str, filename: str, raw_bytes: bytes) -> dict:
    """
    Validates schema & business rules for the chosen dataset and imports atomically.
    Rolls back the entire transaction if any row fails validation.
    """
    if dataset_key not in DATASET_SCHEMAS:
        raise SchemaValidationError([f"Unknown target table/dataset '{dataset_key}'."])

    schema = DATASET_SCHEMAS[dataset_key]
    rows = parse_uploaded_records(filename, raw_bytes)
    if not rows:
        raise SchemaValidationError(["Uploaded file contains 0 data rows."])

    # Header/column check across all rows
    present_cols = set().union(*(r.keys() for r in rows))
    missing_cols = [c for c in schema["required_columns"] if c not in present_cols]
    if missing_cols:
        raise SchemaValidationError(
            [f"Schema mismatch for {schema['label']}: missing required column(s): {', '.join(missing_cols)}."]
        )

    errors: list[str] = []
    created_count = 0
    updated_count = 0

    with transaction.atomic():
        if dataset_key == "categories":
            for idx, row in enumerate(rows, start=1):
                name = str(row.get("name", "")).strip()
                if not name:
                    errors.append(f"Row {idx}: 'name' cannot be blank.")
                    continue
                slug = slugify(str(row.get("slug", "")).strip() or name)
                desc = str(row.get("description", "")).strip()
                _, created = Category.objects.update_or_create(
                    slug=slug,
                    defaults={"name": name, "description": desc},
                )
                created_count += int(created)
                updated_count += int(not created)

        elif dataset_key == "suppliers":
            for idx, row in enumerate(rows, start=1):
                try:
                    name = str(row.get("name", "")).strip()
                    if not name:
                        raise ValueError("'name' cannot be blank")
                    lead_days = _parse_int(row.get("lead_time_days"), "lead_time_days", min_val=1)
                    email = str(row.get("contact_email", "")).strip()
                    rel_raw = row.get("reliability_score", "")
                    rel_score = (
                        _parse_decimal(rel_raw, "reliability_score", Decimal("0.00"))
                        if str(rel_raw).strip() != ""
                        else Decimal("95.00")
                    )
                    if rel_score > Decimal("100.00"):
                        raise ValueError("'reliability_score' cannot exceed 100.00")
                    is_active = _parse_bool(row.get("is_active"), default=True)
                except ValueError as exc:
                    errors.append(f"Row {idx}: {exc}")
                    continue

                _, created = Supplier.objects.update_or_create(
                    name=name,
                    defaults={
                        "lead_time_days": lead_days,
                        "contact_email": email,
                        "reliability_score": rel_score,
                        "is_active": is_active,
                    },
                )
                created_count += int(created)
                updated_count += int(not created)

        elif dataset_key == "products":
            for idx, row in enumerate(rows, start=1):
                try:
                    sku = str(row.get("sku", "")).strip().upper()
                    name = str(row.get("name", "")).strip()
                    cat_slug = str(row.get("category_slug", "")).strip()
                    sup_name = str(row.get("supplier_name", "")).strip()
                    if not sku or not name:
                        raise ValueError("'sku' and 'name' are required")
                    category = Category.objects.filter(slug=cat_slug).first()
                    if not category:
                        raise ValueError(f"Unknown category_slug '{cat_slug}'")
                    supplier = Supplier.objects.filter(name=sup_name).first()
                    if not supplier:
                        raise ValueError(f"Unknown supplier_name '{sup_name}'")
                    unit_cost = _parse_decimal(row.get("unit_cost"), "unit_cost", Decimal("0.00"))
                    selling_price = _parse_decimal(row.get("selling_price"), "selling_price", Decimal("0.01"))
                    init_stock_raw = row.get("initial_stock", "")
                    rop_raw = row.get("reorder_point", "")
                    safety_raw = row.get("safety_stock", "")
                    init_stock = _parse_int(init_stock_raw, "initial_stock", min_val=0) if str(init_stock_raw).strip() != "" else 0
                    rop = _parse_int(rop_raw, "reorder_point", min_val=0) if str(rop_raw).strip() != "" else 10
                    safety = _parse_int(safety_raw, "safety_stock", min_val=0) if str(safety_raw).strip() != "" else 5
                    is_active = _parse_bool(row.get("is_active"), default=True)
                except ValueError as exc:
                    errors.append(f"Row {idx}: {exc}")
                    continue

                product, created = Product.objects.update_or_create(
                    sku=sku,
                    defaults={
                        "name": name,
                        "category": category,
                        "supplier": supplier,
                        "unit_cost": unit_cost,
                        "selling_price": selling_price,
                        "is_active": is_active,
                    },
                )
                inv, inv_created = InventoryRecord.objects.get_or_create(
                    product=product,
                    defaults={
                        "quantity_on_hand": init_stock,
                        "reorder_point": rop,
                        "safety_stock": safety,
                    },
                )
                if not inv_created:
                    if str(rop_raw).strip() != "":
                        inv.reorder_point = rop
                    if str(safety_raw).strip() != "":
                        inv.safety_stock = safety
                    inv.save()
                elif init_stock > 0:
                    StockMovement.objects.create(
                        product=product,
                        movement_type=StockMovement.MovementType.INBOUND_RESTOCK,
                        quantity_delta=init_stock,
                        reference_code=f"UPLOAD-{sku}",
                        notes="Initial stock from catalog upload",
                    )
                created_count += int(created)
                updated_count += int(not created)

        elif dataset_key == "inventory":
            valid_mv_types = set(StockMovement.MovementType.values)
            for idx, row in enumerate(rows, start=1):
                try:
                    sku = str(row.get("sku", "")).strip().upper()
                    product = Product.objects.filter(sku=sku).first()
                    if not product:
                        raise ValueError(f"Unknown product SKU '{sku}'")
                    delta = _parse_int(row.get("quantity_delta"), "quantity_delta")
                    mv_type = str(row.get("movement_type", "")).strip().upper() or (
                        StockMovement.MovementType.INBOUND_RESTOCK
                        if delta >= 0
                        else StockMovement.MovementType.ADJUSTMENT
                    )
                    if mv_type not in valid_mv_types:
                        raise ValueError(f"Invalid movement_type '{mv_type}'")
                    ref_code = str(row.get("reference_code", "")).strip() or "BULK-UPLOAD"
                    notes = str(row.get("notes", "")).strip() or "Schema-validated upload"

                    inv, _ = InventoryRecord.objects.get_or_create(product=product)
                    if str(row.get("reorder_point", "")).strip() != "":
                        inv.reorder_point = _parse_int(row.get("reorder_point"), "reorder_point", min_val=0)
                    if str(row.get("safety_stock", "")).strip() != "":
                        inv.safety_stock = _parse_int(row.get("safety_stock"), "safety_stock", min_val=0)
                    inv.save()

                    if delta != 0:
                        record_stock_movement(
                            product=product,
                            quantity_delta=delta,
                            movement_type=mv_type,
                            reference_code=ref_code,
                            notes=notes,
                        )
                    updated_count += 1
                except Exception as exc:
                    errors.append(f"Row {idx}: {exc}")

        elif dataset_key == "customers":
            valid_segments = set(Customer.Segment.values)
            for idx, row in enumerate(rows, start=1):
                try:
                    code = str(row.get("customer_code", "")).strip().upper()
                    full_name = str(row.get("full_name", "")).strip()
                    email = str(row.get("email", "")).strip().lower()
                    region = str(row.get("region", "")).strip()
                    segment = str(row.get("segment", "")).strip().upper()
                    if not code or not full_name or not email or not region:
                        raise ValueError("customer_code, full_name, email, and region are required")
                    if "@" not in email:
                        raise ValueError(f"Invalid email '{email}'")
                    if segment not in valid_segments:
                        raise ValueError(f"Invalid segment '{segment}' (expected RETAIL, VIP, or WHOLESALE)")
                except ValueError as exc:
                    errors.append(f"Row {idx}: {exc}")
                    continue

                _, created = Customer.objects.update_or_create(
                    customer_code=code,
                    defaults={
                        "full_name": full_name,
                        "email": email,
                        "region": region,
                        "segment": segment,
                    },
                )
                created_count += int(created)
                updated_count += int(not created)

        elif dataset_key == "orders":
            grouped_orders: dict[str, dict] = {}
            valid_statuses = set(Order.Status.values)
            for idx, row in enumerate(rows, start=1):
                try:
                    ord_num = str(row.get("order_number", "")).strip().upper()
                    cust_code = str(row.get("customer_code", "")).strip().upper()
                    sku = str(row.get("sku", "")).strip().upper()
                    qty = _parse_int(row.get("quantity"), "quantity", min_val=1)
                    status = str(row.get("status", "")).strip().upper() or Order.Status.PENDING
                    if status not in valid_statuses:
                        raise ValueError(f"Invalid status '{status}'")
                    if Order.objects.filter(order_number=ord_num).exists():
                        raise ValueError(f"Order '{ord_num}' already exists")
                    customer = Customer.objects.filter(customer_code=cust_code).first()
                    if not customer:
                        raise ValueError(f"Unknown customer_code '{cust_code}'")
                    product = Product.objects.filter(sku=sku).first()
                    if not product:
                        raise ValueError(f"Unknown product SKU '{sku}'")

                    ordered_at_raw = str(row.get("ordered_at", "")).strip()
                    if ordered_at_raw:
                        parsed_dt = datetime.fromisoformat(ordered_at_raw.replace("Z", "+00:00"))
                        if timezone.is_naive(parsed_dt):
                            parsed_dt = timezone.make_aware(parsed_dt)
                    else:
                        parsed_dt = timezone.now()

                    if ord_num not in grouped_orders:
                        grouped_orders[ord_num] = {
                            "customer": customer,
                            "status": status,
                            "ordered_at": parsed_dt,
                            "items": [],
                        }
                    grouped_orders[ord_num]["items"].append({"product": product, "quantity": qty})
                except Exception as exc:
                    errors.append(f"Row {idx}: {exc}")

            if not errors:
                for ord_num, payload in grouped_orders.items():
                    try:
                        order_obj = create_order_with_items(
                            order_number=ord_num,
                            customer=payload["customer"],
                            line_items=payload["items"],
                            ordered_at=payload["ordered_at"],
                        )
                        if payload["status"] != Order.Status.PENDING:
                            transition_order_status(order_obj, payload["status"])
                        created_count += 1
                    except Exception as exc:
                        errors.append(f"Order {ord_num}: {exc}")

        if errors:
            raise SchemaValidationError(errors)

    return {
        "dataset_label": schema["label"],
        "rows_processed": len(rows),
        "created": created_count,
        "updated": updated_count,
    }


def generate_csv_export(export_key: str) -> tuple[str, str]:
    """
    Generates (filename, csv_content) for operational CSV downloads.
    Strictly preserves non-PII guarantees on orders and customer exports.
    """
    buf = io.StringIO()
    writer = csv.writer(buf)
    stamp = timezone.now().strftime("%Y%m%d")

    if export_key == "products":
        data = get_products_categories_analytics()
        writer.writerow([
            "sku", "name", "category", "supplier", "lead_time_days",
            "unit_cost", "selling_price", "on_hand", "units_sold",
            "valid_revenue", "gross_profit", "realized_margin_pct",
        ])
        for r in data["catalog_rows"]:
            writer.writerow([
                r["sku"], r["name"], r["category_name"], r["supplier_name"],
                r["lead_time_days"], r["unit_cost"], r["selling_price"],
                r["on_hand"], r["units_sold"], r["revenue"],
                r["gross_profit"], r["realized_margin_pct"],
            ])
        return f"ops_products_catalog_{stamp}.csv", buf.getvalue()

    if export_key == "inventory":
        data = get_inventory_intelligence_analytics()
        writer.writerow([
            "sku", "product_name", "category", "supplier", "lead_time_days",
            "quantity_on_hand", "reorder_point", "safety_stock",
            "rop_deficit", "stock_value", "status",
        ])
        for r in data["inventory_rows"]:
            writer.writerow([
                r["sku"], r["product_name"], r["category_name"], r["supplier_name"],
                r["lead_time_days"], r["quantity_on_hand"], r["reorder_point"],
                r["safety_stock"], r["deficit"], r["stock_value"], r["status_label"],
            ])
        return f"ops_inventory_health_{stamp}.csv", buf.getvalue()

    if export_key == "orders":
        data = get_orders_fulfilment_analytics()
        writer.writerow([
            "order_number", "ordered_at", "status", "customer_code",
            "segment", "region", "item_units", "order_value", "delivery_sla_hours",
        ])
        for r in data["order_ledger"]:
            writer.writerow([
                r["order_number"], r["ordered_at"].isoformat(), r["status"],
                r["customer_code"], r["segment"], r["region"],
                r["item_units"], r["order_value"],
                r["sla_hours"] if r["sla_hours"] is not None else "",
            ])
        return f"ops_orders_non_pii_{stamp}.csv", buf.getvalue()

    if export_key == "profitability":
        data = get_profitability_analytics()
        writer.writerow([
            "sku", "product_name", "category", "units_sold",
            "revenue", "cogs", "gross_profit", "profit_per_unit", "margin_pct",
        ])
        for r in data["profit_by_product"]:
            writer.writerow([
                r["sku"], r["product_name"], r["category_name"], r["units_sold"],
                r["revenue"], r["cogs"], r["gross_profit"],
                r["profit_per_unit"], r["margin_pct"],
            ])
        return f"ops_unit_economics_{stamp}.csv", buf.getvalue()

    if export_key == "stock_movements":
        movements = StockMovement.objects.select_related("product").order_by("-recorded_at")[:500]
        writer.writerow([
            "recorded_at", "sku", "product_name", "movement_type",
            "quantity_delta", "reference_code", "notes",
        ])
        for mv in movements:
            writer.writerow([
                mv.recorded_at.isoformat(), mv.product.sku, mv.product.name,
                mv.movement_type, mv.quantity_delta, mv.reference_code, mv.notes,
            ])
        return f"ops_stock_movements_{stamp}.csv", buf.getvalue()

    raise ValueError(f"Unknown export dataset '{export_key}'")

