-- OpsPilot Week 1 schema (spec section 1).
-- Runs automatically on first `docker compose up` via
-- docker-entrypoint-initdb.d, and is loaded by the smoke test too.
-- Keep it idempotent: re-running it must not error.

CREATE TABLE IF NOT EXISTS stock (
    item TEXT PRIMARY KEY,
    qty  INTEGER NOT NULL CHECK (qty >= 0)
);

CREATE TABLE IF NOT EXISTS orders (
    id         SERIAL PRIMARY KEY,
    item       TEXT NOT NULL,
    qty        INTEGER NOT NULL,
    amount     NUMERIC(10, 2) NOT NULL,
    status     TEXT NOT NULL,
    request_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS payments (
    id         SERIAL PRIMARY KEY,
    amount     NUMERIC(10, 2) NOT NULL,
    status     TEXT NOT NULL,
    request_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Seed stock (only when empty, so a restart does not reset it).
INSERT INTO stock (item, qty) VALUES ('widget', 100), ('gadget', 50)
ON CONFLICT (item) DO NOTHING;
