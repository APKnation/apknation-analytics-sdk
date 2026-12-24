"""Free trial counted from the first data a business sends, then the service stops until paid."""
import math
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

TRIAL_DAYS = int(os.environ.get("TRIAL_DAYS", "60"))
MONTH = timedelta(days=30)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def start(con: sqlite3.Connection, tenant: int) -> None:
    """Records the first use; later calls change nothing."""
    con.execute("INSERT OR IGNORE INTO billing (tenant_id, started_at) VALUES (?, ?)", (tenant, _now().isoformat()))


def _row(con: sqlite3.Connection, tenant: int):
    return con.execute("SELECT started_at, paid_until FROM billing WHERE tenant_id = ?", (tenant,)).fetchone()


def status(con: sqlite3.Connection, tenant: int) -> dict:
    row = _row(con, tenant)
    # Businesses that had data before billing existed start their trial now.
    if not row and con.execute("SELECT 1 FROM orders WHERE tenant_id = ? LIMIT 1", (tenant,)).fetchone():
        start(con, tenant)
        row = _row(con, tenant)
    state, days = "not_started", TRIAL_DAYS
    if row:
        paid = datetime.fromisoformat(row[1]) if row[1] else None
        end = paid or datetime.fromisoformat(row[0]) + timedelta(days=TRIAL_DAYS)
        days = max(0, math.ceil((end - _now()).total_seconds() / 86400))
        state = "expired" if not days else "paid" if paid else "trial"
    return {
        "status": state,
        "daysLeft": days,
        "email": os.environ.get("BILLING_EMAIL", "atanasikafuka@gmail.com"),
        "phone": os.environ.get("BILLING_PHONE", "+255757306134"),
    }


def require(con: sqlite3.Connection, tenant: int) -> None:
    """Refuses with 402 once the free or paid time is over. Stored data is kept."""
    if status(con, tenant)["status"] == "expired":
        raise HTTPException(402, "Payment required. Sign in to your account to see how to pay.")


def mark_paid(con: sqlite3.Connection, email: str, months: int) -> datetime:
    """Adds months after whatever time the business still has."""
    user = con.execute("SELECT tenant_id FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    if not user or months < 1:
        raise ValueError("Unknown email or invalid number of months")
    start(con, user[0])
    started, paid = _row(con, user[0])
    end = datetime.fromisoformat(paid) if paid else datetime.fromisoformat(started) + timedelta(days=TRIAL_DAYS)
    until = max(end, _now()) + months * MONTH
    con.execute("UPDATE billing SET paid_until = ? WHERE tenant_id = ?", (until.isoformat(), user[0]))
    return until
