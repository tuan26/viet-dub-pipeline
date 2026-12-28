"""TikTok clips: cut, approved, and sent as drafts, against a stand-in for TikTok over real HTTP."""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from test_web import client, processed, project, pytestmark, setup_admin  # noqa: F401
from vietdub import media, tiktok, youtube
from vietdub.auto import clips, flow, orchestrator, publishing
from vietdub.models import TransientError, VietdubError


class TikTok:
    def __init__(self):
        self.files, self.inits, self.forms, self.fail, self.status = {}, [], [], [], []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, data):
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self.answer(200, {"data": {"user": {"open_id": "o1", "display_name": "Kênh <Tik>"}}, "error": {"code": "ok"}})

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.startswith("/oauth/"):
                    form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    outer.forms.append(form)
                    if form.get("refresh_token") == "revoked":
                        return self.answer(400, {"error": "invalid_grant", "error_description": "x"})
                    return self.answer(200, {"access_token": f"at{len(outer.forms)}", "refresh_token": f"secret-rt{len(outer.forms)}", "expires_in": 86400,
                                             "open_id": "o1", "scope": tiktok.SCOPES})
                if outer.fail:
                    return self.answer(*outer.fail.pop(0))
                if self.path.endswith("/init/"):
                    outer.inits.append(json.loads(body)["source_info"])
                    n = len(outer.inits)
                    return self.answer(200, {"data": {"publish_id": f"p{n}", "upload_url": f"http://{self.headers['Host']}/put/{n}"}, "error": {"code": "ok"}})
                self.answer(200, {"data": outer.status.pop(0) if outer.status else {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}})

            def do_PUT(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                assert self.headers["Content-Range"] == f"bytes 0-{len(body) - 1}/{len(body)}"
                outer.files[self.path] = body
                self.answer(201, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def service(monkeypatch):
    s = TikTok()
    monkeypatch.setattr(tiktok, "API", s.url)
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "ck")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "cs")
    yield s
    s.server.shutdown()


def linked(library, refresh="secret-rt", expires=9e12):
    tiktok._save(library, {"id": "o1", "name": "Tik", "access_token": "at", "refresh_token": refresh, "expires_at": expires})


def test_sign_in(project, service):  # noqa: F811
    c = client(project)
    token = setup_admin(c)
    asked = {k: v[0] for k, v in parse_qs(urlsplit(c.post("/tiktok/connect", data={"csrf": token}, follow_redirects=False).headers["location"]).query).items()}
    assert asked["scope"] == "user.info.basic,video.upload" and asked["redirect_uri"].endswith("/tiktok/callback")
    assert "không hợp lệ" in c.get("/tiktok/callback", params={"state": "wrong", "code": "x"}).text and not service.forms
    page = c.get("/tiktok/callback", params={"state": asked["state"], "code": "abc"}).text
    assert "Kênh &lt;Tik&gt;" in page and "secret-rt" not in page
    assert asked["code_challenge"] == hashlib.sha256(service.forms[0]["code_verifier"].encode()).hexdigest()
    from vietdub.auto import config as auto_config
    library = auto_config.load(project / "pipeline.toml").library
    assert (library / "tiktok" / "account.json").stat().st_mode & 0o077 == 0 and tiktok.account(library) == {"id": "o1", "name": "Kênh <Tik>"}
    assert "Đã ngắt kết nối" in c.post("/tiktok/save", data={"csrf": token, "disconnect": "1"}).text and tiktok.account(library) is None

    good = {"csrf": token, "send": "auto", "version": "vi", "count": "2", "min_seconds": "5", "max_seconds": "90"}
    for bad in ({"count": "6"}, {"count": "x"}, {"min_seconds": "91"}, {"max_seconds": "181"}, {"send": "?"}, {"version": "xx"}):
        assert "Đã lưu" not in c.post("/tiktok/save", data={**good, **bad}).text, bad
    assert "Đã lưu" in c.post("/tiktok/save", data=good).text


