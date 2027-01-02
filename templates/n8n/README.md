# Tệp mẫu của loạt bài "n8n từ số 0"

Mỗi tệp là quy trình của một tập (số trong tên tệp là số tập; có chữ `a`, `b` là tập đó có hai quy trình, nhập `a` trước). Mọi tên, số điện thoại và đơn hàng bên trong đều là giả.
Đã nhập và chạy thử trên n8n 2.50.24, trừ bước ghi vào Google Sheets của tập 32 (cần tài khoản Google thật). Phần email được thử với một hộp thư giả lập, chưa thử với Gmail.

Cách dùng: mở n8n, tạo quy trình mới, bấm **…** cạnh tên quy trình, chọn **Import**, rồi chọn tệp.

- Tập 15, 16, 17 và 21 cần một bảng dữ liệu (Data table) tên `khach_dat_banh` với bốn cột kiểu chữ: `ten`, `dien_thoai`, `mon`, `ngay_lay`.
  Tạo bảng trước khi bấm chạy. Tập 16 chỉ cách tạo.
- Tập 13 cố ý để múi giờ New York cho thấy lỗi; tập đó chỉ cách đổi về `Asia/Ho_Chi_Minh`.
- Sáu phiếu (tập 14, 15, 17, 21, 33, 38) dùng chung địa chỉ `miu-dat-banh`. Mỗi lúc chỉ Publish một quy trình trong số này, hoặc đổi địa chỉ trước.
- Tập 30, 31, 33, 34, 35, 41 cần hộp thư: trong tệp không có mật khẩu của ai, bạn tự chọn credential ở nút email và **đổi địa chỉ nhận thành của chính mình** trước khi bấm chạy.
- Tập 31 và 41: chạy tệp `a` một lần để tạo sổ (`lich_hen`, `so_yeu_cau`), rồi mới dùng tệp `b`.
- Tập 34: sửa đường dẫn trong nút "Cất vào thư mục" cho đúng máy bạn (Windows: `C:\Users\TênBạn\.n8n-files\hoa-don\`) và tạo sẵn thư mục đó. Từ bản 2, n8n chỉ cho ghi tệp vào thư mục `.n8n-files`.
- Tập 35: trong Settings của quy trình `b`, chọn `a` ở dòng Error Workflow, rồi Publish cả hai.
- Tập 39: mở nút "Nhờ quy trình con" của tệp `b`, chọn lại quy trình `a` vừa nhập.
- Các tập 29, 36 và 42 đến 50 không có tệp riêng.
