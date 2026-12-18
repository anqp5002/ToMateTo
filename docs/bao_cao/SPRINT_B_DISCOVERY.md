# Sprint B · Kiểm chứng Discovery

Ngày 17/12/2026 · Nhóm 4.4 · Phạm Khánh Duy

| Công việc | Cách kiểm tra | Kết quả |
| --- | --- | --- |
| B-Duy1 · Dữ liệu | Tạo schema trên PostgreSQL trống, nâng và hạ phiên bản, chuyển dữ liệu mẫu | Discovery dùng `0002_discovery_seeds`. Món mẫu chưa có bài vẫn được chuyển. Identity giữ `0002_identity_sessions`. |
| B-Duy1 · Phân quyền | Chạy migration riêng, sau đó truy vấn với `svc_discovery` | Đọc được `discovery.rm_dishes`. PostgreSQL từ chối đọc `content.dishes` và `identity.users`. Kết nối sau rollback vẫn giữ đúng schema. Khi chạy lại, script thu hồi quyền trực tiếp còn sót ở bốn schema khác và dừng nếu quyền kế thừa vẫn cho phép truy cập. |
| B-Duy2 · GraphQL | Ghép Identity, Content, Social và Discovery bằng Apollo Composition 2.9.6, kiểm tra các thao tác lấy từ Flutter | 30/30 hợp lệ, gồm 18 thao tác ban đầu, `DiscoverySearch` và 11 thao tác Identity. Đổi tên trường `search` trong bản thử làm truy vấn bị từ chối đúng dự kiến. |
| B-Duy2 · Sự kiện | Kiểm tra mẫu v1 và luồng tạo, sửa, xóa bài từ Content | Social và Discovery nhận đúng `dishId`. Discovery xử lý cả bài có quán và bài tự nấu. Gửi lặp cùng mã sự kiện chỉ cập nhật một lần. |
| B-FE · Tìm kiếm | Mô phỏng `INTEGRATION_UNAVAILABLE` rồi bấm **Thử lại** | Giữ từ khóa, gửi lại truy vấn và ẩn thông báo sau khi nhận kết quả. |

## B-Duy3 · Thời gian phản hồi

Đo qua HTTP trong container Discovery với PostgreSQL và Redis thật. Dữ liệu gồm 100 bài, 100 món có bài, một món mẫu chưa có bài và một quán. Mỗi thao tác chạy một lượt làm nóng rồi đo 100 lượt tuần tự. P95 là thời gian ở vị trí thứ 95 khi xếp từ nhanh đến chậm.

| Thao tác | P95 | Điều kiện nhận kết quả |
| --- | ---: | --- |
| `search` | 14,11 ms | Có kết quả tìm kiếm |
| `trending` | 10,13 ms | Trạng thái `READY` và có món |
| `askAssistant` | 36,45 ms | Trạng thái `OK` và câu trả lời có món đã kiểm chứng |

Bộ đo dùng AI giả và danh sách chặn đã có trong Redis. Thời gian trên chưa tính gọi nhà cung cấp AI, truy vấn Social khi thiếu bộ nhớ đệm hay đi qua Apollo Router.

## Kiểm tra tích hợp Sprint B

