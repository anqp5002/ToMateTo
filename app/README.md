# ToMateTo Flutter

Khung Android/web cho WP41-S8.1. Giao diện kiểm tra kết nối là màn tạm của S8. Các route tài khoản và nội dung là điểm nối để bổ sung màn thật ở các sprint sau.

```shell
flutter pub get
flutter analyze
flutter test
flutter run -d chrome --dart-define=GRAPHQL_URL=http://localhost:8000/graphql
```

Đặt GRAPHQL_URL theo môi trường chạy. Trình duyệt cần CORS được API cho phép khi khác origin. Màn kiểm tra dùng query feed công khai qua View → Controller → Repository → Transport. Test transport dùng token giả trong MemorySessionStore để kiểm việc đọc token ở từng request. Test fixture không dùng token trong môi trường thật.

Nếu thử trên Android Emulator, dùng địa chỉ máy host của emulator và cấu hình debug phù hợp khi gọi HTTP cục bộ. Dùng HTTPS với API công khai.

## Luồng tài khoản S9

Flutter cần endpoint `/graphql` của backend S9 và một PostgreSQL dev đã có schema
tài khoản/bộ sưu tập. Backend dùng `DATABASE_URL`, `JWT_SECRET`, `OTP_PEPPER`
và danh sách origin web trong `CORS_ORIGINS` (vd. `http://localhost:8080,http://127.0.0.1:8080`). Xem README gốc để chuẩn bị môi trường.

```powershell
flutter run -d chrome --web-port=8080 --dart-define=GRAPHQL_URL=http://localhost:8000/graphql
```

Trên Android Emulator, dùng `http://10.0.2.2:8000/graphql` với bản debug. Lấy liên kết
**Đăng nhập** ở đầu trang, chuyển qua **Tạo tài khoản**, nhập thông tin và gửi.
Sau khi gửi đăng ký, nhập OTP từ email để mở phiên. Thử đăng xuất, đăng nhập sai mật khẩu và kiểm tra
email vẫn còn trong form. Khi mất mạng lúc đăng xuất, app cho phép thử lại hoặc chỉ
kết thúc phiên trên thiết bị.

Khi cấu hình GraphQL, route /posts/:id tải màn chi tiết bài từ Content.
Query feed và post dùng cùng endpoint với Identity. Các màn hồ sơ, bộ sưu tập
và thao tác thích/lưu phụ thuộc vào PR Social #55.

Phiên mới có access token 15 phút và refresh token tối đa 14 ngày. Flutter tự
làm mới phiên khi API cần token. Web giữ phiên trong bộ nhớ, còn mobile dùng
kho bảo mật của nền tảng. Bản mobile phát hành chỉ dùng HTTPS.
