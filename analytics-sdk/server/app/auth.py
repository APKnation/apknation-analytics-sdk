"""Dashboard sign-in: scrypt password hashes and server-side sessions."""
import hashlib
import hmac
import os
import re
import secrets
import time

from fastapi import HTTPException

from . import db, insights, mail

COOKIE = "session"
IDLE_SECONDS = 30 * 60
MAX_SECONDS = 12 * 60 * 60
MAX_FAILURES, LOCK_SECONDS = 5, 15 * 60
TOKEN_SECONDS = {"verify": 24 * 3600, "reset": 30 * 60}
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
        con.execute("DELETE FROM unverified WHERE email = ?", (email,))


def _new_token(con, email: str, purpose: str) -> str:
    token = secrets.token_urlsafe(32)
    con.execute("DELETE FROM mail_tokens WHERE expires < ? OR (email = ? AND purpose = ?)", (time.time(), email, purpose))
    con.execute("INSERT INTO mail_tokens VALUES (?, ?, ?, ?)",
                (db.hash_key(token), email, purpose, time.time() + TOKEN_SECONDS[purpose]))
    return token


def _use_token(con, token: str, purpose: str) -> str:
    """The email the link was sent to. Each link works once."""
    con.execute("BEGIN IMMEDIATE")
    row = con.execute("SELECT email FROM mail_tokens WHERE token_hash = ? AND purpose = ? AND expires > ?",
                      (db.hash_key(token), purpose, time.time())).fetchone()
    if not row:
        raise HTTPException(400, "This link is invalid or has expired")
    con.execute("DELETE FROM mail_tokens WHERE token_hash = ?", (db.hash_key(token),))
    return row[0]


def send_link(email: str, purpose: str, lang: str) -> None:
    """Emails a fresh link if the account exists. At most 3 an hour per address."""
    email = email.strip().lower()
    insights.limit(f"mail|{email}|{purpose}", 3, 3600)
    with db.connect() as con:
        if not con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            return
        token = _new_token(con, email, purpose)
    mail.send(email, purpose, token, lang)


def verify(token: str) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM unverified WHERE email = ?", (_use_token(con, token, "verify"),))


def reset(token: str, password: str) -> None:
    if len(password) < 10:
        raise HTTPException(422, "Password must be at least 10 characters")
    with db.connect() as con:
        email = _use_token(con, token, "reset")
        con.execute("UPDATE users SET password_hash = ? WHERE email = ?", (_hash(password, secrets.token_bytes(16)), email))
        # Signs out everyone; opening the emailed link also proves the address.
        con.execute("DELETE FROM sessions WHERE email = ?", (email,))
        con.execute("DELETE FROM unverified WHERE email = ?", (email,))
    for key in [k for k in _failures if k.startswith(f"{email}|")]:
        del _failures[key]


def register(business: str, email: str, password: str, ip: str, lang: str = "en") -> bool:
    """Self-service sign-up: a new, empty, isolated account. True if the email must be confirmed first."""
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
        if mail.enabled():
            con.execute("INSERT OR REPLACE INTO unverified VALUES (?)", (email,))
    _signups[ip] = [*recent, now]
    if not mail.enabled():
        return False
    send_link(email, "verify", lang)
    return True


def email_key(business: str, email: str, lang: str = "en") -> None:
    """Creates an account and emails its API key, so only the owner of the address can receive it.
    An existing account is never given a new key here: that would break the key already in use."""
    email, business = email.strip().lower(), business.strip()
    if not re.fullmatch(r"[^@\s|<>,;]+@[^@\s|<>,;]+\.[^@\s|<>,;]+", email) or len(business) < 2:
        raise HTTPException(422, "Enter a business name and a valid email")
    insights.limit(f"mail|{email}|key", 3, 3600)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        exists = con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
        if not exists:
            key = "ak_" + secrets.token_urlsafe(32)
            tenant = con.execute("INSERT INTO tenants (name, key_hash) VALUES (?, ?)", (business, db.hash_key(key))).lastrowid
            # A password nobody knows: the owner sets one with "Forgot password?".
            con.execute("INSERT INTO users VALUES (?, ?, ?)",
                        (email, tenant, _hash(secrets.token_urlsafe(32), secrets.token_bytes(16))))
    if exists:
        sent = mail.send(email, "have_account", "", lang)
    else:
        sent = mail.send(email, "key", key, lang)
        if not sent:  # nobody received the key, so the account must not take the address
            with db.connect() as con:
                con.execute("DELETE FROM users WHERE email = ? AND tenant_id = ?", (email, tenant))
                con.execute("DELETE FROM tenants WHERE id = ?", (tenant,))
    if not sent:
        raise HTTPException(503, "The email could not be sent. Try again later.")


def login(email: str, password: str, ip: str, lang: str = "en") -> str:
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
        pending = mail.enabled() and con.execute("SELECT 1 FROM unverified WHERE email = ?", (email,)).fetchone()
    if pending:
        send_link(email, "verify", lang)
        raise HTTPException(403, "Confirm your email first. We have sent you a link.")
    with db.connect() as con:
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
