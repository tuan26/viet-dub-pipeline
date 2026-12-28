# Cài đặt và khởi động Dashboard

Hướng dẫn cho một máy Linux hoặc macOS (Windows: dùng WSL2). Không cần GPU, không cần API trả phí.

## Cài trên Windows

Phần mềm cần Linux, nên trên Windows hãy chạy trong WSL2. Mở PowerShell bằng quyền quản trị:

```powershell
wsl --install -d Ubuntu-24.04
```

Khởi động lại máy, mở **Ubuntu** từ menu Start, tạo tên và mật khẩu, rồi cài các gói cần thiết:

```bash
sudo apt update && sudo apt install -y git ffmpeg python3-venv fonts-liberation fonts-noto-cjk
```

Bản tối thiểu, không tách nhạc nền và không nhận diện người nói: `pip install -e '.[asr,tts,web]'`. Mở thư mục hiện tại trong
File Explorer bằng `explorer.exe .`. Mở dashboard bằng trình duyệt của Windows tại http://127.0.0.1:8800.

Máy dưới 24 GB RAM nên dịch bằng dịch vụ trên mạng (`translator = "auto"`, rồi nhập khoá ở trang Khoá AI), vì WSL mặc định chỉ dùng
được khoảng một nửa RAM của máy.

## 1. Yêu cầu

| Thành phần | Ghi chú |
|---|---|
| Python 3.11 trở lên | |
| FFmpeg | `sudo apt install ffmpeg` hoặc `brew install ffmpeg` |
| PostgreSQL 14 trở lên | Khuyên dùng khi chạy thật. Không có thì hệ thống tự dùng SQLite trong thư mục thư viện |
| Ollama (hoặc máy chủ OpenAI-compatible khác) | Để dịch. Model mặc định `gemma3:12b` cần khoảng 14 GB RAM |
| RAM | 16 GB nếu dùng Gemma 12B trên cùng máy; 8 GB nếu dịch bằng model nhỏ hơn hoặc máy khác |
| Ổ đĩa | Khoảng 3 lần dung lượng video gốc cho file làm việc |

## 2. Cài đặt

```bash
git clone https://github.com/tuan26/viet-dub-pipeline
```

```bash
cd viet-dub-pipeline
```

```bash
python3 -m venv .venv && . .venv/bin/activate
```

```bash
pip install -e '.[all]'
```

Model nhận diện người nói (26 MB):

```bash
mkdir -p models && curl -L -o models/3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/main/3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx
```

Model dịch:

```bash
ollama pull gemma3:12b
```

Cơ sở dữ liệu (bỏ qua nếu dùng SQLite):

```bash
sudo -u postgres createuser vietdub -P && sudo -u postgres createdb -O vietdub vietdub
```

## 3. Cấu hình

Chép mẫu rồi sửa:

```bash
cp docs/pipeline.example.toml pipeline.toml
```

Các mục cần xem: `[storage] database`, `[dubbing]` (model dịch, giọng), `[limits]` (dung lượng, RAM, số phút mỗi ngày),
`[server] workers` và `cpu_threads`. Nguồn video có thể để trống trong file và thêm sau trên Dashboard.

### Chọn AI để dịch và viết kịch bản

| `translator` | Biến môi trường | Model mặc định | Chi phí |
|---|---|---|---|
| `auto` | khoá nào có thì dùng | theo dịch vụ | theo dịch vụ |
| `ollama` | không cần | `gemma3:12b` | miễn phí, chạy trên máy bạn |
| `gemini` | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` | theo Google |
| `deepseek` | `DEEPSEEK_API_KEY` | `deepseek-flash` | trả trước |
| `openai` | `OPENAI_API_KEY` | `gpt-6-luna` | trả trước; gói ChatGPT không bao gồm API |

`auto` ưu tiên DeepSeek, rồi OpenAI, rồi Gemini; dịch vụ nào lỗi hoặc hết tiền thì chuyển sang dịch vụ kế tiếp có khoá. Ghi tên một dịch vụ
thì chỉ dùng dịch vụ đó. Nhập khoá ở trang **Khoá AI** của
dashboard (quản trị viên), hoặc đặt biến môi trường; khoá nhập trên trang được ưu tiên. Không ghi khoá vào `pipeline.toml`.
Trừ Ollama, lời thoại được gửi tới dịch vụ bạn chọn. Tên model tra ngày 2026-12-26; dịch vụ đổi model thì đặt `model` trong
`[dubbing]`. Kiểm tra mọi khoá đã đặt:

```bash
vietdub ai
```

## 4. Khởi động

```bash
vietdub serve --config pipeline.toml
```

Mở http://127.0.0.1:8800. Lần đầu, trang sẽ yêu cầu tạo tài khoản quản trị.

`serve` chạy cả web và các worker; worker nào chết sẽ được tự khởi động lại. Dừng bằng Ctrl+C: video đang xử lý
được trả về hàng đợi và làm tiếp ở lần chạy sau.

Chạy như dịch vụ hệ thống (systemd), ví dụ `/etc/systemd/system/vietdub.service`:

```ini
[Unit]
Description=vietdub
After=network.target postgresql.service

