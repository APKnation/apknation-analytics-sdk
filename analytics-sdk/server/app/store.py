"""Record shapes and the single write path shared by SDK ingest and file import."""
import sqlite3
from datetime import datetime, timezone
from typing import Annotated

from pydantic import BaseModel, Field

from . import billing

Id = Annotated[str, Field(min_length=1, max_length=100)]
Money = Annotated[float, Field(ge=0, le=1e12)]


class Product(BaseModel):
    id: Id
    name: str = Field(min_length=1, max_length=300)
    price: Money | None = None
    cost: Money | None = None


class Item(BaseModel):
    productId: Id
    quantity: float = Field(gt=0, le=1e9)
    price: Money
    discount: Money = 0
    cost: Money | None = None


class Order(BaseModel):
    id: Id
    date: datetime
    status: str | None = Field(default=None, max_length=50)
    items: list[Item] = Field(max_length=1000)


def cents(value: float | None) -> int | None:
    return None if value is None else round(value * 100)


def utc(value: datetime) -> str:
    """Times without a zone are taken as UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def save(con: sqlite3.Connection, tenant: int, products: list[Product], orders: list[Order]) -> None:
    """Idempotent: the same records again replace the earlier ones."""
    if products or orders:
        billing.start(con, tenant)
    # Data sent again no longer belongs to an earlier upload, so undoing that upload keeps it.
    con.executemany("DELETE FROM upload_orders WHERE tenant_id = ? AND order_id = ?", [(tenant, o.id) for o in orders])
    con.executemany("DELETE FROM upload_products WHERE tenant_id = ? AND product_id = ?", [(tenant, p.id) for p in products])
    con.executemany(
        # A sale sent without price or cost must not erase what the catalogue already knows.
        "INSERT INTO products VALUES (?, ?, ?, ?, ?) ON CONFLICT (tenant_id, id) DO UPDATE SET "
        "name = excluded.name, price = coalesce(excluded.price, price), cost = coalesce(excluded.cost, cost)",
        [(tenant, p.id, p.name, cents(p.price), cents(p.cost)) for p in products],
    )
    # A cost that arrives after its sales fills the gaps; known costs are never rewritten.
    con.executemany(
        "UPDATE order_items SET cost = ? WHERE tenant_id = ? AND product_id = ? AND cost IS NULL",
        [(cents(p.cost), tenant, p.id) for p in products if p.cost is not None],
    )
    costs = dict(con.execute("SELECT id, cost FROM products WHERE tenant_id = ?", (tenant,)).fetchall())
    for order in orders:
        # Keep the cost recorded the first time, so later price changes do not rewrite past profit.
        known = dict(con.execute(
            "SELECT product_id, cost FROM order_items WHERE tenant_id = ? AND order_id = ? AND cost IS NOT NULL",
            (tenant, order.id),
        ).fetchall())
        con.execute("INSERT OR REPLACE INTO orders VALUES (?, ?, ?, ?)", (tenant, order.id, utc(order.date), order.status))
        con.execute("DELETE FROM order_items WHERE tenant_id = ? AND order_id = ?", (tenant, order.id))
        con.executemany(
            "INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(
                tenant, order.id, i.productId, i.quantity, cents(i.price), cents(i.discount),
                cents(i.cost) if i.cost is not None else known.get(i.productId, costs.get(i.productId)),
            ) for i in order.items],
        )
