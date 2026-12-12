# Mẫu migration theo schema riêng (`db/migrations/_mau/`)

Thư mục này là mẫu chuẩn theo **Phụ lục D** (`KE_HOACH_MICROSERVICE_CHI_TIET.md`) để mỗi chủ service tự tách migration sang schema riêng ở Sprint B mà không đụng file của nhau.

## Cách sử dụng cho service `<service>` (`identity`, `content`, `social`, `notification`, `discovery`)

1. Chạy `db/roles.sql` trên PostgreSQL trước để tạo đủ 5 schema và 5 role `svc_<service>` (đã có `USAGE ON SCHEMA public` cho `pg_trgm` và `unaccent`).
2. Copy toàn bộ thư mục `db/migrations/_mau/` sang `db/migrations/<service>/` và tạo thư mục `db/migrations/<service>/versions/`.
3. Mở `db/migrations/<service>/alembic.ini`, đổi `service_schema = <service>`.
4. Trong `versions/0001_initial_<service>.py`:
   - Tạo các bảng thuộc sở hữu của `<service>` (bỏ toàn bộ khóa ngoại chéo service theo mục I.3).
   - Tạo `outbox`, `processed_events` và các bảng read model cục bộ của `<service>`.
   - Không cần ghi tiền tố `<service>.` trong câu DDL nếu chạy dưới `search_path = <service>, public, pg_catalog`.
5. Chạy migration:
   ```bash
   alembic -c db/migrations/<service>/alembic.ini upgrade head
   ```
   Alembic sẽ tự ghi lịch sử phiên bản vào `<service>.alembic_version`, hoàn toàn tách biệt khỏi `public`.
