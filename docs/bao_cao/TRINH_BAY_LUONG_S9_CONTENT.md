# Chi tiết các luồng xử lý — Sprint S9 (Content & Posts)

## Tổng quan 6 tầng xử lý xuyên suốt

```mermaid
flowchart LR
    T1["Tầng 1 - Giao diện (Flutter UI)"] --> T2["Tầng 2 - Điều phối FE (Controller & Gateway)"]
    T2 --> T3["Tầng 3 - Cửa nhận API (Presentation)"]
    T3 --> T4["Tầng 4 - Nghiệp vụ (Business Service)"]
    T4 --> T5["Tầng 5 - Truy xuất dữ liệu (DataAccess)"]
    T5 --> T6["Tầng 6 - Kho lưu trữ (PostgreSQL & Media Storage)"]
```

---

## Luồng 1 — Tải ảnh lên (`POST /media/uploads`) & Mở xem ảnh (`GET /media/{asset_id}`)

### 1A. Luồng tải ảnh lên

```mermaid
sequenceDiagram
    participant UI as Tầng 1 - Flutter UI (MH-08)
    participant FE as Tầng 2 - Controller & Gateway FE
    participant API as Tầng 3 - Presentation (HTTP API)
    participant Svc as Tầng 4 - Business (MediaService)
    participant DA as Tầng 5 - DataAccess (MediaUploadRepo)
    participant Store as Tầng 6 - Storage & PostgreSQL

    UI->>FE: Người dùng chọn 1..5 ảnh từ thiết bị
    FE->>FE: Kiểm sơ bộ dung lượng <= 10 MB, tạo bản nháp ảnh
    FE->>API: POST /media/uploads (Bearer token + file + purpose=POST)
    API->>API: Xác thực Bearer token lấy Principal, kiểm kích thước <= 10 MB
    API->>Svc: upload(principal, purpose, raw_bytes)
    Svc->>Svc: Kiểm quyền ghi (WritePolicy, chặn Guest 401)
    Svc->>Store: Kiểm magic bytes (JPEG/PNG/WebP), xoay EXIF, resize <= 1600 px
    Svc->>Store: Lưu file ảnh đã xử lý vào thư mục riêng (ngoài transaction)
    Svc->>DA: Mở transaction ngắn, INSERT media_assets (PENDING, hạn 24h)
    DA->>Store: Ghi dòng mới vào bảng media_assets và COMMIT
    alt Ghi PostgreSQL lỗi
        Svc->>Store: Xóa file bù trên ổ đĩa để không để lại file rác
    end
    Svc-->>API: Trả uploadId, url, width, height, expiresAt
    API-->>FE: HTTP 201 JSON (hoặc lỗi 401 / 413 / 415)
    FE-->>UI: Lưu uploadId vào bản nháp, hiện ảnh xem trước dạng collage
```

### 1B. Luồng mở xem ảnh có kiểm quyền (`GET /media/{asset_id}`)

```mermaid
sequenceDiagram
    participant UI as Tầng 1 - Flutter UI (Feed / Detail)
    participant API as Tầng 3 - Presentation (HTTP API)
    participant Svc as Tầng 4 - Business (Kiểm quyền xem)
    participant DA as Tầng 5 - DataAccess (Truy vấn ảnh)
    participant Store as Tầng 6 - PostgreSQL & Media Storage

    UI->>API: GET /media/asset_id (kèm Bearer nếu đã đăng nhập)
    API->>API: Parse UUID hợp lệ và đọc Principal (nếu có)
    API->>DA: Tra bản ghi media_assets và bài viết gắn kèm
    DA->>Store: SELECT media_assets, post_images, posts, user_blocks
    Store-->>Svc: Trả trạng thái ảnh và ngữ cảnh bài viết
    Svc->>Svc: Kiểm quyền - PENDING chỉ chủ ảnh xem, ATTACHED phải công khai và không chặn 2 chiều
    alt Không đủ quyền hoặc ảnh đã xóa
        API-->>UI: HTTP 404 / 403 (không lộ thông tin)
    else Hợp lệ
        API->>Store: Đọc file vật lý theo storage_key
        Store-->>API: Stream byte ảnh
        API-->>UI: HTTP 200 (Content-Type + Cache-Control private no-store)
    end
```

