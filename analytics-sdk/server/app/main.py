import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import BackgroundTasks, Body, Cookie, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, billing, db, engine, imports, insights, mail, reports, uploads
from . import store
from .store import Order, Product

class Batch(BaseModel):
    products: list[Product] = Field(default=[], max_length=500)
    orders: list[Order] = Field(default=[], max_length=500)


app = FastAPI(title="Analytics API", version="0.1.0")


def tenant_id(authorization: str = Header(default="")) -> int:
    scheme, _, key = authorization.partition(" ")
    if scheme.lower() == "bearer" and key:
        with db.connect() as con:
            row = con.execute("SELECT id FROM tenants WHERE key_hash = ?", (db.hash_key(key),)).fetchone()
        if row:
            return row[0]
    raise HTTPException(401, "Invalid API key")


def viewer(authorization: str = Header(default=""), session: str = Cookie(default="", alias=auth.COOKIE)) -> int:
    """Reports are readable with the API key or a dashboard session. Ingest needs the key."""
    if authorization:
        return tenant_id(authorization)
    user = auth.session_user(session)
    if user:
        return user[1]
    raise HTTPException(401, "Sign in required")


def editor(request: Request, tenant: int = Depends(viewer)) -> int:
    """For writes from the browser: a cookie is only honoured for requests from our own pages."""
    origin = request.headers.get("origin")
    if not request.headers.get("authorization") and origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Cross-origin request refused")
    return tenant


def _paid(tenant: int) -> int:
    with db.connect() as con:
        billing.require(con, tenant)
    return tenant


# Sign-in, billing status and keys stay open, so an unpaid business can still see how to pay.
def paid_key(tenant: int = Depends(tenant_id)) -> int:
    return _paid(tenant)


def paid_viewer(tenant: int = Depends(viewer)) -> int:
    return _paid(tenant)


def paid_editor(tenant: int = Depends(editor)) -> int:
    return _paid(tenant)


def upload(file: UploadFile) -> tuple[str, bytes]:
    return file.filename or "", file.file.read(imports.MAX_BYTES + 1)


@app.post("/v1/import/preview")
def import_preview(file: UploadFile = File(), lang: Literal["en", "sw"] = Form(default="en"), tenant: int = Depends(paid_editor)) -> dict:
    try:
        return imports.preview(*upload(file), lang)
    except imports.ImportFailed as error:
        raise HTTPException(422, {"errors": error.errors}) from None


@app.post("/v1/import")
def import_file(
    file: UploadFile = File(),
    kind: Literal["sales", "products"] = Form(),
    mapping: str = Form(max_length=5000),
    date_order: Literal["dmy", "mdy"] = Form(default="dmy"),
    tz: str = Form(default="Africa/Nairobi"),
    decimal: Literal[".", ","] = Form(default="."),
    lang: Literal["en", "sw"] = Form(default="en"),
    tenant: int = Depends(paid_editor),
) -> dict:
    try:
        zone = ZoneInfo(tz)
        columns = json.loads(mapping)
        if not isinstance(columns, dict):
            raise ValueError
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Invalid request") from None
    try:
        with db.connect() as con:
            return imports.run(con, tenant, kind, *upload(file), columns, date_order, zone, decimal, lang)
    except imports.ImportFailed as error:
        raise HTTPException(422, {"errors": error.errors}) from None


class Register(BaseModel):
    business: str = Field(min_length=2, max_length=100)
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    lang: Literal["en", "sw"] = "en"


@app.post("/v1/auth/register", status_code=201)
def register(body: Register, request: Request, response: Response) -> dict:
    ip = request.client.host if request.client else ""
    if auth.register(body.business, body.email, body.password, ip, body.lang):
        return {"verify": True}
    return login(Login(email=body.email, password=body.password, lang=body.lang), request, response)


@app.post("/v1/keys")
def new_key(tenant: int = Depends(editor), authorization: str = Header(default="")) -> dict:
    """Replaces the API key. The new one is shown once; the old one stops working."""
    if authorization:
        raise HTTPException(403, "Sign in on the dashboard to change the key")
    return {"apiKey": db.rotate_key(tenant)}


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    lang: Literal["en", "sw"] = "en"


@app.post("/v1/auth/login")
def login(body: Login, request: Request, response: Response) -> dict:
    token = auth.login(body.email, body.password, request.client.host if request.client else "", body.lang)
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return {"email": body.email.strip().lower()}


class Forgot(BaseModel):
    email: str = Field(max_length=200)
    lang: Literal["en", "sw"] = "en"


class Link(BaseModel):
    token: str = Field(max_length=200)


class Reset(Link):
    password: str = Field(max_length=200)


class KeyRequest(BaseModel):
    business: str = Field(min_length=2, max_length=100)
    email: str = Field(max_length=200)
    lang: Literal["en", "sw"] = "en"


@app.post("/v1/keys/request", status_code=202)
def request_key(body: KeyRequest, request: Request) -> None:
    """Used by `apknation-analytics-sdk init`. The key only ever travels to the email address."""
    if os.environ.get("ALLOW_SIGNUP", "true").lower() != "true":
        raise HTTPException(403, "Sign-up is closed")
    if not mail.enabled():
        raise HTTPException(503, "Email is not configured on this server")
    insights.limit(f"key|{request.client.host if request.client else ''}", 5, 3600)
    auth.email_key(body.business, body.email, body.lang)


