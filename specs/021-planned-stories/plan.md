# Cách làm
- `stick/stories/*.txt`: thêm `tags:` và `short: 21-26 | chữ / trên hình | tiêu đề`.
- `shorts.make(marked=...)`: dùng đoạn đã đánh dấu thay cho tìm đoạn; `Clip.heading` là chữ phía trên hình.
- `auto/planned.py`: lưu lịch trong bảng settings (`plan:{video}`), chọn giờ, xếp hàng đăng. Gọi từ `publishing.after_approval` và sau khi cắt Short.
- `publishing._finish`: điền link phim và dời giờ đã trễ ngay trước khi tải.
