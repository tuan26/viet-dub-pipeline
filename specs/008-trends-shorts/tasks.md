# Tasks

"(test)" là chỉ có test tự động với dữ liệu giả.

- [x] T001 yt-dlp: phân biệt lỗi tạm thời và lỗi vĩnh viễn (test)
- [x] T002 `ingest/trends.py`, `vietdub trends`: quét, xếp hạng, lưu, tự xoá sau 30 ngày (test; API thật mới chỉ thử với khoá sai)
- [x] T003 `shorts.py`, `vietdub shorts`: chọn đoạn, xuất 9:16, phụ đề, ghi công (ffmpeg thật, video tổng hợp)
- [x] T004 Hàng đợi cắt Short, nâng cấp cơ sở dữ liệu lên v3 (SQLite và PostgreSQL 16 thật)
- [x] T005 Trang Xu hướng và khối Short trên dashboard (test, đã xem bằng trình duyệt với dữ liệu giả)
- [ ] T006 Quét thật với `YOUTUBE_API_KEY`
- [ ] T007 Tải một video YouTube Creative Commons thật bằng yt-dlp
- [ ] T008 Cắt Short từ một video thật và người xem đánh giá đoạn được chọn
- [ ] T009 AI chọn đoạn với Ollama/Gemini thật
