CREATE TABLE IF NOT EXISTS subscriptions (
    id uuid PRIMARY KEY,
    target_url text NOT NULL,
    event_types text[] NOT NULL CHECK (cardinality(event_types) > 0),
    secret_ciphertext bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    disabled_at timestamptz
);

CREATE INDEX IF NOT EXISTS subscriptions_active_events_idx
    ON subscriptions USING gin (event_types) WHERE disabled_at IS NULL;

CREATE TABLE IF NOT EXISTS events (
    id uuid PRIMARY KEY,
    subject text NOT NULL,
    body bytea NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS deliveries (
    id uuid PRIMARY KEY,
    event_id uuid NOT NULL REFERENCES events(id),
    subscription_id uuid NOT NULL REFERENCES subscriptions(id),
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'in_flight', 'delivered', 'failed', 'cancelled')),
    attempt_count smallint NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 5),
    last_http_status smallint CHECK (last_http_status BETWEEN 100 AND 599),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    claim_token uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (event_id, subscription_id),
    CHECK ((state = 'in_flight') = (lease_until IS NOT NULL)),
    CHECK ((state = 'in_flight') = (claim_token IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS deliveries_due_idx
    ON deliveries (next_attempt_at, id) WHERE state = 'pending';
CREATE INDEX IF NOT EXISTS deliveries_lease_idx
    ON deliveries (lease_until) WHERE state = 'in_flight';
CREATE INDEX IF NOT EXISTS deliveries_subscription_history_idx
    ON deliveries (subscription_id, created_at DESC, id);

CREATE TABLE IF NOT EXISTS delivery_attempts (
    delivery_id uuid NOT NULL REFERENCES deliveries(id),
    attempt_number smallint NOT NULL CHECK (attempt_number BETWEEN 1 AND 5),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz CHECK (finished_at >= started_at),
    http_status smallint CHECK (http_status BETWEEN 100 AND 599),
    result text,
    PRIMARY KEY (delivery_id, attempt_number)
);

CREATE TABLE IF NOT EXISTS dlq_outbox (
    delivery_id uuid PRIMARY KEY REFERENCES deliveries(id),
    subject text NOT NULL CHECK (subject LIKE 'dlq.notify-svc.%'),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz
);

CREATE INDEX IF NOT EXISTS dlq_outbox_pending_idx
    ON dlq_outbox (created_at) WHERE published_at IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS deliveries_subscription_in_flight_idx
    ON deliveries (subscription_id) WHERE state = 'in_flight';
