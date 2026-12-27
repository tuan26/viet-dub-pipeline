"""Managing the videos on a channel, and AI titles, descriptions and tags."""
import copy
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from vietdub import youtube
from vietdub.auto import config as auto_config
from vietdub.auto import describe, options, publishing
from vietdub.auto.store import Store
from vietdub.engines import translate
from vietdub.models import VietdubError
from test_web import add_user, client, login, processed, project, pytestmark, setup_admin  # noqa: F401

GOOD = {"titles": ["Xin chào hạnh phúc", "Tiêu đề hai"], "description": "Video này nói về hạnh phúc của bạn.\n\nBạn nghĩ sao?",
        "tags": ["hạnh phúc", "tâm lý, học"], "hashtags": ["#Hạnh Phúc", "podcast"]}


@pytest.fixture
def tube(project, monkeypatch):  # noqa: F811
    """A stand-in for the parts of the Data API used here. Like YouTube it clears what an update leaves out."""
    videos = {f"vid{n}": {"id": f"vid{n}", "snippet": {"channelId": "UCabc", "title": f"Video {n}", "description": "Mô tả cũ về một chuyện dài hơn bốn mươi ký tự",
                                                      "tags": ["cũ"], "categoryId": "27", "defaultLanguage": "vi", "publishedAt": "2026-12-27T00:00:00Z"},
                          "status": {"privacyStatus": "private", "license": "youtube", "embeddable": True, "publicStatsViewable": True,
                                     "selfDeclaredMadeForKids": False, "uploadStatus": "processed"},
                          "statistics": {"viewCount": "5"}, "contentDetails": {"duration": "PT1H2M3S"}} for n in (1, 2)}
    videos["other"] = copy.deepcopy(videos["vid1"]) | {"id": "other"}
    videos["other"]["snippet"]["channelId"] = "UCother"
    calls = []

    def http(method, url, headers=None, data=None):
        path, q = urlsplit(url).path.rsplit("/", 1)[1], {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        if path == "token":
            return 200, {}, b'{"access_token": "at"}'
        calls.append((method, path, q))
        out = {}
        if path == "channels":
            out = {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UUabc"}}}]}
        elif path == "playlistItems":
            out = {"items": [{"contentDetails": {"videoId": v}} for v in videos if v != "other"], "nextPageToken": "P2", "pageInfo": {"totalResults": 60}}
        elif method == "GET":
            out = {"items": [videos[i] for i in q["id"].split(",") if i in videos]}
        elif method == "PUT":
            body = json.loads(data)
            if body["id"] == "vid2" and body["status"]["privacyStatus"] == "public":
                return 403, {}, json.dumps({"error": {"message": "locked", "errors": [{"reason": "forbidden"}]}}).encode()
            v = videos[body["id"]]
            for part in q["part"].split(","):
                fixed = {k: v[part][k] for k in ("channelId", "publishedAt", "uploadStatus") if k in v[part]}
                v[part] = {**body[part], **fixed}
            out = v
        elif method == "DELETE":
            del videos[q["id"]]
            return 204, {}, b""
        return 200, {}, json.dumps(out).encode()

    monkeypatch.setattr(youtube, "_http", http)
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "cs")
    cfg = auto_config.load(project / "pipeline.toml")
    connect(cfg)
    return cfg, videos, calls


def connect(cfg, manage=True):
    youtube._save(cfg.library, {"id": "UCabc", "title": "Kênh A", "refresh_token": "r", "connected_at": 1.0, "manage": manage, "languages": ["vi"]})


def fields(c, vid):
    page = c.get("/channel/video", params={"channel": "UCabc", "id": vid}).text
    return {"channel": "UCabc", "id": vid, "seen": re.search(r'name="seen" value="(\w+)"', page)[1], "title": "Tên mới", "description": "Mới",
            "tags": "a, b c, a", "privacy": "public", "kids": "no"}


def test_list_edit_and_delete(project, tube):  # noqa: F811
    cfg, videos, calls = tube
    c = client(project)
    token = setup_admin(c)
    page = c.get("/channel").text
    assert "Video 1" in page and "1:02:03" in page and "60 video" in page and "Cũ hơn" in page and "other" not in page
    form = {"csrf": token, **fields(c, "vid1")}
    assert "Đã lưu" in c.post("/channel/save", data=form).text
    v = videos["vid1"]
    assert (v["snippet"]["title"], v["snippet"]["tags"], v["status"]["privacyStatus"]) == ("Tên mới", ["a", "b c"], "public")
    assert v["snippet"]["categoryId"] == "27" and v["snippet"]["defaultLanguage"] == "vi" and v["status"]["embeddable"] is True  # nothing else was cleared
    page = c.post("/channel/save", data={**form, "title": "Ghi đè"}).text  # the form is now out of date
    assert "sửa ở nơi khác" in page and "Ghi đè" in page and v["snippet"]["title"] == "Tên mới"
    for bad in ({"title": " "}, {"tags": ",".join("x" * 50 + str(i) for i in range(12))}, {"privacy": "x"}, {"description": "é" * 2600}):
        assert "Chưa xong" in c.post("/channel/save", data={"csrf": token, **fields(c, "vid1"), **bad}).text, bad
    assert "Không có video này" in c.get("/channel/video", params={"channel": "UCabc", "id": "other"}).text

    page = c.post("/channel/privacy", data={"csrf": token, "channel": "UCabc", "id": ["vid1", "vid2", "other"], "privacy": "public"}).text
    assert "Đã đổi 1 video" in page and "Chưa đổi được “Video 2" in page and videos["other"]["status"]["privacyStatus"] == "private"

    assert "đánh dấu ô xác nhận" in c.post("/channel/delete", data={"csrf": token, "channel": "UCabc", "id": "vid1"}).text and "vid1" in videos
    assert "Không có video này" in c.post("/channel/delete", data={"csrf": token, "channel": "UCabc", "id": "other", "sure": "1"}).text and "other" in videos
    add_user(c, token, "rev", "reviewer")
    r = client(project)
    theirs = login(r, "rev")
    assert r.post("/channel/delete", data={"csrf": theirs, "channel": "UCabc", "id": "vid1", "sure": "1"}).status_code == 403 and "vid1" in videos
    assert "Đã xoá" in c.post("/channel/delete", data={"csrf": token, "channel": "UCabc", "id": "vid1", "sure": "1"}).text and "vid1" not in videos


def test_a_channel_connected_before_can_only_be_read(project, tube):  # noqa: F811
    cfg, videos, calls = tube
    connect(cfg, manage=False)
    c = client(project)
    token = setup_admin(c)
    assert "đánh dấu đủ các quyền" in c.get("/channel").text
    assert "đánh dấu đủ các quyền" in c.post("/channel/save", data={"csrf": token, **fields(c, "vid1")}).text
    c.post("/channel/delete", data={"csrf": token, "channel": "UCabc", "id": "vid1", "sure": "1"})
    c.post("/channel/privacy", data={"csrf": token, "channel": "UCabc", "id": "vid1", "privacy": "public"})
    assert {m for m, _, _ in calls} == {"GET"}


def test_a_schedule_survives_an_edit(tube):
    cfg, videos, _ = tube
    videos["vid1"]["status"]["publishAt"] = "2030-01-01T00:00:00Z"
    now = youtube.get_video(cfg.library, "UCabc", "vid1")
    youtube.update_video(cfg.library, "UCabc", "vid1", {"title": "x", "privacy": "private"}, now["seen"])
    assert videos["vid1"]["status"]["publishAt"]
    now = youtube.get_video(cfg.library, "UCabc", "vid1")
    youtube.update_video(cfg.library, "UCabc", "vid1", {"privacy": "private", "unschedule": True}, now["seen"])
    assert "publishAt" not in videos["vid1"]["status"]


def test_ai_texts_are_checked():
    asked = []

    def chat(*answers):
        answers = list(answers)
        return lambda system, user: asked.append(user) or json.dumps(answers.pop(0), ensure_ascii=False)

    made = describe.write(chat({**GOOD, "description": "Có 95% người Việt hạnh phúc."}, GOOD), "vi", "Tên", "Lời thoại 12")
    assert "con số 95" in asked[1] and made["titles"][0] == "Xin chào hạnh phúc"
    assert made["description"].endswith("#HạnhPhúc #podcast") and made["tags"] == ["hạnh phúc", "tâm lý  học"]
    for bad in ({}, {**GOOD, "description": "Xem https://x.y"}, {**GOOD, "description": "This is the story of how we are to be happy and that is all"}):
        with pytest.raises(VietdubError, match="chưa đạt"):
            describe.write(chat(bad, bad), "vi", "Tên", "Lời")


def test_ai_texts_are_ready_before_approval_and_used(project, tube, monkeypatch):  # noqa: F811
    cfg, videos, _ = tube
    file = project / "pipeline.toml"
    file.write_text(file.read_text(encoding="utf-8").replace('translator = "none"', 'translator = "ollama"'), encoding="utf-8")

    def chat(self, system, user):
        if "tiêu đề, mô tả và thẻ" in system:
            return json.dumps(GOOD, ensure_ascii=False)
        return json.dumps(["Xin chào bạn 12"] * len(json.loads(user[user.index("["):])), ensure_ascii=False)

    monkeypatch.setattr(translate.ChatConfig, "chat", chat)
    cfg, store, vid = processed(project)
    rows = publishing.items(store, store.get(vid))
    assert rows[0]["title"] == "Xin chào hạnh phúc" and rows[0]["texts"]["tags"][0] == "hạnh phúc"
    c = client(project)
    token = setup_admin(c)
    assert "sẽ dùng khi đăng" in c.get("/video", params={"id": vid}).text
    store.release(vid, "READY")
    page = c.get("/video", params={"id": vid}).text
    assert 'name="intro_long"' in page and "Video này nói về hạnh phúc" in page
    r = c.post("/video/describe", json={"id": vid, "kind": "long"}, headers={"X-CSRF": token})
    assert r.json()["titles"] == GOOD["titles"]
    assert c.post("/video/describe", json={"id": vid, "kind": "../x"}, headers={"X-CSRF": token}).status_code == 400
    assert c.post("/video/describe", json={"id": vid, "kind": "long"}).status_code == 403

    choice = options.load(cfg, store)
    choice["languages"]["vi"]["publish"], choice["kids"] = "auto", False
    options.save(store, choice)
    assert "Đã xếp hàng" in publishing.after_approval(cfg, store, vid)
    row = store.uploads(vid)[0]
    sent = json.loads(row["body"])["snippet"]
    assert sent["title"] == "Xin chào hạnh phúc" and sent["description"].startswith("Video này") and "vietdub" in sent["description"]
    store.set_upload(row["id"], state="DONE", youtube_id="vid1")

    r = c.post("/channel/describe", json={"channel": "UCabc", "id": "vid1"}, headers={"X-CSRF": token}).json()
    assert r["basis"] == "dialogue" and "vietdub" in r["description"]  # the note on dubbing stays
    r = c.post("/channel/describe", json={"channel": "UCabc", "id": "vid2"}, headers={"X-CSRF": token}).json()
    assert r["basis"] == "description"
    c.post("/channel/save", data={"csrf": token, **fields(c, "vid1")})
    assert json.loads(store.uploads(vid)[0]["body"])["status"]["privacyStatus"] == "public"
    c.post("/channel/delete", data={"csrf": token, "channel": "UCabc", "id": "vid1", "sure": "1"})
    assert store.uploads(vid)[0]["state"] == "REMOVED" and "Đã xoá trên YouTube" in c.get("/publish").text
    assert "Không tự đăng" in publishing.after_approval(cfg, store, vid)  # deleted on purpose: not sent again


def test_required_credit_cannot_be_edited_away(project, tube):  # noqa: F811
    cfg, videos, _ = tube
    cfg, store, vid = processed(project)
    store.sql("UPDATE videos SET license = 'cc-by', attribution = 'Tác giả A' WHERE id = ?", (vid,))
    store.sql("INSERT INTO uploads (video_id, kind, channel, file, body, state, youtube_id, created_at, updated_at) VALUES (?, 'long', 'UCabc', 'x', ?, 'DONE', 'vid1', 1, 1)",
              (vid, json.dumps({"snippet": {"title": "t"}, "status": {"privacyStatus": "private"}})))
    c = client(project)
    token = setup_admin(c)
    assert "thiếu phần ghi công" in c.post("/channel/save", data={"csrf": token, **fields(c, "vid1")}).text
    assert "Đã lưu" in c.post("/channel/save", data={"csrf": token, **fields(c, "vid1"), "description": "Mới\nTác giả gốc: Tác giả A"}).text
