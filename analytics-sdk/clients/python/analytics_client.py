"""Record sales from any Python app (Django, Flask, FastAPI). Standard library only.

    analytics = Analytics("https://analytics.example.com", os.environ["ANALYTICS_KEY"])
    analytics.record_sale({"id": "101", "items": [{"productId": "A", "name": "Rice", "quantity": 2, "price": 800}]})

record_sale never raises. Unsent sales stay in queue_file; call flush() from a scheduled job to retry.
Use one queue_file per process.
"""
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone

log = logging.getLogger("analytics")


class Analytics:
    def __init__(self, endpoint: str, api_key: str, queue_file: str = ".analytics-queue.json", timeout: float = 3):
        if not endpoint.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise ValueError("endpoint must use https")
        self.url = endpoint.rstrip("/") + "/v1/ingest"
        self.key, self.queue_file, self.timeout = api_key, queue_file, timeout
        self._lock = threading.Lock()

    def record_sale(self, sale: dict) -> None:
        try:
            sale = {**sale, "id": str(sale["id"]), "date": sale.get("date") or datetime.now(timezone.utc).isoformat()}
            with self._lock:
                self._save([*self._load(), sale])
            threading.Thread(target=self.flush, daemon=True).start()
        except Exception:
            log.exception("sale was not recorded")

    def flush(self) -> None:
        with self._lock:
            try:
                queue = self._load()
                while queue:
                    self._send(queue[0])
                    queue.pop(0)
                    self._save(queue)
            except Exception as error:
                log.warning("sales are waiting to be sent: %s", error)

    def _send(self, sale: dict) -> None:
        products = [{"id": i["productId"], "name": i["name"], "price": i["price"], "cost": i.get("cost")}
                    for i in sale["items"] if i.get("name")]
        items = [{k: v for k, v in i.items() if k != "name"} for i in sale["items"]]
        body = json.dumps({"products": products, "orders": [{**sale, "items": items}]}, default=str).encode()
        request = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        try:
            urllib.request.urlopen(request, timeout=self.timeout).close()
        except urllib.error.HTTPError as error:
            if error.code != 422:  # invalid data can never succeed: drop it
                raise
            log.error("sale %s was rejected as invalid and dropped", sale["id"])

    def _load(self) -> list:
        try:
            with open(self.queue_file, encoding="utf-8") as file:
                return json.load(file)
        except FileNotFoundError:
            return []

    def _save(self, queue: list) -> None:
        with open(self.queue_file + ".tmp", "w", encoding="utf-8") as file:
            json.dump(queue, file, default=str)
        os.replace(self.queue_file + ".tmp", self.queue_file)
