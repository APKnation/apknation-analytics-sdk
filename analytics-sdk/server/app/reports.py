import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

EXCLUDED_STATUSES = ("cancelled", "canceled", "refunded", "failed", "pending")


def _utc(day: date, tz: ZoneInfo) -> str:
    return datetime.combine(day, time(), tz).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _money(cents) -> float | None:
    return None if pd.isna(cents) else round(float(cents) / 100, 2)


def load_lines(con: sqlite3.Connection, tenant: int, start: date, end: date, tz_name: str) -> pd.DataFrame:
    """Counted sale lines between start and end (inclusive), with revenue and profit in cents."""
    tz = ZoneInfo(tz_name)
    marks = ",".join("?" * len(EXCLUDED_STATUSES))
    lines = pd.read_sql_query(
        f"""SELECT o.id AS order_id, o.date, i.product_id, i.quantity, i.price, i.discount, i.cost
            FROM orders o JOIN order_items i ON i.tenant_id = o.tenant_id AND i.order_id = o.id
            WHERE o.tenant_id = ? AND o.date >= ? AND o.date < ?
              AND lower(coalesce(o.status, '')) NOT IN ({marks})""",
        con,
        params=(tenant, _utc(start, tz), _utc(end + timedelta(days=1), tz), *EXCLUDED_STATUSES),
    )
    lines["cost"] = pd.to_numeric(lines["cost"])
    lines["revenue"] = lines.quantity * lines.price - lines.discount
    # Profit is only known for lines that have a cost; it is never guessed.
    lines["profit"] = lines.revenue - lines.quantity * lines.cost
    lines["costed_revenue"] = lines.revenue.where(lines.cost.notna(), 0)
    return lines


def summary(con: sqlite3.Connection, tenant: int, start: date, end: date, tz_name: str, top: int = 10) -> dict:
    """Sales between start and end (inclusive) in the client's time zone."""
    tz = ZoneInfo(tz_name)
    lines = load_lines(con, tenant, start, end, tz_name)
    products = pd.read_sql_query("SELECT id, name FROM products WHERE tenant_id = ?", con, params=(tenant,))
    names = dict(zip(products.id, products["name"]))

    per_product = lines.groupby("product_id").agg(
        quantity=("quantity", "sum"),
        revenue=("revenue", "sum"),
        profit=("profit", lambda s: s.sum(min_count=1)),
    )

    def rows(frame: pd.DataFrame) -> list[dict]:
        return [
            {
                "productId": pid,
                "name": names.get(pid, pid),
                "quantity": float(r.quantity),
                "revenue": _money(r.revenue),
                "profit": _money(r.profit),
            }
            for pid, r in frame.head(top).iterrows()
        ]

    daily = []
    if not lines.empty:
        local_day = pd.to_datetime(lines.date, utc=True).dt.tz_convert(tz).dt.date
        daily = [
            {"date": str(day), "revenue": _money(value)}
            for day, value in lines.groupby(local_day).revenue.sum().items()
        ]

    revenue = lines.revenue.sum()
    unsold = [{"productId": p, "name": n} for p, n in names.items() if p not in per_product.index]
    return {
        "period": {"from": str(start), "to": str(end), "timezone": tz_name},
        "totals": {
            "orders": int(lines.order_id.nunique()),
            "revenue": _money(revenue),
            "profit": _money(lines.profit.sum(min_count=1)),
            # Share of revenue for which profit could be calculated.
            "costCoverage": round(float(lines.costed_revenue.sum() / revenue), 4) if revenue else None,
        },
        "bestSellers": rows(per_product.sort_values("quantity", ascending=False)),
        "slowSellers": rows(per_product.sort_values("quantity")),
        "mostProfitable": rows(per_product[per_product.profit > 0].sort_values("profit", ascending=False)),
        "lossMaking": rows(per_product[per_product.profit < 0].sort_values("profit")),
        "unsold": unsold,
        "daily": daily,
    }
