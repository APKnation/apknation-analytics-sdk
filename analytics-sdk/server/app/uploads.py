"""History of file imports, so a wrong file can be taken back."""
import sqlite3
from datetime import datetime, timezone

from fastapi import HTTPException

KEEP = 50


def record(con: sqlite3.Connection, tenant: int, kind: str, filename: str, rows: int,
           order_ids: list[str], new_product_ids: list[str]) -> None:
    upload = con.execute(
        "INSERT INTO uploads (tenant_id, kind, filename, rows, created) VALUES (?, ?, ?, ?, ?)",
        (tenant, kind, filename[:200], rows, datetime.now(timezone.utc).isoformat()),
    ).lastrowid
    con.executemany("INSERT OR REPLACE INTO upload_orders VALUES (?, ?, ?)", [(tenant, i, upload) for i in order_ids])
    con.executemany("INSERT OR REPLACE INTO upload_products VALUES (?, ?, ?)", [(tenant, i, upload) for i in new_product_ids])


def history(con: sqlite3.Connection, tenant: int) -> list[dict]:
    rows = con.execute(
        "SELECT id, kind, filename, rows, created FROM uploads WHERE tenant_id = ? ORDER BY id DESC LIMIT ?", (tenant, KEEP))
    return [dict(zip(("id", "kind", "filename", "rows", "created"), r)) for r in rows]


def undo(con: sqlite3.Connection, tenant: int, upload: int) -> None:
    """Removes what this upload added. Records that a later upload or the SDK sent again are kept."""
    if not con.execute("SELECT 1 FROM uploads WHERE tenant_id = ? AND id = ?", (tenant, upload)).fetchone():
        raise HTTPException(404, "Upload not found")
    mine = "SELECT order_id FROM upload_orders WHERE tenant_id = ? AND upload_id = ?"
    for table, column in (("order_items", "order_id"), ("orders", "id")):
        con.execute(f"DELETE FROM {table} WHERE tenant_id = ? AND {column} IN ({mine})", (tenant, tenant, upload))
    # A product that other sales still use stays.
    con.execute(
        """DELETE FROM products WHERE tenant_id = ?
           AND id IN (SELECT product_id FROM upload_products WHERE tenant_id = ? AND upload_id = ?)
           AND id NOT IN (SELECT product_id FROM order_items WHERE tenant_id = ?)""",
        (tenant, tenant, upload, tenant))
    for table in ("upload_orders", "upload_products"):
        con.execute(f"DELETE FROM {table} WHERE tenant_id = ? AND upload_id = ?", (tenant, upload))
    con.execute("DELETE FROM uploads WHERE tenant_id = ? AND id = ?", (tenant, upload))


def delete_all(con: sqlite3.Connection, tenant: int) -> None:
    """Every sale, product and visit. The account and its billing stay."""
    for table in ("order_items", "orders", "products", "events", "uploads", "upload_orders", "upload_products"):
        con.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (tenant,))
