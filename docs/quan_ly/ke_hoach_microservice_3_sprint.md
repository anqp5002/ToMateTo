# Kế hoạch chi tiết: chuyển ToMateTo sang microservice trong 3 sprint (A, B, C)

Tài liệu gồm 5 phần:
- **Phần I:** kiến trúc đích.
- **Phần II:** luật chia việc để 4 người không xung đột.
- **Phần III:** tận dụng giao diện (FE) đã có.
- **Phần IV:** task từng sprint, từng người, kèm điều kiện "đạt".
- **Phần V:** rủi ro và câu hỏi phải chốt.

Số liệu nền lấy từ code và tài liệu hiện có:
- DDL 6.4-B có **25 bảng** và **37 khoá ngoại**. Trong đó **21 khoá ngoại nối giữa hai service** (phải bỏ), còn **16 khoá ngoại nằm trong cùng service** (giữ).
- Schema GraphQL gốc hiện có `QUERY_PARTS` / `MUTATION_PARTS`. App Flutter có 18 operation (đều hợp lệ với schema gốc).

---

## Phần I. Kiến trúc đích

### I.1 Sơ đồ

```
                 App Flutter (MH-xx, giữ nguyên operation GraphQL)
                                   │  POST /graphql  (một endpoint, như cũ)
                                   ▼
                 ┌──────────────────────────────────────────┐
                 │  API Gateway: Apollo Router (federation) │  xác minh token, gắn x-principal có ký
                 └──┬──────────┬──────────┬─────────┬───────┬┘
                    │          │          │         │       │   (HTTP nội bộ, subgraph)
              identity     content     social   notification discovery
              (Hiếu)       (Đức)       (An)      (An)        (Duy)
                │            │           │         │           │
           schema identity schema content schema social schema notification schema discovery
                └────────────┴───── một container PostgreSQL (mỗi service 1 schema + 1 role) ─┘
                    │            │           │         ▲           ▲
                    └── outbox ──┴── outbox ─┴─► Redis Streams ────┘ (sự kiện)
```

### I.2 Năm service và bảng sở hữu

| Service | Chủ | Bảng (schema riêng) | Subgraph GraphQL (giữ đúng tên trường 5.2-A) |
|---|---|---|---|
| **identity** | Hiếu | `users`, `password_resets`, `revoked_tokens`, `user_devices` | `register`, `login`, `logout`, `viewer`, `updateProfile`, `setProfileVisibility`, `registerDevice`, `unregisterDevice`; entity `PublicUser @key(id)` |
| **content** | Đức | `posts`, `post_images`, `post_tags`, `tags`, `dishes`, `restaurants`, `media_assets`, `media_cleanup_jobs` | `feed`, `post`, `createPost`…; entity `Post @key(id)`; REST `/media/*` |
| **social** | An | `likes`, `follows`, `collections`, `collection_items`, `reports`, `user_blocks` | `setLike`, `savePost`, `removeSavedPost`, collection, `setFollow`, `reportPost`, `profile`, `profilePosts`; **mở rộng** `Post` thêm `likeCount`, `isLikedByViewer`, `isSavedByViewer` (đúng tên trong SDL gốc) |
| **notification** | An | `notifications` | `notifications`, `markNotificationRead`, `markAllNotificationsRead` |
| **discovery** | Duy | `chat_sessions`, `chat_messages`, `trending_runs`, `trending_post_snapshots`, `trending_dish_snapshots`, `trending_tag_snapshots`, mới thêm `search_documents` (read model) | `search`, `trending`, `assistantSessions`, `assistantHistory`, `askAssistant`, `retryAssistant` |

Mỗi service còn có thêm hai bảng hạ tầng trong schema của mình: `outbox` (sự kiện chờ gửi) và `processed_events` (sự kiện đã xử lý, dùng để chống xử lý trùng).

**Quyết định cần chốt:** `users` thuộc `identity`, nghĩa là sửa hồ sơ thuộc Hiếu. Lý do: không phải đổi DDL 6.4-B. Social và Discovery giữ bản sao `display_name`, `avatar_url`, `public_profile_fields`, cập nhật bằng sự kiện `UserProfileUpdated`.

### I.3 Khoá ngoại phải bỏ (21) và cách thay

