# Analytics SDK (v0.1)

`sdk/` Node/NestJS package installed on the client's server. `server/` receives data and produces reports.

## Run the server
    cd server
    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    python -m app.db "Client name"          # prints the API key once
    uvicorn app.main:app --port 8000

Tests: `pip install httpx && python -m unittest discover -s tests -t .`

## Dashboard
    export ANALYTICS_KEY=ak_...             # the client's key
    python -m app.db user you@example.com   # asks for a password; run again to reset it

Then open http://localhost:8000. Sessions end after 30 idle minutes (12 hours at most).

## Try it
    cd sdk && npm install                   # also builds
    cd .. && ANALYTICS_KEY=ak_... node examples/demo-shop.cjs

Report: `GET /v1/reports/summary?from=YYYY-MM-DD&to=YYYY-MM-DD` with `Authorization: Bearer <key>`.

## Client install, any backend (no code)
    cd sdk && npm pack                          # makes analytics-sdk-0.1.0.tgz
    # in the client's project (Node 18+ on the machine):
    npm install /path/to/analytics-sdk-0.1.0.tgz
    npx analytics-sdk init                      # edit analytics.config.json
    export ANALYTICS_KEY=ak_...                 # or put it in .env (Node 20.12+)
    npx analytics-sdk check
    npx analytics-sdk start                     # keep running with systemd, pm2 or Docker

## Client install (NestJS)
    npm install /path/to/analytics-sdk/sdk

```ts
import { AnalyticsModule } from 'analytics-sdk/nestjs';

AnalyticsModule.forRoot({
  apiKey: process.env.ANALYTICS_KEY!,
  endpoint: 'https://analytics.example.com',
  stateFile: '.analytics-state.json',
  sources: {
    products: { url: 'http://localhost:3000/api/products', headers: { Authorization: `Bearer ${process.env.INTERNAL_TOKEN}` },
      map: { id: 'sku', name: 'name', price: 'price', cost: 'buyingPrice' } },
    orders: { url: 'http://localhost:3000/api/orders', dataPath: 'data', pageParam: 'page', sinceParam: 'updatedSince',
      map: { id: 'id', date: 'createdAt', status: 'status', items: 'lines',
        item: { productId: 'sku', quantity: 'qty', price: 'unitPrice', discount: 'discount' } } },
  },
})
```
The source URLs must be `http(s)` URLs reachable from the client's server. Source APIs must be REST/JSON.

## Rules
- `discount` is the total for the line, not per unit.
- Orders with status cancelled, refunded, failed or pending are excluded. Partial refunds are not handled yet.
- Dates without a time zone are read as UTC.
- `sinceParam` must filter by last update, not creation, or later cancellations are missed.
- One currency per client. Deleted records are not detected.

## Before production
HTTPS (reverse proxy), PostgreSQL instead of SQLite, rate and request size limits, key rotation, shared login lockout when running several processes.
