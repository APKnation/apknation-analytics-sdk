"""Excel (.xlsx) and CSV import. All rows are validated first; one bad row imports nothing."""
import csv
import hashlib
import io
import math
import re
import sqlite3
import zipfile
from collections import Counter
from contextvars import ContextVar
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from pydantic import ValidationError

from . import store, uploads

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


TEXT = {
    "size": ("File is too large (5 MB maximum). Split it.", "File ni kubwa mno (mwisho MB 5). Ligawe."),
    "type": ("Use an .xlsx or .csv file", "Tumia file la .xlsx au .csv"),
    "duplicate": ("Column names repeat in the first row", "Majina ya columns yanajirudia kwenye mstari wa kwanza"),
    "rows": ("Too many rows (20,000 maximum). Split the file.", "Mistari ni zaidi ya 20,000. Gawa file."),
    "unreadable": ("The file cannot be read. Check that it is a real .xlsx or .csv.", "File haisomeki. Hakikisha ni .xlsx au .csv halisi."),
    "empty": ("No data below the column names", "File halina data chini ya majina ya columns"),
    "choose": ("Choose a column for: {0}", "Chagua column ya: {0}"),
    "reused": ("Column \"{0}\" is selected more than once. Each field needs its own column.",
               "Column \"{0}\" imechaguliwa zaidi ya mara moja. Kila sehemu inahitaji column yake."),
    "row": ("Row {0}: {1}", "Mstari {0}: {1}"),
    "missing": ("{0} is missing", "{0} haipo"),
    "nan": ('{0} is not a number: "{1}"', '{0} si namba: "{1}"'),
    "negative": ("{0} cannot be negative", "{0} haiwezi kuwa chini ya sifuri"),
    "baddate": ('Cannot read date: "{0}"', 'Tarehe haisomeki: "{0}"'),
    "zero": ("Quantity must be more than zero", "Idadi lazima iwe zaidi ya sifuri"),
    "long": ("A value is too long or too large", "Thamani ni ndefu au kubwa mno"),
    "name": ("Product name", "Jina la bidhaa"),
    "product": ("Product", "Bidhaa"),
    "quantity": ("Quantity", "Idadi"),
    "price": ("Price", "Bei"),
    "cost": ("Cost", "Gharama"),
    "discount": ("Discount", "Punguzo"),
    "total": ("Total", "Jumla"),
}
_lang: ContextVar[str] = ContextVar("lang", default="en")


def say(key: str, *args) -> str:
    return TEXT[key][_lang.get() == "sw"].format(*args)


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
        raise ImportFailed([say("size")])
    name = filename.lower()
    book = None
    try:
        if name.endswith(".xlsx"):
            if sum(f.file_size for f in zipfile.ZipFile(io.BytesIO(data)).infolist()) > MAX_UNPACKED:
                raise ImportFailed([say("size")])
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            source = book.worksheets[0].iter_rows(values_only=True)
        elif name.endswith(".csv"):
            source = _csv_rows(data)
        else:
            raise ImportFailed([say("type")])
        header: list[str] = []
        rows = []
        for number, raw in enumerate(source, start=1):
            cells = list(raw[:MAX_COLUMNS])
            if not any(_text(c) for c in cells):
                continue
            if not header:
                header = [_text(c) or f"Column {i + 1}" for i, c in enumerate(cells)]
                if len(set(header)) != len(header):
                    raise ImportFailed([say("duplicate")])
                continue
            rows.append((number, cells + [None] * (len(header) - len(cells))))
            if len(rows) > MAX_ROWS:
                raise ImportFailed([say("rows")])
    except ImportFailed:
        raise
    except Exception:
        raise ImportFailed([say("unreadable")]) from None
    finally:
        if book:
            book.close()
    if not rows:
        raise ImportFailed([say("empty")])
    return header, rows


def preview(filename: str, data: bytes, lang: str = "en") -> dict:
    _lang.set(lang)
    header, rows = read_table(filename, data)
    lower = {h.lower().replace("_", " "): h for h in header}
    suggest = {
        kind: {field: next((lower[s] for s in synonyms if s in lower), None) for field, synonyms in fields.items()}
        for kind, fields in FIELDS.items()
    }
    return {"columns": header, "sample": [[_text(c) for c in cells[: len(header)]] for _, cells in rows[:5]],
            "rows": len(rows), "suggested": suggest}


