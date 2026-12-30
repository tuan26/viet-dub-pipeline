"""Several ready stories made in one go, approved, and published at times of their own."""
import json
import time

import pytest

pytest.importorskip("cv2")
pytest.importorskip("PIL")

from test_create import setup  # noqa: E402
from test_stick import STORY  # noqa: E402
from test_web import client, pytestmark, setup_admin  # noqa: E402,F401
from test_youtube import google, link  # noqa: E402,F401
from vietdub import youtube  # noqa: E402
from vietdub.auto import orchestrator, planned, publishing  # noqa: E402
from vietdub.stick import film  # noqa: E402

HEAD = "tags: một, ba\nshort: 1-1 | Chữ / trên hình | Đoạn đầu\nshort: 2-3 | Chữ | Đoạn sau\nshort: 8-9 | Chữ | Không có\n== Một"


@pytest.fixture
def ready(tmp_path, monkeypatch, google):  # noqa: F811
    (tmp_path / "s").mkdir()
    for name in ("mot", "hai"):
        (tmp_path / "s" / f"{name}.txt").write_text(STORY.replace("== Một", HEAD, 1).replace("Thử", name).replace("1348", name), encoding="utf-8")
    monkeypatch.setattr(film, "STORIES", tmp_path / "s")
    cfg, store = setup(tmp_path, create_options="")
    cfg.dubbing["translator"] = "none"
    c = client(tmp_path)
    return cfg, store, c, setup_admin(c)


def ask(c, token, **change):
    return c.post("/find/plan", data={"csrf": token, "story": ["mot", "hai"], "films": "2", "first": "0", "last": "24", "kids": "no", **change}).text


def test_from_the_button_to_the_channel(ready, google, monkeypatch):  # noqa: F811
    cfg, store, c, token = ready
    assert "Chưa có kênh" in ask(c, token) and not store.videos()
    link(cfg)
    for change, reason in (({"kids": ""}, "trẻ em"), ({"films": "11"}, "1 đến 10"), ({"first": "9", "last": "9"}, "trước giờ kết thúc"),
                           ({"films": "x"}, "phải là số"), ({"story": []}, "Chưa chọn"), ({"story": "../x"}, "tải lại")):
        assert reason in ask(c, token, **change), change
    with monkeypatch.context() as m:
        m.setattr(youtube, "long_uploads", lambda *a: "eligible")
        assert "youtube.com/verify" in ask(c, token)
    assert not store.videos()

    assert "Đã xếp hàng 2 phim" in ask(c, token)
    assert "tải lại" in ask(c, token) and len(store.videos()) == 2  # not made twice
    orchestrator.run_once(cfg, store, log=lambda m: None)
    orchestrator.run_once(cfg, store, log=lambda m: None)
    first, second = sorted(store.videos(), key=lambda v: v["id"])
    assert not second["error"] and second["state"] in ("NEEDS_REVIEW", "QC_PASS"), (second["state"], second["error"], second["shorts"], second["shorts_error"])
    assert first["shorts"] == second["shorts"] == "DONE" and not store.uploads()  # nothing without approval
    assert "Xem và duyệt" in c.get("/find").text

    for v in (first, second):
        assert "Đã xếp lịch 3 video" in c.post("/video/action", data={"csrf": token, "id": v["id"], "action": "approve", "note": "ok"}).text
    assert "đã được xếp lịch từ trước" in planned.schedule(cfg, store, first["id"]) and len(store.uploads()) == 6
    while publishing.run_next(cfg, store, "w", log=lambda m: None):
        pass
    sent = {(s["meta"]["snippet"]["title"], s["meta"]["status"]["publishAt"]): (k, s["meta"]) for k, s in google.videos.items()}
    assert len(sent) == 6
    for name in ("mot", "hai"):
        (key, long), *shorts = [x for x in sorted(sent.values(), key=lambda x: x[1]["status"]["publishAt"]) if name in json.dumps(x[1])]
        assert long["snippet"]["title"] == name and "0:00 Một" in long["snippet"]["description"] and long["snippet"]["tags"] == ["một", "ba"]
        assert long["status"] | {"publishAt": 0} == {"privacyStatus": "private", "publishAt": 0, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
        assert [s["snippet"]["title"] for _, s in shorts] == ["Đoạn đầu", "Đoạn sau"]
        for _, s in shorts:
            assert f"https://youtu.be/{key}" in s["snippet"]["description"] and "{" not in s["snippet"]["description"] and "Twemoji" in s["snippet"]["description"]
    a, b = (planned.load(store, v["id"])["at"] for v in (first, second))
    assert abs(b - a) == 12 * 3600 and a > time.time() + 2600


def test_shorts_cut_after_approval_follow(ready):
    cfg, store, _, _ = ready
    link(cfg)
    vid = planned.start(cfg, store, ["mot"], 1, 0, 24, "yes")[0]
    real = orchestrator.Steps().shorts

    def approve_first(cfg, store, video):
        store.release(vid, "READY")
        assert "Short cắt xong" in publishing.after_approval(cfg, store, vid)
        return real(cfg, store, video)

    orchestrator.run_once(cfg, store, steps=orchestrator.Steps(shorts=approve_first), log=lambda m: None)
    rows = {u["kind"]: json.loads(u["body"])["status"] for u in store.uploads()}
    assert set(rows) == {"long", "short_01", "short_02"} and all(s["selfDeclaredMadeForKids"] for s in rows.values())
    assert rows["long"]["publishAt"] < rows["short_01"]["publishAt"] < rows["short_02"]["publishAt"]


def test_times_of_the_day():
    plan = {"films": 2, "first": 17, "last": 23}
    day = lambda d, h, m=0: time.mktime((2026, 12, 28 + d, h, m, 0, 0, 0, -1))  # noqa: E731
    assert planned.next_time(plan, [], day(0, 9)) == day(0, 17)
    assert planned.next_time(plan, [day(0, 17)], day(0, 9)) == day(0, 20)
    assert planned.next_time(plan, [day(0, 17)], day(0, 19, 30)) == day(1, 17)  # too close to upload in time
    assert planned.next_time(plan, [day(d, h) for d in (0, 1) for h in (17, 20)], day(0, 9)) == day(2, 17)


def test_a_time_that_passed_in_the_queue_is_moved(ready):
    _, store, _, _ = ready
    body = {"status": {"publishAt": "2020-01-01T00:00:00Z"}, "snippet": {"description": "Xem: {LINK}\nb"}}
    publishing._finish(store, {"video_id": "x"}, body)
    assert body["status"]["publishAt"] > time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 500))
    assert body["snippet"]["description"] == "b"  # the long video is not on YouTube


def test_films_get_the_chosen_voice_or_take_turns(ready, google, monkeypatch):  # noqa: F811
    from vietdub.engines import voices

    monkeypatch.setattr(voices, "installed", lambda: True)
    cfg, store, c, token = ready
    link(cfg)
    ask(c, token, voice=voices.ROTATE)
    assert [store.setting(f"narrator:{v['id']}") for v in sorted(store.videos(), key=lambda v: v["id"])] == list(voices.ROTATION[:2])
