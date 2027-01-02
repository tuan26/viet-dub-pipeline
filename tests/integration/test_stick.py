"""Stick-figure films from ready stories."""
import json
import wave

import pytest

cv2 = pytest.importorskip("cv2")
pytest.importorskip("PIL")

from vietdub import media  # noqa: E402
from test_create import setup  # noqa: E402
from test_web import client, pytestmark, setup_admin  # noqa: E402,F401
from vietdub.auto import orchestrator  # noqa: E402
from vietdub.models import VietdubError  # noqa: E402
from vietdub.stick import film, figure, scenes  # noqa: E402


def quiet(text, stem):
    out = stem.with_suffix(".wav")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x20\x00\xe0" * 5600)
    return out


STORY = """title: Thử
source: Nguồn | https://example.org/a
== Một | tense
@ street night raining : man 30 scared walk to50 ; 🐀 65 x3 s0.6 ; "1348" y14 ; woman 80 say="Ơ!" +1
Câu một.
Câu hai.
== Hai | happy
@ blue : bars "A=1,B=2" ; arrow 10 20 30 40
Câu ba.
"""


@pytest.mark.parametrize("key", [s["key"] for s in film.library()])
def test_every_story_is_whole(key):
    story = film.load(key)
    lesson = bool(story.series)  # a lesson is a few minutes with one short; a story is a long film with three
    assert (180 < story.words < 1400 if lesson else 2400 < story.words < 4500) and story.sources and all("https://" in s for s in story.sources)
    assert len(story.shorts) == (1 if lesson else 3) and story.tags and sum(len(t) + 3 for t in story.tags) < 480
    lines = [x for s in story.script()["sections"] for x in s["lines"]]
    for m in story.shorts:  # about 20 to 60 seconds, and a title with room for more
        assert m["last"] <= len(lines) and 40 < sum(len(x.split()) for x in lines[m["first"] - 1:m["last"]]) < 190 and len(m["title"]) <= 90
    assert all(1 <= len(s.lines) <= 3 for p in story.parts for s in p["shots"])
    for p in story.parts:  # a thing cannot wait for a sentence that never comes
        for s in p["shots"]:
            assert all(i.get("from", 0) < len(s.lines) for i in s.items), s.lines[0]


def test_lessons_are_numbered_without_gaps():
    lessons = [film.load(s["key"]) for s in film.library() if s["series"]]
    assert len({x.title for x in lessons}) == len(lessons)
    for series in {x.series for x in lessons}:
        group = [x for x in lessons if x.series == series]
        assert [x.number for x in group] == list(range(1, len(group) + 1)), series
        assert len({x.key.split("-")[0] for x in group}) == 1, series  # one prefix, so files of a series stay together


def test_screenshot_moves_closer_and_circles_the_button():
    """A view shows the whole screen first, then a closer part with a ring; every screenshot is used by some lesson."""
    story = film.parse('title: a\n== b\n@ paper : bot 9 s0.85 ; view "n04d" zoom="40,30,50,50" ring="57.6,44.7,8.6,15"\nMột.', "k")
    shot = story.parts[0]["shots"][0]
    scene = film.Scene({"place": shot.place, "mode": shot.mode, "effects": [], "camera": shot.camera, "items": shot.items, "mood": "calm",
                        "badge": "", "frames": 120, "cues": [0.1], "ends": [4.5]}, 1)
    wide, near = scene.frame(20), scene.frame(118)
    red = [((f[..., 2] > 200) & (f[..., 1] < 90) & (f[..., 0] < 90)).sum() for f in (wide, near)]
    assert red[0] < 500 < 4000 < red[1] and abs(wide.astype(int) - near).mean() > 3
    for bad in ('view "nothing"', 'view "n04d" ring="1,2,3"', 'view "n04d" zoom="90,10,30,30"', 'view "../film"'):
        with pytest.raises(VietdubError):
            film.parse(f"title: a\n== b\n@ paper : {bad}\nx", "k")
    used = {i["text"] for s in film.library() for p in film.load(s["key"]).parts for shot in p["shots"] for i in shot.items if i["type"] == "view"}
    assert used == {p.stem for p in film.SHOTS.glob("*.webp")}


