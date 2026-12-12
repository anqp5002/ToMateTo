# Hợp đồng API nội bộ giữa các service (Sprint A — Phụ lục C)

## Quy ước chung
- **Headers bắt buộc:** mọi endpoint nội bộ yêu cầu `x-request-id` và `x-principal` (đã ký HMAC bằng khóa dùng chung; test dùng `TEST_KEY`), **trừ** `POST /internal/auth/verify`.
- **Thiếu / sai `x-principal`:** trả `401` `{"code":"UNAUTHENTICATED"}`.
- **Timeout phía gọi:** `300 ms` (`InternalClient(..., timeout_s=0.3)`).
- **Chính sách lỗi phía gọi:**
  - Mặc định fail-closed: trả `INTEGRATION_UNAVAILABLE`.
  - Riêng `GET /internal/trending/posts`: khi timeout hoặc `503`, `content` fallback sang `feed(mode: LATEST)` theo NFR-10.
- **Quy ước file mẫu (`FakeInternalClient`):**
  `contracts/internal/<lowercase_method>_<path_no_query_slashes_to_underscores>.json`

## Danh sách 5 endpoint

| Endpoint | Bên cung cấp | Request | Response 200 | Lỗi | File mẫu |
|---|---|---|---|---|---|
| `POST /internal/auth/verify` | `identity` | `{"token":"..."}` | `{"userId":"12","jti":"...","version":3}` | `401 {"code":"UNAUTHENTICATED"}` | `contracts/internal/post_internal_auth_verify.json` |
| `GET /internal/blocks/{userId}` | `social` | — | `{"excludedUserIds":["30","41"]}` (hai chiều; đọc Redis cache `blocks:{userId}` trước) | `401` khi thiếu `x-principal` | `contracts/internal/get_internal_blocks_{userId}.json` |
| `GET /internal/posts/{id}/visible?viewer=30` | `content` | — | `{"visible":true,"authorId":"12"}` | `404` khi không có bài | `contracts/internal/get_internal_posts_{id}_visible.json` |
| `POST /internal/media/consume` | `content` | `{"uploadId":"u1","ownerId":"12","purpose":"AVATAR"}` | `{"mediaId":"m1","url":"/media/m1"}` | `422 {"code":"VALIDATION_FAILED","detailCode":"IMAGE_PURPOSE"}` | `contracts/internal/post_internal_media_consume.json` |
| `GET /internal/trending/posts?runId=&after=&first=10` | `discovery` | — | `{"runId":"5","items":[{"postId":"501","score":"12.0"}],"endCursor":"...","hasNextPage":true}` | `503` → `content` fallback `LATEST` | `contracts/internal/get_internal_trending_posts.json` |
