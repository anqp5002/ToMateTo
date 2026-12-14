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
│   ├── service_kit/      hợp đồng và adapter hạ tầng dùng chung
│   └── services/discovery/  Discovery và Assistant của Sprint A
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
| Hạ tầng dùng chung và bản giả kiểm thử | `tomateto/service_kit/` |
| Test | `tests/unit/<module>/`, `tests/integration/<module>/` |

## Quy tắc chung

- **Một `pyproject.toml`, một `conftest.py` dùng chung.** Nhóm khác thêm dòng của mình vào hai file
  này, không tạo bản riêng.
- Test cần PostgreSQL thì đặt trong `tests/integration/`; test không chạm CSDL đặt trong `tests/unit/`.
- `REQUIRE_POSTGRES=1`: thiếu PostgreSQL thì test **lỗi** thay vì bỏ qua (CI bật sẵn).

## Chạy bằng Docker Compose (từ gốc repo)

- `docker compose up -d --build` dựng PostgreSQL và backend. Backend **tự chạy migration**
  (`alembic -c db/alembic.ini upgrade head`) trước khi bật uvicorn, nên máy mới có CSDL rỗng
  vẫn chạy được ngay, không cần chạy alembic tay. Migration lỗi thì backend không khởi động.
- Image backend chứa `backend/` và `db/` (file migration); xem `backend/Dockerfile`.

## Đọc bài cho Social

- Social (thích, lưu, hồ sơ, bộ sưu tập) đọc bài qua `business/post/post_gateway.py`
  (`SocialPostRepository`), adapter bọc `PostRepository.find_viewable` và `PostProjection` của
  Content. `excluded_user_ids` bắt buộc ở mọi hàm; bài ẩn hoặc bị chặn trả `None` → `NOT_FOUND`.
- `PostSummaryBuilder` dựng thẻ bài từ một lần `PostProjection.read` cho cả trang (ảnh đầu,
  `displayName` theo allowlist, số thích, đã thích/đã lưu). `commentCount` luôn 0 ở S9.

## Chạy kiểm (từ thư mục `backend/`)

```text
ruff check .
ruff format --check .
mypy .
pytest -q
```

## Sprint A của Discovery

- `tomateto.services.discovery.graphql_parts` xuất các query và mutation cho app chung.
  `tomateto.services.discovery.app:app` xuất subgraph độc lập. Dùng
  `python -m tomateto.services.discovery.router_sdl` để xuất SDL cho router.
- Khi khởi động subgraph trên môi trường tích hợp, cấu hình `DATABASE_URL` cho CSDL
  đã chạy migration, `INTERNAL_PRINCIPAL_KEY` cho chữ ký nội bộ và
  `DISCOVERY_SOCIAL_URL` cho API lọc chặn. Trong giai đoạn router chuyển tiếp Bearer,
  bật `DISCOVERY_IDENTITY_URL` để Discovery xác minh token qua Identity.
  Khi router đã ký `x-principal`, bỏ `DISCOVERY_IDENTITY_URL` để chỉ nhận header đã ký.
  Dùng `sign_for_test()` trong môi trường kiểm thử.
- Subgraph tìm bài từ bản chiếu `public.search_documents` và trả ID để Content
  cung cấp các trường của `Post` qua federation. App chung vẫn đọc nguồn hiện hữu.
  Danh mục món, quán và những nguồn còn dùng cho xu hướng, trợ lý cùng ở `public`
  trong Sprint A. Xem `contracts/THAC_MAC.md` để đối chiếu các điểm ghép Sprint B.
- Bộ nhận sự kiện dùng `consume_event(session, event)`. Dòng đánh dấu sự kiện đã xử lý
  ở `public.processed_events`, cùng giao dịch với bản chiếu và theo từng consumer.
  Producer ghi vào `public.outbox`. Relay và vòng lặp nhận Redis thuộc phần ghép của An.
- Từ gốc repo chạy `make check-service-kit check-discovery check-contract`.
  `check-discovery` cần PostgreSQL và chạy cả kiểm tra ranh giới import.
