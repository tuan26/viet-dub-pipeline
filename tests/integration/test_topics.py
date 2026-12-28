"""Topics: AI ideas, the search for reusable videos, and which video is made next."""
import json

import pytest

from test_create import setup, world  # noqa: F401
from test_web import add_user, client, login, pytestmark, setup_admin  # noqa: F401
from vietdub import create
from vietdub.auto import creating, flow, topics
from vietdub.auto.sources import discover
from vietdub.auto import config as auto_config
from vietdub.ingest import archive, commons, ytdlp
from vietdub.ingest.catalog import Item
from vietdub.models import VietdubError


def test_ideas_and_search(tmp_path, world, monkeypatch):  # noqa: F811
    cfg, store = setup(tmp_path, create_options="enabled = false\n")
    asked = []

    def look(source):
        def search(query, limit):
            asked.append((source, query))
            if source == "archive":
                raise VietdubError("trang đang bảo trì")
            return [Item(f"{source}:1", source, "Volcano <b>", "https://x/1", "cc-by", "Jane", "en", "https://x/1.webm", seconds=65),
                    Item(f"{source}:2", source, "No author", "https://x/2", "cc-by"), Item(f"{source}:3", source, "NC", "https://x/3", "cc-by-nc", "J")]
        return search

    monkeypatch.setattr(ytdlp, "search_youtube_cc", look("youtube"))
    monkeypatch.setattr(commons, "search", look("commons"))
    monkeypatch.setattr(archive, "search", look("archive"))
    c = client(tmp_path)
    token = setup_admin(c)
    head = {"X-CSRF": token}
    ideas = c.post("/find/suggest", json={"field": "địa chất"}, headers=head).json()["topics"]
    assert {"title": "Bí mật núi lửa", "wiki": "Núi lửa", "search": "Núi lửa"} in ideas and "Lĩnh vực của kênh: địa chất" in world.asked[-1]
    monkeypatch.setattr(world, "chat", lambda *a: '{"search": "volcano (eruption): OR"}')
    assert c.post("/find/keywords", json={"topic": "Núi lửa"}, headers=head).json() == {"query": "volcano eruption OR"}
    assert "Hãy nhập chủ đề" in c.post("/find/keywords", json={"topic": " "}, headers=head).json()["error"]

    r = c.post("/find/search", json={"place": "commons", "query": 'a") OR (b'}, headers=head).json()
    assert [v["id"] for v in r["videos"]] == ["commons:1"] and asked == [("commons", "a OR b")]  # only usable licences
    assert "bảo trì" in c.post("/find/search", json={"place": "archive", "query": "a"}, headers=head).json()["error"]
    for bad in ({"place": "x", "query": "a"}, {"place": "commons", "query": "()"}, ["a"]):
        assert c.post("/find/search", json=bad, headers=head).status_code == 400
    assert c.post("/find/search", json={"place": "commons", "query": "a"}).status_code == 403

    assert "Hãy tìm lại" in c.post("/find/add", data={"csrf": token, "id": "commons:2", "license": "owned"}).text and not store.videos()
    assert "xác nhận quyền" in c.post("/find/add", data={"csrf": token, "id": "commons:1", "license": "owned"}).text
    v = store.get("commons:1")
    assert (v["state"], v["license"], v["attribution"], v["download_url"]) == ("AWAITING_RIGHTS", "cc-by", "Jane", "https://x/1.webm")
    assert c.post("/find/search", json={"place": "commons", "query": "a"}, headers=head).json()["videos"][0]["known"]

    add_user(c, token, "rev", "reviewer")
    other = client(tmp_path)
    theirs = login(other, "rev")
    assert "AI gợi ý" in other.get("/find").text
    for url in ("/find/add", "/find/watch", "/find/story", "/find/auto"):
        assert other.post(url, data={"csrf": theirs}).status_code == 403

    assert flow.stages(cfg, store)[0]["mode"] == "off"
    page = c.post("/find/watch", data={"csrf": token, "topic": "Núi lửa/đá", "query": "volcano"}).text
    assert "Núi lửa đá · YouTube" in page and flow.stages(cfg, store)[0]["mode"] == "auto"
    rows = store.source_rows()
    assert {r["type"] for r in rows} == {"youtube_cc", "commons", "archive"} and all(r["rights"] == "needs_approval" for r in rows)
    asked.clear()
    discover(auto_config.source_from_row(next(r for r in rows if r["type"] == "commons")))
    assert asked == [("commons", "volcano")]


def test_named_topics_are_made_first(tmp_path, world, monkeypatch):  # noqa: F811
    cfg, store = setup(tmp_path, create_options="enabled = false\nminutes = 1\n")
    c = client(tmp_path)
    token = setup_admin(c)
    assert creating.when_idle(cfg, store) is None
    form = {"csrf": token, "enabled": "yes", "theme": "biển", "per_week": "5", "minutes": "3", "topics": "Cá voi\n\n Cá voi \nSan hô"}
    for bad in ({"theme": " "}, {"per_week": "0"}, {"per_week": "x"}, {"minutes": "nan"}, {"topics": "x" * 101}):
        assert "Chưa lưu" in c.post("/find/auto", data={**form, **bad}).text, bad
    assert not creating.choices(cfg, store)["enabled"]
    assert "Cá voi\nSan hô</textarea>" in c.post("/find/auto", data=form).text
    stage = flow.stages(cfg, store)[1]
    assert stage["mode"] == "auto" and "2 chủ đề chỉ định" in stage["text"]
    made = []
    monkeypatch.setattr(create, "make", lambda *a, **k: made.append((a[5], a[4], a[6], k["article"])) or {"title": "t", "credits": "", "source": ""})
    for _ in range(3):
        vid = creating.when_idle(cfg, store)
        creating.build(cfg, store, store.get(vid), lambda m: None)
        assert creating.when_idle(cfg, store) is None  # one at a time
        store.update(vid, state="READY", created_at=1)
        store.sql("UPDATE videos SET updated_at = 1")
    assert made == [("Cá voi", 3, "biển", ""), ("San hô", 3, "biển", ""), ("", 3, "biển", "")]
    assert creating.choices(cfg, store)["topics"] == []
    c.post("/video/create", data={"csrf": token, "topic": "Bí mật của nước", "article": "Nước", "minutes": ""})
    creating.build(cfg, store, store.videos()[-1], lambda m: None)
    assert made[-1] == ("Bí mật của nước", 3, "biển", "Nước")


def test_youtube_search_uses_the_licence_filter_and_checks_it():
    calls = []
    line = {"id": "a", "title": "T", "license": "Creative Commons Attribution license (reuse allowed)", "channel": "C", "duration": 65}

    def run(first):
        def go(args):
            calls.append(args[-1])
            if "results?" in args[-1]:
                if first is None:
                    raise VietdubError("lỗi")
                return json.dumps(first)
            return json.dumps(line)
        return go

    assert ytdlp.search_youtube_cc("núi lửa", 2, run(line))[0].seconds == 65 and len(calls) == 1 and "sp=EgIwAQ" in calls[0]
    for first in (None, {**line, "license": None}):
        calls.clear()
        assert len(ytdlp.search_youtube_cc("a", 2, run(first))) == 1 and calls[1] == "ytsearch10:a"
    with pytest.raises(VietdubError, match="không hợp lệ"):
        topics.search("nowhere", "a")
