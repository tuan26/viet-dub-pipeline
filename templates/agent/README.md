# Tệp mẫu của loạt bài "Xây AI Agent đầu tiên"

Mỗi tệp là quy trình của một tập, số trong tên tệp là số tập. Tập nào có chữ `a`, `b`, `c` thì nhập theo thứ tự đó. Mọi tên, số điện thoại, đơn hàng bên trong đều là giả, và không có khóa hay mật khẩu của ai.

Đã nhập và chạy thử trên n8n 2.50.24 với bộ não `qwen3.5:4b` chạy bằng Ollama ngay trong máy. Chưa thử với Gmail, Google hay não của hãng khác.

## Cách dùng

1. Mở n8n, tạo quy trình mới, bấm **…** cạnh tên quy trình, chọn **Import**, rồi chọn tệp.
2. Bấm vào nút **Não**, chọn kết nối của bạn. Muốn dùng đúng não của loạt bài thì cài Ollama rồi chạy `ollama run qwen3.5:4b`. Muốn dùng não khác thì xóa nút Não, gắn nút của hãng bạn chọn vào chỗ đó.
3. Nút email: chọn hộp thư của bạn và **đổi địa chỉ nhận thành của chính mình** trước khi bấm chạy.

## Tập nào cần làm trước việc gì

- Tập 1, 8, 9, 35: chạy `agent-01-a` một lần để có sổ giờ hẹn.
- Tập 11, 20, 41: chạy tệp `a` của tập đó một lần để có sổ.
- Tập 39 và 42: chạy `agent-39-0` một lần để có sổ thử. Bản `39-a` xóa thật trong sổ này, nên đừng trỏ nó vào sổ thật.
- Tập 18, 31, 38 đọc mấy trang giả nằm trong máy. Mở cửa sổ lệnh ở thư mục này, chạy `python trang-mau.py`, để cửa sổ đó mở. Ra mạng thật thì thay công cụ `tim_tin` bằng dịch vụ tìm kiếm của bạn.
- Tập 25: nhập `a`, bấm **Publish** cho nó, rồi mở nút `tinh_phi_giao` trong tệp `b` và chọn lại quy trình `a`.
- Tập 26: nhập `a`, bấm **Publish**, rồi mới dùng `b`. Ổ cắm này không có khóa, chỉ dùng trong máy. Đưa lên mạng thì phải đặt khóa ở mục Authentication.
- Tập 34: não phải đọc được ảnh (trang giới thiệu mô hình có chữ `vision`).
- Tập 35: cần một dịch vụ chép tiếng nói thành chữ. Đổi địa chỉ trong nút "Nghe và chép ra chữ" thành của dịch vụ bạn dùng.
- Tập 43: nút trong thư mở về n8n của bạn, nên gửi cho khách thật thì n8n phải có địa chỉ trên mạng.
- Tập 46: hai nút Não phải dùng hai kết nối khác nhau thì mới có dự phòng.

Các tập có bản "đã sửa" (9b, 11c, 20c, 23b, 36b) giữ lại cả bản cũ, để bạn thấy nó hỏng thế nào.
Tập 44 dùng tệp của tập 45. Các tập 2, 3, 5, 28, 29, 30, 47 đến 50 không có tệp riêng.
