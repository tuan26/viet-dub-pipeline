# Plan

- `ingest/trends.py`: gọi `search`/`videos`/`channels`/`playlistItems` (khoá `YOUTUBE_API_KEY`, gửi bằng header), gộp theo kênh, lưu JSON ở `library/trends/`.
- `shorts.py`: tạo cửa sổ ứng viên theo ranh giới câu thoại, chấm điểm (mật độ lời thoại, âm lượng, câu mở đầu), chọn đoạn không chồng nhau, xuất bằng ffmpeg.
- `auto/store.py` v3: cột `shorts*` là hàng đợi riêng, không thêm trạng thái mới vào vòng đời video.
- Web: trang `/trends`, khối "Short" ở trang chi tiết video.

## Quyết định
| Vấn đề | Chọn | Lý do |
|---|---|---|
| Xếp hạng kênh | Lượt xem của video mới, chia theo ngày | Giải thích được, không dùng điểm tổng hợp khó hiểu |
| Khung 9:16 | Nền mờ (mặc định) hoặc cắt giữa | Không mất nội dung ở hai bên |
| AI chọn đoạn | Chỉ chọn trong ứng viên | Model nhỏ có ngữ cảnh ngắn; mốc thời gian luôn hợp lệ |
| Nhận biết Short | Video dài tối đa 180 giây | API không có trường đánh dấu Short, nên đây là ước lượng |
