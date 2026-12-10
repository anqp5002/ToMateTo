-- Standalone developer database only. For a shared database use the Sprint A Alembic revision.
CREATE TABLE IF NOT EXISTS public.outbox (
    id UUID PRIMARY KEY,
    type TEXT NOT NULL,
    version INTEGER NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    producer TEXT NOT NULL,
    data JSONB NOT NULL
);
