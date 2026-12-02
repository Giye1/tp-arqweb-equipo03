"""Acceptance tests with real JetStream, PostgreSQL, notify-svc, Nginx and HTTP receivers."""
import asyncio
import hashlib
import hmac
import json
import os
import shlex
import subprocess
import time
import unittest
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from redact import register

import nats
from nats.js.errors import NotFoundError

SUBJECT = "bookstack.page.updated"
DLQ = "dlq.notify-svc." + SUBJECT


def request(base, path, method="GET", data=None, headers=None, timeout=5):
    if data is not None and not isinstance(data, bytes):
        data = json.dumps(data).encode()
    req = Request(base + path, data=data, method=method,
                  headers={"Content-Type": "application/json", **(headers or {})})
    try:
        response = urlopen(req, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        return response.status, response.read()


async def wait_for(check, timeout=8, *, description="Condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = await check()
        if result:
            return result
        await asyncio.sleep(0.05)
    raise AssertionError(f"{description} not observed within {timeout}s")


class Deliveries(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = os.environ["NOTIFY_GATEWAY_URL"]
        self.backend = self.backend_address()
        self.stub = os.environ["NOTIFY_STUB_ADMIN_URL"]
        self.target = os.environ["NOTIFY_STUB_TARGET_URL"]
        self.client = await nats.connect(os.environ["NOTIFY_TEST_NATS_URL"])
        self.addAsyncCleanup(self.client.close)
        self.js = self.client.jetstream()

        async def healthy():
            try:
                return request(self.stub, "/admin/health")[0] == 200
            except URLError:
                return False
        await wait_for(healthy)

    @staticmethod
    def backend_address():
        command = os.getenv("NOTIFY_BACKEND_PORT_COMMAND")
        if not command:
            return os.environ["NOTIFY_BACKEND_URL"]
        address = subprocess.check_output(shlex.split(command), text=True, timeout=3).strip()
        if not address:
            raise OSError("notify port has not been published yet")
        if not address.startswith("127.0.0.1:"):
            raise AssertionError("notify port is not published on loopback")
        return "http://" + address

    def subscribe(self, steps):
        name = uuid4().hex
        status, body = request(self.gateway, "/v2/subscriptions", "POST", {
            "target_url": f"{self.target}/webhook/{name}", "events": [SUBJECT]
        })
        self.assertEqual(status, 201)
        created = json.loads(body)
        register(created.get("secret"))
        subscription_id = created["id"]
        self.addCleanup(request, self.gateway, f"/v2/subscriptions/{subscription_id}", "DELETE")
        self.assertEqual(request(self.stub, f"/admin/{name}", "POST", {
            "secret": created["secret"], "steps": steps
        })[0], 204)
        return subscription_id, name, created["secret"]

    async def publish(self):
        event_id = str(uuid4())
        body = json.dumps({
            "event_id": event_id, "type": SUBJECT, "version": "1.0",
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "notify-acceptance",
            "payload": {
                "page_id": 42, "book_id": 7, "source_revision": 2,
                "actor": {"id": 3, "name": "prueba"},
            },
        }, indent=2, ensure_ascii=False).encode() + b"\n"
        await self.js.publish(SUBJECT, body)
        return event_id, body

    def history(self, subscription):
        status, body = request(self.gateway, f"/v2/subscriptions/{subscription}/deliveries")
        self.assertEqual(status, 200, f"Delivery history through gateway for {subscription}")
        return json.loads(body)

    async def delivery(self, subscription, event_id, state, timeout=8, attempts=None):
        observed = None

        async def check():
            nonlocal observed
            observed = next((row for row in self.history(subscription)
                             if row["event_id"] == event_id), None)
            if observed and observed["state"] == state and (attempts is None or observed["attempts"] == attempts):
                return observed
            return None

        try:
            return await wait_for(check, timeout, description=f"Delivery {event_id} in state {state}")
        except AssertionError as error:
            raise AssertionError(f"{error}; expected attempts={attempts}; last history={observed}") from error

    def hits(self, receiver):
        status, body = request(self.stub, f"/admin/{receiver}")
        self.assertEqual(status, 200)
        return json.loads(body)

    async def test_t1_exact_signed_bytes_and_altered_signature(self):
        subscription, receiver, secret = self.subscribe([[200, 0]])
        event_id, body = await self.publish()
        await self.delivery(subscription, event_id, "delivered")
        self.assertEqual(self.hits(receiver)[0]["body_sha256"], hashlib.sha256(body).hexdigest())
        timestamp = str(int(time.time()))
        payload = timestamp.encode() + b"." + body
        valid = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        wrong = ("0" if valid[0] != "0" else "1") + valid[1:]
        path = f"/webhook/{receiver}"
        headers = {"X-Timestamp": timestamp, "X-Event-Id": event_id}
        self.assertEqual(request(self.stub, path, "POST", body, headers | {
            "X-Signature": f"sha256={wrong}",
        })[0], 401)
        self.assertEqual(request(self.stub, path, "POST", body + b" ", headers | {
            "X-Signature": f"sha256={valid}",
        })[0], 401)
        self.assertEqual(len(self.hits(receiver)), 1)

    async def test_t2_backoff_then_success(self):
        subscription, receiver, _ = self.subscribe([[500, 0], [500, 0], [200, 0]])
        event_id, _ = await self.publish()
        row = await self.delivery(subscription, event_id, "delivered")
        self.assertEqual((row["attempts"], row["last_http_status"]), (3, 200))
        hits = self.hits(receiver)
        self.assertEqual([hit["status"] for hit in hits], [500, 500, 200])
        self.assertGreaterEqual(hits[1]["received_at"] - hits[0]["received_at"], 1)
        self.assertGreaterEqual(hits[2]["received_at"] - hits[1]["received_at"], 2)
        status, metrics = request(self.backend, "/metrics")
        self.assertEqual(status, 200)
        self.assertIn(b'notify_deliveries_total{result="delivered"}', metrics)
        self.assertIn(b"notify_delivery_latency_seconds_bucket{", metrics)

    async def test_r5_observability(self):
        subscription, _, secret = self.subscribe([[200, 0]])
        event_id, body = await self.publish()
        await self.delivery(subscription, event_id, "delivered")
        status, metrics = request(self.backend, "/metrics")
        self.assertEqual(status, 200)
        self.assertIn(b'notify_deliveries_total{result="delivered"}', metrics)
        self.assertIn(b"# TYPE notify_delivery_latency_seconds histogram", metrics)
        logs = subprocess.check_output(shlex.split(os.environ["NOTIFY_LOG_COMMAND"]),
                                       timeout=10, stderr=subprocess.STDOUT)
        matches = []
        for line in logs.splitlines():
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(entry, dict) and entry.get("message") == "webhook_attempt":
                if entry.get("event_id") == event_id and entry.get("subscription_id") == subscription:
                    matches.append(entry)
        self.assertEqual(len(matches), 1)
        entry = matches[0]
        self.assertEqual((entry["attempt"], entry["result"], entry["http_status"]), (1, "delivered", 200))
        self.assertGreaterEqual(entry["duration_seconds"], 0)
        self.assertEqual(set(entry), {"event_id", "subscription_id", "timestamp", "service",
                                      "message", "attempt", "duration_seconds", "result", "http_status"})
        self.assertFalse(any(value in logs or value in metrics for value in
                             (secret.encode(), body, b"sha256=")))

    async def test_t3_permanent_failure_and_slow_receiver_isolation(self):
        slow_id, slow, _ = self.subscribe([[200, 10], [200, 0]])
        healthy_id, healthy, _ = self.subscribe([[200, 0]])
        bad_id, bad, _ = self.subscribe([[400, 0]])
        event_id, _ = await self.publish()
        healthy_row = await self.delivery(healthy_id, event_id, "delivered")
        self.assertEqual(healthy_row["attempts"], 1)

        async def slow_started():
            return self.hits(slow)

        slow_hits = await wait_for(slow_started)
        gap = abs(self.hits(healthy)[0]["received_at"] - slow_hits[0]["received_at"])
        self.assertLess(gap, 1)
        print(f"\nT3: diferencia entre recepciones: {gap:.3f} s", flush=True)
        bad_row = await self.delivery(bad_id, event_id, "failed")
        self.assertEqual((bad_row["attempts"], bad_row["last_http_status"]), (1, 400))
        pending = await self.delivery(slow_id, event_id, "pending", attempts=1)
        self.assertIsNone(pending["last_http_status"])
        slow_row = await self.delivery(slow_id, event_id, "delivered")
        self.assertEqual(slow_row["attempts"], 2)
        self.assertEqual(len(self.hits(bad)), 1)
        self.assertGreaterEqual(self.hits(slow)[1]["received_at"] - slow_hits[0]["received_at"], 3.8)
        self.assertLess(self.hits(slow)[1]["received_at"] - slow_hits[0]["received_at"], 8)

    async def restart_service(self):
        previous = self.backend
        await asyncio.to_thread(
            subprocess.run, shlex.split(os.environ["NOTIFY_RESTART_COMMAND"]),
            check=True, timeout=20,
        )
        last_probe = "no check completed"

        async def ready():
            nonlocal last_probe
            try:
                # Docker may reassign a dynamically published port after restart.
                self.backend = await asyncio.to_thread(self.backend_address)
                direct = await asyncio.to_thread(request, self.backend, "/readyz", timeout=1)
                if direct[0] != 200:
                    last_probe = f"direct readiness HTTP {direct[0]} at {self.backend}"
                    return False
                proxy = await asyncio.to_thread(request, self.gateway, "/v2/subscriptions", timeout=1)
                last_probe = f"gateway HTTP {proxy[0]} after direct readiness at {self.backend}"
                return proxy[0] == 200
            except (URLError, OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                last_probe = f"{type(error).__name__}: {error}"
                return False

        try:
            await wait_for(ready, 15, description="notify readiness and gateway after restart")
        except AssertionError as error:
            raise AssertionError(f"{error}; previous backend={previous}; last probe={last_probe}") from error
        print(f"\nnotify restart: backend {previous} -> {self.backend}; gateway ready", flush=True)

    async def test_expired_reservation_recovers_after_restart(self):
        subscription, receiver, _ = self.subscribe([[200, 10], [200, 0]])
        event_id, _ = await self.publish()
        await self.delivery(subscription, event_id, "in_flight", attempts=1)

        async def received():
            return self.hits(receiver)

        await wait_for(received, 2)
        await self.restart_service()
        row = await self.delivery(subscription, event_id, "delivered", timeout=16)
        self.assertEqual(row["attempts"], 2)
        hits = self.hits(receiver)
        self.assertEqual(len(hits), 2)
        self.assertGreaterEqual(hits[1]["received_at"] - hits[0]["received_at"], 9)

    async def test_t4_restart_pending_and_duplicate_event(self):
        pending_id, pending, _ = self.subscribe([[500, 0], [500, 0], [200, 0]])
        done_id, done, _ = self.subscribe([[200, 0]])
        event_id, body = await self.publish()
        await self.delivery(done_id, event_id, "delivered")
        await self.delivery(pending_id, event_id, "pending", attempts=2)
        await self.restart_service()
        result = await self.delivery(pending_id, event_id, "delivered", timeout=15)
        self.assertEqual(result["attempts"], 3)
        duplicate = await self.js.publish(SUBJECT, body)

        async def acknowledged():
            info = await self.js.consumer_info("BOOKSTACK_PAGES", "notify-svc-pages-v1")
            return info.ack_floor.stream_seq >= duplicate.seq

        await wait_for(acknowledged)
        for subscription, receiver, count in ((done_id, done, 1), (pending_id, pending, 3)):
            rows = [row for row in self.history(subscription) if row["event_id"] == event_id]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["attempts"], count)
            self.assertEqual(len(self.hits(receiver)), count)

    async def test_transient_disconnect_retries(self):
        subscription, receiver, _ = self.subscribe([[0, 0], [200, 0]])
        event_id, _ = await self.publish()
        row = await self.delivery(subscription, event_id, "delivered", timeout=15)
        self.assertEqual((row["attempts"], row["last_http_status"]), (2, 200))
        self.assertEqual([hit["status"] for hit in self.hits(receiver)], [0, 200])

    async def test_429_and_exhausted_dlq(self):
        retry_id, retry, _ = self.subscribe([[429, 0], [200, 0]])
        fail_id, fail, _ = self.subscribe([[503, 0]])
        event_id, _ = await self.publish()
        self.assertEqual((await self.delivery(retry_id, event_id, "delivered"))["attempts"], 2)
        self.assertEqual([hit["status"] for hit in self.hits(retry)], [429, 200])
        failure = await self.delivery(fail_id, event_id, "failed", timeout=22)
        self.assertEqual((failure["attempts"], failure["last_http_status"]), (5, 503))
        hits = self.hits(fail)
        self.assertEqual(len(hits), 5)
        for previous, current, delay in zip(hits, hits[1:], [1, 2, 4, 8]):
            self.assertGreaterEqual(current["received_at"] - previous["received_at"], delay)

        async def dlq_message():
            try:
                message = await self.js.get_last_msg("CNA_DLQ", DLQ)
            except NotFoundError:
                return None
            payload = json.loads(message.data)
            return payload if payload["event_id"] == event_id else None

        entry = await wait_for(dlq_message)
        self.assertEqual(entry["subscription_id"], fail_id)
        self.assertEqual(entry["attempts"], 5)
        self.assertEqual(entry["last_http_status"], 503)


if __name__ == "__main__":
    unittest.main()
