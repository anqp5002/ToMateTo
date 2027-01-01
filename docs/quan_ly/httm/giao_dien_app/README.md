# ToMateTo · Một món cho bữa này

**Đề tài nhóm 34**

Xây dựng hệ thống thông minh hỗ trợ cá nhân hóa trải nghiệm ẩm thực dựa trên phân tích ngữ nghĩa và khẩu vị người dùng

## Cùng một người, hai thời điểm

| Trước khi lưu | Sau khi lưu cánh gà chiên giòn và tải lại | Khi người dùng mở lý do |
| --- | --- | --- |
| [![Món đầu là salad](Truoc_khi_luu.png)](Truoc_khi_luu.png) | [![Món đầu là gà nướng da giòn](Bang_tin.png)](Bang_tin.png) | [![Mức khớp và cách ẩn món](Ly_do.png)](Ly_do.png) |

Ban đầu, salad trứng và rau củ đứng đầu với 94/100. Người dùng lưu cánh gà chiên giòn. Khi tải lại, họ thấy gà nướng da giòn với 91/100. Món mới giữ được độ giòn mà đổi cách chế biến. Điểm của từng bài và hồ sơ khẩu vị vẫn giữ nguyên.

**“Món này cũng giòn như món bạn vừa lưu”** là toàn bộ lời giải thích trên bảng tin. Dấu ba chấm mở điểm khớp và các vị đã so sánh. Người dùng có thể đổi món, ẩn bài, hoàn tác hoặc tắt gợi ý theo hoạt động gần đây.

Ảnh do Flutter dựng từ dữ liệu minh họa ở kích thước 390 × 844 dp. Lượt lưu được mô phỏng tại đầu vào của bộ chọn món, sau đó bài kiểm thử kéo để tải lại bảng tin. Các điểm số dùng để giải thích hành vi giao diện, chưa đo hiệu quả trên người dùng thật.

## Hành động nào thay đổi điều gì

| Hành động | Ứng dụng phản hồi |
| --- | --- |
| Chỉ lướt qua một bài | Giữ nguyên hồ sơ khẩu vị. Lượt hiển thị riêng lẻ không đủ để kết luận người dùng đã ăn hay thích món |
| Tìm món hoặc lưu bài | Xét tối đa một món có điểm gần với món dẫn đầu cho lần tải tiếp theo |
| Chọn **Xem công thức** | Ưu tiên bài có công thức. Mở ảnh đơn thuần không kích hoạt ý định nấu |
| Mở một bài từ danh sách quán gần bạn | Ưu tiên bài gắn quán. Mở quán chưa xác nhận người dùng đã đến ăn |
| Chọn vị riêng cho bữa này | Ghi đè tạm thời theo từng vị. Lưu mặc định cần bước xác nhận riêng |
| Bấm **Hợp vị** hoặc **Chưa hợp** | Gửi đánh giá mức phù hợp của đề xuất |
| Chọn **Chấm vị sau khi ăn** | Gửi mức người dùng thực sự cảm nhận theo từng vị, tách biệt với việc thích hay không thích |

| Chọn vị cho một bữa | Khẩu vị đã lưu |
| --- | --- |
| [![Thang vị riêng cho bữa](Bua_nay.png)](Bua_nay.png) | [![Khẩu vị mặc định](Khau_vi.png)](Khau_vi.png) |

| Gợi ý chỉnh món theo bước | Chấm vị sau khi ăn |
| --- | --- |
| [![Gợi ý chỉnh công thức](Cong_thuc.png)](Cong_thuc.png) | [![Chấm độ cay sau khi ăn](Cham_vi.png)](Cham_vi.png) |

## Hệ thống quyết định thế nào

1. **Phân tích ngữ nghĩa** vẫn do hệ thống hiện có phụ trách. Discovery đối chiếu mức cay, ngọt, mặn, chua, béo với hồ sơ và lựa chọn của bữa này. Máy chủ áp dụng quyền xem, ẩn bài, giới hạn vị và chính sách đa dạng.
2. **Chọn món nổi bật** chỉ xét bài máy chủ đã trả về. Khi thiếu vị, ứng dụng tính khoảng điểm có thể có theo trọng số và dùng cận dưới khi so sánh. Ví dụ, món có điểm ngọt hoàn hảo nhưng thiếu độ cay có thể chỉ đạt 43,75 nếu người dùng đặt cay ở mức 1 với trọng số 3 và ngọt có trọng số 1. Món có đủ dữ liệu đạt 90 được ưu tiên hơn.
3. **Xét bữa ăn hiện tại** bằng luật bổ sung trên thiết bị. Bộ chọn tạm giữ một số từ chỉ món, nguyên liệu hoặc cách chế biến từ tên món và truy vấn trong tối đa 20 phút. Nó bỏ qua một số dạng phủ định thường gặp. Đây là từ điển giới hạn, có thể bỏ sót cách nói khác. “Giòn” là đặc điểm để đổi món, tách riêng khỏi năm vị của mô hình.
4. **Giới hạn tác động** ở một vị trí trong tab Hợp khẩu vị. Chỉ xét 10 lựa chọn đầu sau khi lọc và gộp trùng tên. Món dẫn đầu và ứng viên phải có cùng các vị đã so sánh, đủ bằng chứng SUPPORTED, đạt ít nhất 75/100 và chênh không quá 5 điểm. Đây là ngưỡng thử nghiệm. Khi máy chủ chưa duyệt ngưỡng bằng chứng, giao diện tránh khẳng định món hợp gu. Mới nhất và Đang nổi giữ thứ tự riêng.
5. **Quyền kiểm soát** nằm ở Chọn vị. Tắt gợi ý gần đây xóa tín hiệu và trả về thứ tự mặc định. Đổi tài khoản, kết thúc bữa, đặt lại vị hoặc ẩn món đều hủy tín hiệu tạm. Bộ chọn này không lưu câu tìm kiếm nguyên văn và không tự ghi sở thích dài hạn.

