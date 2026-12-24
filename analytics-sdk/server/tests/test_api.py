import os
import tempfile
import unittest

from fastapi.testclient import TestClient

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


if __name__ == "__main__":
    unittest.main()
