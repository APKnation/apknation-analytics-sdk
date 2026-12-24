"""Deeper analysis of the same sales: change over time, ABC classes, movers, pairs and busy times."""
import sqlite3
from collections import Counter
from datetime import date, timedelta
from itertools import combinations
from zoneinfo import ZoneInfo

import pandas as pd

from . import reports

A_SHARE, B_SHARE = 0.80, 0.95
MIN_PAIR_ORDERS = 2
MAX_BASKET = 50  # bulk orders say little about what people buy together and are costly to pair


def _totals(lines: pd.DataFrame) -> dict:
    orders = int(lines.order_id.nunique())
    revenue = float(lines.revenue.sum())
    profit = lines.profit.sum(min_count=1)
    return {
        "revenue": reports._money(revenue),
        "profit": reports._money(profit),
        "orders": orders,
        "averageOrder": reports._money(revenue / orders) if orders else None,
    }


def _change(now, before) -> float | None:
    """Fraction of change; unknown when there is nothing sensible to compare with."""
    if now is None or before is None or before <= 0:
        return None
    return round((now - before) / before, 4)


def _abc(revenue: pd.Series, name) -> dict:
    ranked = revenue[revenue > 0].sort_values(ascending=False, kind="stable")
    total = ranked.sum()
    classes = {k: {"products": 0, "share": 0.0, "top": []} for k in "ABC"}
    before = 0.0
    for product, value in ranked.items():
        # The product that crosses a boundary stays in the higher class.
        key = "A" if before < A_SHARE else "B" if before < B_SHARE else "C"
        share = value / total
        before += share
        group = classes[key]
        group["products"] += 1
        group["share"] += share
        if len(group["top"]) < 5:
            group["top"].append(name(product))
    for group in classes.values():
        group["share"] = round(float(group["share"]), 4)
    return classes


def _movers(now: pd.Series, before: pd.Series, name, top: int = 5) -> dict:
    if before.empty:
        return {"rising": [], "falling": []}
    both = pd.concat([now, before], axis=1, keys=["now", "before"]).fillna(0)
    both["diff"] = both["now"] - both["before"]

    def rows(frame):
        return [
            {"name": name(p), "revenue": reports._money(r["now"]), "previous": reports._money(r["before"]),
             "change": _change(r["now"], r["before"])}
            for p, r in frame.head(top).iterrows()
        ]

    return {
        "rising": rows(both[both["diff"] > 0].sort_values("diff", ascending=False)),
        "falling": rows(both[both["diff"] < 0].sort_values("diff")),
    }


def _pairs(lines: pd.DataFrame, name, top: int = 8) -> list[dict]:
    single, pairs = Counter(), Counter()
    for basket in lines.groupby("order_id").product_id.unique():
        single.update(basket)
        if 1 < len(basket) <= MAX_BASKET:
            pairs.update(combinations(sorted(basket), 2))
    result = []
    for (a, b), count in sorted(pairs.items(), key=lambda p: (-p[1], p[0])):
        if count < MIN_PAIR_ORDERS or len(result) == top:
            break
        # Read as: "of the orders with `first`, this share also had `second`".
        first, second = (a, b) if single[a] <= single[b] else (b, a)
        result.append({"first": name(first), "second": name(second), "orders": count,
                       "confidence": round(count / single[first], 4)})
    return result


def _times(lines: pd.DataFrame, tz: ZoneInfo) -> dict:
    if lines.empty:
        return {"weekdays": [], "hours": None}
    local = pd.to_datetime(lines.date, utc=True).dt.tz_convert(tz)

    def group(key, size):
        g = lines.groupby(key).agg(revenue=("revenue", "sum"), orders=("order_id", "nunique"))
        return [
            {"key": i, "revenue": reports._money(g.revenue.get(i, 0)), "orders": int(g.orders.get(i, 0))}
            for i in range(size)
        ]

    # Files often carry dates only; every sale at midnight says nothing about the hour.
    has_time = bool(((local.dt.hour != 0) | (local.dt.minute != 0)).any())
    return {"weekdays": group(local.dt.weekday, 7), "hours": group(local.dt.hour, 24) if has_time else None}


def advanced(con: sqlite3.Connection, tenant: int, start: date, end: date, tz_name: str) -> dict:
    length = end - start + timedelta(days=1)
    previous_start, previous_end = start - length, start - timedelta(days=1)
    lines = reports.load_lines(con, tenant, start, end, tz_name)
    previous = reports.load_lines(con, tenant, previous_start, previous_end, tz_name)
    names = dict(con.execute("SELECT id, name FROM products WHERE tenant_id = ?", (tenant,)).fetchall())

    def name(product):
        return names.get(product, product)

    now_totals, before_totals = _totals(lines), _totals(previous)
    revenue = lines.groupby("product_id").revenue.sum()
    return {
        "previousPeriod": {"from": str(previous_start), "to": str(previous_end)},
        "comparison": {
            key: {"current": now_totals[key], "previous": before_totals[key],
                  "change": _change(now_totals[key], before_totals[key])}
            for key in now_totals
        },
        "abc": _abc(revenue, name),
        "movers": _movers(revenue, previous.groupby("product_id").revenue.sum(), name),
        "pairs": _pairs(lines, name),
        **_times(lines, ZoneInfo(tz_name)),
    }
