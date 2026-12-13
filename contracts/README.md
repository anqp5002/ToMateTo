# Hợp đồng giữa các service

Mọi service code **theo các file trong thư mục này**, không cần chờ service khác viết xong.
Kế hoạch đầy đủ (gọi tắt **KH** trong các file): `docs/quan_ly/ke_hoach_microservice_3_sprint.md`.

| File | Nội dung | Dùng để |
|---|---|---|
| `events/<Type>.v1.json` | Mẫu 9 sự kiện (KH I.4, Phụ lục B) | Consumer test bằng `InMemoryBus` với file mẫu; producer so dòng outbox với mẫu |
| `events/schema/<Type>.v1.schema.json` | JSON Schema của từng sự kiện | Test hợp đồng: sự kiện phát ra phải hợp lệ |
| `internal_api.md`, `internal/*.json` | 4 API nội bộ, request/response mẫu (KH I.5, Phụ lục C) | Bên gọi dùng `FakeInternalClient` trả JSON mẫu; bên cung cấp test trả đúng mẫu |
| `subgraphs.md` | Subgraph của từng service, entity `@key`, ai nghe sự kiện nào | Ghép federation ở router |
| `THAC_MAC.md` | Chỗ lệch và các quy ước đã chốt | Đọc mục "Đã chốt" trước khi code |

## Luật

- **Sửa hợp đồng phải báo cả nhóm** và có An duyệt (CODEOWNERS). Đổi cấu trúc `data` của
  sự kiện thì tăng `version`, consumer phải đọc được cả hai bản trong một sprint.
- Gặp chỗ thiếu: ghi vào `THAC_MAC.md` mục "Đang mở", làm theo cách an toàn nhất, làm tiếp.
- Ở mốc ghép, lệch hợp đồng thì **sửa phía làm sai hợp đồng**, không sửa hợp đồng.
