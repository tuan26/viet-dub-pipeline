"""The whole chain without a person in between: Vietnamese, English, Japanese, long and short."""
import json
from pathlib import Path

import pytest

from vietdub import cli, languages, shorts
from vietdub.auto import orchestrator, versions
from vietdub.engines import translate
from vietdub.models import Segment, VietdubError
from test_web import client, processed, project, pytestmark, setup_admin  # noqa: F401

SAY = {"tiếng Việt": "Xin chào bạn 12", "English": "Hello friend 12", "Japanese": "こんにちは12"}


@pytest.fixture
def auto(project, monkeypatch):  # noqa: F811
    def chat(self, system, user):
        text = next((v for k, v in SAY.items() if k in system), "")
        try:
            rows = json.loads(user[user.index("["):])
        except ValueError:
            return "không biết"  # asked to choose shorts: scoring takes over
        return json.dumps([text] * len(rows), ensure_ascii=False)

    monkeypatch.setattr(translate.ChatConfig, "chat", chat)
    file = project / "pipeline.toml"
    file.write_text(file.read_text(encoding="utf-8").replace('translator = "none"', 'translator = "ollama"\nextra_languages = ["en", "ja"]')
                    + "[shorts]\nauto = true\ncount = 1\nmin_seconds = 5\nmax_seconds = 6\n[limits]\nmin_free_ram_gb = 0\nmin_free_gb = 0\n",
                    encoding="utf-8")
    return project


def test_one_run_leaves_every_output_for_three_languages(auto):
    cfg, store, vid = processed(auto)
    rows = {v["target"] or "vi": v for v in store.videos()}
    assert set(rows) == {"vi", "en", "ja"} and rows["en"]["parent"] == vid
    for code, v in rows.items():
        assert v["state"] in ("QC_PASS", "NEEDS_REVIEW"), v["error"]  # nobody approved anything
        assert (v["shorts"], v["shorts_error"]) == ("DONE", None)
        out = Path(v["out_dir"])
        for name in (f"clip.{code}.mp4", f"clip.{code}.srt", "source.srt", "CREDITS.txt", "shorts/short_01.mp4"):
            assert (out / name).is_file(), name
        assert "Hello 12" in (out / "source.srt").read_text(encoding="utf-8")
        text = (out / f"clip.{code}.srt").read_text(encoding="utf-8")
        assert {"vi": "Xin chào", "en": "Hello friend", "ja": "こんにちは"}[code] in text
        assert json.loads((out / "report.json").read_text(encoding="utf-8"))["untranslated"] == []
    before = {v["id"]: v["updated_at"] for v in store.videos()}
    assert orchestrator.run_once(cfg, store, log=lambda m: None)["processed"] == 0  # nothing redone
    assert before == {v["id"]: v["updated_at"] for v in store.videos()}

    c = client(auto)
    setup_admin(c)
    page = c.get("/video", params={"id": vid}).text
    assert "Kết quả từng bước" in page and page.count("<td>1 Short</td>") == 3 and page.count("Tạo bản này") == 1  # only the original is left to add
    for v in rows.values():
        for kind in ("original", "dubbed", "srt", "source_srt", "credits"):
            assert c.get("/media", params={"id": v["id"], "kind": kind}).status_code == 200, kind
    assert "Bản dịch tiếng Nhật" in c.get("/review", params={"id": rows["ja"]["id"]}).text


def test_exporting_again_cuts_that_version_again(auto):
    cfg, store, vid = processed(auto)
    store.release(vid, "DOWNLOADED")
    ready = store.get(vid + "@en")["updated_at"]
    orchestrator.run_once(cfg, store, log=lambda m: None)
    out = store.get(vid)["out_dir"]
    assert not shorts.load(Path(out) / "shorts", Path(out) / "clip.vi.mp4")["stale"]
    assert store.get(vid + "@en")["updated_at"] == ready and len(store.videos()) == 3


def test_written_permission_waits_for_a_person(auto):
    cfg, store, vid = processed(auto)
    video = {**store.get(vid), "license": "licensed", "shorts": None, "id": "other"}
    fields, notes = versions.chain(cfg, store, video)
    assert fields == {} and "văn bản cho phép" in notes[0]
    with pytest.raises(VietdubError, match="cần xác nhận"):
        versions.create(cfg, store, video, "en")


def test_no_version_in_the_language_already_spoken(auto, monkeypatch):
    from vietdub.engines import asr

    monkeypatch.setattr(asr, "transcribe", lambda *a, **k: [Segment(1, 0.5, 2.0, "Do you know what that is? It is a cat 12"), Segment(2, 3, 5, "I like it and you 12")])
    _, store, _ = processed(auto)
    assert {v["target"] or "vi" for v in store.videos()} == {"vi", "ja"}


def test_deleting_one_version_keeps_the_shared_download(auto):
    cfg, store, vid = processed(auto)
    shared = cfg.library / "clip.mp4"
    shared.write_bytes(Path(store.get(vid)["path"]).read_bytes())
    for v in store.videos():
        store.update(v["id"], path=str(shared))
    c = client(auto)
    token = setup_admin(c)
    c.post("/video/action", data={"csrf": token, "id": vid + "@en", "action": "delete"})
    assert store.get(vid + "@en")["state"] == "DELETED" and shared.exists()


def test_run_command_makes_languages_and_shorts(auto, tmp_path, capsys):
    out = tmp_path / "o"
    base = ["run", str(auto / "videos" / "clip.mp4"), "-o", str(out), "--license", "owned", "--source", "me", "--tts", "beep"]
    assert cli.main([*base, "--to", "vi,en", "--shorts", "1"]) == 0
    assert (out / "clip.vi.mp4").is_file() and (out / "en" / "clip.en.mp4").is_file()
    assert "Không cắt được Short" in capsys.readouterr().out  # six seconds is too short to cut; the long videos stand
    assert cli.main([*base, "--to", "xx"]) == 2


def test_telling_languages_apart():
    assert languages.guess(["これは猫です"]) == "ja" and languages.guess(["我没有时间"]) == "zh"
    assert languages.guess(["Tôi không biết điều đó"]) == "vi"
    assert languages.foreign("我现在真的没有时间去那里了", "ja") and not languages.foreign("時間がない", "ja")
    assert languages.foreign("Tôi không biết", "en") and not languages.foreign("Hello", "en")
    text = shorts.captions([Segment(1, 0, 4, "x", "今日はとても良い天気なので、散歩に行きましょう。")], 0, 4, "ja")
    shown = [r.split("Main,")[1] for r in text.splitlines() if r.startswith("Dialogue")]
    assert "".join(shown) == "今日はとても良い天気なので、散歩に行きましょう。" and all(len(x) <= 14 for x in shown)
