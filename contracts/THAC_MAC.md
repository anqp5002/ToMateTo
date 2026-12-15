# Ghi nhận thắc mắc & sai lệch giữa kế hoạch và codebase (Sprint A)

Mọi điểm khác biệt với `KE_HOACH_MICROSERVICE_CHI_TIET.md` phát hiện khi triển khai Sprint A được chốt tại đây theo `#151` để cả nhóm bám sát và xử lý tiếp ở Sprint B.

## 1. Root GraphQL thực tế có 12 Query và 11 Mutation
- `KE_HOACH_MICROSERVICE_CHI_TIET.md` nhắc tới các field cho `identity` (`register`, `login`, `viewer`, `updateProfile`, `setProfileVisibility`), `notification` (`notifications`, `markNotificationRead`, `registerDevice`, ...), `setFollow`, `reportPost`, `nearbyRestaurants`.
- Thực tế kiểm tra `tomateto.presentation.graphql.schema` ở HEAD `23dcf58` chỉ có **12 Query** (`feed`, `post`, `myPosts`, `profile`, `profilePosts`, `myCollections`, `collectionItems`, `savedCollection`, `search`, `trending`, `assistantSessions`, `assistantHistory`) và **11 Mutation** (`createPost`, `updatePost`, `deletePost`, `setLike`, `savePost`, `removeSavedPost`, `createCollection`, `renameCollection`, `deleteCollection`, `askAssistant`, `retryAssistant`).
- **Quyết định Sprint A:** Chỉ tách đúng phần đang có để bảo toàn 100% tương thích hợp đồng `contracts/schema/root.v0.graphql`. `graphql_parts` của `identity` và `notification` để list rỗng `[]`; task `A-Hiếu3` (chép `updateProfile`, `setProfileVisibility` từ `social`) là **N/A** ở Sprint A.

## 2. `outbox` và `processed_events` dùng chung schema `public` ở Sprint A
- Trong Sprint A toàn bộ app vẫn chạy trên một tiến trình và schema `public` (D2/D7).
- Bảng `public.processed_events` dùng khóa chính ghép `(consumer, event_id)` để nhiều consumer (`notification`, `discovery`, `content`, `social`) dùng chung bảng mà không đụng nhau. Khi tách schema riêng ở Sprint B, mỗi schema giữ bảng `outbox` và `processed_events` của riêng mình.

## 3. Một số sự kiện chưa có trigger ghi thật ở Sprint A
- Hợp đồng định nghĩa đủ 10 sự kiện `v1`, có JSON schema và sample test `10/10`.
- Trong Sprint A, producer chỉ gắn vào các đường ghi hiện có: `PostCreated`, `PostUpdated`, `PostDeleted` (`content`) và `PostLiked`, `PostSaved` (`social`).
- Các sự kiện `UserRegistered`, `UserProfileUpdated`, `UserDeactivated`, `UserFollowed`, `UserBlocked` có builder/test outbox và consumer read model sẵn sàng, còn luồng GraphQL phát sinh sẽ nối tiếp ở Sprint B.

## 4. `user_devices` thuộc `notification`
- Theo D1, `user_devices` (cùng `device_repository.py` và `user_device.py`) được xếp về `services/notification/` thay vì `identity`, tránh `notification` phải gọi chéo sang `identity` khi gửi push.

## 5. Hai cây test DB hiện hành (`ddl.py` vs `db.testing`)
- `backend/tests/conftest.py` dựng schema từ `backend/tests/support/ddl.py` (25 bảng DOC 6.4-B).
- `db/testing.py` dựng schema bằng Alembic (`0001` + `0002`).
- **Quyết định:** Không sửa `ddl.py`. Mọi test chạm bảng mới (`outbox`, `processed_events`, read model) dùng fixture Alembic của `db.testing`.

## 6. Chốt hợp đồng Sprint A — Phương án B (Issue #72)
- **`PostCreated` / `PostUpdated`:** giữ `dishId` (bắt buộc) và `restaurant` (object `{id, name, address, latitude, longitude}` hoặc `null`) để tương thích trực tiếp với consumer của `social` (`author_posts.dish_id`) và `discovery` (`rm_dishes`, `rm_restaurants`, `search_documents`).
- **`UserProfileUpdated`:** giữ `avatarMediaId` và `coverMediaId` dạng UUID hoặc `null` (không suy ngược từ `avatarUrl`); chuẩn hóa mẫu JSON và schema kiểm chặt định dạng UUID (thay giá trị `"m1"` trước đó bằng UUID hợp lệ).
- **`service_kit`:** giữ nguyên bộ `service_kit` hiện hành trên `main` ở Sprint A, không chép đè nguyên PR #64.