Bản kiểm tra dựa trên [PR #77](https://github.com/anqp5002/ToMateTo/pull/77) của Hiếu (`5eccca0`). Cần đồng bộ lại khi #77 vào nhánh Sprint B và kiểm tra phần Discovery của [PR #76](https://github.com/anqp5002/ToMateTo/pull/76) trước khi ghép.

| Điều kiện | Kết quả cục bộ |
| --- | --- |
| RAM cả cụm ≤ 2,5 GB | `docker stats --no-stream` ghi nhận **1.290,57 MiB** (khoảng 1,26 GiB) cho 21 container đang chạy, gồm 5 dịch vụ, worker, relay, consumer, PostgreSQL, Redis, Edge và Router. Không tính container migration đã thoát. Đây là một lần đo ở tải nhẹ. |
| E2E qua Router | **Chưa đạt với cấu hình hiện tại.** Edge gửi tới `/graphql` và nhận 404. Apollo Router 1.61.2 nhận truy vấn tại `/`. |
| Kiểm chứng đề xuất cho Lead | Chỉ trong bản thử, thêm `path: /graphql` dưới `supergraph` trong `router.yaml`. Qua Edge, tìm “bun bo” trả 10 kết quả, xu hướng trả `READY`, quay món và quán gần có dữ liệu. Chưa xác nhận toàn bộ luồng đăng nhập và trợ lý qua Router. |
| Khởi động Content | Khi Content tạo chỉ mục lần đầu, extension `pg_trgm` chưa sẵn sàng nên PostgreSQL không tìm thấy `gin_trgm_ops`. Content chạy được sau khi extension đã được tạo. Worker dọn ảnh báo thiếu `media_assets`, chạy riêng với `search_path=content,public,pg_catalog` thì thành công. |
| Tách dịch vụ | Compose chạy 5 dịch vụ riêng. Trong mã nguồn, `main.py` vẫn đăng ký schema chung ghép từ `services/registry.py`. Chưa thể kết luận đã bỏ hoàn toàn phần ghép cũ. |

### Khách gọi trợ lý

Gửi cùng mutation `askAssistant` không kèm token tới ba địa chỉ. Cả hai lần thử đều dùng `supergraph.path: /graphql` và Apollo Router 1.61.2. Mọi phản hồi đều có HTTP 200.

| Điểm gọi | Router mặc định ẩn lỗi | Chỉ bật chuyển lỗi cho Discovery |
| --- | --- | --- |
| Discovery trực tiếp | `UNAUTHENTICATED` | `UNAUTHENTICATED` |
| Apollo Router | `Subgraph errors redacted`, thiếu mã | `UNAUTHENTICATED` |
| Edge → Router | `Subgraph errors redacted`, thiếu mã | `UNAUTHENTICATED` |

Router ẩn lỗi theo cấu hình mặc định. Trong bản thử, `include_subgraph_errors.subgraphs.discovery: true` giữ được `extensions.code`, đồng thời trả cả thông báo “Cần đăng nhập.” và `extensions.service`. Chỉ dùng cấu hình này để kiểm tra nội bộ. Trước khi triển khai, Lead cần thống nhất các trường lỗi được phép trả cho ứng dụng.

## Kết quả kiểm tra cục bộ

Backend qua 558 kiểm thử, gồm kiểm thử Redis và quyền cũ, loại một bài đo NFR của Content. Ruff và mypy đều đạt. Flutter qua 102 kiểm thử và `flutter analyze` không báo lỗi. Chưa có kết quả GitHub Actions cho bản này.

## Chạy lại

Từ thư mục gốc, chạy `make check-discovery DISCOVERY_LIVE=1` với Docker Compose và môi trường Python 3.12 đã cài các gói phát triển của Backend. Lệnh tạo cụm thử riêng và dọn các tài nguyên của cụm sau khi chạy. Có thể chạy trực tiếp hai lệnh tương đương trên Windows khi thiếu Make.

```powershell
cd backend
python scripts/check_service.py discovery
python scripts/check_discovery_container.py
```

Chạy `python -m pytest -q -m "not nfr"` trong `backend` với PostgreSQL thử nghiệm và Redis để kiểm tra tích hợp. Chạy `flutter analyze` và `flutter test` trong `app` với Flutter 3.47.9.

### Bản tích hợp ngày 18/12

Lead đã ghép cả Notification vào Router, nâng tổng số lên 5 subgraph. Rover và CI dùng cùng phiên bản Federation 2.9.3. CI so sánh kết quả ghép với tệp được gắn vào Router. Khi thay đổi SDL, cần tạo lại tệp này trước khi gửi PR.

Router dùng bộ lọc `infra/router/scripts/errors.rhai` để trả mã lỗi cho ứng dụng. Khi chạy ngoài Compose, cần gắn thư mục `infra/router/scripts` vào `/dist/scripts` cùng cấu hình Router. Với cấu hình này, khách gọi trợ lý nhận `UNAUTHENTICATED`. Khi ngắt máy chủ AI thử nghiệm, ứng dụng nhận `INTEGRATION_UNAVAILABLE` và mã trường `AI_UNAVAILABLE`. Không bật chuyển tiếp lỗi nếu thiếu bộ lọc.

Để thử luồng thành công, đặt đồng thời `AI_PROVIDER_URL` (HTTPS) và `AI_PROVIDER_KEY` qua môi trường của Discovery. Nhà cung cấp thử nghiệm phải trả tham chiếu đến món hoặc bài có trong dữ liệu thử. Không lưu khóa vào Git.

### Kiểm tra Apollo và tạo supergraph

Bộ kiểm thử Python ghép SDL để kiểm tra nhanh. Bước Apollo trong CI đọc cấu hình thực tế, ghép schema, kiểm tra các thao tác trích từ `app/lib` và lưu tệp `supergraph.graphql` trong artifact `supergraph` khi thành công. Có thể chạy từ thư mục gốc với Node.js, npm và môi trường Python của Backend.

```powershell
$tools = Join-Path $env:TEMP 'tomateto-apollo-b'
npm.cmd install --prefix $tools --no-save --ignore-scripts --no-audit --no-fund @apollo/composition@2.9.3 @apollo/federation-internals@2.9.3 graphql@16.15.0 yaml@2.8.3
$env:NODE_PATH = Join-Path $tools 'node_modules'
node backend/scripts/check_apollo_supergraph.cjs "$tools/supergraph.graphql"
```

Nếu chạy Compose, đặt tệp vừa sinh ở `infra/router/supergraph.graphql` để khớp đường dẫn Router đang sử dụng.
