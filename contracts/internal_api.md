# API nội bộ giữa các service (KH Phụ lục C)

Chỉ có **4** lời gọi đồng bộ được phép (KH I.5). Mọi thứ khác đi qua sự kiện hoặc
qua federation ở gateway.

| Endpoint | Bên cung cấp | Request | Response 200 | Lỗi |
|---|---|---|---|---|
| `POST /internal/auth/verify` | identity | `{"token":"..."}` | `{"userId":"12","jti":"…","version":3}` | 401 `{"code":"UNAUTHENTICATED"}` |
| `GET /internal/blocks/{userId}` | social | — | `{"excludedUserIds":["30","41"]}` (hai chiều) | — |
| `GET /internal/posts/{id}/visible?viewer=30` | content | — | `{"visible":true,"authorId":"12"}` | 404 khi không có bài |
| `POST /internal/media/consume` | content | `{"uploadId":"u1","ownerId":"12","purpose":"AVATAR"}` | `{"mediaId":"m1","url":"/media/m1.jpg"}` | 422 `{"code":"VALIDATION_FAILED","detailCode":"IMAGE_PURPOSE"}` |
| `POST /internal/posts/visibility-batch` | content | `{"postIds":["501","502"]}` (1–50 ID chuỗi, không lặp) | `{"items":[{"postId":"501","contentRevision":7}]}` | 401/422/503 `INTEGRATION_UNAVAILABLE` |
| `POST /internal/posts/taste-sources` | content | `{"postIds":["501"]}` (`J1` service auth hoặc `B9` principal đã đăng nhập) | `{"items":[{postId,contentRevision,dishId,dishName,restaurantId,caption,feeling,priceRange,recipeVersion,recipe}]}` (mảng công thức đã trim & lọc dòng rỗng) | 401/403/422/503 |
| `POST /internal/social/interactions/batch` | social | `{"pairs":[{"userId":"1","postId":"501"}]}` (1–50 cặp, chỉ worker service auth) | `{"items":[{"userId":"1","postId":"501","liked":true,"saved":false}]}` | 401/403/422 |
| `POST /internal/v2/taste/analyze` | discovery | `model.schema.json` v2 request (`schemaVersion: "2"`, `requestId`, `sourceRevision`, `text`; chỉ service auth) | `model.schema.json` v2 response (`schemaVersion: "2"`, `requestId`, `sourceRevision`, `modelVersion`, `axes`) | 401/403/409 `CONFLICT` / 422 / 503 / 504 |

## Luật chung

- Mọi endpoint nội bộ (trừ `/internal/auth/verify`) **bắt buộc** header
  `x-principal` hợp lệ; thiếu/sai chữ ký → `401 UNAUTHENTICATED`.
- `x-principal` được router gắn sau khi gọi `/internal/auth/verify`; nội dung là
  JSON `{"userId","jti","version"}` ký HMAC bằng khoá nội bộ
  (`service_kit.principal.sign` / `verify`). Test dùng `TEST_KEY` +
  `sign_for_test(user_id)`.
- Riêng `GET /internal/trending/posts` cho khách, Content gửi `x-principal` dạng
  `guest-v1.<chữ ký>` do `sign_guest_read` tạo cho đúng GET, đường dẫn kèm truy vấn
  và `x-request-id`. Discovery kiểm chữ ký và chỉ đọc dữ liệu công khai với
  `viewer_id=None`. Dạng này không cấp danh tính người dùng hoặc quyền ghi.
- Mọi lời gọi kèm `x-request-id` để lần theo vết; timeout phía gọi **300 ms**.
- Lỗi mạng/timeout phía gọi trả `INTEGRATION_UNAVAILABLE` cho client, không lộ
  chi tiết nội bộ (7.2-A).
- Không service nào được đọc thẳng bảng của service khác: mỗi service một role,
  chỉ có quyền trên schema của mình (KH I.5).
- Mã lỗi và `detailCode` giữ đúng 7.2-A; không đặt mã mới ở tầng nội bộ.

## Mẫu request/response

Xem `contracts/internal/*.json` — dùng cho `FakeInternalClient` và test hợp đồng.
