# Plan
- `languages.py`: giọng, cách đo độ dài và nhận ra chữ sai ngôn ngữ.
- `auto/versions.py`: tạo bản ngôn ngữ khác, chép lại kết quả dùng chung (`seed`), nối bước tiếp theo (`chain`).
- `orchestrator.check` gọi `chain` trước khi nhả video, nên trạng thái và hàng đợi Short được ghi cùng lúc; chạy lại không tạo trùng.
- Cơ sở dữ liệu phiên bản 4: cột `target`, `parent`.
