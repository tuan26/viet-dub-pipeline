# Plan
- `youtube.py`: OAuth (PKCE), lưu kênh, tải lên theo phần có thể nối lại. Chỉ dùng thư viện chuẩn.
- `auto/publishing.py`: soạn tiêu đề, mô tả; xếp hàng; worker chạy hàng đợi.
- Bảng `uploads` (phiên bản 5). Địa chỉ phiên tải lên được ghi trước khi gửi dữ liệu, nên worker khác tiếp tục được mà không tạo video mới.
  Phiên hết hạn giữa chừng thì dừng và nhờ người kiểm tra YouTube Studio.
