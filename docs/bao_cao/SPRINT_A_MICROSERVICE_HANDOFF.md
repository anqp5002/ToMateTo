# BÁO CÁO BÀN GIAO (HANDOFF) — SPRINT 1 (SPRINT A) MICROSERVICE ToMateTo

- **Nhánh Git:** `feat/microservice-sprint-a` (tách từ `feat/db-s11-content-r2` tại `23dcf58`, chứa trọn nền S8–S11).
- **Tài liệu gốc:** `KE_HOACH_MICROSERVICE_CHI_TIET.md` (bản r3).
- **Trạng thái:** Hoàn thành toàn bộ phạm vi **Sprint A** (tách 5 gói service trong cùng tiến trình, hợp đồng thành code, `service_kit`, outbox + Redis Streams relay, `roles.sql` + mẫu migration `_mau` + revision `0002`, Federation SDL, xóa sạch 137 shim cũ). Chưa commit/push (chờ xác nhận của User).

---

## 1. Các quyết định kiến trúc đã chốt (D1–D10 & §V.2)

| Mã | Quyết định | Lý do & ghi chú cho Sprint B |
|---|---|---|
| **D1** | `users` thuộc **`identity`**; `user_devices` (cùng `device_repository`, `user_device`) thuộc **`notification`**. Mô hình biên: **Edge Auth & Reverse Proxy mỏng + Apollo Router (bản miễn phí)** cho `/graphql` và `/media/*`. | Giữ nguyên DDL 6.4-B; tránh license Enterprise Coprocessor của Apollo Router. Edge Proxy triển khai ở Sprint B (`B-Hiếu2`). |
| **D2** | Sprint A chạy **1 tiến trình (`main.py`) + 1 schema `public`**. | Tách container và schema riêng cho từng service thực hiện ở Sprint B; `db/roles.sql` và `db/migrations/_mau/` đã kiểm chứng sẵn trên DB rỗng. |
| **D3** | Di chuyển code bằng `git mv` vào `backend/src/tomateto/services/<x>/` và **đã xóa sạch 137 shim cũ** ở Wave 3. | Không còn `tomateto._stubs`, `shared/`, `business/`, `domain/`, `integration/`, `contract/` ở đường dẫn cũ; chỉ 1 `Base.metadata` duy nhất. |
| **D4** | Ghép GraphQL qua `tomateto/services/registry.py` (`PARTS = (identity, content, social, notification, discovery)`). | Đặt trong `registry.py` thay vì `main.py` để tránh import vòng `main → schema`. `presentation/graphql/schema.py` đọc trực tiếp từ `PARTS`. |
| **D5** | **Composition root** (`bootstrap/adapters/`, `bootstrap/graphql_runtime.py`, `bootstrap/search_post_cards.py`, `main.py`) là nơi **duy nhất** được import chéo service. | Các service chỉ khai báo `Protocol`; adapter in-process batch theo trang (không N+1) sẽ được thay bằng `InternalClient` / Federation ở Sprint B. |
| **D6** | `backend/src/tomateto/service_kit/` triển khai đầy đủ Phụ lục A (`events`, `principal`, `internal_client`, `errors`, `testing`, `stream`, `relay`, `consumer_runner`, `clock`, `db`, `pagination`, `transaction`, `job_lock`, `policy`, `domain_base`, `graphql_context`, `common_types`). | Giữ nguyên 2 cây lỗi & `ErrorMapper` (`extensions.code`, `detailCode` 7.2-A). |
| **D7** | Outbox Sprint A: `public.outbox(id, type, version, producer, occurred_at, data, published_at)` và `public.processed_events(consumer, event_id, processed_at)` với khóa chính `(consumer, event_id)`. | Cột `consumer` cho phép nhiều service chạy chung DB ở Sprint A mà không đụng nhau; Sprint B tách về từng schema riêng. |
| **D8** | Revision Alembic `0002_sprint_a_outbox_readmodels.py` (`0002_sprint_a`) tạo 8 bảng mới (`outbox`, `processed_events`, `profile_media_grants`, `author_posts`, `rm_dishes`, `rm_restaurants`, `search_documents`, `rm_engagement_events`) kèm backfill `INSERT ... SELECT` và `downgrade()` sạch. | `0001_initial_schema.sql` giữ nguyên SHA-256 tuyệt đối. Test chạm bảng mới dùng `db.testing` (Alembic); `tests/support/ddl.py` không bị sửa. |
| **D9** | Kiểm ranh giới import và quyền sở hữu SQL bằng test AST (`tests/contract/test_import_boundaries.py`, `test_sql_ownership.py`) kèm ca âm chứng minh CI chặn được vi phạm. | Không cần thêm dependency nặng ngoài `redis==5.2.1` và `jsonschema==4.23.0`. |
| **D10** | Đủ **10 mẫu sự kiện v1** (`UserRegistered`, `UserProfileUpdated`, `UserDeactivated`, `PostCreated`, `PostUpdated`, `PostDeleted`, `PostLiked`, `PostSaved`, `UserFollowed`, `UserBlocked`) khớp JSON schema. | Producer gắn trực tiếp vào các đường ghi đang có (`createPost`, `updatePost`, `deletePost`, `setLike`, `savePost`); các sự kiện chưa có mutation GraphQL đã có sẵn builder & test outbox. |

