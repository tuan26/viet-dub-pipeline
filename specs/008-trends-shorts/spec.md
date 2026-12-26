# Feature Specification: Quét kênh thịnh hành và cắt Short

**Feature Branch**: `008-trends-shorts` | **Created**: 2026-12-26 | **Status**: Implemented (xem tasks.md về phần chưa chạy thật)

## Mục tiêu
Biết chủ đề và kiểu kênh nào đang được xem nhiều, rồi tạo Short dọc 9:16 từ video mình có quyền dùng.

## User Stories
1. **(P1) Quét xu hướng** — Nhập chủ đề, nhận danh sách kênh đang có video mới được xem nhiều, kèm nhịp đăng, độ dài, từ khoá hay gặp.
2. **(P1) Cắt Short** — Từ một video đã lồng tiếng (hoặc một file kèm khai báo quyền), tự chọn các đoạn nổi bật, xuất 9:16 có phụ đề.
3. **(P2) Dùng video Creative Commons** — Video CC-BY thấy khi quét đưa được vào hàng đợi, dừng ở "Chờ xác minh quyền".
4. **(P2) Tải YouTube ổn định** — Lỗi mạng khi dùng yt-dlp được thử lại thay vì làm hỏng video vĩnh viễn.

## Requirements
- **FR-001**: Quét chỉ đọc số liệu công khai qua YouTube Data API chính thức; không tải video của kênh được quét.
- **FR-002**: Chỉ video YouTube báo giấy phép Creative Commons mới đưa được vào hàng đợi, và vẫn cần quản trị viên xác nhận quyền.
- **FR-003**: Không suy đoán doanh thu. API không cho biết kênh có bật kiếm tiền hay không; hệ thống chỉ hiện số liệu công khai.
- **FR-004**: Báo cáo quét bị xoá sau 30 ngày (chính sách lưu dữ liệu của YouTube API).
- **FR-005**: Cắt Short cần quyền như lồng tiếng. Với giấy phép `licensed` phải xác nhận thêm rằng văn bản cho phép bao gồm cắt ngắn.
- **FR-006**: Việc cắt do worker làm, từ video đã lồng tiếng và kiểm tra xong (spec 009 bỏ điều kiện "Đã duyệt"); Short của bản chưa duyệt là bản nháp.
- **FR-007**: Mỗi Short có file mô tả kèm tiêu đề gợi ý và ghi công.
- **FR-008**: Chọn đoạn chạy được không cần AI; có AI thì AI chọn trong các đoạn ứng viên và đặt tiêu đề.
- **FR-009**: Không tự đăng lên nền tảng nào.

## Ngoài phạm vi
Tải hoặc cắt lại video của kênh khác khi chưa được phép; tự đăng; thumbnail; bám theo khuôn mặt khi cắt khung.
