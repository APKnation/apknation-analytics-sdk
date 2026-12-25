# APKnation Analytics SDK

Connect your website or app and see what your business is really doing.

## How it helps you
- Know which products sell and which do not
- See the profit or loss on each product
- Track website visitors and what they view but do not buy
- Get a 14-day sales forecast
- Compare with the previous period: what is rising and what is falling
- See which products bring most of your money (ABC) and which are bought together
- Find your best days and hours
- No need to build reports yourself

## Choose your way

| You are | What you do | Commands needed |
|---|---|---|
| A business owner | Use it in your browser | None |
| A developer | Install the SDK in your backend | Yes, see below |

### Business owner: no installation
1. Open the website address we give you.
2. Create your account. If we ask you to confirm your email, open the link we send you.
3. Choose **Upload data**, pick your Excel or CSV file, check the columns and import.
4. Open **Reports**.

Want it to update by itself? Give this page to the person who built your website or system.

### Developer: get it
1. Get the package file, `apknation-analytics-sdk-0.1.0.tgz`, and our server address.
2. Install it (below). `init` asks for your email and sends your **API key** to it. Keep the key on your
   server only.
3. To see your reports, open the server address, choose **Forgot password?** and set your password.

## Install
You need Node.js 18 or newer. Run these **inside your own website or app project**, with the package file
copied there.

```bash
npm install ./apknation-analytics-sdk-0.1.0.tgz
npx apknation-analytics-sdk init
```

| Command | What it does |
|---|---|
| `npm install ./apknation-analytics-sdk-0.1.0.tgz` | Adds the SDK to your project |
| `npx apknation-analytics-sdk init` | Creates `analytics.config.json` and emails you your API key |
| `npx apknation-analytics-sdk key` | Asks for the key again, if `init` could not send it |

## Connect your website or app
The SDK reads your products and orders from your own API. You only tell it where they are and what your
fields are called. Edit `analytics.config.json`:

```json
{
  "apiKey": "${ANALYTICS_KEY}",
  "endpoint": "https://analytics.example.com",
  "stateFile": ".analytics-state.json",
  "sources": {
    "products": {
      "url": "https://yourshop.com/api/products",
      "map": { "id": "sku", "name": "title", "price": "price", "cost": "buying_price" }
    },
    "orders": {
      "url": "https://yourshop.com/api/orders",
      "map": {
        "id": "order_no", "date": "created_at", "status": "status", "items": "lines",
        "item": { "productId": "sku", "quantity": "qty", "price": "unit_price" }
      }
    }
  }
}
```

On the left is our name; on the right is **your** field name. If your API needs a token, add
`"headers": { "Authorization": "Bearer ${MY_TOKEN}" }` to the source.

```bash
export ANALYTICS_KEY=your_key
npx apknation-analytics-sdk check    # tests the connection, sends none of your data
npx apknation-analytics-sdk start    # keeps your reports up to date
```

`check` confirms your key and field names are right. `start` sends your data every 5 minutes; keep it
running on your server. Then sign in to see your reports.

**Django or Python?** You do not need these commands; use our Python client.

### Other ways to connect
- **Node.js / NestJS:** call `recordSale()` after each sale
- **Python / Django:** use our Python client
- **PHP, Java, C# and others:** send JSON to `POST /v1/ingest`
- **Website visitors:** paste the snippet shown on **Connect** into your site

## Pricing
- **Free for 2 months**, counted from the day you first send data.
- After that the service stops until you pay. Your account shows how to pay, and your data is kept.
