"""Places. Each paints one still picture and says where the ground is."""
from __future__ import annotations

import math
import random

import cv2
import numpy as np

from .figure import H, W, Pen, color

SKIES = {"day": ("8fd0f5", "e4f5fb"), "clear": ("8fd0f5", "e4f5fb"), "dawn": ("f7b58c", "fff0cf"), "dusk": ("6d5a9c", "f79d6b"), "night": ("141a35", "34406f"), "storm": ("55606f", "a5afb8"),
         "red": ("7a2430", "e9875b"), "grey": ("a9b2ba", "dfe4e6"), "black": ("06070f", "151a33"), "hot": ("f6c65b", "fdeebf")}


def _c(h: str):
    return tuple(int(h[i:i + 2], 16) for i in (4, 2, 0))


def _mix(a, b, k):
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


class Art:
    def __init__(self, mode: str, seed: int):
        self.im = np.zeros((H, W, 3), np.uint8)
        self.pen, self.mode, self.r = Pen(self.im), mode, random.Random(seed)
        self.dark = mode in ("night", "black")

    def t(self, h: str):  # a colour as it looks at this time of day
        c = _c(h)
        return {"night": _mix(c, _c("1a2146"), 0.62), "black": _mix(c, _c("05060d"), 0.75), "dusk": _mix(c, _c("8a4f6d"), 0.3), "storm": _mix(c, _c("5a6470"), 0.42),
                "red": _mix(c, _c("7a2430"), 0.4), "dawn": _mix(c, _c("f7b58c"), 0.18), "grey": _mix(c, _c("a9b2ba"), 0.35)}.get(self.mode, c)

    def fade(self, a, b, y0=0, y1=H):
        k = np.linspace(0, 1, max(1, y1 - y0))[:, None]
        self.im[y0:y1] = (np.array(a)[None] * (1 - k) + np.array(b)[None] * k).astype(np.uint8)[:, None]

    def sky(self, to=H):
        a, b = SKIES.get(self.mode, SKIES["day"])
        self.fade(_c(a), _c(b), 0, to)
        if self.dark:
            for _ in range(130):
                self.pen.oval(self.r.uniform(0, W), self.r.uniform(0, to * 0.8), self.r.choice([1.5, 2, 3]), fill=_c("fff6d8"), edge=None)
            if self.mode == "night":
                self.pen.oval(1560, 190, 78, fill=_c("fdf3c9"), edge=None)
                self.pen.oval(1530, 172, 66, fill=_c("1d2443"), edge=None)
        elif self.mode in ("day", "clear", "dawn", "grey", "storm"):
            for _ in range(5):
                x, y, s = self.r.uniform(60, W - 60), self.r.uniform(60, 330), self.r.uniform(0.6, 1.2)
                c = _c("8b949e") if self.mode == "storm" else _c("ffffff")
                for dx, dy, q in ((-70, 8, 36), (-22, -14, 52), (38, -6, 44), (82, 12, 30)):
                    self.pen.oval(x + dx * s, y + dy * s, q * s * 1.15, q * s * 0.85, c, None)
        if self.mode in ("day", "hot", "dusk", "red"):
            y = 170 if self.mode != "dusk" else 640
            self.pen.oval(300, y, 86, fill=_c("ffe07a" if self.mode != "red" else "ff7a4d"), edge=None)

    def ground(self, h: str, y: int = 850, edge=True):
        self.fade(self.t(h), _mix(self.t(h), (0, 0, 0), 0.14), y, H)
        if edge:
            self.pen.line([(-20, y), (W + 20, y)], 7)
        for _ in range(26):
            x, yy = self.r.uniform(0, W), self.r.uniform(y + 40, H - 20)
            self.pen.line([(x, yy), (x + self.r.uniform(18, 60), yy)], 4, _mix(self.t(h), (0, 0, 0), 0.16))

    def hills(self, h: str, y: int, high: int, n: int = 5, sharp=False, snow=False):
        pts, step = [(-40, y + 10)], (W + 200) / n
        x = -100.0
        while x < W + 200:
            top = y - self.r.uniform(0.55, 1) * high
            if sharp:
                pts += [(x, y - high * 0.12), (x + step / 2, top)]
                if snow:
                    self.r.random()
            else:
                pts += [(x + step * q, y - (y - top) * math.sin(math.pi * q)) for q in (0, 0.15, 0.3, 0.45, 0.6, 0.75, 0.9)]
            x += step
        pts += [(W + 40, y - 10), (W + 40, y + 40), (-40, y + 40)]
        self.pen.shape(pts, self.t(h), "ink", 6)
        if sharp and snow:
            for a, b in zip(pts, pts[1:]):
                if b[1] < a[1] - high * 0.3:
                    w = step * 0.13
                    self.pen.shape([(b[0], b[1]), (b[0] + w, b[1] + high * 0.24), (b[0] + w * 0.3, b[1] + high * 0.17), (b[0] - w * 0.3, b[1] + high * 0.27), (b[0] - w, b[1] + high * 0.22)], self.t("ffffff"), "ink", 5)

    def tree(self, x, y, s=1.0, kind="round"):
        p = self.pen
        p.shape([(x - 14 * s, y), (x - 10 * s, y - 120 * s), (x + 10 * s, y - 120 * s), (x + 14 * s, y)], self.t("8a5d3b"), "ink", 6)
        if kind == "pine":
            for k in range(3):
                w, b = (120 - 28 * k) * s, y - (80 + 80 * k) * s
                p.shape([(x - w, b), (x, b - 130 * s), (x + w, b)], self.t("3f7d58"), "ink", 6)
        elif kind == "bare":
            for a, b in ((-70, -200), (-20, -250), (45, -240), (85, -190)):
                p.line([(x, y - 110 * s), (x + a * s, y + b * s)], 9 * s)
        elif kind == "palm":
            p.line([(x, y - 110 * s), (x + 20 * s, y - 260 * s)], 20 * s, self.t("8a5d3b"))
            for a in (-150, -110, -60, -20, 25):
                q = math.radians(a)
                p.line([(x + 20 * s, y - 260 * s), (x + 20 * s + math.cos(q) * 70 * s, y - 280 * s + math.sin(q) * 60 * s), (x + 20 * s + math.cos(q) * 130 * s, y - 240 * s + math.sin(q) * 40 * s)], 16 * s, self.t("3fa66b"))
        else:
            for dx, dy, q in ((-55, -170, 62), (55, -170, 62), (0, -225, 78)):
                p.oval(x + dx * s, y + dy * s, q * s, fill=self.t("5fae67"), edge="ink", width=6)
            p.oval(x, y - 185 * s, 66 * s, fill=self.t("5fae67"), edge=None)

    def house(self, x, y, w, h, wall="f0dcb8", roof="b8553f", lit=None, style="old"):
        p, lit = self.pen, self.dark if lit is None else lit
        p.shape([(x, y), (x, y - h), (x + w, y - h), (x + w, y)], self.t(wall), "ink", 6)
        if style == "old":
            p.shape([(x - 22, y - h), (x + w / 2, y - h - w * 0.62), (x + w + 22, y - h)], self.t(roof), "ink", 6)
            for q in (0.33, 0.66):
                p.line([(x + w * q, y), (x + w * q, y - h)], 7, self.t("7a5236"))
            p.line([(x, y - h * 0.5), (x + w, y - h * 0.5)], 7, self.t("7a5236"))
        glass = _c("ffd97a") if lit else self.t("9cc7dc")
        rows = max(1, int(h // 150)) if style == "old" else max(2, int(h // 80))
        cols = 2 if style == "old" else max(2, int(w // 60))
        for i in range(rows):
            for j in range(cols):
                gx, gy = x + w * (j + 0.5) / cols, y - h + (h * (i + 0.5) / rows)
                q = min(w / cols, h / rows) * 0.22
                on = glass if not lit or self.r.random() < 0.6 else self.t("4a5470")
                p.shape([(gx - q, gy - q), (gx + q, gy - q), (gx + q, gy + q), (gx - q, gy + q)], on, "ink", 4)

    def wall(self, h: str, floor: str, y: int = 860, boards=True):
        self.fade(self.t(h), _mix(self.t(h), (255, 255, 255), 0.12), 0, y)
        self.fade(self.t(floor), _mix(self.t(floor), (0, 0, 0), 0.18), y, H)
        if boards:
            for k in range(-6, 16):
                self.pen.line([(W / 2 + (k - 5) * 190, y), (W / 2 + (k - 5) * 330, H + 10)], 4, _mix(self.t(floor), (0, 0, 0), 0.2))
        self.pen.line([(-10, y), (W + 10, y)], 9)

    def window(self, x, y, w=250, h=270, view="day"):
        p = self.pen
        a, b = SKIES[view if view in SKIES else "day"]
        p.shape([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], _mix(_c(a), _c(b), 0.4), "ink", 10)
        if view == "night":
            p.oval(x + w * 0.7, y + h * 0.3, 24, fill=_c("fdf3c9"), edge=None)
        p.line([(x + w / 2, y), (x + w / 2, y + h)], 8)
        p.line([(x, y + h / 2), (x + w, y + h / 2)], 8)

    def box(self, x, y, w, h, c, width=6):
        self.pen.shape([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], self.t(c), "ink", width)


FLAT = {"paper": "fbf6ea", "blue": "bfe0f5", "yellow": "ffe08a", "red": "f28b82", "green": "bfe5c6", "purple": "d9c8f2", "pink": "fbd0dc", "dark": "2b2f45", "teal": "a9dedb", "orange": "ffcf9e", "white": "ffffff", "grey": "d5d9de"}


def paint(name: str, mode: str = "day", seed: int = 1) -> tuple[np.ndarray, int]:
    """(picture, ground level)"""
    a = Art(mode, seed)
    p, r = a.pen, a.r
    if name in FLAT:
        c = _c(FLAT[name])
        a.im[:] = c
        light = _mix(c, (255, 255, 255), 0.35 if name != "dark" else 0.07)
        for k in range(0, 24, 2):  # a soft sunburst
            q1, q2 = math.radians(k * 15 + seed * 7), math.radians(k * 15 + 15 + seed * 7)
            p.shape([(W / 2, 560), (W / 2 + 1700 * math.cos(q1), 560 + 1700 * math.sin(q1)), (W / 2 + 1700 * math.cos(q2), 560 + 1700 * math.sin(q2))], light, None)
        a.fade(_mix(c, (0, 0, 0), 0.10), _mix(c, (0, 0, 0), 0.16), 900, H)
        return a.im, 930
    if name == "screen":  # a window for talking with an AI; film.py writes the messages. No product's own look.
        a.fade(_c("d6ecf2"), _c("f6efe0"))
        a.fade(_c("d9c4a3"), _c("c9b08b"), 930, H)
        p.line([(-10, 930), (W + 10, 930)], 7)
        p.shape([(560, 70), (1880, 70), (1880, 985), (560, 985)], _c("fbfcfe"), "ink", 9)
        p.shape([(560, 70), (1880, 70), (1880, 150), (560, 150)], _c("3a4a6b"), "ink", 9)
        for k, c in enumerate(("f28b82", "ffd166", "8bd3a0")):
            p.oval(612 + k * 46, 110, 14, fill=_c(c), edge=None)
        return a.im, 975
    if name == "street":  # an old town
        a.sky(860)
        a.hills("93b48b", 860, 220)
        x = -60
        while x < W:
            w, h = r.randint(200, 290), r.randint(260, 430)
            a.house(x, 860, w, h, r.choice(["f0dcb8", "e6c9a2", "ead7c4", "dcc7a0"]), r.choice(["b8553f", "8f5a3c", "a3483f", "6f6a72"]))
            x += w + r.randint(8, 60)
        a.ground("c9b28f", 860)
        return a.im, 950
    if name == "village":
        a.sky(800)
        a.hills("8dbb85", 800, 260)
        a.hills("a6cc8c", 830, 120, 4)
        for x in (180, 720, 1420):
            a.house(x + r.randint(-60, 60), 850, 250, 170, "e8d1a8", "c49a5a")
        for x in (60, 560, 1130, 1800):
            a.tree(x, 860, r.uniform(0.9, 1.3))
        a.ground("9cc47f", 850)
        return a.im, 945
    if name == "city":
        a.sky(860)
        for x in range(-40, W, 150):
            h = r.randint(260, 560)
            a.house(x, 860, 130, h, r.choice(["8fa3b8", "7f8fa6", "a4adb8"]), style="new")
        x = -80
        while x < W:
            w, h = r.randint(180, 250), r.randint(200, 420)
            a.house(x, 860, w, h, r.choice(["d98f6c", "e6c27a", "9fb8c9", "c9a0a0", "b9cba0"]), style="new")
            x += w + r.randint(0, 40)
        a.ground("8c939c", 860)
        return a.im, 950
    if name in ("room", "bedroom", "office", "tavern", "hall", "court", "lab", "hospital", "kitchen", "shop"):
        look = {"room": ("f3dfc1", "b98a5e"), "bedroom": ("b9c9e8", "a5805f"), "office": ("dfe6e2", "9b7a5b"), "tavern": ("c79a6b", "7d5638"), "hall": ("efe3cf", "c8b190"), "court": ("e2cfae", "8c5f3f"),
                "lab": ("d5ecec", "a9bcc4"), "hospital": ("e3f2ee", "b5cbc9"), "kitchen": ("fbe3b0", "c98f63"), "shop": ("e9d3ad", "9a7048")}[name]
        a.dark = mode in ("night", "black")
        a.mode = "night" if a.dark else "day"
        a.wall(*look, boards=name not in ("lab", "hospital"))
        view = mode
        if name in ("room", "bedroom", "office", "kitchen", "hospital"):
            a.window(230, 210, view=view)
        if name == "room":
            a.box(1380, 250, 210, 160, "ffffff")
            p.shape([(1400, 390), (1460, 300), (1500, 350), (1530, 320), (1570, 390)], a.t("8dbb85"), None)
            a.box(1330, 600, 330, 26, "8a5d3b")
            for k in range(7):
                a.box(1345 + k * 42, 600 - (70 + (k * 37) % 40), 36, 70 + (k * 37) % 40, ["e5484d", "3e7bfa", "ffc53d", "3fa66b", "8e5bd0", "f5803e", "2c9c9c"][k])
        elif name == "bedroom":
            a.box(1050, 690, 760, 170, "7d5638")
            a.box(1070, 640, 720, 90, "ffffff")
            a.box(1210, 640, 600, 130, "6f8fd8")
            a.box(1020, 520, 40, 340, "7d5638")
        elif name == "office":
            for k in range(3):
                a.box(1250 + k * 180, 230, 160, 330, "a57c57")
                for j in range(4):
                    a.box(1262 + k * 180, 244 + j * 78, 136, 62, "c79a6b", 4)
        elif name == "tavern":
            for y in (230, 380):
                a.box(1180, y, 560, 20, "5a3d28")
                for k in range(8):
                    a.box(1200 + k * 66, y - 84, 30, 84, ["3fa66b", "9a6a42", "e8b023", "8e2f3a"][k % 4], 4)
            a.box(120, 700, 520, 160, "5a3d28")
        elif name == "hall":
            for x in (120, 520, 1330, 1730):
                a.box(x, 120, 90, 740, "f7efe0")
                a.box(x - 22, 84, 134, 40, "f7efe0")
                a.box(x - 22, 820, 134, 40, "f7efe0")
            a.box(760, 120, 420, 520, "a3303f")
        elif name == "court":
            a.box(620, 520, 680, 340, "6b4329")
            a.box(590, 490, 740, 40, "7d5638")
            for x in (90, 1520):
                a.box(x, 160, 300, 460, "7d5638")
        elif name == "lab":
            a.box(1050, 640, 760, 40, "ffffff")
            a.box(1080, 680, 40, 180, "9aa1ab")
            a.box(1740, 680, 40, 180, "9aa1ab")
            for k, c in enumerate(("e5484d", "3fa66b", "3e7bfa", "ffc53d")):
                x = 1130 + k * 150
                p.shape([(x + 18, 540), (x + 42, 540), (x + 42, 580), (x + 74, 640), (x - 14, 640), (x + 18, 580)], a.t(c), "ink", 5)
            a.box(200, 230, 420, 260, "2f5f4f")
            p.line([(240, 300), (400, 300)], 6, "white")
            p.line([(240, 350), (540, 350)], 6, "white")
            p.line([(240, 400), (470, 400)], 6, "white")
        elif name == "hospital":
            a.box(1120, 660, 660, 60, "ffffff")
            a.box(1140, 720, 24, 140, "9aa1ab")
            a.box(1730, 720, 24, 140, "9aa1ab")
            a.box(1090, 520, 30, 340, "9aa1ab")
            a.box(1400, 230, 220, 170, "22222a")
            p.line([(1415, 320), (1460, 320), (1480, 270), (1505, 370), (1525, 320), (1605, 320)], 6, "green")
        elif name == "kitchen":
            a.box(1050, 600, 780, 260, "d98f6c")
            a.box(1030, 570, 820, 34, "ffffff")
            a.box(1200, 180, 460, 200, "c98f63")
        elif name == "shop":
            a.box(180, 200, 700, 24, "7d5638")
            a.box(1050, 200, 700, 24, "7d5638")
            a.box(560, 680, 800, 180, "7d5638")
        if name == "tavern" or a.dark:
            _glow(a.im, 960, 200, 900, 0.35)
        return a.im, 960
    if name in ("castle", "church", "paris"):
        a.sky(840)
        a.hills("8dae86", 840, 160)
        if name == "castle":
            a.box(520, 380, 880, 470, "a9adb5")
            for x in (430, 880, 1330):
                a.box(x, 250, 170, 600, "b9bdc4")
                for k in range(3):
                    a.box(x + k * 64, 214, 42, 40, "b9bdc4")
                a.box(x + 65, 380, 40, 80, "3a3f4b")
            p.shape([(870, 850), (870, 680), (965, 610), (1060, 680), (1060, 850)], a.t("6b4329"), "ink", 7)
        elif name == "church":
            a.box(620, 480, 560, 370, "e6dcc6")
            p.shape([(590, 480), (900, 320), (1210, 480)], a.t("8a6f63"), "ink", 7)
            a.box(1180, 280, 190, 570, "e6dcc6")
            p.shape([(1160, 280), (1275, 60), (1390, 280)], a.t("8a6f63"), "ink", 7)
            p.line([(1275, 62), (1275, 5)], 8)
            p.line([(1252, 28), (1298, 28)], 8)
            p.oval(1275, 370, 42, fill=a.t("3a3f4b"))
            p.shape([(850, 850), (850, 700), (900, 650), (950, 700), (950, 850)], a.t("6b4329"), "ink", 7)
        else:
            for x in range(-20, W, 215):
                a.house(x, 850, 205, r.randint(180, 260), "eadfc9", style="new")
            c = a.t("8a6a4a")
            for side in (-1, 1):
                p.line([(960 + side * 220, 850), (960 + side * 120, 600), (960 + side * 48, 330), (960, 60)], 34)
                p.line([(960 + side * 220, 850), (960 + side * 120, 600), (960 + side * 48, 330), (960, 60)], 20, c)
            for y, w in ((600, 160), (330, 80)):
                a.box(960 - w, y - 16, 2 * w, 34, "8a6a4a")
            for k in range(8):
                y0, y1 = 600 - k * 33, 600 - (k + 1) * 33
                s = 110 - k * 8
                p.line([(960 - s, y0), (960 + s - 8, y1)], 7, c)
                p.line([(960 + s, y0), (960 - s + 8, y1)], 7, c)
            p.oval(960, 850, 150, 130, None, "ink", 34, 0, 180, 360)
            p.oval(960, 850, 150, 130, None, c, 20, 0, 180, 360)
        a.ground("a8c48d" if name != "paris" else "cbbf9f", 850)
        return a.im, 950
    if name in ("field", "wheat", "desert", "forest", "grave", "camp", "savanna", "mars"):
        a.sky(800)
        look = {"field": ("8dbb85", "9cc47f"), "wheat": ("d2b25a", "e3c566"), "desert": ("e8bf7c", "efcf92"), "forest": ("5f9569", "7fae70"), "grave": ("7c8f7b", "8aa07c"), "camp": ("7fa27a", "a5b77d"), "savanna": ("cfa75c", "dcb968"), "mars": ("b8603c", "cf7a4e")}[name]
        a.hills(look[0], 810, 230)
        if name == "forest":
            for k in range(13):
                a.tree(-20 + k * 165 + r.randint(-30, 30), 850, r.uniform(1.1, 1.8), "pine")
        a.ground(look[1], 840)
        if name == "wheat":
            for k in range(150):
                x, y = r.uniform(0, W), r.uniform(845, 1075)
                p.line([(x, y), (x + 5, y - 52)], 4, a.t("b98a2e"))
                p.oval(x + 6, y - 58, 6, 15, a.t("f0d26a"), None)
        elif name == "desert":
            for x in (260, 1650):
                p.line([(x, 850), (x, 640)], 44)
                p.line([(x, 850), (x, 640)], 32, a.t("4f9a63"))
                p.line([(x, 740), (x + 70, 740), (x + 70, 670)], 26, a.t("4f9a63"))
        elif name == "mars":
            for x, k in ((90, 1.0), (1240, 0.6), (1790, 1.3)):
                p.shape([(x - 90 * k, 862), (x - 60 * k, 862 - 66 * k), (x + 10 * k, 862 - 92 * k), (x + 78 * k, 862 - 40 * k), (x + 96 * k, 862)], a.t("8f4a30"), "ink", 7)
        elif name == "grave":
            for x in (150, 430, 760, 1180, 1500, 1790):
                p.line([(x, 880), (x, 740)], 22)
                p.line([(x - 44, 785), (x + 44, 785)], 22)
                p.line([(x, 878), (x, 744)], 12, a.t("9a6a42"))
                p.line([(x - 40, 785), (x + 40, 785)], 12, a.t("9a6a42"))
            for x in (30, 1330):
                a.tree(x, 860, 1.5, "bare")
        elif name == "camp":
            for x in (200, 900, 1500):
                p.shape([(x, 860), (x + 150, 620), (x + 300, 860)], a.t("e6d9b8"), "ink", 7)
                p.shape([(x + 110, 860), (x + 150, 700), (x + 190, 860)], a.t("6b5a45"), "ink", 6)
        elif name in ("field", "savanna"):
            for x in (120, 1720):
                a.tree(x, 850, 1.4)
        return a.im, 945
    if name in ("snow", "ice", "mountain", "shore"):
        a.sky(800)
        a.hills("9db4cc" if name != "mountain" else "8c97a6", 800, 420, 4, sharp=True, snow=True)
        if name == "ice":
            a.fade(a.t("dfeefa"), a.t("b9d4ea"), 790, H)
            p.line([(-10, 790), (W + 10, 790)], 7)
            for _ in range(16):
                x, y = r.uniform(-40, W), r.uniform(815, 1060)
                p.line([(x, y), (x + r.uniform(60, 160), y + r.uniform(-14, 14)), (x + r.uniform(180, 300), y + r.uniform(-20, 20))], 5, a.t("7fa6c6"))
            for x in (90, 620, 1690):
                p.shape([(x - 90, 830), (x - 40, 730), (x + 10, 760), (x + 50, 690), (x + 110, 830)], a.t("eef7fd"), "ink", 6)
        elif name == "shore":
            a.fade(a.t("6fb0cf"), a.t("4f93b8"), 700, 830)
            p.line([(-10, 700), (W + 10, 700)], 6)
            a.ground("a9a7a2", 830)
            for _ in range(22):
                p.oval(r.uniform(0, W), r.uniform(850, 1060), r.uniform(18, 44), r.uniform(12, 24), a.t("8f8d8a"), "ink", 5)
        else:
            a.ground("eef5fa" if name == "snow" else "a7b59a", 830)
            if name == "snow":
                for x in (100, 330, 1560, 1810):
                    a.tree(x, 840, r.uniform(0.9, 1.3), "pine")
        return a.im, 940
    if name in ("sea", "river", "harbor", "deck"):
        a.sky(640)
        if name in ("river", "harbor"):
            a.hills("6f9f78", 650, 190, 6)
        if name == "harbor":
            for x in range(1020, W, 220):
                a.house(x, 660, 190, r.randint(150, 260))
        a.fade(a.t("5aa7cf" if name != "river" else "8fb3a2"), a.t("2f6f9c" if name != "river" else "5f8f86"), 640, H)
        p.line([(-10, 640), (W + 10, 640)], 6)
        for _ in range(40):
            x, y = r.uniform(0, W), r.uniform(670, 1060)
            p.line([(x, y), (x + 26, y - 8), (x + 52, y)], 4, a.t("cfe8f5"))
        if name == "harbor":
            a.box(-20, 880, W + 40, 240, "9a7048")
            for k in range(12):
                p.line([(k * 170, 880), (k * 170, H)], 5)
            return a.im, 970
        if name == "deck":
            a.box(-20, 860, W + 40, 260, "a87b50")
            for y in (910, 960, 1010):
                p.line([(0, y), (W, y)], 4)
            for x in range(40, W, 240):
                a.box(x, 740, 26, 120, "7d5638")
            a.box(-20, 720, W + 40, 26, "7d5638")
            p.line([(1500, 860), (1500, -20)], 46)
            p.line([(1500, 860), (1500, -20)], 32, a.t("8a5d3b"))
            return a.im, 975
        return a.im, 900
    if name in ("sun", "twilight", "deep", "abyss", "seabed"):
        pair = {"sun": ("7fd4f0", "2f8fc4"), "twilight": ("22679c", "0e2f57"), "deep": ("0b2242", "050d1f"), "abyss": ("050b18", "010206"), "seabed": ("081427", "030812")}[name]
        a.fade(_c(pair[0]), _c(pair[1]))
        if name == "sun":
            for k in range(6):
                x = 120 + k * 330
                over = a.im.copy()
                Pen(over).shape([(x, -10), (x + 120, -10), (x + 330, H), (x + 40, H)], _c("d5f3fb"), None)
                cv2.addWeighted(over, 0.13, a.im, 0.87, 0, a.im)
        for _ in range(70 if name != "sun" else 25):  # marine snow
            p.oval(r.uniform(0, W), r.uniform(0, H), r.choice([2, 3, 4]), fill=_mix(_c(pair[0]), (255, 255, 255), 0.35), edge=None)
        if name == "seabed":
            a.hills("4d4a4c", 900, 140, 7)
            a.fade(_c("6d655c"), _c("3a3631"), 900, H)
            p.line([(-10, 900), (W + 10, 900)], 6)
            return a.im, 985
        return a.im, 960
    if name in ("space", "earth"):
        a.mode, a.dark = "black", True
        a.sky(H)
        if name == "earth":
            p.oval(960, 1960, 1180, fill=_c("3e86c9" if mode != "storm" else "9fb6c9"), edge="ink", width=10)
            for x, y, q, w in ((640, 930, 190, 60), (1080, 890, 260, 70), (1420, 990, 150, 60)):
                p.oval(x, y, q, w, _c("5fae67" if mode != "storm" else "e9f2f8"), None)
            return a.im, 880
        return a.im, 900
    if name in ("cave", "prison", "tomb", "tent", "bunker"):
        look = {"cave": ("5c4a40", "7b6555"), "prison": ("6d727c", "8a8f98"), "tomb": ("b99663", "a5814f"), "tent": ("d8b98a", "a88860"), "bunker": ("8a8f86", "6f746c")}[name]
        a.fade(_c(look[0]), _mix(_c(look[0]), (0, 0, 0), 0.25))
        if name == "cave":
            p.shape([(-20, -20), (W + 20, -20), (W + 20, 300), (1700, 190), (1500, 260), (1200, 120), (900, 190), (600, 90), (300, 230), (120, 170), (-20, 330)], _c("3a2e28"), "ink", 8)
            for x in (420, 1380):
                p.shape([(x - 46, 160), (x + 46, 150), (x, 330)], _c("3a2e28"), "ink", 7)
        elif name in ("prison", "tomb", "bunker"):
            for y in range(0, 880, 110):
                p.line([(0, y), (W, y)], 5, _mix(_c(look[0]), (0, 0, 0), 0.3))
                for x in range(0, W, 220):
                    p.line([(x + (110 if (y // 110) % 2 else 0), y), (x + (110 if (y // 110) % 2 else 0), y + 110)], 5, _mix(_c(look[0]), (0, 0, 0), 0.3))
            if name == "prison":
                a.window(820, 130, 280, 210, mode)
                for x in range(850, 1100, 50):
                    p.line([(x, 130), (x, 340)], 14, "dark")
        else:
            for x in (0, 380, 760, 1140, 1520, 1920):
                p.line([(960, -200), (x, 880)], 6, _mix(_c(look[0]), (0, 0, 0), 0.25))
        a.fade(_c(look[1]), _mix(_c(look[1]), (0, 0, 0), 0.25), 860, H)
        p.line([(-10, 860), (W + 10, 860)], 8)
        if name in ("cave", "tent"):
            _glow(a.im, 960, 800, 900, 0.4)
        return a.im, 955
    if name == "arena":
        a.sky(400)
        for k, c in enumerate(("d9b98a", "cda873", "c0975f")):
            y = 250 + k * 150
            a.box(-20, y, W + 40, 160, c)
            for x in range(20 + k * 25, W, 62):
                p.oval(x, y + 66, 21, fill=_c("ffffff"), edge="ink", width=4)
                p.shape([(x - 24, y + 142), (x - 20, y + 90), (x + 20, y + 90), (x + 24, y + 142)], a.t(r.choice(["e5484d", "3e7bfa", "ffffff", "ffc53d", "3fa66b", "8e5bd0"])), "ink", 4)
        a.box(-20, 690, W + 40, 130, "a5814f")
        a.ground("ecd29c", 820)
        return a.im, 950
    if name == "stage":
        a.im[:] = _c("4a1f2c")
        for k in range(14):
            p.line([(k * 148, -10), (k * 148, 850)], 6, _c("321420"))
        a.fade(_c("b98a5e"), _c("8a6340"), 850, H)
        p.line([(-10, 850), (W + 10, 850)], 9)
        _glow(a.im, 960, 520, 760, 0.6)
        return a.im, 960
    if name == "map":
        a.im[:] = _c("9fd0e6")
        for x, y, s in ((520, 520, 330), (1260, 420, 380), (980, 900, 240), (1700, 860, 210)):
            pts = [(x + math.cos(k / 14 * 6.283) * s * r.uniform(0.62, 1.05), y + math.sin(k / 14 * 6.283) * s * 0.7 * r.uniform(0.62, 1.05)) for k in range(14)]
            p.shape(pts, _c("f0dcae"), "ink", 6)
        return a.im, 900
    raise KeyError(name)


def _glow(im, x, y, radius, strength):
    yy, xx = np.ogrid[0:H, 0:W]
    k = np.clip(1 - np.sqrt((xx - x) ** 2 + (yy - y) ** 2) / radius, 0, 1)[:, :, None] * strength
    im[:] = (im * (1 - k * 0.6) + np.array(_c("ffdd9a"))[None, None] * k * 0.6).astype(np.uint8)


PLACES = (*FLAT, "screen", "street", "village", "city", "room", "bedroom", "office", "tavern", "hall", "court", "lab", "hospital", "kitchen", "shop", "castle", "church", "paris", "field", "wheat",
          "desert", "forest", "grave", "camp", "savanna", "mars", "snow", "ice", "mountain", "shore", "sea", "river", "harbor", "deck", "sun", "twilight", "deep", "abyss", "seabed", "space", "earth",
          "cave", "prison", "tomb", "tent", "bunker", "arena", "stage", "map")
EFFECTS = "snowing raining bubbles ash shake flash fog sparks dim waves stars hearts".split()


def effect(name: str, f: np.ndarray, t: float, seed: int) -> None:
    """Weather and light over the finished frame."""
    p, r = Pen(f), random.Random(seed)
    if name == "snowing":
        for k in range(110):
            v, s = r.uniform(90, 230), r.choice([4, 6, 8])
            x, y = (r.uniform(0, W) + math.sin(t + k) * 40 + t * 60) % W, (r.uniform(0, H) + t * v) % H
            p.oval(x, y, s, fill="white", edge=None)
    elif name == "raining":
        for k in range(130):
            x, y = (r.uniform(0, W) - t * 260) % W, (r.uniform(0, H) + t * r.uniform(1300, 1700)) % H
            p.line([(x, y), (x - 9, y + 46)], 3, _c("cfe3f2"))
    elif name == "bubbles":
        for k in range(26):
            x, y = r.uniform(0, W) + math.sin(t * 2 + k) * 16, (r.uniform(0, H) - t * r.uniform(90, 200)) % H
            p.oval(x, y, r.uniform(6, 20), fill=None, edge=_c("d5f0fb"), width=4)
    elif name in ("ash", "sparks"):
        for k in range(70):
            up = -1 if name == "sparks" else 1
            x, y = (r.uniform(0, W) + math.sin(t * 1.4 + k) * 50) % W, (r.uniform(0, H) + up * t * r.uniform(50, 150)) % H
            p.oval(x, y, r.choice([3, 5, 6]), fill=_c("ffb14d") if name == "sparks" else _c("6c6c74"), edge=None)
    elif name == "flash":
        k = max(0.0, math.sin(t * 9)) ** 8 * 0.75
        cv2.addWeighted(f, 1 - k, np.full_like(f, 255), k, 0, f)
    elif name == "fog":
        over = f.copy()
        for k in range(9):
            Pen(over).oval((r.uniform(-300, W) + t * r.uniform(15, 50)) % (W + 600) - 300, r.uniform(560, H), 420, 110, _c("e6ebee"), None)
        over = cv2.resize(cv2.blur(cv2.resize(over, (480, 270)), (31, 31)), (W, H))
        cv2.addWeighted(over, 0.5, f, 0.5, 0, f)
    elif name == "dim":
        f[:] = (f * _VIGNETTE).astype(np.uint8)
    elif name == "waves":
        for row, (y, c) in enumerate(((930, "4d9cc6"), (1000, "3a83b0"))):
            pts = [(x, y + math.sin(x / 95 + t * (2.2 + row) + row * 2) * 18) for x in range(-40, W + 60, 40)]
            p.shape([*pts, (W + 60, H + 30), (-40, H + 30)], _c(c), "ink", 6)
    elif name == "hearts":
        for k in range(16):
            x, y, s = r.uniform(0, W), (r.uniform(0, H) - t * r.uniform(80, 170)) % H, r.uniform(14, 30)
            p.shape([(x, y + s), (x - s, y - s * 0.2), (x - s * 0.5, y - s * 0.8), (x, y - s * 0.3), (x + s * 0.5, y - s * 0.8), (x + s, y - s * 0.2)], "red", "ink", 4)
    elif name == "stars":
        for k in range(14):
            x, y, s = r.uniform(100, W - 100), r.uniform(80, 700), 16 * abs(math.sin(t * 3 + k))
            p.line([(x - s, y), (x + s, y)], 5, "gold")
            p.line([(x, y - s), (x, y + s)], 5, "gold")


_yy, _xx = np.ogrid[-1:1:H * 1j, -1:1:W * 1j]
_VIGNETTE = np.clip(1.08 - 0.62 * (_xx ** 2 + _yy ** 2), 0.18, 1).astype(np.float32)[:, :, None]
