CREATE TABLE pending_registrations (
    email_normalized TEXT CONSTRAINT pk_pending_registrations PRIMARY KEY,
    email TEXT NOT NULL,
    display_name TEXT NOT NULL,
    username TEXT,
    password_hash TEXT NOT NULL,
    otp_hash TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    failed_attempts INTEGER NOT NULL
);
CREATE INDEX ix_pending_registrations_expires_at ON pending_registrations (expires_at);

CREATE TABLE refresh_sessions (
    token_hash TEXT CONSTRAINT pk_refresh_sessions PRIMARY KEY,
    session_id UUID NOT NULL,
    user_id BIGINT NOT NULL CONSTRAINT fk_refresh_sessions_user_id_users
        REFERENCES users(id) ON DELETE CASCADE,
    token_version INTEGER NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    access_expires_at TIMESTAMPTZ NOT NULL,
    rotated_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX ix_refresh_sessions_session_id ON refresh_sessions (session_id);
CREATE INDEX ix_refresh_sessions_user_id ON refresh_sessions (user_id);
CREATE INDEX ix_refresh_sessions_expires_at ON refresh_sessions (expires_at);