def test_lesson_pictures(tmp_path):
    """Messages, lists and tables stay inside the picture, and the lesson's number is on it."""
    text = ('title: a\nseries: Học | 7\n== b | happy\n@ screen : ask "' + "chữ rất dài " * 12 + '" ; reply "' + "trả lời dài " * 40 + '"\nMột.\n'
            '@ blue : bot 15 ; steps "' + "Tiêu đề dài " * 6 + '|một|hai" 90 ; table "A,B|1,2" 30 y80 ; card "Ghi chú|x" 60 y80\nHai.')
    story = film.parse(text, "k")
    assert (story.series, story.number) == ("Học", 7)
    for shot in (s for p in story.parts for s in p["shots"]):
        scene = film.Scene({"place": shot.place, "mode": shot.mode, "effects": [], "camera": "still", "items": shot.items, "mood": "happy",
                            "badge": "Học: tập 7", "frames": 120, "cues": [0.1], "ends": [4.5]}, 1)
        frame = scene.frame(118)
        assert frame.shape == (1080, 1920, 3)
        talk = [i for i in scene.items if "rows" in i]
        assert all(i["top"] + (len(i["rows"]) * 64 + 40) * scene.tight < 985 for i in talk)
    for bad in ('series: Học\n== b', '== b\n@ blue : card 50\nx'):
        with pytest.raises(VietdubError):
            film.parse("title: a\n" + bad, "k")


def test_mistakes_name_the_line():
    for bad, reason in (("@ nowhere\nx", "bối cảnh"), ("@ blue : dragon 5\nx", "dragon"), ("@ blue : man 5 jumpy\nx", "jumpy"), ("x", "chưa có hình"), ('@ blue : "🐀"\nx', "biểu tượng")):
        with pytest.raises(VietdubError, match=f"dòng 3.*{reason}"):
            film.parse(f"title: a\n== b\n{bad}", "k")
    with pytest.raises(VietdubError):
        film.load("../secret")


def test_every_place_effect_and_person_can_be_drawn():
    pen = figure.Pen(scenes.paint("blue")[0])
    for place in scenes.PLACES:
        frame, ground = scenes.paint(place, "night")
        assert frame.shape == (1080, 1920, 3) and 700 < ground < 1080
    for name in scenes.EFFECTS:
        if name != "shake":
            scenes.effect(name, frame, 1.3, 2)
    for i, who in enumerate(figure.PEOPLE):
        figure.person(pen, 900, 900, 1.0, who, figure.POSES[i % len(figure.POSES)], figure.FACES[i % len(figure.FACES)], i % 2 == 0)


def test_film_matches_the_narration(tmp_path, monkeypatch):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "thu.txt").write_text(STORY, encoding="utf-8")
    monkeypatch.setattr(film, "STORIES", tmp_path / "s")
    made = film.build("thu", tmp_path / "out", tmp_path / "f.mp4", quiet, lambda m: None)
    lines = json.loads((tmp_path / "out/work/segments.json").read_text())
    assert [x["text"] for x in lines] == ["Câu một.", "Câu hai.", "Câu ba."]
    assert abs(media.duration(tmp_path / "f.mp4") - lines[-1]["end"]) < 2.5
    assert "https://example.org/a" in made["credits"] and "Twemoji" in made["credits"]
    assert [p.name for p in (tmp_path / "out/work/create").glob("*.mp4")] == []


def test_button_makes_a_checked_video_without_any_ai(tmp_path, monkeypatch):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "thu.txt").write_text(STORY, encoding="utf-8")
    monkeypatch.setattr(film, "STORIES", tmp_path / "s")
    cfg, store = setup(tmp_path, create_options="")
    cfg.dubbing["translator"] = "none"
    c = client(tmp_path)
    token = setup_admin(c)
    assert "Chỉ làm video" in c.get("/find").text
    assert "Không có kịch bản" in c.post("/find/story", data={"csrf": token, "story": "../x"}).text and not store.videos()
    assert "Đã thêm" in c.post("/find/story", data={"csrf": token, "story": "thu"}).text
    assert "Xem video" in c.get("/find").text
    orchestrator.run_once(cfg, store, log=lambda m: None)
    video = store.videos()[0]
    assert video["state"] in ("QC_PASS", "NEEDS_REVIEW"), video["error"]
    assert video["title"] == "Thử" and "Twemoji" in video["attribution"] and video["page_url"] == "https://example.org/a"


def test_a_counter_counts_between_its_numbers_and_stands_where_told(monkeypatch):
    seen = []
    monkeypatch.setattr(film.Scene, "_text", lambda self, pen, i, *rest: seen.append((i["text"], i["x"], i.get("y"))))
    for numbers in ('37 0 80 18 "giây"', '0 5000 "km"', '7'):
        shot = film.parse(f"title: a\n== a\n@ paper : count {numbers}\nx").parts[0]["shots"][0]
        film.Scene({"place": "paper", "mode": "day", "effects": [], "camera": "", "items": shot.items, "mood": "calm",
                    "frames": 120, "cues": [0.1], "ends": [4.8]}, 0).frame(110)
    assert seen == [("0 giây", 80, 18), ("5.000 km", 50, None), ("7", 50, None)]
