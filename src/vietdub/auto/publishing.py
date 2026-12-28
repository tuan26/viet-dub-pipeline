"""The upload queue: what may be published, with which title and description, and the worker step."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .. import languages, shorts, tiktok, youtube, usage
from ..models import Segment, TransientError, VietdubError
from ..rights import CREATED, NEEDS_ATTRIBUTION, check_rights
from . import options, versions
from .config import Config
from .store import Store

LONG = "long"
TIKTOK = "tiktok"  # the channel of a row that goes to the TikTok inbox
TEXTS = "texts.json"  # titles, description and tags written by AI, per file
LINK = "{LINK}"  # in the description of a short: becomes the address of its long video
REMOVED = "REMOVED"  # deleted on YouTube by a person, so never sent again by itself
WAIT_WHEN_LIMITED = 6 * 3600


@usage.step("title")
def write_title(cfg: Config, store: Store, video: dict) -> None:
    """Suggest a title in the language of the dub. Only a suggestion: problems are ignored."""
    from ..cli import _language
    from ..engines.translate import ChatConfig, translate

    file, d = Path(video["out_dir"]) / "title.txt", cfg.dubbing
    if file.exists() or d["translator"] == "none":
        return
    main = store.get(video["parent"]) if video["parent"] else video
    target = video["target"] or languages.MAIN
    if target == languages.ORIGINAL:
        return  # it keeps the title it came with
    if (d["lang"] or _language(main["language"] or "")) == target:
        return  # the original title is in this language already
    line = Segment(1, 0.0, 5.0, main["title"] or "")
    if not line.text:
        return
    try:
        unresolved = translate([line], ChatConfig.from_preset(d["translator"], d["model"], d["base_url"]).chat,
                               d["lang"] or _language(main["language"] or ""), target=target)
    except VietdubError:
        return
    if not unresolved and line.translation.strip():
        file.write_text(line.translation.strip(), encoding="utf-8")


def tag_size(tags: list[str]) -> int:
    return sum(len(t) + 3 for t in tags)  # YouTube also counts separators and quotes


def split_tags(text: str) -> list[str]:
    tags = list(dict.fromkeys(t.strip().replace("<", "").replace(">", "") for t in text.split(",") if t.strip(" <>")))
    if tag_size(tags) > 500:
        raise VietdubError("Tổng độ dài thẻ (tag) quá 500 ký tự.")
    return tags


def _rights(video: dict):
    web = (video["page_url"] or "").startswith("http")  # never publish a path on this computer
    rights = check_rights(video["license"], video["page_url"] if web else video["attribution"] or video["title"] or video["id"], video["attribution"])
    rights.created = video["source"] == CREATED
    return rights


def credit_text(video: dict, kind: str) -> str:
    """What the description says about where the video comes from."""
    rights, kept = _rights(video), video["target"] == languages.ORIGINAL and kind == LONG
    credits = rights.credits(versions.spoken(video), cut=kind != LONG, kept=kept).replace("<", "").replace(">", "").strip()
    if video["license"] == "owned" and not rights.created:
        return "" if kept else credits.splitlines()[-1]  # nobody else to credit: only say that it was dubbed or cut
    return credits


def missing_credit(video: dict, description: str) -> bool:
    """True when a changed description no longer names the authors its licence asks for."""
    if video["license"] not in NEEDS_ATTRIBUTION and video["source"] != CREATED:
        return False
    owed = [" ".join(x.replace("<", "").replace(">", "").split()) for x in (video["attribution"] or "").splitlines()]
    have = " ".join(description.split())
    return any(x and x not in have for x in owed)


def prepared(rows: list[dict]) -> dict[str, dict]:
    """The AI's texts of these files in the form ``queue`` takes."""
    return {r["kind"]: {"intro": r["texts"]["description"], "tags": ", ".join(r["texts"]["tags"])} for r in rows if r["texts"]}


def clean_title(text: str) -> str:
    return " ".join(text.replace("<", "").replace(">", "").split())[:100].strip()


def items(store: Store, video: dict) -> list[dict]:
    """The files of one version that can be published: the long video, then its shorts."""
    out = Path(video["out_dir"] or "")
    if not video["out_dir"] or not (out / "report.json").exists():
        return []
    file = out / json.loads((out / "report.json").read_text(encoding="utf-8"))["output"]
    if not file.is_file():
        return []
    title = (out / "title.txt").read_text(encoding="utf-8") if (out / "title.txt").exists() else ""
    if not title:
        title = (store.get(video["parent"]) if video["parent"] else video)["title"] or file.stem
    rows = [{"kind": LONG, "file": file, "title": clean_title(title)}]
    made = shorts.load(out / "shorts", file)
    if made and not made["stale"]:
        rows += [{"kind": s["file"].removesuffix(".mp4"), "file": out / "shorts" / s["file"], "title": clean_title(s["title"])}
                 for s in made["shorts"]]
    past = store.uploads(video["id"])  # newest first
    texts = json.loads((out / TEXTS).read_text(encoding="utf-8")) if (out / TEXTS).exists() else {}
    for r in rows:
        t = texts.get(r["kind"])
        r["texts"] = t if t and t["file_mtime"] == r["file"].stat().st_mtime else None  # not for a file exported again since
        if r["texts"] and r["kind"] == LONG and video["source"] != CREATED:
            r["title"] = t["titles"][0]  # otherwise often just a file name; shorts and created videos have written titles
        r["upload"] = next((u for u in past if u["kind"] == r["kind"]), None)
        r["done"] = any(u["kind"] == r["kind"] and u["state"] == "DONE" for u in past)
    return rows


