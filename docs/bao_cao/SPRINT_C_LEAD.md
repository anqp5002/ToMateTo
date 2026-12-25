# Sprint C · Báo cáo kiểm thử và bàn giao của Lead

**Ngày 20/12/2026 · Phạm Quốc An · ToMateTo**

Nhánh `feat/be-lead-sprint-c` dựa trên `main` tại `ca0e946`. Bản kiểm thử của Lead là `18053b1`. [Kế hoạch Sprint C](../quan_ly/ke_hoach_microservice_3_sprint.md#L271) yêu cầu APK v1.0 chạy đủ luồng trước khi phát hành. **Chưa tạo tag v1.0** vì chưa nghiệm thu APK trên thiết bị Android thật, các nhánh thành viên chưa ghép vào bản phát hành và một số API chưa được chốt phạm vi.

| Việc của An | Kết quả | Bằng chứng |
|---|---|---|
| C-An1 · Kiểm thử lỗi phân tán | Đạt trên cụm Docker mới | [12 ca kiểm thử toàn cụm](../../backend/tests/e2e/test_faults.py), gồm lỗi, hồi quy và truy vết, chạy trong 122,67 giây |
| C-An2 · Truy vết Like | Đạt trên một giao dịch thật | [Ảnh thời gian](sprint_c_like.svg) và [dữ liệu JSON](sprint_c_like.json) |
| C-An3 · Điều phối QA và tổng kết | Đã lập bảng đối chiếu và chạy ghép thử. Còn nghiệm thu chung và gắn tag | Bảng bàn giao bên dưới |
| C-An4 · QA chéo Discovery | Đạt các ca kiểm tra cục bộ. Còn xác nhận trên bản ghép và đóng issue | [Kiểm thử Discovery](../../backend/tests/integration/discovery), kiểm tra qua Router và đo độ trễ |

## Kết quả chung của nhánh Lead

- 564 kiểm thử backend đạt trong 76,74 giây, gồm các ca PostgreSQL và Redis. Lệnh kiểm tra này tách riêng 12 ca toàn cụm và 1 benchmark HTTP của Content. Benchmark HTTP của Content chưa chạy trong đợt này.
- Ruff, định dạng và mypy đều đạt trên 352 tệp Python. Pytest báo hai cảnh báo về việc nạp sớm `db.testing` và API cũ của Starlette TestClient.
- Rover và Apollo ghép được 5 subgraph. Schema sinh ra khớp với tệp trong kho. Cả 30 thao tác Flutter trên nhánh Lead đều hợp lệ.

## C-An1 · Các tình huống đã tái hiện

Cụm thử dùng PostgreSQL 16, Redis 7, Apollo Router 1.61.2, Edge, 5 dịch vụ và các tiến trình nền. Mỗi lần chạy có tên dự án Compose riêng, cổng ngẫu nhiên trên localhost và volume mới. Các thử nghiệm dừng dịch vụ chỉ tác động tới cụm đó.

| Tình huống | Quan sát sau khi sửa |
|---|---|
| Lần lượt tắt Identity, Content, Social, Notification và Discovery | Thao tác phụ thuộc nhận `INTEGRATION_UNAVAILABLE`. Truy vấn độc lập vẫn chạy. Thao tác ban đầu thành công khi dịch vụ khởi động lại. |
| Redis ngừng trả lời trong 650 ms | Truy vấn `viewer` vẫn trả đúng tài khoản trong 5 giây. Redis trả lời lại sau thời gian tạm dừng. |
| Dừng relay trước khi Like | Outbox còn sự kiện chưa phát, chưa có thông báo. Sau khi chạy lại relay, có đúng một thông báo cho tác giả. Phát lại cùng sự kiện và đợi consumer xác nhận vẫn chỉ có một dòng. |
| Cập nhật đến trước tạo, cập nhật cũ đến sau xóa | Social giữ trạng thái ẩn. Social và Discovery đều bỏ qua dữ liệu đến muộn sau khi xóa. Một lần chạy trước khi sửa đã cho trang xu hướng chỉ có 9/10 bài do Discovery đưa lại ID đã xóa. |

Lưu ý vận hành cho dữ liệu đã xóa. Hệ thống giả định ID bài không được tái sử dụng. Mỗi dịch vụ lưu biên nhận xóa trong `processed_events` với khóa dạng `<service>:deleted:post:<id>`. Khi dọn lịch sử phải giữ các biên nhận này nếu vẫn có thể phát lại sự kiện cũ. Thay đổi này không tự sửa những bản ghi sai đã tồn tại trước khi triển khai.

## C-An2 · Truy vết một lượt thích

![Một lượt Like từ Edge đến Notification](sprint_c_like.svg)

Edge chuyển yêu cầu lúc 01:40:12,024565 UTC. Social ghi xong giao dịch sau 33,71 ms. Redis ghi sự kiện sau 503,43 ms và Notification xác nhận sau **670,06 ms**. Đây là một mẫu đơn lẻ. Độ trễ bao gồm thời gian chờ relay và consumer lấy lô tiếp theo.

Mã yêu cầu nối Edge, Apollo Router và Social. Social ghi cả mã yêu cầu lẫn ID của `PostLiked` sau commit. Relay và Notification dùng ID sự kiện và ID Redis Stream để đối chiếu. Ca kiểm thử còn xác nhận số thông báo chưa đọc của tác giả tăng đúng một. Ảnh được dựng từ log và thời điểm trong ID Redis, có độ phân giải mili giây ở Redis. Probe của Router chỉ bật trên cụm thử.

## C-An3 · Bàn giao QA chéo

Các thay đổi dưới đây đã được kiểm tra cục bộ. Issue trên GitHub vẫn mở. Nhóm cần xác nhận lại trên cùng bản ghép trước khi đóng.

| Đầu mối | Nội dung và kết quả | Điều kiện tiếp theo |
|---|---|---|
| An và Hiếu · [#84](https://github.com/anqp5002/ToMateTo/issues/84) | Social đọc theo lô từ Identity. Chủ hồ sơ thấy tiểu sử riêng, khách và người khác không thấy. Đã kiểm tra bài đúng tác giả và hồ sơ chưa đăng bài. | Triển khai đồng bộ Identity, Social và supergraph. Kiểm tra giao diện hồ sơ trên APK. |
| An và Đức · [#86](https://github.com/anqp5002/ToMateTo/issues/86) | Khi tắt Social và bỏ cache chặn, một lần `createPost` trả ID và có đúng một cặp bài viết và sự kiện. | Kiểm tra lại luồng tạo bài trên ứng dụng. |
| Đức · [#87](https://github.com/anqp5002/ToMateTo/issues/87) | Đưa `pg_trgm` vào bước khởi tạo PostgreSQL chung. Hai thứ tự migration trên DB mới đều qua. Cụm đầy đủ cũng khởi động đồng thời thành công. | Khi dùng lại volume cũ, kiểm tra extension ở schema `public`. Script init chỉ tự chạy trên volume trống. |
| Duy và Đức · [#88](https://github.com/anqp5002/ToMateTo/issues/88) | [Quy ước khách](../../contracts/internal_api.md) dùng chữ ký riêng cho yêu cầu GET, không gán tài khoản. Kiểm tra 21 bài, 2 trang LATEST và TRENDING cho khách và tài khoản. Mỗi trang đủ 10 bài, không lặp, cùng kỳ xếp hạng. Đã thử chặn hai chiều và từ chối chữ ký sai. | Cập nhật Discovery trước Content. Chạy lại với khóa nội bộ của môi trường tích hợp. |
| An, Hiếu và Duy · [#83](https://github.com/anqp5002/ToMateTo/issues/83) | Khách gọi trợ lý nhận `UNAUTHENTICATED`. Khi không có nhà cung cấp AI, tài khoản nhận `INTEGRATION_UNAVAILABLE`. | Kiểm lại trên Android thật qua HTTPS. Chốt phạm vi 5 thao tác còn thiếu trên schema công khai gồm `setFollow`, `reportPost`, `notifications`, `markNotificationRead` và `markAllNotificationsRead`. |

**Ghép thử ngoài nhánh Lead.** Dùng bản sao riêng với thay đổi từ [FE #85](https://github.com/anqp5002/ToMateTo/pull/85) tại `74701f6`, [BE #89](https://github.com/anqp5002/ToMateTo/pull/89) tại `1607438` và [DB](https://github.com/anqp5002/ToMateTo/commit/8c62b3e) tại `8c62b3e`. Kết quả gồm 109 kiểm thử hợp đồng, Discovery và diễn tập DB đạt, trong đó có kiểm tra khôi phục dưới 600 giây. Flutter 3.47.9 phân tích không báo lỗi và qua 123/123 kiểm thử. Apollo xác nhận 39/39 thao tác Flutter hợp lệ với schema ghép. Con số này đo tính hợp lệ của truy vấn. Bộ 12 ca qua HTTP ở trên chạy trên nhánh Lead. Chưa có xác nhận chạy đủ 39 thao tác trên Android thật.

Trước khi gắn tag, Lead cần ghép các nhánh đã duyệt, chạy CI và kiểm thử toàn cụm trên cùng commit, ghi nhận kết quả QA của từng cặp, xác nhận APK trên thiết bị thật với Edge HTTPS và chốt các issue còn mở. Máy kiểm thử không có thiết bị trong danh sách `adb devices`.

## C-An4 · Kiểm tra Discovery

- `python scripts/check_service.py discovery` đạt kiểm tra định dạng, kiểu dữ liệu, ranh giới import và quyền sở hữu SQL. Các kiểm tra riêng cho Social và Notification cũng đạt.
- Qua Edge và Router đã kiểm tra tìm kiếm, xu hướng, món ngẫu nhiên, địa điểm mặc định, lịch sử trợ lý, quyền của khách, mất kết nối AI và khôi phục sau khi dừng Discovery.
- [Benchmark cục bộ](../../backend/tests/benchmarks/benchmark_discovery_b.py) chạy 30 lần mỗi thao tác bằng TestClient với dữ liệu kiểm thử và AI mô phỏng. P95 của tìm kiếm là 4,21 ms, xu hướng 4,86 ms và trợ lý 7,03 ms. Số đo không bao gồm mạng tới nhà cung cấp AI thật.

## Chạy lại

Dùng Python 3.12 trong môi trường đã cài `backend[dev]` và Docker Compose v2. Từ gốc dự án, chuẩn bị các image hạ tầng nếu máy chưa có. Các lệnh PowerShell dưới đây tạo một bản trace mới trong thư mục tạm.

```powershell
docker pull postgres:16
docker pull redis:7-alpine
docker pull ghcr.io/apollographql/router:v1.61.2
$env:SC_TRACE_FILE = Join-Path $env:TEMP 'sprint_c_like.json'
docker build -f backend/Dockerfile -t tomateto-sc:qa .
Set-Location backend
python -m pytest -q -m cluster tests/e2e/test_faults.py
python scripts/render_like_trace.py $env:SC_TRACE_FILE
python scripts/check_service.py discovery
python -m pytest -q -s -m nfr tests/benchmarks/benchmark_discovery_b.py
```

Có thể dùng `make check-sprint-c` ở gốc dự án để thay hai bước build image và chạy kiểm thử cụm. Để kiểm tra toàn bộ backend ngoài benchmark và cụm, trỏ `DATABASE_URL_TEST` và `REDIS_URL` tới PostgreSQL và Redis dành riêng cho kiểm thử. Trong thư mục `backend`, chạy `python -m pytest -q -m "not nfr and not cluster"`.
