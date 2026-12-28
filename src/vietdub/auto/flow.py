"""The whole process from finding a video to publishing it: what runs by itself, what waits
for a person, and what is missing."""
from __future__ import annotations

from importlib.util import find_spec

from .. import languages, tiktok, youtube
from ..engines import translate
from . import clips, creating, options, publishing
from .config import Config
from .store import Store

MODES = {"auto": "Tự động", "you": "Cần bạn", "off": "Đang tắt", "missing": "Còn thiếu"}
_YTDLP = ("channel", "youtube_cc")


def stages(cfg: Config, store: Store) -> list[dict]:
    """[{"name", "text", "mode", "todo", "count", "link", "paid": [(step, is_version)]}] in order."""
    videos = [v for v in store.videos() if v["state"] != "DELETED"]
    main, other = [v for v in videos if not v["parent"]], [v for v in videos if v["parent"]]
    sources = [s for s in store.source_rows() if s["enabled"]]
    unverified = [s["name"] for s in sources if s["rights"] != "verified"]
    d, sh, chosen = cfg.dubbing, cfg.shorts, options.load(cfg, store)
    made = {code: o for code, o in chosen["languages"].items() if o["make"]}
    label = languages.VERSIONS
    names = [label[x] for x in made if x not in (languages.MAIN, languages.ORIGINAL)]
    kept = " Giữ thêm video gốc với giọng thật." if languages.ORIGINAL in made else ""
    cuts = [f"{label[x]} {o['shorts']}" for x, o in made.items() if o["shorts"]]

    def count(rows: list[dict], *states: str) -> int:
        return sum(v["state"] in states for v in rows)

    def stage(name, text, mode, todo="", number=0, link="", paid=()):
        return {"name": name, "text": text, "mode": mode, "todo": todo, "count": number, "link": link, "paid": list(paid)}

    own = creating.choices(cfg, store)
    ai = d["translator"] == "ollama" or d["translator"] == "none" or (
        bool(translate.available()) if d["translator"] == "auto" else d["translator"] in translate.available())
    ai_todo = "" if ai else "Nhập khoá ở trang Khoá AI."
    if any(s["type"] not in ("folder", "manifest") for s in sources):
        find = stage("Tìm video", f"Kiểm tra {len(sources)} nguồn theo chu kỳ, bỏ video trùng.", "auto", link="/sources", paid=[("topic", False)])
    elif sources:
        find = stage("Tìm video", "Chỉ lấy video bạn tự chép vào thư mục; chưa tìm trên mạng.", "you",
                     "Tìm theo chủ đề bạn nhập hoặc AI gợi ý ở trang Chủ đề; bấm “Tự tìm mỗi ngày” để máy tự làm.", link="/find", paid=[("topic", False)])
    else:
        find = stage("Tìm video", "Chưa có nguồn nào.", "off", "Tìm theo chủ đề bạn nhập hoặc AI gợi ý ở trang Chủ đề.", link="/find", paid=[("topic", False)])
    rows = [
        find,
        stage("Tự làm video khi hết nguồn", f"Tối đa {own['per_week']} video mỗi tuần, " + (f"{len(own['topics'])} chủ đề chỉ định rồi đến lĩnh vực: " if own["topics"] else "lĩnh vực: ") + f"{own['theme']}.",
              "off" if not own["enabled"] else "auto" if ai else "missing",
              ai_todo if own["enabled"] else "Bật ở cuối trang Chủ đề.",
              sum(v["source"] == "created" for v in main), "/videos?source=created", [("script", False)]),
        stage("Xác minh quyền sử dụng", "Chỉ dùng video của bạn, được cho phép hoặc giấy phép mở.",
              "you" if unverified or count(main, "AWAITING_RIGHTS") else "auto",
              f"Xác nhận từng video của nguồn: {', '.join(unverified)}." if unverified else "", count(main, "AWAITING_RIGHTS"), "/videos?group=wait"),
        stage("Lấy video", "Tải về hoặc đọc từ thư mục.",
              "missing" if any(s["type"] in _YTDLP for s in sources) and not find_spec("yt_dlp") else "auto",
              "Cài yt-dlp: pip install yt-dlp." if any(s["type"] in _YTDLP for s in sources) and not find_spec("yt_dlp") else "",
              count(main, "APPROVED", "DOWNLOADING")),
        stage("Lồng tiếng Việt", "Nhận dạng lời thoại, dịch, đọc, ghép tiếng. Xong có video dài và phụ đề.", "auto" if ai else "missing", ai_todo,
              count(main, "DOWNLOADED", "DUBBING"), paid=[("translate", False), ("shorten", False), ("title", False)]),
        stage("Kiểm tra chất lượng", "Máy soát câu sót, câu bị cắt, âm lượng.", "auto", "", count(videos, "DUBBED", "CHECKING")),
        stage("Bản ngôn ngữ khác", (f"Tạo thêm bản {', '.join(names)}." if names else "Chỉ lồng tiếng Việt.") + kept,
              ("auto" if kept else "off") if not names else "auto" if ai else "missing",
              ai_todo if names else "" if kept else "Chọn ngôn ngữ ở trang Cài đặt.", count(other, "DOWNLOADED", "DUBBING"),
              paid=[("translate", True), ("shorten", True), ("title", True)]),
        stage("Cắt Short có chọn lọc", f"Từ mỗi video dài, chọn những đoạn hay nhất{' (tối đa: ' + ', '.join(cuts) + ')' if cuts else ''}, mỗi đoạn {sh['min_seconds']:.0f}–{sh['max_seconds']:.0f} "
              "giây. Video dài vẫn giữ nguyên.", "auto" if cuts else "off", "" if cuts else "Đặt số Short ở trang Cài đặt.",
              sum(v["shorts"] in ("QUEUED", "RUNNING") for v in videos), paid=[("shorts", False), ("shorts", True)]),
        stage("Viết tiêu đề, mô tả, thẻ", "AI viết từ lời thoại của từng video dài và Short sẽ đăng; bạn xem và sửa được trước khi đăng.",
              "you" if chosen["texts"] == "manual" else "auto" if ai else "missing",
              ai_todo or ("Bấm nút AI viết ở từng video, hoặc bật tự viết ở trang Cài đặt." if chosen["texts"] == "manual" else ""),
              paid=[("describe", False), ("describe", True)]),
        stage("Duyệt bản cuối", "Bạn xem rồi bấm duyệt; chưa duyệt thì không đăng.", "you", "", count(videos, "NEEDS_REVIEW", "QC_PASS"),
              "/videos?group=review")]
    channels = youtube.channels(cfg.library)
    wanted = [x for x, o in made.items() if o["publish"] == "auto"]
    by_hand = [label[x] for x, o in made.items() if o["publish"] == "manual"]
    lacking = [label[x] for x in wanted if not any(x in c["languages"] for c in channels)]
    if not youtube.configured():
        mode, todo = "missing", "Tạo ứng dụng Google và đặt YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET (docs/INSTALL.md)."
    elif not channels:
        mode, todo = "missing", "Kết nối kênh ở trang Phát hành."
    elif not wanted and by_hand:
        mode, todo = "you", "Bấm đăng ở từng video đã duyệt, hoặc chọn tự đăng ở trang Cài đặt."
    elif not wanted:
        mode, todo = "off", "Mọi ngôn ngữ đang đặt là không đăng. Đổi ở trang Cài đặt."
    else:
        mode, todo = "auto", f"Chưa có kênh cho {', '.join(lacking)}." if lacking else ""
    rows.append(stage("Đăng YouTube", "Đăng cả video dài và Short của bản đã duyệt" + (
        f", chế độ {youtube.PRIVACY[chosen['privacy']].lower()}: {', '.join(label[x] for x in wanted)}." if wanted else "."), mode, todo,
        sum(u["state"] in ("QUEUED", "RUNNING") and u["channel"] != publishing.TIKTOK for u in store.uploads()), "/publish"))
    t, linked = clips.options(store), tiktok.account(cfg.library)
    mode = "off" if t["send"] == "no" else "auto" if t["send"] == "auto" and linked else "you"
    rows.append(stage("Gửi clip TikTok", f"Cắt tối đa {t['count']} clip dọc {t['min_seconds']}–{t['max_seconds']} giây từ bản {label[t['version']]}, gửi vào hộp thư TikTok; bạn bấm đăng trong ứng dụng.",
                      mode, "Bật ở trang Phát hành." if mode == "off" else "" if linked else "Chưa kết nối TikTok: tải clip về và tự đăng.",
                      sum(u["state"] in ("QUEUED", "RUNNING") and u["channel"] == publishing.TIKTOK for u in store.uploads()), "/publish#tiktok"))
    return rows
