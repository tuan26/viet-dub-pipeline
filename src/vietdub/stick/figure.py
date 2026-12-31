"""Drawing: a pen with a camera, stick figures, emoji art, words. Everything is redrawn on each
frame, so lines stay sharp and shake a little like hand-drawn animation."""
from __future__ import annotations

import math
import random
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
ASSETS = Path(__file__).parent / "assets"
COLORS = {k: tuple(int(v[i:i + 2], 16) for i in (4, 2, 0)) for k, v in {  # stored as BGR
    "ink": "22222a", "white": "ffffff", "red": "e5484d", "blue": "3e7bfa", "green": "3fa66b", "yellow": "ffc53d", "orange": "f5803e", "purple": "8e5bd0",
    "pink": "f28bb5", "brown": "9a6a42", "tan": "d9b58a", "grey": "9aa1ab", "dark": "3a3f4b", "navy": "2b3f73", "teal": "2c9c9c", "khaki": "a99a62",
    "gold": "e8b023", "sky": "9ad4f5", "cream": "fff4dd", "black": "26262c", "sick": "c5dba0", "cold": "cfe6fa", "hot": "ffc9bd", "bone": "f3ead6"}.items()}


_RIM = (196, 182, 170)  # around black limbs on a dark picture


def color(name: str):
    return COLORS[name]


@lru_cache(maxsize=64)
def _font(size: int):
    return ImageFont.truetype(str(ASSETS / "Baloo2-Bold.ttf"), size)