@app.post("/v1/auth/forgot", status_code=202)
def forgot(body: Forgot, request: Request, tasks: BackgroundTasks) -> None:
    """Answers the same whether or not the account exists."""
    if not mail.enabled():
        raise HTTPException(503, "Email is not configured on this server")
    insights.limit(f"forgot|{request.client.host if request.client else ''}", 5, 3600)
    tasks.add_task(_send_reset, body.email, body.lang)


def _send_reset(email: str, lang: str) -> None:
    try:
        auth.send_link(email, "reset", lang)
    except HTTPException:
        pass  # over the hourly limit for this address


@app.post("/v1/auth/verify", status_code=204)
def verify_email(body: Link) -> None:
    auth.verify(body.token)


@app.post("/v1/auth/reset", status_code=204)
def reset_password(body: Reset) -> None:
    auth.reset(body.token, body.password)


@app.post("/v1/auth/logout", status_code=204)
def logout(response: Response, session: str = Cookie(default="", alias=auth.COOKIE)) -> None:
    auth.logout(session)
    response.delete_cookie(auth.COOKIE)


@app.get("/v1/auth/me")
def me(session: str = Cookie(default="", alias=auth.COOKIE)) -> dict:
    user = auth.session_user(session)
    if not user:
        raise HTTPException(401, "Sign in required")
    return {"email": user[0]}


@app.post("/v1/ingest")
def ingest(batch: Batch, tenant: int = Depends(paid_key)) -> dict:
    """Idempotent: sending the same records again replaces them."""
    with db.connect() as con:
        store.save(con, tenant, batch.products, batch.orders)
    return {"products": len(batch.products), "orders": len(batch.orders)}


def period(
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    tz: str = "Africa/Nairobi",
) -> tuple[date, date, str]:
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Unknown time zone") from None
    end = end or datetime.now(zone).date()
    start = start or end - timedelta(days=29)
    if start > end or (end - start).days > 1100:
        raise HTTPException(422, "Invalid date range")
    return start, end, tz


@app.get("/v1/reports/summary")
def report_summary(
    tenant: int = Depends(paid_viewer), span: tuple = Depends(period), top: int = Query(default=10, ge=1, le=100)
) -> dict:
    with db.connect() as con:
        return reports.summary(con, tenant, *span, top)


@app.get("/v1/reports/advanced")
def report_advanced(tenant: int = Depends(paid_viewer), span: tuple = Depends(period)) -> dict:
    with db.connect() as con:
        return engine.advanced(con, tenant, *span)


@app.get("/v1/reports/visitors")
def report_visitors(tenant: int = Depends(paid_viewer), span: tuple = Depends(period)) -> dict:
    with db.connect() as con:
        return insights.visitors(con, tenant, *span)


@app.get("/v1/reports/insights")
def report_insights(tenant: int = Depends(paid_viewer), span: tuple = Depends(period)) -> dict:
    with db.connect() as con:
        return {"findings": insights.findings(con, tenant, *span), "ai": insights.ai_enabled()}


@app.get("/v1/reports/forecast")
def report_forecast(tenant: int = Depends(paid_viewer), span: tuple = Depends(period)) -> dict:
    with db.connect() as con:
        return insights.forecast(con, tenant, span[2])


@app.post("/v1/reports/ai")
def report_ai(
    tenant: int = Depends(paid_editor),
    span: tuple = Depends(period),
    lang: Literal["en", "sw"] = "en",
    question: str | None = Body(default=None, embed=True, max_length=500),
) -> dict:
    with db.connect() as con:
        data = reports.summary(con, tenant, *span, top=10)
        data.pop("daily")
        data["unsold"] = data["unsold"][:20]
        data["findings"] = insights.findings(con, tenant, *span)
        seen = insights.visitors(con, tenant, *span)
        data["website"] = {k: seen[k] for k in ("visitors", "pageviews", "addToCart", "viewedProducts")}
    return {"text": insights.explain(tenant, data, lang, question)}


@app.post("/v1/collect", status_code=204)
async def collect(request: Request) -> None:
    """Public: the site key only allows adding visit events."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > 4096:
            raise HTTPException(413, "Event too large")
    insights.collect(bytes(body), request.client.host if request.client else "", request.headers.get("user-agent", ""))


def owner(tenant: int = Depends(editor), authorization: str = Header(default="")) -> int:
    """Deleting data needs a dashboard sign-in: a leaked API key must not be enough."""
    if authorization:
        raise HTTPException(403, "Sign in on the dashboard to delete data")
    return tenant


@app.get("/v1/imports")
def import_history(tenant: int = Depends(paid_viewer)) -> list[dict]:
    with db.connect() as con:
        return uploads.history(con, tenant)


@app.post("/v1/imports/{upload_id}/undo", status_code=204)
def undo_import(upload_id: int, tenant: int = Depends(owner)) -> None:
    with db.connect() as con:
        uploads.undo(con, tenant, upload_id)


@app.post("/v1/data/delete", status_code=204)
def delete_data(tenant: int = Depends(owner), confirm: bool = Body(embed=True)) -> None:
    """Open to unpaid accounts too: it is the owner's data."""
    if not confirm:
        raise HTTPException(422, "Confirmation required")
    with db.connect() as con:
        uploads.delete_all(con, tenant)


@app.get("/v1/account/billing")
def account_billing(tenant: int = Depends(viewer)) -> dict:
    with db.connect() as con:
        return billing.status(con, tenant)


@app.get("/v1/site")
def site(tenant: int = Depends(viewer)) -> dict:
    return {"siteKey": insights.site_key(tenant)}


STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        "X-Content-Type-Options": "nosniff",
    })
