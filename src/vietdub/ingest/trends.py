"""Which channels on a topic are being watched right now, from the official YouTube Data API.

Reads public numbers only and downloads no video. The API does not say whether a channel
earns money, so nothing here guesses at revenue.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Callable

from ..models import TransientError, VietdubError
from .catalog import Item

API = "https://www.googleapis.com/youtube/v3/"
SHORT_SECONDS = 180  # the API has no "is a Short" field; length is the closest public signal
KEEP_DAYS = 30  # YouTube API policy: stored data is refreshed or deleted within 30 days
SOURCE = "youtube_trends"

Get = Callable[[str, dict], dict]

_STOP = set("""và là của có cho không với một những các này đó khi thì mà ở ra vào người tôi bạn anh em như được đã
đang sẽ rất nhất cái gì sao nào the a an of to in on for and is are you your my this that with how what it i shorts short
video youtube viral trending""".split())


def api_client(key: str | None = None) -> Get:
    key = key or os.environ.get("YOUTUBE_API_KEY")
    if not key:
        raise VietdubError("Thiếu biến môi trường YOUTUBE_API_KEY. Tạo khoá miễn phí: Google Cloud Console → bật "
                           "YouTube Data API v3 → Credentials → Create API key.")

    def get(path: str, params: dict) -> dict:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
        req = urllib.request.Request(f"{API}{path}?{query}", headers={"X-Goog-Api-Key": key, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            try:
                error = json.load(exc)["error"]
                reason, message = (error.get("errors") or [{}])[0].get("reason", ""), error.get("message", "")
            except (ValueError, KeyError, TypeError, AttributeError):
                reason, message = "", ""
            if reason in ("quotaExceeded", "dailyLimitExceeded"):
                raise VietdubError("Đã hết hạn mức YouTube API hôm nay; thử lại ngày mai.")
            kind = TransientError if exc.code == 429 or exc.code >= 500 else VietdubError
            raise kind(f"YouTube API trả về HTTP {exc.code}: {message or reason or 'không rõ lý do'}")
        except (urllib.error.URLError, TimeoutError) as exc:
            raise TransientError(f"Không kết nối được YouTube API: {getattr(exc, 'reason', exc)}")
        except ValueError:
            raise TransientError("YouTube API trả về dữ liệu không phải JSON.")

    return get


def seconds_of(iso: str | None) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _when(iso: str | None) -> float:
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _batches(ids: list[str]) -> list[list[str]]:
    return [ids[i:i + 50] for i in range(0, len(ids), 50)]


def _videos(get: Get, ids: list[str]) -> list[dict]:
    out = []
    for batch in _batches(ids):
        for v in get("videos", {"part": "snippet,statistics,contentDetails,status", "id": ",".join(batch)}).get("items", []):
            out.append(_video(v))
    return out


def _video(raw: dict) -> dict:
    sn = raw.get("snippet", {})
    return {
        "id": raw["id"], "title": sn.get("title", ""), "channel_id": sn.get("channelId", ""),
        "channel": sn.get("channelTitle", ""), "published": _when(sn.get("publishedAt")),
        "language": sn.get("defaultAudioLanguage") or "",
        "views": int(raw.get("statistics", {}).get("viewCount") or 0),
        "seconds": seconds_of(raw.get("contentDetails", {}).get("duration")),
        "cc": raw.get("status", {}).get("license") == "creativeCommon",
        "url": f"https://www.youtube.com/watch?v={raw['id']}",
    }


def keywords(titles: list[str], top: int = 8) -> list[str]:
    """Words used in at least two titles, most frequent first."""
    count: Counter = Counter()
    for title in titles:
        count.update({w for w in re.findall(r"#?\w+", title.lower()) if len(w) > 1 and w not in _STOP and not w.isdigit()})
    return [w for w, n in count.most_common(top) if n > 1]


def _channel(raw: dict, uploads: list[dict], days: int, now: float) -> dict:
    stats, sn = raw.get("statistics", {}), raw.get("snippet", {})
    recent = [v for v in uploads if v["published"] >= now - days * 86400]
    subs = None if stats.get("hiddenSubscriberCount") else int(stats.get("subscriberCount") or 0)
    middle = int(median(v["views"] for v in recent)) if recent else 0
    best = sorted(recent, key=lambda v: v["views"], reverse=True)[:5]
    # the uploads list holds the newest 50; a busier channel is measured over the days they cover
    span = float(days)
    if recent and len(recent) == len(uploads) >= 50:
        span = max((now - min(v["published"] for v in recent)) / 86400, 1.0)
    return {
        "id": raw["id"], "name": sn.get("title", raw["id"]), "url": f"https://www.youtube.com/channel/{raw['id']}",
        "subscribers": subs, "uploads": len(recent), "uploads_per_week": round(len(recent) / span * 7, 1),
        "views_per_day": round(sum(v["views"] for v in recent) / span),
        "median_views": middle,
        "median_seconds": int(median(v["seconds"] for v in recent)) if recent else 0,
        "shorts_share": round(sum(0 < v["seconds"] <= SHORT_SECONDS for v in recent) / len(recent), 2) if recent else 0.0,
        # a small channel whose typical video reaches more people than subscribe to it
        "breakout": bool(subs is not None and 0 < subs < 100_000 and len(recent) >= 3 and middle > subs),
        "best": best, "keywords": keywords([v["title"] for v in recent]),
    }


def scan(get: Get, query: str = "", region: str = "VN", language: str = "vi", days: int = 30,
         channels: int = 15, shorts_only: bool = True, now: float | None = None) -> dict:
    """Rank channels by the views their recent uploads collect per day. Without a query the
    regional "most popular" chart is the starting point."""
    if not re.fullmatch(r"[A-Za-z]{2}", region):
        raise VietdubError("Mã quốc gia gồm 2 chữ cái, ví dụ VN, US.")
    if not 1 <= days <= 365 or not 1 <= channels <= 50:
        raise VietdubError("Số ngày từ 1 đến 365, số kênh từ 1 đến 50.")
    now = now or time.time()
    query, region = query.strip(), region.upper()
    if query:
        since = datetime.fromtimestamp(now - days * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        found = get("search", {"part": "snippet", "type": "video", "q": query, "order": "viewCount", "maxResults": 50,
                               "publishedAfter": since, "regionCode": region, "relevanceLanguage": language,
                               "videoDuration": "short" if shorts_only else None})
        hits = _videos(get, [i["id"]["videoId"] for i in found.get("items", []) if i.get("id", {}).get("videoId")])
        # Creative Commons videos on the same topic: the ones that may be reused after a check
        free = get("search", {"part": "snippet", "type": "video", "q": query, "order": "viewCount", "maxResults": 25,
                              "videoLicense": "creativeCommon", "regionCode": region})
        reusable = _videos(get, [i["id"]["videoId"] for i in free.get("items", []) if i.get("id", {}).get("videoId")])
    else:
        chart = get("videos", {"part": "snippet,statistics,contentDetails,status", "chart": "mostPopular",
                               "regionCode": region, "maxResults": 50})
        hits = [_video(v) for v in chart.get("items", [])]
        reusable = list(hits)
    if shorts_only:
        hits = [v for v in hits if 0 < v["seconds"] <= SHORT_SECONDS]
    views: Counter = Counter()
    for v in hits:
        views[v["channel_id"]] += v["views"]
    ids = [c for c, _ in views.most_common(channels) if c]
    rows = []
    if ids:
        raw = [c for batch in _batches(ids)
               for c in get("channels", {"part": "snippet,statistics,contentDetails", "id": ",".join(batch)}).get("items", [])]
        for ch in raw:
            playlist = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
            uploads: list[dict] = []
            if playlist:
                try:
                    page = get("playlistItems", {"part": "contentDetails", "playlistId": playlist, "maxResults": 50})
                    uploads = _videos(get, [i["contentDetails"]["videoId"] for i in page.get("items", [])])
                except TransientError:
                    raise
                except VietdubError as exc:
                    if "HTTP 404" not in str(exc):  # 404: a channel without public uploads
                        raise
            rows.append(_channel(ch, uploads, days, now))
    rows.sort(key=lambda r: r["views_per_day"], reverse=True)
    return {"query": query, "region": region, "days": days, "shorts_only": shorts_only, "scanned_at": now,
            "channels": rows, "keywords": keywords([v["title"] for v in hits], 15),
            "reusable": [v for v in reusable if v["cc"]]}


# --- saved reports

def _folder(library: Path) -> Path:
    return library / "trends"


def save(library: Path, report: dict) -> Path:
    folder = _folder(library)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{int(report['scanned_at'] * 1000)}.json"
    (folder / name).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return folder / name


def reports(library: Path, now: float | None = None) -> list[dict]:
    """Saved reports, newest first. Reports past the retention period are deleted."""
    out = []
    for path in _folder(library).glob("*.json"):
        if not path.stem.isdigit():
            continue
        if int(path.stem) / 1000 < (now or time.time()) - KEEP_DAYS * 86400:
            path.unlink(missing_ok=True)
            continue
        try:
            out.append({**json.loads(path.read_text(encoding="utf-8")), "key": path.stem})
        except ValueError:
            continue
    return sorted(out, key=lambda r: int(r["key"]), reverse=True)


def to_item(video: dict) -> Item:
    """A Creative Commons video as a library item. Anything else is refused."""
    if not video.get("cc"):
        raise VietdubError("Video này dùng giấy phép YouTube chuẩn, không được tải và làm lại. "
                           "Hãy xin phép chủ kênh rồi thêm kênh ở mục Nguồn kèm văn bản cho phép.")
    return Item(id=f"youtube:{video['id']}", source=SOURCE, title=video["title"], page_url=video["url"],
                license="cc-by", attribution=video["channel"], language=(video.get("language") or "")[:2])
