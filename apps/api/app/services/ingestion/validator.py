import csv
import io
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MB (FR-02)
MAX_ROWS = 500_000  # 500k rows (FR-02)

DEFAULT_STATUS_MAP: dict[str, str] = {
    "paid": "paid",
    "fulfilled": "fulfilled",
    "completed": "completed",
    "complete": "completed",
    "shipped": "fulfilled",
    "delivered": "completed",
    "canceled": "canceled",
    "cancelled": "canceled",
    "void": "canceled",
    "pending": "pending",
    "unpaid": "pending",
}

# Optional columns: when a file has the column its values are validated and stored; when it
# does not, what the store already has is kept (an older products.csv never wipes costs).
OPTIONAL_COLUMNS: dict[str, list[str]] = {
    "orders": ["external_customer_id", "region"],
    "order_items": ["line_discount"],
    "products": ["category", "unit_cost", "stock_on_hand", "lead_time_days"],
    "refunds": ["returned_quantity"],
}
MAX_REGION_LENGTH = 64

REQUIRED_COLUMNS: dict[str, list[str]] = {
    "orders": ["external_order_id", "ordered_at", "status", "currency"],
    "order_items": ["external_order_id", "external_line_id", "sku", "quantity", "unit_price"],
    "products": ["sku", "name"],
    "refunds": ["external_refund_id", "external_line_id", "external_order_id", "refunded_at", "amount"],
}


@dataclass
class ValidationErrorItem:
    file: str
    row: int
    code: str
    field: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "row": self.row,
            "code": self.code,
            "field": self.field,
            "message": self.message,
        }


@dataclass
class StagedImportData:
    orders: list[dict[str, Any]] = field(default_factory=list)
    order_items: list[dict[str, Any]] = field(default_factory=list)
    products: list[dict[str, Any]] = field(default_factory=list)
    refunds: list[dict[str, Any]] = field(default_factory=list)
    errors: list[ValidationErrorItem] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)