| Nhóm | Khoá ngoại bị bỏ | Thay bằng |
|---|---|---|
| Trỏ `users` từ service khác (12) | `media_assets.owner_id`, `posts.user_id`, `likes.user_id`, `follows.follower_id`, `follows.followee_id`, `collections.user_id`, `reports.reporter_id`, `notifications.user_id`, `notifications.actor_id`, `chat_sessions.user_id`, `user_blocks.blocker_id`, `user_blocks.blocked_id` | Cột vẫn giữ (chỉ bỏ ràng buộc). Id người dùng lấy từ `x-principal` do gateway xác minh. Khi xoá tài khoản: sự kiện `UserDeactivated`, service nào cũng tự dọn hoặc ẩn dữ liệu của người đó |
| Trỏ `posts` từ service khác (5) | `likes.post_id`, `collection_items.post_id`, `reports.post_id`, `notifications.post_id`, `trending_post_snapshots.post_id` | Sự kiện `PostDeleted`. Social xoá like và mục trong bộ sưu tập; `reports.post_id = NULL` (giữ `original_post_id` và snapshot, đúng tinh thần `SET NULL` cũ); notification đặt `post_id = NULL`; discovery bỏ bài khỏi read model |
| `users` → `media_assets` (2) | `users.avatar_media_id`, `users.cover_media_id` | Identity gọi API nội bộ của content `POST /internal/media/consume` (kiểm chủ ảnh và purpose AVATAR/COVER). Content trả URL; identity lưu `avatar_media_id` cùng URL để đọc nhanh |
| Trending trỏ danh mục (2) | `trending_dish_snapshots.dish_id`, `trending_tag_snapshots.tag_id` | Discovery giữ bản sao tên món và tên tag (nuôi bằng `PostCreated` hoặc `PostUpdated`) |

### I.4 Danh sách sự kiện (hợp đồng, phiên bản `v1`)

Mọi sự kiện có chung phần vỏ (envelope):

```
{ "id": uuid, "type": "...", "version": 1, "occurredAt": iso, "producer": "<service>", "data": {...} }
```

| Sự kiện | Phát bởi | `data` | Ai nghe |
|---|---|---|---|
| `UserRegistered` | identity | `userId`, `displayName` | social (tạo bộ "Đã lưu"), discovery |
| `UserProfileUpdated` | identity | `userId`, `displayName`, `avatarUrl`, `publicProfileFields` | social, discovery, notification |
| `UserDeactivated` | identity | `userId` | mọi service |
| `PostCreated` / `PostUpdated` | content | `postId`, `authorId`, `dishName`, `caption`, `tags`, `restaurantId`, `firstImageUrl`, `isHidden`, `createdAt` | discovery, social |
| `PostDeleted` | content | `postId` | social, notification, discovery |
| `PostLiked` | social | `postId`, `likerId`, `authorId`, `liked` | notification, discovery (trending) |
| `UserFollowed` | social | `followerId`, `followeeId`, `followed` | notification |
| `UserBlocked` | social | `blockerId`, `blockedId`, `blocked` | discovery, content (lọc feed) |

**Luật sự kiện:**
- Ghi vào `outbox` **cùng transaction** với thay đổi dữ liệu. Relay đọc outbox rồi đẩy lên Redis Streams, mỗi loại sự kiện một stream.
- Consumer phải **idempotent**: gặp `event.id` đã có trong `processed_events` thì bỏ qua.
- Đổi cấu trúc `data` thì tăng `version`. Trong một sprint, consumer phải đọc được cả hai phiên bản.

### I.5 Gọi nội bộ (đồng bộ) và luật

Chỉ có 3 lời gọi đồng bộ được phép. Còn lại đi qua sự kiện hoặc qua federation của gateway.

| Gọi | Từ → tới | Vì sao phải đồng bộ |
|---|---|---|
| `POST /internal/media/consume` | identity → content | gắn ảnh đại diện phải biết ngay ảnh có hợp lệ không |
| `GET /internal/blocks/{userId}` | content, discovery → social | lọc chặn hai chiều ngay khi đọc. Có cache theo request, timeout 300 ms; lỗi thì trả `INTEGRATION_UNAVAILABLE` |
| `GET /internal/posts/{id}/visible?viewer=` | social → content | `setLike` hay `reportPost` cần biết bài có xem được không |

**Luật:**
- Mọi lời gọi có timeout và gắn header `x-request-id` cùng `x-principal`.
- Không service nào đọc thẳng bảng của service khác. Luật này được ép ở tầng CSDL: mỗi service một role, chỉ có quyền trên schema của mình.

### I.6 Gateway và federation

- **Router:** Apollo Router, container nhỏ khoảng 50 MB RAM. Đọc `supergraph.graphql`, ghép bằng `rover supergraph compose` từ SDL của 5 subgraph.
- **Subgraph:** Strawberry federation (`strawberry.federation.Schema`). Hai entity dùng chung:
  - `Post @key(fields: "id")`: content sở hữu. Social và discovery chỉ thêm trường hoặc tham chiếu.
  - `PublicUser @key(fields: "id")`: identity sở hữu. Trường nào hiện ra do allowlist `public_profile_fields` quyết định ngay tại identity.
