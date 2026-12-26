"""AI services over real HTTP against a stand-in that behaves like them."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from vietdub import cli
from vietdub.auto import config
from vietdub.engines import translate
from vietdub.models import TransientError, VietdubError


@pytest.fixture
def service(monkeypatch):
    seen, answers = [], []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers.get("Authorization"), body))
            status, data = answers.pop(0) if answers else (200, {"choices": [{"message": {"content": '["Chào buổi sáng"]'}}]})
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(translate, "PRESETS", {n: (url, m, k) for n, (_, m, k) in translate.PRESETS.items()})
    monkeypatch.setattr(translate.keys, "_file", None)
    for _, _, key in translate.PRESETS.values():
        if key:
            monkeypatch.delenv(key, raising=False)
    yield seen, answers
    server.shutdown()


@pytest.mark.parametrize("name, env", [("deepseek", "DEEPSEEK_API_KEY"), ("openai", "OPENAI_API_KEY")])
def test_each_service_uses_its_own_key_without_thinking(service, monkeypatch, name, env):
    seen, _ = service
    with pytest.raises(VietdubError, match=env):
        translate.ChatConfig.from_preset(name, None, None)
    monkeypatch.setenv(env, "sk-secret")
    translate.ChatConfig.from_preset(name, None, None).chat("s", "u")
    path, auth, body = seen[0]
    assert path == "/chat/completions" and auth == "Bearer sk-secret" and body["reasoning_effort"] == "none"


def test_settings_a_model_refuses_are_dropped_and_remembered(service, monkeypatch):
    seen, answers = service
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    answers += [(400, {"error": {"message": "Unsupported value: 'temperature' does not support 0"}}),
                (400, {"error": {"message": "Unsupported parameter: 'reasoning_effort'"}})]
    chat = translate.ChatConfig.from_preset("openai", "other", None)
    assert chat.chat("s", "u") and len(seen) == 3
    chat.chat("s", "u")
    assert len(seen) == 4 and not {"temperature", "reasoning_effort"} & set(seen[-1][2])


@pytest.mark.parametrize("status, error, text, retry", [
    (401, {"message": "Incorrect API key provided: sk-abcd"}, "từ chối khoá", False),
    (400, {"message": "Please pass a valid API key"}, "từ chối khoá", False),
    (402, {"message": "Insufficient Balance"}, "hết tiền", False),
    (429, {"message": "quota", "code": "insufficient_quota"}, "hết tiền", False),
    (404, {"message": "no such model"}, "không có model", False),
    (429, {"message": "slow down"}, "429", True), (503, {"message": "busy"}, "503", True)])
def test_errors_say_what_to_do(service, monkeypatch, status, error, text, retry):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    service[1].append((status, {"error": error}))
    with pytest.raises(VietdubError, match=text) as e:
        translate.ChatConfig.from_preset("deepseek", None, None).chat("s", "u")
    assert isinstance(e.value, TransientError) is retry and "sk-abcd" not in str(e.value)


def test_check_command(service, monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["ai"]) == 2
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-one")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-two")
    assert cli.main(["ai"]) == 0
    out = capsys.readouterr().out
    assert "deepseek (deepseek-flash): dùng được" in out and "openai (gpt-6-luna): dùng được" in out
    assert "chưa có khoá (GEMINI_API_KEY)" in out and "sk-" not in out
    service[1].append((401, {"error": {"message": "bad"}}))
    assert cli.main(["ai", "openai"]) == 2


def test_unknown_service_is_reported_when_loading(tmp_path):
    file = tmp_path / "pipeline.toml"
    file.write_text('[dubbing]\ntranslator = "chatgpt"\n', encoding="utf-8")
    with pytest.raises(VietdubError, match="deepseek, openai"):
        config.load(file)


def test_auto_follows_the_priority_and_moves_on(service, monkeypatch):
    seen, answers = service
    told = []
    monkeypatch.setattr(translate, "on_switch", told.append)
    with pytest.raises(VietdubError, match="Chưa có khoá AI nào"):
        translate.ChatConfig.from_preset("auto", None, None)
    models = {"GEMINI": "gemini-3.5-flash-lite", "OPENAI": "gpt-6-luna", "DEEPSEEK": "deepseek-flash"}
    for name, model in models.items():  # any single key works, and a better one takes over
        monkeypatch.setenv(f"{name}_API_KEY", "k")
        translate.ChatConfig.from_preset("auto", None, None).chat("s", "u")
        assert seen[-1][2]["model"] == model
    chat = translate.ChatConfig.from_preset("auto", None, None)
    answers += [(402, {"error": {"message": "Insufficient Balance"}}), (503, {"error": {"message": "busy"}})]
    seen.clear()
    assert chat.chat("s", "u") and chat.chat("s", "u")
    assert [b["model"] for _, _, b in seen] == ["deepseek-flash", "gpt-6-luna", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]
    assert "DeepSeek" in told[0] and "hết tiền" in told[0] and len(told) == 2


@pytest.mark.parametrize("last, retry", [(401, False), (503, True)])
def test_auto_reports_every_service_when_none_works(service, monkeypatch, last, retry):
    monkeypatch.setattr(translate, "on_switch", lambda m: None)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    service[1].extend([(402, {"error": {"message": "x"}}), (last, {"error": {"message": "x"}})])
    with pytest.raises(VietdubError, match="DeepSeek: .*OpenAI: ") as e:
        translate.ChatConfig.from_preset("auto", None, None).chat("s", "u")
    assert isinstance(e.value, TransientError) is retry


def test_a_named_service_is_never_replaced(service, monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    with pytest.raises(VietdubError, match="DEEPSEEK_API_KEY"):
        translate.ChatConfig.from_preset("deepseek", None, None)
    file = tmp_path / "pipeline.toml"
    file.write_text('[dubbing]\ntranslator = "auto"\nmodel = "x"\n', encoding="utf-8")
    with pytest.raises(VietdubError, match="auto"):
        config.load(file)
