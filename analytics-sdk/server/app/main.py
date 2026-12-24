from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, db, reports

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


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@app.post("/v1/auth/login")
def login(body: Login, request: Request, response: Response) -> dict:
    token = auth.login(body.email, body.password, request.client.host if request.client else "")
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return {"email": body.email.strip().lower()}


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


def cents(value: float | None) -> int | None:
    return None if value is None else round(value * 100)


def utc(value: datetime) -> str:
    """Times without a zone are taken as UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


@app.post("/v1/ingest")
def ingest(batch: Batch, tenant: int = Depends(tenant_id)) -> dict:
    """Idempotent: sending the same records again replaces them."""
    with db.connect() as con:
        con.executemany(
            "INSERT OR REPLACE INTO products VALUES (?, ?, ?, ?, ?)",
            [(tenant, p.id, p.name, cents(p.price), cents(p.cost)) for p in batch.products],
        )
        for order in batch.orders:
            # Keep the cost recorded at first sync, so later price changes do not rewrite past profit.
            known = dict(con.execute(
                "SELECT product_id, cost FROM order_items WHERE tenant_id = ? AND order_id = ? AND cost IS NOT NULL",
                (tenant, order.id),
            ).fetchall())
            current = {}
            for item in order.items:
                row = con.execute("SELECT cost FROM products WHERE tenant_id = ? AND id = ?", (tenant, item.productId)).fetchone()
                current[item.productId] = row[0] if row else None
            con.execute("INSERT OR REPLACE INTO orders VALUES (?, ?, ?, ?)", (tenant, order.id, utc(order.date), order.status))
            con.execute("DELETE FROM order_items WHERE tenant_id = ? AND order_id = ?", (tenant, order.id))
            con.executemany(
                "INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(
                    tenant, order.id, i.productId, i.quantity, cents(i.price), cents(i.discount),
                    cents(i.cost) if i.cost is not None else known.get(i.productId, current[i.productId]),
                ) for i in order.items],
            )
    return {"products": len(batch.products), "orders": len(batch.orders)}


@app.get("/v1/reports/summary")
def report_summary(
    tenant: int = Depends(viewer),
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    tz: str = "Africa/Nairobi",
    top: int = Query(default=10, ge=1, le=100),
) -> dict:
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Unknown time zone") from None
    end = end or datetime.now(zone).date()
    start = start or end - timedelta(days=29)
    if start > end:
        raise HTTPException(422, "'from' must not be after 'to'")
    with db.connect() as con:
        return reports.summary(con, tenant, start, end, tz, top)


STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        "X-Content-Type-Options": "nosniff",
    })
