"""From a topic to videos we may reuse: ideas from the AI, search words, and one search across
the places that publish under open licences."""
from __future__ import annotations

import re

from .. import create, usage
from ..ingest import archive, commons, ytdlp
from ..ingest.catalog import Item
from ..models import VietdubError
from ..rights import check_rights
from . import creating, describe
from .config import Config, Source, validate_source
from .store import Store

PLACES = {"youtube": "YouTube (Creative Commons)", "commons": "Wikimedia Commons", "archive": "Internet Archive"}
_KINDS = {"youtube": "youtube_cc", "commons": "commons", "archive": "archive"}


def words(text: str) -> str:
    """Only letters, digits and spaces: the search services read other signs as commands."""
    return " ".join(re.sub(r"[^\w\s]|_", " ", text).split())[:100]


def suggest(cfg: Config, store: Store, field: str = "") -> list[dict]:
    """[{"title", "wiki", "search"}] that were not made before."""
    chosen = creating.choices(cfg, store)
    with usage.step("topic"):
        rows = create.suggest_topics(describe._chat(cfg), " ".join(field.split())[:100] or chosen["theme"],
                                     [*store.created_titles(), *chosen["topics"]], creating.trending(cfg, store, lambda m: None))
    return [{**r, "search": words(r["search"]) or words(r["wiki"])} for r in rows[:8]]


def keywords(cfg: Config, topic: str) -> str:
    """English search words for a topic: nearly all open-licence videos are described in English."""
    topic = " ".join(topic.split())[:100]
    if not topic:
        raise VietdubError("Hãy nhập chủ đề.")
    with usage.step("topic"):
        answer = create._json(describe._chat(cfg)(
            "Bạn đổi chủ đề thành từ khoá tìm video.",
            f"Chủ đề: {topic}\nViết 1–4 từ tiếng Anh thông dụng nhất để tìm video về chủ đề này.\n"
            'Dạng trả về: {"search": "từ khoá tiếng Anh"}'), dict) or {}
    return words(str(answer.get("search") or "")) or words(topic)


def search(place: str, query: str, limit: int = 6) -> list[Item]:
    query = words(query)
    if not query:
        raise VietdubError("Hãy nhập chủ đề.")
    if place not in PLACES:
        raise VietdubError("Nơi tìm không hợp lệ.")
    items = {"youtube": ytdlp.search_youtube_cc, "commons": commons.search, "archive": archive.search}[place](query, limit)
    good = []
    for item in items:
        try:
            check_rights(item.license, item.page_url, item.attribution)
        except VietdubError:
            continue
        good.append(item)
    return good


def watch(topic: str, query: str) -> list[Source]:
    """Search for this topic once a day in every place. What is found still waits for a person to confirm the rights."""
    query, label = words(query), words(topic)[:35]
    if not query or not label:
        raise VietdubError("Hãy nhập chủ đề.")
    return [validate_source(f"{label} · {name.split(' (')[0]}", _KINDS[place], {"query": query}, "needs_approval", None, 1440, 3)
            for place, name in PLACES.items()]
