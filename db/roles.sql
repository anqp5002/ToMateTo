-- Sprint A / Phụ lục D: tạo 5 schema và 5 role cô lập dữ liệu theo từng service.
-- Chạy trên PostgreSQL 16 (an toàn khi chạy lại nhiều lần):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/roles.sql

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_identity') THEN
        CREATE ROLE svc_identity WITH LOGIN PASSWORD 'tomateto_svc_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_content') THEN
        CREATE ROLE svc_content WITH LOGIN PASSWORD 'tomateto_svc_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_social') THEN
        CREATE ROLE svc_social WITH LOGIN PASSWORD 'tomateto_svc_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_notification') THEN
        CREATE ROLE svc_notification WITH LOGIN PASSWORD 'tomateto_svc_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_discovery') THEN
        CREATE ROLE svc_discovery WITH LOGIN PASSWORD 'tomateto_svc_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$$;

-- Content và Discovery đều tạo chỉ mục trigram khi khởi động lần đầu (#87).
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

-- Tạo 5 schema riêng cho từng service.
CREATE SCHEMA IF NOT EXISTS identity;
CREATE SCHEMA IF NOT EXISTS content;
CREATE SCHEMA IF NOT EXISTS social;
CREATE SCHEMA IF NOT EXISTS notification;
CREATE SCHEMA IF NOT EXISTS discovery;

-- Chặn tạo bảng tự do trong public, nhưng giữ quyền USAGE để dùng chung pg_trgm & unaccent.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO svc_identity, svc_content, svc_social, svc_notification, svc_discovery;

-- Thu hồi toàn bộ quyền mặc định trên 5 schema khỏi PUBLIC trước khi cấp theo từng chủ sở hữu.
REVOKE ALL ON SCHEMA identity, content, social, notification, discovery FROM PUBLIC;

-- Phân quyền tuyệt đối: mỗi svc_<service> chỉ thao tác được trên schema của mình.
REVOKE ALL ON SCHEMA identity FROM svc_content, svc_social, svc_notification, svc_discovery;
GRANT USAGE, CREATE ON SCHEMA identity TO svc_identity;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA identity TO svc_identity;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA identity TO svc_identity;
ALTER DEFAULT PRIVILEGES IN SCHEMA identity REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA identity GRANT ALL ON TABLES TO svc_identity;
ALTER DEFAULT PRIVILEGES IN SCHEMA identity GRANT ALL ON SEQUENCES TO svc_identity;

REVOKE ALL ON SCHEMA content FROM svc_identity, svc_social, svc_notification, svc_discovery;
GRANT USAGE, CREATE ON SCHEMA content TO svc_content;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA content TO svc_content;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA content TO svc_content;
ALTER DEFAULT PRIVILEGES IN SCHEMA content REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA content GRANT ALL ON TABLES TO svc_content;
ALTER DEFAULT PRIVILEGES IN SCHEMA content GRANT ALL ON SEQUENCES TO svc_content;

REVOKE ALL ON SCHEMA social FROM svc_identity, svc_content, svc_notification, svc_discovery;
GRANT USAGE, CREATE ON SCHEMA social TO svc_social;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA social TO svc_social;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA social TO svc_social;
ALTER DEFAULT PRIVILEGES IN SCHEMA social REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA social GRANT ALL ON TABLES TO svc_social;
ALTER DEFAULT PRIVILEGES IN SCHEMA social GRANT ALL ON SEQUENCES TO svc_social;

REVOKE ALL ON SCHEMA notification FROM svc_identity, svc_content, svc_social, svc_discovery;
GRANT USAGE, CREATE ON SCHEMA notification TO svc_notification;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA notification TO svc_notification;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA notification TO svc_notification;
ALTER DEFAULT PRIVILEGES IN SCHEMA notification REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA notification GRANT ALL ON TABLES TO svc_notification;
ALTER DEFAULT PRIVILEGES IN SCHEMA notification GRANT ALL ON SEQUENCES TO svc_notification;

REVOKE ALL ON SCHEMA discovery FROM svc_identity, svc_content, svc_social, svc_notification;
GRANT USAGE, CREATE ON SCHEMA discovery TO svc_discovery;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA discovery TO svc_discovery;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA discovery TO svc_discovery;
ALTER DEFAULT PRIVILEGES IN SCHEMA discovery REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA discovery GRANT ALL ON TABLES TO svc_discovery;
ALTER DEFAULT PRIVILEGES IN SCHEMA discovery GRANT ALL ON SEQUENCES TO svc_discovery;
