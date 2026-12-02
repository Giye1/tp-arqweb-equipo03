from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

RETRY_DELAYS = (1, 2, 4, 8)
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1


class SubscriptionStore:
    def __init__(self, database_url):
        self.database_url = database_url

    def connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=3)

    def initialize(self):
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(20260103)")
            conn.execute(schema)

    def ready(self):
        with self.connect() as conn:
            conn.execute("SELECT 1 FROM subscriptions LIMIT 1")

    def create(self, target_url, events, ciphertext):
        subscription_id = uuid4()
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO subscriptions (id, target_url, event_types, secret_ciphertext)
                   VALUES (%s, %s, %s, %s)""",
                (subscription_id, target_url, events, ciphertext),
            )
        return subscription_id

    def list_active(self):
        with self.connect() as conn:
            return conn.execute(
                """SELECT id, target_url, event_types AS events
                   FROM subscriptions WHERE disabled_at IS NULL ORDER BY created_at, id"""
            ).fetchall()

    def disable(self, subscription_id):
        with self.connect() as conn:
            existing = conn.execute(
                """UPDATE subscriptions SET disabled_at = COALESCE(disabled_at, now())
                   WHERE id = %s RETURNING id""",
                (subscription_id,),
            ).fetchone()
            if existing is None:
                return False
            conn.execute(
                """UPDATE deliveries SET state = 'cancelled', updated_at = now()
                   WHERE subscription_id = %s AND state = 'pending'""",
                (subscription_id,),
            )
            return True

    def history(self, subscription_id):
        with self.connect() as conn:
            if not conn.execute(
                "SELECT 1 FROM subscriptions WHERE id = %s", (subscription_id,)
            ).fetchone():
                return None
            return conn.execute(
                """SELECT event_id, state, attempt_count AS attempts, last_http_status
                   FROM deliveries WHERE subscription_id = %s ORDER BY created_at DESC, id""",
                (subscription_id,),
            ).fetchall()

    def ingest(self, event_id, subject, body):
        with self.connect() as conn:
            inserted = conn.execute(
                """INSERT INTO events (id, subject, body) VALUES (%s, %s, %s)
                   ON CONFLICT (id) DO NOTHING RETURNING id""",
                (event_id, subject, body),
            ).fetchone()
            if not inserted:
                return
            conn.execute(
                """INSERT INTO deliveries (id, event_id, subscription_id)
                   SELECT gen_random_uuid(), %s, id
                   FROM subscriptions
                   WHERE disabled_at IS NULL AND event_types @> ARRAY[%s]::text[]
                   ORDER BY id FOR SHARE
                   ON CONFLICT (event_id, subscription_id) DO NOTHING""",
                (event_id, subject),
            )

    def claim(self):
        with self.connect() as conn:
            job = conn.execute(
                """SELECT d.*, s.target_url, s.secret_ciphertext, s.disabled_at, e.subject, e.body
                   FROM subscriptions s JOIN deliveries d ON d.subscription_id = s.id
                   JOIN events e ON e.id = d.event_id
                   WHERE (d.state = 'in_flight' AND d.lease_until <= clock_timestamp())
                      OR (s.disabled_at IS NULL AND d.state = 'pending'
                          AND d.next_attempt_at <= clock_timestamp()
                          AND NOT EXISTS (SELECT FROM deliveries busy
                                          WHERE busy.subscription_id = s.id
                                            AND busy.state = 'in_flight'))
                   ORDER BY d.next_attempt_at, d.id
                   LIMIT 1 FOR UPDATE OF s, d SKIP LOCKED"""
            ).fetchone()
            if job is None:
                return None
            # Recheck under a fresh snapshot after acquiring the subscription lock.
            current = conn.execute(
                """SELECT state, claim_token, lease_until <= clock_timestamp() AS expired
                   FROM deliveries WHERE id = %s FOR UPDATE""", (job["id"],)
            ).fetchone()
            if current["state"] != job["state"] or current["claim_token"] != job["claim_token"]:
                return None
            if job["state"] == "in_flight":
                if not current["expired"]:
                    return None
                self._finish_attempt(conn, job, "interrupted", None)
                if job["disabled_at"] is not None:
                    self._transition(conn, job, "cancelled", None)
                    return None
                if job["attempt_count"] == MAX_ATTEMPTS:
                    self._transition(conn, job, "failed", None)
                    self._enqueue_dlq(conn, job, "interrupted", None)
                    return None
            elif conn.execute(
                """SELECT 1 FROM deliveries
                   WHERE subscription_id = %s AND state = 'in_flight'""",
                (job["subscription_id"],),
            ).fetchone():
                return None
            job["claim_token"] = uuid4()
            job["attempt_count"] += 1
            conn.execute(
                """UPDATE deliveries SET state = 'in_flight', claim_token = %s,
                   lease_until = clock_timestamp() + interval '10 seconds',
                   attempt_count = %s, updated_at = clock_timestamp() WHERE id = %s""",
                (job["claim_token"], job["attempt_count"], job["id"]),
            )
            conn.execute(
                "INSERT INTO delivery_attempts (delivery_id, attempt_number) VALUES (%s, %s)",
                (job["id"], job["attempt_count"]),
            )
            return job

    @asynccontextmanager
    async def reserve_send(self, job):
        # The row lock keeps even a paused worker's delivery out of recovery while it can send.
        async with await psycopg.AsyncConnection.connect(
            self.database_url, row_factory=dict_row, connect_timeout=3
        ) as conn:
            cursor = await conn.execute(
                """SELECT 1 FROM deliveries d JOIN subscriptions s ON s.id = d.subscription_id
                   WHERE d.id = %s AND d.claim_token = %s AND s.disabled_at IS NULL
                     AND d.lease_until >= clock_timestamp() + interval '3 seconds'
                   FOR UPDATE OF d SKIP LOCKED""",
                (job["id"], job["claim_token"]),
            )
            yield await cursor.fetchone() is not None

    def complete(self, job, result, status, retryable):
        with self.connect() as conn:
            subscription = conn.execute(
                "SELECT disabled_at FROM subscriptions WHERE id = %s FOR UPDATE",
                (job["subscription_id"],),
            ).fetchone()
            owner = conn.execute(
                "SELECT 1 FROM deliveries WHERE id = %s AND claim_token = %s FOR UPDATE",
                (job["id"], job["claim_token"]),
            ).fetchone()
            if not owner:
                return None
            self._finish_attempt(conn, job, result, status)
            if result == "delivered":
                state = "delivered"
            elif subscription["disabled_at"] is not None or result == "cancelled":
                state = "cancelled"
            elif retryable and job["attempt_count"] < MAX_ATTEMPTS:
                state = "pending"
            else:
                state = "failed"
            delay = RETRY_DELAYS[job["attempt_count"] - 1] if state == "pending" else 0
            self._transition(conn, job, state, status, delay)
            if state == "failed" and retryable and job["attempt_count"] == MAX_ATTEMPTS:
                self._enqueue_dlq(conn, job, result, status)
            return state

    @staticmethod
    def _finish_attempt(conn, job, result, status):
        conn.execute(
            """UPDATE delivery_attempts SET finished_at = clock_timestamp(),
                 result = %s, http_status = %s WHERE delivery_id = %s AND attempt_number = %s""",
            (result, status, job["id"], job["attempt_count"]),
        )

    @staticmethod
    def _transition(conn, job, state, status, delay=0):
        conn.execute(
            """UPDATE deliveries SET state = %s, last_http_status = COALESCE(%s, last_http_status),
               lease_until = NULL, claim_token = NULL, updated_at = clock_timestamp(),
               next_attempt_at = clock_timestamp() + %s * interval '1 second' WHERE id = %s""",
            (state, status, delay, job["id"]),
        )

    @staticmethod
    def _enqueue_dlq(conn, job, result, status):
        payload = {
            "delivery_id": str(job["id"]),
            "event_id": str(job["event_id"]),
            "subscription_id": str(job["subscription_id"]),
            "attempts": job["attempt_count"],
            "last_http_status": status if status is not None else job["last_http_status"],
            "reason": result,
        }
        conn.execute(
            """INSERT INTO dlq_outbox (delivery_id, subject, payload) VALUES (%s, %s, %s)
               ON CONFLICT (delivery_id) DO NOTHING""",
            (job["id"], "dlq.notify-svc." + job["subject"], Jsonb(payload)),
        )

    async def publish_dlq(self, js):
        # A row remains pending until the broker acknowledges it. Only one publisher owns it.
        async with await psycopg.AsyncConnection.connect(
            self.database_url, row_factory=dict_row, connect_timeout=3
        ) as conn:
            cursor = await conn.execute(
                """SELECT delivery_id, subject, payload::text AS body FROM dlq_outbox
                   WHERE published_at IS NULL ORDER BY created_at, delivery_id
                   LIMIT 1 FOR UPDATE SKIP LOCKED"""
            )
            row = await cursor.fetchone()
            if not row:
                return False
            await js.publish(
                row["subject"], row["body"].encode(), stream="CNA_DLQ", timeout=2,
                headers={"Nats-Msg-Id": str(row["delivery_id"])},
            )
            await conn.execute(
                "UPDATE dlq_outbox SET published_at = clock_timestamp() WHERE delivery_id = %s",
                (row["delivery_id"],),
            )
            return True
