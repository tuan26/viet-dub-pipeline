"""TikTok clips: a set of their own cut from an approved-to-be video, and sending them as drafts."""
from __future__ import annotations

import json
from pathlib import Path

from .. import languages, shorts, tiktok
from ..models import VietdubError
from . import publishing, versions
from .config import Config
from .store import Store

SEND = {"no": "Không dùng TikTok", "manual": "Cắt clip, chỉ gửi khi tôi bấm", "auto": "Cắt clip, tự gửi sau khi tôi duyệt"}
FOLDER = "tiktok"
MAX_CAPTION = 2200
MAX_CLIPS = 5  # drafts one account may have waiting in 24 hours
_KEY = "tiktok_options"
_DEFAULTS = {"send": "no", "version": languages.MAIN, "count": 3, "min_seconds": 61, "max_seconds": 90}


def options(store: Store) -> dict:
    return {**_DEFAULTS, **json.loads(store.setting(_KEY) or "{}")}


def choose(store: Store, send: str, version: str, count, low, high) -> None:
    try:
        count, low, high = int(count), int(low), int(high)
    except (TypeError, ValueError):
        raise VietdubError("Số clip và độ dài phải là số nguyên.") from None
    if send not in SEND or version not in languages.VERSIONS:
        raise VietdubError("Lựa chọn TikTok không hợp lệ.")
    if not 1 <= count <= MAX_CLIPS:
        raise VietdubError(f"Mỗi video cắt từ 1 đến {MAX_CLIPS} clip TikTok (TikTok chỉ giữ tối đa 5 bản nháp chưa đăng trong 24 giờ).")
    if not tiktok.SHORTEST <= low <= high <= tiktok.LONGEST:
        raise VietdubError(f"Clip TikTok dài từ {tiktok.SHORTEST} đến {tiktok.LONGEST} giây, và độ dài tối thiểu không lớn hơn tối đa.")
    store.set_setting(_KEY, json.dumps({"send": send, "version": version, "count": count, "min_seconds": low, "max_seconds": high}))


def wanted(store: Store, target: str | None) -> bool:
    o = options(store)
    return o["send"] != "no" and o["version"] == (target or languages.MAIN)


def cut(cfg: Config, store: Store, video: dict, output: Path, lines: list, rights, chat, log) -> int:
    """Cut the TikTok set. A video too short for the chosen length gives shorter clips."""
    o = options(store)
    asked = {**cfg.shorts, "count": o["count"], "min_seconds": float(o["min_seconds"]), "max_seconds": float(o["max_seconds"])}
    folder = Path(video["out_dir"]) / FOLDER

    def make(settings: dict) -> list[dict]:
        return shorts.make(output, lines, folder, rights, settings, chat, cut_confirmed=True, log=log, target=versions.spoken(video))

    try:
        made = make(asked)
    except VietdubError:
        if asked["min_seconds"] <= 15 or asked["max_seconds"] < 15:
            raise
        made = make({**asked, "min_seconds": 15.0})
    for row in made:
        if tiktok.fit(folder / row["file"]):
            log("Nén clip cho vừa dung lượng TikTok")
    return len(made)


def items(store: Store, video: dict) -> list[dict]:
    """The clips of one version, each with the caption to post it with."""
    out = Path(video["out_dir"] or "")
    if not video["out_dir"] or not (out / "report.json").exists():
        return []
    made = shorts.load(out / FOLDER, out / json.loads((out / "report.json").read_text(encoding="utf-8"))["output"])
    if not made or made["stale"]:
        return []
    texts = json.loads((out / publishing.TEXTS).read_text(encoding="utf-8")) if (out / publishing.TEXTS).exists() else {}
    tags = tiktok.hashtags((texts.get(publishing.LONG) or {}).get("tags", []))
    past, rows = store.uploads(video["id"]), []
    for s in made["shorts"]:
        kind = "tiktok_" + s["file"].removesuffix(".mp4")[-2:]
        caption = "\n\n".join(x for x in (" ".join(x for x in (s["title"], tags) if x), publishing.credit_text(video, kind)) if x)
        rows.append({**s, "kind": kind, "path": out / FOLDER / s["file"], "caption": caption[:MAX_CAPTION],
                     "bytes": (out / FOLDER / s["file"]).stat().st_size,
                     "upload": next((u for u in past if u["kind"] == kind), None),
                     "done": any(u["kind"] == kind and u["state"] == "DONE" for u in past)})
    return rows


def queue(cfg: Config, store: Store, video: dict, kinds: list[str], *, permitted: bool = False, again: bool = False,
          username: str | None = None) -> int:
    """Queue clips of an approved version for the TikTok inbox. All or nothing."""
    if video["state"] != "READY":
        raise VietdubError("Chỉ gửi được clip của bản đã duyệt.")
    if not tiktok.account(cfg.library):
        raise VietdubError("Chưa kết nối tài khoản TikTok. Vào trang Phát hành để kết nối.")
    if video["license"] == "licensed" and not permitted:
        raise VietdubError("Video dùng theo văn bản cho phép: cần xác nhận văn bản đó bao gồm việc cắt và phát hành trên TikTok.")
    have = {r["kind"]: r for r in items(store, video)}
    if not kinds or set(kinds) - set(have):
        raise VietdubError("Chưa chọn clip nào, hoặc file đã thay đổi. Hãy tải lại trang.")
    rows = []
    for kind in dict.fromkeys(kinds):
        r = have[kind]
        if r["upload"] and r["upload"]["state"] in ("QUEUED", "RUNNING"):
            raise VietdubError(f"“{r['title']}” đang chờ gửi TikTok.")
        if r["done"] and not again:
            raise VietdubError(f"“{r['title']}” đã gửi TikTok. Đánh dấu “Gửi lại” nếu vẫn muốn gửi thêm lần nữa.")
        stat = r["path"].stat()
        rows.append({"video_id": video["id"], "kind": kind, "channel": publishing.TIKTOK, "file": str(r["path"]), "file_mtime": stat.st_mtime,
                     "file_bytes": stat.st_size, "body": json.dumps({"snippet": {"title": r["title"]}, "status": {}}, ensure_ascii=False),
                     "username": username})
    added = sum(store.add_upload(r) for r in rows)
    store.log(video["id"], "publish", "info", f"Xếp hàng gửi {added} clip vào hộp thư TikTok", username=username)
    return added


def after_approval(cfg: Config, store: Store, video_id: str, username: str | None = None) -> str | None:
    """Where it was chosen: send the clips the version had when it was approved."""
    video, o = store.get(video_id), options(store)
    if o["send"] != "auto" or o["version"] != (video["target"] or languages.MAIN):
        return None
    try:
        kinds = [r["kind"] for r in items(store, video) if not r["done"] and not (r["upload"] and r["upload"]["state"] in ("QUEUED", "RUNNING"))]
        if not kinds:
            raise VietdubError("chưa có clip nào, hoặc mọi clip đã gửi")
        n = queue(cfg, store, video, kinds, username=username)
        return f"Đã xếp hàng gửi {n} clip vào hộp thư TikTok; mở ứng dụng TikTok để đăng."
    except VietdubError as exc:
        message = f"Không tự gửi TikTok: {exc}"
        store.log(video_id, "publish", "warning", message)
        return message
