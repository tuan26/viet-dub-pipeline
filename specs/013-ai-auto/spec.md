# Tự chọn dịch vụ AI
`translator = "auto"`: lưu khoá của dịch vụ nào cũng chạy, không phải sửa cấu hình.

- Thứ tự: DeepSeek, OpenAI, Gemini. Bỏ qua dịch vụ chưa có khoá.
- Dịch vụ đang dùng bị lỗi (khoá sai, hết tiền, mất mạng) thì chuyển sang dịch vụ kế tiếp cho hết việc đó, và ghi lại lý do trong Lịch sử.
  Việc sau lại bắt đầu từ dịch vụ ưu tiên nhất.
- Mọi dịch vụ đều lỗi thì báo lý do của từng cái; có lỗi tạm thời thì máy tự thử lại.
- Ghi tên một dịch vụ cụ thể thì chỉ dùng đúng dịch vụ đó, vì lời thoại không được gửi đi nơi người dùng không chọn.
- `model` và `base_url` thuộc về một dịch vụ nên không đi cùng `auto`.
