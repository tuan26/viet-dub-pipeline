"""A video made from nothing, with stand-ins for the AI, Wikipedia and Wikimedia Commons."""
import io
import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from vietdub import create, media, youtube
from vietdub.auto import config as auto_config
from vietdub.auto import creating, orchestrator, publishing
from vietdub.auto.store import Store
from vietdub.engines import translate
from vietdub.ingest import net
from vietdub.models import VietdubError
from test_web import client, pytestmark, setup_admin  # noqa: F401

ARTICLE = "\n".join(f"Núi lửa số {n} phun trào vào năm {1900 + n} và tạo ra nhiều tro bụi trong khí quyển của Trái Đất." for n in range(40))
LINES = ["Bạn có biết núi lửa có thể phun trào không?", "Năm 1905 một ngọn núi lửa đã phun trào.", "Tro bụi bay lên rất cao trong khí quyển.",
         "Đợt phun trào năm 2999 lớn nhất.", "Đất quanh núi lửa thường rất màu mỡ."]


class World:
    def __init__(self, picture: bytes):
        self.picture, self.asked, self.urls, self.broken = picture, [], [], False

    def chat(self, _config, system, user):
        self.asked.append(user)
        if self.broken:
            return "tôi không biết"
        if "Đề xuất 6 chủ đề" in user:
            return 'Đây: [{"title": "Chuyện không có thật", "wiki": "khong-co"}, {"title": "Bí mật núi lửa", "wiki": "Núi lửa"}]'
        if "Lập dàn ý" in user:
            return json.dumps({"ok": True, "title": "Bí mật núi lửa", "sections": [{"heading": f"Phần {n}", "image": q} for n, q in
                                                                                 ((1, "volcano"), (2, "volcano ash"), (3, "nothing"))]})
        if "Viết lời dẫn" in user:
            n = re.search(r"phần “Phần (\d)”", user)[1]
            return json.dumps([f"{x[:-1]} phần {n}." if n == "1" else f"{x[:-1]} {'nhé' if n == '2' else 'đó'}." for x in LINES])
        if "[" in user:  # translation or the choice of shorts
            try:
                rows = json.loads(user[user.index("["):])
            except ValueError:
                return "?"
            word = "火山は大きな山です" if "Japanese" in system else "The volcano is a large mountain"
            return json.dumps([" ".join([word, *re.findall(r"\d+", r)]) for r in rows])
        return "?"

    def open(self, url):
        self.urls.append(url)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        if "wikipedia" in url:
            page = {"title": "Núi lửa", "extract": ARTICLE + "\n== Tham khảo ==\nx", "fullurl": "https://vi.wikipedia.org/wiki/N"}
            data = {"query": {"pages": {"1": page}}} if q["gsrsearch"] == "Núi lửa" else {}
        elif "api.php" in url:
            def image(i, license, name):
                return {"pageid": i, "index": i, "title": f"File:Ảnh {i}.png", "imageinfo": [{
                    "url": f"https://upload/{i}.png", "thumburl": f"https://upload/{i}.png", "mime": "image/png", "width": 1600, "height": 900,
                    "extmetadata": {"License": {"value": license}, "LicenseShortName": {"value": name}, "Artist": {"value": "<b>Jane</b>"}}}]}
            data = {"query": {"pages": {str(i): image(i, *x) for i, x in enumerate(
                [("cc-by-sa-4.0", "CC BY-SA 4.0"), ("cc-by-4.0", "CC BY 4.0"), ("cc-by-nc-4.0", "CC BY-NC 4.0"), ("cc0", "CC0")], 1)}}} \
                if q["gsrsearch"] == "filetype:bitmap volcano" else {}
        else:
            return io.BytesIO(self.picture)
        return io.BytesIO(json.dumps(data).encode())


@pytest.fixture
def world(tmp_path, monkeypatch):
    png = tmp_path / "p.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1600x900", "-frames:v", "1", str(png)], check=True)
    w = World(png.read_bytes())
    monkeypatch.setattr(net, "_open", w.open)
    monkeypatch.setattr(translate.ChatConfig, "chat", lambda self, s, u: w.chat(self, s, u))
    monkeypatch.setattr(create, "SIZE", "640x360")
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    return w


