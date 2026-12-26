# Feature Specification: Đăng video đã duyệt lên YouTube

**Feature Branch**: `010-youtube-publish` | **Created**: 2026-12-26 | **Status**: Implemented (chưa thử với tài khoản Google thật)

## Requirements
- **FR-001**: Chỉ bản "Đã duyệt" được đăng; file bị xuất lại sau khi xếp hàng thì không đăng.
- **FR-002**: Dùng YouTube Data API chính thức và OAuth của chủ kênh. Khoá ứng dụng lấy từ biến môi trường; mã truy cập kênh lưu trong
  thư viện, chỉ chủ máy đọc được, không hiện trên giao diện hay nhật ký.
- **FR-003**: Mặc định đăng ở chế độ riêng tư. Có thể chọn không công khai, công khai, hoặc hẹn giờ.
- **FR-004**: Người đăng phải khai báo video có dành cho trẻ em hay không, và có nội dung do AI tạo hay không (mặc định: có).
- **FR-005**: Không đăng trùng: cùng một file chỉ đăng lại khi người dùng xác nhận; đứt mạng thì tải tiếp phần còn lại, không tạo video thứ hai.
- **FR-006**: Mỗi ngôn ngữ gắn được với một kênh.
- **FR-007**: Ghi công luôn nằm trong mô tả.
- **FR-008**: Video dùng theo văn bản cho phép cần xác nhận văn bản bao gồm phát hành trên YouTube.
- **FR-009**: `[youtube] auto = true` tự xếp hàng video dài và Short có sẵn ngay khi người duyệt chấp nhận. Mặc định tắt.
- **FR-010**: Hết hạn mức của YouTube thì chờ rồi thử lại, không tính là lỗi.

## Căn cứ (tra ngày 2026-12-26)
- Hạn mức 100 lượt tải lên mỗi ngày cho một dự án: https://developers.google.com/youtube/data/reference/rest/v3/videos/insert
- Từ 2026-11-02 dự án chưa xác minh không còn bị ép về riêng tư: https://developers.google.com/youtube/data/revision_history
- Ứng dụng ở chế độ Testing: kết nối hết hạn sau 7 ngày: https://developers.google.com/identity/protocols/oauth2
- Khai báo nội dung AI: https://support.google.com/youtube/answer/14328491

## Ngoài phạm vi
Tải phụ đề, ảnh bìa, nhiều track âm thanh trên một video; Facebook, TikTok.
