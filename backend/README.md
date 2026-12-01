# Backend ToMateTo

FastAPI + Strawberry GraphQL, SQLAlchemy 2.0 đồng bộ, Psycopg 3, PostgreSQL 16, Python 3.12.
Chuẩn mã: `docs/quan_ly/7.4-A.2_chuan_code_be.md` (§2 tổ chức mã).

## Cấu trúc thư mục

```text
backend/
├── pyproject.toml        MỘT cấu hình duy nhất (hatch, ruff, mypy, pytest)
├── Dockerfile
├── src/tomateto/         gốc mã (import: `from tomateto.xxx import ...`)
│   ├── main.py           điểm vào FastAPI: `uvicorn tomateto.main:app`
│   ├── presentation/     P1–P4: resolver, endpoint HTTP, ContextFactory, ErrorMapper
│   ├── contract/         input, output, ApiError, FieldError
│   ├── business/         B1–B10: service, policy, builder
│   ├── dataaccess/       D1–D4: repository, ánh xạ ORM, SQL
│   ├── integration/      X1–X4: adapter lưu ảnh, email, push, AI
│   ├── domain/           entity, enum, value object, DomainError
│   ├── shared/           Config, Clock, TransactionManager
│   ├── worker/           J1: BackgroundJobRunner, lịch, khoá job
│   ├── bootstrap/        AppContainer, RequestScope, WorkerScope
│   └── _stubs/           bản giả chờ nhóm khác thay (xoá khi bản thật vào)
└── tests/
    ├── conftest.py       MỘT conftest dùng chung (CSDL PostgreSQL thật, fixture chung)
    ├── support/          ddl.py (đọc docs/thiet_ke/6.4-B_ddl.md), factories, đếm truy vấn
    ├── fakes/            bản giả dùng chung cho test
    ├── unit/<module>/    không chạm CSDL
    └── integration/<module>/   cần PostgreSQL (HTTP/GraphQL, repository thật)
```

`<module>` là `identity`, `social`, `content`, `discovery`, `assistant`… theo DOC 6.1-A §3.

## Cấu hình Discovery và Assistant S9

- `AI_PROVIDER_URL` và `AI_PROVIDER_KEY` phải được cấu hình cùng nhau; có thể để trống cả hai.
  Khi không cấu hình AI, ứng dụng vẫn khởi động nếu các cấu hình bắt buộc khác hợp lệ. Yêu cầu
  trợ lý trả lỗi `INTEGRATION_UNAVAILABLE`; câu trả lời được lưu ở trạng thái `FALLBACK` nếu có
  dữ liệu công khai phù hợp, hoặc `FAILED` nếu không có. Có thể đọc lại qua lịch sử trợ lý.
- Điểm nối `app.state.block_filter_for` cần được cấu hình bằng bộ lọc chặn dùng chung của nhóm.
  Khi chưa được cấu hình, các operation S9 sử dụng bộ lọc cho người đã đăng nhập trả
  `INTEGRATION_UNAVAILABLE`, gồm tìm kiếm, xu hướng và trợ lý. Khách chưa đăng nhập dùng danh
  sách chặn rỗng; quyền truy cập của từng operation vẫn được kiểm tra riêng.
- Tìm kiếm bài viết cần `app.state.search_post_cards_factory` nối tới adapter sử dụng
  `PostSummaryBuilder` của nhóm. Nếu có bài viết trong kết quả mà adapter chưa được cấu hình,
  tìm kiếm trả `INTEGRATION_UNAVAILABLE` thay vì trả thẻ bài thiếu dữ liệu.

## Đặt mã ở đâu

| Loại mã | Chỗ đặt |
|---|---|
| Resolver GraphQL, HTTP endpoint, `ContextFactory`, `ErrorMapper` | `tomateto/presentation/graphql/<module>/` (dùng chung: `presentation/graphql/context.py`, `errors.py`, `schema.py`) |
| Input, output, `ApiError`, `FieldError` | `tomateto/contract/` |
| Service, policy, builder | `tomateto/business/<module>/` |
| Repository, ánh xạ ORM, SQL | `tomateto/dataaccess/<module>/` |
| Adapter lưu ảnh, email, push, AI | `tomateto/integration/` |
| Entity, enum, value object, `DomainError` (`domain/errors.py`) | `tomateto/domain/<module>/` |
| `Config`, `Clock`, `TransactionManager`, phân trang dùng chung | `tomateto/shared/` |
| J1 `BackgroundJobRunner`, lịch, khoá job | `tomateto/worker/` (job của nhóm khác chỉ đăng ký vào đây, logic job đặt trong `business/`) |
| `AppContainer`, `RequestScope`, `WorkerScope` | `tomateto/bootstrap/` |
| Bản giả chờ thay | `tomateto/_stubs/`, xoá khi bản thật vào |
| Test | `tests/unit/<module>/`, `tests/integration/<module>/` |

## Quy tắc chung

- **Một `pyproject.toml`, một `conftest.py` dùng chung.** Nhóm khác thêm dòng của mình vào hai file
  này, không tạo bản riêng.
- Test cần PostgreSQL thì đặt trong `tests/integration/`; test không chạm CSDL đặt trong `tests/unit/`.
- `REQUIRE_POSTGRES=1`: thiếu PostgreSQL thì test **lỗi** thay vì bỏ qua (CI bật sẵn).

## Chạy kiểm (từ thư mục `backend/`)

```text
ruff check .
ruff format --check .
mypy .
pytest -q
```
