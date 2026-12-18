# BÁO CÁO BÀN GIAO (HANDOFF) — SPRINT 2 (SPRINT B) MICROSERVICE ToMateTo

- **Nhánh Git:** `feat/microservice-sprint-b` (tách từ `feat/microservice-sprint-a` tại `b214ccc`, đã đẩy Sprint A lên `origin/feat/microservice-sprint-a`).
- **Tài liệu gốc:** `KE_HOACH_MICROSERVICE_CHI_TIET.md` (bản r3 — mục Sprint B) và `docs/bao_cao/SPRINT_A_MICROSERVICE_HANDOFF.md`.
- **Trạng thái:** Hoàn thành toàn bộ mã nguồn, migration 5 schema, 5 FastAPI app độc lập, Edge Auth & Reverse Proxy, 4 background jobs, 6 file Docker Compose, 5 subgraph Federation SDL, và xử lý `INTEGRATION_UNAVAILABLE` trên Flutter. Chưa commit/push (chờ xác nhận của User).

---

## 1. Các quyết định thiết kế đã triển khai (B1–B6)

| Mã | Quyết định & Thực thi | Chi tiết file chính |
|---|---|---|
| **B1** | **5 chuỗi Alembic độc lập theo từng schema** (`version_table_schema="<svc>"`, `search_path=<svc>,public,pg_catalog`), bỏ toàn bộ **22 FK chéo**, giữ **15 FK nội bộ**, mỗi schema có `outbox`, `processed_events` và read model cục bộ (tổng 41 bảng). Giữ nguyên chuỗi `db/migrations/versions/` trên `public` để 479 test Sprint A không gãy. | `db/migrations/{identity,content,social,notification,discovery}/**`, `db/scripts/migrate_public_to_schemas.py` (`setval` cho cả 15 bảng `BIGINT IDENTITY`), `db/scripts/backup_restore_schema.py` (CSV `COPY` theo thứ tự topo FK nội bộ) |
| **B2** | **5 FastAPI App độc lập** chạy qua `x-principal` đã ký HMAC & `x-auth-error` (`/health`, `/graphql` Strawberry Federation, `internal_api`, riêng `content` mount thêm `/media/*`), cộng **4 Background Workers** dùng `pg_try_advisory_lock` và **2 runner độc lập** (`run_relay`, `run_consumers`). `identity` (`PublicUser @key(id)`) và `social` (`Post @key(id)`) dùng **batch `DataLoader`** trong `_entities` chống N+1. | `backend/src/tomateto/service_kit/{http_principal,run_relay,run_consumers}.py`, `services/{identity,content,social,notification,discovery}/app.py`, `services/{identity,social,discovery}/federation.py`, `services/{identity,discovery}/worker.py` |
| **B3** | **Edge Auth & Reverse Proxy mỏng** (`tomateto/edge/`) đứng trước Apollo Router (`/graphql`) và `content` (`/media/*`): xóa header `x-principal`/`x-auth-error` giả mạo từ client; verify Bearer token qua Redis cache (`revoked_tokens`/`token_version` write-through từ `identity`) + fallback `POST /internal/auth/verify`; `/graphql` lỗi auth → HTTP 200 `UNAUTHENTICATED` (DOC 5.2-A §2.3), `/media/*` lỗi auth → HTTP 401 JSON (`ErrorMapper`). | `backend/src/tomateto/edge/{__init__.py,auth_cache.py,app.py}`, `services/identity/redis_auth_cache.py` |
| **B4** | **`InternalClient` cấu hình theo URL service:** `social` gọi `content:/internal/posts/{id}/visible` (`B-An3`: bài ẩn/404 → `NOT_FOUND`, 503 → `INTEGRATION_UNAVAILABLE`); `content` gọi `social:/internal/blocks/{userId}` (qua Redis `blocks:{userId}`) & `discovery:/internal/trending/posts` (lỗi/timeout fallback `LATEST`). | `services/social/app.py` (`InternalPostVisibility`), `services/content/app.py` (`InternalBlockLookup`, `InternalTrendingLookup`) |
| **B5** | **6 file Docker Compose nhẹ RAM (`mem_limit` 128m–256m, `--workers 1`)** ghép với `infra/compose/base.yml` + **5 subgraph SDL** (`identity`, `content`, `social`, `notification`, `discovery`) + contract test 30/30 FE operations có ca âm (`B-Duy2`) + benchmark p95 discovery (`B-Duy3`). | `infra/compose/{identity,content,social,notification,discovery,edge}.yml`, `infra/router/{router.yaml,supergraph.yaml,subgraphs/*}`, `backend/scripts/export_subgraph_sdl.py`, `backend/tests/contract/test_supergraph_ops.py`, `backend/tests/benchmarks/benchmark_discovery_b.py` |
| **B6** | **Flutter FE resilience (`B-Hiếu3`, `B-FE`):** widget chung `ServiceUnavailableBanner` hiển thị thông báo tiếng Việt thân thiện + nút `Thử lại` khi gặp `FailureKind.serviceUnavailable` (`INTEGRATION_UNAVAILABLE`) trên 7 màn hình (`feed`, `post_detail`, `compose`, `edit_post`, `profile`, `collection_list`, `collection_detail`) trong khi phần còn lại vẫn dùng được; **0 thay đổi trong `app/lib/core/**`**. | `app/lib/shared/widgets/service_unavailable_banner.dart`, 7 màn hình trong `app/lib/features/{content,profile,social}/`, `app/test/service_unavailable_test.dart` |

