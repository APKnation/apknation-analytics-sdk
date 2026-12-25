import io
import json
import os
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

os.environ["ANALYTICS_ENV_FILE"] = ""  # never read a real .env in tests

from fastapi.testclient import TestClient
from openpyxl import Workbook

os.environ["ANALYTICS_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
from app import auth, billing, db, insights, mail  # noqa: E402
from app.main import app  # noqa: E402

DAY = "2026-12-24T22:30:00Z"  # 25 December in Nairobi
BATCH = {
    "products": [{"id": "A", "name": "Rice", "price": 10, "cost": 6}, {"id": "Z", "name": "Unsold"}],
    "orders": [{"id": "1", "date": DAY, "items": [{"productId": "A", "quantity": 2, "price": 10}]}],
}


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.auth = {"Authorization": f"Bearer {db.create_tenant(self.id())}"}

    def report(self, auth=None):
        url = "/v1/reports/summary?from=2026-12-25&to=2026-12-25"
        return self.client.get(url, headers=auth or self.auth).json()

    def send(self, body):
        self.assertEqual(self.client.post("/v1/ingest", json=body, headers=self.auth).status_code, 200)

    def test_profit_timezone_and_idempotency(self):
        self.send(BATCH)
        self.send(BATCH)
        report = self.report()
        self.assertEqual(report["totals"], {"orders": 1, "revenue": 20.0, "profit": 8.0, "costCoverage": 1.0})
        self.assertEqual([p["productId"] for p in report["unsold"]], ["Z"])

    def test_cost_change_does_not_rewrite_history(self):
        self.send(BATCH)
        self.send({"products": [{"id": "A", "name": "Rice", "cost": 9}]})
        self.send({"orders": BATCH["orders"]})
        self.assertEqual(self.report()["totals"]["profit"], 8.0)

    def test_missing_cost_is_not_guessed(self):
        self.send({"orders": BATCH["orders"]})
        self.assertIsNone(self.report()["totals"]["profit"])

    def test_tenants_are_isolated(self):
        self.send(BATCH)
        other = {"Authorization": f"Bearer {db.create_tenant('other')}"}
        self.assertEqual(self.report(other)["totals"]["orders"], 0)

    def test_bad_key_rejected(self):
        self.assertEqual(self.client.get("/v1/reports/summary", headers={"Authorization": "Bearer no"}).status_code, 401)

    def test_dashboard_login(self):
        key = db.create_tenant("dash")
        auth.create_user("Dev@Example.com", "correct-horse-1", key)
        self.client.post("/v1/ingest", json=BATCH, headers={"Authorization": f"Bearer {key}"})
        browser = TestClient(app)
        bad = browser.post("/v1/auth/login", json={"email": "dev@example.com", "password": "wrong-password"})
        self.assertEqual(bad.status_code, 401)
        ok = browser.post("/v1/auth/login", json={"email": "dev@example.com", "password": "correct-horse-1"})
        self.assertIn("HttpOnly", ok.headers["set-cookie"])
        report = browser.get("/v1/reports/summary?from=2026-12-25&to=2026-12-25").json()
        self.assertEqual(report["totals"]["orders"], 1)
        self.assertEqual(browser.post("/v1/ingest", json=BATCH).status_code, 401)  # cookie cannot write
        browser.post("/v1/auth/logout")
        self.assertEqual(browser.get("/v1/auth/me").status_code, 401)

    def test_login_locks_after_repeated_failures(self):
        browser = TestClient(app)
        body = {"email": "nobody@example.com", "password": "wrong-password"}
        codes = [browser.post("/v1/auth/login", json=body).status_code for _ in range(6)]
        self.assertEqual(codes[-1], 429)

    def upload(self, kind, content, mapping, name="data.csv", headers=None, decimal="."):
        return self.client.post(
            "/v1/import", headers=headers or self.auth, files={"file": (name, content)},
            data={"kind": kind, "mapping": json.dumps(mapping), "decimal": decimal, "lang": "sw"},
        )

    SALES = {"date": "Tarehe", "product": "Bidhaa", "quantity": "Idadi", "total": "Jumla"}

    def test_csv_sales_then_costs(self):
        sales = 'Tarehe,Bidhaa,Idadi,Jumla\n25/12/2026,Rice,3,"KES 1,000"\n25/12/2026,Rice,3,"KES 1,000"\n'
        for _ in range(2):  # the same file twice must not double
            self.assertEqual(self.upload("sales", sales, self.SALES).status_code, 200)
        totals = self.report()["totals"]
        self.assertEqual((totals["orders"], totals["revenue"], totals["profit"]), (2, 2000.0, None))
        products = "Code;Jina;Gharama\nR1;rice;200\n"
        self.assertEqual(self.upload("products", products, {"id": "Code", "name": "Jina", "cost": "Gharama"}).status_code, 200)
        self.assertEqual(self.report()["totals"]["profit"], 800.0)

    def test_excel_import(self):
        book = Workbook()
        book.active.append(["Tarehe", "Bidhaa", "Idadi", "Jumla"])
        book.active.append([datetime(2026, 12, 25, 9, 0), "Soap", 2, 200])
        data = io.BytesIO()
        book.save(data)
        preview = self.client.post("/v1/import/preview", headers=self.auth, files={"file": ("a.xlsx", data.getvalue())})
        self.assertEqual(preview.json()["suggested"]["sales"]["product"], "Bidhaa")
        self.assertEqual(self.upload("sales", data.getvalue(), self.SALES, "a.xlsx").json()["orders"], 1)

    def test_one_bad_row_imports_nothing(self):
        sales = "Tarehe,Bidhaa,Idadi,Jumla\n25/12/2026,Rice,1,10\nkesho,Rice,1,10\n"
        response = self.upload("sales", sales, self.SALES)
        self.assertEqual(response.status_code, 422)
        self.assertIn("Mstari 3", response.json()["detail"]["errors"][0])
        self.assertEqual(self.report()["totals"]["orders"], 0)

    def test_import_needs_auth_and_own_origin(self):
        self.assertEqual(self.upload("sales", "x", {}, headers={"Authorization": "Bearer no"}).status_code, 401)
        auth.create_user("imp@example.com", "correct-horse-1", self.auth["Authorization"].split()[1])
        browser = TestClient(app)
        browser.post("/v1/auth/login", json={"email": "imp@example.com", "password": "correct-horse-1"})
        response = browser.post("/v1/import/preview", headers={"Origin": "https://evil.example"}, files={"file": ("a.csv", "a\n1\n")})
        self.assertEqual(response.status_code, 403)

    def test_european_numbers(self):
        sales = "Tarehe;Bidhaa;Idadi;Jumla\n25/12/2026;Rice;2;\u20ac 1.200,50\n"
        self.assertEqual(self.upload("sales", sales, self.SALES, decimal=",").status_code, 200)
        self.assertEqual(self.report()["totals"]["revenue"], 1200.5)

    def test_signup_then_new_key(self):
        browser = TestClient(app)
        body = {"business": "New Shop", "email": "new@example.com", "password": "correct-horse-1"}
        self.assertEqual(browser.post("/v1/auth/register", json=body).status_code, 201)
        self.assertEqual(browser.post("/v1/auth/register", json=body).status_code, 409)
        first = browser.post("/v1/keys").json()["apiKey"]
        second = browser.post("/v1/keys").json()["apiKey"]
        codes = [self.client.post("/v1/ingest", json={}, headers={"Authorization": f"Bearer {k}"}).status_code for k in (first, second)]
        self.assertEqual(codes, [401, 200])

    def test_visitors_without_cookies_or_query_strings(self):
        key = self.client.get("/v1/site", headers=self.auth).json()["siteKey"]
        for kind, path in (("pageview", "/p?email=a@b.com"), ("product_view", "/p")):
            body = json.dumps({"key": key, "type": kind, "path": path, "productId": "A"})
            self.assertEqual(self.client.post("/v1/collect", content=body).status_code, 204)
        report = self.client.get("/v1/reports/visitors", headers=self.auth).json()
        self.assertEqual((report["visitors"], report["topPages"]), (1, [{"path": "/p", "count": 1}]))
        self.assertEqual(self.client.post("/v1/ingest", json={}, headers={"Authorization": f"Bearer {key}"}).status_code, 401)

    def test_forecast_needs_history_then_predicts(self):
        self.assertFalse(self.client.get("/v1/reports/forecast", headers=self.auth).json()["ready"])
        now = datetime.now(timezone.utc)
        self.send({"orders": [{"id": str(i), "date": (now - timedelta(days=i)).isoformat(),
                               "items": [{"productId": "A", "quantity": 1, "price": 100 + i % 7}]} for i in range(1, 60)]})
        forecast = self.client.get("/v1/reports/forecast", headers=self.auth).json()
        self.assertEqual(len(forecast["days"]), 14)
        self.assertTrue(80 < forecast["days"][0]["expected"] < 130)

    def test_ai_is_off_without_a_key(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ.pop("OLLAMA_MODEL", None)
        os.environ.pop("AI_MODEL", None)
        self.assertEqual(self.client.post("/v1/reports/ai", headers=self.auth).status_code, 503)

    def test_ai_uses_a_local_ollama_without_a_key(self):
        seen = {}

        def fake(url, payload, headers, timeout):
            seen.update(url=url, headers=headers, model=payload["model"])
            self.assertIn("Soap?", payload["messages"][1]["content"])
            return {"message": {"content": " Sawa. "}}

        with mock.patch.dict(os.environ, {"OLLAMA_MODEL": "qwen3.5:4b"}, clear=False), mock.patch.object(insights, "_post", fake):
            os.environ.pop("OLLAMA_API_KEY", None)
            os.environ.pop("OLLAMA_URL", None)
            self.assertEqual(insights.explain(999, {}, "sw", "Soap?"), "Sawa.")
        self.assertEqual(seen, {"url": "http://localhost:11434/api/chat", "headers": {}, "model": "qwen3.5:4b"})

    def test_ai_openai_compatible_strips_thinking(self):
        def fake(url, payload, headers, timeout):
            self.assertEqual((url, headers), ("https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer k"}))
            return {"choices": [{"message": {"content": "<think>hmm</think> Sawa."}}]}

        env = {"AI_MODEL": "m", "AI_API_KEY": "k", "OLLAMA_MODEL": "ignored"}
        with mock.patch.dict(os.environ, env), mock.patch.object(insights, "_post", fake):
            os.environ.pop("AI_BASE_URL", None)
            self.assertEqual(insights.explain(998, {}, "en"), "Sawa.")

    def test_ai_gets_findings_as_sentences(self):
        def fake(url, payload, headers, timeout):
            self.assertIn("Sales revenue rose 11%", payload["messages"][1]["content"])
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.dict(os.environ, {"AI_MODEL": "m"}), mock.patch.object(insights, "_post", fake):
            insights.explain(997, {"findings": [{"code": "up", "args": [11]}]}, "sw")

    def test_import_rejects_one_column_used_twice(self):
        mapping = {"date": "d", "product": "q", "quantity": "q", "price": "p"}
        response = self.client.post(
            "/v1/import", files={"file": ("a.csv", b"d,q,p\n01/12/2026,2,10\n")},
            data={"kind": "sales", "mapping": json.dumps(mapping)}, headers=self.auth)
        self.assertEqual(response.status_code, 422)
        self.assertIn("more than once", response.text)

    def test_billing_starts_with_first_data_then_expires_until_paid(self):
        key = db.create_tenant("Bill")
        auth.create_user("bill@x.com", "correct-horse-1", key)
        headers = {"Authorization": f"Bearer {key}"}
        read = lambda: self.client.get("/v1/account/billing", headers=headers).json()
        self.assertEqual(read()["status"], "not_started")
        self.client.post("/v1/ingest", json={"products": [{"id": "A", "name": "A"}]}, headers=headers)
        self.assertEqual((read()["status"], read()["daysLeft"]), ("trial", 60))
        with db.connect() as con:
            con.execute("UPDATE billing SET started_at = '2020-01-01T00:00:00+00:00' WHERE started_at > '2021'")
        self.assertEqual(read()["status"], "expired")
        for response in (self.client.post("/v1/ingest", json={}, headers=headers),
                         self.client.get("/v1/reports/summary", headers=headers)):
            self.assertEqual(response.status_code, 402)
        with db.connect() as con:
            billing.mark_paid(con, "BILL@x.com", 1)
        self.assertEqual((read()["status"], read()["daysLeft"]), ("paid", 30))

    def test_undo_an_upload_keeps_other_data_and_needs_a_sign_in(self):
        key = db.create_tenant("Undo")
        auth.create_user("undo@x.com", "correct-horse-1", key)
        headers = {"Authorization": f"Bearer {key}"}
        browser = TestClient(app)
        browser.post("/v1/auth/login", json={"email": "undo@x.com", "password": "correct-horse-1"}).raise_for_status()
        browser.post("/v1/ingest", json={"products": [{"id": "K", "name": "Keep"}]}, headers=headers).raise_for_status()
        mapping = {"date": "d", "product": "n", "quantity": "q", "price": "p", "order": "r"}
        browser.post("/v1/import", files={"file": ("bad.csv", b"d,n,q,p,r\n01/12/2026,Wrong,1,5,1\n01/12/2026,Keep,1,5,2\n")},
                     data={"kind": "sales", "mapping": json.dumps(mapping)}).raise_for_status()
        upload = browser.get("/v1/imports").json()[0]["id"]
        self.assertEqual(self.client.post(f"/v1/imports/{upload}/undo", headers=headers).status_code, 403)
        self.assertEqual(browser.post(f"/v1/imports/{upload}/undo", json={}).status_code, 204)
        with db.connect() as con:
            tenant = con.execute("SELECT tenant_id FROM users WHERE email = 'undo@x.com'").fetchone()[0]
            count = lambda table: con.execute(f"SELECT count(*) FROM {table} WHERE tenant_id = ?", (tenant,)).fetchone()[0]
            self.assertEqual((count("orders"), count("products")), (0, 1))
        self.assertEqual(browser.post("/v1/data/delete", json={"confirm": True}).status_code, 204)

    def test_email_confirmation_and_password_reset(self):
        sent = []
        env = {"BREVO_API_KEY": "k", "MAIL_FROM": "a@b.com"}
        with mock.patch.dict(os.environ, env), mock.patch.object(mail, "send", lambda to, kind, token, lang: sent.append((kind, token))):
            auth._signups.clear()
            browser = TestClient(app)
            body = {"business": "Mail", "email": "mail@x.com", "password": "correct-horse-1"}
            self.assertEqual(browser.post("/v1/auth/register", json=body).json(), {"verify": True})
            self.assertEqual(browser.post("/v1/auth/login", json=body).status_code, 403)
            token = sent[-1][1]
            self.assertEqual(browser.post("/v1/auth/verify", json={"token": token}).status_code, 204)
            self.assertEqual(browser.post("/v1/auth/verify", json={"token": token}).status_code, 400)
            self.assertEqual(browser.post("/v1/auth/login", json=body).status_code, 200)
            self.assertEqual(browser.post("/v1/auth/forgot", json={"email": "nobody@x.com"}).status_code, 202)
            count = len(sent)
            self.assertEqual(browser.post("/v1/auth/forgot", json={"email": "mail@x.com"}).status_code, 202)
            self.assertEqual((len(sent), sent[-1][0]), (count + 1, "reset"))
            new = {"token": sent[-1][1], "password": "another-horse-2"}
            self.assertEqual(browser.post("/v1/auth/reset", json=new).status_code, 204)
            self.assertEqual(browser.get("/v1/auth/me").status_code, 401)
            self.assertEqual(browser.post("/v1/auth/login", json={**body, "password": "another-horse-2"}).status_code, 200)

    def test_advanced_report(self):
        key = db.create_tenant("Deep")
        headers = {"Authorization": f"Bearer {key}"}
        item = lambda p, price: {"productId": p, "quantity": 1, "price": price}
        orders = [
            {"id": "old", "date": "2026-02-20T09:00:00Z", "items": [item("tea", 40)]},
            {"id": "1", "date": "2026-03-02T09:00:00Z", "items": [item("tea", 80), item("sugar", 15)]},
            {"id": "2", "date": "2026-03-03T09:00:00Z", "items": [item("tea", 0), item("sugar", 0), item("salt", 5)]},
        ]
        products = [{"id": "tea", "name": "Tea", "cost": 10}]
        self.client.post("/v1/ingest", json={"products": products, "orders": orders}, headers=headers)
        self.client.post("/v1/ingest", json={"products": [{"id": "tea", "name": "Tea"}]}, headers=headers)
        with db.connect() as con:
            self.assertIn((1000,), con.execute("SELECT cost FROM products WHERE id = 'tea' AND name = 'Tea'").fetchall())
        r = self.client.get("/v1/reports/advanced?from=2026-03-01&to=2026-03-14&tz=UTC", headers=headers).json()
        self.assertEqual(r["comparison"]["revenue"], {"current": 100.0, "previous": 40.0, "change": 1.5})
        self.assertEqual([r["abc"][k]["top"] for k in "ABC"], [["Tea"], ["sugar"], ["salt"]])
        self.assertEqual(r["movers"]["rising"][0]["name"], "Tea")
        self.assertEqual((r["pairs"][0]["orders"], r["pairs"][0]["confidence"]), (2, 1.0))
        self.assertEqual(r["weekdays"][0]["revenue"], 95.0)
        self.assertEqual(r["hours"][9]["orders"], 2)

    def test_key_by_email(self):
        sent = []
        ok = [False]
        env = {"EMAIL_HOST": "h", "EMAIL_HOST_USER": "u@x.com", "EMAIL_HOST_PASSWORD": "p"}
        with mock.patch.dict(os.environ, env), mock.patch.object(
                mail, "send", lambda to, kind, token, lang="en": sent.append((kind, token)) or ok[0]):
            insights._hits.clear()
            body = {"business": "Duka", "email": "key@x.com"}
            self.assertEqual(self.client.post("/v1/keys/request", json=body).status_code, 503)
            ok[0] = True  # the failed attempt must not have taken the address
            self.assertEqual(self.client.post("/v1/keys/request", json=body).status_code, 202)
            kind, key = sent[-1]
            self.assertEqual(kind, "key")
            headers = {"Authorization": f"Bearer {key}"}
            self.assertEqual(self.client.post("/v1/ingest", json={}, headers=headers).status_code, 200)
            self.assertEqual(self.client.post("/v1/keys/request", json=body).status_code, 202)
            self.assertEqual(sent[-1], ("have_account", ""))
            self.assertEqual(self.client.post("/v1/ingest", json={}, headers=headers).status_code, 200)
            with mock.patch.dict(os.environ, {"ALLOW_SIGNUP": "false"}):
                self.assertEqual(self.client.post("/v1/keys/request", json=body).status_code, 403)


if __name__ == "__main__":
    unittest.main()
