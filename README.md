# APKnation Analytics SDK

Sales and website analytics any business can plug into its own system: see what sells, what does not,
what makes or loses money, and what to expect next.

> **Status:** early development (v0.1). Not yet published to npm or hosted publicly.

## Features
- Best and slow sellers, unsold products, profit and loss per product
- Website visitors, top pages, referrers and viewed-but-not-bought products, without cookies
- 14-day sales forecast
- Plain-language findings, plus an optional AI assistant that answers questions about your sales
- Dashboard in English and Swahili, on desktop and mobile

## Connect any system
| You have | Use |
|---|---|
| Spreadsheets | Excel / CSV upload |
| A REST API | Node package that syncs automatically |
| Node.js or NestJS | `recordSale()` |
| Python (Django, Flask, FastAPI) | Python client |
| Any other language | HTTP API (`POST /v1/ingest`) |

## Architecture
```
Your system / files / website  ──►  Analytics server  ──►  Dashboard
   (SDK, Python, HTTP, CSV)        (FastAPI, SQLite)
```

| Folder | Contents |
|---|---|
| `analytics-sdk/sdk` | TypeScript SDK and CLI (Node 18+) |
| `analytics-sdk/server` | API, reports and dashboard (Python) |
| `analytics-sdk/clients/python` | Python client |
| `analytics-sdk/examples` | Demo script and sample data |

## Quick start
Requires Python 3.10+.

```bash
git clone https://github.com/APKnation/apknation-analytics-sdk.git
cd apknation-analytics-sdk/analytics-sdk/server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```
Open http://localhost:8000, create an account and upload a file.

### Build the Node package
```bash
cd analytics-sdk/sdk
npm install && npm pack
```

### AI assistant (optional)
Create a `.env` file in the repository root. Never commit it.

```
AI_MODEL=qwen/qwen3.8-27b
AI_API_KEY=your_groq_key
```
Ollama and Anthropic also work. Sales totals and product names are sent to the provider you choose.
AI answers can be wrong: check them against the figures on the dashboard.

## Security and privacy
- Passwords hashed with scrypt; HttpOnly session cookies; idle sessions expire
- Data separated per business; API keys can be rotated
- The visitor tracker stores no IP addresses and drops query strings

## Before production
- [ ] Email verification and password reset
- [ ] PostgreSQL and backups
- [ ] A way to undo a wrong upload
- [ ] Tested Docker deployment
- [ ] Privacy policy and terms

## Tests
```bash
cd analytics-sdk/server
pip install httpx
python -m unittest discover -s tests -t .
```
