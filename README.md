# vietdub

Tự động lồng tiếng Việt (và Anh, Nhật) cho video bằng công cụ mã nguồn mở và miễn phí:
nhận dạng lời thoại → dịch → tạo giọng đọc → khớp thời lượng → trộn tiếng.

Dự án được xây theo quy trình [spec-kit](https://github.com/github/spec-kit):
nguyên tắc ở `.specify/memory/constitution.md`, đặc tả và kế hoạch ở `specs/`.

## Cài đặt

Cần Python ≥ 3.10 và FFmpeg.

```bash
pip install -e '.[asr,tts]'
```

Thêm `separate` nếu muốn giữ nhạc nền bằng Demucs (nên có GPU).

## Dùng

Video có lời thoại tiếng Trung, dịch bằng Ollama chạy trên máy, đọc bằng edge-tts:

```bash
vietdub run phim.mp4 --lang zh --license cc-by --source "https://..." --attribution "Tên tác giả"
```

Đã có phụ đề tiếng Việt, chỉ cần lồng tiếng:

```bash
vietdub run phim.mp4 --srt phim.vi.srt --translator none --license owned --source "video của tôi"
```

Kết quả nằm trong `out/`: `phim.vi.mp4`, `phim.vi.srt`, `CREDITS.txt`, `report.json`.
Chạy lại lệnh cũ sẽ tiếp tục từ bước dang dở; sửa bản dịch trong `out/work/segments.json`,
xoá `out/work/clips/` rồi chạy lại để đọc lại theo bản đã sửa.

| Bước | Lựa chọn | Tuỳ chọn |
|---|---|---|
| Nhận dạng lời thoại | faster-whisper, hoặc phụ đề có sẵn | `--asr-model`, `--srt` |
| Dịch | Ollama (máy mình), Gemini (`GEMINI_API_KEY`), DeepSeek (`DEEPSEEK_API_KEY`), OpenAI (`OPENAI_API_KEY`), endpoint OpenAI-compatible bất kỳ | `--translator`, `--model`, `--base-url`, `--glossary` |
| Giọng đọc | edge-tts (online), Piper (offline), beep (chạy thử) | `--tts`, `--voice` |
| Nhạc nền | hạ nhỏ tiếng gốc, hoặc Demucs tách giọng | `--separate` |

## Nhiều nhân vật, nhạc nền

```bash
pip install -e '.[asr,tts,speakers,separate]'
```

Tải model người nói (26 MB) về thư mục `models/`:

```bash
curl -L -o models/3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/main/3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx
```

```bash
vietdub run phim.mp4 --lang en --separate --asr-model medium --speakers --review --license cc-by --source "https://..." --attribution "Tác giả"
```

- `--speakers` gán mỗi người nói một giọng; thêm số (`--speakers 2`) nếu biết số nhân vật.
- `--review` dừng trước khi tạo giọng và ghi `out/work/review/`: nghe các file `.wav`, sửa cột `speaker` trong
  `lines.tsv`, điền `gender` hoặc `voice` cho từng người trong `cast.json`, đặt `"reviewed": true`, rồi chạy lại đúng lệnh đó.
- Không có `--review` thì máy tự gán vai và chọn giọng theo gợi ý từ cao độ; báo cáo ghi rõ là chưa có người duyệt.
- `--separate` dùng Demucs bỏ giọng gốc, giữ nhạc và hiệu ứng, và giúp nhận dạng lời thoại tốt hơn.

Gán vai tự động đúng khoảng 89% số câu trên ba clip thử (nhãn nháp, chưa được người nghe xác nhận), nên nên dùng
`--review` trước khi phát hành. Số đo: `docs/evaluation-2026-11-12.md` và `docs/quality-evaluation.md`.
Model dịch mặc định là `gemma3:12b` (35/39 trên bộ test dịch, so với 18/39 của `qwen2.5:7b`); cần khoảng 14 GB RAM.

## Dashboard web và luồng tự động

```bash
pip install -e '.[all]'
```

```bash
vietdub serve --config pipeline.toml
```

Mở http://127.0.0.1:8800: lần đầu tạo tài khoản quản trị, sau đó mọi việc làm trên trình duyệt — thêm nguồn, xác nhận
quyền sử dụng, theo dõi worker, duyệt bản lồng tiếng (nghe từng câu, sửa bản dịch, người nói, giọng), xuất lại, duyệt bản
cuối và tải MP4. Hướng dẫn đầy đủ: `docs/INSTALL.md`.

| Trạng thái | Nghĩa |
|---|---|
| Chờ xác minh quyền | Nguồn chưa có căn cứ về quyền sử dụng; quản trị viên xác nhận từng video |
| Chờ tải / Chờ lồng tiếng / Chờ kiểm tra | Trong hàng đợi của worker |
| Cần duyệt | Kiểm tra tự động thấy điểm cần xem |
| Đạt kiểm tra — chờ duyệt | Qua mọi tiêu chí tự động, vẫn cần người duyệt |
| Đã duyệt | Người duyệt đã chấp nhận bản cuối |
| Lỗi | Không tự khắc phục được, hoặc đã thử lại đủ số lần |

Chỉ bản đã duyệt mới đăng được lên YouTube (xem bên dưới). Hiện trạng so với mục tiêu: `docs/roadmap-gap-analysis.md`.
Các lệnh `vietdub auto ...` vẫn dùng được cho máy chủ không có giao diện.

## Tự tìm và tải video

Cài thêm `pip install -e '.[ingest]'`. Có hai hướng, chi tiết ở `specs/003-licensed-ingest/quickstart.md`:

- **Nguồn giấy phép mở** — Internet Archive, Wikimedia Commons, YouTube Creative Commons. Chỉ giữ
  CC0, phạm vi công cộng, CC-BY, CC-BY-SA. Mục tìm được phải được bạn duyệt trước khi tải.
- **Kênh đã cấp phép** — khai báo kênh trong `sources.toml` kèm file bằng chứng cấp phép
  (mẫu: `docs/sources.example.toml`; mẫu thư xin phép: `docs/outreach/permission-request.md`).

```bash
vietdub ingest search archive "short film" --limit 10
```

```bash
vietdub ingest approve archive:<mã>
```

```bash
vietdub ingest sync
```

```bash
vietdub ingest fetch
```

```bash
vietdub batch --lang zh
```

Không có trình tải cho trang phim bất kỳ: video chỉ vào thư viện qua hai hướng trên.

## Quét kênh thịnh hành và cắt Short

Tạo khoá miễn phí (Google Cloud Console → bật YouTube Data API v3 → Credentials → Create API key), rồi đặt biến môi
trường `YOUTUBE_API_KEY`.

```bash
vietdub trends "nấu ăn" --days 30
```

Bảng xếp kênh theo lượt xem mỗi ngày của video mới, kèm nhịp đăng, độ dài và từ khoá hay gặp. Hệ thống chỉ đọc số liệu
công khai, không tải video của các kênh đó. YouTube không công khai kênh nào đang bật kiếm tiền.

Cắt Short từ video bạn có quyền dùng:

```bash
vietdub shorts phim.mp4 --srt phim.vi.srt --license owned --source "video của tôi" --count 5
```

Kết quả gồm `short_01.mp4` (1080×1920, có phụ đề) và `short_01.txt` (tiêu đề gợi ý, ghi công). Thêm `--ai ollama` để AI
chọn đoạn và đặt tiêu đề. Trên dashboard: trang **Xu hướng**, và nút **Cắt Short** ở video đã lồng tiếng.

Đăng lại video của người khác, hoặc cắt hàng loạt mà không thêm gì, dễ bị gậy bản quyền và bị tắt kiếm tiền. Nên thêm
bình luận, lồng tiếng hoặc biên tập của riêng bạn.

## Chuỗi tự động: Việt, Anh, Nhật, video dài và Short

Thêm vào `pipeline.toml`:

```toml
[dubbing]
extra_languages = ["en", "ja"]

[shorts]
auto = true
```

Worker tự làm hết: tải → lồng tiếng Việt → kiểm tra → bản Anh, Nhật → Short cho từng bản. Trang video có bảng **Kết quả từng
bước** để tải video gốc, phụ đề lời gốc, và với mỗi ngôn ngữ một video dài, phụ đề, ghi công, các Short. Đó là bản nháp: hãy
xem và duyệt từng bản trước khi đăng. Chuỗi vẫn dừng ở hai chỗ: video chưa xác minh quyền, và video dùng theo văn bản cho
phép (`licensed`), khi đó bạn xác nhận phạm vi cho phép rồi bấm nút. Video gốc đã là tiếng Anh hoặc Nhật thì bỏ qua bản đó.

Một file riêng lẻ:

```bash
vietdub run phim.mp4 --license owned --source "video của tôi" --to vi,en,ja --shorts 5
```

## Tìm video theo chủ đề

Trang **Chủ đề**: nhập chủ đề, hoặc để AI gợi ý theo lĩnh vực của kênh. Với mỗi chủ đề có hai cách:

- **Tìm video**: tìm trên YouTube (chỉ video Creative Commons), Wikimedia Commons và Internet Archive. Bấm lấy, kiểm tra giấy phép ở
  trang gốc rồi xác nhận quyền, máy mới tải và lồng tiếng. **Tự tìm chủ đề này mỗi ngày** thêm ba nguồn tìm kiếm chạy mỗi ngày.
- **Tự tạo video**: AI viết lời dẫn và ghép ảnh.

## Phim người que từ kịch bản có sẵn

Trang **Chủ đề** có danh sách kịch bản viết sẵn, chia thành các loạt bài đánh số (mỗi tập có 1 Short, robot Miu dẫn chuyện) và phim kể chuyện (khoảng 15 phút, 3 Short):

- **n8n từ số 0** (50 tập): dựng quy trình tự động, hình là màn hình n8n thật. Tệp mẫu cho người xem ở `templates/n8n/`.
- **Xây AI Agent đầu tiên** (50 tập): dựng trợ lý AI trong n8n, kể cả những lần nó làm hỏng. Tệp mẫu ở `templates/agent/`.
- **Sửa lỗi cùng Miu** (50 tập): gỡ rối khi dùng AI, Excel, Word và tự động hóa.
- **Khái niệm AI trong 3 phút** (50 tập) và **AI cho mọi người** (100 tập).

Danh sách 1000 tập của 20 loạt bài, để viết tiếp dần, ở `docs/ai-1000-tap/`.

Bấm **Chỉ làm video**: máy đọc lời, vẽ phim người que, thêm nhạc nền
tự tạo, rồi đi tiếp chuỗi như mọi video khác. Bước tạo phim không gọi AI nên không tốn tiền; dịch sang ngôn ngữ khác và viết tiêu đề thì có.
Cần `pip install -e '.[stick]'` (đã nằm trong `all`).

**Làm và lên lịch đăng**: chọn nhiều kịch bản, số phim mỗi ngày và khoảng giờ. Máy dựng từng phim, cắt Short ở những đoạn đã chọn sẵn, viết sẵn mô tả
có mốc thời gian. Bạn xem và bấm **Duyệt** từng phim; mỗi phim duyệt xong nhận giờ trống kế tiếp, được tải lên kênh tiếng Việt ở chế độ riêng tư và
YouTube tự công khai đúng giờ. Phim dài hơn 15 phút thì kênh phải xác minh số điện thoại trước (youtube.com/verify). Máy phải bật dashboard để dựng và tải lên.

Phim nào duyệt trước thì đăng trước, nên hãy duyệt loạt bài theo thứ tự tập.

Kịch bản là file chữ trong `src/vietdub/stick/stories/`, cách viết ghi ở đầu `src/vietdub/stick/film.py`. Biểu tượng: Twemoji (CC BY 4.0).
Chữ: Baloo 2 (SIL OFL 1.1). Nguồn tham khảo của từng bài tự được ghi vào mô tả video.

## Tự tạo video khi hết nguồn

Bật, đặt chủ đề chỉ định và lĩnh vực ở cuối trang **Chủ đề**. Lựa chọn ở đó thay cho phần này trong `pipeline.toml`:

```toml
[create]
enabled = true
theme = "khoa học, lịch sử và thiên nhiên"
```

Khi không có video dùng được trong 24 giờ, worker chọn chủ đề, viết kịch bản dựa trên một bài Wikipedia, lấy ảnh giấy phép mở,
dựng thành video có giọng đọc, rồi đi tiếp chuỗi ở trên: bản Anh, Nhật, Short, chờ duyệt, đăng. Chủ động tạo bằng nút
**Tự tạo video** ở trang Video, hoặc:

```bash
vietdub auto create --topic "Vì sao núi lửa phun trào" --minutes 6
```

Thời lượng chọn cạnh nút, từ 1 đến 15 phút. Video tự tạo theo lịch dùng `minutes` trong `[create]`, mặc định 4 phút.

Máy loại câu có con số không nằm trong bài tham khảo, nhưng không kiểm chứng được mọi ý: hãy xem lại nội dung trước khi duyệt.

## Chọn tạo gì, đăng gì

Trang **Cài đặt** trên dashboard có một dòng cho mỗi ngôn ngữ: có tạo không, tự cắt mấy Short, và không đăng, đăng khi bấm hay tự đăng
sau khi duyệt. Lưu là có tác dụng ngay và được dùng thay cho `extra_languages`, `[shorts] auto`, `count` và `[youtube] auto`, `privacy`,
`made_for_kids` trong `pipeline.toml`.

**Giọng đọc tiếng Việt** (Cài đặt → Giọng đọc tiếng Việt): 14 giọng nam, nữ ba miền chạy ngay trên máy bằng
[VieNeu-TTS](https://github.com/pnnbao97/VieNeu-TTS) (Apache 2.0, không tốn tiền, lần đầu tải khoảng 600 MB) và 2 giọng qua mạng của
Microsoft. Mặc định xoay vòng, mỗi video một giọng; một video giữ một giọng từ đầu đến cuối. Nghe thử ngay trên trang.

Dòng **Video gốc** giữ nguyên video và giọng thật, không lồng tiếng: vẫn cắt được Short có phụ đề, duyệt và đăng như các bản khác.
Mặc định tắt. Bản này được làm sau khi bản tiếng Việt xong, vì dùng lại lời thoại đã nhận dạng. Muốn đăng thì chọn kênh cho
"Video gốc" ở trang Phát hành.

## Xem quy trình và tiền AI

Trang **Quy trình** trên dashboard cho biết bước nào đã tự động, bước nào chờ bạn, còn thiếu gì, và tiền AI 30 ngày qua của từng bước.
Trang của mỗi video có bảng tiền AI theo công đoạn. Giá và tỉ giá sửa ở `[cost]` trong `pipeline.toml`.

## Quản lý video trên kênh

Trang **Kênh** liệt kê mọi video trên kênh đã kết nối, kể cả video không đăng từ đây: lượt xem, trạng thái, thẻ. Ở đó sửa được tiêu đề,
mô tả, thẻ, đổi hiển thị (từng video hoặc nhiều video một lúc) và xoá khỏi YouTube (chỉ quản trị viên, không khôi phục được).
Kênh kết nối trước bản 0.3.0 cần kết nối lại một lần để cấp quyền sửa và xoá.

## AI viết tiêu đề, mô tả và thẻ

AI viết từ lời thoại của từng video dài và Short, cho mọi bản có đăng. Nội dung hiện ở trang video trước khi duyệt và sửa được trước khi
đăng. Con số không có trong lời thoại bị từ chối. Tắt tự viết ở trang Cài đặt nếu chỉ muốn viết khi bấm nút.

## Đăng lên YouTube

Tạo ứng dụng Google và kết nối kênh theo `docs/INSTALL.md`, mục "Đăng lên YouTube". Sau đó duyệt video, rồi ở trang video chọn
video dài và các Short cần đăng. Mặc định đăng ở chế độ riêng tư để bạn xem lại trong YouTube Studio. Mỗi ngôn ngữ gắn được
với một kênh. Đứt mạng thì tải tiếp phần còn lại, không tạo video trùng.

Muốn tự đăng ngay khi duyệt, thêm vào `pipeline.toml`:

```toml
[youtube]
auto = true
privacy = "private"      # hoặc unlisted, public
made_for_kids = false    # YouTube bắt buộc khai báo
```

## Clip TikTok

Bật ở trang **Phát hành**, mục TikTok. Máy cắt một bộ clip dọc riêng từ mỗi video dài (mặc định 3 clip, 61–90 giây, mỗi file dưới 60 MB),
bạn duyệt bản đó, rồi máy gửi clip vào hộp thư trong ứng dụng TikTok để bạn dán mô tả và bấm đăng. Chưa kết nối TikTok thì tải clip và
chép mô tả ở trang từng video. Cách tạo ứng dụng TikTok: `docs/INSTALL.md`.

## Quyền sử dụng nội dung

Công cụ chỉ chạy khi bạn khai báo `--license` và `--source`. Giấy phép được nhận:
`owned`, `licensed`, `public-domain`, `cc0`, `cc-by`, `cc-by-sa`. Giấy phép có NC hoặc ND bị từ chối.
Việc khai báo đúng là trách nhiệm của người dùng. Lưu ý edge-tts là dịch vụ không chính thức và
một số giọng nhân bản (XTTS) có license phi thương mại — kiểm tra trước khi dùng thương mại.

## Phát triển

```bash
pip install -e '.[dev]'
```

```bash
pytest
```