---

## Luồng 2 — Xem bảng tin Mới nhất (`feed`) & Cuộn tải thêm

```mermaid
sequenceDiagram
    participant UI as Tầng 1 - Flutter UI (MH-06 Feed)
    participant FE as Tầng 2 - FeedController & Gateway
    participant API as Tầng 3 - Presentation (GraphQL)
    participant Svc as Tầng 4 - Business (FeedQueryService)
    participant DA as Tầng 5 - DataAccess (PostProjection)
    participant DB as Tầng 6 - PostgreSQL

    UI->>FE: Mở màn hình / kéo làm mới / cuộn gần đáy (< 300px)
    FE->>FE: Kiểm tra không trùng yêu cầu và gắn số thế hệ (_generation)
    FE->>API: POST /graphql query feed (mode=LATEST, first=10, after)
    API->>API: Đọc Principal (cho phép Guest), kiểm mode (LATEST / TRENDING)
    API->>Svc: latest(page_request, principal)
    Svc->>Svc: Giải mã opaque cursor và kiểm khớp kind + scope người xem
    Svc->>DA: Bước 1 - list_latest_ids(first + 1, cursor, viewer)
    DA->>DB: SQL 1 - Lọc is_hidden=false và chặn 2 chiều TRƯỚC LIMIT first+1
    DB-->>DA: Trả tối đa first + 1 cặp (created_at, id)
    DA-->>Svc: Tính hasNextPage = (số dòng > first), cắt lấy đúng first ID
    Svc->>DA: Bước 2 - read(ids, viewer)
    DA->>DB: SQL 2 - Gom lô bài, món, quán, tác giả (ẩn email), ảnh, công thức, like/save
    DB-->>DA: Trả đầy đủ dữ liệu trang (0 truy vấn lặp N+1)
    Svc->>Svc: Đóng gói endCursor mới gắn scope người xem hiện tại
    Svc-->>API: Trả edges + pageInfo (endCursor, hasNextPage)
    API-->>FE: Trả JSON danh sách bài
    FE->>FE: Bỏ qua nếu response cũ (_generation lệch), khử trùng ID, giữ bài cũ nếu lỗi
    FE-->>UI: Render Feed 1 cột kiểu Facebook (thẻ hover, PhotoCollage, chip Tự nấu/Quán)
```

## Luồng 3 — Xem chi tiết 1 bài (`post(id)`)

```mermaid
sequenceDiagram
    participant UI as Tầng 1 - Flutter UI (MH-07 Detail)
    participant FE as Tầng 2 - Gateway FE
    participant API as Tầng 3 - Presentation (GraphQL)
    participant Svc as Tầng 4 - Business (FeedQueryService)
    participant DA as Tầng 5 - DataAccess (PostRepo & Projection)
    participant DB as Tầng 6 - PostgreSQL

    UI->>FE: Người dùng bấm vào 1 thẻ bài trên Feed để mở chi tiết
    FE->>API: POST /graphql query post(id)
    API->>API: Ép id sang số nguyên, chặn <= 0 hoặc vượt BIGINT (VALIDATION_FAILED)
    API->>Svc: get_post(post_id, principal)
    Svc->>DA: 1) PostRepository.find_by_id(post_id)
    DA->>DB: SELECT posts WHERE id = post_id
    alt Không có dòng nào trong DB
        Svc-->>API: Ném lỗi NOT_FOUND
    else Có bài viết trong DB
        Svc->>DA: 2) PostProjection.read([post_id], principal)
        DA->>DB: Kiểm is_hidden=false và không chặn 2 chiều, gom ảnh/quán/công thức/tác giả
        alt Bị ẩn hoặc đang chặn 2 chiều
            Svc-->>API: Ném lỗi NOT_AVAILABLE (không lộ nội dung)
        else Được phép xem
            Svc-->>API: Trả chi tiết PostView
        end
    end
    API-->>FE: Trả JSON chi tiết bài viết (hoặc mã lỗi tương ứng)
    FE-->>UI: Render MH-07 (ImageCarousel + nội dung + Quán hoặc Tự nấu tại nhà + Công thức)
```


