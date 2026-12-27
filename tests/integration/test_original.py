"""The source video with its own voices, as a version of its own."""
import json
import subprocess
from pathlib import Path

import pytest

from vietdub import media, youtube
from vietdub.auto import options, orchestrator, publishing, versions
from vietdub.models import VietdubError
from test_versions import auto  # noqa: F401
from test_web import client, processed, project, pytestmark, setup_admin  # noqa: F401


def sound(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "md5", "-"], capture_output=True, text=True).stdout


def test_original_is_kept_cut_approved_and_published(auto):  # noqa: F811
    cfg, store, vid = processed(auto)
    assert vid + "@orig" not in {v["id"] for v in store.videos()}  # off unless chosen
    c = client(auto)
    token = setup_admin(c)
    page = c.get("/settings").text
    assert "Video gốc" in page and "3 video dài" in page
    form = {"csrf": token, "make_orig": "yes", "shorts_orig": "1", "publish_orig": "auto", "privacy": "private", "kids": "no", "action": "save"}
    for x in ("vi", "en", "ja"):
        form |= {f"make_{x}": "yes", f"shorts_{x}": "1", f"publish_{x}": "no"}
    assert "4 video dài" in c.post("/settings", data=form).text
    c.post("/youtube/channels", data={"csrf": token})
    youtube._save(cfg.library, {"id": "UC1", "title": "Kênh A", "refresh_token": "r", "connected_at": 1.0, "languages": []})
    c.post("/youtube/channels", data={"csrf": token, "lang_orig": "UC1"})
    assert publishing.channel_for(cfg.library, "orig")["id"] == "UC1"

    store.release(vid, "DUBBED")  # checked again: the chain adds what is now wanted
    orchestrator.run_once(cfg, store, log=lambda m: None)
    v = store.get(vid + "@orig")
    assert v["state"] in ("QC_PASS", "NEEDS_REVIEW") and v["shorts"] == "DONE", (v["error"], v["shorts_error"])
    out = Path(v["out_dir"])
    assert sound(out / "clip.orig.mp4") == sound(v["path"]) != ""
    assert "Hello 12" in (out / "clip.orig.srt").read_text(encoding="utf-8")
    assert "lồng tiếng" not in (out / "CREDITS.txt").read_text(encoding="utf-8") and "dub" not in (out / "CREDITS.txt").read_text(encoding="utf-8")
    assert (out / "shorts/short_01.mp4").is_file()
    assert not json.loads((out / "qc.json").read_text(encoding="utf-8"))["critical"]

    page = c.get("/review", params={"id": v["id"]}).text  # nothing to correct: the video's own page
    assert "Xem video" in page and "Lồng tiếng lại" not in page and "Video gốc" in page
    assert c.post("/review/save", json={"id": v["id"], "lines": []}, headers={"x-csrf-token": token}).status_code in (403, 409)
    store.release(v["id"], "READY")
    assert "Kênh A" in publishing.after_approval(cfg, store, v["id"])
    sent = {u["kind"]: json.loads(u["body"]) for u in store.uploads(v["id"])}
    assert set(sent) == {"long", "short_01"}
    assert all(b["status"]["containsSyntheticMedia"] is False for b in sent.values())
    assert "vietdub" not in sent["long"]["snippet"]["description"]
    assert sent["long"]["snippet"].get("defaultLanguage") == (versions.spoken(v) or None) != "orig"
    for page in ("/flow", "/publish", "/videos", "/settings"):
        assert c.get(page).status_code == 200


def test_original_of_a_created_video_is_refused(auto):  # noqa: F811
    cfg, store, vid = processed(auto)
    store.sql("UPDATE videos SET source = 'created' WHERE id = ?", (vid,))
    with pytest.raises(VietdubError, match="chính là bản gốc"):
        versions.create(cfg, store, store.get(vid), "orig")
    choice = options.load(cfg, store)
    choice["languages"]["orig"]["make"] = True
    options.save(store, choice)
    assert versions.chain(cfg, store, store.get(vid))[1] == []


def test_a_film_that_cannot_be_copied_is_encoded(tmp_path):
    odd, out = tmp_path / "a.avi", tmp_path / "a.orig.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=2:s=160x120", "-f", "lavfi", "-i", "sine=d=2", "-c:v", "huffyuv",
                    "-c:a", "pcm_s16le", str(odd)], check=True)
    media.to_mp4(odd, out)
    assert abs(media.duration(out) - 2) < 0.2 and [p.name for p in tmp_path.glob("*.mp4")] == [out.name]