---

## 2. Bản đồ cấu trúc mới & file đã hoàn thành

### 2.1 Hợp đồng & Hạ tầng
- `contracts/schema/root.v0.graphql`: SDL chuẩn chụp từ `23dcf58` (12 Query, 11 Mutation).
- `contracts/events/`: `envelope.schema.json` + 10 cặp `<Type>.v1.json` & `<Type>.v1.schema.json`.
- `contracts/internal_api.md` + 5 mẫu JSON trong `contracts/internal/`: `post_internal_auth_verify.json`, `get_internal_blocks_{userId}.json`, `get_internal_posts_{id}_visible.json`, `post_internal_media_consume.json`, `get_internal_trending_posts.json`.
- `contracts/subgraphs.md`, `contracts/THAC_MAC.md`.
- `db/roles.sql`: tạo 5 schema + 5 role `svc_*`, `REVOKE CREATE ON SCHEMA public FROM PUBLIC`, cấp `USAGE ON SCHEMA public` (đã test `InsufficientPrivilege` khi `svc_social` đọc bảng schema `content`).
- `db/migrations/_mau/`: mẫu Alembic đặt `version_table_schema` và `search_path=<service>,public,pg_catalog`.
- `db/migrations/versions/0002_sprint_a_outbox_readmodels.py` + `backend/src/tomateto/dataaccess/schema.py`.
- `infra/compose/base.yml` (`postgres:16` + `redis:7-alpine`).
- `infra/router/`: `router.yaml`, `supergraph.yaml`, `subgraphs/{content,social}.yaml`, `subgraphs/{content,social}.graphql`.
- `CODEOWNERS`, `Makefile` (`check-<svc>`), `backend/scripts/check_service.py`, `backend/scripts/export_subgraph_sdl.py`, `.github/workflows/ci.yml`.

### 2.2 Bản đồ chuyển đổi 5 Service (`backend/src/tomateto/`)

