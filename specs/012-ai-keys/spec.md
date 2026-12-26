# Trang khoá AI
Người dùng nhập khoá Gemini, DeepSeek, OpenAI trên dashboard thay vì đặt biến môi trường.

- Chỉ quản trị viên mở được trang. Khoá đã lưu không bao giờ hiện lại, chỉ thấy 4 ký tự cuối.
- Lưu thì thử khoá trước: dịch vụ từ chối thì không lưu; lỗi khác (hết tiền, mất mạng) vẫn lưu và báo rõ.
- Worker dùng khoá mới ở video kế tiếp, không cần khởi động lại.
- Khoá lưu trên trang được ưu tiên hơn biến môi trường; xoá đi thì quay về biến môi trường.
- Khoá không vào nhật ký, thông báo lỗi, cơ sở dữ liệu hay `pipeline.toml`.
