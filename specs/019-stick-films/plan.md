# Kế hoạch
`stick/figure.py` vẽ người và biểu tượng, `stick/scenes.py` vẽ bối cảnh, `stick/music.py` tạo nhạc, `stick/film.py` đọc kịch bản và dựng.
Lời đọc xếp bằng `create.lay_out`, nên `work/segments.json` giống video tự tạo và pipeline không đổi.
Phim chia khúc, mỗi khúc vẽ trong một tiến trình riêng; khúc đã xong được giữ lại khi chạy tiếp.