| Đường dẫn cũ (đã xóa shim) | Đường dẫn mới | Thành phần mới bổ sung ở Sprint A |
|---|---|---|
| `_stubs/*`, `shared/*`, `business/policy/*`, `domain/{base,value}/*`, `presentation/{errors,graphql/{errors,context,common_types}}.py` | `service_kit/*` | `events.py`, `principal.py`, `internal_client.py`, `testing.py`, `stream.py`, `relay.py`, `consumer_runner.py` |
| `business/identity/*`, `dataaccess/identity/{account,session,password_reset}_repository.py`, `domain/identity/{user,revoked_token,password_reset}.py` | `services/identity/{business,dataaccess,domain}/` | `internal_api.py` (`POST /internal/auth/verify`), `events.py` (`IdentityEvents`), `graphql_parts.py` (`[]`) |
| `business/content/*`, `dataaccess/content/**`, `domain/content/*`, `presentation/{content_graphql,rest/media}.py`, `integration/media_storage.py`, `bootstrap/{content_app,run_content,run_cleanup,cleanup_registration}.py` | `services/content/{business,dataaccess,domain,presentation,integration,bootstrap}/` | Cắt JOIN chéo bằng `AuthorLookup`/`ViewerStateLookup`/`BlockLookup`/`TrendingLookup` (fallback `LATEST`), `events.py`, `consumers/profile_media_grants.py`, `internal_api.py` (`/visible`, `/media/consume`), `federation.py` |
| `business/social/*`, `business/post/*`, `dataaccess/social/{block,collection,follow,like,report}_repository.py`, `domain/social/*`, `presentation/graphql/social/*` | `services/social/{business,dataaccess,domain,presentation/graphql}/` | `setLike`/`savePost` phát `PostLiked`/`PostSaved` (bỏ ghi notification trực tiếp), `author_posts` + consumer, `internal_api.py` (`GET /internal/blocks/{userId}` + `BlockCache`), `federation.py` |
| `dataaccess/social/notification_repository.py`, `domain/social/notification.py`, `dataaccess/identity/device_repository.py`, `domain/identity/user_device.py` | `services/notification/{dataaccess,domain}/` | `consumers/post_liked.py` (`handle_post_liked` idempotent qua `handle_once`), `graphql_parts.py` (`[]`) |
| `business/{discovery,assistant}/*`, `dataaccess/{discovery,assistant}/*`, `domain/{discovery,assistant}/*`, `presentation/graphql/{discovery,assistant}/*`, `integration/ai_adapter.py`, `contract/*` | `services/discovery/{business,dataaccess,domain,presentation/graphql,integration}/` | `read_model_repo.py` (`search_documents`, `rm_*`), `consumers/handlers.py` (7 event idempotent), `internal_api.py` (`GET /internal/trending/posts`) |
| Wiring cũ trong `graphql_runtime.py` & `main.py` | `bootstrap/adapters/{content_adapters,social_adapters}.py`, `bootstrap/graphql_runtime.py`, `main.py` | Adapter batch in-process không N+1, mount 4 `internal_api` router |

---

## 3. Các mục N/A hoặc blocked-env ở Sprint A (chủ động ghi rõ)

1. **GraphQL cho `identity` & `notification`, `A-Hiếu3`, `setFollow`, `reportPost`, `nearbyRestaurants`:** Root schema hiện có đúng 12 Query và 11 Mutation; chưa có các operation này trên codebase hiện tại → Sprint A chỉ tách phần đang có, `identity`/`notification` giữ `graphql_parts` rỗng (`[]`).
2. **FE `A-An5` (MH-14 notifications) & `A-Duy5` (ghi chú tìm kiếm):** Chưa có màn hình MH-14 và màn discovery trong `app/lib/` → **0 file trong `app/**` bị thay đổi**, giữ nguyên 73/73 Flutter tests + 18/18 FE operations hợp lệ với root SDL.
3. **`rover supergraph compose` (AC 9):** `blocked-env: rover CLI chưa cài trên máy`. Hai subgraph SDL (`infra/router/subgraphs/content.graphql`, `social.graphql`) đã được xuất thành công và kiểm chứng tự động qua `tests/contract/test_federation_sdl.py`.
4. **Dấu vết `_stubs`:** `tomateto._stubs` đã bị xóa sạch hoàn toàn (`0` kết quả); chỉ còn tên file `worker/_job_stubs.py` (hạ tầng worker có sẵn của Lead, không thuộc `tomateto._stubs`).

---

## 4. Lệnh kiểm chứng chuẩn cho phiên sau

Môi trường cục bộ:
- PostgreSQL 16 Docker: `tomateto-s9-demo-pg` trên `127.0.0.1:55433` (`tomateto:tomateto`)
- Redis 7 Docker: `tomateto-redis` trên `127.0.0.1:56379`
- Python venv: `d:\Tài Liệu\Hướng dịch vụ\Final_project\.s8r2-venv\Scripts\`
- Flutter SDK: `Y:\bin\flutter.bat` (subst từ `d:\Tài Liệu\Hướng dịch vụ\Final_project\.tooling\flutter`)

```powershell
# Từ X:\backend
$Venv = "d:\Tài Liệu\Hướng dịch vụ\Final_project\.s8r2-venv\Scripts"
$env:DATABASE_URL_TEST = "postgresql+psycopg://tomateto:tomateto@127.0.0.1:55433/tomateto_final_test"
$env:REDIS_URL = "redis://127.0.0.1:56379/0"

