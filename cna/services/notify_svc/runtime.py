import asyncio
import json
import logging
from datetime import datetime, timezone
from time import monotonic
from uuid import UUID

import jsonschema
import nats
import psycopg
from nats.js.api import AckPolicy, ConsumerConfig
from prometheus_client import CollectorRegistry, Counter, Histogram
from starlette.concurrency import run_in_threadpool

from audit_svc.broker import ensure_streams
from audit_svc.events import Events

from .webhook import send

LOG = logging.getLogger("notify-svc")
LOG.setLevel(logging.INFO)
LOG.propagate = False
LOG.addHandler(logging.StreamHandler())
DURABLE = "notify-svc-pages-v1"
STREAM = "BOOKSTACK_PAGES"
BROKER_ERRORS = (nats.errors.Error, nats.js.errors.Error, TimeoutError, OSError, psycopg.Error)


class NotifyRuntime:
    def __init__(self, settings, store, cipher):
        self.settings = settings
        self.store = store
        self.cipher = cipher
        self.broker_ready = asyncio.Event()
        self.registry = CollectorRegistry()
        self.results = Counter(
            "notify_deliveries_total", "Completed webhook attempts by result", ("result",),
            registry=self.registry,
        )
        self.latency = Histogram(
            "notify_delivery_latency_seconds", "Webhook attempt latency",
            registry=self.registry,
        )

    async def run(self):
        if not self.settings.nats_url:
            return
        validator = Events(self.settings.contract_dir)
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.broker_loop(validator))
            for _ in range(self.settings.workers):
                tasks.create_task(self.delivery_loop())

    async def broker_loop(self, validator):
        # Suppress client errors that could contain configuration or connection details.
        async def ignore_broker_error(_error):
            pass

        while True:
            client = None
            try:
                client = await nats.connect(
                    self.settings.nats_url, connect_timeout=2, max_reconnect_attempts=0,
                    error_cb=ignore_broker_error, token=self.settings.nats_token,
                )
                js = client.jetstream(timeout=2)
                await ensure_streams(js)
                subscription = await js.pull_subscribe(
                    "bookstack.page.*", durable=DURABLE, stream=STREAM,
                    config=ConsumerConfig(durable_name=DURABLE, ack_policy=AckPolicy.EXPLICIT,
                                          ack_wait=30, max_ack_pending=32),
                )
                self.broker_ready.set()
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(self.consume(subscription, validator))
                    tasks.create_task(self.dlq_loop(js))
            except* BROKER_ERRORS:
                LOG.warning('{"service":"notify-svc","message":"broker_unavailable"}')
            finally:
                self.broker_ready.clear()
                if client is not None:
                    await client.close()
            await asyncio.sleep(1)

    async def consume(self, subscription, validator):
        while True:
            try:
                messages = await subscription.fetch(1, timeout=1)
            except nats.errors.TimeoutError:
                continue
            for message in messages:
                try:
                    event = validator.validate(json.loads(message.data))
                    if event["type"] != message.subject:
                        raise ValueError("subject mismatch")
                    event_id = UUID(event["event_id"])
                except (ValueError, TypeError, RecursionError, jsonschema.ValidationError):
                    await message.term()
                    LOG.warning('{"service":"notify-svc","message":"invalid_broker_message"}')
                    continue
                try:
                    await run_in_threadpool(self.store.ingest, event_id, message.subject, message.data)
                except psycopg.Error:
                    await message.nak(delay=1)
                    continue
                await message.ack_sync(timeout=2)

    async def dlq_loop(self, js):
        while True:
            if not await self.store.publish_dlq(js):
                await asyncio.sleep(0.25)

    async def delivery_loop(self):
        while True:
            try:
                job = await run_in_threadpool(self.store.claim)
                if job is None:
                    await asyncio.sleep(0.1)
                    continue
                async with self.store.reserve_send(job) as reserved:
                    if not reserved:
                        continue
                    start = monotonic()
                    outcome = await send(job, self.cipher, self.settings.allow_private_targets)
                    duration = monotonic() - start
                self.latency.observe(duration)
                self.results.labels(result=outcome.result).inc()
                LOG.info(json.dumps({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "service": "notify-svc",
                    "message": "webhook_attempt",
                    "event_id": str(job["event_id"]),
                    "subscription_id": str(job["subscription_id"]),
                    "attempt": job["attempt_count"],
                    "duration_seconds": round(duration, 6),
                    "result": outcome.result,
                    "http_status": outcome.status,
                }))
                await run_in_threadpool(
                    self.store.complete, job, outcome.result, outcome.status, outcome.retryable
                )
            except psycopg.Error:
                LOG.warning('{"service":"notify-svc","message":"delivery_storage_unavailable"}')
                await asyncio.sleep(0.5)
