"""When to make a video ourselves, and the worker step that does it in place of a download."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable

from .. import create
from ..stick import film as stick
from ..ingest import trends
from ..ingest.catalog import Item
from ..models import VietdubError, VoiceBusy
from ..rights import CREATED
from . import narration
from .config import Config
from .store import Store


def _ready(cfg: Config) -> None:
    if cfg.dubbing["translator"] == "none":
        raise VietdubError("Cần AI viết kịch bản: đặt translator trong [dubbing] là auto, hoặc tên một dịch vụ.")


_KEY = "create_options"
MAX_TOPICS = 50


def choices(cfg: Config, store: Store) -> dict:
    """[create] with what was chosen on the dashboard, plus ``topics``: named ones to make first, in order."""
    raw = store.setting(_KEY)
    return {**cfg.create, "topics": [], **(json.loads(raw) if raw else {})}


def choose(cfg: Config, store: Store, enabled: bool, theme: str, per_week, minutes, topics: str) -> None:
    theme = " ".join(theme.split())[:100]
    names = list(dict.fromkeys(" ".join(line.split()) for line in topics.splitlines() if line.strip()))
    try:
        per_week, minutes = int(per_week), float(minutes)
    except (TypeError, ValueError):
        raise VietdubError("Số video mỗi tuần và thời lượng phải là số.") from None
    if not theme:
        raise VietdubError("Lĩnh vực không được trống.")
    if not 1 <= per_week <= 14 or not 1 <= minutes <= 15:
        raise VietdubError("Mỗi tuần từ 1 đến 14 video, mỗi video từ 1 đến 15 phút.")
    if len(names) > MAX_TOPICS or any(len(x) > 100 for x in names):
        raise VietdubError(f"Tối đa {MAX_TOPICS} chủ đề, mỗi chủ đề không quá 100 ký tự.")
    if enabled:
        _ready(cfg)
    store.set_setting(_KEY, json.dumps({"enabled": enabled, "theme": theme, "per_week": per_week, "minutes": minutes, "topics": names}, ensure_ascii=False))


def add(cfg: Config, store: Store, topic: str = "", minutes: float | None = None, article: str = "") -> str | None:
    """Queue one video to make; without a topic the AI chooses, without minutes the chosen length is used.
    ``article``: the Wikipedia article to base it on, when it is not named like the topic.
    None when another worker was first."""
    _ready(cfg)
    if minutes is not None and not 1 <= minutes <= 15:
        raise VietdubError("Thời lượng phải từ 1 đến 15 phút.")
    topic = " ".join(topic.split())[:100]
    vid = f"created:{store.count_created() + 1:04d}"
    done = store.add({"id": vid, "source": CREATED, "title": topic, "license": "owned", "language": "vi", "state": "APPROVED",
                      "duration": minutes and minutes * 60,  # the wanted length, until the film exists
                      "rights_basis": "video tự dựng từ lời dẫn AI và ảnh giấy phép mở"})
    if done and article:
        store.set_setting(f"article:{vid}", " ".join(article.split())[:100])
    return vid if done else None


def stories(store: Store) -> list[dict]:
    """The ready-written stick-figure stories, each with the video already made from it, if any."""
    made = {store.setting(f"story:{v['id']}"): v["id"] for v in store.videos() if v["source"] == CREATED}
    rows = []
    for s in stick.library():
        vid = made.get(s["key"])
        plan = json.loads(store.setting(f"plan:{vid}") or "{}") if vid else {}
        rows.append({**s, "video": vid, "planned": bool(plan), "at": plan.get("at"), "state": store.get(vid)["state"] if vid else None})
    return rows


def add_story(store: Store, key: str) -> str | None:
    """Queue a stick-figure film of a ready story. Its words are already written, so this step needs no AI."""
    story = stick.load(key)
    vid = f"created:{store.count_created() + 1:04d}"
    store.set_setting(f"story:{vid}", key)  # first, or a quick worker would write a script of its own
    done = store.add({"id": vid, "source": CREATED, "title": story.title, "license": "owned", "language": "vi", "state": "APPROVED",
                      "rights_basis": "phim người que tự vẽ, kịch bản có sẵn của vietdub"})
    return vid if done else None


def story_of(store: Store, video: dict) -> stick.Story | None:
    """The ready story a Vietnamese version was made from."""
    key = None if video["parent"] else store.setting(f"story:{video['id']}")
    try:
        return stick.load(key) if key else None
    except VietdubError:
        return None  # the story was taken out of the program since


def describe_story(store: Store, video: dict) -> None:
    """Descriptions and tags of such a film come with the story, so no AI has to write them."""
    from . import publishing

    story = story_of(store, video)
    if not story or not story.tags:
        return
    out = Path(video["out_dir"])
    file, starts, n = out / publishing.TEXTS, {}, 0
    saved = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    rows = {s["index"]: s["start"] for s in json.loads((out / "work" / "segments.json").read_text(encoding="utf-8"))}
    for part in story.parts:
        starts[part["name"]] = int(rows.get(n + 1, 0)) if n else 0  # YouTube wants the first chapter at 0:00
        n += sum(len(s.lines) for s in part["shots"])
    chapters = "\n".join(f"{t // 60}:{t % 60:02d} {name}" for name, t in starts.items())
    for r in publishing.items(store, video):
        if not r["texts"]:
            long = r["kind"] == publishing.LONG
            about = f"{story.about}\n\n{chapters}" if long else f"Xem trọn câu chuyện: {publishing.LINK}\n{story.title}"
            saved[r["kind"]] = {"titles": [r["title"]], "description": about, "tags": story.tags, "file_mtime": r["file"].stat().st_mtime}
    file.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")


def when_idle(cfg: Config, store: Store) -> str | None:
    """Queue a video when no usable one turned up for a while and nothing is being processed."""
    c = choices(cfg, store)
    if not c["enabled"] or store.busy_or_recent(time.time() - c["after_hours"] * 3600) \
            or store.count_created(time.time() - 7 * 86400) >= c["per_week"]:
        return None
    vid = add(cfg, store, c["topics"][0] if c["topics"] else "")
    if vid and c["topics"]:
        store.set_setting(_KEY, json.dumps({**json.loads(store.setting(_KEY)), "topics": c["topics"][1:]}, ensure_ascii=False))
    if vid:
        store.log(vid, "create", "info", f"Không có video phù hợp trong {c['after_hours']:g} giờ qua: tự tạo một video")
    return vid


def trending(cfg: Config, store: Store, log: Callable[[str], None]) -> list[str]:
    """Titles people watch now in the channel's field. Optional: any problem means none."""
    try:
        theme = choices(cfg, store)["theme"][:100]
        saved = next((r for r in trends.reports(cfg.library) if r["query"] == theme), None)
        if os.environ.get("YOUTUBE_API_KEY") and (not saved or saved["scanned_at"] < time.time() - 3 * 86400):
            log("Xem chủ đề đang được quan tâm")
            saved = trends.scan(trends.api_client(), theme)
            trends.save(cfg.library, saved)
        return [b["title"] for c in saved["channels"] for b in c["best"][:2]] if saved else []
    except VietdubError as exc:
        log(f"Không xem được xu hướng: {exc}")
        return []