def setup(tmp_path, extra="", create_options="enabled = true\nminutes = 1\n"):
    (tmp_path / "pipeline.toml").write_text(
        f'[dubbing]\ntts = "beep"\nspeakers = "auto"\nseparate = true\ntranslator = "ollama"\n{extra}[create]\n{create_options}'
        "[limits]\nmin_free_ram_gb = 0\nmin_free_gb = 0\nretry_minutes = 0\n", encoding="utf-8")
    cfg = auto_config.load(tmp_path / "pipeline.toml")
    cfg.dubbing.update(speakers=None if "ja" not in extra else "auto")
    return cfg, Store(cfg.database)


def test_no_usable_video_becomes_a_finished_one_in_three_languages(tmp_path, world):
    cfg, store = setup(tmp_path, 'extra_languages = ["en", "ja"]\n[shorts]\nauto = true\ncount = 1\nmin_seconds = 8\nmax_seconds = 15\n')
    orchestrator.run_once(cfg, store, log=lambda m: None)
    rows = {v["target"] or "vi": v for v in store.videos()}
    assert set(rows) == {"vi", "en", "ja"}, [(v["state"], v["error"]) for v in rows.values()]
    main = rows["vi"]
    assert main["title"] == "Bí mật núi lửa" and main["id"] == "created:0001"  # the first idea had no article
    out = Path(main["out_dir"])
    text = (out / "source.srt").read_text(encoding="utf-8")
    assert "1905" in text and "2999" not in text  # a number the article does not have
    for code, v in rows.items():
        assert v["state"] in ("QC_PASS", "NEEDS_REVIEW") and (v["shorts"], v["shorts_error"]) == ("DONE", None)
        qc = json.loads((Path(v["out_dir"]) / "qc.json").read_text(encoding="utf-8"))
        assert not qc["critical"], (code, qc["reasons"])
        assert json.loads((Path(v["out_dir"]) / "report.json").read_text(encoding="utf-8"))["truncated"] == []
    film = Path(main["path"])
    assert not media.has_audio(film) and abs(media.duration(film) - media.duration(out / f"{film.stem}.vi.mp4")) < 0.5
    assert "CC BY 4.0" in main["attribution"] and "CC0" in main["attribution"]
    assert main["attribution"].count("curid=2") == 1  # the borrowed picture is credited once
    assert "BY-NC" not in main["attribution"] and "?curid=1\n" not in main["attribution"] + "\n"
    assert "Wikipedia: Núi lửa" in (out / "CREDITS.txt").read_text(encoding="utf-8")

    before = len(store.videos())
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert len(store.videos()) == before  # one is enough for now

    store.release(main["id"], "READY")
    youtube._save(cfg.library, {"id": "UC1", "title": "K", "refresh_token": "r", "connected_at": 1.0, "languages": ["vi"]})
    wanted = {r["kind"]: r["title"] for r in publishing.items(store, store.get(main["id"]))}
    publishing.queue(cfg, store, store.get(main["id"]), wanted, "UC1", privacy="private", made_for_kids=False, synthetic=False)
    sent = {u["kind"]: json.loads(u["body"]) for u in store.uploads()}
    assert set(sent) == {"long", "short_01"} and sent["long"]["snippet"]["title"] == "Bí mật núi lửa"
    for body in sent.values():
        assert "Jane" in body["snippet"]["description"] and body["status"]["containsSyntheticMedia"] is True


