"""The whole process from finding a video to publishing it: what runs by itself, what waits
for a person, and what is missing."""
from __future__ import annotations

from importlib.util import find_spec

from .. import languages, youtube
from ..engines import translate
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
    d, sh, yt = cfg.dubbing, cfg.shorts, cfg.youtube
    names = [languages.get(x).label for x in d["extra_languages"]]

    def count(rows: list[dict], *states: str) -> int:
        return sum(v["state"] in states for v in rows)

    def stage(name, text, mode, todo="", number=0, link="", paid=()):
        return {"name": name, "text": text, "mode": mode, "todo": todo, "count": number, "link": link, "paid": list(paid)}

    ai = d["translator"] == "ollama" or d["translator"] == "none" or (
        bool(translate.available()) if d["translator"] == "auto" else d["translator"] in translate.available())
    ai_todo = "" if ai else "Nhập khoá ở trang Khoá AI."
    if any(s["type"] not in ("folder", "manifest") for s in sources):
        find = stage("Tìm video", f"Kiểm tra {len(sources)} nguồn theo chu kỳ, bỏ video trùng.", "auto", link="/sources")
    elif sources:
        find = stage("Tìm video", "Chỉ lấy video bạn tự chép vào thư mục; chưa tìm trên mạng.", "you",
                     "Muốn máy tự tìm: thêm nguồn tìm kiếm hoặc kênh được phép ở trang Nguồn.", link="/sources")
    else:
        find = stage("Tìm video", "Chưa có nguồn nào.", "off", "Thêm nguồn ở trang Nguồn.", link="/sources")
    rows = [
        find,
        stage("Tự làm video khi hết nguồn", f"Tối đa {cfg.create['per_week']} video mỗi tuần, chủ đề: {cfg.create['theme']}.",
              "off" if not cfg.create["enabled"] else "auto" if ai else "missing",
              ai_todo if cfg.create["enabled"] else "Đặt enabled = true trong [create].",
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
        stage("Bản ngôn ngữ khác", f"Tạo thêm bản {', '.join(names)}." if names else "Chỉ có bản tiếng Việt.",
              "off" if not names else "auto" if ai else "missing",
              ai_todo if names else 'Đặt extra_languages = ["en", "ja"] trong [dubbing].', count(other, "DOWNLOADED", "DUBBING"),
              paid=[("translate", True), ("shorten", True), ("title", True)]),
        stage("Cắt Short có chọn lọc", f"Từ mỗi video dài, chọn tối đa {sh['count']} đoạn hay nhất, mỗi đoạn {sh['min_seconds']:.0f}–{sh['max_seconds']:.0f} "
              "giây. Video dài vẫn giữ nguyên.", "auto" if sh["auto"] else "off", "" if sh["auto"] else "Đặt auto = true trong [shorts].",
              sum(v["shorts"] in ("QUEUED", "RUNNING") for v in videos), paid=[("shorts", False), ("shorts", True)]),
        stage("Duyệt bản cuối", "Bạn xem rồi bấm duyệt; chưa duyệt thì không đăng.", "you", "", count(videos, "NEEDS_REVIEW", "QC_PASS"),
              "/videos?group=review")]
    channels = youtube.channels(cfg.library)
    wanted = [languages.MAIN, *d["extra_languages"]]
    lacking = [languages.get(x).label for x in wanted if not any(x in c["languages"] for c in channels)]
    if not youtube.configured():
        mode, todo = "missing", "Tạo ứng dụng Google và đặt YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET (docs/INSTALL.md)."
    elif not channels:
        mode, todo = "missing", "Kết nối kênh ở trang Phát hành."
    elif not yt["auto"]:
        mode, todo = "off", "Đặt auto = true và made_for_kids trong [youtube]; hoặc bấm đăng ở từng video."
    else:
        mode, todo = "auto", f"Chưa có kênh cho {', '.join(lacking)}." if lacking else ""
    rows.append(stage("Đăng YouTube", "Đăng cả video dài và Short của bản đã duyệt" + (
        f", chế độ {youtube.PRIVACY[yt['privacy']].lower()}." if yt["auto"] else "."), mode, todo,
        sum(u["state"] in ("QUEUED", "RUNNING") for u in store.uploads()), "/publish"))
    return rows
