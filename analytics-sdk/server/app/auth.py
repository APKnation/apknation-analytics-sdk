"""Dashboard sign-in: scrypt password hashes and server-side sessions."""
import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException

from . import db

COOKIE = "session"
IDLE_SECONDS = 30 * 60
MAX_SECONDS = 12 * 60 * 60
MAX_FAILURES, LOCK_SECONDS = 5, 15 * 60
# In memory: resets on restart and is per process. Use a shared store when running several.
_failures: dict[str, list[float]] = {}
_signups: dict[str, list[float]] = {}


def _hash(password: str, salt: bytes) -> str:
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def _matches(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split("$")[0])
    return hmac.compare_digest(_hash(password, salt), stored)


# Checked for unknown emails so both cases take the same time.
_DUMMY = _hash(secrets.token_urlsafe(16), secrets.token_bytes(16))


def create_user(email: str, password: str, api_key: str) -> None:
    """Creates a user, or resets the password, for the client that owns the API key."""
    email = email.strip().lower()
    if "@" not in email:
        raise ValueError("Enter a valid email")
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters")
    with db.connect() as con:
        tenant = con.execute("SELECT id FROM tenants WHERE key_hash = ?", (db.hash_key(api_key.strip()),)).fetchone()
        if not tenant:
            raise ValueError("Invalid API key")
        owner = con.execute("SELECT tenant_id FROM users WHERE email = ?", (email,)).fetchone()
        if owner and owner[0] != tenant[0]:
            raise ValueError("That email belongs to another client")
        con.execute("INSERT OR REPLACE INTO users VALUES (?, ?, ?)", (email, tenant[0], _hash(password, secrets.token_bytes(16))))
        con.execute("DELETE FROM sessions WHERE email = ?", (email,))


def register(business: str, email: str, password: str, ip: str) -> None:
    """Self-service sign-up: a new, empty, isolated account. Email ownership is not verified."""
    if os.environ.get("ALLOW_SIGNUP", "true").lower() != "true":
        raise HTTPException(403, "Sign-up is closed")
    now = time.time()
    recent = [t for t in _signups.get(ip, []) if now - t < 3600]
    if len(recent) >= 5:
        raise HTTPException(429, "Too many sign-ups. Try again later.")
    email = email.strip().lower()
    if "@" not in email or len(password) < 10 or len(business.strip()) < 2:
        raise HTTPException(422, "Enter a business name, a valid email and 10+ character password")
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(409, "That email is already registered")
        tenant = con.execute("INSERT INTO tenants (name, key_hash) VALUES (?, ?)",
                             (business.strip(), db.hash_key(secrets.token_urlsafe(32)))).lastrowid
        con.execute("INSERT INTO users VALUES (?, ?, ?)", (email, tenant, _hash(password, secrets.token_bytes(16))))
    _signups[ip] = [*recent, now]


def login(email: str, password: str, ip: str) -> str:
    email = email.strip().lower()
    now = time.time()
    key = f"{email}|{ip}"
    recent = [t for t in _failures.get(key, []) if now - t < LOCK_SECONDS]
    if len(recent) >= MAX_FAILURES:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    with db.connect() as con:
        user = con.execute("SELECT tenant_id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
        if not _matches(password, user[1] if user else _DUMMY) or not user:
            _failures[key] = [*recent, now]
            raise HTTPException(401, "Incorrect email or password")
        _failures.pop(key, None)
        token = secrets.token_urlsafe(32)
        con.execute("DELETE FROM sessions WHERE created < ?", (now - MAX_SECONDS,))
        con.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)", (db.hash_key(token), email, user[0], now, now))
    return token


def session_user(token: str) -> tuple[str, int] | None:
    """(email, tenant_id) for a live session, extending its idle time."""
    if not token:
        return None
    now = time.time()
    with db.connect() as con:
        row = con.execute(
            "SELECT email, tenant_id FROM sessions WHERE token_hash = ? AND last_seen > ? AND created > ?",
            (db.hash_key(token), now - IDLE_SECONDS, now - MAX_SECONDS),
        ).fetchone()
        if row:
            con.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, db.hash_key(token)))
    return row


def logout(token: str) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (db.hash_key(token),))
