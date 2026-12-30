"""Make several ready stories in one go and publish each, with its shorts, at a time of its own.
A person still approves every film; approving gives it the next free time."""
from __future__ import annotations

import json
import time

from .. import youtube
from ..models import TransientError, VietdubError
from . import creating, narration, options, publishing
from .config import Config
from .store import Store

MARGIN = 45 * 60  # between approving and the first publishing: uploading takes a while


def load(store: Store, video_id: str) -> dict | None:
    """{"films", "first", "last", "kids", "at"}: films a day, between which hours, and the time it got."""
    raw = store.setting(f"plan:{video_id}")
    return json.loads(raw) if raw else None


def _save(store: Store, video_id: str, plan: dict) -> None:
    store.set_setting(f"plan:{video_id}", json.dumps(plan))


def start(cfg: Config, store: Store, keys: list[str], films, first, last, kids: str, voice: str = "") -> list[str]:
    """Queue the films. Everything that would stop them from being published later is refused now."""
    try:
        films, first, last = int(films), int(first), int(last)
    except (TypeError, ValueError):
        raise VietdubError("Số phim mỗi ngày và giờ đăng phải là số.") from None
    if not 1 <= films <= 10 or not 0 <= first < last <= 24:
        raise VietdubError("Mỗi ngày từ 1 đến 10 phim, và giờ bắt đầu phải trước giờ kết thúc.")
    if kids not in ("yes", "no"):
        raise VietdubError("Hãy chọn phim có dành cho trẻ em hay không (YouTube bắt buộc khai báo).")
    known = {s["key"]: s["video"] for s in creating.stories(store)}
    keys = list(dict.fromkeys(keys))
    if not keys:
        raise VietdubError("Chưa chọn kịch bản nào.")
    if any(k not in known or known[k] for k in keys):
        raise VietdubError("Có kịch bản không còn, hoặc đã làm rồi. Hãy tải lại trang.")
    if not youtube.configured():
        raise VietdubError("Chưa thiết lập YouTube. Xem trang Phát hành.")
    channel = publishing.channel_for(cfg.library, None)
    if not channel:
        raise VietdubError("Chưa có kênh nhận bản tiếng Việt. Kết nối hoặc chọn kênh ở trang Phát hành.")
    if options.of(cfg, store, None)["publish"] == "no":
        raise VietdubError("Bản tiếng Việt đang đặt là không đăng. Đổi ở trang Cài đặt.")
    try:
        allowed = youtube.long_uploads(cfg.library, channel["id"])
    except TransientError:
        allowed = ""  # no connection now says nothing about later
    if allowed == "eligible":
        raise VietdubError("Kênh chưa xác minh số điện thoại nên chưa đăng được video dài hơn 15 phút. Mở youtube.com/verify, xác minh xong rồi bấm lại.")
    if allowed == "disallowed":
        raise VietdubError("YouTube đang không cho kênh này đăng video dài hơn 15 phút. Xem lý do trong YouTube Studio.")
    voice = voice or narration.chosen(cfg, store)
    made = []
    for key in keys:
        vid = f"created:{store.count_created() + 1:04d}"
        # before the film is queued: a quick worker must already see it
        _save(store, vid, {"films": films, "first": first, "last": last, "kids": kids == "yes", "at": None})
        if voice:
            narration.assign(store, vid, voice)
        if creating.add_story(store, key) != vid:
            raise VietdubError(f"Có video khác vừa được thêm nên mới xếp được {len(made)} phim. Hãy chọn lại các phim còn thiếu.")
        made.append(vid)
    return made


def _step(plan: dict) -> float:
    return (plan["last"] - plan["first"]) * 3600 / plan["films"]


def next_time(plan: dict, taken: list[float], now: float) -> float:
    """The first of the day's times nobody has, evenly spread between the two hours."""
    y, m, d = time.localtime(now)[:3]
    for day in range(400):
        for k in range(plan["films"]):
            t = time.mktime((y, m, d + day, 0, 0, plan["first"] * 3600 + round(_step(plan) * k), 0, 0, -1))
            if t >= now + MARGIN and all(abs(t - other) >= _step(plan) / 2 for other in taken):
                return t
    raise VietdubError("Lịch đăng đã kín.")


def schedule(cfg: Config, store: Store, video_id: str, username: str | None = None) -> str:
    """Queue what an approved film has and was not queued yet. Shorts cut later come by the next call."""
    video, plan = store.get(video_id), load(store, video_id)
    try:
        channel = publishing.channel_for(cfg.library, None)
        if not channel:
            raise VietdubError("chưa có kênh nhận bản tiếng Việt")
        rows, now = publishing.items(store, video), time.time()
        new = [r for r in rows if not r["done"] and not (r["upload"] and r["upload"]["state"] in ("QUEUED", "RUNNING", "CANCELLED", publishing.REMOVED))]
        if any(r["kind"] == publishing.LONG for r in new) and (not plan["at"] or plan["at"] < now + 600):
            others = [load(store, v["id"]) for v in store.videos() if v["id"] != video_id and v["source"] == video["source"] and v["state"] != "DELETED"]
            plan["at"] = next_time(plan, [p["at"] for p in others if p and p["at"]], now)
            _save(store, video_id, plan)
        texts, base = publishing.prepared(rows), plan["at"] or now
        for r in new:
            n = rows.index(r)  # 0 is the film, its shorts follow before the next film
            at = max(base + _step(plan) * n / len(rows), now + 600 + 300 * n)
            publishing.queue(cfg, store, video, {r["kind"]: r["title"]}, channel["id"], privacy="private", made_for_kids=plan["kids"],
                             synthetic=True, texts=texts, publish_at=at, username=username)
        if not new:
            return "Phim này đã được xếp lịch từ trước."
        when = time.strftime("%H:%M ngày %d/%m", time.localtime(base))
        later = "" if len(rows) > 1 else " Short cắt xong sẽ tự được xếp lịch theo."
        return f"Đã xếp lịch {len(new)} video lên kênh {channel['title']}, phim công khai lúc {when}.{later}"
    except VietdubError as exc:
        message = f"Không xếp được lịch đăng: {exc}"
        store.log(video_id, "publish", "warning", message)
        return message
