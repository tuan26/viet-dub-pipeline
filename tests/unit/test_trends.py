import json
import time

import pytest

from vietdub.ingest import trends, ytdlp
from vietdub.models import TransientError, VietdubError

NOW = 1_800_000_000.0


def iso(days_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - days_ago * 86400))


def video(vid, channel, views, seconds=40, days_ago=5, cc=False, title="Mẹo nấu phở"):
    return {"id": vid, "snippet": {"title": title, "channelId": channel, "channelTitle": f"Kênh {channel}", "publishedAt": iso(days_ago)},
            "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": f"PT{seconds}S"},
            "status": {"license": "creativeCommon" if cc else "youtube"}}


VIDEOS = {v["id"]: v for v in [
    video("a1", "A", 9000), video("a2", "A", 6000), video("a3", "A", 3000), video("aold", "A", 10**9, days_ago=400),
    video("b1", "B", 90000), video("long", "C", 10**7, seconds=600), video("free", "D", 50, seconds=600, cc=True)]}
UPLOADS = {"UA": ["a1", "a2", "a3", "aold"], "UB": ["b1"]}


def fake(path, params):
    if path == "search":
        ids = ["free", "a1"] if params.get("videoLicense") else ["a1", "b1", "long"]
        return {"items": [{"id": {"videoId": i}} for i in ids]}
    if path == "videos":
        return {"items": [VIDEOS[i] for i in params["id"].split(",")]}
    if path == "playlistItems":
        return {"items": [{"contentDetails": {"videoId": i}} for i in UPLOADS[params["playlistId"]]]}
    return {"items": [{"id": c, "snippet": {"title": f"Kênh {c}"}, "statistics": {"subscriberCount": {"A": "1500", "B": "5000000"}[c]},
                       "contentDetails": {"relatedPlaylists": {"uploads": "U" + c}}} for c in params["id"].split(",")]}


def test_scan_ranks_channels_by_recent_views_and_ignores_old_and_long_videos():
    r = trends.scan(fake, "nấu ăn", now=NOW)
    assert [c["id"] for c in r["channels"]] == ["B", "A"]  # C only has a ten-minute video
    a = r["channels"][1]
    assert (a["uploads"], a["views_per_day"], a["median_views"], a["breakout"]) == (3, 600, 6000, True)
    assert not r["channels"][0]["breakout"]
    assert [v["id"] for v in r["reusable"]] == ["free"]  # a1 came back from the search but is not Creative Commons


def test_only_creative_commons_videos_become_library_items():
    cc, normal = trends._video(VIDEOS["free"]), trends._video(VIDEOS["b1"])
    item = trends.to_item(cc)
    assert (item.id, item.license, item.attribution) == ("youtube:free", "cc-by", "Kênh D")
    with pytest.raises(VietdubError, match="giấy phép YouTube chuẩn"):
        trends.to_item(normal)


def test_reports_are_deleted_after_the_retention_period(tmp_path):
    old = trends.save(tmp_path, {"scanned_at": NOW - 31 * 86400})
    trends.save(tmp_path, {"scanned_at": NOW - 86400, "query": "x"})
    assert [r["query"] for r in trends.reports(tmp_path, NOW)] == ["x"] and not old.exists()


def test_bad_options_and_missing_key(monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    with pytest.raises(VietdubError, match="YOUTUBE_API_KEY"):
        trends.api_client()
    with pytest.raises(VietdubError):
        trends.scan(fake, region="Vietnam")
    with pytest.raises(VietdubError):
        trends.scan(fake, days=0)


@pytest.mark.parametrize("iso_text,seconds", [("PT1M5S", 65), ("PT1H", 3600), ("P1DT1S", 86401), ("P0D", 0), (None, 0)])
def test_durations(iso_text, seconds):
    assert trends.seconds_of(iso_text) == seconds


@pytest.mark.parametrize("message,transient", [
    ("ERROR: unable to download webpage: The read operation timed out", True),
    ("ERROR: HTTP Error 503: Service Unavailable", True),
    ("ERROR: [youtube] x: Video unavailable", False),
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", False)])
def test_ytdlp_network_errors_are_retried_and_final_answers_are_not(message, transient):
    assert isinstance(ytdlp._failure(message), TransientError) is transient
