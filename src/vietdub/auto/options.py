"""What is made from each video and what is published: chosen on the dashboard, or taken from
pipeline.toml while nothing was chosen there. Read on every use, so no restart is needed."""
from __future__ import annotations

import json

from .. import languages, youtube
from ..models import VietdubError
from .config import Config
from .store import Store

PUBLISH = {"no": "Không đăng", "manual": "Chỉ đăng khi tôi bấm", "auto": "Tự đăng sau khi tôi duyệt"}
MAX_SHORTS = 20
_KEY = "output_options"


def defaults(cfg: Config) -> dict:
    y, made = cfg.youtube, (languages.MAIN, *cfg.dubbing["extra_languages"])
    return {"languages": {code: {"make": code in made, "shorts": cfg.shorts["count"] if cfg.shorts["auto"] else 0,
                                 "publish": "auto" if y["auto"] else "manual"} for code in languages.VERSIONS},
            "privacy": y["privacy"], "kids": y["made_for_kids"] if y["auto"] else None, "texts": "auto"}


def load(cfg: Config, store: Store) -> dict:
    """{"languages": {code: {"make", "shorts", "publish"}}, "privacy", "kids", "texts", "saved"}"""
    found, raw = defaults(cfg), store.setting(_KEY)
    if raw:
        saved = json.loads(raw)
        found = {**found, **saved, "languages": {**found["languages"], **saved["languages"]}}
    return {**found, "saved": bool(raw)}


def of(cfg: Config, store: Store, target: str | None) -> dict:
    return load(cfg, store)["languages"][target or languages.MAIN]


def save(store: Store, options: dict | None) -> None:
    """Check and keep the choices; None goes back to pipeline.toml."""
    if options is None:
        store.set_setting(_KEY, "")
        return
    rows = {}
    for code, label in languages.VERSIONS.items():
        row = options["languages"][code]
        if row["publish"] not in PUBLISH:
            raise VietdubError(f"Lựa chọn đăng của {label} không hợp lệ.")
        try:
            shorts = int(row["shorts"])
        except (TypeError, ValueError):
            shorts = -1
        if not 0 <= shorts <= MAX_SHORTS:
            raise VietdubError(f"Số Short của {label} phải từ 0 đến {MAX_SHORTS}.")
        rows[code] = {"make": bool(row["make"]) or code == languages.MAIN, "shorts": shorts, "publish": row["publish"]}
    if options["privacy"] not in youtube.PRIVACY:
        raise VietdubError("Chế độ hiển thị không hợp lệ.")
    if options["kids"] is None and any(r["make"] and r["publish"] == "auto" for r in rows.values()):
        raise VietdubError("Muốn tự đăng thì phải khai báo video có dành cho trẻ em hay không (YouTube bắt buộc).")
    store.set_setting(_KEY, json.dumps({"languages": rows, "privacy": options["privacy"], "kids": options["kids"],
                                       "texts": "manual" if options.get("texts") == "manual" else "auto"}))
