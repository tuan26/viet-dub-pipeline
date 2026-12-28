# Kế hoạch
`tiktok.py`: đăng nhập OAuth, gửi file, hỏi trạng thái, nén. `auto/clips.py`: cài đặt, cắt, mô tả, xếp hàng.
Dùng lại hàng đợi đăng (`uploads.channel = "tiktok"`) và bước cắt Short, nên không đổi cơ sở dữ liệu.
Mã lần gửi được giữ trong `uploads.session`: thử lại chỉ hỏi trạng thái, không gửi file lần nữa.