def test_from_cutting_to_the_inbox(project, service, monkeypatch):  # noqa: F811
    cfg, store, vid = processed(project)
    assert not clips.items(store, store.get(vid)) and clips.after_approval(cfg, store, vid) is None  # off until chosen
    clips.choose(store, "auto", "vi", 2, 5, 90)
    fields, _ = clips.versions.chain(cfg, store, store.get(vid))
    assert fields["shorts"] == "QUEUED"
    store.update(vid, **fields)
    orchestrator.run_shorts(cfg, store, "w", orchestrator.Steps(), lambda m: None)
    assert store.get(vid)["shorts"] == "DONE", store.get(vid)["shorts_error"]
    rows = clips.items(store, store.get(vid))
    assert rows and all(r["bytes"] <= tiktok.MAX_BYTES and r["caption"] for r in rows)
    assert not [r for r in publishing.items(store, store.get(vid)) if "tiktok" in r["kind"]]  # YouTube never gets them
    assert clips.versions.chain(cfg, store, store.get(vid))[0] == {}  # not cut twice

    c = client(project)
    token = setup_admin(c)
    page = c.get("/video", params={"id": vid}).text
    assert "Mô tả để dán" in page and "Duyệt bản này xong" in page
    got = c.get("/media", params={"id": vid, "kind": "tiktok", "name": rows[0]["file"], "download": "1"})
    assert got.status_code == 200 and "tiktok" in got.headers["content-disposition"]
    with pytest.raises(VietdubError, match="đã duyệt"):
        clips.queue(cfg, store, store.get(vid), ["tiktok_01"])
    store.release(vid, "READY")
    assert "Chưa kết nối" in clips.after_approval(cfg, store, vid) and not store.uploads()
    linked(cfg.library, expires=0)
    assert f"gửi {len(rows)} clip" in clips.after_approval(cfg, store, vid)
    assert "Hộp thư TikTok" in c.get("/publish").text

    real = tiktok.upload
    monkeypatch.setattr(tiktok, "upload", lambda *a: real(*a, wait=0, pause=0))
    service.status = [{"status": "PROCESSING_UPLOAD"}]
    assert publishing.run_next(cfg, store, "w", log=lambda m: None)
    first = store.uploads()[-1]
    assert first["state"] == "QUEUED" and first["session"] == "p1" and "đang xử lý" in first["error"]
    store.set_upload(first["id"], next_attempt_at=0)
    while publishing.run_next(cfg, store, "w", log=lambda m: None):
        pass
    assert {u["state"] for u in store.uploads()} == {"DONE"} and len(service.inits) == len(rows)  # no second draft
    assert service.files["/put/1"] == rows[0]["path"].read_bytes()
    assert service.inits[0] == {"source": "FILE_UPLOAD", "video_size": rows[0]["bytes"], "chunk_size": rows[0]["bytes"], "total_chunk_count": 1}
    assert json.loads((cfg.library / "tiktok" / "account.json").read_text())["refresh_token"] == "secret-rt1"  # the new one is kept
    assert "chưa có clip nào" in clips.after_approval(cfg, store, vid)
    assert "đã gửi TikTok" in c.post("/video/tiktok", data={"csrf": token, "id": vid, "kind": "tiktok_01"}).text
    page = c.get("/publish").text
    assert "studio.youtube.com" not in page and "chưa đăng YouTube (1)" in page
    assert flow.stages(cfg, store)[-1]["mode"] == "auto"


def test_answers_from_tiktok(tmp_path, service):
    linked(tmp_path)
    file, kept = tmp_path / "a.mp4", []
    file.write_bytes(b"x" * 1000)

    def send(sent=None):
        return tiktok.upload(tmp_path, file, sent, kept.append, wait=0, pause=0)

    service.fail = [(403, {"error": {"code": "spam_risk_too_many_pending_share"}})]
    with pytest.raises(youtube.LimitReached, match="5 bản nháp"):
        send()
    service.fail = [(401, {"error": {"code": "scope_not_authorized", "message": "m"}})] * 2
    with pytest.raises(VietdubError, match="video.upload"):
        send()
    service.fail = [(500, {})]
    with pytest.raises(TransientError):
        send()
    service.status = [{"status": "FAILED", "fail_reason": "file_format_check_failed"}]
    with pytest.raises(VietdubError, match="file_format"):
        send()
    assert kept == ["p1", ""]  # a refused one starts again from the file
    assert send("p9") == "p9" and len(service.inits) == 1
    linked(tmp_path, "revoked", 0)
    with pytest.raises(VietdubError, match="kết nối lại"):
        send()


def test_large_clips_are_made_smaller(tmp_path):
    file = tmp_path / "a.mp4"
    media._run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "nullsrc=s=640x360:d=6,geq=random(1)*255:128:128", "-f", "lavfi", "-i", "sine=d=6",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10", "-shortest", str(file)])
    before = file.stat().st_size
    assert before > 1_000_000 and tiktok.fit(file, 1_000_000) and file.stat().st_size <= 1_000_000
    assert abs(media.duration(file) - 6) < 0.2 and not tiktok.fit(file, 1_000_000)
    assert tiktok.hashtags(["lịch sử", "Đại Việt", "1288", "lịch sử", "a", "b", "c"]) == "#LịchSử #ĐạiViệt #A #B"
