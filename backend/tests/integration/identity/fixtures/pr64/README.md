# Fixture kiểm thử Identity từ PR #64

Ba JSON Schema sự kiện và hai response mẫu được sao từ [PR #64 tại commit fe3c3c6](https://github.com/anqp5002/ToMateTo/tree/fe3c3c6dc0ce05b99e3ae026bdef32530d8f442e/contracts) để nhánh Identity có thể chạy kiểm thử riêng trước khi ghép. Khi hợp đồng vào nhánh cơ sở, dùng trực tiếp các file trong `contracts/`. Response mẫu media dùng ID minh họa `m1`. Fake giữ nguyên URL mẫu và ánh xạ ID minh họa sang UUID để tương thích với kiểu cột hiện tại của Identity.
