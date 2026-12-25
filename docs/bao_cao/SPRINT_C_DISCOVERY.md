# Sprint C · Kiểm thử hợp đồng và QA Content

**Người thực hiện** Phạm Khánh Duy · **Bản kiểm tra** `main` tại `ca0e946` · **Phạm vi** [Kế hoạch Sprint C](../quan_ly/ke_hoach_microservice_3_sprint.md)

| Việc | Bằng chứng | Điều kiện còn lại |
| --- | --- | --- |
| C-Duy1 · Kiểm thử hợp đồng mỗi PR | 41 kiểm thử hợp đồng và luồng sự kiện đạt cục bộ. | Đạt khi [CI của PR](https://github.com/anqp5002/ToMateTo/actions/workflows/ci.yml?query=branch%3Afeat%2Fbe-sprint-c-contract-qa) thành công trên commit mới nhất. |
| C-Duy2 · QA chéo Content của Đức | **Chưa đạt** · Có ba lỗi mở sau khi kiểm tra riêng service và chạy qua Edge. | Kiểm tra lại và đóng [#86](https://github.com/anqp5002/ToMateTo/issues/86), [#87](https://github.com/anqp5002/ToMateTo/issues/87) và [#88](https://github.com/anqp5002/ToMateTo/issues/88) sau khi sửa. |
| [#83](https://github.com/anqp5002/ToMateTo/issues/83) · Trợ lý trên Flutter | Đã kiểm tra qua Edge. Bản sửa thông báo nằm ở nhánh cục bộ riêng, dựa trên giao diện [#85](https://github.com/anqp5002/ToMateTo/pull/85) tại `21d5076`. | Đồng bộ nhánh Flutter với main sau khi #85 được gộp. |

## 1. C-Duy1 · Hợp đồng giữa các dịch vụ

- Workflow chạy kiểm thử hợp đồng cho mọi PR, kể cả PR chỉ đổi tài liệu. Quy tắc bỏ qua `docs/**` chỉ áp dụng với sự kiện `push` lên `main` để tránh chạy lại cho thay đổi thuần tài liệu.
- Kiểm tra đủ chín mẫu v1. Mỗi mẫu phải có schema cùng tên và phiên bản. Kiểm tra dữ liệu trước và sau khi chuyển qua `Event`, từ chối phiên bản sai.
- Đưa sáu mẫu `PostCreated`, `PostUpdated`, `PostDeleted`, `PostLiked`, `UserProfileUpdated` và `UserBlocked` vào bộ xử lý Discovery. Ba sự kiện tạo, sửa, xóa bài cũng đi qua Social. Giao lại cùng sự kiện lần hai phải bị bỏ qua. Kiểm tra bài có quán và bài tự nấu.
- Chưa có mẫu v2 được công bố. Khi bổ sung mẫu và schema v2, bộ kiểm thử tự lấy cả hai phiên bản. Chỉ xác nhận tương thích v2 sau khi bộ xử lý đọc được mẫu mới và vẫn xử lý được v1.
- Ghép năm dịch vụ bằng Apollo Composition 2.9.3 theo [cấu hình Rover](../../infra/router/supergraph.yaml) và [CI](../../.github/workflows/ci.yml) tại `ca0e946`. Phiên bản 2.9.6 trong báo cáo Sprint B thuộc lượt thử trước khi ghép Notification. Schema ghép khớp bản Router sử dụng. Flutter có 30/30 thao tác hợp lệ ở `main` và 39/39 ở #85.
- [Danh sách cần chốt](../../contracts/THAC_MAC.md) còn `PostSaved` và `GET /internal/trending/posts`. Hai mục này chưa nằm trong bộ hợp đồng chính thức.

## 2. C-Duy2 · QA Content

Cụm Docker cục bộ dùng PostgreSQL 16, Redis 7 và dữ liệu demo của Đức tại `8c62b3e`. Hai tài khoản thử nghiệm và một khách gọi qua Edge → Router → dịch vụ. Các thao tác ngắt dịch vụ và thay đổi dữ liệu chỉ thực hiện trong môi trường QA riêng.

| Tình huống | Kết quả quan sát |
| --- | --- |
| Tải tệp văn bản, ảnh vượt 10 MB, PNG hợp lệ | Lần lượt nhận HTTP 400, 413, 201. Dùng lại mã ảnh đã gắn bài bị từ chối với `IMAGE_INVALID`. |
| Tạo bài và tìm kiếm | Tạo được bài tự nấu có ảnh và bài gắn quán. Khách tìm thấy bài mới qua Discovery. |
| Quyền sửa và xóa | Tài khoản khác nhận `FORBIDDEN / OWNER_REQUIRED`. Chủ bài sửa được, tìm theo tên mới thấy bài. |
| Phân trang mới nhất | Trang một có bài 12, 11. Trang hai có bài 10, 9. Không trùng ID. |
| Ẩn và xóa | Bài đã ẩn trả `NOT_AVAILABLE` cho khách. Sau khi chủ bài xóa, tìm kiếm hết kết quả và đọc theo ID trả `NOT_FOUND`. |

### [QA-01 · #86](https://github.com/anqp5002/ToMateTo/issues/86) · [Nghiêm trọng][be] createPost báo lỗi dù đã lưu bài, gửi lại tạo bài trùng

**Phụ trách đề xuất** Đức (Content). **Trạng thái** Mở.

**Ca kiểm** Mở rộng [TC-BE-0701 · DOC 7.3-A.1, dòng 92](https://github.com/anqp5002/ToMateTo/blob/ca0e946de61955ab6348efa80d4d086d00f29e68/docs/kiem_thu/7.3-A.1_test_case_be.md#L92) (UC-07, REQ-009). [test_upload_and_create_are_atomic](https://github.com/anqp5002/ToMateTo/blob/ca0e946de61955ab6348efa80d4d086d00f29e68/backend/tests/integration/content/test_content_api.py#L79-L108) kiểm tra việc gắn ảnh khi tạo bài. QA-01 bổ sung ca thủ công qua Edge khi Social gián đoạn.

1. Đăng nhập tài khoản thử nghiệm, xóa riêng khóa Redis `blocks:<userId>` của tài khoản và dừng Social.
2. Gọi `createPost` với `dishName` và `caption` duy nhất, không đính ảnh. Kiểm tra `content.posts` và `content.outbox` theo nội dung vừa gửi.
3. Khởi động lại Social rồi gửi lại đúng yêu cầu.

**Thực tế.** Lần đầu HTTP 200 có lỗi GraphQL `INTEGRATION_UNAVAILABLE`, nhưng bài 17 và một sự kiện `PostCreated` đã được lưu. Lần hai trả bài 18. Có hai bài và hai sự kiện cho cùng nội dung.

**Đối chứng với sửa và xóa bài.** Trên cụm mới, khi Social dừng và cache trống, `createPost` vẫn báo lỗi sau khi lưu bài 12. Cùng lúc, sửa bài 11 hai lần đều trả đúng ID và chú thích, mỗi lần ghi một sự kiện cập nhật. Xóa bài trả `success: true`. `update_post` truyền `own_hidden=True` nên `PostProjection._resolve_excluded` bỏ qua tra cứu danh sách chặn. Chưa có căn cứ gộp `updatePost` vào lỗi này.

**Điểm cần sửa.** Trong `content/federation.py`, `create_post` ghi xong rồi gọi `get_post` để dựng phản hồi. Lúc này việc lấy danh sách chặn có thể thất bại. Nên hoàn tất kiểm tra cần thiết trước khi ghi hoặc dựng phản hồi từ kết quả đã lưu mà không phụ thuộc lần gọi Social sau khi ghi.

**Đóng khi** lần ghi thành công trả đúng ID, hoặc yêu cầu thất bại trước khi lưu cả bài và sự kiện. Chạy lại với bộ nhớ đệm trống và có sẵn dữ liệu.

### [QA-02 · #87](https://github.com/anqp5002/ToMateTo/issues/87) · [Nghiêm trọng][db] Migration Content phụ thuộc Discovery cài pg_trgm trước

**Phụ trách đề xuất** Đức và An. **Ca kiểm** QA-02 bổ sung trường hợp khởi tạo mới cho `test_five_alembic_upgrades_and_role_isolation`. **Trạng thái** Mở.

1. Dùng cơ sở dữ liệu trống đã tạo schema Content, chưa cài `pg_trgm`. Chạy migration Content trước Discovery.
2. Việc tạo chỉ mục `ix_dishes_name_search` dừng vì thiếu `gin_trgm_ops`.
3. Cài `CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public` trên cơ sở dữ liệu thử. Chạy lại thành công tới `0001_content_schema`.

**Đối chứng.** Khi khởi động đồng thời từ volume mới, Compose cũng báo Content chưa sẵn sàng. Chạy lại sau khi Discovery cài extension thì cụm khởi động được. Bộ kiểm thử cách ly schema chuẩn bị sẵn extension nên chưa phát hiện lỗi này.

**Đóng khi** bước khởi tạo chung bảo đảm có `pg_trgm` và Content chạy được trên cơ sở dữ liệu mới ở cả hai thứ tự và khi khởi động đồng thời, không cần can thiệp thủ công.

### [QA-03 · #88](https://github.com/anqp5002/ToMateTo/issues/88) · [Nghiêm trọng][be] Khách xem feed TRENDING nhận UNAUTHENTICATED dù đã có dữ liệu

**Phụ trách đề xuất** An, Đức và Duy. **Ca kiểm** Nhánh khách của `TC-BE-0501` (UC-05). **Trạng thái** Mở. [DOC 5.2-A](../thiet_ke/5.2-A_api_specification_backend.md) quy định `feed` công khai ở cả hai chế độ.

Khi có dữ liệu xu hướng, chạy riêng từng truy vấn qua Edge, lần đầu không gửi token và lần sau có phiên hợp lệ.

```graphql
{ trending { state } }
{ feed(mode: TRENDING, page: { first: 3 }) { edges { node { id } } } }
```

**Thực tế.** Cả hai nhận `READY` ở truy vấn đầu. Truy vấn thứ hai trả `UNAUTHENTICATED` cho khách và trả ba bài cho người đăng nhập. Nhật ký Discovery ghi `GET /internal/trending/posts` lần lượt 401 và 200.

**Mức đề xuất.** UC-05 cho phép khách xem cả hai chế độ. Khách vẫn đọc được `LATEST` trên cùng cụm. Theo [DOC 7.3-A §9](../kiem_thu/7.3-A_test_plan.md) và [DOC 3.4-A §3.3](../yeu_cau/3.4-A_moscow.md), lỗi có đường vòng ở luồng xem bảng tin. Chưa có bằng chứng toàn bộ luồng O1 bị chặn.

**Đóng khi** nhóm thống nhất cách xác thực cuộc gọi nội bộ đại diện khách và chạy lại đủ `TC-BE-0501` với ít nhất 21 bài công khai mỗi chế độ. Hai trang đầu mỗi trang 10 bài, không lặp ID. Người đăng nhập vẫn được lọc chặn và thông tin xác thực giả vẫn bị từ chối.

## 3. #83 · Trợ lý trên Flutter

Dùng lớp gửi yêu cầu của Flutter qua Edge → Router → Discovery. Phản hồi thành công dùng máy chủ HTTPS giả lập thay nhà cung cấp AI. Kiểm tra giao diện bằng widget test, chưa chạy Android thật.

| Ca thử | Bằng chứng |
| --- | --- |
| Khách | Gọi trực tiếp `askAssistant` không có token nhận HTTP 200 và mã `UNAUTHENTICATED`. Giao diện yêu cầu đăng nhập. |
| Đăng nhập, ngắt AI | Phản hồi có `INTEGRATION_UNAVAILABLE` và lỗi trường `message` mang mã `AI_UNAVAILABLE`. Khi có bài phù hợp, lịch sử có phản hồi `FALLBACK`. |
| Không có bài phù hợp, ngắt rồi bật lại AI | Phản hồi 10 ở trạng thái `FAILED`. Hai lần `retryAssistant` cùng ID đều trả `OK` với ID 10, số tin nhắn giữ nguyên. |
| Giao diện khi gặp lỗi | Năm ca gồm lỗi AI, mạng, phiên đăng nhập, lỗi tích hợp chung và trường hợp Router che mã lỗi. Mỗi lần bấm chỉ gửi một yêu cầu và không đưa thông báo nội bộ lên màn hình. |

Ca thứ năm mô phỏng HTTP 200 chỉ có thông báo `Subgraph errors redacted` trong `errors`, thiếu `extensions.code`. Ứng dụng hiển thị “Chưa nhận được trả lời. Hãy kiểm tra lịch sử trước khi gửi lại.”, không hiện chuỗi nội bộ và chỉ gọi `askAssistant` một lần. Đây là kiểm thử hồi quy bằng phản hồi giả lập. Trên cụm Edge thực tế đã nhận được mã lỗi như bảng trên.

## 4. Kết quả và cách kiểm tra lại

| Bộ kiểm tra | Kết quả cục bộ |
| --- | --- |
| Kiểm tra riêng Content | Ruff, định dạng, mypy trên 42 file, kiểm tra ranh giới mã và quyền truy vấn, 6 test đạt |
| Backend | Ruff, định dạng và mypy đạt. 567 test ngoài nhóm hiệu năng đạt, gồm 90 test tích hợp Content. Các nhóm con không cộng thêm vào tổng. |
| Hiệu năng Content | 1 test riêng đạt NFR-01, NFR-02 và NFR-05. HTTP nội bộ với 200 bài, 100 món, 60 quán giả lập. P95 của 20 lần đo mỗi trang `LATEST` là 55,531 ms ở trang 1 và 48,8 ms ở trang 10. Đây là số đo cục bộ của Content. |
| Flutter #85 kèm bản sửa #83 | `flutter analyze` không báo lỗi, 124 test đạt, gồm năm ca bổ sung trong `test/assistant_errors_test.dart`. |

Chạy từ thư mục gốc với môi trường phát triển đã cài đặt và PostgreSQL, Redis dành riêng cho kiểm thử. Chỉ cho phép đặt lại dữ liệu trên cơ sở dữ liệu thử nghiệm.

```sh
make check-content
cd backend
python -m pytest -q tests/contract tests/integration/discovery/test_content_events.py
python -m pytest -q -m "not nfr" tests/integration/content
python -m pytest -q -m "not nfr"
python -m pytest -q -m nfr tests/integration/content/test_content_nfr_http.py
```

Với bản Flutter có thay đổi #83, chạy `flutter analyze` và `flutter test` trong `app`. Các lệnh trên không thay thế các ca ngắt dịch vụ và kiểm tra qua Edge ở mục 2 và 3.
