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

## Quy ước Discovery và Assistant S10

- **O-01 · Quán gần.** Khi thiếu vị trí, BE lấy tâm Hà Nội từ
  `ASSISTANT_DEFAULT_LATITUDE` và `ASSISTANT_DEFAULT_LONGITUDE` và trả `usedDefaultLocation=true`.
  Cặp `21.0285, 105.8542` trong cấu hình mẫu là giá trị tạm chờ BE và FE thống nhất.
- **O-07 · Dùng bản nháp.** BE tra lại món và quán khi người dùng mở bản nháp. Nếu món đã
  bị xoá, BE trả `NOT_FOUND · RESOURCE_MISSING` để MH-08 tránh điền một món đã mất.
  Đây là phương án S10 đề nghị FE đối chiếu.
- **O-08 · Lý do quay món.** DOC 7.1-A v1.5 §5 quy định hai câu theo nguồn. Món xu hướng
  trả “Món đang được quan tâm”, món từ danh mục trả “Món gợi ý từ danh mục”.
  Quy mô 40 và tỷ lệ 70/30 vẫn là đề xuất cấu hình chờ Lead/DB duyệt.
- **Bộ 20 câu NFR-15.** Test cố định nội dung câu hỏi, đáp án và điều kiện chấm trong
  `data/ai_questions_20.json` bằng SHA-256 trên JSON chuẩn hoá. Lead/DB cần duyệt bộ này
  trước lượt đo S11. Khi thay bộ đã duyệt, cập nhật dữ liệu và mã kiểm cùng nhau.

Để nghiệm thu theo hướng dẫn nhóm 4.4, chạy từng ca, ví dụ `pytest -q -k S10-TC-BE-1902`
cho tình huống đọc draft của người khác. DOC 7.3-A.1 gọi tình huống này là 1903 và dùng
1902 cho ảnh hết hạn khi đăng bài. Tương tự, mã 1805 của hướng dẫn S10 kiểm món do AI nhắc
sai, còn 1805 trong DOC 7.3-A.1 kiểm hai lượt thử lại tranh quyền xử lý.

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
