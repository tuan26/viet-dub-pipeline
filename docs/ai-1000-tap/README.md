# Kế hoạch 1000 tập về AI

`danh-sach-1000-tap.csv` (mở được bằng Excel): 20 loạt bài, mỗi loạt 50 tập. Mỗi dòng có tên tập, điều người xem nhận được, kiểu làm và trạng thái kịch bản.

| Cột | Nghĩa |
|---|---|
| Chặng | Thứ tự nên làm, từ 1 tới 10, mỗi chặng ghép hai loạt |
| Kiểu làm | *Quay màn hình thật*: phải mở công cụ làm thật và chụp màn hình trước khi viết kịch bản. *Hoạt hình*: không cần |
| Kịch bản | *Có kịch bản*: nằm trong `src/vietdub/stick/stories/`, chọn ở trang **Chủ đề** là dựng phim được. *Chưa viết*: mới có tên tập |
| Tệp mẫu n8n | Quy trình cho người xem tải, trong `templates/n8n/` và `templates/agent/` |

Viết thêm một tập: tạo `stories/<tiền tố>-<số 3 chữ số>-<tên>.txt` với dòng `series: Tên loạt bài | số`. Số trong một loạt phải liền nhau.
Ảnh chụp màn hình để ở `src/vietdub/stick/shots/` và gọi bằng `view "tên ảnh"`; cách viết ghi ở đầu `src/vietdub/stick/film.py`.

Nguyên tắc nội dung: làm thật trước khi kể, dữ liệu mẫu đều là giả, không hứa kiếm tiền, nói cả chỗ còn dở, chỗ quan trọng phải có cách kiểm tra lại.
