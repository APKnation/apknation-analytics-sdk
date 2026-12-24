"""Excel (.xlsx) and CSV import. All rows are validated first; one bad row imports nothing."""
import csv
import hashlib
import io
import math
import re
import sqlite3
import zipfile
from collections import Counter
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from pydantic import ValidationError

from . import store

MAX_BYTES = 5 * 1024 * 1024
MAX_UNPACKED = 60 * 1024 * 1024
MAX_ROWS = 20_000
MAX_COLUMNS = 100

FIELDS = {
    "sales": {
        "date": ["date", "tarehe", "sale date", "order date", "created"],
        "product": ["product", "bidhaa", "item", "product name", "sku", "description"],
        "quantity": ["quantity", "qty", "idadi", "units"],
        "price": ["unit price", "price", "bei", "selling price"],
        "total": ["total", "amount", "jumla", "line total"],
        "cost": ["unit cost", "cost", "buying price", "bei ya kununua", "gharama"],
        "discount": ["discount", "punguzo"],
        "order": ["order", "order id", "receipt", "receipt no", "invoice", "risiti"],
        "status": ["status", "hali"],
    },
    "products": {
        "name": ["name", "product", "bidhaa", "product name", "item", "jina"],
        "id": ["id", "sku", "code", "barcode", "product id"],
        "price": ["price", "selling price", "unit price", "bei", "bei ya kuuza"],
        "cost": ["cost", "buying price", "unit cost", "bei ya kununua", "gharama"],
    },
}
DATE_FORMATS = {"dmy": ("%d/%m/%Y", "%d-%m-%Y"), "mdy": ("%m/%d/%Y", "%m-%d-%Y")}


