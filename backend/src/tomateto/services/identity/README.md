# Identity trong Sprint A

Nhánh này chuẩn bị A-Hiếu2 và A-Hiếu3 từ bản S10 `ab87ebe`, có kèm phần giới hạn đăng nhập theo thiết bị đang làm local. PR [#42](https://github.com/anqp5002/ToMateTo/pull/42) đang ở dạng draft khi kiểm tra.

| Hạng mục | Vị trí |
|---|---|
| Nghiệp vụ đăng ký, đăng nhập, OTP, phiên | `business/`. Đường dẫn import cũ được giữ để monolith tiếp tục chạy. |
| Xác minh token cho Router | `internal_api.py` cung cấp `POST /internal/auth/verify`. |
| Sửa hồ sơ và quyền công khai | `graphql_parts.py`, `business/profile_service.py`. Chủ hồ sơ lấy từ phiên. Kiểm thử ảnh bằng giao diện `ProfileMedia` và bản giả. |
| Sự kiện | `events.py` ghi vào `public.outbox` trong cùng giao dịch theo hợp đồng Sprint A. App Identity độc lập sử dụng bộ ghi này hoặc nhận adapter `publish_event` khi ghép với `service_kit`. |

Identity độc lập ghi `UserRegistered` để Social tạo bộ sưu tập mặc định khi ghép. Entrypoint monolith hiện vẫn tạo bộ mặc định như S10. Dữ liệu hồ sơ công khai trong `UserProfileUpdated` được lọc theo allowlist. Phần vô hiệu hóa tài khoản có thể phát `UserDeactivated` từ service.

## Kiểm thử riêng

Từ thư mục `backend`, dùng Python đã cài dependency của repo. `DATABASE_URL_TEST` trỏ tới PostgreSQL kiểm thử.

```powershell
python -m pytest -q tests/integration/identity/test_sprint_a_identity.py
```

Test mở app Identity bằng FastAPI TestClient, dùng PostgreSQL và hộp thư/adapter ảnh giả. Cài dependency nhóm `dev` để chạy kiểm tra JSON Schema. Các bài test kiểm ba phong bì sự kiện, response của route xác minh và lỗi media làm rollback cập nhật hồ sơ.

Để chạy thủ công, đặt `DATABASE_URL`, `JWT_SECRET` và `OTP_PEPPER` cho DB dev đã chạy Alembic. Với DB chạy Identity riêng, áp dụng `db/migrations/identity/sprint_a_outbox.sql` nếu chưa có `public.outbox`. Ở DB dùng chung, dùng revision Alembic Sprint A của nhóm. Sau đó chạy:

```powershell
python -m uvicorn tomateto.services.identity.app:app --host 127.0.0.1 --port 8101
```

Mốc ghép cần thống nhất adapter `service_kit`, DDL outbox và luồng Redis của nhóm. Hai mutation hồ sơ hiện được ghép trong app Identity độc lập để An nối vào root schema ở mốc ghép. Hợp đồng media thật, Router và header có chữ ký cần chạy tại mốc ghép tương ứng. Schema dữ liệu hiện tại vẫn theo S10; migration phân quyền DB theo service thuộc Sprint B.

## Điểm cần chốt khi ghép

- `UserProfileUpdated` dùng `displayName: null` khi chủ hồ sơ ẩn tên. Schema PR #64 chỉ nhận chuỗi. Test ghi nhận trường hợp này là `xfail` khi chỉ có lỗi kiểu ở chính trường đó.
- `/internal/auth/verify` là ngoại lệ của header `x-principal` trong `internal_api.md`. Nhóm cần chốt quy tắc trả `503` khi thiếu khóa ký có áp dụng cho endpoint xác minh này hay không.