- **Xác thực:** router gọi identity xác minh Bearer token (coprocessor hoặc plugin rhai). Router gắn `x-principal` (JSON đã ký HMAC bằng khoá nội bộ). Subgraph xác minh chữ ký bằng `service-kit`.
- **Lỗi:** mỗi subgraph vẫn dùng `ErrorMapper` chung, đặt trong `service-kit`. `extensions.code` và `detailCode` giữ đúng 7.2-A.

---

## Phần II. Luật để 4 người làm song song, không chờ nhau

### II.1 Những chỗ dễ phải chờ nhau và cách bỏ

| Chỗ dễ phải chờ | Cách bỏ |
|---|---|
| Mọi việc chờ buổi họp A0 chốt hợp đồng | Hợp đồng **đã viết sẵn trong file này**: Phần I cộng Phụ lục A, B, C. Buổi họp sáng ngày 1 chỉ để **soát và ký**, không thiết kế từ đầu. Chiều ngày 1 mọi người bắt đầu code |
| Mọi người chờ `service_kit` của Duy | Chữ ký hàm nằm ở Phụ lục A. **Trưa ngày 1** Duy đẩy bản khung (đúng chữ ký, có `InMemoryBus` và outbox ghi bảng). Trước đó ai cũng code theo chữ ký được. Bản đầy đủ (Redis, retry) Duy làm tiếp mà **không đổi chữ ký** |
| Notification và Discovery chờ Đức tách CSDL | **Ai tách bảng người nấy:** mỗi chủ service tự viết migration cho schema của mình trong `db/migrations/<service>/` theo mẫu ở Phụ lục D. Đức chỉ viết mẫu (ngày 1) và review |
| Consumer chờ producer phát sự kiện thật | Mẫu JSON của mọi sự kiện có sẵn ở Phụ lục B (`contracts/events/*.json`). Consumer test bằng `InMemoryBus` với file mẫu. Producer test bằng cách kiểm dòng `outbox` |
| Service gọi API nội bộ chờ bên cung cấp viết xong | Request/response mẫu ở Phụ lục C. Bên gọi dùng `FakeInternalClient` trả JSON mẫu |
| Subgraph chờ gateway và identity để có danh tính | Mỗi subgraph tự chạy một mình, nhận header `x-principal` ký bằng `TEST_KEY` (`service_kit.principal.sign_for_test(user_id)`). Không cần router, không cần identity |
| Mọi người chờ compose chung | `infra/compose/base.yml` (postgres, redis) An đẩy **ngày 1**. Mỗi người tự viết `infra/compose/<service>.yml` của mình và chạy `docker compose -f base.yml -f <service>.yml up` |

### II.2 Cấu trúc thư mục và chủ sở hữu

```
contracts/                      ← An (events/*.json, internal_api.md, subgraphs.md); sửa phải báo cả nhóm
backend/src/tomateto/
  service_kit/                  ← Duy
  services/identity/            ← Hiếu    {app.py, graphql_parts.py, business/, dataaccess/, consumers/, internal_api.py}
  services/content/             ← Đức
  services/social/              ← An
  services/notification/        ← An
  services/discovery/           ← Duy
  main.py                       ← An (core tạm: ghép graphql_parts của các service còn trong tiến trình)
db/migrations/<service>/        ← chủ service; db/migrations/_mau/ và db/roles.sql ← Đức
infra/compose/base.yml          ← An;   infra/compose/<service>.yml ← chủ service
infra/router/subgraphs/<service>.yaml ← chủ service;   infra/router/router.yaml ← An
tests/<service>/                ← chủ service;  tests/contract/ ← Duy;  tests/e2e/ ← An
app/lib/features/<feature>/     ← chủ màn (III.3);  app/lib/core/ ← Hiếu
```

**Chống đụng file chung:**
- `main.py` dùng **danh sách cố định có sẵn từ ngày 1**: `PARTS = [identity, content, social, notification, discovery]`, mỗi mục import `services.<x>.graphql_parts`. Mỗi người chỉ sửa `graphql_parts.py` của mình, không ai phải sửa `main.py`. Khi một service tách ra container, An bỏ đúng một dòng ở mốc ghép.
- Compose dùng `include` / nhiều file `-f`. Mỗi service một file, nên không ai sửa chung một file compose.
- Router: mỗi subgraph một file khai báo. `router.yaml` chỉ đọc cả thư mục.
- `pyproject.toml`: ai cần thư viện mới thì mở **PR chỉ thêm đúng một dòng** dependency. Xung đột, nếu có, chỉ là một dòng.
- `CODEOWNERS` ghi đúng bảng trên. PR sửa file của người khác cần chủ file duyệt.

