"""R1 through Nginx against the Compose PostgreSQL instance."""
import json
import os
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from redact import register


class GatewayTests(unittest.TestCase):
    def request(self, method, path, payload=None):
        request = Request(
            os.environ["NOTIFY_GATEWAY_URL"].rstrip("/") + path,
            method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            is_json = response.headers.get_content_type() == "application/json"
            return response.status, json.loads(body) if body and is_json else None, response.headers

    def test_subscription_lifecycle(self):
        path = "/v2/subscriptions"
        payload = {
            "target_url": "http://192.168.95.129:9090/hook",
            "events": ["bookstack.page.updated"],
        }
        status, data, headers = self.request("POST", path, payload)
        if isinstance(data, dict):
            register(data.get("secret"))
        self.assertEqual(status, 201)
        self.assertEqual(set(data), {"id", "secret"})
        self.assertGreaterEqual(len(data["secret"]), 43)
        self.assertEqual(headers["Cache-Control"], "no-store")
        item_path = f"{path}/{data['id']}"
        self.addCleanup(self.request, "DELETE", item_path)
        status, rows, _ = self.request("GET", path)
        self.assertEqual(status, 200)
        self.assertEqual([row for row in rows if row["id"] == data["id"]], [
            {"id": data["id"], **payload}
        ])
        self.assertEqual(self.request("DELETE", item_path)[:2], (204, None))
        self.assertNotIn(data["id"], {row["id"] for row in self.request("GET", path)[1]})
        self.assertEqual(self.request("DELETE", f"{path}/{uuid4()}")[0], 404)

    def test_invalid_entries_and_private_backend_routes(self):
        path = "/v2/subscriptions"
        for payload in (
            {"target_url": "ftp://example.org/hook", "events": ["bookstack.page.updated"]},
            {"target_url": "http://receiver/hook", "events": []},
        ):
            self.assertEqual(self.request("POST", path, payload)[0], 422)
        for private_path in ("/healthz", "/readyz", "/metrics", "/openapi.json"):
            self.assertEqual(self.request("GET", private_path)[0], 404)


if __name__ == "__main__":
    unittest.main()