def test_when_a_video_is_made(tmp_path, world):
    cfg, store = setup(tmp_path)
    video = {"id": "a", "source": "s", "license": "owned", "state": "AWAITING_RIGHTS"}
    store.add(video)
    for state in ("DOWNLOADED", "READY"):
        store.release("a", state)
        assert creating.when_idle(cfg, store) is None
    store.release("a", "AWAITING_RIGHTS")  # not usable until a person confirms the rights
    assert creating.when_idle(cfg, store) == "created:0001"
    store.release("created:0001", "FAILED")
    assert creating.when_idle(cfg, store) is None  # a failure is not repeated at once
    for n in range(3):
        store.update("created:0001", created_at=time.time() - 2 * 86400)
        for v in store.videos():
            if v["source"] == "created":
                store.update(v["id"], state="READY", created_at=time.time() - 2 * 86400)
        creating.when_idle(cfg, store)
    assert store.count_created() == 3  # per week
    cfg.create["enabled"] = False
    store.sql("DELETE FROM videos")
    assert creating.when_idle(cfg, store) is None


def test_interrupted_work_continues_from_the_script(tmp_path, world, monkeypatch):
    cfg, store = setup(tmp_path)
    vid = creating.add(cfg, store, "Núi lửa")
    real = create.render
    monkeypatch.setattr(create, "render", lambda *a: (_ for _ in ()).throw(VietdubError("đầy đĩa")))
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert store.get(vid)["state"] == "FAILED" and not any("Đề xuất" in q for q in world.asked)
    monkeypatch.setattr(create, "render", real)
    world.asked.clear()
    world.urls.clear()
    c = client(tmp_path)
    c.post("/video/action", data={"csrf": setup_admin(c), "id": vid, "action": "retry"})
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert store.get(vid)["state"] in ("QC_PASS", "NEEDS_REVIEW") and not any("Yêu cầu:\n- titles" not in q for q in world.asked) and not world.urls


def test_unusable_answers_stop_with_a_reason(tmp_path, world, monkeypatch):
    cfg, store = setup(tmp_path)
    vid = creating.add(cfg, store, "không có bài")
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert "Wikipedia" in store.get(vid)["error"]
    monkeypatch.setattr(create, "find_pictures", lambda *a: [])
    vid = creating.add(cfg, store, "Núi lửa")
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert "Không tìm được ảnh" in store.get(vid)["error"]
    world.broken = True
    vid = creating.add(cfg, store)
    orchestrator.run_once(cfg, store, log=lambda m: None)
    assert store.get(vid)["state"] == "FAILED" and "AI" in store.get(vid)["error"]


def test_dashboard_button_and_settings(tmp_path, world):
    cfg, store = setup(tmp_path)
    c = client(tmp_path)
    page = c.post("/video/create", data={"csrf": setup_admin(c), "topic": "Núi <lửa>"}).text
    assert "Núi &lt;lửa&gt;" in page and store.get("created:0001")["state"] == "APPROVED"
    for bad in ("minutes = 60", 'theme = " "', "per_week = 0"):
        with pytest.raises(VietdubError):
            setup(tmp_path, create_options=bad + "\n")


def test_lines_are_checked():
    good, bad = create.check_lines(["Có 1.500 người đã tới đây.", "Có 1600 người đã tới đây.", "Ngắn", 5, "这是中文 không phải tiếng Việt"], {"1500"})
    assert good == ["Có 1.500 người đã tới đây."] and len(bad) == 4


def test_length_is_chosen_per_video(tmp_path, world, monkeypatch):
    cfg, store = setup(tmp_path, create_options="enabled = false\nminutes = 5\n")
    c = client(tmp_path)
    token = setup_admin(c)
    assert re.search(r'value="5(\.0)?" selected>Khoảng 5 phút', c.get("/videos").text)
    for bad in ("0", "16", "nan", "x"):
        assert "Thời lượng phải" in c.post("/video/create", data={"csrf": token, "topic": "Núi lửa", "minutes": bad}).text, bad
    assert not store.videos()
    page = c.post("/video/create", data={"csrf": token, "topic": "Núi lửa", "minutes": "8"}).text
    assert "khoảng 8 phút" in page
    c.post("/video/create", data={"csrf": token, "topic": "Núi lửa", "minutes": ""})
    asked = []
    monkeypatch.setattr(create, "make", lambda *a, **k: asked.append(a[4]) or {"title": "t", "credits": "", "source": ""})
    for v in store.videos():
        creating.build(cfg, store, v, lambda m: None)
    assert asked == [8, 5]