### II.3 Hai mốc ghép mỗi sprint (chỉ lúc này mới làm cùng nhau)

| Mốc | Khi | Ai | Làm gì |
|---|---|---|---|
| **Ghép giữa sprint** | ngày 5, một buổi | An chủ trì, mọi người có mặt | Chạy cả cụm bằng sự kiện **thật** qua Redis. Sửa chỗ lệch hợp đồng: sửa ở phía **làm sai hợp đồng**, không sửa hợp đồng |
| **Ghép cuối sprint** | ngày 9 | An chủ trì | Chép bản thật đè bản giả, chạy e2e qua router, ghi kết quả |

Ngoài hai mốc này, **không ai chờ ai**. Gặp chỗ hợp đồng thiếu thì làm theo cách an toàn nhất, ghi vào `contracts/THAC_MAC.md`, rồi làm tiếp. Mốc ghép sẽ chốt.

### II.4 Mỗi người tự kiểm được một mình

Mỗi service có lệnh `make check-<service>`, chạy **không cần service khác**:
```
ruff + mypy (trên services/<x>) + pytest tests/<x> (dùng InMemoryBus, FakeInternalClient, TEST_KEY)
+ import-linter (services.<x> không import services.<y>)
+ docker compose -f infra/compose/base.yml -f infra/compose/<x>.yml up -d && curl subgraph /graphql với x-principal test
```
"Đạt" của từng task dưới đây đều đo bằng lệnh này, trừ các mốc ghép.

---

## Phần III. Tận dụng giao diện đã có

### III.1 Nguyên tắc: FE không biết đã tách

- App vẫn gọi **một** `POST /graphql`, cùng tên trường, cùng type. Router ghép supergraph sao cho SDL **trùng** với SDL gốc.
- Điều kiện "FE không phải sửa": chạy kiểm 18 operation hiện có của `app/lib` với `supergraph.graphql`, kết quả **18/18 hợp lệ** (bài kiểm hợp đồng của Duy).
- `GraphQLTransport`, `SessionStore`, router, các màn MH-xx giữ nguyên. Chỉ đổi `API_BASE_URL` sang cổng router.

### III.2 Chỗ FE phải sửa (ít, có chủ, không chờ backend)

| Chỗ | Sửa gì | Chủ | Làm lúc nào |
|---|---|---|---|
| Thông báo đến trễ vài giây | MH-14 kéo để làm mới; badge hỏi lại sau like hoặc follow | An | Sprint A, test bằng mock transport (không cần BE) |
| Tìm kiếm trễ sau khi đăng bài | ghi chú "bài mới có thể mất vài giây để xuất hiện" | Duy | Sprint A |
| Một service tắt thì trả `INTEGRATION_UNAVAILABLE` | mỗi màn hiện chuỗi chung, phần còn lại vẫn dùng được | mỗi chủ màn | Sprint B, test bằng mock trả lỗi |
| Ảnh đại diện | không đổi operation | Hiếu | — |

### III.3 Chủ thư mục FE

| Thư mục | Chủ |
|---|---|
| `features/auth`, `core/` | Hiếu |
| `features/content`, `features/compose`, `features/feed` | Đức |
| `features/social`, `features/profile`, `features/notifications` | An |
| `features/discovery` | Duy |

---

## Phần IV. Task từng sprint, theo từng người

Mỗi người đi **một làn riêng** suốt 3 sprint. Cột **"Dùng bản giả"** cho biết thứ lấy từ người khác đã có bản thay thế, nên không phải chờ. **"Đạt khi"** đo bằng `make check-<service>` hoặc lệnh ghi trong ô.

### Sprint A: tách gói trong cùng app, hợp đồng thành code, mọi service tự chạy test một mình

**Ngày 1 (chung):**
- **Sáng:** soát và ký hợp đồng (Phần I, Phụ lục A–D).
- **Trưa, mỗi người đẩy phần "ngày 1" của mình:**
  - An: `contracts/`, `base.yml`, `main.py` với `PARTS`, `CODEOWNERS`;
  - Duy: khung `service_kit`;
  - Đức: mẫu migration và `roles.sql`;
  - Hiếu: merge PR đăng ký/đăng nhập S9.
- **Chiều:** mọi người chạy làn riêng.

