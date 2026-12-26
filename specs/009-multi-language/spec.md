# Feature Specification: Lồng tiếng nhiều ngôn ngữ (Việt, Anh, Nhật)

**Feature Branch**: `009-multi-language` | **Created**: 2026-12-26 | **Status**: Implemented (xem tasks.md về phần chưa chạy thật)

## Mục tiêu
Từ một video, có bản tiếng Việt, tiếng Anh và tiếng Nhật kèm Short, sẵn sàng để đăng YouTube.

## Requirements
- **FR-001**: Bản tiếng Việt là bản chính và giữ nguyên cách hoạt động.
- **FR-002**: Bản ngôn ngữ khác dịch từ lời thoại gốc, dùng lại kết quả nhận dạng, tách nhạc và người nói của bản chính.
- **FR-003**: Mỗi bản là một mục riêng: kiểm tra, sửa câu, chọn giọng, duyệt, cắt Short độc lập.
- **FR-004**: Không lồng tiếng sang đúng ngôn ngữ gốc của video.
- **FR-005**: Chuỗi tự động (`extra_languages`, `[shorts] auto`) chạy ngay sau bước kiểm tra, không chờ duyệt. Mọi kết quả là bản nháp
  tới khi người duyệt chấp nhận; bước xác minh quyền trước khi tải vẫn bắt buộc.
- **FR-009**: Mỗi bước để lại file tải được: video gốc, phụ đề lời gốc, và với mỗi ngôn ngữ một video dài, phụ đề, ghi công, các Short.
- **FR-006**: Video dùng theo văn bản cho phép (`licensed`) không vào chuỗi tự động; phải xác nhận văn bản bao gồm ngôn ngữ mới.
- **FR-007**: Thư mục kết quả của ngôn ngữ này không bao giờ được dùng lại cho ngôn ngữ khác.
- **FR-008**: Ghi công được viết bằng ngôn ngữ của bản đó.

## Quyết định
Mỗi bản là một dòng `videos` riêng (cột `target`, `parent`) thay vì thêm trạng thái con, nên hàng đợi, trang duyệt, lịch
sử và cắt Short dùng lại được nguyên vẹn. File `glossary` chứa xưng hô tiếng Việt nên chỉ dùng cho bản tiếng Việt.

## Ngoài phạm vi
Đăng tự động lên YouTube (cần ứng dụng Google và OAuth của chủ kênh); Piper cho tiếng Anh, Nhật.