& "$Venv\ruff.exe" check .
& "$Venv\ruff.exe" format --check .
& "$Venv\mypy.exe" .
& "$Venv\pytest.exe" -p no:cacheprovider -q -rs
& "$Venv\pytest.exe" -p no:cacheprovider -m redis -q -rs

# Kiểm độc lập từng service (cả 5 đều exit 0)
foreach ($svc in @("identity","content","social","notification","discovery")) {
    & "$Venv\python.exe" scripts/check_service.py $svc
}

# Flutter (từ X:\app)
Y:\bin\dart.bat format --output=none --set-exit-if-changed .
Y:\bin\flutter.bat analyze --no-pub
Y:\bin\flutter.bat test --no-pub
```

---

## 5. Backlog trực tiếp cho phiên sau (Sprint B)

1. **Migration tách 5 schema riêng** (`db/migrations/{identity,content,social,notification,discovery}/`) theo mẫu `db/migrations/_mau/`, bỏ toàn bộ 22 khóa ngoại chéo theo bảng I.3.
2. **Script chuyển dữ liệu `public` → 5 schema (`B-Đức2`)** kèm `setval(pg_get_serial_sequence(...))` cho mọi bảng `BIGINT IDENTITY` và backup/restore từng schema (`B-Đức3`).
3. **Đóng gói 5 container độc lập (`infra/compose/<service>.yml`) + worker riêng** cho 4 background jobs (`purgeExpiredResetRequests`, `purgeExpiredRevocations`, `cleanupOrphanMedia`, `refreshTrendingSnapshot`) và tiến trình `OutboxRelay` / `ConsumerRunner`.
4. **Thay `bootstrap/adapters/` in-process** bằng `InternalClient` HTTP thực tế + Apollo Router Federation (cài `rover` để chạy `rover supergraph compose` ghép đủ 5 subgraph và bỏ dần `main.py` core).
5. **Edge Auth & Reverse Proxy (`B-Hiếu2`)** đứng trước Apollo Router và `content:/media/*` (xác thực Bearer token qua Redis cache `revoked_tokens`/`token_version` + fallback `POST /internal/auth/verify`, ký `x-principal`, trả HTTP 200 `UNAUTHENTICATED` cho `/graphql` và HTTP 401 cho `/media/*`).
6. **Bổ sung xử lý `INTEGRATION_UNAVAILABLE` ở FE (`B-Hiếu3`, `B-FE`)** và đo `docker stats` (RAM cả cụm ≤ 2,5 GB).


---

## 6. Kết quả kiểm chứng thực tế cuối Sprint A (08/12/2026)

- **`ruff check .`:** `All checks passed!` (exit 0)
- **`ruff format --check .`:** `293 files already formatted` (exit 0)
- **`mypy .`:** `Success: no issues found in 293 source files` (exit 0)
- **`pytest -p no:cacheprovider -q -rs`:** **`479 passed, 0 failed, 0 skipped`** (`3 deselected` = 1 `nfr` + 2 `redis`; tăng **+100 test** từ baseline 379)
- **`pytest -p no:cacheprovider -m redis -q -rs`:** **`2 passed in 1.43s`** (`test_relay_redis.py` + `test_like_flow_redis.py` trên Redis Docker `127.0.0.1:56379`)
- **`python backend/scripts/check_service.py <svc>`:** **5/5 service (`identity`, `content`, `social`, `notification`, `discovery`) đều exit 0** (ruff + format + mypy + AST import boundary + SQL ownership)
- **Flutter (`X:\app`):** `dart format` (`55 files, 0 changed`), `flutter analyze --no-pub` (0 issues), `flutter test --no-pub` (**`73/73 passed`**), `git diff --name-only -- app/` = **0 file**
- **Contract / Schema:** root SDL khớp 2 chiều với `contracts/schema/root.v0.graphql` (12 Q, 11 M); 18/18 FE operations hợp lệ; 10/10 mẫu event khớp JSON schema; `0001_initial_schema.sql` giữ nguyên SHA-256; `db/roles.sql` & `_mau` xác minh phân quyền đúng trên PostgreSQL 16.