@lru_cache(maxsize=400)
def words(text: str, size: int, fill: str = "ink", edge: str = "white") -> np.ndarray:
    """Text as a BGRA picture with an outline; ``|`` starts a new line."""
    rows, font, pad = text.split("|"), _font(size), max(4, size // 7)
    if not edge:
        pad = 2
    wide = max(font.getlength(r) for r in rows)
    step = int(size * 1.12)
    im = Image.new("RGBA", (int(wide) + pad * 4, step * len(rows) + pad * 4 + size // 4), (*COLORS[edge or "white"][::-1], 0))
    d = ImageDraw.Draw(im)
    for i, r in enumerate(rows):
        x = (im.width - font.getlength(r)) / 2
        d.text((x, pad + i * step - size * 0.12), r, font=font, fill=(*COLORS[fill][::-1], 255), stroke_width=pad if edge else 0,
               stroke_fill=(*COLORS[edge][::-1], 255) if edge else None)
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGBA2BGRA)


def emoji_name(text: str) -> str:
    if text.startswith("%"):
        return text[1:]  # our own drawings
    points = [f"{ord(c):x}" for c in text]
    return "-".join(points if "200d" in points else [p for p in points if p != "fe0f"])


@lru_cache(maxsize=300)
def sprite(text: str) -> np.ndarray:
    return cv2.imread(str(ASSETS / "emoji" / f"{emoji_name(text)}.png"), cv2.IMREAD_UNCHANGED)


class Pen:
    def __init__(self, frame: np.ndarray, zoom: float = 1.0, cx: float = W / 2, cy: float = H / 2, tick: int = 0, dark=False):
        self.f, self.z, self.cx, self.cy, self.tick, self.dark = frame, zoom, cx, cy, tick, dark

    def at(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.cx) * self.z + W / 2, (y - self.cy) * self.z + H / 2

    def _pts(self, pts, wobble: float = 0.0):
        out = []
        for i, (x, y) in enumerate(pts):
            if wobble:
                r = random.Random(self.tick * 131 + i * 7 + int(x) // 60)
                x, y = x + r.uniform(-wobble, wobble), y + r.uniform(-wobble, wobble)
            x, y = self.at(x, y)
            out.append((round(max(-4000, min(6000, x)) * 16), round(max(-4000, min(6000, y)) * 16)))
        return np.array(out, np.int32).reshape(-1, 1, 2)

    def line(self, pts, width: float, c="ink", closed=False, wobble=0.0):
        cv2.polylines(self.f, [self._pts(pts, wobble)], closed, color(c) if isinstance(c, str) else c, max(1, round(width * self.z)), cv2.LINE_AA, 4)

    def shape(self, pts, fill="white", edge="ink", width: float = 7, wobble=0.0):
        p = self._pts(pts, wobble)
        if fill:
            cv2.fillPoly(self.f, [p], color(fill) if isinstance(fill, str) else fill, cv2.LINE_AA, 4)
        if edge:
            cv2.polylines(self.f, [p], True, color(edge) if isinstance(edge, str) else edge, max(1, round(width * self.z)), cv2.LINE_AA, 4)

    def oval(self, x, y, rx, ry=None, fill="white", edge="ink", width: float = 7, turn=0.0, start=0, end=360):
        X, Y = self.at(x, y)
        if not (-3000 < X < 5000 and -3000 < Y < 4000):
            return
        c, axes = (round(X * 16), round(Y * 16)), (max(1, round(rx * self.z * 16)), max(1, round((ry or rx) * self.z * 16)))
        if fill:
            cv2.ellipse(self.f, c, axes, turn, start, end, color(fill) if isinstance(fill, str) else fill, -1, cv2.LINE_AA, 4)
        if edge:
            cv2.ellipse(self.f, c, axes, turn, start, end, color(edge) if isinstance(edge, str) else edge, max(1, round(width * self.z)), cv2.LINE_AA, 4)

    def paste(self, im: np.ndarray, x: float, y: float, height: float, turn: float = 0.0, flip=False, alpha: float = 1.0, stretch: float = 1.0):
        """A BGRA picture with its centre at (x, y)."""
        h, w = im.shape[:2]
        k = height * self.z / h
        if k <= 0.004 or alpha <= 0:
            return
        X, Y = self.at(x, y)
        a = math.radians(turn)
        kx = k * stretch * (-1 if flip else 1)
        co, si = math.cos(a), math.sin(a)
        hw, hh = abs(w * kx * co) / 2 + abs(h * k * si) / 2 + 2, abs(w * kx * si) / 2 + abs(h * k * co) / 2 + 2
        x0, y0, x1, y1 = max(0, int(X - hw)), max(0, int(Y - hh)), min(W, int(X + hw) + 1), min(H, int(Y + hh) + 1)
        if x0 >= x1 or y0 >= y1:
            return
        m = np.array([[kx * co, -k * si, X - x0 - kx * co * w / 2 + k * si * h / 2], [kx * si, k * co, Y - y0 - kx * si * w / 2 - k * co * h / 2]])
        part = cv2.warpAffine(im, m, (x1 - x0, y1 - y0), flags=cv2.INTER_AREA if k < 0.5 else cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
        al = part[:, :, 3:].astype(np.float32) * (alpha / 255)
        roi = self.f[y0:y1, x0:x1]
        roi[:] = (roi * (1 - al) + part[:, :, :3] * al).astype(np.uint8)


# --- people: name -> shirt, hat, hair, and extras
PEOPLE = {
    "man": dict(c="blue"), "woman": dict(c="red", hair="long"), "kid": dict(c="yellow", size=0.72, hair="tuft"), "girl": dict(c="pink", size=0.72, hair="tails"),
    "you": dict(c="orange", hair="tuft"), "peasant": dict(c="brown", hat="straw"), "king": dict(c="purple", hat="crown", beard=1, robe=1), "queen": dict(c="purple", hat="crown", hair="long", robe=1),
    "monk": dict(c="brown", hat="hood", robe=1), "plague": dict(c="dark", hat="beak", robe=1), "death": dict(c="black", hat="death", robe=1), "merchant": dict(c="green", hat="beret", beard=1),
    "scientist": dict(c="white", hair="wild", glasses=1), "doctor": dict(c="white", glasses=1, hat="mirror"), "nurse": dict(c="white", hat="nurse", hair="long"), "student": dict(c="teal", hair="tuft"),
    "roman": dict(c="red", hat="plume"), "gladiator": dict(c="tan", hat="visor"), "emperor": dict(c="white", hat="laurel", robe=1), "senator": dict(c="white", robe=1),
    "caveman": dict(c="brown", hair="wild", beard=1, fur=1), "cavewoman": dict(c="tan", hair="long", fur=1), "elder": dict(c="tan", hair="bald", beard=2, fur=1),
    "hunter": dict(c="brown", hat="furhood", fur=1), "soldier": dict(c="khaki", hat="slouch"), "officer": dict(c="khaki", hat="cap", mustache=1), "farmer": dict(c="green", hat="straw"),
    "sailor": dict(c="navy", hat="beanie"), "captain": dict(c="navy", hat="cap", beard=1), "diver": dict(c="orange", hat="dive"), "astronaut": dict(c="white", hat="dive"),
    "conman": dict(c="black", hat="top", mustache=1), "rich": dict(c="dark", hat="bowler", mustache=1), "gangster": dict(c="dark", hat="fedora"), "police": dict(c="navy", hat="police"),
    "judge": dict(c="black", hair="wig", robe=1), "viet": dict(c="brown", hat="nonla"), "general": dict(c="red", hat="vhelm", beard=1), "ngo": dict(c="gold", hat="vhelm"),
    "mongol": dict(c="navy", hat="furcap", mustache=1), "han": dict(c="green", hat="hanhelm"), "oldman": dict(c="brown", hair="bald", beard=2), "granny": dict(c="purple", hair="bun"), "reporter": dict(c="grey", hat="fedora", glasses=1),
    "bot": dict(c="teal", bot=1),  # Miu, the robot who teaches the AI lessons
}


def _swing(t, speed, size):
    return math.sin(t * speed) * size


def _pose(name: str, t: float) -> dict:
    """Angles in degrees from straight down, positive to the front: (upper, lower) of each limb."""
    b = _swing(t, 2.2, 1.0)
    p = dict(arms=[(14 + b * 2, 22 + b * 2), (-16 - b * 2, -8)], legs=[(7, 3), (-7, -7)], lean=0.0, drop=0.0, turn=0.0, lift=0.0, stool=False)
    s = math.sin(t * 7)
    if name == "walk":
        p.update(legs=[(26 * s, 26 * s - 22 * max(0, math.cos(t * 7))), (-26 * s, -26 * s - 22 * max(0, -math.cos(t * 7)))], arms=[(-28 * s, -28 * s + 18), (28 * s, 28 * s + 18)], lean=4, lift=abs(s) * 6)
    elif name == "run":
        s, c = math.sin(t * 12), math.cos(t * 12)
        p.update(legs=[(48 * s + 8, 48 * s - 50 * max(0, c)), (-48 * s + 8, -48 * s - 50 * max(0, -c))], arms=[(-50 * s, -50 * s + 80), (50 * s, 50 * s + 80)], lean=16, lift=abs(s) * 16)
    elif name == "sit":
        p.update(legs=[(88, 4), (80, -4)], arms=[(30, 62), (22, 58)], stool=True)
    elif name == "write":
        p.update(legs=[(88, 4), (80, -4)], arms=[(38, 80 + _swing(t, 11, 7)), (30, 74)], lean=8, stool=True)
    elif name == "kneel":
        p.update(legs=[(82, 0), (4, -88)], arms=[(28, 50), (18, 45)], lean=8)
    elif name in ("lie", "sleep", "deadpose"):
        p.update(turn=-90, arms=[(10, 6), (-8, -4)], legs=[(4, 2), (-4, -2)])
    elif name == "up":
        p.update(arms=[(158 + _swing(t, 9, 9), 172), (-158 - _swing(t, 9, 9), -172)], lift=abs(math.sin(t * 6)) * 22)
    elif name == "point":
        p.update(arms=[(92 + b * 3, 92 + b * 3), (-16, -8)])
    elif name == "pointup":
        p.update(arms=[(140, 165 + b * 3), (-16, -8)])
    elif name == "shrug":
        k = abs(b) * 6
        p.update(arms=[(42, 128 + k), (-42, -128 - k)])
    elif name == "think":
        p.update(arms=[(38, 152), (20, 88)], lean=3)
    elif name == "hold":
        p.update(arms=[(48 + b * 2, 92 + b * 2), (-16, -8)])
    elif name == "carry":
        p.update(arms=[(62, 96), (52, 92)], lean=-6)
    elif name == "lift":
        p.update(arms=[(165, 178), (-165, -178)], legs=[(14, 0), (-14, 0)])
    elif name == "fight":
        k = math.sin(t * 8)
        p.update(arms=[(80 + 22 * k, 100 + 22 * k), (-30, 55)], legs=[(34, 6), (-30, -34)], lean=10 + 5 * k)
    elif name == "guard":
        p.update(arms=[(62, 110), (40, 118)], legs=[(26, 2), (-26, -28)], lean=-4)
    elif name == "dig":
        k = math.sin(t * 5)
        p.update(arms=[(52 + 26 * k, 64 + 26 * k), (38 + 26 * k, 54 + 26 * k)], lean=22 + 8 * k, legs=[(18, 0), (-18, -20)])
    elif name == "fall":
        p.update(arms=[(140 + _swing(t, 17, 30), 150), (-140 - _swing(t, 15, 30), -150)], legs=[(40 + _swing(t, 13, 20), 10), (-40, -60 + _swing(t, 14, 20))], turn=t * 70)
    elif name == "cower":
        p.update(legs=[(88, -40), (74, -52)], arms=[(120, 205), (110, 195)], lean=24, shake=2.5)
    elif name == "row":
        k = math.sin(t * 3)
        p.update(legs=[(88, 30), (82, 26)], arms=[(66 - 24 * k, 86 + 14 * k), (58 - 24 * k, 80 + 14 * k)], lean=-10 + 18 * k, drop=0.2)
    elif name == "swim":
        k = math.sin(t * 4)
        p.update(turn=62, arms=[(150 + 26 * k, 160 + 30 * k), (120 - 30 * k, 130 - 30 * k)], legs=[(16 * math.sin(t * 8), 10 * math.sin(t * 8) - 8), (-16 * math.sin(t * 8), -10 * math.sin(t * 8) - 8)])
    elif name == "pray":
        p.update(legs=[(20, -86), (4, -90)], arms=[(48, 138), (42, 134)], lean=6)
    elif name == "bow":
        p.update(lean=48, arms=[(30, 30), (20, 20)])
    elif name == "shiver":
        p.update(arms=[(40, 120), (30, 112)], lean=6, shake=5)
    elif name == "pull":
        k = math.sin(t * 4)
        p.update(arms=[(78, 86), (72, 82)], lean=-20 - 5 * k, legs=[(30, 12), (4, -12)])
    elif name == "push":
        k = math.sin(t * 4)
        p.update(arms=[(80, 88), (74, 84)], lean=24 + 4 * k, legs=[(14, -4), (-34, -40)])
    elif name == "crawl":
        k = math.sin(t * 5)
        p.update(turn=78, arms=[(80 + 22 * k, 84), (80 - 22 * k, 84)], legs=[(60 + 18 * k, -10), (60 - 18 * k, -10)], drop=0.0, crawl=True)
    elif name == "dance":
        k = math.sin(t * 7)
        p.update(arms=[(100 + 50 * k, 150 + 30 * k), (-100 + 50 * k, -150 + 30 * k)], legs=[(18 + 12 * k, 0), (-18 + 12 * k, 0)], lean=8 * k, lift=abs(k) * 18)
    elif name == "armsout":
        p.update(arms=[(90 + b * 3, 92), (-90 - b * 3, -92)])
    elif name == "phone":
        p.update(arms=[(36, 162), (-16, -8)])
    elif name == "lean":
        p.update(lean=-10, arms=[(40, 118), (34, 110)])
    return p


POSES = ("stand walk run sit write kneel lie sleep deadpose up point pointup shrug think hold carry lift fight guard dig fall cower row swim pray bow shiver "
         "pull push crawl dance armsout phone lean").split()
FACES = "neutral happy sad scared angry shock smug dead sleepy think sick cold love hot laugh cry crazy".split()
_FACE_OF = {"sleep": "sleepy", "deadpose": "dead", "up": "happy", "cower": "scared", "shiver": "cold", "fall": "shock", "fight": "angry", "think": "think", "dance": "happy"}


def person(pen: Pen, x: float, ground: float, t: float, who: str = "man", pose: str = "stand", face: str = "", left=False, scale: float = 1.0,
           hold: str = "", talk=False, shirt: str = "", hat: str = "", seed: int = 0, shadow=True) -> tuple[float, float]:
    """Draws one figure standing at ``x``; returns the top of its head for a speech bubble."""
    o = PEOPLE[who]
    u = 60 * scale * o.get("size", 1.0)
    t = t + seed * 0.37
    p, d = _pose(pose, t), -1 if left else 1
    face = face or _FACE_OF.get(pose, "neutral")
    if s := p.get("shake"):
        x += math.sin(t * 38) * s * scale
    LEG, ARM, BODY = 1.35 * u, 1.05 * u, 1.75 * u
    a0 = math.radians(p["turn"] * d)

    def tip(at, deg, length):  # from ``at`` along an angle measured from straight down
        a = math.radians(deg * d)
        return at[0] + math.sin(a) * length, at[1] + math.cos(a) * length

    # the figure is built upright around its hip, then turned as a whole
    feet_y = max(math.cos(math.radians(a)) * LEG + math.cos(math.radians(b)) * LEG for a, b in p["legs"])
    hip = (0.0, 0.0)
    lean = math.radians(p["lean"] * d)
    neck = (math.sin(lean) * BODY, -math.cos(lean) * BODY)
    head = (neck[0] + math.sin(lean) * 1.0 * u + 0.05 * u * d, neck[1] - math.cos(lean) * 1.0 * u)
    if p.get("crawl"):
        hy = ground - 1.55 * u
    elif p["turn"] and pose in ("lie", "sleep", "deadpose"):
        hy = ground - 0.5 * u
    elif pose in ("fall", "swim"):
        hy = ground - 3 * u
    else:
        hy = ground - max(feet_y, 0.5 * u) - 0.1 * u - p["lift"] * scale
    hy += math.sin(t * 2.2) * 1.5 * scale

    def g(pt):
        c, s = math.cos(a0), math.sin(a0)
        return x + pt[0] * c - pt[1] * s, hy + pt[0] * s + pt[1] * c

    wob, edge = 1.6 * scale, max(4.5, 0.115 * u)
    limb = 0.2 * u
    if shadow and pose not in ("fall", "swim"):
        wide = 2.6 * u if pose in ("lie", "sleep", "deadpose") else 1.3 * u
        _shade(pen, x, ground + 0.02 * u, wide, 0.2 * u)
    if p["stool"]:
        pen.shape([(x - 0.75 * u, hy + 0.12 * u), (x + 0.75 * u, hy + 0.12 * u), (x + 0.75 * u, ground), (x - 0.75 * u, ground)], "brown", width=edge)
    shoulders = (neck[0] * 0.9, neck[1] * 0.9)

    def arm(i):
        a, b = p["arms"][i]
        elbow = tip(shoulders, a, ARM)
        hand = tip(elbow, b, ARM)
        if pen.dark:
            pen.line([g(shoulders), g(elbow), g(hand)], limb * 1.9, _RIM, wobble=wob)
        pen.line([g(shoulders), g(elbow), g(hand)], limb, wobble=wob)
        pen.oval(*g(hand), 0.2 * u, fill="white", width=edge * 0.8)
        return hand

    def leg(i):
        a, b = p["legs"][i]
        knee = tip(hip, a, LEG)
        foot = tip(knee, b, LEG)
        toe = (foot[0] + 0.42 * u * d * math.cos(math.radians(max(-80, min(80, b)))), foot[1] - 0.42 * u * math.sin(math.radians(b)))
        if pen.dark:
            pen.line([g(hip), g(knee), g(foot), g(toe)], limb * 1.9, _RIM, wobble=wob)
        pen.line([g(hip), g(knee), g(foot), g(toe)], limb, wobble=wob)

    arm(1)
    leg(1)
    leg(0)
    # clothes
    c = shirt or o["c"]
    down = 1.15 * u if o.get("robe") and not p["stool"] else 0.32 * u
    w1, w2 = 0.42 * u, (0.8 if o.get("robe") else 0.55) * u
    nx, ny = math.cos(lean), math.sin(lean)
    low = (-math.sin(lean) * down, math.cos(lean) * down)
    top = (neck[0] * 0.98, neck[1] * 0.98)
    body = [(top[0] - w1 * nx, top[1] - w1 * ny), (top[0] + w1 * nx, top[1] + w1 * ny), (low[0] + w2 * nx, low[1] + w2 * ny), (low[0] - w2 * nx, low[1] - w2 * ny)]
    if o.get("fur"):
        n, r, l = 5, body[2], body[3]
        body = body[:2] + [(r[0] + (l[0] - r[0]) * i / (2 * n), r[1] + (l[1] - r[1]) * i / (2 * n) + (0.22 * u if i % 2 else 0)) for i in range(2 * n + 1)]
    pen.shape([g(q) for q in body], c, width=edge, wobble=wob * 0.6)
    if c in ("black", "dark", "navy") and o.get("mustache"):  # a suit
        mid = (top[0] + low[0]) / 2, (top[1] + low[1]) / 2
        pen.shape([g((top[0] - 0.2 * u, top[1])), g((top[0] + 0.2 * u, top[1])), g(mid)], "white", width=edge * 0.5)
        pen.line([g((top[0], top[1] + 0.15 * u)), g(mid)], 0.12 * u, "red")
    if o.get("bot"):
        pen.oval(*g(((top[0] + low[0]) / 2, (top[1] + low[1]) / 2)), 0.2 * u, fill="yellow", width=edge * 0.6)
    hand = arm(0)
    if hold:
        hx, hy2 = g(hand)
        im = sprite(hold)
        pen.paste(im, hx + 0.35 * u * d, hy2 - 0.35 * u, 1.7 * u, turn=math.sin(t * 3) * 4, flip=left)
    tilt = p["turn"] * d + (p["lean"] * d) * 0.6
    _head(pen, g(head), u, d, tilt, o, face, t, talk, hat or o.get("hat", ""), edge, seed)
    hx, hy3 = g(head)
    return hx, hy3 - 1.2 * u


def _shade(pen: Pen, x, y, rx, ry):
    X, Y = pen.at(x, y)
    rx, ry = rx * pen.z, ry * pen.z
    x0, x1, y0, y1 = max(0, int(X - rx - 2)), min(W, int(X + rx + 2)), max(0, int(Y - ry - 2)), min(H, int(Y + ry + 2))
    if x0 >= x1 or y0 >= y1:
        return
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.ellipse(mask, (int(X - x0), int(Y - y0)), (max(1, int(rx)), max(1, int(ry))), 0, 0, 360, 60, -1, cv2.LINE_AA)
    roi = pen.f[y0:y1, x0:x1]
    roi[:] = (roi * (1 - mask[:, :, None] / 255.0)).astype(np.uint8)


def _head(pen: Pen, at, u, d, tilt, o, face, t, talk, hat, edge, seed):
    a, r = math.radians(tilt), 1.0 * u
    if o.get("bot"):
        return _bot_head(pen, at, a, r * 1.12, d, face, t, talk, edge, seed)

    def g(x, y):  # head coordinates: x to the front, y up, in head radii
        x, y = x * r * d, -y * r
        return at[0] + x * math.cos(a) - y * math.sin(a), at[1] + x * math.sin(a) + y * math.cos(a)

    def poly(pts, fill, width=1.0, line="ink"):
        pen.shape([g(*q) for q in pts], fill, line, edge * width)

    hair = o.get("hair", "")
    if hat == "death":
        poly([(-1.25, -0.9), (-1.2, 0.6), (-0.5, 1.4), (0.5, 1.35), (1.1, 0.6), (1.0, -0.9)], "black")
        pen.oval(*g(0.15, 0), 0.72 * r, 0.85 * r, "bone", width=edge * 0.7)
        for ex in (-0.1, 0.45):
            pen.oval(*g(ex, 0.15), 0.17 * r, 0.22 * r, "ink", None)
        for k in range(4):
            pen.line([g(-0.05 + k * 0.14, -0.35), g(-0.05 + k * 0.14, -0.55)], edge * 0.5)
        return
    if hair == "long":
        poly([(-1.05, 0.5), (-1.25, -1.3), (-0.3, -1.25), (0.2, 0.9), (-0.4, 1.12)], "brown" if seed % 2 == 0 else "ink")
    if hat in ("hood", "furhood"):
        c = "brown" if hat == "hood" else "brown"
        poly([(-1.3, -1.0), (-1.32, 0.5), (-0.6, 1.4), (0.5, 1.38), (1.15, 0.5), (0.9, -1.05)], c)
    if hair == "bun":
        pen.oval(*g(-0.8, 0.95), 0.42 * r, fill="grey", width=edge)
    if hair == "wild":
        poly([(-1.2, 0.1), (-1.55, 0.5), (-1.1, 0.7), (-1.2, 1.2), (-0.6, 1.1), (-0.4, 1.55), (0.0, 1.15), (0.5, 1.45), (0.6, 1.0), (1.05, 0.9), (0.9, 0.3)], "grey" if o.get("glasses") else "ink")
    skin = {"sick": "sick", "cold": "cold", "hot": "hot", "dead": "cold"}.get(face, "white")
    pen.oval(*at, r, r, skin, width=edge)
    # beard under the mouth
    if o.get("beard"):
        long = 1.75 if o["beard"] == 2 else 1.25
        poly([(-0.75, -0.55), (-0.5, -long + 0.2), (0.2, -long), (0.85, -long + 0.35), (0.98, -0.45), (0.45, -0.62), (0.0, -0.62)], "white" if o["beard"] == 2 else "brown", 0.8)
    _face(pen, g, r, edge, face, t, talk, seed)
    if o.get("mustache"):
        pen.line([g(-0.12, -0.3), g(0.25, -0.18), g(0.62, -0.3)], edge * 1.3)
    if o.get("glasses"):
        for ex in (-0.1, 0.55):
            pen.oval(*g(ex, 0.12), 0.27 * r, fill=None, width=edge * 0.7)
        pen.line([g(0.16, 0.14), g(0.29, 0.14)], edge * 0.7)
    if hair == "tuft":
        for k in (-0.3, 0.0, 0.3):
            pen.line([g(k * 0.6, 0.97), g(k * 1.4 + 0.15, 1.38)], edge * 1.1)
    elif hair == "tails":
        for k in (-1, 1):
            poly([(k * 0.8, 0.6), (k * 1.6, 0.8), (k * 1.45, -0.1)], "brown", 0.8)
    elif hair == "wig":
        for k in range(6):
            q = math.radians(200 - k * 44)
            pen.oval(*g(math.cos(q) * 0.98, math.sin(q) * 0.98), 0.32 * r, fill="white", width=edge * 0.8)
    _hat(pen, g, poly, r, edge, hat, t)


def _bot_head(pen: Pen, at, a, r, d, face, t, talk, edge, seed):
    """Two ears, a white shell and a dark screen that shows the face in light."""
    def g(x, y):
        x, y = x * r * d, -y * r
        return at[0] + x * math.cos(a) - y * math.sin(a), at[1] + x * math.sin(a) + y * math.cos(a)

    def rounded(w, h, k, x0=0.0, y0=0.0):
        out = []
        for cx, cy, q0 in ((w - k, h - k, 0), (k - w, h - k, 90), (k - w, k - h, 180), (w - k, k - h, 270)):
            out += [g(x0 + cx + k * math.cos(math.radians(q0 + q)), y0 + cy + k * math.sin(math.radians(q0 + q))) for q in range(0, 91, 18)]
        return out

    twitch = 0.08 * max(0.0, math.sin(t * 1.9 + seed)) ** 8
    for k in (-1, 1):
        pen.shape([g(k * 1.12, 0.45), g(k * (1.02 + twitch), 1.5), g(k * 0.28, 0.85)], "white", "ink", edge)
        pen.shape([g(k * 0.94, 0.7), g(k * (0.93 + twitch), 1.2), g(k * 0.55, 0.86)], "orange", None)
        pen.oval(*g(k * 1.22, -0.05), 0.17 * r, 0.27 * r, "orange", width=edge * 0.8)
    pen.shape(rounded(1.2, 0.98, 0.5), "white", "ink", edge)
    pen.shape(rounded(0.98, 0.7, 0.36, 0.05, -0.02), "navy", "ink", edge * 0.7)
    glow, w = "yellow" if face == "think" else "sky", edge * 1.1
    eyes, blink = (-0.36, 0.46), (t + seed * 1.7) % 3.9 < 0.12
    for x in eyes:
        if face in ("happy", "laugh", "smug"):
            pen.line([g(x - 0.2, 0.05), g(x, 0.29), g(x + 0.2, 0.05)], w, glow)
        elif face in ("sleepy", "dead") or blink:
            pen.line([g(x - 0.19, 0.12), g(x + 0.19, 0.12)], w, glow)
        elif face == "love":
            pen.shape([g(x, -0.12), g(x - 0.25, 0.17), g(x - 0.12, 0.35), g(x, 0.22), g(x + 0.12, 0.35), g(x + 0.25, 0.17)], "pink", None)
        elif face in ("shock", "scared", "crazy"):
            pen.oval(*g(x, 0.13), 0.21 * r, 0.24 * r, None, glow, w)
        else:
            pen.oval(*g(x, 0.13), 0.14 * r, 0.2 * r, glow, None)
        if face in ("sad", "cry", "angry", "sick"):
            up = 0.16 if (x > 0) == (face == "angry") else -0.16
            pen.line([g(x - 0.2, 0.42 - up / 2), g(x + 0.2, 0.42 + up / 2)], w * 0.8, glow)
    if talk:
        pen.oval(*g(0.05, -0.36), 0.17 * r, (0.05 + 0.13 * abs(math.sin(t * 13))) * r, glow, None)
    elif face in ("sad", "cry", "sick", "scared"):
        pen.line([g(-0.12, -0.42), g(0.05, -0.31), g(0.22, -0.42)], w * 0.8, glow)
    elif face in ("shock", "crazy"):
        pen.oval(*g(0.05, -0.36), 0.1 * r, 0.12 * r, glow, None)
    else:
        pen.line([g(-0.14, -0.3), g(0.05, -0.42), g(0.24, -0.3)], w * 0.8, glow)


def _face(pen, g, r, edge, face, t, talk, seed):
    ex = (-0.1, 0.55)
    blink = (t + seed * 1.7) % 3.7 < 0.12 and face not in ("shock", "scared", "dead")
    dot = lambda x, y, k=0.12, kv=0.17: pen.oval(*g(x, y), k * r, kv * r, "ink", None)
    if face == "dead":
        for x in ex:
            pen.line([g(x - 0.14, 0.28), g(x + 0.14, 0.0)], edge * 0.8)
            pen.line([g(x + 0.14, 0.28), g(x - 0.14, 0.0)], edge * 0.8)
    elif face == "sleepy" or blink:
        for x in ex:
            pen.line([g(x - 0.15, 0.1), g(x, 0.03), g(x + 0.15, 0.1)], edge * 0.8)
    elif face in ("happy", "laugh"):
        for x in ex:
            pen.line([g(x - 0.15, 0.06), g(x, 0.24), g(x + 0.15, 0.06)], edge * 0.85)
    elif face in ("scared", "shock", "crazy"):
        for i, x in enumerate(ex):
            k = 0.27 if face != "crazy" or i else 0.17
            pen.oval(*g(x, 0.16), k * r, k * 1.15 * r, "white", width=edge * 0.7)
            j = math.sin(t * 25) * 0.03 if face == "scared" else 0
            pen.oval(*g(x + j, 0.14), 0.07 * r, fill="ink", edge=None)
    elif face == "love":
        for x in ex:
            pen.shape([g(x, -0.08), g(x - 0.22, 0.18), g(x - 0.1, 0.33), g(x, 0.22), g(x + 0.1, 0.33), g(x + 0.22, 0.18)], "red", None)
    elif face == "smug":
        for x in ex:
            pen.line([g(x - 0.17, 0.2), g(x + 0.17, 0.2)], edge * 0.8)
            dot(x + 0.03, 0.08, 0.1, 0.1)
    else:
        for x in ex:
            dot(x, 0.13)
    brow = {"angry": (0.5, 0.28), "sad": (0.32, 0.52), "scared": (0.48, 0.62), "cry": (0.32, 0.52), "sick": (0.34, 0.48), "cold": (0.36, 0.52), "smug": (0.36, 0.42), "think": (0.4, 0.4)}.get(face)
    if brow:
        out, inn = brow
        pen.line([g(-0.3, out), g(0.05, inn)], edge * 0.85)
        pen.line([g(0.75, out if face != "think" else 0.62), g(0.42, inn if face != "think" else 0.55)], edge * 0.85)
    if face in ("cry", "sad") and face == "cry":
        k = (t * 1.3) % 1
        pen.oval(*g(-0.18, -0.1 - k * 0.7), 0.09 * r, 0.13 * r, "sky", None)
        pen.oval(*g(0.66, -0.1 - ((k + 0.5) % 1) * 0.7), 0.09 * r, 0.13 * r, "sky", None)
    if face in ("hot", "scared"):
        k = (t * 0.9) % 1
        pen.oval(*g(-0.75, 0.45 - k * 0.5), 0.09 * r, 0.14 * r, "sky", "ink", edge * 0.4)
    if talk and face != "dead":
        k = abs(math.sin(t * 13)) * 0.17 + 0.05
        pen.oval(*g(0.24, -0.42), 0.2 * r, k * r, "ink", None)
        return
    m = (0.24, -0.45)
    if face in ("happy", "love"):
        pen.line([g(-0.08, -0.32), g(0.08, -0.48), g(0.24, -0.53), g(0.4, -0.48), g(0.56, -0.32)], edge * 0.85)
    elif face == "laugh":
        pen.shape([g(-0.12, -0.28), g(0.6, -0.28), g(0.5, -0.58), g(0.24, -0.7), g(0.0, -0.58)], "red", "ink", edge * 0.7)
    elif face in ("sad", "cry", "sick"):
        pen.line([g(-0.02, -0.56), g(0.24, -0.42), g(0.5, -0.56)], edge * 0.85)
    elif face in ("scared", "cold"):
        pen.line([g(-0.08, -0.45), g(0.05, -0.38), g(0.18, -0.5), g(0.3, -0.38), g(0.43, -0.5), g(0.55, -0.42)], edge * 0.75)
    elif face == "shock":
        pen.oval(*g(*m), 0.17 * r, 0.24 * r, "ink", None)
    elif face == "smug":
        pen.line([g(0.02, -0.48), g(0.3, -0.48), g(0.55, -0.3)], edge * 0.85)
    elif face == "sleepy":
        pen.oval(*g(*m), 0.09 * r, 0.1 * r, "ink", None)
    elif face == "crazy":
        pen.line([g(-0.12, -0.35), g(0.1, -0.55), g(0.24, -0.35), g(0.4, -0.55), g(0.62, -0.3)], edge * 0.8)
    else:
        pen.line([g(0.04, -0.45), g(0.44, -0.45 if face != "angry" else -0.5)], edge * 0.85)


def _hat(pen, g, poly, r, edge, hat, t):
    if hat in ("", "hood", "none"):
        return
    if hat == "furhood":
        for k in range(9):
            q = math.radians(-35 + k * 29)
            pen.oval(*g(math.cos(q) * 1.05, math.sin(q) * 1.05), 0.24 * r, fill="tan", width=edge * 0.7)
    elif hat == "crown":
        poly([(-0.85, 0.65), (-1.0, 1.5), (-0.5, 1.12), (0.0, 1.65), (0.5, 1.12), (1.0, 1.5), (0.85, 0.65)], "gold")
        pen.oval(*g(0, 0.95), 0.13 * r, fill="red", width=edge * 0.6)
    elif hat == "straw":
        poly([(-0.65, 0.75), (-0.55, 1.35), (0.55, 1.35), (0.65, 0.75)], "yellow")
        pen.line([g(-1.55, 0.68), g(1.55, 0.68)], edge * 3)
        pen.line([g(-1.5, 0.68), g(1.5, 0.68)], edge * 1.5, "yellow")
    elif hat == "nonla":
        poly([(-1.75, 0.35), (0, 1.75), (1.75, 0.35)], "tan")
        for k in (0.3, 0.6):
            pen.line([g(-1.75 * (1 - k), 0.35 + 1.4 * k), g(1.75 * (1 - k), 0.35 + 1.4 * k)], edge * 0.45)
    elif hat == "beak":
        poly([(-1.05, 0.3), (-0.95, -0.9), (0.6, -0.9), (1.02, 0.35), (0.4, 1.02), (-0.5, 0.98)], "cream")
        poly([(0.45, 0.2), (2.35, -0.75), (0.5, -0.55)], "cream")
        for ex in (-0.15, 0.5):
            pen.oval(*g(ex, 0.2), 0.24 * r, fill="ink", width=edge * 0.7)
            pen.oval(*g(ex + 0.06, 0.26), 0.07 * r, fill="white", edge=None)
        poly([(-0.65, 0.8), (-0.6, 1.5), (0.6, 1.5), (0.65, 0.8)], "black")
        pen.line([g(-1.35, 0.78), g(1.35, 0.78)], edge * 2.6)
    elif hat == "beret":
        poly([(-1.15, 0.7), (-1.05, 1.2), (-0.2, 1.45), (0.8, 1.2), (0.95, 0.65)], "red")
    elif hat == "mirror":
        pen.line([g(-0.98, 0.5), g(0.95, 0.62)], edge * 1.2)
        pen.oval(*g(0.45, 0.85), 0.27 * r, fill="sky", width=edge * 0.8)
    elif hat == "nurse":
        poly([(-0.6, 0.75), (-0.75, 1.4), (0.75, 1.4), (0.6, 0.75)], "white")
        pen.line([g(0, 0.92), g(0, 1.28)], edge, "red")
        pen.line([g(-0.18, 1.1), g(0.18, 1.1)], edge, "red")
    elif hat == "plume":
        poly([(-1.05, -0.35), (-1.05, 0.55), (-0.55, 1.1), (0.55, 1.1), (1.02, 0.5), (0.7, 0.45), (-0.45, 0.45), (-0.6, -0.4)], "gold")
        poly([(-1.25, 0.75), (-0.85, 1.65), (0.3, 1.75), (0.85, 1.3), (0.4, 1.08), (-0.55, 1.1)], "red")
    elif hat == "visor":
        poly([(-1.08, -0.6), (-1.08, 0.5), (-0.55, 1.12), (0.55, 1.12), (1.08, 0.5), (1.08, -0.6), (0.85, -0.6), (0.85, 0.5), (-0.5, 0.5), (-0.6, -0.6)], "grey")
        pen.line([g(-1.35, 0.55), g(1.45, 0.55)], edge * 1.8)
        poly([(-0.6, 1.1), (-0.3, 1.6), (0.5, 1.55), (0.45, 1.1)], "red")
    elif hat == "laurel":
        for k in range(6):
            q = math.radians(25 + k * 26)
            pen.oval(*g(math.cos(q) * 1.02, math.sin(q) * 1.02), 0.24 * r, 0.12 * r, "green", width=edge * 0.6, turn=-k * 26)
    elif hat == "slouch":
        poly([(-0.7, 0.7), (-0.6, 1.4), (0.0, 1.25), (0.6, 1.4), (0.7, 0.7)], "khaki")
        poly([(-1.6, 1.2), (-1.35, 0.72), (1.5, 0.6), (1.55, 0.78), (-0.9, 0.92)], "khaki")
    elif hat in ("cap", "police"):
        c = "navy"
        poly([(-0.95, 0.6), (-1.15, 1.15), (0.0, 1.4), (1.15, 1.2), (0.95, 0.6)], c)
        pen.line([g(0.35, 0.6), g(1.4, 0.45)], edge * 2)
        pen.oval(*g(0.3, 0.95), 0.16 * r, fill="gold", width=edge * 0.6)
    elif hat == "beanie":
        poly([(-0.98, 0.45), (-0.9, 1.0), (-0.3, 1.38), (0.35, 1.38), (0.92, 0.98), (0.98, 0.45)], "red")
        pen.line([g(-0.98, 0.52), g(0.98, 0.52)], edge * 2.2)
        pen.oval(*g(0, 1.5), 0.22 * r, fill="white", width=edge * 0.7)
    elif hat == "dive":
        pen.oval(*g(0.05, 0.02), 1.35 * r, fill=None, width=edge * 2.2)
        pen.oval(*g(0.05, 0.02), 1.35 * r, fill=None, edge="sky", width=edge * 1.1)
        pen.line([g(-0.75, 0.75), g(-0.4, 1.02)], edge * 1.2, "white")
    elif hat == "top":
        poly([(-0.62, 0.8), (-0.7, 2.0), (0.7, 2.0), (0.62, 0.8)], "black")
        pen.line([g(-0.6, 1.0), g(0.6, 1.0)], edge * 1.6, "red")
        pen.line([g(-1.15, 0.76), g(1.15, 0.76)], edge * 2.2)
    elif hat == "bowler":
        poly([(-0.75, 0.75), (-0.72, 1.2), (-0.3, 1.5), (0.3, 1.5), (0.72, 1.2), (0.75, 0.75)], "dark")
        pen.line([g(-1.15, 0.72), g(1.15, 0.72)], edge * 2)
    elif hat == "fedora":
        poly([(-0.72, 0.78), (-0.62, 1.45), (0.0, 1.28), (0.55, 1.5), (0.72, 0.78)], "grey")
        pen.line([g(-0.72, 0.92), g(0.72, 0.92)], edge * 1.6)
        pen.line([g(-1.35, 0.74), g(1.45, 0.62)], edge * 2)
    elif hat == "vhelm":
        poly([(-0.98, 0.42), (-0.85, 1.0), (-0.2, 1.4), (0.2, 1.4), (0.85, 1.0), (0.98, 0.42)], "gold")
        poly([(-0.14, 1.35), (0, 2.0), (0.14, 1.35)], "red")
        poly([(-1.05, 0.5), (-1.3, -0.5), (-0.75, -0.35), (-0.8, 0.5)], "red")
        pen.line([g(-1.02, 0.48), g(1.02, 0.48)], edge * 1.6)
    elif hat == "hanhelm":
        poly([(-0.98, 0.42), (-0.8, 1.05), (0.0, 1.5), (0.8, 1.05), (0.98, 0.42)], "grey")
        poly([(-0.1, 1.45), (-0.5, 2.05), (0.1, 1.95), (0.1, 1.45)], "green")
    elif hat == "furcap":
        poly([(-0.85, 0.8), (-0.5, 1.4), (0, 1.75), (0.5, 1.4), (0.85, 0.8)], "red")
        for k in range(7):
            pen.oval(*g(-0.95 + k * 0.32, 0.7), 0.25 * r, fill="brown", width=edge * 0.7)
    elif hat in ("hardhat", "helmet"):
        poly([(-1.0, 0.5), (-0.9, 1.05), (-0.35, 1.42), (0.35, 1.42), (0.9, 1.05), (1.0, 0.5)], "yellow" if hat == "hardhat" else "khaki")
        pen.line([g(-1.12, 0.52), g(1.3, 0.52)], edge * 2)
        if hat == "hardhat":
            pen.oval(*g(0.55, 0.92), 0.22 * r, fill="white", width=edge * 0.8)
    elif hat == "vhat":
        # The woven helmet of the Điện Biên soldiers: a round green dome over a drooping brim.
        poly([(-0.95, 0.6), (-0.85, 1.1), (-0.35, 1.48), (0.35, 1.48), (0.85, 1.1), (0.95, 0.6)], "green")
        poly([(-1.4, 0.38), (-0.95, 0.68), (0.95, 0.68), (1.4, 0.38), (0, 0.55)], "green")
        pen.oval(*g(0.3, 1.02), 0.2 * r, fill="gold", width=edge * 0.7)
    elif hat == "topknot":
        poly([(-0.95, 0.35), (-0.85, 0.95), (-0.35, 1.05), (-0.45, 0.4)], "black")
        poly([(-0.35, 0.98), (-0.3, 1.5), (0.25, 1.35), (0.05, 1.0)], "black")
    elif hat == "turban":
        poly([(-1.0, 0.45), (-1.05, 1.05), (-0.4, 1.55), (0.45, 1.55), (1.05, 1.05), (1.0, 0.45)], "white")
        pen.line([g(-0.95, 0.6), g(0.5, 1.45)], edge * 0.8)
        pen.line([g(-0.5, 0.5), g(0.95, 1.1)], edge * 0.8)
HATS = ("crown straw nonla beak beret mirror nurse plume visor laurel slouch cap police beanie dive top bowler fedora vhelm hanhelm furcap hardhat helmet vhat topknot turban hood furhood death none").split()