---

## 2. Kiểm tra môi trường và ghép schema

1. **Docker Desktop đang tắt trong lúc chạy Wave 1–3:**
   - Đã kiểm hợp lệ cấu hình bằng `docker compose -f infra/compose/base.yml -f infra/compose/<svc>.yml config -q` (**exit 0 cho cả 6 file và bản gộp cả 7 file**).
   - **Chưa chạy được tại chỗ:** 3 ca live PostgreSQL trong `tests/integration/platform/test_schema_isolation_b.py` (5 `alembic upgrade head` thật, `InsufficientPrivilege`, `migrate_public_to_schemas`, `backup_restore_schema`), toàn bộ integration test DB cũ + `pytest -m redis`, và `docker compose up` + đo `docker stats` (≤ 2,5 GB RAM).
2. **Ghép 5 subgraph bằng Rover (B-An4)**

   Chạy từ thư mục gốc sau khi cài các thư viện backend và Rover. Khi thay đổi schema hoặc nhận thêm PR, hãy tạo lại SDL và tệp mà Apollo Router gắn vào container trước khi khởi động Edge.

   ```powershell
   python backend/scripts/export_subgraph_sdl.py
   rover supergraph compose --config infra/router/supergraph.yaml --output infra/router/supergraph.graphql
   ```

   Rover yêu cầu phiên bản đầy đủ. Cấu hình dùng Federation `=2.9.3`. Kiểm tra trong tệp đầu ra có đủ Identity, Content, Social, Notification và Discovery. Trường `unreadNotificationCount` phải do Notification xử lý. Edge chuyển yêu cầu đến đường dẫn `/graphql` trên Router.

---

## 3. Lệnh chạy kiểm chứng đầy đủ khi bật Docker Desktop