| Người | # | Việc | Dùng bản giả | Đạt khi |
|---|---|---|---|---|
| **An** | A-An1 | Ngày 1: `contracts/events/*.json` (Phụ lục B), `contracts/internal_api.md` (Phụ lục C), `infra/compose/base.yml`, `main.py` với `PARTS`, `CODEOWNERS` | — | file có trên main trước 12h ngày 1 |
| | A-An2 | Dời Social và Notification sang `services/social`, `services/notification`. `BlockFilter` công bố thành `GET /internal/blocks/{userId}` (Phụ lục C) | `InMemoryBus` | `make check-social`, `make check-notification` xanh |
| | A-An3 | Relay outbox → Redis Streams; consumer runner đọc Redis, gọi handler của `service_kit` | outbox ghi bằng khung `service_kit` | thêm 3 dòng outbox thì nhận đúng 3 sự kiện, chạy lại vẫn 3 |
| | A-An4 | Khung Apollo Router, `router.yaml` đọc `subgraphs/*.yaml`; OpenTelemetry truyền `x-request-id` | 2 subgraph tạm (social, notification) | router trả SDL ghép |
| | A-An5 | FE MH-14: làm mới, badge (III.2) | mock transport | `flutter test` xanh |
| **Duy** | A-Duy1 | Ngày 1 trưa: khung `service_kit` đúng Phụ lục A (`publish`, `InMemoryBus`, `handle_once`, `sign`/`verify`/`sign_for_test`, `FakeInternalClient`, `ErrorMapper`) | — | `pytest tests/service_kit` xanh; chữ ký khớp Phụ lục A |
| | A-Duy2 | Hoàn thiện `service_kit`: chuyển `_stubs` và `shared/` vào; `InternalClient` (timeout 300 ms, gắn header); retry. **Không đổi chữ ký** | — | `rg "_stubs" backend` rỗng |
| | A-Duy3 | Dời Discovery/Assistant sang `services/discovery`. Read model `search_documents` và consumer `PostCreated/Updated/Deleted`, `UserProfileUpdated`, `UserBlocked`, `PostLiked` | mẫu sự kiện Phụ lục B, `InMemoryBus` | `make check-discovery` xanh; consumer nhận trùng thì xử lý 1 lần |
| | A-Duy4 | import-linter, `make check-*`, test hợp đồng: (a) mẫu sự kiện khớp JSON schema, (b) SDL từng subgraph khớp phần tương ứng của SDL gốc | — | CI chặn một PR thử vi phạm |
| | A-Duy5 | FE: ghi chú độ trễ tìm kiếm (III.2) | mock | `flutter test` xanh |
| **Đức** | A-Đức1 | Ngày 1 trưa: `db/migrations/_mau/` (env Alembic theo schema, `version_table_schema`), `db/roles.sql` tạo 5 schema và 5 role | — | chạy trên DB rỗng ra đủ 5 schema và role |
| | A-Đức2 | Dời Content sang `services/content`. `PostProjection` bỏ JOIN `users`, `likes`, `collections`: thay bằng interface `AuthorLookup`, `ViewerStateLookup` | fake 2 interface trả dữ liệu mẫu | `make check-content` xanh; SQL của content chỉ chạm bảng content |
| | A-Đức3 | Content phát `PostCreated/Updated/Deleted` qua `publish`. API nội bộ `GET /internal/posts/{id}/visible`, `POST /internal/media/consume` (Phụ lục C) | khung `service_kit` | test: mỗi thao tác ghi 1 dòng outbox đúng mẫu Phụ lục B; 2 endpoint trả đúng mẫu |
| **Hiếu** | A-Hiếu1 | Ngày 1: merge PR đăng ký/đăng nhập S9 | — | PR đăng ký/đăng nhập S9 vào main |
| | A-Hiếu2 | Dời Identity sang `services/identity`. Phát `UserRegistered`, `UserProfileUpdated`, `UserDeactivated`. Endpoint `POST /internal/auth/verify` (token → principal) | khung `service_kit` | `make check-identity` xanh |
| | A-Hiếu3 | **Chép** `updateProfile`, `setProfileVisibility` từ social sang identity (file mới trong `services/identity`). **Không xoá** bên social: An xoá ở mốc ghép | `FakeInternalClient` cho `/internal/media/consume` | TC sửa hồ sơ S10 chạy với identity, xanh |

**Mốc ghép A (ngày 5 và ngày 9, An chủ trì):**
- An xoá phần hồ sơ khỏi social;
- `main.py` vẫn ghép đủ 5 `graphql_parts` trong một tiến trình;
- sự kiện đi qua Redis thật.

**Sprint A đạt khi:**
- `make check-*` của 5 service đều xanh;
- e2e `test_graphql_root.py` qua `main.py` xanh;
- 18/18 operation FE hợp lệ;
- một lượt like đi hết đường: Social → outbox → Redis → consumer của Notification, tạo thông báo.

### Sprint B: mỗi service một schema và một container riêng (cả 5 làm song song)

