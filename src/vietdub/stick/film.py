"""A written story -> a stick-figure film with quiet music, and its narration as timed lines.

A story is a text file. ``@`` starts a picture, other lines are read aloud:

    title: ...
    source: Name | https://...
    tags: one, two
    short: 21-26 | words / on the picture | title      (sentences 21 to 26, counted over the whole story)
    == Part name | tense
    @ street night raining : man 30 scared walk ; 🐀 65 s0.6 ; "1348"
    A sentence.
    Another sentence over the same picture.

One item is a person, an emoji or "words", followed in any order by: a number (x, percent), y40,
s1.2 (size), L (look left), to70 (move there), +1 (appear at the second sentence), -1 (leave then),
x5 (a crowd), r20 (turned), a pose, a face, hat=, hold=, c= (colour), say="..." and for emoji and
words one of bob spin shake float rise drop grow beat.

For lessons: on ``@ screen``, ask "…" and reply "…" are messages to and from an AI, typed out one
below the other. card "Heading|line|line", steps (the same, numbered) and table "A,B|1,2" stand anywhere;
their lines come one by one. ``series: Name | 12`` in the head puts the lesson's number on the picture.
view "name" is a real screenshot, shots/name.webp; zoom="x,y,w,h" (percent of it) moves closer after a moment
and ring="x,y,w,h" circles the button being talked about."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .. import create, media
from ..engines.tts import SynthFn
from ..models import Segment, VietdubError

FPS = 24
STORIES = Path(__file__).parent / "stories"
SHOTS = Path(__file__).parent / "shots"
MOODS = "calm happy sad tense epic mystery".split()
MOVES = "bob spin shake float rise drop grow beat still".split()
MODES = "day clear dawn dusk night storm red grey black hot".split()
PANELS = "ask reply card steps table view".split()
_TOKEN = re.compile(r'(?:\w+=)?"[^"]*"|\S+')


@dataclass
class Shot:
    place: str
    mode: str = "day"
    effects: list = field(default_factory=list)
    camera: str = ""
    items: list = field(default_factory=list)
    lines: list = field(default_factory=list)


@dataclass
class Story:
    key: str
    title: str = ""
    about: str = ""
    sources: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    shorts: list = field(default_factory=list)  # {"first", "last", "heading", "title"}
    series: str = ""
    number: int = 0
    parts: list = field(default_factory=list)  # {"name", "mood", "shots"}

    def script(self) -> dict:
        return {"sections": [{"lines": [x for s in p["shots"] for x in s.lines]} for p in self.parts]}

    @property
    def words(self) -> int:
        return sum(len(x.split()) for s in self.script()["sections"] for x in s["lines"])


def _item(text: str, where: str) -> dict:
    from . import figure

    tokens = _TOKEN.findall(text)
    head, d = tokens[0], {}
    if head.startswith('"'):
        d = {"type": "text", "text": head.strip('"')}
        if any(ord(c) > 0x2FFF for c in head):
            raise VietdubError(f"{where}: chữ trên hình không được chứa biểu tượng, hãy tách riêng: {head}.")
    elif head in figure.PEOPLE:
        d = {"type": "person", "who": head}
    elif head in ("arrow", "bars", "count", "line", "circle"):
        d = {"type": head}
    elif head in PANELS:
        d = {"type": head, "text": ""}
        if not any(t.startswith('"') and t.strip('"') for t in tokens[1:]):
            raise VietdubError(f"{where}: “{head}” phải có chữ trong ngoặc kép.")
    elif not re.match(r"[A-Za-z0-9_]", head):
        if figure.sprite(head) is None:
            raise VietdubError(f"{where}: chưa có hình {head}.")
        d = {"type": "emoji", "text": head}
    else:
        raise VietdubError(f"{where}: không hiểu “{head}”.")
    for t in tokens[1:]:
        if t.startswith('"'):
            d["text"] = t.strip('"').replace("''", '"')  # two apostrophes stand for a quotation mark
        elif m := re.fullmatch(r"(\w+)=(.*)", t):
            k, v = m[1], m[2].strip('"')
            if d["type"] == "view" and k in ("zoom", "ring"):
                box = [float(x) for x in v.split(",")] if re.fullmatch(r"\d+(\.\d+)?(,\d+(\.\d+)?){3}", v) else []
                if not box or box[2] <= 0 or box[3] <= 0 or box[0] + box[2] > 100.5 or box[1] + box[3] > 100.5:
                    raise VietdubError(f"{where}: {k} phải là 4 số phần trăm “x,y,rộng,cao” nằm trong ảnh.")
                d[k] = box
                continue
            known = {"c": figure.COLORS, "hat": figure.HATS, "hold": None, "say": None}
            if k not in known or known[k] is not None and v not in known[k] or k == "hold" and figure.sprite(v) is None:
                raise VietdubError(f"{where}: không hiểu “{t}”.")
            d[k] = v
        elif re.fullmatch(r"\d+(\.\d+)?" if d["type"] != "count" else r"-?\d+(\.\d+)?", t):
            d.setdefault("nums", []).append(float(t))
        elif m := re.fullmatch(r"(y|s|to|x|r|toy)(-?\d+(?:\.\d+)?)", t):
            d[{"x": "many"}.get(m[1], m[1])] = float(m[2])
        elif m := re.fullmatch(r"([+-])(\d)", t):
            d["from" if m[1] == "+" else "until"] = int(m[2])
        elif t in ("L", "R"):
            d["look"] = t
        elif t in figure.POSES and d["type"] == "person":
            d["pose"] = t
        elif t in figure.FACES and d["type"] == "person":
            d["face"] = t
        elif t in MOVES:
            d["move"] = t
        else:
            raise VietdubError(f"{where}: không hiểu “{t}”.")
    if d.get("nums"):
        d["x"] = d["nums"][0]
    if d["type"] == "view" and (not re.fullmatch(r"[\w-]+", d["text"]) or not (SHOTS / f"{d['text']}.webp").is_file()):
        raise VietdubError(f"{where}: chưa có ảnh màn hình “{d['text']}”.")
    return d


def parse(text: str, key: str = "") -> Story:
    from . import scenes

    story, shot = Story(key), None
    for n, raw in enumerate(text.splitlines(), 1):
        line, where = raw.strip(), f"{key} dòng {n}"
        if not line or line.startswith("#"):
            continue
        if line.startswith("=="):
            name, _, mood = line.strip("= ").partition("|")
            if (mood := mood.strip() or "calm") not in MOODS:
                raise VietdubError(f"{where}: không có nhạc “{mood}”.")
            story.parts.append({"name": name.strip(), "mood": mood, "shots": []})
            shot = None
        elif not story.parts:
            k, _, v = line.partition(":")
            if k == "source":
                story.sources.append(v.strip())
            elif k == "tags":
                story.tags = [t.strip() for t in v.split(",") if t.strip()]
            elif k == "short":
                m = re.fullmatch(r"\s*(\d+)-(\d+) \| (.+?) \| (.+)", v)
                if not m or not 1 <= int(m[1]) <= int(m[2]):
                    raise VietdubError(f"{where}: Short phải viết dạng “21-26 | chữ trên hình | tiêu đề”.")
                story.shorts.append({"first": int(m[1]), "last": int(m[2]), "heading": m[3].replace(" / ", "\n"), "title": m[4].strip()})
            elif k == "series":
                name, _, number = v.partition("|")
                if not number.strip().isdigit():
                    raise VietdubError(f"{where}: series phải viết dạng “Tên | 12”.")
                story.series, story.number = name.strip(), int(number)
            elif k in ("title", "about"):
                setattr(story, k, v.strip())
            else:
                raise VietdubError(f"{where}: không hiểu “{k}”.")
        elif line.startswith("@"):
            place, _, items = line[1:].partition(":")
            tokens = place.split()
            if tokens[0] not in scenes.PLACES:
                raise VietdubError(f"{where}: không có bối cảnh “{tokens[0]}”.")
            shot = Shot(tokens[0])
            for t in tokens[1:]:
                if t in MODES:
                    shot.mode = t
                elif t in scenes.EFFECTS:
                    shot.effects.append(t)
                elif t in ("in", "out", "left", "right", "still", "punch"):
                    shot.camera = t
                else:
                    raise VietdubError(f"{where}: không hiểu “{t}”.")
            shot.items = [_item(x.strip(), where) for x in items.split(" ;") if x.strip()]
            story.parts[-1]["shots"].append(shot)
        else:
            if shot is None:
                raise VietdubError(f"{where}: câu này chưa có hình.")
            shot.lines.append(line)
    if not story.title or not story.parts or any(not s.lines for p in story.parts for s in p["shots"]):
        raise VietdubError(f"{key}: kịch bản thiếu tiêu đề, hoặc có hình không kèm lời.")
    return story


def load(key: str) -> Story:
    file = STORIES / f"{key}.txt"
    if not re.fullmatch(r"[\w-]+", key) or not file.is_file():
        raise VietdubError(f"Không có kịch bản “{key}”.")
    return parse(file.read_text(encoding="utf-8"), key)


def library() -> list[dict]:
    """[{"key", "title", "about", "minutes", "series"}] without reading the pictures."""
    rows = []
    for file in sorted(STORIES.glob("*.txt")):
        head, _, body = file.read_text(encoding="utf-8").partition("\n==")
        meta = dict(x.split(":", 1) for x in head.splitlines() if ":" in x)
        spoken = sum(len(x.split()) for x in body.splitlines() if x.strip() and x.strip()[0] not in "@=#")
        rows.append({"key": file.stem, "title": meta.get("title", file.stem).strip(), "about": meta.get("about", "").strip(), "minutes": max(1, round(spoken / 172)),
                     "series": meta.get("series", "").partition("|")[0].strip()})
    return rows


# --- timing
def plan(story: Story, lines: list[Segment], total: float) -> list[dict]:
    """Every shot with its first frame, length, and the moments its later sentences begin."""
    out, at = [], iter(lines)
    for part in story.parts:
        for s in part["shots"]:
            rows = [next(at) for _ in s.lines]
            out.append({"place": s.place, "mode": s.mode, "effects": s.effects, "camera": s.camera, "items": s.items, "mood": part["mood"],
                        "badge": f"{story.series}: tập {story.number}" if story.series else "",
                        "start": rows[0].start - 0.15, "marks": [r.start for r in rows], "ends": [r.end for r in rows]})
    out[0]["start"] = 0.0
    for a, b in zip(out, out[1:] + [{"start": total}]):
        a["first"], a["frames"] = round(a["start"] * FPS), round(b["start"] * FPS) - round(a["start"] * FPS)
        a["cues"] = [max(0.0, m - a["start"]) for m in a.pop("marks")]
        a["ends"] = [e - a["start"] for e in a["ends"]]
    return out


# --- drawing one frame
def _pop(k: float) -> float:
    """0..1 -> size, going a little too far and coming back."""
    if k >= 1:
        return 1.0
    k = max(0.0, k) - 1
    return max(0.0, 1 + 2.4 * k ** 3 + 1.4 * k ** 2)


def _spread(n: int) -> list[float]:
    return {1: [50], 2: [32, 68], 3: [22, 50, 78], 4: [16, 39, 61, 84]}.get(n) or [8 + 84 * i / (n - 1) for i in range(n)]


class Scene:
    def __init__(self, shot: dict, number: int):
        from . import figure, scenes

        self.fig, self.scenes, self.shot, self.n = figure, scenes, shot, number
        self.back, self.ground = scenes.paint(shot["place"], shot["mode"], number % 7 + 1)
        self.dark = shot["mode"] in ("night", "black") or shot["place"] in ("dark", "twilight", "deep", "abyss", "seabed", "space", "earth", "cave")
        self.length = max(0.1, shot["frames"] / FPS)
        self.camera = shot["camera"] or ("still" if shot["place"] == "screen" or any(i["type"] == "view" for i in shot["items"]) else "") or ("in", "left", "out", "right")[number % 4]
        self.items = [dict(i) for i in shot["items"]]
        free = [i for i in self.items if i["type"] in ("person", "emoji") and "x" not in i]
        for i, x in zip(free, _spread(len(free))):
            i["x"] = x
        for i in self.items:
            i.setdefault("x", 50)
        order = 0
        for i in self.items:  # things come in one after another
            cue = shot["cues"][min(i.get("from", 0), len(shot["cues"]) - 1)]
            if i.get("from"):
                i["at"] = cue
            else:
                i["at"] = -1.0 if order == 0 else 0.12 * order
                order += 1
            if i["type"] in PANELS:
                i["at"] = max(i["at"], 0.0)
            i["gone"] = shot["cues"][i["until"]] if i.get("until") and i["until"] < len(shot["cues"]) else 1e9

        talk = [i for i in self.items if i["type"] in ("ask", "reply")]
        for i in talk:
            i["rows"] = self._wrap(i["text"], 34)
        high = sum(len(i["rows"]) * 64 + 76 for i in talk)
        self.tight, y = min(1.12, 790 / max(1, high)), 172.0
        for i in talk:
            i["top"] = y
            y += (len(i["rows"]) * 64 + 76) * self.tight

    @staticmethod
    def _wrap(text: str, wide: int) -> list[str]:
        import textwrap

        return [r for part in text.split("|") for r in textwrap.wrap(part, wide) or [""]]

    def frame(self, k: int):
        import cv2
        import numpy as np

        t = k / FPS
        q = t / self.length
        z, cx, cy = 1.0, 960.0, 540.0
        slow = min(1.0, self.length / 9) * 0.075
        if self.camera == "in":
            z = 1.0 + slow * q
        elif self.camera == "out":
            z = 1.0 + slow * (1 - q)
        elif self.camera in ("left", "right"):
            z = 1.055
            cx += (q - 0.5) * 90 * (1 if self.camera == "right" else -1) * min(1, self.length / 9)
        elif self.camera == "punch":
            z = 1.0 + 0.32 * min(1, max(0, (t - 0.15) / 0.25)) ** 0.5
            cy = 540 + 60 * (z - 1) / 0.32
        if "shake" in self.shot["effects"]:
            cx += math.sin(t * 51) * 9
            cy += math.cos(t * 43) * 7
        m = np.array([[z, 0, W2 - cx * z], [0, z, H2 - cy * z]], np.float32)
        f = cv2.warpAffine(self.back, m, (1920, 1080), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        pen = self.fig.Pen(f, z, cx, cy, int(t * 7), self.dark)
        later, front = [], []
        for n, i in enumerate(self.items):
            if t < i["at"] or t >= i["gone"]:
                continue
            size = _pop((t - i["at"]) / 0.34)
            if i["type"] in ("text", "count"):  # words stay readable over weather and darkness
                front.append((i, t, size, n))
                continue
            done = getattr(self, "_" + i["type"])(pen, i, t, size, n)
            if done:
                later.append(done)
        for e in self.shot["effects"]:
            if e != "shake":
                self.scenes.effect(e, f, t, self.n)
        for i, *rest in front:
            getattr(self, "_" + i["type"])(pen, i, *rest)
        for i, n, size, at in later:
            self._bubble(pen, i, t, size, at)
        if self.shot.get("badge"):
            still = self.fig.Pen(f)
            im = self.fig.words(self.shot["badge"], 34, "white", "")
            w = im.shape[1] / 2 + 22
            still.shape(self._box(44 + w, 1032, w, 27, 26), "teal", None)
            still.paste(im, 44 + w, 1034, im.shape[0])
        return f

    @staticmethod
    def _box(x, y, w, h, r):
        """A rounded box around (x, y); w and h are half its size."""
        r, out = min(r, w, h), []
        for cx, cy, a0 in ((x + w - r, y - h + r, -90), (x + w - r, y + h - r, 0), (x - w + r, y + h - r, 90), (x - w + r, y - h + r, 180)):
            out += [(cx + math.cos(math.radians(a0 + a)) * r, cy + math.sin(math.radians(a0 + a)) * r) for a in range(0, 91, 18)]
        return out

    def _typed(self, pen, text, px, left, y, letters, fill="ink"):
        """The first letters of one row, starting at ``left``."""
        if letters <= 0 or not text:
            return
        im = self.fig.words(text, px, fill, "")
        if letters < len(text):
            im = im[:, :max(8, int(im.shape[1] * letters / len(text)))]
        pen.paste(im, left + im.shape[1] / 2, y, im.shape[0])

    def _message(self, pen, i, t, size, mine):
        rows, k = i["rows"], self.tight
        px, line, letters = int(54 * k), 64 * k, (t - i["at"] - 0.15) * max(len(i["text"]) / 3, 30 if mine else 48)
        wide = max(self.fig.words(r or " ", px, "ink", "").shape[1] for r in rows) + 56
        high = len(rows) * line + 34 * k
        x0 = 1840 - wide if mine else 676
        y0 = i["top"]
        pen.shape(self._box(x0 + wide / 2, y0 + high / 2, wide / 2 * min(1, size), high / 2 * min(1, size), 30), (250, 226, 200) if mine else "white", "ink", 6)
        if not mine:
            pen.oval(622, y0 + 34, 32, fill="teal", width=6)
            for ex in (-11, 11):
                pen.oval(622 + ex, y0 + 32, 5, 8, "white", None)
        for r in rows:
            self._typed(pen, r, px, x0 + 28, y0 + 17 * k + line / 2, letters)
            letters, y0 = letters - len(r), y0 + line

    def _ask(self, pen, i, t, size, n):
        self._message(pen, i, t, size, True)

    def _reply(self, pen, i, t, size, n):
        self._message(pen, i, t, size, False)

    def _list(self, pen, i, t, size, numbered):
        head, *rows = i["text"].split("|")
        s = i.get("s", 1.2)
        longest = max([self.fig.words(head, 64, "white", "").shape[1] + 70] + [self.fig.words(r, 56, "ink", "").shape[1] + 150 for r in rows])
        s = min(s, 1270 / longest)
        px, line = int(56 * s), 86 * s
        ims = [self.fig.words(r, px, "ink", "") for r in rows]
        title = self.fig.words(head, int(64 * s), "white", "")
        wide = max([title.shape[1] + 70 * s] + [m.shape[1] + 150 * s for m in ims])
        high = 112 * s + len(rows) * line + 24 * s
        x = i["x"] * 19.2 if i.get("nums") else 1180
        x, y = max(wide / 2 + 50, min(1785 - wide / 2, x)), i.get("y", 46) * 10.8
        q, top = min(1, size), y - high / 2
        pen.shape(self._box(x, y, wide / 2 * q, high / 2 * q, 34), "white", "ink", 8)
        if size < 0.95:
            return
        pen.shape(self._box(x, top + 52 * s, wide / 2 - 14, 42 * s, 26), i.get("c", "teal"), None)
        pen.paste(title, x, top + 54 * s, title.shape[0])
        # evenly through what is left of the scene, so the eye follows the voice
        step = min(1.6, max(0.25, (self.length - i["at"] - 1.2) / max(1, len(rows))))
        for j, im in enumerate(ims):
            k = _pop((t - i["at"] - 0.35 - j * step) / 0.3)
            yy = top + 112 * s + line * (j + 0.5)
            if k > 0.05:
                pen.oval(x - wide / 2 + 62 * s, yy, 27 * s * k, fill=i.get("c", "teal"), width=5)
                if numbered:
                    m = self.fig.words(str(j + 1), int(40 * s), "white", "")
                    pen.paste(m, x - wide / 2 + 62 * s, yy, m.shape[0] * k)
                pen.paste(im, x - wide / 2 + 112 * s + im.shape[1] / 2, yy, im.shape[0] * k)

    def _card(self, pen, i, t, size, n):
        self._list(pen, i, t, size, False)

    def _steps(self, pen, i, t, size, n):
        self._list(pen, i, t, size, True)

    def _table(self, pen, i, t, size, n):
        rows, s = [r.split(",") for r in i["text"].split("|")], i.get("s", 1.2)
        px, line, cols = int(48 * s), 84 * s, max(len(r) for r in rows)
        across = sum(max(self.fig.words(r[c].strip() or " ", 48, "ink", "").shape[1] for r in rows if c < len(r)) + 56 for c in range(cols))
        s = min(s, 1240 / across)
        px, line = int(48 * s), 84 * s
        ims = [[self.fig.words(c.strip() or " ", px, "white" if j == 0 else "ink", "") for c in r] for j, r in enumerate(rows)]
        wides = [max(r[c].shape[1] for r in ims if c < len(r)) + 56 * s for c in range(cols)]
        wide, high = sum(wides), line * len(rows)
        x = i["x"] * 19.2 if i.get("nums") else 1180
        left, top = max(50, min(1785 - wide, x - wide / 2)), i.get("y", 46) * 10.8 - high / 2
        for j, r in enumerate(ims):
            if t - i["at"] < j * 0.18:
                break
            at = left
            for c, im in enumerate(r):
                pen.shape([(at, top + j * line), (at + wides[c], top + j * line), (at + wides[c], top + (j + 1) * line), (at, top + (j + 1) * line)], i.get("c", "green") if j == 0 else "white", "ink", 5)
                pen.paste(im, at + wides[c] / 2, top + (j + 0.5) * line, im.shape[0])
                at += wides[c]

    def _view(self, pen, i, t, size, n):
        """A screenshot in a frame: first all of it, then closer to ``zoom``, then a ring around ``ring``."""
        import cv2
        import numpy as np

        if "image" not in i:
            i["image"] = cv2.imread(str(SHOTS / f"{i['text']}.webp"), cv2.IMREAD_COLOR)
        im = i["image"]
        h, w = im.shape[:2]
        wide = 1500 * i.get("s", 1.0)
        high = wide * h / w
        x, y = (i["x"] * 19.2 if i.get("nums") else 1135), i.get("y", 47) * 10.8
        box, k = (0.0, 0.0, float(w), float(h)), 0.0
        if "zoom" in i:
            a = min(1.0, max(0.0, (t - i["at"] - 0.9) / 0.8))
            k = a * a * (3 - 2 * a)
            zx, zy, zw, zh = (v * m / 100 for v, m in zip(i["zoom"], (w, h, w, h)))
            zw = max(zw, zh * w / h, w * 0.28)
            zh = zw * h / w
            zx = min(max(0, zx + i["zoom"][2] * w / 200 - zw / 2), w - zw)
            zy = min(max(0, zy + i["zoom"][3] * h / 200 - zh / 2), h - zh)
            box = tuple(p + (q - p) * k for p, q in zip(box, (zx, zy, zw, zh)))
        across, down = int(wide * max(0.05, min(1, size))), int(high * max(0.05, min(1, size)))
        f = across / box[2]
        part = cv2.warpAffine(im, np.array([[f, 0, -box[0] * f], [0, f, -box[1] * f]]), (across, down), flags=cv2.INTER_AREA if f < 0.8 else cv2.INTER_CUBIC)
        pen.shape(self._box(x, y, across / 2 + 12, down / 2 + 12, 20), "white", "ink", 7)
        pen.paste(cv2.cvtColor(part, cv2.COLOR_BGR2BGRA), x, y, down)
        late = t - i["at"] - (1.8 if "zoom" in i else 0.9)
        if "ring" in i and late > 0:
            rx, ry, rw, rh = (v * m / 100 for v, m in zip(i["ring"], (w, h, w, h)))
            grow = 1 + 0.5 * max(0.0, 1 - late / 0.3)
            cx, cy = x - across / 2 + (rx + rw / 2 - box[0]) * f, y - down / 2 + (ry + rh / 2 - box[1]) * f
            edges = [max(x - across / 2 + 6, cx - (rw * f / 2 + 10) * grow), max(y - down / 2 + 6, cy - (rh * f / 2 + 10) * grow),
                     min(x + across / 2 - 6, cx + (rw * f / 2 + 10) * grow), min(y + down / 2 - 6, cy + (rh * f / 2 + 10) * grow)]
            pts = self._box((edges[0] + edges[2]) / 2, (edges[1] + edges[3]) / 2, max(8, (edges[2] - edges[0]) / 2), max(8, (edges[3] - edges[1]) / 2), 18)
            at = np.array([pen.at(*q) for q in pts], np.int32)
            for color, thick in (((255, 255, 255), 15), ((60, 50, 235), 8)):
                cv2.polylines(pen.f, [at], True, color, thick, cv2.LINE_AA)

    def _where(self, i, t):
        x = i["x"]
        if "to" in i:
            k = min(1.0, max(0.0, (t - max(0, i["at"])) / max(0.5, self.length - max(0, i["at"]) - 0.4)))
            x += (i["to"] - x) * k
        return x * 19.2

    def _person(self, pen, i, t, size, n):
        x, many = self._where(i, t), int(i.get("many", 1))
        base = self.ground + (i["y"] * 10.8 - self.ground if "y" in i else 0)
        left = i["look"] == "L" if "look" in i else i["to"] < i["x"] if "to" in i else i["x"] > 55
        scale = i.get("s", 1.0) * 1.36 * size
        if scale <= 0.03:
            return None
        talk = bool(i.get("say")) and any(a <= t <= e for a, e in zip(self.shot["cues"], self.shot["ends"]))
        top = None
        for k in range(many):
            row = k % 2
            dx = (k - (many - 1) / 2) * 140 * i.get("s", 1.0) if many > 1 else 0
            shirt = i.get("c", "")
            if many > 1 and not shirt and i["who"] in ("man", "woman", "kid", "peasant", "viet"):
                shirt = ("blue", "red", "green", "yellow", "purple", "teal", "orange", "brown")[(k * 3 + n) % 8]
            top = self.fig.person(pen, x + dx, base - row * 26, t, i["who"], i.get("pose", "stand"), i.get("face", ""), left, scale * (1 - row * 0.05), i.get("hold", ""),
                                  talk, shirt, i.get("hat", ""), seed=k * 3 + n, shadow="y" not in i)
        return (i, n, size, top) if i.get("say") else None

    def _bubble(self, pen, i, t, size, at):
        text, s = i["say"], i.get("s", 1.0)
        big = not any(c.isalnum() or c in "?!.…" for c in text) and self.fig.sprite(text) is not None
        im = None if big else self.fig.words(text, 58, "ink", "")
        w, h = (190, 170) if big else (im.shape[1] + 70, im.shape[0] + 44)
        x = at[0] + (w * 0.42 if at[0] < 960 else -w * 0.42)
        x = max(w / 2 + 70, min(1850 - w / 2, x))
        y = max(h / 2 + 50, at[1] - h / 2 - 50)
        k = size
        tail = [(x + (-30 if at[0] < x else 30) * k - 24, y + h / 2 * k - 8), (x + (-30 if at[0] < x else 30) * k + 24, y + h / 2 * k - 8), (at[0] + (24 if at[0] < x else -24), at[1] - 6)]
        pts, r = [], min(60, h / 2)
        for cx, cy, a0 in ((x + w / 2 - r, y - h / 2 + r, -90), (x + w / 2 - r, y + h / 2 - r, 0), (x - w / 2 + r, y + h / 2 - r, 90), (x - w / 2 + r, y - h / 2 + r, 180)):
            for a in range(0, 91, 18):
                q = math.radians(a0 + a)
                pts.append((x + (cx + math.cos(q) * r - x) * k, y + (cy + math.sin(q) * r - y) * k))
        pen.shape(tail, "white", "ink", 7)
        pen.shape(pts, "white", "ink", 7)
        pen.shape([(tail[0][0] + 6, tail[0][1] - 6), (tail[1][0] - 6, tail[1][1] - 6), (tail[1][0] - 9, tail[1][1] + 7), (tail[0][0] + 9, tail[0][1] + 7)], "white", None)
        if big:
            pen.paste(self.fig.sprite(text), x, y, 125 * k)
        else:
            pen.paste(im, x, y, im.shape[0] * k)

    def _motion(self, i, t):
        dy = turn = 0.0
        dx, grow, move, a = 0.0, 1.0, i.get("move", ""), max(0.0, t - max(0, i["at"]))
        if move == "bob":
            dy = -abs(math.sin(t * 5)) * 26
            turn = math.sin(t * 5) * 5
        elif move == "float":
            dy, turn = math.sin(t * 1.7) * 20, math.sin(t * 1.2) * 5
        elif move == "spin":
            turn = t * 130
        elif move == "shake":
            dx, turn = math.sin(t * 40) * 6, math.sin(t * 33) * 5
        elif move == "rise":
            dy = -420 * (1 - math.exp(-a / 5))
        elif move == "drop":
            dy = -max(0.0, 1 - a / 0.45) ** 2 * 900
        elif move == "grow":
            grow = 0.6 + 0.7 * min(1, a / max(1, self.length - max(0, i["at"])))
        elif move == "beat":
            grow = 1 + 0.12 * max(0, math.sin(t * 7)) ** 3
        return dx, dy, turn + i.get("r", 0), grow

    def _emoji(self, pen, i, t, size, n):
        im, high = self.fig.sprite(i["text"]), 290 * i.get("s", 1.0)
        dx, dy, turn, grow = self._motion(i, t)
        if i.get("move") == "drop":
            size = 1.0
        x, many = self._where(i, t) + dx, int(i.get("many", 1))
        y = i["y"] * 10.8 if "y" in i else self.ground - high * 0.46
        if "toy" in i:
            y += (i["toy"] * 10.8 - y) * min(1, t / max(0.5, self.length - 0.3))
        flip = i.get("look") == "R" if "look" in i else i.get("to", 0) > i["x"] and "to" in i
        walk = "to" in i and not i.get("move") and "y" not in i
        for k in range(many):
            off, up = (0, 0) if many == 1 else ((k - (many - 1) / 2) * high * 0.72, (k % 2) * -high * 0.22)
            hop = -abs(math.sin(t * 9 + k)) * 14 if walk else 0
            if "y" not in i and not i.get("move") in ("float", "rise", "drop"):
                self.fig._shade(pen, x + off, self.ground + up + 4, high * 0.42, high * 0.07)
            pen.paste(im, x + off, y + dy + up + hop + (math.sin(t * 2 + k * 2) * 6 if many > 1 else 0), high * size * grow, turn + (math.sin(t * 9 + k) * 4 if walk else 0), flip)

    def _text(self, pen, i, t, size, n):
        dx, dy, turn, grow = self._motion(i, t)
        px = int(118 * i.get("s", 1.0))
        dark = self.shot["place"] in ("dark", "deep", "abyss", "seabed", "space", "twilight")
        fill = i.get("c", "white" if dark else "ink")
        im = self.fig.words(i["text"], px, fill, "ink" if fill in ("white", "yellow", "gold", "cream", "sky", "pink", "cold", "orange") else "white")
        if i.get("move") == "drop":
            size = 1.0
        wide = im.shape[1]
        k = min(1.0, 1780 / wide)
        x = min(max(self._where(i, t), wide * k / 2 + 70), 1850 - wide * k / 2)
        pen.paste(im, x + dx, i.get("y", 17) * 10.8 + dy, im.shape[0] * size * grow * k, turn)

    def _count(self, pen, i, t, size, n):
        """count 0 5000 "km": a number that runs up; two more numbers are where it stands: count 0 5000 50 18 "km"."""
        nums = i["nums"]
        a, b = nums[:2] if len(nums) > 1 else (0, nums[0])
        place = {"x": nums[2] if len(nums) > 2 else 50, **({"y": nums[3]} if len(nums) > 3 else {})}
        k = 1 - (1 - min(1, max(0, t - max(0, i["at"])) / 1.6)) ** 3
        value = f"{round(a + (b - a) * k):,}".replace(",", ".")
        self._text(pen, {**i, **place, "text": (value + " " + i.get("text", "")).strip()}, t, size, n)

    def _bars(self, pen, i, t, size, n):
        """bars "A=30,B=60": columns that grow."""
        rows = [r.rsplit("=", 1) for r in i["text"].split(",")]
        most, wide = max(float(v) for _, v in rows), 1200 / len(rows)
        k = 1 - (1 - min(1, max(0, t - max(0, i["at"])) / 1.2)) ** 3
        for j, (name, v) in enumerate(rows):
            x, high = 960 - 600 + wide * (j + 0.5), 470 * float(v) / most * k
            pen.shape([(x - wide * 0.27, 850), (x - wide * 0.27, 850 - high), (x + wide * 0.27, 850 - high), (x + wide * 0.27, 850)], ("blue", "red", "yellow", "green", "purple")[j % 5], "ink", 8)
            im = self.fig.words(name.strip(), 62)
            pen.paste(im, x, 910, im.shape[0])
            im = self.fig.words(v.strip(), 72)
            pen.paste(im, x, 800 - high, im.shape[0] * k)
        pen.line([(330, 850), (1590, 850)], 9)

    def _arrow(self, pen, i, t, size, n):
        x0, y0, x1, y1 = (v * m for v, m in zip(i["nums"], (19.2, 10.8, 19.2, 10.8)))
        k = min(1, max(0.0, t - max(0, i["at"])) / 0.6)
        x1, y1 = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        a = math.atan2(y1 - y0, x1 - x0) if (x1, y1) != (x0, y0) else 0
        c = i.get("c", "red")
        head = [(x1 + math.cos(a) * 26, y1 + math.sin(a) * 26), (x1 - math.cos(a - 0.6) * 58, y1 - math.sin(a - 0.6) * 58), (x1 - math.cos(a + 0.6) * 58, y1 - math.sin(a + 0.6) * 58)]
        pen.line([(x0, y0), (x1, y1)], 32)
        pen.shape(head, c, "ink", 10)
        pen.line([(x0, y0), (x1 - math.cos(a) * 20, y1 - math.sin(a) * 20)], 18, c)

    def _line(self, pen, i, t, size, n):
        x0, y0, x1, y1 = (v * m for v, m in zip(i["nums"], (19.2, 10.8, 19.2, 10.8)))
        k = min(1, max(0.0, t - max(0, i["at"])) / 0.6)
        pen.line([(x0, y0), (x0 + (x1 - x0) * k, y0 + (y1 - y0) * k)], 12 * i.get("s", 1.0), i.get("c", "ink"))

    def _circle(self, pen, i, t, size, n):
        pen.oval(i["x"] * 19.2, i.get("y", 50) * 10.8, 150 * i.get("s", 1.0) * size, fill=None, edge=i.get("c", "red"), width=14)


W2, H2 = 960, 540


def draw(plan_file: Path, out: Path, first: int, last: int) -> None:
    """Shots first..last of a plan as one silent piece of film. Runs in its own process."""
    import cv2

    cv2.setNumThreads(1)
    shots = json.loads(plan_file.read_text(encoding="utf-8"))["shots"]
    part = out.with_suffix(".part.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1920x1080", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "23", "-pix_fmt", "yuv420p", "-g", str(FPS * 4), "-threads", "2", "-video_track_timescale", "12288", str(part)], stdin=subprocess.PIPE)
    for n in range(first, last):
        scene = Scene(shots[n], n)
        for k in range(shots[n]["frames"]):
            ff.stdin.write(scene.frame(k).tobytes())
        print(n, flush=True)
    ff.stdin.close()
    if ff.wait():
        raise SystemExit("ffmpeg")
    part.replace(out)


def _pieces(shots: list[dict], workers: int) -> list[tuple[int, int]]:
    total, each = sum(s["frames"] for s in shots), 0
    size, out, first = total / (workers * 3), [], 0
    for n, s in enumerate(shots):
        each += s["frames"]
        if each >= size or n == len(shots) - 1:
            out.append((first, n + 1))
            first, each = n + 1, 0
    return out


def render(shots: list[dict], total: float, folder: Path, out: Path, log: Callable[[str], None]) -> None:
    from . import music

    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"shots": shots}, ensure_ascii=False)
    tag = f"{zlib.crc32(text.encode()):08x}"  # pieces of an older plan are not reused
    plan_file = folder / f"plan-{tag}.json"
    plan_file.write_text(text, encoding="utf-8")
    workers = max(1, min(6, (os.cpu_count() or 2)))
    waiting, running, done = _pieces(shots, workers), [], 0
    names = [folder / f"{tag}-{a:04d}.mp4" for a, _ in waiting]
    count = len(waiting)
    try:
        while waiting or running:
            while waiting and len(running) < workers:
                a, b = waiting.pop(0)
                name = folder / f"{tag}-{a:04d}.mp4"
                if name.exists():
                    done += 1
                    continue
                err = open(folder / f"{tag}-{a:04d}.log", "w+", encoding="utf-8")
                running.append((subprocess.Popen([sys.executable, "-m", "vietdub.stick.film", str(plan_file), str(name), str(a), str(b)], stdout=subprocess.DEVNULL, stderr=err), err))
            if running:
                proc, err = running.pop(0)
                if proc.wait():
                    err.seek(0)
                    raise VietdubError("Không vẽ được hình: " + err.read().strip()[-400:])
                err.close()
                done += 1
                log(f"Vẽ hình {done}/{count}")
    finally:
        for proc, err in running:
            proc.kill()
            proc.wait()
            err.close()
    log("Ghép hình và nhạc")
    tune = folder / "music.wav"
    music.write(tune, shots, total)
    (folder / "pieces.txt").write_text("".join(f"file '{n.name}'\n" for n in names), encoding="utf-8")
    part = out.with_suffix(".part.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    media._run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "pieces.txt", "-i", "music.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-shortest", "-movflags", "+faststart", str(part.resolve())], cwd=folder)
    part.replace(out)
    for n in (*names, tune, *folder.glob("*.log")):
        n.unlink(missing_ok=True)


def build(key: str, out_dir: Path, film: Path, synth: SynthFn, log: Callable[[str], None] = print) -> dict:
    """Write ``film`` and the narration in ``out_dir/work``, like create.make: the ordinary pipeline does the rest."""
    try:
        import cv2  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        raise VietdubError("Thiếu công cụ vẽ hình. Chạy: pip install -e '.[stick]' rồi thử lại.") from None
    story, work = load(key), out_dir / "work"
    (work / "clips").mkdir(parents=True, exist_ok=True)
    log("Đọc lời dẫn")
    lines, spans = create.lay_out(story.script(), synth, work / "clips", 0.5)
    total = round(spans[-1][1] * FPS) / FPS
    render(plan(story, lines, total), total, work / "create", film, log)
    (work / "language.txt").write_text("vi", encoding="utf-8")
    (work / "segments.json").write_text(json.dumps([s.to_dict() for s in lines], ensure_ascii=False, indent=2), encoding="utf-8")
    credits = [f"Tham khảo: {s.replace(' | ', ' ')}" for s in story.sources] + ["Hình minh hoạ: Twemoji (CC BY 4.0) https://github.com/jdecked/twemoji"]
    return {"title": story.title, "credits": "\n".join(credits), "source": (story.sources[0].split("|")[-1].strip() if story.sources else "vietdub")}


if __name__ == "__main__":
    draw(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
