"""Shorts with the real ffmpeg on a generated clip."""
import json
import shutil
import subprocess

import pytest

from vietdub import cli, shorts
from vietdub.models import Segment, VietdubError
from vietdub.rights import check_rights
from test_web import client, processed, project, setup_admin  # noqa: F401

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
RIGHTS = check_rights("cc-by", "https://example.org/v", "Jane")
LINES = [Segment(i + 1, i * 3.0, i * 3.0 + 2.5, f"Câu số {i + 1}.") for i in range(10)]
SMALL = {"count": 2, "min_seconds": 5.0, "max_seconds": 8.0}


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("v") / "it's a clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=30:size=320x180:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=220:duration=30", "-shortest", str(path)], check=True)
    return path


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json",
                          str(path)], capture_output=True, text=True).stdout
    info = json.loads(out)
    picture = next(s for s in info["streams"] if s["codec_type"] == "video")
    return picture["width"], picture["height"], len(info["streams"]), float(info["format"]["duration"])


@pytest.mark.parametrize("layout", ["blur", "crop"])
def test_makes_vertical_clips_with_credits(clip, tmp_path, layout):
    out = tmp_path / "it's out"
    rows = shorts.make(clip, LINES, out, RIGHTS, {**SMALL, "layout": layout}, log=lambda m: None)
    assert len(rows) == 2
    for row in rows:
        width, height, streams, seconds = probe(out / row["file"])
        assert (width, height, streams) == (1080, 1920, 2) and abs(seconds - row["seconds"]) < 0.3
        assert 5 <= row["seconds"] <= 8
    assert "Jane" in (out / "short_01.txt").read_text(encoding="utf-8")
    assert not list(out.glob("*.ass")) and not shorts.load(out, clip)["stale"]


def test_without_dialogue_goes_by_sound(clip, tmp_path):
    assert shorts.make(clip, [], tmp_path / "o", RIGHTS, {**SMALL, "count": 1}, log=lambda m: None)


def test_a_folder_with_other_files_is_never_replaced(clip, tmp_path):
    (tmp_path / "mine.txt").write_text("x")
    with pytest.raises(VietdubError, match="thư mục trống"):
        shorts.make(clip, LINES, tmp_path, RIGHTS, SMALL)
    assert (tmp_path / "mine.txt").exists()


def test_clips_follow_line_borders_and_do_not_overlap():
    picked = shorts.select(shorts.candidates(LINES, 30, [], 5, 8), 4)
    spans = sorted((c.start, c.end) for c in picked)
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    assert all(not any(s.start < c.end < s.end or s.start < c.start < s.end for s in LINES) for c in picked)


def test_ai_chooses_among_candidates_only():
    pool = shorts.select(shorts.candidates(LINES, 30, [], 5, 8), 3)
    reply = 'Đây:\n[{"id": 2, "title": "Hay"}, {"id": 99, "title": "x"}, {"id": 2, "title": "lặp"}]'
    picked = shorts.choose_with_ai(pool, LINES, 2, lambda s, u: reply)
    assert [c.title for c in picked] == ["Hay"] and picked[0] is pool[1]
    assert shorts.choose_with_ai(pool, LINES, 2, lambda s, u: "không biết") is None


def test_captions_are_relative_to_the_clip_and_escape_ass_commands():
    text = shorts.captions([Segment(1, 9.0, 12.0, "{\\an8}một hai ba bốn năm sáu bảy tám chín mười")], 10.0, 11.0)
    rows = [r for r in text.splitlines() if r.startswith("Dialogue")]
    assert rows[0].startswith("Dialogue: 0,0:00:00.00,") and rows[-1].split(",")[2] == "0:00:01.00"
    assert "{" not in "".join(rows) and "\\" not in "".join(rows)


@pytest.mark.parametrize("count", range(1, 40))
def test_captions_show_every_word_once_in_order(count):
    said = " ".join(f"từ{n}" for n in range(count))
    rows = [r.split("Main,")[1] for r in shorts.captions([Segment(1, 0.0, 30.0, said)], 0.0, 30.0).splitlines() if r.startswith("Dialogue")]
    assert " ".join(rows) == said