| Người | # | Việc | Dùng bản giả | Đạt khi |
|---|---|---|---|---|
| **An** | B-An1 | Migration schema `social` và `notification` (theo mẫu của Đức); bỏ khoá ngoại chéo của 2 schema này | — | `alembic upgrade head` riêng từng schema; role `svc_social` đọc `content.posts` bị lỗi `permission denied` |
| | B-An2 | `infra/compose/social.yml`, `notification.yml`; 2 container chạy riêng | `x-principal` test | `make check-social`, `make check-notification` qua container |
| | B-An3 | Social gọi content qua `/internal/posts/{id}/visible` | `FakeInternalClient` | test like vào bài ẩn trả `NOT_FOUND` |
| | B-An4 | Router ghép 5 subgraph (đọc `subgraphs/*.yaml` của mọi người) | subgraph nào chưa có thì lấy SDL từ `main.py` (core) | `rover supergraph compose` thành công |
| **Duy** | B-Duy1 | Migration schema `discovery`; container `discovery.yml` | — | `make check-discovery` qua container |
| | B-Duy2 | Test hợp đồng chạy trên supergraph: 18/18 operation FE, mẫu sự kiện | — | CI xanh; đổi thử tên một trường thì CI đỏ |
| | B-Duy3 | Đo p95 search, trending, assistant trên container riêng | dữ liệu seed | có số p95 |
| **Đức** | B-Đức1 | Migration schema `content`; container `content.yml`; `/media` chạy trong content | — | `make check-content` qua container; upload ảnh chạy |
| | B-Đức2 | Script chuyển dữ liệu dev từ `public` sang 5 schema (mỗi schema một hàm, chủ service duyệt phần của mình) | — | chạy trên bản sao DB dev: số dòng khớp từng bảng |
| | B-Đức3 | Backup và restore theo từng schema | — | restore content không làm đổi social |
| **Hiếu** | B-Hiếu1 | Migration schema `identity`; container `identity.yml` | — | `make check-identity` qua container |
| | B-Hiếu2 | Plugin hoặc coprocessor của router: gọi `/internal/auth/verify`, gắn `x-principal` có ký | identity chạy một mình | qua router, token sai trả `UNAUTHENTICATED` như cũ |
| | B-Hiếu3 | FE: mỗi màn của Hiếu hiện đúng `INTEGRATION_UNAVAILABLE` (III.2) | mock lỗi | `flutter test` xanh |
| **Chủ màn khác** | B-FE | Như B-Hiếu3 cho màn của mình | mock lỗi | `flutter test` xanh |

**Mốc ghép B (An):**
- cả cụm chạy bằng `docker compose` gồm router, redis, relay và 5 service;
- `main.py` không còn ghép phần nào, core bỏ.

**Sprint B đạt khi:**
- e2e qua router xanh;
- 18/18 operation FE hợp lệ;
- RAM cả cụm ≤ 2,5 GB (`docker stats`).

### Sprint C: kiểm thử tổng hợp và phát hành v1.0 (thay S11)

| Người | # | Việc | Đạt khi |
|---|---|---|---|
| **An** | C-An1 | Test lỗi phân tán `tests/e2e/test_faults.py`: tắt từng service, Redis chậm, sự kiện trùng hoặc sai thứ tự, relay chết rồi chạy lại | mọi ca ra đúng kết quả mong đợi |
| | C-An2 | Tracing một lượt like đi qua router, social, relay, notification | có ảnh trace |
| | C-An3 | Điều phối QA chéo, báo cáo tổng kết, tag `v1.0` | báo cáo và tag |
| **Duy** | C-Duy1 | Contract test chạy mỗi PR; test đọc được cả sự kiện `v1` lẫn `v2` (nếu có đổi) | CI xanh |
| | C-Duy2 | QA chéo: kiểm service **content** | danh sách lỗi đã đóng |
| **Đức** | C-Đức1 | Seed demo cho cả cụm; diễn tập backup và restore | demo dựng lại từ đầu dưới 10 phút |
| | C-Đức2 | QA chéo: kiểm service **identity** | danh sách lỗi đã đóng |
| **Hiếu** | C-Hiếu1 | FE hồi quy trên Android thật qua router; build APK v1.0 | APK chạy đủ luồng MH-xx |
| | C-Hiếu2 | QA chéo: kiểm **social** và **notification** | danh sách lỗi đã đóng |
| **An** | C-An4 | QA chéo: kiểm **discovery** | danh sách lỗi đã đóng |

QA chéo được giao vòng tròn (Duy kiểm Đức, Đức kiểm Hiếu, Hiếu kiểm An, An kiểm Duy). Mỗi người kiểm service của người khác bằng `make check` của chính service đó, cộng e2e, nên không phải chờ ai.

