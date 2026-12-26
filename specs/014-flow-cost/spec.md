# Trang Quy trình và tiền AI
- Trang **Quy trình** liệt kê mọi bước từ tìm video đến đăng YouTube: tự động, cần người, đang tắt hay còn thiếu gì; đang có bao nhiêu video; tiền AI 30 ngày qua.
- Trang của từng video cho thấy tiền AI từng công đoạn, của mọi ngôn ngữ, và tổng.
- Số token lấy từ câu trả lời của dịch vụ, không ước tính. Tiền = token × bảng giá, ghi lại theo giá lúc gọi.
- Model không có trong bảng giá thì ghi "chưa có giá", không coi là 0đ. Bảng giá và tỉ giá sửa được ở `[cost]`.
- Ghi chi phí lỗi thì không được làm hỏng việc đang chạy.
