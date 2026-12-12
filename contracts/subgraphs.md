# Hợp đồng Subgraph & Biên giới dịch vụ (Sprint A)

Tài liệu đối chiếu quyền sở hữu bảng, GraphQL `graphql_parts`, entity Federation và cổng (adapter `Protocol`) của 5 service theo `#151` và `KE_HOACH_MICROSERVICE_CHI_TIET.md`.

## 1. Phân chia 5 service trong Sprint A

| Service | Chủ | Bảng sở hữu (Sprint A dùng schema `public`, Sprint B tách schema riêng) | Read model mới (revision `0002`) | GraphQL `QUERY` / `MUTATION` hiện có (12 Q, 11 M) |
|---|---|---|---|---|
| `identity` | Hiếu | `users`, `password_resets`, `revoked_tokens` | — | `QUERY = []`, `MUTATION = []` *(chưa có field trên root hiện tại; giữ chỗ cho `register/login/viewer/...`)* |
| `content` | Đức | `posts`, `post_images`, `post_tags`, `tags`, `dishes`, `restaurants`, `media_assets`, `media_cleanup_jobs` | `profile_media_grants` | `Q`: `feed`, `myPosts`, `post` · `M`: `createPost`, `updatePost`, `deletePost` · `REST`: `POST /media/uploads`, `GET /media/{asset_id}` |
| `social` | An | `likes`, `follows`, `collections`, `collection_items`, `reports`, `user_blocks` | `author_posts` | `Q`: `profile`, `profilePosts`, `myCollections`, `collectionItems`, `savedCollection` · `M`: `setLike`, `savePost`, `removeSavedPost`, `createCollection`, `renameCollection`, `deleteCollection` |
| `notification` | An | `notifications`, `user_devices` | — | `QUERY = []`, `MUTATION = []` *(consumer `PostLiked` ghi `notifications` idempotent qua `processed_events`)* |
| `discovery` | Duy | `chat_sessions`, `chat_messages`, `trending_runs`, `trending_post_snapshots`, `trending_dish_snapshots`, `trending_tag_snapshots` | `search_documents`, `rm_dishes`, `rm_restaurants`, `rm_engagement_events` | `Q`: `search`, `trending`, `assistantSessions`, `assistantHistory` · `M`: `askAssistant`, `retryAssistant` |

Ngoài ra ở Sprint A, bảng hạ tầng dùng chung nằm tại `public`:
- `public.outbox(id, type, version, producer, occurred_at, data, published_at)`
- `public.processed_events(consumer, event_id, processed_at)`

## 2. Entity Federation (khung Sprint A, ghép Router ở Wave 3 / Sprint B)

- **`Post @key(fields: "id")`**:
  - Sở hữu bởi **`content`** (`services/content/federation.py`): `id`, `dishName`, `caption`, `images`, `author`, `priceRange`, `address`, `restaurant`, `recipe`, `feeling`, `latitude`, `longitude`, `createdAt`, `updatedAt`.
  - Mở rộng bởi **`social`** (`services/social/federation.py`): `likeCount`, `isLikedByViewer`, `isSavedByViewer` (dùng batch DataLoader).
  - **`discovery`** chỉ tham chiếu khóa `id` (hoặc qua `PostCards` adapter trong Sprint A).
- **`PublicUser @key(fields: "id")`**:
  - Sở hữu bởi **`identity`**: `id`, `displayName`, `avatarUrl` (lọc theo allowlist `public_profile_fields`).

## 3. Các cổng `Protocol` chéo service (Composition root `bootstrap/adapters/`)

Theo D5, các service **không** import lẫn nhau. Mọi phụ thuộc chéo đi qua `Protocol` nội bộ service, được nối in-process tại `bootstrap/adapters/` ở Sprint A (tất cả hỗ trợ batch theo trang, không N+1):

| Protocol | Bên dùng | Bên cung cấp | Ghi chú Sprint A |
|---|---|---|---|
| `AuthorLookup` | `content`, `social` | `identity` | Batch `dict[int, AuthorSummary]` (đã áp allowlist `public_profile_fields`) |
| `ViewerStateLookup` | `content` | `social` | Batch `likeCount`, `isLikedByViewer`, `isSavedByViewer` theo `(post_ids, viewer_id)` |
| `PostVisibility` | `social` | `content` | Kiểm bài hiển thị cho `setLike` / `savePost` / `reportPost` (lọc `is_hidden` + tác giả) |
| `BlockLookup` | `content`, `discovery` | `social` | Trả `frozenset[int]` chặn hai chiều (đọc Redis cache `blocks:{userId}` hoặc gọi `/internal/blocks/{userId}`) |
| `TrendingLookup` | `content` | `discovery` | Trả danh sách `post_id` cho `feed(mode: TRENDING)`; lỗi hoặc quá `300 ms` thì fallback `LATEST` |
| `PostCards` | `discovery` | `content` | Batch dựng card `Post` cho `search` (Sprint A qua `bootstrap/adapters/`) |