**Sprint C đạt khi:**
- test lỗi, contract test và e2e xanh;
- APK v1.0 chạy đủ luồng;
- có báo cáo tổng kết kèm số đo.

---

## Phần V. Rủi ro và câu hỏi phải chốt

### V.1 Rủi ro

| Rủi ro | Giảm bằng |
|---|---|
| RAM máy dev khoảng 4 GB trống | một Postgres, Redis thay Kafka, Router thay gateway Node; đo `docker stats` mỗi sprint |
| Đổi tài liệu kiến trúc (5.1, 5.2-A §7, WBS) | sửa tài liệu ở Sprint A (An), hỏi giảng viên trước |
| Sự kiện mất hoặc trùng | outbox cùng transaction; consumer idempotent; C4 kiểm |
| Một người trễ làm cả nhóm chờ | hợp đồng và fake trong `service_kit/testing` từ ngày 2 Sprint A |
| Federation khó debug | trace (C5), log có `x-request-id` |

### V.2 Câu hỏi chốt ở buổi họp A0

1. Bảng `users` thuộc identity (đề xuất) hay tách bảng `profiles` sang social (phải đổi DDL)?
2. Dùng Apollo Router (đề xuất, nhẹ, ổn định) hay gateway tự viết bằng Python (dễ đọc hơn nhưng phải tự làm federation)?
3. **Mức tối thiểu khi chấm:** Sprint A + B, cộng C4, C6, C8, C9. Identity, content, social vẫn là một container "core" đã tách schema. Có đủ yêu cầu môn học không?

### V.3 Điều chỉnh rút ra từ lần tách thử Notification

Lần tách thử dịch vụ Notification (core + notification + Redis + relay + Apollo Router, tổng khoảng 270 MiB RAM) cho thấy kế hoạch cần bổ sung 6 điểm:

1. **Xác thực trong giai đoạn chuyển tiếp.**
   - Trước khi có `x-principal` ký HMAC (B-Hiếu2), router chỉ chuyển tiếp `Authorization`, mỗi subgraph tự gọi `/internal/auth/verify`.
   - Khi B-Hiếu2 xong thì subgraph chỉ tin `x-principal`.
2. **Thu hồi token và danh sách chặn cho service không đọc bảng `identity` hay `social`.**
   - Kiểm thu hồi token (`token_version`, `revoked_tokens`) chỉ làm ở một chỗ là `/internal/auth/verify`.
   - Danh sách chặn: notification nghe `UserBlocked` và giữ bản sao `blocks` để lọc actor bị chặn. Thêm `notification` vào cột "Ai nghe" của `UserBlocked` (I.4).
3. **Federation:** ngoài `Post` và `PublicUser` có `@key`, các **object type** dùng chung không có khoá (`PageInfo`…) phải đánh `@shareable`, nếu không `rover supergraph compose` sẽ từ chối ghép. Input type như `PageInput` không đánh được `@shareable` (Federation 2.7) và cũng không cần: input giống hệt nhau ở các subgraph được ghép tự động.
4. **Giấy phép:** `rover` và Apollo Router cần biến `APOLLO_ELV2_LICENSE=accept` trong CI và compose.
5. **Số operation FE:**
   - Mốc "18/18" chỉ đúng khi luồng đăng ký/đăng nhập S9 đã vào main.
   - Test hợp đồng (A-Duy4, B-Duy2) phải đếm từ `app/lib` mỗi lần chạy, không ghi cứng 18.
   - Màn MH-14 phải có operation `notifications` thì mới chứng minh được FE gọi sang subgraph notification.
6. **SDL gốc đổi khi thêm `@key`:** các test so SDL của nhóm khác (ví dụ test root schema của discovery) cần chủ file cập nhật ở A-Duy4. `common_types.py` là file dùng chung: chỉ Duy sửa trong `service_kit`.

---

## Phụ lục A. Chữ ký `service_kit`

Duy đẩy bản khung trưa ngày 1. **Không đổi chữ ký** nếu chưa báo cả nhóm.