def synthetic_default(cfg: Config, video: dict) -> bool:
    """Whether to declare AI content: an original has no synthetic voice of ours."""
    return bool(cfg.youtube["synthetic"]) and video["target"] != languages.ORIGINAL


def channel_for(library: Path, target: str | None) -> dict | None:
    return next((c for c in youtube.channels(library) if (target or languages.MAIN) in c["languages"]), None)


def queue(cfg: Config, store: Store, video: dict, wanted: dict[str, str], channel_id: str, *, privacy: str, made_for_kids: bool,
          synthetic: bool = True, intro: str = "", tags: str = "", publish_at: float | None = None, permitted: bool = False,
          again: bool = False, texts: dict[str, dict] | None = None, username: str | None = None) -> int:
    """Queue uploads of an approved version. ``wanted``: {kind: title}. All or nothing. ``texts``:
    {kind: {"intro", "tags"}} for files with their own; the others use ``intro`` and ``tags``."""
    if video["state"] != "READY":
        raise VietdubError("Chỉ đăng được bản đã duyệt.")
    if options.of(cfg, store, video["target"])["publish"] == "no":
        raise VietdubError(f"Bản {languages.VERSIONS[video['target'] or languages.MAIN]} đang đặt là không đăng. Đổi ở trang Cài đặt.")
    if video["license"] == "licensed" and not permitted:
        raise VietdubError("Video dùng theo văn bản cho phép: cần xác nhận văn bản đó bao gồm việc phát hành trên YouTube.")
    if privacy not in youtube.PRIVACY:
        raise VietdubError("Chế độ hiển thị không hợp lệ.")
    if publish_at is not None:
        if publish_at < time.time() + 300:
            raise VietdubError("Giờ hẹn phải cách hiện tại ít nhất 5 phút.")
        privacy = "private"  # YouTube makes it public at that time
    if channel_id not in {c["id"] for c in youtube.channels(cfg.library)}:
        raise VietdubError("Chưa chọn kênh YouTube đã kết nối.")
    have = {r["kind"]: r for r in items(store, video)}
    if not wanted or set(wanted) - set(have):
        raise VietdubError("Chưa chọn video nào để đăng, hoặc file đã thay đổi. Hãy tải lại trang.")
    synthetic = synthetic or video["source"] == CREATED
    language, rows = versions.spoken(video), []
    for kind, title in wanted.items():
        row = have[kind]
        title = clean_title(title) or row["title"]
        if not title:
            raise VietdubError("Tiêu đề không được trống.")
        if row["upload"] and row["upload"]["state"] in ("QUEUED", "RUNNING"):
            raise VietdubError(f"“{title}” đang nằm trong hàng đợi đăng.")
        if row["done"] and not again:
            raise VietdubError(f"“{title}” đã được đăng. Đánh dấu “Đăng lại” nếu vẫn muốn đăng thêm bản nữa.")
        own = (texts or {}).get(kind) or {"intro": intro, "tags": tags}
        tag_list = split_tags(own["tags"])
        description = (own["intro"].strip().replace("<", "").replace(">", "") + "\n\n" + credit_text(video, kind)).strip()
        if len(description.encode()) > 5000:
            raise VietdubError("Mô tả quá dài (tối đa 5000 byte, tính cả phần ghi công).")
        stat = row["file"].stat()
        status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": made_for_kids, "containsSyntheticMedia": synthetic}
        if publish_at is not None:
            status["publishAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(publish_at))
        snippet = {"title": title, "description": description, "tags": tag_list, "categoryId": str(cfg.youtube["category"])}
        if language:
            snippet |= {"defaultLanguage": language, "defaultAudioLanguage": language}
        rows.append({"video_id": video["id"], "kind": kind, "channel": channel_id, "file": str(row["file"]), "file_mtime": stat.st_mtime,
                     "file_bytes": stat.st_size, "body": json.dumps({"snippet": snippet, "status": status}, ensure_ascii=False),
                     "username": username})
    added = sum(store.add_upload(r) for r in rows)
    store.log(video["id"], "publish", "info", f"Xếp hàng đăng YouTube: {added} video, {youtube.PRIVACY[privacy].lower()}"
              + (", có hẹn giờ" if publish_at else ""), username=username)
    return added


def after_approval(cfg: Config, store: Store, video_id: str, username: str | None = None) -> str | None:
    """Where automatic publishing is chosen: queue the approved version and the shorts it had when
    it was approved. Returns a message, or None when it is not chosen for this language."""
    from . import planned

    if planned.load(store, video_id):
        return planned.schedule(cfg, store, video_id, username)
    video, chosen = store.get(video_id), options.load(cfg, store)
    if chosen["languages"][video["target"] or languages.MAIN]["publish"] != "auto":
        return None
    try:
        channel = channel_for(cfg.library, video["target"])
        if not channel:
            raise VietdubError(f"chưa có kênh cho {languages.VERSIONS[video['target'] or languages.MAIN]}")
        if video["license"] == "licensed":
            raise VietdubError("video dùng theo văn bản cho phép cần xác nhận bằng tay")
        rows = items(store, video)
        wanted = {r["kind"]: r["title"] for r in rows
                  if not r["done"] and not (r["upload"] and r["upload"]["state"] in ("QUEUED", "RUNNING", REMOVED))}
        if not wanted:
            raise VietdubError("mọi file đã được đăng hoặc đang chờ đăng")
        n = queue(cfg, store, video, wanted, channel["id"], privacy=chosen["privacy"], made_for_kids=chosen["kids"],
                  synthetic=synthetic_default(cfg, video), texts=prepared(rows), username=username)
        return f"Đã xếp hàng đăng {n} video lên kênh {channel['title']} ({youtube.PRIVACY[chosen['privacy']].lower()})."
    except VietdubError as exc:
        message = f"Không tự đăng YouTube: {exc}"
        store.log(video_id, "publish", "warning", message)
        return message


def _finish(store: Store, row: dict, body: dict) -> None:
    """What is only known when the upload begins."""
    status, about = body["status"], body["snippet"]["description"]
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600))
    if status.get("publishAt") and status["publishAt"] < soon:  # it waited in the queue past its time
        status["publishAt"] = soon
    if LINK in about:
        long = next((u for u in store.uploads(row["video_id"]) if u["kind"] == LONG and u["state"] == "DONE"), None)
        lines = [x.replace(LINK, f"https://youtu.be/{long['youtube_id']}") if long else x for x in about.splitlines() if long or LINK not in x]
        body["snippet"]["description"] = "\n".join(lines).strip()


