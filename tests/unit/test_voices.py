import sys
import types
from pathlib import Path

import pytest

from vietdub.auto import config as auto_config
from vietdub.auto import creating, narration, review_edit
from vietdub.auto.store import Store
from vietdub.engines import tts, voices
from vietdub.models import VietdubError, VoiceBusy


@pytest.fixture
def ready(tmp_path, monkeypatch):
    monkeypatch.setattr(voices, "installed", lambda: True)
    path = tmp_path / "pipeline.toml"
    path.write_text('[storage]\nlibrary = "library"\n', encoding="utf-8")
    return auto_config.load(path), Store(str(tmp_path / "v.db"))


def film(n):
    return {"id": f"created:{n}", "source": "created", "title": "x", "out_dir": None}


def test_each_video_gets_the_next_voice_and_keeps_it(ready):
    cfg, store = ready
    first = [narration.of(cfg, store, film(n)) for n in range(9)]
    assert tuple(first[:8]) == voices.ROTATION and first[8] == voices.ROTATION[0]
    narration.choose(store, "vieneu:Đức Trí")
    assert narration.of(cfg, store, film(0)) == first[0]  # decided already
    assert narration.of(cfg, store, film(20)) == "vieneu:Đức Trí"
    with pytest.raises(VietdubError):
        narration.choose(store, "vieneu:Ai đó")


def test_a_film_begun_with_the_old_voice_keeps_it(ready):
    cfg, store = ready
    clips = cfg.library / "dubbed" / "created_7" / "work" / "clips"
    clips.mkdir(parents=True)
    (clips / "00001_raw.mp3").write_bytes(b"x")
    assert narration.of(cfg, store, film(7)) is None


def test_a_film_stuck_on_the_online_voice_is_read_again_by_a_local_one(ready, monkeypatch):
    cfg, store = ready
    clips = cfg.library / "dubbed" / "created_7" / "work" / "clips"
    clips.mkdir(parents=True)
    (clips / "00001_raw.mp3").write_bytes(b"x")
    asked = []

    def attempt(cfg, store, video, log):
        asked.append(narration.of(cfg, store, video))
        if not (asked[-1] or "").startswith(voices.LOCAL):
            raise VoiceBusy("no answer")
        assert not clips.exists()
        return {"title": "done"}

    monkeypatch.setattr(creating, "_build", attempt)
    assert creating.build(cfg, store, film(7), print) == {"title": "done"} and asked == [None, voices.ROTATION[0]]
    assert narration.of(cfg, store, film(7)) == voices.ROTATION[0]


def test_an_online_voice_that_was_chosen_is_waited_for(ready, monkeypatch):
    cfg, store = ready
    narration.choose(store, "vi-VN-HoaiMyNeural")

    def attempt(cfg, store, video, log):
        narration.of(cfg, store, video)
        raise VoiceBusy("no answer")

    monkeypatch.setattr(creating, "_build", attempt)
    with pytest.raises(VoiceBusy):
        creating.build(cfg, store, film(1), print)
    assert narration.of(cfg, store, film(1)) == "vi-VN-HoaiMyNeural"


def test_without_the_package_nothing_changes(ready, monkeypatch):
    cfg, store = ready
    monkeypatch.setattr(voices, "installed", lambda: False)
    assert narration.of(cfg, store, film(1)) is None and len(voices.available()) == 2
    assert not any("vieneu" in v["id"] for v in review_edit.voice_catalog())


def test_a_reviewer_can_choose_a_local_voice(ready):
    assert "vieneu:Thái Sơn|+0Hz|+0%" in {v["id"] for v in review_edit.voice_catalog()}
    assert not any("vieneu" in v["id"] for v in review_edit.voice_catalog("en"))


def test_local_voice_writes_whole_files_and_waits_for_its_download(ready, tmp_path, monkeypatch):
    np, _ = pytest.importorskip("numpy"), pytest.importorskip("soundfile")
    loads, tmp_path = [], tmp_path / "clips"
    tmp_path.mkdir()

    class Fake:
        def __init__(self, **options):
            loads.append(options)
            if len(loads) == 1:
                raise OSError("no network")

        def infer(self, text, voice):
            assert voice == "Đức Trí"
            return np.zeros(48000, dtype="float32")

    monkeypatch.setattr(tts, "_local", None)
    monkeypatch.setitem(sys.modules, "vieneu", types.SimpleNamespace(Vieneu=Fake))
    synth = tts.get("edge", "vieneu:Đức Trí")
    with pytest.raises(VoiceBusy, match="600 MB"):
        synth("một", tmp_path / "00001_raw")
    assert synth("một", tmp_path / "00001_raw").stat().st_size > 80000 and synth("hai", tmp_path / "00002_raw").suffix == ".wav"
    assert len(loads) == 2 and sorted(p.name for p in tmp_path.iterdir()) == ["00001_raw.wav", "00002_raw.wav"]
    with pytest.raises(VietdubError):
        tts.speak("vieneu:Ai đó")


def test_every_voice_has_a_sample():
    folder = Path(voices.__file__).parents[1] / "web" / "static" / "voices"
    assert {n.sample for n in voices.NARRATORS} == {f.stem for f in folder.glob("*.mp3") if f.stat().st_size > 5000}
    assert set(voices.ROTATION) <= {n.id for n in voices.NARRATORS}
