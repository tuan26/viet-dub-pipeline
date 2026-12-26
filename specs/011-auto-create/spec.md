# Feature Specification: Tự chọn chủ đề và tự tạo video khi hết nguồn

**Feature Branch**: `011-auto-create` | **Created**: 2026-12-26 | **Status**: Implemented (chưa chạy với AI, giọng đọc và ảnh thật)

## Requirements
- **FR-001**: Khi bật, nếu trong `after_hours` giờ không có video dùng được và hàng đợi trống, worker tự tạo một video; tối đa `per_week` video
  trong 7 ngày. Video chờ xác minh quyền không tính là dùng được.
- **FR-002**: Chủ đề do AI chọn theo `theme` và số liệu xu hướng (nếu có `YOUTUBE_API_KEY`), không trùng chủ đề đã làm. Người dùng có thể tự
  nhập chủ đề. Không chọn chủ đề sức khoẻ, tài chính, chính trị, tội phạm, thảm hoạ, người đang sống.
- **FR-003**: Kịch bản phải dựa trên một bài Wikipedia; không có bài đủ dài thì đổi chủ đề. Câu có con số không nằm trong bài bị loại.
- **FR-004**: Ảnh lấy từ Wikimedia Commons, chỉ CC0, phạm vi công cộng, CC-BY; phần thiếu ảnh dùng lại ảnh của phần khác, không có ảnh nào thì dừng. Không in chữ lên hình vì mọi ngôn ngữ dùng chung.
- **FR-005**: Nguồn tham khảo và từng ảnh được ghi công trong mô tả; luôn khai báo nội dung AI khi đăng.
- **FR-006**: Video tự tạo đi tiếp chuỗi có sẵn: kiểm tra, bản Anh và Nhật, Short, duyệt, đăng video dài và Short.
- **FR-007**: Đứt giữa chừng thì làm tiếp từ kịch bản và giọng đọc đã có.

## Quyết định
Video tự tạo là một dòng `videos` với nguồn `created`; bước "tải" được thay bằng bước dựng hình. Lời dẫn được ghi thẳng vào
`segments.json`, nên không cần nhận dạng hay dịch cho bản tiếng Việt.

## Ngoài phạm vi
Video do AI sinh hình chuyển động, nhạc nền, ảnh bìa.