def send(cfg: Config, store: Store, row: dict) -> str:
    file = Path(row["file"])
    stat = file.stat() if file.is_file() else None
    if not stat or (stat.st_mtime, stat.st_size) != (row["file_mtime"], row["file_bytes"]):
        raise VietdubError("File đã được xuất lại sau khi xếp hàng nên không đăng. Hãy duyệt và đăng bản mới.")
    if row["channel"] == TIKTOK:
        return tiktok.upload(cfg.library, file, row["session"], lambda s: store.set_upload(row["id"], session=s or None))
    body = json.loads(row["body"])
    if not row["session"]:
        _finish(store, row, body)
    return youtube.upload(cfg.library, row["channel"], file, body, row["session"],
                          lambda s: store.set_upload(row["id"], session=s),
                          lambda sent: store.set_upload(row["id"], sent=sent, locked_at=time.time()))


def run_next(cfg: Config, store: Store, worker: str, sender=send, log=print, started=lambda row: None) -> bool:
    """Upload one queued video. False when nothing is waiting."""
    row = store.claim_upload(worker)
    if not row:
        return False
    started(row)
    vid, what = row["video_id"], "video dài" if row["kind"] == LONG else row["kind"]
    to_tiktok = row["channel"] == TIKTOK
    log(f"publish: {vid} ({what})")
    free = {"locked_by": None, "locked_at": None}
    try:
        youtube_id = sender(cfg, store, row)
        store.set_upload(row["id"], state="DONE", youtube_id=youtube_id, error=None, session=None, sent=row["file_bytes"], **free)
        store.log(vid, "publish", "info", f"Đã gửi {what} vào hộp thư TikTok" if to_tiktok else f"Đã đăng {what}: https://youtu.be/{youtube_id}")
    except (KeyboardInterrupt, SystemExit):
        store.set_upload(row["id"], state="QUEUED", **free)
        raise
    except youtube.LimitReached as exc:
        store.set_upload(row["id"], state="QUEUED", error=f"{exc} Sẽ thử lại sau.", next_attempt_at=time.time() + WAIT_WHEN_LIMITED, **free)
        store.log(vid, "publish", "warning", f"Chờ hạn mức {'TikTok' if to_tiktok else 'YouTube'}: {exc}")
    except Exception as exc:
        detail = str(exc) if isinstance(exc, VietdubError) else f"{type(exc).__name__}: {exc}"
        attempts = row["attempts"] + 1
        if isinstance(exc, TransientError) and attempts < max(cfg.limits["max_attempts"], 5):
            delay = 60 * 2 ** attempts
            store.set_upload(row["id"], state="QUEUED", attempts=attempts, error=detail, next_attempt_at=time.time() + delay, **free)
            store.log(vid, "publish", "warning", f"Đăng {what} lỗi lần {attempts}, thử lại sau {delay}s: {detail}")
        else:
            store.set_upload(row["id"], state="FAILED", attempts=attempts, error=detail, **free)
            store.log(vid, "publish", "error", f"Không đăng được {what}: {detail}")
        log(f"  {vid}: {detail}")
    return True