```python
# service_kit/events.py
@dataclass(frozen=True)
class Event:
    id: UUID; type: str; version: int; occurred_at: datetime; producer: str; data: dict[str, Any]

def publish(session: Session, type: str, data: dict[str, Any], *, producer: str, version: int = 1) -> Event:
    """Ghi một dòng vào <schema>.outbox trong CÙNG transaction của session. Không gửi mạng."""

Handler = Callable[[Session, Event], None]

class EventBus(Protocol):
    def subscribe(self, types: set[str], handler: Handler) -> None: ...

class InMemoryBus(EventBus):
    """Cho test: deliver(event) gọi handler ngay; load_sample("PostLiked") đọc contracts/events/PostLiked.v1.json."""
    def deliver(self, session: Session, event: Event) -> None: ...
    @staticmethod
    def load_sample(type: str) -> Event: ...

def handle_once(session: Session, event: Event, handler: Handler) -> bool:
    """Bỏ qua nếu event.id đã có trong <schema>.processed_events; trả True nếu vừa xử lý."""

# service_kit/principal.py
def sign(principal: Principal, key: bytes) -> str: ...
def verify(header: str | None, key: bytes) -> Principal | None: ...
TEST_KEY: bytes   # chỉ dùng trong test
def sign_for_test(user_id: int) -> str: ...

# service_kit/internal_client.py
class InternalClient:
    def __init__(self, base_url: str, *, timeout_s: float = 0.3) -> None: ...
    def get(self, path: str, *, ctx: RequestContext) -> dict[str, Any]: ...    # gắn x-request-id, x-principal
    def post(self, path: str, body: dict[str, Any], *, ctx: RequestContext) -> dict[str, Any]: ...
class FakeInternalClient(InternalClient):
    """Trả JSON mẫu ở contracts/internal/<method>_<path>.json; set_response() để đổi trong test."""

# service_kit/errors.py: các DomainError hiện có cùng ErrorMapper (giữ nguyên code và detailCode của 7.2-A)
```

## Phụ lục B. Mẫu sự kiện (`contracts/events/<Type>.v1.json`)

Mọi sự kiện có chung phần vỏ:
```
{"id":"<uuid>","type":"<Type>","version":1,"occurredAt":"2026-12-10T08:00:00Z","producer":"<service>","data":{...}}
```

| Type | `data` mẫu |
|---|---|
| `UserRegistered` | `{"userId":"12","displayName":"An"}` |
| `UserProfileUpdated` | `{"userId":"12","displayName":"An","avatarUrl":"/media/a.jpg","publicProfileFields":["displayName","avatarUrl"]}` |
| `UserDeactivated` | `{"userId":"12"}` |
| `PostCreated` / `PostUpdated` | `{"postId":"501","authorId":"12","dishName":"Bún bò","caption":"…","tags":["cay"],"restaurantId":"7","firstImageUrl":"/media/p.jpg","isHidden":false,"createdAt":"2026-12-10T07:59:00Z"}` |
| `PostDeleted` | `{"postId":"501"}` |
| `PostLiked` | `{"postId":"501","likerId":"30","authorId":"12","liked":true}` |
| `UserFollowed` | `{"followerId":"30","followeeId":"12","followed":true}` |
| `UserBlocked` | `{"blockerId":"12","blockedId":"30","blocked":true}` |

## Phụ lục C. API nội bộ (`contracts/internal_api.md`)

| Endpoint | Bên cung cấp | Request | Response 200 | Lỗi |
|---|---|---|---|---|
| `POST /internal/auth/verify` | identity | `{"token":"..."}` | `{"userId":"12","jti":"…","version":3}` | 401 `{"code":"UNAUTHENTICATED"}` |
| `GET /internal/blocks/{userId}` | social | — | `{"excludedUserIds":["30","41"]}` (hai chiều) | — |
| `GET /internal/posts/{id}/visible?viewer=30` | content | — | `{"visible":true,"authorId":"12"}` | 404 khi không có bài |
| `POST /internal/media/consume` | content | `{"uploadId":"u1","ownerId":"12","purpose":"AVATAR"}` | `{"mediaId":"m1","url":"/media/m1.jpg"}` | 422 `{"code":"VALIDATION_FAILED","detailCode":"IMAGE_PURPOSE"}` |

**Luật chung:**
- Mọi endpoint nội bộ đòi header `x-principal` hợp lệ (trừ `/internal/auth/verify`).
- Timeout phía gọi là 300 ms; lỗi thì bên gọi trả `INTEGRATION_UNAVAILABLE`.

## Phụ lục D. Mẫu migration theo schema (`db/migrations/_mau/`, Đức viết ngày 1)

- Mỗi service một thư mục `db/migrations/<service>/`, có `env.py` riêng:
  - đặt `version_table_schema="<service>"`;
  - `search_path=<service>`.
- Revision đầu tiên của mỗi service: tạo các bảng của service (copy từ DDL 6.4-B, **bỏ khoá ngoại chéo** theo bảng I.3), cộng `outbox` và `processed_events`.
- `db/roles.sql` tạo role `svc_<service>`. Role này chỉ có `USAGE` và `ALL` trên schema của mình, `REVOKE` mọi quyền ở schema khác.
- Lệnh: `alembic -c db/migrations/<service>/alembic.ini upgrade head`.
