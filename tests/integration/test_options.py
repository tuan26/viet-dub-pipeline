"""Choosing on the dashboard what is made and what is published."""
import json
import re

import pytest

from vietdub import youtube
from vietdub.auto import creating, options, orchestrator, publishing
from vietdub.auto.store import Store
from vietdub.models import VietdubError
from test_create import setup, world  # noqa: F401
from test_web import add_user, client, login, pytestmark, setup_admin  # noqa: F401

BASE = {"make_orig": "no", "shorts_orig": "0", "publish_orig": "no", "make_en": "yes", "make_ja": "no", "shorts_vi": "2", "shorts_en": "0", "shorts_ja": "0", "publish_vi": "auto", "publish_en": "no",
        "publish_ja": "no", "privacy": "private", "kids": "no", "action": "save"}


def test_choices_decide_what_is_made_and_published(tmp_path, world):  # noqa: F811
    cfg, store = setup(tmp_path, 'extra_languages = ["en", "ja"]\n[shorts]\nmin_seconds = 8\nmax_seconds = 15\n')
    c = client(tmp_path)
    token = setup_admin(c)
    page = c.get("/settings").text
    assert "3 video dài" in page and "Đang theo pipeline.toml" in page
    youtube._save(cfg.library, {"id": "UC1", "title": "Kênh A", "refresh_token": "r", "connected_at": 1.0, "languages": ["vi", "en"]})
    page = c.post("/settings", data={"csrf": token, **BASE}).text
    assert "2 video dài" in page and "tối đa 2 Short" in page and "tự đăng</b> lên kênh Kênh A" in page and "không đăng" in page

    vid = creating.add(cfg, store, "Núi lửa")
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert {v["target"] for v in store.videos()} == {None, "en"}  # no Japanese
    main, english = store.get(vid), store.versions(vid)[0]
    assert (main["shorts"], english["shorts"]) == ("DONE", None), (main["shorts_error"], english["error"])
    made = len(json.loads((tmp_path / "library/dubbed" / main["out_dir"].split("/")[-1] / "shorts/shorts.json").read_text(encoding="utf-8"))["shorts"])
    assert 1 <= made <= 2

    for v in (main, english):
        store.release(v["id"], "READY")
    assert publishing.after_approval(cfg, store, english["id"]) is None
    with pytest.raises(VietdubError, match="không đăng"):
        publishing.queue(cfg, store, store.get(english["id"]), {"long": "x"}, "UC1", privacy="private", made_for_kids=False)
    assert "đang đặt là không đăng" in c.get("/video", params={"id": english["id"]}).text
    assert "Đã xếp hàng" in publishing.after_approval(cfg, store, vid)
    sent = store.uploads()
    assert len(sent) == 1 + made and {u["video_id"] for u in sent} == {vid}
    assert json.loads(sent[0]["body"])["status"]["selfDeclaredMadeForKids"] is False


def test_form_is_checked_and_can_be_undone(tmp_path, world):  # noqa: F811
    cfg, store = setup(tmp_path)
    c = client(tmp_path)
    token = setup_admin(c)
    for bad in ({"shorts_vi": "21"}, {"shorts_en": "-1"}, {"shorts_ja": "x"}, {"publish_vi": "maybe"}, {"privacy": "x"}, {"kids": ""}):
        assert "Chưa lưu" in c.post("/settings", data={"csrf": token, **BASE, **bad}).text, bad
        assert not options.load(cfg, store)["saved"]
    page = c.post("/settings", data={"csrf": token, **BASE, "shorts_vi": "7", "kids": ""}).text
    assert re.search(r'name="shorts_vi"[^>]*value="7"', page)  # what was filled in is kept
    assert not re.search(r'name="shorts_vi"[^>]*value="7"', c.get("/settings").text)
    c.post("/settings", data={"csrf": token, **BASE, "make_en": "no", "publish_vi": "manual", "kids": ""})
    now = options.load(cfg, store)
    assert now["saved"] and now["languages"]["vi"] == {"make": True, "shorts": 2, "publish": "manual"} and not now["languages"]["en"]["make"]
    add_user(c, token, "rev", "reviewer")
    other = client(tmp_path)
    theirs = login(other, "rev")
    assert re.search(r"<fieldset[^>]*disabled", other.get("/settings").text)
    assert other.post("/settings", data={"csrf": theirs, **BASE}).status_code == 403
    c.post("/settings", data={"csrf": token, "action": "reset"})
    assert not options.load(cfg, store)["saved"]