def _number(value, label: str, decimal: str = ".", optional: bool = False) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = float(value)
    else:
        raw = _text(value)
        if not raw:
            if optional:
                return None
            raise ValueError(say("missing", say(label)))
        # Drops currency text and symbols ("KES", "$", "/=") and the thousands separator.
        cleaned = re.sub(r"^[^\d\-]{1,5}|\s*(/=|/-|[^\d.,]{1,4})$|\s", "", raw)
        cleaned = cleaned.replace("." if decimal == "," else ",", "").replace(",", ".")
        try:
            result = float(cleaned)
        except ValueError:
            raise ValueError(say("nan", say(label), raw[:30])) from None
    if not math.isfinite(result) or result < 0:
        raise ValueError(say("negative", say(label)))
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
            raise ValueError(say("baddate", raw[:30]))
    return found if found.tzinfo else found.replace(tzinfo=zone)


def run(con: sqlite3.Connection, tenant: int, kind: str, filename: str, data: bytes,
        mapping: dict, date_order: str, zone: ZoneInfo, decimal: str = ".", lang: str = "en") -> dict:
    _lang.set(lang)
    header, rows = read_table(filename, data)
    columns = {f: header.index(c) for f, c in mapping.items() if f in FIELDS[kind] and c in header}
    used = list(columns.values())
    if repeated := next((i for i in used if used.count(i) > 1), None):
        raise ImportFailed([say("reused", header[repeated])])
    required = {"sales": ["date", "product", "quantity"], "products": ["name"]}[kind]
    missing = [f for f in required if f not in columns]
    if kind == "sales" and "price" not in columns and "total" not in columns:
        missing.append("price / total")
    if missing:
        raise ImportFailed([say("choose", ", ".join(missing))])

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
                    raise ValueError(say("missing", say("name")))
                given = _text(cell("id"))
                old = ids.get(given or name) or by_name.get(name.casefold())
                key = old[0] if old else given or name
                price, cost = _number(cell("price"), "price", decimal, True), _number(cell("cost"), "cost", decimal, True)
                # A blank cell keeps what is already stored.
                if price is None and old and old[2] is not None:
                    price = old[2] / 100
                if cost is None and old and old[3] is not None:
                    cost = old[3] / 100
                products[key] = store.Product(id=key, name=name, price=price, cost=cost)
                continue

            product = _text(cell("product"))
            if not product:
                raise ValueError(say("missing", say("product")))
            old = ids.get(product) or by_name.get(product.casefold())
            key = old[0] if old else product
            if not old:
                products[key] = store.Product(id=key, name=product)
            quantity = _number(cell("quantity"), "quantity", decimal)
            if not quantity:
                raise ValueError(say("zero"))
            discount = _number(cell("discount"), "discount", decimal, True) or 0
            price = _number(cell("price"), "price", decimal, True)
            if price is None:
                total = _number(cell("total"), "total", decimal)
                price = math.ceil(total / quantity * 100) / 100
                # Rounding the unit price up is taken back here, so the line total stays exact.
                discount = max(0.0, round(price * quantity - total, 2))
            when = _date(cell("date"), date_order, zone)
            status = _text(cell("status")) or None
            item = store.Item(productId=key, quantity=quantity, price=price, discount=discount,
                              cost=_number(cell("cost"), "cost", decimal, True))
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
            errors.append(say("row", number, say("long")))
        except ValueError as error:
            errors.append(say("row", number, error))
        if len(errors) >= 10:
            break

    if errors:
        raise ImportFailed(errors)
    store.save(con, tenant, list(products.values()), list(orders.values()))
    uploads.record(con, tenant, kind, filename, len(rows), list(orders), [k for k in products if k not in ids])
    days = [o.date.astimezone(zone).date() for o in orders.values()]
    return {"rows": len(rows), "products": len(products), "orders": len(orders),
            "from": str(min(days)) if days else None, "to": str(max(days)) if days else None}
