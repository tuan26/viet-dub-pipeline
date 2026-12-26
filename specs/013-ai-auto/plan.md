# Kế hoạch
`ChatConfig.from_preset("auto")` trả về `AutoChat` có cùng hàm `chat`, nên nơi gọi không đổi. Worker gắn `translate.on_switch` để ghi sự kiện.
Mặc định khi không khai báo vẫn là `ollama`, để bản cũ không bỗng gửi dữ liệu ra ngoài.