```powershell
# 1. Bật Postgres & Redis container
docker start tomateto-s9-demo-pg tomateto-redis
docker exec tomateto-s9-demo-pg psql -U tomateto -d postgres -c "DROP DATABASE IF EXISTS tomateto_sb_test WITH (FORCE);" -c "CREATE DATABASE tomateto_sb_test;"

# 2. Chạy toàn bộ Backend + 5-schema isolation + live Redis + NFR benchmark
$Venv = "d:\Tài Liệu\Hướng dịch vụ\Final_project\.s8r2-venv\Scripts"
$env:DATABASE_URL_TEST = "postgresql+psycopg://tomateto:tomateto@127.0.0.1:55433/tomateto_sb_test"
$env:REDIS_URL = "redis://127.0.0.1:56379/0"
Set-Location X:\backend
& "$Venv\ruff.exe" check .
& "$Venv\ruff.exe" format --check .
& "$Venv\mypy.exe" .
& "$Venv\pytest.exe" -p no:cacheprovider -q -rs
& "$Venv\pytest.exe" -p no:cacheprovider -m redis -q -rs
& "$Venv\pytest.exe" -p no:cacheprovider -m nfr -s tests/benchmarks/benchmark_discovery_b.py

# 3. Kiểm độc lập 5 service
foreach ($svc in @("identity","content","social","notification","discovery")) {
    & "$Venv\python.exe" scripts/check_service.py $svc
}

# 4. Kiểm Flutter
Set-Location X:\app
Y:\bin\dart.bat format --output=none --set-exit-if-changed .
Y:\bin\flutter.bat analyze --no-pub
Y:\bin\flutter.bat test --no-pub
```

---

## 4. Backlog trực tiếp cho phiên sau (Sprint C — Kiểm thử tổng hợp & phát hành v1.0)

1. **Bật Docker Desktop & chạy chốt xác nhận live Sprint B:** chạy `test_schema_isolation_b.py` (3 ca live Postgres), full `pytest -q -rs` (0 skipped), `pytest -m redis`, `rover supergraph compose`, dựng cả cụm `docker compose -f base.yml -f ... up -d` và đo `docker stats` (≤ 2,5 GB RAM).
2. **`C-An1` — Test lỗi phân tán (`backend/tests/e2e/test_faults.py`):** tắt từng service, Redis chậm, sự kiện trùng / sai thứ tự, relay chết rồi hồi phục.
3. **`C-An2` — Tracing:** trace 1 lượt like xuyên suốt Edge Proxy → Router → Social → Outbox Relay → Redis → Notification kèm `x-request-id`.
4. **`C-Duy1` — Contract test v1/v2:** kiểm chứng consumer đọc được cả sự kiện `v1` lẫn `v2` (tương thích ngược).
5. **`C-Đức1` — Seed demo toàn cụm & diễn tập backup/restore dưới 10 phút.**
6. **`C-Hiếu1` & QA chéo vòng tròn + tag `v1.0`:** hồi quy FE qua Edge Proxy + Router, build APK v1.0 và báo cáo tổng kết.


---

## 5. Kết quả kiểm chứng thực tế cuối Sprint B (12/12/2026)

- **`ruff check .`:** `All checks passed!` (exit 0)
- **`ruff format --check .`:** `314 files already formatted` (exit 0)
- **`mypy .`:** `Success: no issues found in 314 source files` (exit 0; 0 `# type: ignore` mới, 0 `assert` trong `src/` & `db/scripts/`)
- **`python backend/scripts/check_service.py <svc>`:** **5/5 service (`identity`, `content`, `social`, `notification`, `discovery`) đều exit 0** (ruff + format + mypy + AST import boundaries + SQL ownership)
- **`pytest` (contract, service_kit, unit, Edge/Identity B, 4 Service Apps B, Schema DDL B):** **`231 passed, 0 failed, 5 skipped`** *(5 ca skip đều là live PostgreSQL do Docker Desktop hiện đang tắt — chạy lệnh ở mục 3 khi bật Docker để đạt 0 skipped)*
- **`pytest -m nfr -s tests/benchmarks/benchmark_discovery_b.py`:** **`1 passed`** (`search` p95 = 9.15 ms, `trending` p95 = 7.85 ms, `assistant` p95 = 13.41 ms)
- **`docker compose -f infra/compose/base.yml -f infra/compose/<svc>.yml config -q`:** **exit 0 cho cả 6 file và bản gộp cả 7 file**
- **Flutter (`X:\app`):** `dart format` (`57 files, 0 changed`), `flutter analyze --no-pub` (`0 issues`), `flutter test --no-pub` (**`80/80 passed`** — tăng từ 73 lên 80), `git diff --name-only -- app/lib/core/` = **0**

