import socket
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from notify_svc.app import create_app
from notify_svc.config import Settings


EVENT = "bookstack.page.updated"


class MemoryStore:
    def __init__(self):
        self.rows = {}

    def initialize(self):
        pass

    def ready(self):
        pass

    def create(self, target_url, events, ciphertext):
        subscription_id = uuid4()
        self.rows[subscription_id] = {
            "id": subscription_id, "target_url": target_url,
            "events": events, "ciphertext": ciphertext,
        }
        return subscription_id

    def list_active(self):
        return [
            {key: row[key] for key in ("id", "target_url", "events")}
            for row in self.rows.values() if not row.get("disabled")
        ]

    def disable(self, subscription_id):
        if subscription_id not in self.rows:
            return False
        self.rows[subscription_id]["disabled"] = True
        return True


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        self.key = Fernet.generate_key()
        self.store = MemoryStore()
        self.client = self.enterContext(TestClient(create_app(
            Settings("unused", self.key.decode()), self.store
        )))
        self.payload = {"target_url": "https://receiver.example/hook", "events": [EVENT]}

    @patch("notify_svc.app.socket.getaddrinfo", return_value=[
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
    ])
    def test_create_encrypt_list_and_delete(self, _resolve):
        response = self.client.post("/v2/subscriptions", json=self.payload)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        created = response.json()
        self.assertEqual(set(created), {"id", "secret"})
        self.assertGreaterEqual(len(created["secret"]), 43)
        row = next(iter(self.store.rows.values()))
        self.assertNotEqual(row["ciphertext"], created["secret"].encode())
        self.assertEqual(Fernet(self.key).decrypt(row["ciphertext"]).decode(), created["secret"])
        self.assertEqual(self.client.get("/v2/subscriptions").json(), [
            {"id": created["id"], **self.payload}
        ])
        path = "/v2/subscriptions/" + created["id"]
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.get("/v2/subscriptions").json(), [])

    def test_invalid_entries_are_not_persisted_or_reflected(self):
        changes = [
            {"events": []}, {"events": [EVENT, EVENT]}, {"events": ["unknown"]},
            {"target_url": "file:///tmp/file"}, {"target_url": "http://[::1]/"},
            {"target_url": "http://127.0.0.1/"}, {"target_url": "http://localhost/"},
            {"target_url": "https://user:sentinel@example.com/"}, {"target_url": "https://example.com/#fragment"},
            {"target_url": "https://bad_host.example/"}, {"extra": "field"},
        ]
        for change in changes:
            with self.subTest(change=change):
                response = self.client.post("/v2/subscriptions", json=self.payload | change)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("sentinel", response.text)
        self.assertEqual(self.store.rows, {})

    @patch("notify_svc.app.socket.getaddrinfo", return_value=[
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.95.129", 443)),
    ])
    def test_public_mode_rejects_mixed_dns_answers(self, _resolve):
        self.assertEqual(self.client.post("/v2/subscriptions", json=self.payload).status_code, 422)

    def test_private_mode_requires_explicit_setting(self):
        with TestClient(create_app(Settings("unused", self.key.decode(), True), self.store)) as client:
            result = client.post("/v2/subscriptions", json=self.payload | {
                "target_url": "http://192.168.95.129:9090/hook"
            })
        self.assertEqual(result.status_code, 201)

    def test_health_and_unknown_subscription(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.assertEqual(self.client.get("/readyz").status_code, 200)
        self.assertEqual(self.client.delete(f"/v2/subscriptions/{uuid4()}").status_code, 404)
        self.assertEqual(self.client.delete("/v2/subscriptions/invalid").status_code, 422)
