import io
import json
import os
import tempfile
import unittest
from datetime import datetime

from fastapi.testclient import TestClient
from openpyxl import Workbook

os.environ["ANALYTICS_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
from app import auth, db  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