def parse_minor_units(raw: str) -> int:
    """Convert decimal currency string to integer minor units using exact Decimal."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty monetary value")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal amount: {raw}") from exc
    if not dec.is_finite():
        raise ValueError(f"Non-finite amount: {raw}")
    return int((dec * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def parse_iso_timestamp(raw: str) -> datetime:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty timestamp")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


CsvSource = bytes | Path


def _err(kind: str, row: int, code: str, field_name: str, message: str) -> ValidationErrorItem:
    return ValidationErrorItem(file=kind, row=row, code=code, field=field_name, message=message)


def _open_csv(
    source: CsvSource, kind: str, errors: list[ValidationErrorItem]
) -> tuple[list[str] | None, Iterator[dict[str, str]]]:
    """Open a CSV for streaming. Returns (header names, row iterator); rows are read lazily
    so memory does not grow with file size. Problems are appended to `errors`."""
    size = source.stat().st_size if isinstance(source, Path) else len(source)
    if size > MAX_FILE_BYTES:
        errors.append(_err(kind, 0, "file_too_large", "file", "File exceeds 50 MB MVP limit."))
        return None, iter(())

    handle: TextIO = (
        source.open("r", encoding="utf-8-sig", newline="")
        if isinstance(source, Path)
        else io.TextIOWrapper(io.BytesIO(source), encoding="utf-8-sig", newline="")
    )
    reader = csv.DictReader(handle)
    try:
        fieldnames = reader.fieldnames
    except UnicodeDecodeError:
        handle.close()
        errors.append(_err(kind, 1, "invalid_encoding", "file", "File must be UTF-8 encoded."))
        return None, iter(())
    except csv.Error as exc:
        handle.close()
        errors.append(_err(kind, 1, "malformed_csv", "file", f"Malformed CSV header: {exc}."))
        return None, iter(())
    if fieldnames is None:
        handle.close()
        errors.append(_err(kind, 0, "missing_headers", "headers", "CSV file has no header row."))
        return None, iter(())

    def rows() -> Iterator[dict[str, str]]:
        idx = 1
        try:
            for idx, row in enumerate(reader, start=2):
                if idx - 1 > MAX_ROWS:
                    errors.append(
                        _err(kind, idx, "too_many_rows", "file", "File exceeds 500,000 row MVP limit.")
                    )
                    return
                yield row
        except UnicodeDecodeError:
            errors.append(
                _err(kind, idx + 1, "invalid_encoding", "file", "File must be UTF-8 encoded.")
            )
        except csv.Error as exc:
            errors.append(_err(kind, idx + 1, "malformed_csv", "file", f"Malformed CSV row: {exc}."))
        finally:
            handle.close()

    return list(fieldnames), rows()


def _mapped_headers(fieldnames: list[str], col_map: dict[str, str]) -> set[str]:
    return set(fieldnames) | {canonical for canonical, src in col_map.items() if src in fieldnames}


def _apply_column_map(row: dict[str, str], col_map: dict[str, str]) -> dict[str, str]:
    if not col_map:
        return row
    mapped = dict(row)
    for canonical, source in col_map.items():
        if source in row:
            mapped[canonical] = row[source]
    return mapped


def validate_import_files(
    files: Mapping[str, CsvSource],
    store_currency: str,
    mapping: dict[str, Any] | None = None,
) -> StagedImportData:
    mapping = mapping or {}
    col_maps: dict[str, dict[str, str]] = mapping.get("columns", {})
    status_map: dict[str, str] = {**DEFAULT_STATUS_MAP, **mapping.get("statuses", {})}

    result = StagedImportData()
    seen_orders: set[str] = set()
    seen_lines: set[tuple[str, str]] = set()
    seen_skus: set[str] = set()
    seen_refunds: set[str] = set()

    # 1. Products (optional)
    if "products" in files:
        fieldnames, raw_rows = _open_csv(files["products"], "products", result.errors)
        cmap = col_maps.get("products", {})
        headers: set[str] = set()
        if fieldnames is not None:
            headers = _mapped_headers(fieldnames, cmap)
            for req in REQUIRED_COLUMNS["products"]:
                if req not in headers:
                    result.errors.append(
                        ValidationErrorItem("products", 1, "missing_column", req, f"Missing required column '{req}'.")
                    )
        for idx, raw in enumerate(raw_rows, start=2):
            row = _apply_column_map(raw, cmap)
            sku = (row.get("sku") or "").strip()
            name = (row.get("name") or "").strip()
            category = (row.get("category") or "Unknown").strip() or "Unknown"
            if not sku:
                result.errors.append(ValidationErrorItem("products", idx, "missing_value", "sku", "SKU is required."))
                continue
            if not name:
                result.errors.append(ValidationErrorItem("products", idx, "missing_value", "name", "Product name is required."))
                continue
            extras: dict[str, int | None] = {}
            bad = False
            for column, key, parse in (
                ("unit_cost", "unit_cost_minor", parse_minor_units),
                ("stock_on_hand", "stock_on_hand", int),
                ("lead_time_days", "lead_time_days", int),
            ):
                if column not in headers:
                    continue
                raw_value = (row.get(column) or "").strip()
                if not raw_value:
                    extras[key] = None  # blank cell: not known for this product
                    continue
                try:
                    parsed = parse(raw_value)
                    if parsed < 0:
                        raise ValueError("negative")
                except ValueError:
                    result.errors.append(
                        ValidationErrorItem(
                            "products", idx, "invalid_amount" if column == "unit_cost" else "invalid_quantity",
                            column, f"{column} must be a non-negative {'amount' if column == 'unit_cost' else 'whole number'}: '{raw_value}'.",
                        )
                    )
                    bad = True
                    break
                extras[key] = parsed
            if bad:
                continue
            if sku in seen_skus:
                continue
            seen_skus.add(sku)
            result.products.append({"sku": sku, "name": name, "category": category, **extras})

    # 2. Orders (required if order_items present)
    if "orders" in files:
        fieldnames, raw_rows = _open_csv(files["orders"], "orders", result.errors)
        cmap = col_maps.get("orders", {})
        headers = set()
        if fieldnames is not None:
            headers = _mapped_headers(fieldnames, cmap)
            for req in REQUIRED_COLUMNS["orders"]:
                if req not in headers:
                    result.errors.append(
                        ValidationErrorItem("orders", 1, "missing_column", req, f"Missing required column '{req}'.")
                    )
        for idx, raw in enumerate(raw_rows, start=2):
            row = _apply_column_map(raw, cmap)
            ext_id = (row.get("external_order_id") or "").strip()
            raw_dt = (row.get("ordered_at") or "").strip()
            raw_status = (row.get("status") or "").strip().lower()
            curr = (row.get("currency") or "").strip().upper()
            ext_cust = (row.get("external_customer_id") or "").strip() or None

            if not ext_id:
                result.errors.append(
                    ValidationErrorItem("orders", idx, "missing_value", "external_order_id", "Order ID is required.")
                )
                continue
            try:
                ordered_at = parse_iso_timestamp(raw_dt)
            except ValueError:
                result.errors.append(
                    ValidationErrorItem("orders", idx, "invalid_timestamp", "ordered_at", f"Invalid ISO timestamp: '{raw_dt}'.")
                )
                continue
            mapped_status = status_map.get(raw_status)
            if not mapped_status:
                result.errors.append(
                    ValidationErrorItem("orders", idx, "invalid_status", "status", f"Unmapped order status: '{raw_status}'.")
                )
                continue
            if curr != store_currency:
                result.errors.append(
                    ValidationErrorItem(
                        "orders",
                        idx,
                        "currency_mismatch",
                        "currency",
                        f"Expected store currency {store_currency}, got '{curr}'.",
                    )
                )
                continue

            order: dict[str, Any] = {
                "external_order_id": ext_id,
                "ordered_at": ordered_at,
                "status": mapped_status,
                "currency": curr,
                "external_customer_id": ext_cust,
            }
            if "region" in headers:
                region = (row.get("region") or "").strip() or None
                if region and len(region) > MAX_REGION_LENGTH:
                    result.errors.append(
                        ValidationErrorItem("orders", idx, "invalid_value", "region",
                                            f"Region is longer than {MAX_REGION_LENGTH} characters.")
                    )
                    continue
                order["region"] = region
            seen_orders.add(ext_id)
            result.orders.append(order)

    # 3. Order Items
    if "order_items" in files:
        fieldnames, raw_rows = _open_csv(files["order_items"], "order_items", result.errors)
        cmap = col_maps.get("order_items", {})
        if fieldnames is not None:
            headers = _mapped_headers(fieldnames, cmap)
            for req in REQUIRED_COLUMNS["order_items"]:
                if req not in headers:
                    result.errors.append(
                        ValidationErrorItem(
                            "order_items", 1, "missing_column", req, f"Missing required column '{req}'."
                        )
                    )
        for idx, raw in enumerate(raw_rows, start=2):
            row = _apply_column_map(raw, cmap)
            ext_order = (row.get("external_order_id") or "").strip()
            ext_line = (row.get("external_line_id") or "").strip()
            sku = (row.get("sku") or "").strip()
            raw_qty = (row.get("quantity") or "").strip()
            raw_price = (row.get("unit_price") or "").strip()
            raw_disc = (row.get("line_discount") or "0").strip() or "0"

            if not ext_order or not ext_line or not sku:
                result.errors.append(
                    ValidationErrorItem(
                        "order_items",
                        idx,
                        "missing_value",
                        "external_order_id/external_line_id/sku",
                        "Order ID, line ID, and SKU are required.",
                    )
                )
                continue
            try:
                qty = int(raw_qty)
                if qty <= 0:
                    raise ValueError("qty <= 0")
            except ValueError:
                result.errors.append(
                    ValidationErrorItem(
                        "order_items", idx, "invalid_quantity", "quantity", f"Quantity must be a positive integer: '{raw_qty}'."
                    )
                )
                continue
            try:
                unit_price_minor = parse_minor_units(raw_price)
                if unit_price_minor < 0:
                    raise ValueError("negative price")
            except ValueError:
                result.errors.append(
                    ValidationErrorItem(
                        "order_items", idx, "invalid_amount", "unit_price", f"Invalid unit_price: '{raw_price}'."
                    )
                )
                continue
            try:
                discount_minor = parse_minor_units(raw_disc)
                if discount_minor < 0:
                    raise ValueError("negative discount")
            except ValueError:
                result.errors.append(
                    ValidationErrorItem(
                        "order_items", idx, "invalid_amount", "line_discount", f"Invalid line_discount: '{raw_disc}'."
                    )
                )
                continue

            if (ext_order, ext_line) in seen_lines:
                continue
            seen_lines.add((ext_order, ext_line))
            result.order_items.append(
                {
                    "external_order_id": ext_order,
                    "external_line_id": ext_line,
                    "sku": sku,
                    "quantity": qty,
                    "unit_price_minor": unit_price_minor,
                    "discount_minor": discount_minor,
                }
            )

    # 4. Refunds (optional)
    if "refunds" in files:
        fieldnames, raw_rows = _open_csv(files["refunds"], "refunds", result.errors)
        cmap = col_maps.get("refunds", {})
        if fieldnames is not None:
            headers = _mapped_headers(fieldnames, cmap)
            for req in REQUIRED_COLUMNS["refunds"]:
                if req not in headers:
                    result.errors.append(
                        ValidationErrorItem("refunds", 1, "missing_column", req, f"Missing required column '{req}'.")
                    )
        for idx, raw in enumerate(raw_rows, start=2):
            row = _apply_column_map(raw, cmap)
            ext_ref = (row.get("external_refund_id") or "").strip()
            ext_line = (row.get("external_line_id") or "").strip()
            ext_order = (row.get("external_order_id") or "").strip()
            raw_dt = (row.get("refunded_at") or "").strip()
            raw_amt = (row.get("amount") or "").strip()
            raw_ret_qty = (row.get("returned_quantity") or "0").strip() or "0"

            if not ext_ref or not ext_line or not ext_order:
                result.errors.append(
                    ValidationErrorItem(
                        "refunds",
                        idx,
                        "missing_value",
                        "external_refund_id/external_line_id/external_order_id",
                        "Refund ID, line ID, and order ID are required.",
                    )
                )
                continue
            try:
                refunded_at = parse_iso_timestamp(raw_dt)
            except ValueError:
                result.errors.append(
                    ValidationErrorItem("refunds", idx, "invalid_timestamp", "refunded_at", f"Invalid ISO timestamp: '{raw_dt}'.")
                )
                continue
            try:
                amount_minor = parse_minor_units(raw_amt)
                if amount_minor < 0:
                    raise ValueError("negative amount")
            except ValueError:
                result.errors.append(
                    ValidationErrorItem("refunds", idx, "invalid_amount", "amount", f"Invalid refund amount: '{raw_amt}'.")
                )
                continue
            try:
                ret_qty = int(raw_ret_qty)
                if ret_qty < 0:
                    raise ValueError("negative returned_quantity")
            except ValueError:
                result.errors.append(
                    ValidationErrorItem(
                        "refunds", idx, "invalid_quantity", "returned_quantity", f"Invalid returned_quantity: '{raw_ret_qty}'."
                    )
                )
                continue

            if ext_ref in seen_refunds:
                continue
            seen_refunds.add(ext_ref)
            result.refunds.append(
                {
                    "external_refund_id": ext_ref,
                    "external_line_id": ext_line,
                    "external_order_id": ext_order,
                    "refunded_at": refunded_at,
                    "amount_minor": amount_minor,
                    "returned_quantity": ret_qty,
                }
            )

    result.counts = {
        "orders": len(result.orders),
        "order_items": len(result.order_items),
        "products": len(result.products),
        "refunds": len(result.refunds),
        "errors": len(result.errors),
    }
    return result
