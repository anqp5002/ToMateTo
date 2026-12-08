-- Sprint A local Identity adapter. The common service_kit migration replaces this.
CREATE SCHEMA IF NOT EXISTS identity;

CREATE TABLE IF NOT EXISTS identity.outbox (
    id UUID PRIMARY KEY,
    type TEXT NOT NULL,
    version INTEGER NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    producer TEXT NOT NULL,
    data JSONB NOT NULL
);