class ImportFailed(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__(errors[0])
        self.errors = errors


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _csv_rows(data: bytes):
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = data.decode("cp1252", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(content[:4096].split("\n")[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return csv.reader(io.StringIO(content), dialect)


def read_table(filename: str, data: bytes) -> tuple[list[str], list[tuple[int, list]]]:
    """Header names and (file row number, cells) for every non-empty row of the first sheet."""
    if len(data) > MAX_BYTES:
        raise ImportFailed(["File ni kubwa mno (mwisho MB 5). Ligawe."])
    name = filename.lower()
    book = None
    try:
        if name.endswith(".xlsx"):
            if sum(f.file_size for f in zipfile.ZipFile(io.BytesIO(data)).infolist()) > MAX_UNPACKED:
                raise ImportFailed(["File ni kubwa mno. Ligawe."])
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            source = book.worksheets[0].iter_rows(values_only=True)
        elif name.endswith(".csv"):
            source = _csv_rows(data)
        else:
            raise ImportFailed(["Tumia file la .xlsx au .csv"])
        header: list[str] = []
        rows = []
        for number, raw in enumerate(source, start=1):
            cells = list(raw[:MAX_COLUMNS])
            if not any(_text(c) for c in cells):
                continue
            if not header:
                header = [_text(c) or f"Column {i + 1}" for i, c in enumerate(cells)]
                if len(set(header)) != len(header):
                    raise ImportFailed(["Majina ya columns yanajirudia kwenye mstari wa kwanza"])
                continue
            rows.append((number, cells + [None] * (len(header) - len(cells))))
            if len(rows) > MAX_ROWS:
                raise ImportFailed([f"Mistari ni zaidi ya {MAX_ROWS:,}. Gawa file."])
    except ImportFailed:
        raise
    except Exception:
        raise ImportFailed(["File haisomeki. Hakikisha ni .xlsx au .csv halisi."]) from None
    finally:
        if book:
            book.close()
    if not rows:
        raise ImportFailed(["File halina data chini ya majina ya columns"])
    return header, rows


def preview(filename: str, data: bytes) -> dict:
    header, rows = read_table(filename, data)
    lower = {h.lower().replace("_", " "): h for h in header}
    suggest = {
        kind: {field: next((lower[s] for s in synonyms if s in lower), None) for field, synonyms in fields.items()}
        for kind, fields in FIELDS.items()
    }
    return {"columns": header, "sample": [[_text(c) for c in cells[: len(header)]] for _, cells in rows[:5]],
            "rows": len(rows), "suggested": suggest}


def _number(value, label: str, optional: bool = False) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = float(value)
    else:
        raw = _text(value)
        if not raw:
            if optional:
                return None
            raise ValueError(f"{label} haipo")
        # Accepts "KES 1,200.50" and "1 200". A comma is a thousands separator.
        cleaned = re.sub(r"^[A-Za-z]{2,4}\.?\s*|\s*(/=|/-)$|[,\s]", "", raw)
        try:
            result = float(cleaned)
        except ValueError:
            raise ValueError(f'{label} si namba: "{raw[:30]}"') from None
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{label} haiwezi kuwa chini ya sifuri")
    return result


def _date(value, order: str, zone: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        found = value
    elif isinstance(value, date):
        found = datetime.combine(value, time())
    else:
        raw = _text(value)
        found = None
        try:
            found = datetime.fromisoformat(raw)
        except ValueError:
            for pattern in DATE_FORMATS[order]:
                for suffix in ("", " %H:%M", " %H:%M:%S"):
                    try:
                        found = datetime.strptime(raw, pattern + suffix)
                    except ValueError:
                        continue
        if found is None:
            raise ValueError(f'Tarehe haisomeki: "{raw[:30]}"')
    return found if found.tzinfo else found.replace(tzinfo=zone)


def run(con: sqlite3.Connection, tenant: int, kind: str, filename: str, data: bytes,
        mapping: dict, date_order: str, zone: ZoneInfo) -> dict:
    header, rows = read_table(filename, data)
    columns = {f: header.index(c) for f, c in mapping.items() if f in FIELDS[kind] and c in header}
    required = {"sales": ["date", "product", "quantity"], "products": ["name"]}[kind]
    missing = [f for f in required if f not in columns]
    if kind == "sales" and "price" not in columns and "total" not in columns:
        missing.append("price au total")
    if missing:
        raise ImportFailed([f"Chagua column ya: {', '.join(missing)}"])

    existing = con.execute("SELECT id, name, price, cost FROM products WHERE tenant_id = ?", (tenant,)).fetchall()
    ids = {r[0]: r for r in existing}
    by_name = {r[1].casefold(): r for r in existing}
    products: dict[str, store.Product] = {}
    orders: dict[str, store.Order] = {}
    seen: Counter = Counter()
    errors: list[str] = []

    for number, cells in rows:
        cell = lambda field: cells[columns[field]] if field in columns else None
        try:
            if kind == "products":
                name = _text(cell("name"))
                if not name:
                    raise ValueError("Jina la bidhaa halipo")
                given = _text(cell("id"))
                old = ids.get(given or name) or by_name.get(name.casefold())
                key = old[0] if old else given or name
                price, cost = _number(cell("price"), "Bei", True), _number(cell("cost"), "Gharama", True)
                # A blank cell keeps what is already stored.
                if price is None and old and old[2] is not None:
                    price = old[2] / 100
                if cost is None and old and old[3] is not None:
                    cost = old[3] / 100
                products[key] = store.Product(id=key, name=name, price=price, cost=cost)
                continue

            product = _text(cell("product"))
            if not product:
                raise ValueError("Bidhaa haipo")
            old = ids.get(product) or by_name.get(product.casefold())
            key = old[0] if old else product
            if not old:
                products[key] = store.Product(id=key, name=product)
            quantity = _number(cell("quantity"), "Idadi")
            if not quantity:
                raise ValueError("Idadi lazima iwe zaidi ya sifuri")
            discount = _number(cell("discount"), "Punguzo", True) or 0
            price = _number(cell("price"), "Bei", True)
            if price is None:
                total = _number(cell("total"), "Jumla")
                price = math.ceil(total / quantity * 100) / 100
                # Rounding the unit price up is taken back here, so the line total stays exact.
                discount = max(0.0, round(price * quantity - total, 2))
            when = _date(cell("date"), date_order, zone)
            status = _text(cell("status")) or None
            item = store.Item(productId=key, quantity=quantity, price=price, discount=discount,
                              cost=_number(cell("cost"), "Gharama", True))
            order_id = _text(cell("order"))
            if not order_id:
                # No receipt number: identify the row by its content, so uploading it again does not double it.
                content = f"{when.isoformat()}|{key}|{quantity}|{price}|{discount}"
                seen[content] += 1
                order_id = "file-" + hashlib.sha256(f"{content}|{seen[content]}".encode()).hexdigest()[:32]
            if order_id in orders:
                orders[order_id].items.append(item)
            else:
                orders[order_id] = store.Order(id=order_id, date=when, status=status, items=[item])
        except ValidationError:
            errors.append(f"Mstari {number}: thamani ni ndefu au kubwa mno")
        except ValueError as error:
            errors.append(f"Mstari {number}: {error}")
        if len(errors) >= 10:
            break

    if errors:
        raise ImportFailed(errors)
    store.save(con, tenant, list(products.values()), list(orders.values()))
    days = [o.date.astimezone(zone).date() for o in orders.values()]
    return {"rows": len(rows), "products": len(products), "orders": len(orders),
            "from": str(min(days)) if days else None, "to": str(max(days)) if days else None}