## Kiểm chứng và giới hạn

Mã Flutter nằm trong thư mục `app`. Xem `meal_ranking.dart`, `meal_trail.dart`, `today_pick.dart` và `taste_feed_controller.dart` trong `lib/features/taste`. Ảnh dựng bằng `test/features/taste/qa_meal_preview.dart`. Hai biến cấu hình `MEAL_PHOTOS` và `MEAL_OUTPUT` lần lượt chỉ thư mục ảnh JPG đặt tên theo mã ảnh và thư mục xuất PNG.

Lệnh `dart analyze lib test/features/taste` không phát hiện lỗi. Các tình huống kiểm thử gồm chữ 200% trên bề rộng 320 dp, mức 0 khác bỏ qua, đổi một vị vẫn giữ giới hạn khác, tắt gợi ý, chuyển tài khoản và tín hiệu hết hạn. Chưa kiểm thử toàn bộ luồng khẩu vị trên thiết bị Android có kết nối máy chủ thật. Thứ tự sau khi đổi món nằm ở ứng dụng. Khi đo hiệu quả, cần ghi nhận đúng vị trí thực tế trên màn hình vì vị trí máy chủ trả về có thể khác. Chưa có kết luận về mức tăng độ chính xác hay thay đổi thói quen.

## Đóng gói Android cho nhóm

Dùng Flutter 3.47.9 và JDK 17. Chạy `flutter pub get` trong `app`. Bản release nhận đường dẫn kho khóa qua `TMT_KEYSTORE`, tên khóa qua `TMT_KEY_ALIAS`, mật khẩu qua `TMT_STORE_PASSWORD` và `TMT_KEY_PASSWORD`. Giữ các giá trị này ở máy đóng gói. Dùng cùng khóa với bản cài trước và chọn mã phiên bản lớn hơn.

```powershell
flutter build apk --release --no-pub "--build-number=$env:TMT_BUILD_NUMBER" "--dart-define=GRAPHQL_URL=$env:GRAPHQL_URL"
```

Đặt `GRAPHQL_URL` bằng địa chỉ HTTPS của Edge, bao gồm `/graphql`. Bản Team yêu cầu truy cập mạng Tailscale của nhóm. Nếu máy chủ chưa có truy vấn khẩu vị, lần mở tự động sẽ quay về Mới nhất. Khi người dùng tự vào Hợp khẩu vị hoặc có bộ lọc đang bật, app báo tính năng chưa sẵn sàng và giữ lựa chọn.

Kiểm thử V3.3 dùng gói mô hình riêng. Đặt `TMT_TASTE_WORKDIR` trỏ tới thư mục retrain_60, `TMT_TASTE_MODEL_DIR` trỏ tới thư mục outputs/V33 và `TMT_TASTE_PYTHON` trỏ tới Python có thư viện ML. Chỉ bật kiểm thử gọi dịch vụ AI cục bộ khi chủ động cấu hình `TMT_TEST_FREELMAPI_KEY`.

## Tham khảo giao diện

Bố cục ảnh món, thanh tìm kiếm và màu nhấn tham khảo [Food Delivery App trên Figma](https://www.figma.com/design/Jte8wGsyI3vPMk9sWq3oTF/Food-Delivery-App--Community-?node-id=223-3474). Cách rút gọn nội dung, phân cấp chữ và giảm khung lồng nhau tham khảo [Impeccable](https://github.com/pbakaus/impeccable). Ứng dụng dùng Be Vietnam Pro có sẵn trong dự án.

Ảnh minh họa từ Unsplash gồm [gà nướng](https://images.unsplash.com/photo-1598103442097-8b74394b95c6), [salad](https://images.unsplash.com/photo-1546069901-ba9599a7e63c) và [gà chiên](https://images.unsplash.com/photo-1626645738196-c2a7c87a8f58). Ứng dụng thực tế dùng ảnh trong bài đăng.