[Service]
User=vietdub
WorkingDirectory=/srv/vietdub
ExecStart=/srv/vietdub/.venv/bin/vietdub serve --config /srv/vietdub/pipeline.toml
Restart=on-failure
KillSignal=SIGTERM
TimeoutStopSec=60

[Install]
WantedBy=multi-user.target
```

## 5. Dùng hằng ngày (không cần dòng lệnh)

Ảnh chụp các màn hình chính: `docs/screenshots/`. Một lượt dùng thật từ đầu đến cuối: `docs/dashboard-e2e-2026-11-13.md`.


1. **Nguồn** → Thêm nguồn. Nguồn "đã xác minh quyền" cần license `owned` hoặc file bằng chứng (email, hợp đồng).
2. **Tổng quan** cho biết worker đang làm gì, tài nguyên máy, lỗi gần đây.
3. **Video** → video "Chờ xác minh quyền": mở, kiểm tra trang gốc, ghi căn cứ, xác nhận (chỉ quản trị viên).
4. Video "Cần duyệt" / "Đạt kiểm tra": bấm **Duyệt** để mở trang duyệt:
   - xem bản gốc và bản lồng tiếng cạnh nhau, bấm ▶ để nghe từng câu;
   - sửa bản dịch, đổi người nói, chọn giọng cho từng nhân vật, bấm 🔊 để nghe thử;
   - **Lưu và xuất lại video**: worker chỉ làm lại các câu đã sửa (thường dưới một phút);
5. Mở lại video, xem kết quả kiểm tra mới, ghi chú rồi **Duyệt bản cuối**. Tải MP4 và phụ đề ở trang video.

Vai trò tài khoản: *Chỉ xem*; *Người duyệt* (sửa, duyệt bản cuối, thử lại, tạm dừng); *Quản trị* (thêm: nguồn, xác nhận quyền, xoá, tài khoản).

## 6. Sao lưu và nâng cấp

Sao lưu gồm cơ sở dữ liệu, thư mục `library/` và `pipeline.toml`:

```bash
pg_dump -Fc vietdub > vietdub-$(date +%F).dump
```

Nâng cấp: dừng `serve`, sao lưu, cập nhật mã, cài lại, khởi động. Cấu trúc cơ sở dữ liệu được nâng cấp tự động khi khởi động
và không xoá dữ liệu cũ; phiên bản cũ hơn sẽ từ chối mở cơ sở dữ liệu đã được nâng cấp.

```bash
git pull && pip install -e '.[all]'
```

## 7. Bảo mật

- Mặc định chỉ nghe trên 127.0.0.1. Muốn truy cập từ máy khác, đặt sau một reverse proxy có HTTPS (Caddy, Nginx) và đặt
  biến môi trường `VIETDUB_HTTPS_ONLY=1` để cookie chỉ gửi qua HTTPS.
- Mật khẩu lưu dạng băm scrypt; sai 5 lần thì khoá tên đăng nhập 1 phút; mọi thao tác ghi đều có mã chống CSRF.
- Quản trị viên khai báo được đường dẫn thư mục trên máy chủ cho nguồn "Thư mục": chỉ cấp quyền quản trị cho người tin cậy.

## 8. Docker (chưa kiểm chứng)

`Dockerfile` và `docker/compose.yml` có sẵn nhưng **chưa được build hay chạy thử** (máy phát triển không có Docker daemon).

```bash
docker compose -f docker/compose.yml up -d --build
```

## 9. Khi gặp sự cố

| Hiện tượng | Xem ở đâu |
|---|---|
| Worker "mất liên lạc" | Cửa sổ chạy `serve`: worker tự khởi động lại; nếu lặp lại, thường do thiếu RAM |
| Video "Lỗi" | Trang video: dòng lỗi đỏ và nhật ký; sửa nguyên nhân rồi bấm **Thử lại** |
| Video đứng ở "Chờ lồng tiếng" | Hết hạn mức phút trong ngày, RAM/ổ đĩa dưới ngưỡng, hoặc video đang tạm dừng (xem ghi chú lỗi) |
| Không dịch được | Ollama có đang chạy không, `[dubbing] base_url` và `model` |
| Trang báo "Phiên làm việc hết hạn" | Tải lại trang; phiên đăng nhập kéo dài 12 giờ |

## Bật trang Xu hướng

1. Mở Google Cloud Console, tạo dự án, bật **YouTube Data API v3**.
2. Vào Credentials → Create API key, giới hạn khoá chỉ dùng cho YouTube Data API v3.
3. Đặt biến môi trường `YOUTUBE_API_KEY` trên máy chạy `vietdub serve`, rồi khởi động lại.

Mỗi lần quét theo chủ đề dùng 2 lệnh tìm kiếm và khoảng 2 lệnh đọc cho mỗi kênh, tính vào hạn mức miễn phí mỗi ngày.

## Đăng lên YouTube

1. Trong cùng dự án Google Cloud, bật **YouTube Data API v3**.
2. Mở Google Auth Platform: điền tên ứng dụng, chọn đối tượng **External**.
3. Vào Clients → Create client, loại **Desktop app**. Lưu Client ID và Client secret.
4. Đặt hai biến môi trường `YOUTUBE_CLIENT_ID` và `YOUTUBE_CLIENT_SECRET` trên máy chạy `vietdub serve`, rồi khởi động lại.
5. Mở dashboard bằng địa chỉ `http://127.0.0.1:8800` trên chính máy đó, vào **Phát hành → Kết nối kênh YouTube**. Google có thể
   cảnh báo ứng dụng chưa được xác minh; đây là ứng dụng của chính bạn.
