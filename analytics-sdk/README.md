# Analytics SDK (v0.1)

`sdk/` Node/NestJS package installed on the client's server. `server/` receives data and produces reports.

**Installing the SDK in your own system?** Read [sdk/README.md](sdk/README.md) ([Kiswahili](sdk/README.sw.md)).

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

## Excel / CSV upload
Signed in, open "Pakia data". First row = column names; .xlsx (first sheet) or .csv; 5 MB / 20,000 rows.
- One sales row is one product sold. Rows sharing a receipt number form one order.
- Without a receipt number, uploading the same file again does not double it, but identical sales split across two files count once.
- Re-uploading a receipt replaces it, so keep all rows of one receipt in the same file.
- A comma in a number is a thousands separator. Old .xls files: save as .xlsx first.
- Upload products with buying cost (before or after sales) to get profit.

## Three ways to connect
1. File upload (no code). 2. SDK pulls your REST API. 3. Your code records each sale:
   Node `analytics.recordSale(sale)`, Python `clients/python/analytics_client.py`, or `POST /v1/ingest` from any language.

Anyone can create an account on the sign-in page (set `ALLOW_SIGNUP=false` to close it) and get an API key on "Connect".
Email addresses are not verified yet.

## Visitors, forecast, insights
- Website tracker: copy the snippet from "Connect". No cookies; IPs are not stored; query strings are dropped. Ask your lawyer whether a notice is still needed.
- Forecast: needs 28 days of sales history.
- AI analysis and questions (optional). Settings can go in a `.env` file (keep it out of git). Test with `python -m app.ai_check`. Pick one:
  - Groq (has a free plan): `AI_MODEL=qwen/qwen3.8-27b` and `AI_API_KEY`. Other OpenAI-compatible services also work: set `AI_BASE_URL` too.
  - Local Ollama, free, no key, data stays on your machine: `ollama pull qwen3.5:4b`, then `export OLLAMA_MODEL=qwen3.5:4b`.
  - Ollama Cloud: also set `OLLAMA_URL=https://ollama.com` and `OLLAMA_API_KEY`. Check the current limits on ollama.com.
  - Anthropic (paid): set `ANTHROPIC_API_KEY`.

## Deploy (Docker)
    DOMAIN=analytics.example.com docker compose up -d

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