def test_written_permission_must_cover_cutting(clip, tmp_path):
    base = ["shorts", str(clip), "-o", str(tmp_path / "o"), "--source", "Studio A", "--license"]
    assert cli.main(base + ["licensed"]) == 2
    assert cli.main(["shorts", str(clip)]) == 2  # no rights declared at all


def test_dashboard_queue_worker_and_download(project):  # noqa: F811
    from vietdub.auto import orchestrator

    cfg, store, vid = processed(project)
    cfg.shorts.update(min_seconds=5.0, max_seconds=6.0, count=1)
    c = client(project)
    token = setup_admin(c)
    post = lambda **d: c.post("/video/shorts", data={"csrf": token, "id": vid, **d})  # noqa: E731
    store.release(vid, "REJECTED")
    assert "Chỉ cắt được video đã lồng tiếng" in post().text and store.get(vid)["shorts"] is None
    store.release(vid, "NEEDS_REVIEW")  # a draft can be cut; approving comes later
    post()
    assert store.get(vid)["shorts"] == "QUEUED" and not store.queue_shorts(vid)
    orchestrator.run_once(cfg, store, log=lambda m: None)
    v = store.get(vid)
    assert (v["state"], v["shorts"], v["shorts_error"]) == ("NEEDS_REVIEW", "DONE", None)
    page = c.get("/video", params={"id": vid}).text
    assert "short_01.mp4" in page
    assert c.get("/media", params={"id": vid, "kind": "short", "name": "short_01.mp4"}).status_code == 200
    assert c.get("/media", params={"id": vid, "kind": "short", "name": "../report.json"}).status_code == 404


def test_abandoned_job_returns_to_the_queue(project):  # noqa: F811
    _, store, vid = processed(project)
    store.release(vid, "READY")
    store.queue_shorts(vid)
    assert store.claim_shorts("w1")["id"] == vid and store.claim_shorts("w2") is None
    store.update(vid, shorts_at=1.0)
    store.touch(vid, "w1")
    assert store.recover_stale(60) == []
    store.update(vid, shorts_at=1.0)
    assert store.recover_stale(60) == [vid] and store.get(vid)["shorts"] == "QUEUED"


def test_trends_page_adds_only_creative_commons(project, monkeypatch):  # noqa: F811
    from vietdub.ingest import trends

    cfg, store, _ = processed(project)
    c = client(project)
    token = setup_admin(c)
    video = {"id": "abc", "title": "<b>CC</b>", "channel": "Jane", "url": "https://www.youtube.com/watch?v=abc", "views": 1, "seconds": 60}
    channel = {"id": "C", "name": "Kênh C", "url": "https://x", "subscribers": None, "uploads": 1, "uploads_per_week": 1.0, "views_per_day": 5,
               "median_views": 5, "median_seconds": 30, "shorts_share": 1.0, "breakout": False, "best": [video], "keywords": []}
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    monkeypatch.setattr(trends, "scan", lambda *a, **k: {"query": "q", "region": "VN", "days": 30, "scanned_at": trends.time.time(),
                                                         "channels": [channel], "keywords": [], "reusable": [{**video, "cc": True},
                                                                                                             {**video, "id": "no", "cc": False}]})
    page = c.post("/trends/scan", data={"csrf": token, "query": "q", "shorts_only": "1"}).text
    assert "Kênh C" in page and "<b>CC</b>" not in page
    key = trends.reports(cfg.library)[0]["key"]
    c.post("/trends/add", data={"csrf": token, "key": key, "video": "abc"})
    assert store.get("youtube:abc")["state"] == "AWAITING_RIGHTS"
    c.post("/trends/add", data={"csrf": token, "key": key, "video": "no"})
    assert "youtube:no" not in {v["id"] for v in store.videos()}
