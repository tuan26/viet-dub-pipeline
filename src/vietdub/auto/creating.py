"""When to make a video ourselves, and the worker step that does it in place of a download."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable

from .. import create
from ..ingest import trends
from ..ingest.catalog import Item
from ..models import VietdubError
from ..rights import CREATED
from .config import Config
from .store import Store


def _ready(cfg: Config) -> None:
    if cfg.dubbing["translator"] == "none":
        raise VietdubError("Cần AI viết kịch bản: đặt translator trong [dubbing] là auto, hoặc tên một dịch vụ.")


def add(cfg: Config, store: Store, topic: str = "", minutes: float | None = None) -> str | None:
    """Queue one video to make; without a topic the AI chooses, without minutes the configured length is used.
    None when another worker was first."""
    _ready(cfg)
    if minutes is not None and not 1 <= minutes <= 15:
        raise VietdubError("Thời lượng phải từ 1 đến 15 phút.")
    topic = " ".join(topic.split())[:100]
    vid = f"created:{store.count_created() + 1:04d}"
    done = store.add({"id": vid, "source": CREATED, "title": topic, "license": "owned", "language": "vi", "state": "APPROVED",
                      "duration": minutes and minutes * 60,  # the wanted length, until the film exists
                      "rights_basis": "video tự dựng từ lời dẫn AI và ảnh giấy phép mở"})
    return vid if done else None


def when_idle(cfg: Config, store: Store) -> str | None:
    """Queue a video when no usable one turned up for a while and nothing is being processed."""
    c = cfg.create
    if not c["enabled"] or store.busy_or_recent(time.time() - c["after_hours"] * 3600) \
            or store.count_created(time.time() - 7 * 86400) >= c["per_week"]:
        return None
    vid = add(cfg, store)
    if vid:
        store.log(vid, "create", "info", f"Không có video phù hợp trong {c['after_hours']:g} giờ qua: tự tạo một video")
    return vid


def _trending(cfg: Config, log: Callable[[str], None]) -> list[str]:
    """Titles people watch now in the channel's field. Optional: any problem means none."""
    try:
        theme = cfg.create["theme"][:100]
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
    from ..engines import tts
    from ..engines.translate import ChatConfig

    _ready(cfg)
    d = cfg.dubbing
    slug = Item(id=video["id"], source=CREATED, title="", page_url="", license="owned").slug()
    film, topic = cfg.library / "created" / f"{slug}.mp4", video["title"] or ""
    made = create.make(cfg.library / "dubbed" / slug, film, ChatConfig.from_preset(d["translator"], d["model"], d["base_url"]).chat,
                       tts.get(d["tts"], d["voice"]), video["duration"] / 60 if video["duration"] else cfg.create["minutes"], topic, cfg.create["theme"],
                       store.created_titles(), [] if topic else _trending(cfg, log), log=log)
    return {"path": film, "title": made["title"], "attribution": made["credits"], "page_url": made["source"]}