6. Chọn kênh cho từng ngôn ngữ, rồi đăng thử một video ở chế độ riêng tư.

- Ở chế độ **Testing**, tài khoản phải nằm trong danh sách người dùng thử và kết nối hết hạn sau 7 ngày. Chuyển sang
  **In production** (mục Audience) rồi kết nối lại để không phải làm lại mỗi tuần.
- Kết nối trước bản 0.3.0 chỉ có quyền xem và đăng. Muốn sửa, xoá video ở trang **Kênh**: bấm **Kết nối thêm kênh YouTube**, chọn lại
  đúng kênh đó và đánh dấu đủ các quyền. Kênh giữ nguyên ngôn ngữ đã gán.
- Mở dashboard qua tên miền thì cần loại **Web application** và khai báo `https://<tên miền>/youtube/callback`.
- Hạn mức mặc định là 100 lượt tải lên mỗi ngày cho một dự án (tra ngày 2026-12-26). Hết hạn mức thì worker chờ 6 giờ rồi thử lại.
- Mã truy cập kênh nằm trong `library/youtube/`. Đừng chia sẻ thư mục đó.

## Gửi clip lên TikTok

Không cần cài gì để dùng cách thủ công: bật TikTok ở trang **Phát hành**, tải clip và chép mô tả ở trang từng video.

Muốn máy tự gửi clip vào hộp thư TikTok:

1. Vào developers.tiktok.com, đăng nhập, tạo ứng dụng (Manage apps → Connect an app), nền tảng **Desktop**.
2. Thêm hai sản phẩm **Login Kit** và **Content Posting API**, với quyền `user.info.basic` và `video.upload`.
3. Ở Login Kit, khai báo địa chỉ quay về `http://127.0.0.1:8800/tiktok/callback`.
4. Đặt hai biến môi trường `TIKTOK_CLIENT_KEY` và `TIKTOK_CLIENT_SECRET` trên máy chạy `vietdub serve`, rồi khởi động lại.
5. Mở `http://127.0.0.1:8800`, vào **Phát hành → Kết nối TikTok**.

- TikTok phải cấp quyền `video.upload` cho ứng dụng thì mới gửi được. Phần này **chưa được chạy thử với tài khoản TikTok thật**.
- Clip vào hộp thư dưới dạng nháp; bạn mở ứng dụng TikTok để dán mô tả và đăng. Theo tài liệu TikTok (tra ngày 2026-12-28), ứng dụng
  chưa kiểm duyệt chỉ đăng thẳng được ở chế độ riêng tư, và ứng dụng dùng cho cá nhân không được duyệt.
- Mỗi tài khoản có tối đa 5 bản nháp chưa đăng trong 24 giờ. Đủ 5 bản thì worker chờ 6 giờ rồi thử lại.
- Mã truy cập nằm trong `library/tiktok/`. Đừng chia sẻ thư mục đó.
