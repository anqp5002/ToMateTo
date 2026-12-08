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
- `app.state.block_filter_for` trỏ vào `block_filter_for` của Social (đặt trong
  `bootstrap/graphql_runtime.configure_graphql`): một truy vấn chặn mỗi request, dùng chung cho
  tìm kiếm, xu hướng, trợ lý và Social. Khách chưa đăng nhập dùng danh sách chặn rỗng.
- Tìm kiếm bài viết dùng `app.state.search_post_cards_factory` (adapter
  `bootstrap/search_post_cards.py`) để dựng thẻ bài theo lô.

## Một app, một endpoint `/graphql`

- `tomateto/main.py` là app FastAPI duy nhất (cổng 8000): `POST /graphql`, REST media
  `POST /media/uploads`, `GET /media/{asset_id}` (`presentation/rest/`), `GET /health`.
  Không còn app Content riêng.
- Schema gốc: `presentation/graphql/schema.py`. Mỗi nhóm thêm lớp Query/Mutation của mình vào
  `QUERY_PARTS` / `MUTATION_PARTS`; type dùng chung (`Cursor`, `PageInput`, `PageInfo`, `Post`,
  `PublicUser`, `User`, `Recipe`…) import từ `presentation/graphql/common_types.py`, không khai báo
  lại. Hai type trùng tên làm schema không dựng được.
- Một context: resolver nhận `RequestContext` của `bootstrap/graphql_runtime.request_context`
  (`principal`, `scope.session`, `clock`). Token sai không trả HTTP 401 mà trả GraphQL
  `errors[].extensions.code = UNAUTHENTICATED` (5.2-A §2.3); body không phải JSON hoặc thiếu
  `query` trả HTTP 400 `{"error": {"code": "VALIDATION_FAILED"}}`.
- Một `ErrorMapper` (`presentation/graphql/errors.py`) đổi `DomainError` sang `extensions.code`,
  `fieldErrors`, `retryAfterSeconds`; lỗi lạ thành `INTERNAL_ERROR` không lộ chi tiết.
- Một engine, một session factory cho cả GraphQL và media (`session_factory_for(app)`).
  CORS đọc một biến `CORS_ORIGINS` (danh sách phân cách bằng dấu phẩy; để trống thì không bật).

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

## Khôi phục mật khẩu

Chạy backend với PostgreSQL đã áp dụng migration. Để nhận OTP trên tài khoản thử,
đặt các biến `EMAIL_SMTP_*` và `EMAIL_FROM` theo `.env.example` vào môi trường
tiến trình API. SMTP dùng STARTTLS. Trên Flutter, mở **Đăng nhập → Quên mật khẩu?**,
gửi mã rồi nhập OTP trên cùng màn. Xác minh thành công sẽ mở màn đặt mật khẩu mới.

Hai tác vụ `purgeExpiredResetRequests` và `purgeExpiredRevocations` chạy qua
`python -m tomateto.worker`. Đặt
`JOB_INTERVALS_SECONDS={"purgeExpiredResetRequests":86400,"purgeExpiredRevocations":86400}`
để chạy hằng ngày. Có thể chạy test luồng gửi OTP bằng hộp thư giả trong
`pytest -q tests/integration/identity/test_s10_recovery_http.py`.

Giá trị O10 dự thảo là 3 lượt gửi trong 1 giờ theo email và IP, cấu hình qua
`RECOVERY_SEND_LIMIT` và `RECOVERY_SEND_WINDOW_SECONDS`. Bộ đếm áp dụng trên một
tiến trình API. Cần chốt giá trị O10 và dùng kho giới hạn chung trước khi triển khai
nhiều tiến trình hoặc nhiều máy chủ.

## Đăng ký qua OTP và phiên làm mới

Áp dụng migration đến `841850a1fb21` trước khi chạy backend. Cập nhật Flutter và GraphQL
cùng phiên bản vì `register` trở thành bước gửi OTP:

- `register(input)` trả `accepted` và mã yêu cầu ngẫu nhiên `registrationToken`
  với cả email mới và email đã có tài khoản. Dữ liệu đăng ký chờ và bản băm OTP
  tồn tại tối đa 10 phút. `verifyRegistration(input)` nhận email, OTP và mã
  yêu cầu. Tài khoản và bộ Đã lưu được tạo khi xác minh thành công.
- Form đăng ký gửi tên đăng nhập, tên hiển thị, email, mật khẩu và xác nhận
  mật khẩu. Tên đăng nhập gồm 3–30 ký tự chữ A–Z, số hoặc dấu gạch dưới.
  Tên đăng nhập không phân biệt hoa thường khi kiểm tra trùng và đăng nhập.
  `registrationUsernameAvailable(username)` kiểm tra riêng tên đăng nhập khi nhập,
  tối đa 60 lượt mỗi phút theo IP. Form kiểm tra lại khi gửi đăng ký và xác minh OTP.
- `login` nhận email hoặc tên đăng nhập đã có. `login` và `verifyRegistration`
  cấp access token 15 phút và refresh token
  có thời hạn tuyệt đối 14 ngày. `refreshSession(refreshToken)` đổi token một lần.
  Dùng lại token đã đổi sẽ thu hồi cả phiên tương ứng. `logout(refreshToken)`
  thu hồi phiên của thiết bị. Đặt lại mật khẩu thu hồi toàn bộ refresh token và
  tăng phiên bản JWT của tài khoản. Người dùng hiện có giữ nguyên tài khoản và
  mật khẩu, JWT cũ còn hạn vẫn được xác minh tới khi đổi mật khẩu hoặc đăng xuất.
- Đăng ký và đặt lại yêu cầu mật khẩu từ 6 ký tự, có ít nhất một chữ hoa
  và một chữ thường, tối đa 72 byte UTF-8 cho bcrypt. Khi đặt lại, mật khẩu mới
  phải khác mật khẩu hiện tại. Danh sách tích hợp chỉ chặn một số mật khẩu phổ
  biến. Đặt `PASSWORD_BLOCKLIST_FILE`
  tới tệp SHA-256 hex từ kho dữ liệu tin cậy để kiểm thêm mật khẩu đã rò rỉ.
  Giá trị được băm từ bytes UTF-8 nguyên văn của mật khẩu. Quy trình này không
  gọi API bên ngoài.
- Giới hạn backend áp dụng cửa sổ 5 phút cho đăng nhập (5 lượt theo tài khoản, 30
  theo IP) và cửa sổ 1 giờ cho bắt đầu đăng ký (3 lượt theo email, 30 theo IP).
- `LoginInput.deviceId` là mã ngẫu nhiên của trình duyệt hoặc bản cài app. Sau
  5 lần sai trong 5 phút trên cùng cặp thiết bị và tài khoản, backend trả thời gian
  chờ bắt đầu từ 60 giây. Mỗi đợt sai lặp lại trong vòng 15 phút có thể tăng
  thời gian chờ tới 300 giây. Đăng nhập đúng xóa bộ đếm riêng của thiết bị.
  Mã có thể bị xóa, nên các giới hạn tài khoản/IP tiếp tục áp dụng. Các bộ đếm
  hiện chia sẻ trong một tiến trình API và được đặt lại khi tiến trình khởi động.
  Các bộ đếm nằm trong một tiến trình. Triển khai nhiều tiến trình cần kho đếm
  dùng chung hoặc giới hạn bổ sung ở tầng triển khai.

Bản phát hành mobile yêu cầu URL HTTPS. Web local có thể dùng HTTP qua loopback.
Flutter giữ token Web trong RAM và dùng kho bảo mật nền tảng cho mobile. Cấu
hình HTTPS tại nơi triển khai API và dùng SMTP hiện có để nhận OTP đăng ký.
