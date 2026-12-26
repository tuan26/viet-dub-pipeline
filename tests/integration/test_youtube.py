"""Connecting a channel and publishing, against a stand-in for Google over real HTTP."""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from vietdub import cli, youtube
from vietdub.auto import config as auto_config
from vietdub.auto import orchestrator, publishing
from vietdub.models import VietdubError
from test_web import add_user, client, login, processed, project, pytestmark, setup_admin  # noqa: F401


class Google:
    """Remembers what it was sent; ``fail`` is a list of answers to give before behaving."""

    def __init__(self):
        self.videos, self.sessions, self.fail, self.forms, self.log = {}, {}, [], [], []

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, data=None, headers=()):
                raw = json.dumps(data).encode() if data is not None else b""
                self.send_response(status)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self.answer(200, {"items": [{"id": "UCabc", "snippet": {"title": "Kênh <Thử>"}}]})

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.log.append(("POST", self.path))
                if self.path == "/token":
                    form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    outer.forms.append(form)
                    if form.get("refresh_token") == "revoked":
                        return self.answer(400, {"error": "invalid_grant"})
                    return self.answer(200, {"access_token": "at", "refresh_token": "secret-rt", "scope": youtube.SCOPES})
                if self.path == "/revoke":
                    return self.answer(200, {})
                if outer.fail and outer.fail[0][0] == "start":
                    _, status, data = outer.fail.pop(0)
                    return self.answer(status, data)
                key = str(len(outer.sessions) + 1)
                outer.sessions[key] = {"meta": json.loads(body), "size": int(self.headers["X-Upload-Content-Length"]), "data": b""}
                self.answer(200, None, [("Location", f"http://{self.headers['Host']}/upload?session={key}")])

            def do_PUT(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                key = parse_qs(urlsplit(self.path).query)["session"][0]
                s, rng = outer.sessions[key], self.headers["Content-Range"]
                outer.log.append(("PUT", rng))
                if outer.fail and outer.fail[0][0] == "put":
                    _, status, data = outer.fail.pop(0)
                    return self.answer(status, data)
                if m := re.match(r"bytes (\d+)-", rng):
                    assert int(m[1]) == len(s["data"])
                    # like YouTube, it may keep less than it was sent
                    s["data"] += body if len(s["data"]) + len(body) == s["size"] else body[:len(body) // 2]
                if len(s["data"]) == s["size"]:
                    outer.videos[f"vid{key}"] = s
                    return self.answer(200, {"id": f"vid{key}"})
                self.answer(308, None, [("Range", f"bytes=0-{len(s['data']) - 1}")] if s["data"] else [])

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def google(monkeypatch):
    g = Google()
    for name, path in (("TOKEN", "/token"), ("REVOKE", "/revoke"), ("API", "/api"), ("UPLOAD", "/start")):
        monkeypatch.setattr(youtube, name, g.url + path)
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "cs")
    yield g
    g.server.shutdown()


def link(cfg, languages=("vi",), token="secret-rt"):
    youtube._save(cfg.library, {"id": "UCabc", "title": "Kênh", "refresh_token": token, "connected_at": 1.0, "languages": list(languages)})


def approved(project):  # noqa: F811
    cfg, store, vid = processed(project)
    store.release(vid, "READY")
    link(cfg)
    return cfg, store, vid


def send_long(cfg, store, vid, **options):
    return publishing.queue(cfg, store, store.get(vid), {"long": "Tiêu <đề>"}, "UCabc",
                            **{"privacy": "private", "made_for_kids": False, **options})


def run(cfg, store):
    return publishing.run_next(cfg, store, "w", log=lambda m: None)


def test_connect_in_the_dashboard(project, google):  # noqa: F811
    c = client(project)
    token = setup_admin(c)
    r = c.post("/youtube/connect", data={"csrf": token}, follow_redirects=False)
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert asked["redirect_uri"].endswith("/youtube/callback") and asked["code_challenge_method"] == "S256"
    assert "không hợp lệ" in c.get("/youtube/callback", params={"state": "wrong", "code": "x"}).text and not google.forms
    page = c.get("/youtube/callback", params={"state": asked["state"], "code": "abc"}).text
    assert "Kênh &lt;Thử&gt;" in page and "secret-rt" not in page and google.forms[0]["code_verifier"]
    assert "không hợp lệ" in c.get("/youtube/callback", params={"state": asked["state"], "code": "abc"}).text  # one use
    library = auto_config.load(project / "pipeline.toml").library
    file = library / "youtube" / "UCabc.json"
    assert file.stat().st_mode & 0o077 == 0
    assert publishing.channel_for(library, "ja")["id"] == "UCabc" and "refresh_token" not in youtube.channels(library)[0]
    c.post("/youtube/channels", data={"csrf": token, "lang_vi": "UCabc", "lang_en": ""})
    assert youtube.channels(library)[0]["languages"] == ["vi"]
    c.post("/youtube/channels", data={"csrf": token, "disconnect": "UCabc"})
    assert not file.exists() and ("POST", "/revoke") in google.log


def test_publish_from_the_video_page(project, google):  # noqa: F811
    cfg, store, vid = approved(project)
    c = client(project)
    token = setup_admin(c)
    form = {"csrf": token, "id": vid, "kind": "long", "title_long": "Phim <hay>", "channel": "UCabc", "privacy": "private", "intro": "Mời xem",
            "tags": "phim, hài", "synthetic": "1"}
    assert "trẻ em" in c.post("/video/publish", data=form).text and not store.uploads()
    c.post("/video/publish", data={**form, "kids": "no"})
    assert store.uploads()[0]["state"] == "QUEUED"
    orchestrator.run_once(cfg, store, log=lambda m: None)
    sent = google.videos["vid1"]
    assert sent["data"] == Path(store.uploads()[0]["file"]).read_bytes()
    assert sent["meta"]["snippet"]["title"] == "Phim hay" and sent["meta"]["snippet"]["tags"] == ["phim", "hài"]
    text = sent["meta"]["snippet"]["description"]
    assert text.startswith("Mời xem") and "vietdub" in text and str(project) not in text and "owned" not in text
    assert sent["meta"]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    assert "studio.youtube.com/video/vid1" in c.get("/publish").text
    assert "đã được đăng" in c.post("/video/publish", data={**form, "kids": "no"}).text and len(store.uploads()) == 1
    c.post("/video/publish", data={**form, "kids": "no", "again": "1"})
    assert len(store.uploads()) == 2
    c.post("/upload/action", data={"csrf": token, "id": store.uploads()[0]["id"], "action": "cancel"})
    assert store.uploads()[0]["state"] == "CANCELLED" and not run(cfg, store)

    add_user(c, token, "nhin", "viewer")
    viewer = client(project)
    t = login(viewer, "nhin")
    assert viewer.post("/video/publish", data={**form, "csrf": t, "kids": "no", "again": "1"}).status_code == 403


def test_interrupted_upload_continues_as_the_same_video(project, google, monkeypatch):  # noqa: F811
    cfg, store, vid = approved(project)
    monkeypatch.setattr(youtube, "CHUNK", 16 * 1024)
    send_long(cfg, store, vid)
    real, calls = youtube._http, []

    def drop(method, url, *a, **k):
        calls.append(method)
        if method == "PUT" and calls.count("PUT") == 3:
            raise youtube.TransientError("mất mạng")
        return real(method, url, *a, **k)

    monkeypatch.setattr(youtube, "_http", drop)
    assert run(cfg, store)
    row = store.uploads()[0]
    assert (row["state"], row["attempts"]) == ("QUEUED", 1) and row["session"] and 0 < row["sent"] < row["file_bytes"]
    assert not run(cfg, store)  # waits before the next try
    store.set_upload(row["id"], next_attempt_at=0)
    assert run(cfg, store)
    assert store.uploads()[0]["state"] == "DONE" and list(google.videos) == ["vid1"] and len(google.sessions) == 1
    assert google.videos["vid1"]["data"] == Path(row["file"]).read_bytes()


def test_answer_lost_after_the_last_byte(project, google, monkeypatch):  # noqa: F811
    cfg, store, vid = approved(project)
    send_long(cfg, store, vid)
    real = youtube._http

    def lose(method, url, headers=None, data=None):
        answer = real(method, url, headers, data)
        if method == "PUT" and data:
            raise youtube.TransientError("mất mạng")
        return answer

    monkeypatch.setattr(youtube, "_http", lose)
    run(cfg, store)
    monkeypatch.setattr(youtube, "_http", real)
    store.set_upload(store.uploads()[0]["id"], next_attempt_at=0)
    run(cfg, store)
    assert store.uploads()[0]["youtube_id"] == "vid1" and len(google.sessions) == 1


def test_limits_errors_and_lost_sessions(project, google):  # noqa: F811
    cfg, store, vid = approved(project)
    send_long(cfg, store, vid)
    google.fail = [("start", 403, {"error": {"message": "quota", "errors": [{"reason": "quotaExceeded"}]}})]
    run(cfg, store)
    row = store.uploads()[0]
    assert row["state"] == "QUEUED" and row["attempts"] == 0 and row["next_attempt_at"] > time.time() + 3600
    store.set_upload(row["id"], next_attempt_at=0)
    google.fail = [("start", 400, {"error": {"message": "bad title", "errors": [{"reason": "invalidTitle"}]}})]
    run(cfg, store)
    assert store.uploads()[0]["state"] == "FAILED" and "bad title" in store.uploads()[0]["error"]
    store.move_upload(row["id"], "QUEUED")
    google.fail = [("put", 404, None)]
    run(cfg, store)
    row = store.uploads()[0]
    assert row["state"] == "FAILED" and "YouTube Studio" in row["error"] and row["session"] is None  # a person looks first
    link(cfg, token="revoked")
    store.move_upload(row["id"], "QUEUED")
    run(cfg, store)
    assert "kết nối lại kênh" in store.uploads()[0]["error"]


def test_only_approved_unchanged_and_permitted(project, google):  # noqa: F811
    cfg, store, vid = approved(project)
    with pytest.raises(VietdubError, match="phát hành trên YouTube"):
        publishing.queue(cfg, store, {**store.get(vid), "license": "licensed"}, {"long": "x"}, "UCabc", privacy="private", made_for_kids=False)
    with pytest.raises(VietdubError, match="5 phút"):
        send_long(cfg, store, vid, publish_at=time.time())
    send_long(cfg, store, vid, privacy="public", publish_at=time.time() + 3600)
    status = json.loads(store.uploads()[0]["body"])["status"]
    assert status["privacyStatus"] == "private" and status["publishAt"].endswith("Z")
    with pytest.raises(VietdubError, match="hàng đợi"):
        send_long(cfg, store, vid)
    store.release(vid, "NEEDS_REVIEW")
    assert not run(cfg, store)
    with pytest.raises(VietdubError, match="đã duyệt"):
        send_long(cfg, store, vid)
    store.release(vid, "READY")
    with open(store.uploads()[0]["file"], "ab") as f:
        f.write(b"x")
    run(cfg, store)
    assert "xuất lại" in store.uploads()[0]["error"] and not google.sessions


def test_files_are_kept_while_uploading_and_dead_workers_recovered(project, google):  # noqa: F811
    cfg, store, vid = approved(project)
    send_long(cfg, store, vid)
    row = store.claim_upload("w")
    c = client(project)
    token = setup_admin(c)
    assert "đăng video này" in c.post("/video/action", data={"csrf": token, "id": vid, "action": "redo"}).text
    assert store.get(vid)["state"] == "READY"
    store.set_upload(row["id"], locked_at=1.0)
    assert store.recover_stale(60) == [vid] and store.uploads()[0]["state"] == "QUEUED"


def test_approving_publishes_only_when_switched_on(project, google):  # noqa: F811
    cfg, store, vid = processed(project)
    link(cfg)
    arg = ["--config", str(project / "pipeline.toml")]
    assert cli.main(["auto", "approve", vid, "--note", "ok", *arg]) == 0 and not store.uploads()
    file = project / "pipeline.toml"
    text = file.read_text(encoding="utf-8")
    file.write_text(text + "[youtube]\nauto = true\n", encoding="utf-8")
    with pytest.raises(VietdubError, match="made_for_kids"):
        auto_config.load(file)
    file.write_text(text + "[youtube]\nauto = true\nmade_for_kids = false\n", encoding="utf-8")
    store.release(vid, "NEEDS_REVIEW")
    c = client(project)
    token = setup_admin(c)
    page = c.post("/video/action", data={"csrf": token, "id": vid, "action": "approve", "note": "ok", "override": "1"}).text
    assert "Đã xếp hàng đăng 1 video" in page
    assert json.loads(store.uploads()[0]["body"])["status"]["privacyStatus"] == "private"


def test_publish_command(project, google):  # noqa: F811
    cfg, store, vid = approved(project)
    arg = ["auto", "publish", vid, "--not-for-kids", "--config", str(project / "pipeline.toml")]
    assert cli.main(arg) == 0 and store.uploads()[0]["kind"] == "long"
    assert cli.main(arg) == 2  # already waiting