---

## 6. Nhật ký đồng bộ hợp đồng PR #64 (`origin/pr-64`) — Đợt cập nhật 13/12/2026

### Đã hoàn thành 5/5 mục Mức 1 (BẮT BUỘC):
1. **Đồng bộ nguyên bản `contracts/` từ `origin/pr-64`:** khôi phục đúng `contracts/README.md`, 9 sự kiện `contracts/events/*.v1.json`, 9 schema `contracts/events/schema/*.v1.schema.json`, 4 file `contracts/internal/*.json` (`get_internal_blocks_userId.json`, `get_internal_posts_id_visible.json`, `post_internal_auth_verify.json`, `post_internal_media_consume.json`); chuyển `root.v0.graphql` sang `backend/tests/contract/root.v0.graphql`; ghi đủ **3 điểm mở** vào mục `## Đang mở` của `contracts/THAC_MAC.md`.
2. **Chuẩn hóa `PostCreated` / `PostUpdated` (`services/content/events.py`):** xuất đúng `restaurantId: str | None` khớp `contracts/events/schema/PostCreated.v1.schema.json` (cập nhật `test_content_microservice_sprint_a.py`).
3. **Chuẩn hóa Redis Stream & `XADD` (`service_kit/stream.py` — THAC_MAC #2 & #3):** đổi `DEFAULT_STREAM_PREFIX = "events:"` và đổi field `XADD`/`XREADGROUP` từ `"payload"` → `"event"`.
4. **Bảo mật fail-closed `INTERNAL_PRINCIPAL_KEY` (THAC_MAC #6):** bỏ fallback `TEST_KEY` tại `services/{content,social,discovery}/internal_api.py` và `main.py`; thiếu khóa trả thẳng **HTTP `503`**.
5. **Khớp tên file mẫu `FakeInternalClient` (`service_kit/testing.py`):** hỗ trợ tên placeholder không ngoặc nhọn (`id`, `userId`, `postId`) khớp 4/4 file trong `contracts/internal/`.

### Kết quả kiểm chứng sau khi sửa Mức 1:
- `ruff check .`: **`All checks passed!`**
- `ruff format --check .`: **`314 files already formatted`**
- `mypy .`: **`Success: no issues found in 314 source files`**
- `pytest` (contract, service_kit, unit, Edge/Identity B, 4 Service Apps B, Schema DDL B): **`229 passed, 0 failed, 5 skipped`** *(5 ca skip do Docker Desktop đang tắt)*.

### Việc còn lại cho phiên tiếp theo (nếu muốn chuẩn hóa thêm Mức 2 & chốt live):
- **Mức 2 (tùy chọn chuẩn hóa 100% `THAC_MAC.md`):**
  1. Đổi PK `processed_events` sang `(event_id, consumer)` và `handle_once(session, event, handler)` tự đọc `handler.consumer_name` / `module.qualname` (THAC_MAC #1).
  2. Bổ sung đọc PEL, `XCLAIM` theo `RECLAIM_IDLE_MS` (60s), ACK+log tin hỏng vs giữ lại lỗi DB tạm thời, và biến `CONSUMER_NAME` / `MS_TEST_REDIS_PORT` (6390) / `REQUIRE_REDIS=1` (THAC_MAC #4 & #5).
- **Chốt live khi bật Docker Desktop:** chạy lại full `pytest -q -rs` (kiểm các test `internal_api` nếu cần inject `app.state.internal_principal_key = TEST_KEY`), `pytest -m redis`, `test_schema_isolation_b.py`, và `docker stats`.