## Luồng 4 — Đăng bài mới (`createPost`) & Xử lý rớt mạng (`outcomeUnknown`)

```mermaid
sequenceDiagram
    participant UI as Tầng 1 - Flutter UI (MH-08 Compose)
    participant FE as Tầng 2 - PostEditorController & Gateway
    participant API as Tầng 3 - Presentation (GraphQL)
    participant Svc as Tầng 4 - Business (PostLifecycleService)
    participant DA as Tầng 5 - DataAccess (4 Repositories)
    participant DB as Tầng 6 - PostgreSQL (1 Transaction)

    UI->>FE: Nhập Tên món (+ ảnh đã upload, quán hoặc công thức), bấm Đăng bài
    FE->>FE: Khóa form và nút Đăng bài, chỉ gửi trường có dữ liệu + uploadIds
    FE->>API: POST /graphql mutation createPost(input) kèm Bearer token
    API->>API: Xác thực Principal và kiểm hợp lệ input (camelCase sang snake_case)
    API->>Svc: create_post(principal, input)
    Svc->>Svc: Kiểm quyền ghi (WritePolicy lấy user_id, chặn Guest 401)
    Svc->>Svc: Chuẩn hóa và kiểm tên món không rỗng / không chỉ chứa dấu thanh
    Svc->>DB: Bắt đầu 1 Transaction duy nhất (BEGIN)
    Svc->>DA: 1) DishRepository.upsert (chuẩn hóa đ/Đ sang d, bỏ dấu, ON CONFLICT DO NOTHING)
    DA->>DB: INSERT/SELECT dishes (tránh trùng món khi đăng đồng thời)
    Svc->>DA: 2) RestaurantRepository (kiểm restaurant_id hoặc tạo mới, NULL nếu tự nấu)
    DA->>DB: SELECT/INSERT restaurants
    Svc->>DA: 3) PostRepository.save (INSERT INTO posts RETURNING *)
    DA->>DB: Tạo dòng bài viết mới, lấy post.id
    loop Từng uploadId đính kèm
        Svc->>DA: 4) MediaUploadRepository.consume(uploadId, user_id, now)
        DA->>DB: SELECT FOR UPDATE (kiểm đủ 5 điều kiện) rồi UPDATE sang ATTACHED
    end
    alt Bất kỳ ảnh nào sai / hết hạn / sai chủ
        Svc->>DB: ROLLBACK toàn bộ transaction (hủy sạch bài, món, quán, ảnh vừa nhận)
        API-->>FE: Trả VALIDATION_FAILED + fieldErrors
        FE-->>UI: Mở lại form, giữ nguyên dữ liệu để người dùng sửa
    else Tất cả hợp lệ
        Svc->>DA: 5) PostRepository.replace_images(post_id, media_ids)
        DA->>DB: Ghi bảng trung gian post_images theo thứ tự position
        Svc->>DB: COMMIT toàn bộ transaction xuống PostgreSQL
        API-->>FE: Trả Post mới tạo
        FE-->>UI: Đóng MH-08, quay về Feed và cập nhật bài mới lên đầu
    end
    Note over UI,FE: Mất kết nối giữa chừng → bật outcomeUnknown=true, KHÓA form, KHÔNG tự gửi lại
```

