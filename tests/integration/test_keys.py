"""The AI key page, with a stand-in service that accepts only keys starting with sk-good."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from vietdub import cli, keys
from vietdub.auto.store import Store
from vietdub.engines import translate
from test_web import add_user, client, login, pytestmark, setup_admin  # noqa: F401


@pytest.fixture
def page(tmp_path, monkeypatch):
    status = {"good": 200}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            sent = self.headers["Authorization"]
            code = status["good"] if sent.startswith("Bearer sk-good") else 401
            raw = json.dumps({"choices": [{"message": {"content": '["Chào buổi sáng"]'}}]} if code == 200 else
                             {"error": {"message": f"problem with {sent}"}}).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(translate, "PRESETS", {n: (url, m, k) for n, (_, m, k) in translate.PRESETS.items()})
    monkeypatch.setattr(keys, "_file", None)
    for _, _, env in translate.PRESETS.values():
        if env:
            monkeypatch.delenv(env, raising=False)
    (tmp_path / "pipeline.toml").write_text('[dubbing]\ntranslator = "deepseek"\n', encoding="utf-8")
    c = client(tmp_path)
    token = setup_admin(c)

    def send(action, service="deepseek", key=""):
        return c.post("/keys", data={"csrf": token, "service": service, "action": action, "key": key}).text
    yield tmp_path, c, token, send, status
    server.shutdown()


def everything_stored(folder) -> bytes:
    return b"".join(f.read_bytes() for f in folder.rglob("*") if f.is_file() and f.name != "ai.json")


def test_saved_key_is_used_and_never_shown(page, monkeypatch, capsys):
    folder, c, _, send, _ = page
    assert "Chưa có khoá" in c.get("/keys").text
    text = send("save", key="  sk-good-abcdefgh-1234\n")
    assert "dùng được" in text and "…1234" in text and "abcdefgh" not in text
    file = folder / "library" / "keys" / "ai.json"
    assert file.stat().st_mode & 0o777 == 0o600 and file.parent.stat().st_mode & 0o777 == 0o700
    assert b"abcdefgh" not in everything_stored(folder)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-from-environment")
    assert translate.ChatConfig.from_preset("deepseek", None, None).api_key == "sk-good-abcdefgh-1234"
    monkeypatch.setattr(keys, "_file", None)  # a separate command finds it through the configuration
    assert cli.main(["ai", "--config", str(folder / "pipeline.toml")]) == 0
    assert "dùng được" in capsys.readouterr().out
    assert "Xoá khoá" in c.get("/keys").text
    assert "biến môi trường DEEPSEEK_API_KEY" in send("remove")
    assert keys.get("DEEPSEEK_API_KEY") == "sk-from-environment"


def test_bad_keys(page):
    folder, _, _, send, status = page
    send("save", key="sk-good-first-0001")
    assert "không được lưu" in send("save", key="sk-wrong-abcdefgh")
    for bad in ("", "có dấu cách và dấu", "sk-good\nX-Other: 1"):
        assert "Khoá không hợp lệ" in send("save", key=bad)
    assert keys.get("DEEPSEEK_API_KEY") == "sk-good-first-0001"
    status["good"] = 402
    assert "Đã lưu khoá" in (text := send("save", key="sk-good-second-0002")) and "hết tiền" in text
    status["good"] = 400  # an answer that quotes the key
    text = send("check")
    assert "problem with Bearer …" in text and "sk-good" not in text
    assert "không hợp lệ" in send("save", service="ollama", key="sk-good-third-0003")
    assert not [e for e in Store(f"sqlite:///{folder / 'library' / 'vietdub.db'}").events(None, 100) if "sk-" in e["message"]]


def test_only_admins(page):
    folder, c, token, _, _ = page
    add_user(c, token, "rev", "reviewer")
    other = client(folder)
    theirs = login(other, "rev")
    assert other.get("/keys").status_code == 403 and not re.search('href="/keys"', other.get("/videos").text)
    assert other.post("/keys", data={"csrf": theirs, "service": "deepseek", "action": "save", "key": "sk-good-12345678"}).status_code == 403
    assert c.post("/keys", data={"service": "deepseek", "action": "save", "key": "sk-good-12345678"}).status_code == 403
    assert keys.get("DEEPSEEK_API_KEY") is None


def test_automatic_choice_through_the_queue(page):
    from vietdub.auto import config, creating, orchestrator
    folder, _, _, _, status = page
    (folder / "pipeline.toml").write_text('[dubbing]\ntranslator = "auto"\ntts = "beep"\n[limits]\nmin_free_gb = 0\n', encoding="utf-8")
    c = client(folder)
    token = login(c, "admin")
    assert "Nhập ít nhất một khoá" in c.get("/keys").text

    def save(service, key):
        c.post("/keys", data={"csrf": token, "service": service, "action": "save", "key": key})
        return c.get("/keys").text
    text = save("gemini", "sk-good-gemini-0001")
    assert re.search(r"Gemini <span[^>]*>\(đang dùng", text) and "dự phòng" not in text
    text = save("openai", "sk-good-openai-0002")
    assert re.search(r"OpenAI <span[^>]*>\(đang dùng", text) and re.search(r"Gemini <span[^>]*>\(dự phòng", text)

    status["good"] = 402
    cfg = config.load(folder / "pipeline.toml")
    store = Store(cfg.database)
    vid = creating.add(cfg, store)
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert "OpenAI: " in store.get(vid)["error"] and "Gemini: " in store.get(vid)["error"]
    assert [e for e in store.events(None, 100) if e["stage"] == "ai" and "chuyển sang Gemini" in e["message"]]
