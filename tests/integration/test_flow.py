"""The process page and what every step costs, with a stand-in AI service over real HTTP."""
import calendar
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from vietdub import keys, usage, youtube
from vietdub.auto import config, creating, flow, orchestrator
from vietdub.auto.store import Store
from vietdub.engines import translate
from vietdub.models import VietdubError
from test_create import world  # noqa: F401
from test_web import client, pytestmark, setup_admin  # noqa: F401

REAL_CHAT = translate.ChatConfig.chat


@pytest.fixture
def paid(world, monkeypatch):  # noqa: F811
    """Each answer says it used 1000 tokens in and 100 out."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
            raw = json.dumps({"choices": [{"message": {"content": world.chat(None, m[0]["content"], m[1]["content"])}}],
                              "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(translate, "PRESETS", {n: (url, m, k) for n, (_, m, k) in translate.PRESETS.items()})
    monkeypatch.setattr(translate.ChatConfig, "chat", REAL_CHAT)
    for name in ("DEEPSEEK", "GEMINI"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456")
    monkeypatch.setattr(keys, "_file", None)
    yield world
    server.shutdown()


def write(tmp_path, extra=""):
    file = tmp_path / "pipeline.toml"
    file.write_text('[dubbing]\ntranslator = "auto"\ntts = "beep"\nextra_languages = ["en"]\n'
                    '[shorts]\nauto = true\ncount = 2\nmin_seconds = 8\nmax_seconds = 15\n[create]\nminutes = 1\n'
                    '[limits]\nmin_free_ram_gb = 0\nmin_free_gb = 0\n' + extra, encoding="utf-8")
    return config.load(file)


def test_every_step_of_a_video_shows_its_cost(tmp_path, paid):
    cfg = write(tmp_path)
    store = Store(cfg.database)
    vid = creating.add(cfg, store)
    orchestrator.run_once(cfg, store, log=lambda m: None)
    main, version = store.get(vid), store.versions(vid)[0]
    assert main["state"] in ("QC_PASS", "NEEDS_REVIEW") and main["shorts"] == version["shorts"] == "DONE", (main["error"], version["error"])
    spent = {(x["id"] == vid, r["step"]): r for x in (main, version) for r in store.usage(x["id"])}
    assert {(True, "script"), (True, "shorts"), (False, "translate"), (False, "title"), (False, "shorts")} <= set(spent)
    assert (True, "translate") not in spent  # written in Vietnamese already
    for r in spent.values():
        assert (r["service"], r["model"], r["unpriced"]) == ("openai", "gpt-6-luna", 0)
        assert r["tokens_in"] == 1000 * r["calls"] and r["cost"] == pytest.approx(0.00015 * r["calls"])
    assert sum(r["calls"] for r in spent.values()) == len(paid.asked)

    c = client(tmp_path)
    setup_admin(c)
    page = c.get("/video", params={"id": version["id"]}).text  # any language shows the whole video
    total = 0.00015 * len(paid.asked) * 26000
    assert "Chọn chủ đề, viết kịch bản" in page and "Tiếng Anh" in page and f"{total:,.0f}đ" in page
    page = c.get("/flow").text
    assert f"{total:,.0f}đ" in page and "tiếng Việt 2, tiếng Anh 2" in page


def test_prices(tmp_path, monkeypatch):
    thursday = calendar.timegm((2026, 12, 24, 0, 0, 0))
    peak = [usage.cost("deepseek-flash", 1_000_000, 0, 0, thursday + h * 3600) for h in range(24)]
    assert sorted(set(peak)) == [0.15, 0.30] and peak.count(0.30) == 7
    assert usage.cost("deepseek-flash", 1_000_000, 0, 0, thursday + 50 * 3600) == 0.15  # Saturday
    assert usage.cost("gpt-6-luna", 1_000_000, 500_000, 1_000_000) == pytest.approx(0.05 + 0.005 + 0.5)
    assert usage.cost("unknown", 1, 0, 1) is None
    rows = []
    monkeypatch.setattr(usage, "sink", lambda *row: rows.append(row))
    usage.record("gemini", "gemini-3.5-flash-lite", {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 100}})
    usage.record("openai", "unknown", {"usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    usage.record("openai", "gpt-6-luna", {})
    usage.record("ollama", "gemma3:12b", {}, local=True)
    assert rows[0][5] == 90 and [r[6] for r in rows[1:]] == [None, None, 0.0]
    monkeypatch.setattr(usage, "sink", lambda *row: 1 / 0)
    usage.record("openai", "gpt-6-luna", {})  # must not raise
    write(tmp_path, '[cost.prices]\n"unknown" = [1, 1, 1]\n')
    assert usage.cost("unknown", 1_000_000, 0, 0) == 1
    for bad in ("[cost]\nusd_vnd = 0\n", '[cost.prices]\n"m" = [1, 2]\n'):
        with pytest.raises(VietdubError):
            write(tmp_path, bad)


def test_process_says_what_is_missing(tmp_path, paid, monkeypatch):
    for name in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    cfg = write(tmp_path)
    store = Store(cfg.database)

    def modes():
        return {r["name"]: r["mode"] for r in flow.stages(cfg, store)}
    now = modes()
    assert now["Tìm video"] == "off" and now["Đăng YouTube"] == "missing" and now["Duyệt bản cuối"] == "you"
    assert now["Lồng tiếng Việt"] == now["Cắt Short có chọn lọc"] == "auto"
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "x")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "y")
    youtube._save(cfg.library, {"id": "UC1", "title": "K", "refresh_token": "r", "connected_at": 1.0, "languages": ["vi"]})
    assert modes()["Đăng YouTube"] == "you"
    (tmp_path / "videos").mkdir()
    cfg = write(tmp_path, '[youtube]\nauto = true\nmade_for_kids = false\n[[source]]\nname = "a"\ntype = "folder"\npath = "videos"\n'
                          'license = "owned"\nrights = "verified"\n')
    orchestrator.import_sources(cfg, store)
    monkeypatch.delenv("OPENAI_API_KEY")
    now = modes()
    assert now["Tìm video"] == "you"  # a folder only holds what a person puts there
    assert now["Xác minh quyền sử dụng"] == now["Đăng YouTube"] == "auto" and now["Lồng tiếng Việt"] == "missing"
    assert "tiếng Anh" in next(r for r in flow.stages(cfg, store) if r["name"] == "Đăng YouTube")["todo"]  # no channel for that language
    store.sql("UPDATE sources SET type = 'commons', rights = 'needs_approval'")
    now = modes()
    assert now["Tìm video"] == "auto" and now["Xác minh quyền sử dụng"] == "you"
