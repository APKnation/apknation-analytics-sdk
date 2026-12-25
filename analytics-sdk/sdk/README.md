# Analytics SDK

Sales and website analytics for any business: best and slow sellers, profit and loss per product,
visitors and a 14-day forecast.

Free for 2 months from the first data you send; after that the service stops until you pay (errors show `HTTP 402`). Unsent sales wait in the queue.

[Soma kwa Kiswahili](README.sw.md)

## Choose your way

| You have | Use |
|---|---|
| No developer | [Excel / CSV upload](#excel--csv-upload) |
| A REST API for products and orders | [Automatic sync](#automatic-sync-any-backend) |
| Node.js or NestJS code | [recordSale](#nodejs) |
| Python (Django, Flask, FastAPI) | [Python client](#python) |
| PHP, Java, C#, Go or anything else | [HTTP API](#http-api) |

## Before you start
1. Get the **server address** from your provider (below: `https://analytics.example.com`).
2. Create an account there, open **Connect** and copy your **API key**. It is shown once.
3. Keep the key on your server, in an environment variable. Never put it in browser or mobile app code.

## Excel / CSV upload
Sign in, open **Upload data**. The first row holds the column names; `.xlsx` or `.csv`, up to 5 MB / 20,000 rows.

1. Upload **products** (name, price, buying cost). Without cost there is no profit figure.
2. Upload **sales** (date, product, quantity, price or total, receipt number). One row per product sold.
3. Check the column choices and date order before importing.

## Install the Node package
Requires Node.js 18+. Your provider gives you `apknation-analytics-sdk-0.1.0.tgz`.

```bash
npm install ./apknation-analytics-sdk-0.1.0.tgz
```

## Automatic sync (any backend)
The SDK reads your REST API every few minutes. Only the fields you map are sent.

```bash
npx apknation-analytics-sdk init      # creates analytics.config.json
export ANALYTICS_KEY=ak_... # or in .env (Node 20.12+)
npx apknation-analytics-sdk check     # tests key and mapping; sends none of your data
npx apknation-analytics-sdk start     # keep it running with systemd, pm2 or Docker
```

In `analytics.config.json` set `endpoint`, your two URLs and your field names:

| Setting | Meaning |
|---|---|
| `map` | Your field names; dot paths work (`customer.total`) |
| `dataPath` | Where the list sits, e.g. `data` |
| `pageParam` | Page number parameter, if your API is paged |
| `sinceParam` | "Changed since" parameter (last update, not creation) |
| `headers` | Sent to your API, e.g. `Authorization`. Use `${NAME}` for secrets |

## Node.js
Call `recordSale` after the sale is saved in your database. It never throws, so checkout is not blocked.

```js
const { Analytics } = require('apknation-analytics-sdk');

const analytics = new Analytics({
  apiKey: process.env.ANALYTICS_KEY,
  endpoint: 'https://analytics.example.com',
  queueFile: '.analytics-queue.json', // keeps unsent sales across restarts
});
analytics.start(); // retries unsent sales

await analytics.recordSale({
  id: '101',
  items: [{ productId: 'A', name: 'Rice 5kg', quantity: 2, price: 800, cost: 650 }],
});
```

### NestJS
```ts
import { AnalyticsModule } from 'apknation-analytics-sdk/nestjs';

@Module({
  imports: [AnalyticsModule.forRoot({
    apiKey: process.env.ANALYTICS_KEY!,
    endpoint: 'https://analytics.example.com',
    queueFile: '.analytics-queue.json',
  })],
})
export class SalesModule {}
```
Then inject `Analytics` (from `apknation-analytics-sdk`) and call `recordSale`.

## Show the figures in your own app
```ts
const deep = await analytics.report('advanced', { from: '2026-01-01', to: '2026-01-31', tz: 'Africa/Nairobi' });
```
Reports: `summary`, `advanced` (comparison, ABC classes, rising and falling products, bought together, best
days and hours), `visitors`, `insights`, `forecast`. Call it on your server only; it uses your API key.

While the server cannot be reached, up to 10,000 unsent sales are kept (`maxQueue`) and sent in batches later.

## Get an API key
`npx apknation-analytics-sdk init` asks for the server address, your email and business name, then emails
your key. Run `npx apknation-analytics-sdk key` to ask again. An email that already has an account gets no
new key: create one in the dashboard under **Connect**.

## Python
Copy `analytics_client.py` (from your provider) into your project. No other packages are needed.

```python
import os
from analytics_client import Analytics

analytics = Analytics("https://analytics.example.com", os.environ["ANALYTICS_KEY"])
analytics.record_sale({"id": "101", "items": [
    {"productId": "A", "name": "Rice 5kg", "quantity": 2, "price": 800, "cost": 650}]})
```
Unsent sales stay in `.analytics-queue.json`; call `analytics.flush()` from a scheduled job.

## HTTP API
`POST /v1/ingest` with `Authorization: Bearer <key>`. Up to 500 products and 500 orders per request.

```bash
curl https://analytics.example.com/v1/ingest \
  -H "Authorization: Bearer $ANALYTICS_KEY" -H "Content-Type: application/json" \
  -d '{"products":[{"id":"A","name":"Rice 5kg","price":800,"cost":650}],
       "orders":[{"id":"101","date":"2026-12-25T10:00:00+03:00",
                  "items":[{"productId":"A","quantity":2,"price":800}]}]}'
```

## Website visitors
Copy the snippet from **Connect** into your site. It uses no cookies. Its `pk_` key is public and can only add visits.
Mark product pages with `data-product-id="A"`; on "add to cart" call `analyticsTrack('add_to_cart', 'A')`.

## Rules
- Sending the same order `id` again replaces it. To cancel, send it again with `"status": "cancelled"`.
- Orders marked cancelled, refunded, failed or pending are not counted. Partial refunds are not supported.
- `discount` is for the whole line, not per unit.
- Use one currency per account. Records you delete are not detected.
- The forecast needs at least 28 days of sales history.

## Troubleshooting
| Message | What to do |
|---|---|
| `HTTP 401` | Wrong or incomplete API key |
| `HTTP 422` | A field is missing or has the wrong type |
| `endpoint must use https` | Only `localhost` may use `http` |
| `response is not a list` | Set `dataPath` |