def build(cfg: Config, store: Store, video: dict, log: Callable[[str], None]) -> dict:
    """Takes the place of the download step. Returns fields for the video's row."""
    try:
        return _build(cfg, store, video, log)
    except VoiceBusy:
        voice = narration.leave_online(cfg, store, video)
        if not voice:
            raise
        note = f"Giọng qua mạng không trả lời: đọc lại từ đầu bằng giọng trên máy ({voice.removeprefix('vieneu:')})"
        store.log(video["id"], "create", "warning", note)
        log(note)
        return _build(cfg, store, video, log)


def _build(cfg: Config, store: Store, video: dict, log: Callable[[str], None]) -> dict:
    from ..engines import tts
    from ..engines.translate import ChatConfig

    if key := store.setting(f"story:{video['id']}"):
        slug, d = Item(id=video["id"], source=CREATED, title="", page_url="", license="owned").slug(), {**cfg.dubbing, "voice": narration.of(cfg, store, video)}
        film = cfg.library / "created" / f"{slug}.mp4"
        made = stick.build(key, cfg.library / "dubbed" / slug, film, tts.get(d["tts"], d["voice"]), log)
        return {"path": film, "title": made["title"], "attribution": made["credits"], "page_url": made["source"]}
    _ready(cfg)
    d, c = {**cfg.dubbing, "voice": narration.of(cfg, store, video)}, choices(cfg, store)
    slug = Item(id=video["id"], source=CREATED, title="", page_url="", license="owned").slug()
    film, topic = cfg.library / "created" / f"{slug}.mp4", video["title"] or ""
    made = create.make(cfg.library / "dubbed" / slug, film, ChatConfig.from_preset(d["translator"], d["model"], d["base_url"]).chat,
                       tts.get(d["tts"], d["voice"]), video["duration"] / 60 if video["duration"] else c["minutes"], topic, c["theme"],
                       store.created_titles(), [] if topic else trending(cfg, store, log), log=log,
                       article=store.setting(f"article:{video['id']}") or "")
    return {"path": film, "title": made["title"], "attribution": made["credits"], "page_url": made["source"]}
