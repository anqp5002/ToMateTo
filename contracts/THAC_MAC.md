# Thắc mắc hợp đồng

Chỗ nào hợp đồng thiếu hoặc lệch với kế hoạch: ghi một dòng vào mục "Đang mở", làm theo
cách an toàn nhất rồi làm tiếp, không chờ. Mốc ghép (ngày 5, ngày 9) sẽ chốt.

```
- [ngày] [người ghi] lệch gì → xử lý tạm → cần ai chốt
```

## Đang mở

- [08/12/2026] [Duy] Bảng kiểu trong `subgraphs.md` còn `viewerHasLiked` và
  `viewerHasSaved` → giữ `isLikedByViewer` và `isSavedByViewer` theo mục Đã chốt 9
  → An cập nhật bảng khi ghép.
- [08/12/2026] [Duy] Wire format của `x-principal` → service-kit dùng
  `base64url(JSON).hex(HMAC-SHA256)`, ký phần Base64URL → An và Hiếu dùng chung
  hàm ký/xác minh và `INTERNAL_PRINCIPAL_KEY` khi ghép.
- [08/12/2026] [Duy] Relay cần thứ tự đọc outbox → kit có cột `sequence` tăng dần
  và xuất phong bì v1 qua `Event.to_payload()` → An đối chiếu truy vấn relay khi ghép.
- [08/12/2026] [Duy] Event bài v1 đủ dựng bản chiếu tìm bài, chưa có danh mục
  món/quán đầy đủ, dữ liệu lịch sử và tín hiệu lưu bài → Sprint A đọc phần thiếu từ
  bảng chung → Content, Social, DB và Discovery chốt nguồn trước khi tách schema.

## Đã chốt (08/12/2026)

1. **Chống xử lý trùng nhiều consumer.** Ở Sprint A mọi service còn chung schema `public`,
   một sự kiện có thể có nhiều consumer (vd. `PostLiked` vào notification và discovery).
   Bảng `processed_events` có khoá chính `(event_id, consumer)`. `handle_once` giữ đúng
   chữ ký Phụ lục A; tên consumer lấy từ `handler.consumer_name`, không có thì dùng
   `module.qualname` của handler.
2. **Bảng `outbox` và `processed_events`** chưa có trong DDL 6.4-B: tạm thêm bằng một
   revision Alembic riêng ở schema `public`. Sprint B (Đức) chuyển vào migration theo schema.
   `outbox` có cột `producer`; tên stream theo luật `events:<Type>`.
3. **Định dạng trên Redis Streams:** mỗi entry `XADD` có **một field `event`** chứa
   nguyên phong bì JSON (`id`, `type`, `version`, `occurredAt`, `producer`, `data`).
   Mọi consumer đọc đúng khoá này. Đổi là đổi hợp đồng.
4. **Hành vi chuẩn của consumer:** ACK **sau** khi commit; mỗi vòng đọc lại các entry
   đang chờ (PEL); khi khởi động `XCLAIM` entry bị bỏ quá `RECLAIM_IDLE_MS` (mặc định
   60 s). Tin hỏng (JSON sai, thiếu khoá, id sai kiểu, loại không nghe, vi phạm ràng buộc
   như bài đã xoá) thì **ACK** và ghi log để không chặn hàng đợi; lỗi CSDL tạm thời thì
   **không** ACK để thử lại.
5. **Biến môi trường** của relay và consumer: `DATABASE_URL`, `REDIS_URL`,
   `CONSUMER_NAME`, `RECLAIM_IDLE_MS`. Test dùng `MS_TEST_REDIS_PORT` (mặc định 6390);
   đặt `REQUIRE_REDIS=1` thì thiếu Redis là **fail**, không skip.
6. **API nội bộ** xác thực bằng `x-principal` ký HMAC với khoá `INTERNAL_PRINCIPAL_KEY`.
   Thiếu khoá thì endpoint nội bộ **chặn mọi request** (trả 503), không dùng khoá test.
7. **Like và follow** không còn ghi bảng `notifications` trực tiếp; chỉ ghi sự kiện
   `PostLiked` / `UserFollowed` vào outbox. Notification tạo thông báo và gửi push khi
   nhận sự kiện. Bỏ thích / bỏ theo dõi vẫn phát sự kiện (`liked: false`,
   `followed: false`) nhưng không tạo thông báo.
8. **Relay** đặt ở `backend/src/tomateto/services/relay/` (kế hoạch II.2 chưa ghi).
9. **Tên trường** dùng đúng SDL gốc: `isLikedByViewer`, `isSavedByViewer`.
10. **`@shareable`** chỉ đánh cho object type `PageInfo` trong SDL router; `PageInput`
    (input) không đánh.
