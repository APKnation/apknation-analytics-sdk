"""SQLite storage. Every table is keyed by tenant_id; money is stored in cents."""
import hashlib
import os
import secrets
import sqlite3
import sys
from contextlib import contextmanager
from getpass import getpass

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (id INTEGER PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS products (
  tenant_id INTEGER NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, price INTEGER, cost INTEGER,
  PRIMARY KEY (tenant_id, id));
CREATE TABLE IF NOT EXISTS orders (
  tenant_id INTEGER NOT NULL, id TEXT NOT NULL, date TEXT NOT NULL, status TEXT,
  PRIMARY KEY (tenant_id, id));
CREATE TABLE IF NOT EXISTS order_items (
  tenant_id INTEGER NOT NULL, order_id TEXT NOT NULL, product_id TEXT NOT NULL,
  quantity REAL NOT NULL, price INTEGER NOT NULL, discount INTEGER NOT NULL, cost INTEGER);
CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, tenant_id INTEGER NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, tenant_id INTEGER NOT NULL, created REAL NOT NULL, last_seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sites (tenant_id INTEGER PRIMARY KEY, site_key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS salts (day TEXT PRIMARY KEY, salt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  tenant_id INTEGER NOT NULL, date TEXT NOT NULL, type TEXT NOT NULL, visitor TEXT NOT NULL,
  path TEXT, referrer TEXT, product_id TEXT);
CREATE INDEX IF NOT EXISTS ix_events_date ON events (tenant_id, date);
CREATE TABLE IF NOT EXISTS billing (tenant_id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, paid_until TEXT);
CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id INTEGER NOT NULL, kind TEXT NOT NULL,
  filename TEXT NOT NULL, rows INTEGER NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS upload_orders (tenant_id INTEGER, order_id TEXT, upload_id INTEGER NOT NULL, PRIMARY KEY (tenant_id, order_id));
CREATE TABLE IF NOT EXISTS upload_products (tenant_id INTEGER, product_id TEXT, upload_id INTEGER NOT NULL, PRIMARY KEY (tenant_id, product_id));
CREATE TABLE IF NOT EXISTS unverified (email TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS mail_tokens (token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, purpose TEXT NOT NULL, expires REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_orders_date ON orders (tenant_id, date);
CREATE INDEX IF NOT EXISTS ix_items_order ON order_items (tenant_id, order_id);
"""


@contextmanager
def connect():
    """One transaction per block: commits on success, rolls back on error."""
    con = sqlite3.connect(os.environ.get("ANALYTICS_DB", "analytics.db"), timeout=30)
    try:
        con.execute("PRAGMA journal_mode=WAL")  # readers are not blocked while data arrives
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_tenant(name: str) -> str:
    key = "ak_" + secrets.token_urlsafe(32)
    with connect() as con:
        con.execute("INSERT INTO tenants (name, key_hash) VALUES (?, ?)", (name, hash_key(key)))
    return key


def rotate_key(tenant: int) -> str:
    key = "ak_" + secrets.token_urlsafe(32)
    with connect() as con:
        con.execute("UPDATE tenants SET key_hash = ? WHERE id = ?", (hash_key(key), tenant))
    return key


def main(args: list[str]) -> None:
    usage = 'usage: python -m app.db "Client name"   |   python -m app.db user EMAIL   |   python -m app.db paid EMAIL MONTHS   |   python -m app.db invite "Business" EMAIL'
    if len(args) == 1:
        print(create_tenant(args[0]))
    elif len(args) == 2 and args[0] == "user":
        from .auth import create_user

        key = os.environ.get("ANALYTICS_KEY") or getpass("Client API key: ")
        try:
            create_user(args[1], getpass("New password (10+ characters): "), key)
        except ValueError as error:
            sys.exit(str(error))
        print("User saved. Sign in at the server address, e.g. http://localhost:8000")
    elif len(args) == 3 and args[0] == "invite":
        from fastapi import HTTPException

        from . import auth, mail

        if not mail.enabled():
            sys.exit("Email is not configured: set EMAIL_HOST, EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in .env")
        try:
            auth.email_key(args[1], args[2])
        except HTTPException as error:
            sys.exit(str(error.detail))
        print(f"Email sent to {args[2]}")
    elif len(args) == 3 and args[0] == "paid":
        from . import billing

        try:
            with connect() as con:
                until = billing.mark_paid(con, args[1], int(args[2]))
        except ValueError as error:
            sys.exit(str(error))
        print(f"Paid until {until:%Y-%m-%d}")
    else:
        sys.exit(usage)


if __name__ == "__main__":
    main(sys.argv[1:])
