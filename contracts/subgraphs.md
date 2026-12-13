# Subgraph của từng service (KH I.2)

Mỗi service sở hữu một **subgraph** với cùng tên trường/type của hợp đồng 5.2-A.
Gateway (Apollo Router) ghép các subgraph thành một endpoint duy nhất, nên FE
không phải sửa.

| Service | Chủ | Bảng (schema riêng, Sprint B) | Operation trong subgraph | Entity dùng chung |
|---|---|---|---|---|
| identity | Hiếu | `users`, `password_resets`, `revoked_tokens`, `user_devices` | `register`, `login`, `logout`, `viewer`, `updateProfile`, `setProfileVisibility`, `registerDevice`, `unregisterDevice` | `PublicUser @key(id)` |
| content | Đức | `posts`, `post_images`, `post_tags`, `tags`, `dishes`, `restaurants`, `media_assets`, `media_cleanup_jobs` | `feed`, `post`, `createPost`; REST `/media/*` | `Post @key(id)` |
| social | An | `likes`, `follows`, `collections`, `collection_items`, `reports`, `user_blocks`, `outbox`, `processed_events` | `setLike`, `savePost`, `removeSavedPost`, collection, `setFollow`, `reportPost`, `profile`, `profilePosts`; **mở rộng** `Post` thêm `likeCount`, `viewerHasLiked`, `viewerHasSaved` | mở rộng `Post @key(id)`, tham chiếu `PublicUser @key(id)` |
| notification | An | `notifications`, `outbox`, `processed_events` | `notifications`, `markNotificationRead`, `markAllNotificationsRead` | tham chiếu `PublicUser @key(id)` (chỉ `id`) |
| discovery | Duy | `chat_sessions`, `chat_messages`, `trending_*`, `search_documents` (read model) | `search`, `trending`, `assistantSessions`, `assistantHistory`, `askAssistant`, `retryAssistant` | tham chiếu `Post @key(id)`, `PublicUser @key(id)` |

## Quy ước federation

- `Post @key(fields: "id")`: content sở hữu. Social/discovery chỉ **thêm trường**
  hoặc tham chiếu, không định nghĩa lại trường gốc.
- `PublicUser @key(fields: "id")`: identity sở hữu. Trường nào hiện ra do
  allowlist `public_profile_fields` quyết định **tại identity**; subgraph khác
  không tự trả `displayName`/`avatarUrl` của người khác.
- `PageInfo`: cùng hình ở nhiều subgraph nên **chỉ trong SDL của router** mới đánh
  `@shareable`; **SDL gốc của monolith không đổi** (KH V.3). `PageInput` là input
  type, Federation 2.7 không cho đánh `@shareable` và cũng không cần: input giống hệt
  nhau ở các subgraph được ghép tự động.
  Lý do: nếu đánh `@shareable` trong `presentation/graphql/common_types.py` thì
  SDL gốc bị đổi, trái yêu cầu "SDL gốc không đổi".
- `Cursor` là scalar dùng chung, khai báo một lần ở SDL router.

## Ai nghe sự kiện nào

| Sự kiện | Người nghe (KH I.4) |
|---|---|
| `UserRegistered` | social (tạo bộ "Đã lưu"), discovery |
| `UserProfileUpdated` | social, discovery, notification |
| `UserDeactivated` | mọi service |
| `PostCreated` / `PostUpdated` | discovery, social |
| `PostDeleted` | social, notification, discovery |
| `PostLiked` | notification, discovery (trending) |
| `UserFollowed` | notification |
| `UserBlocked` | discovery, content; **notification cũng nghe** (V.3 — bổ sung sau demo, để ẩn thông báo của người đã chặn) |

`UserBlocked` có thêm notification là điều chỉnh ở KH V.3; consumer notification
**chưa** xử lý ở Sprint A, chỉ khai báo trong hợp đồng.
