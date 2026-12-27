"""English and Japanese versions of a dubbed video, and the chain that makes them by itself.

A version is a row of its own, so the queue, checks, review page, edit history and shorts
work on it unchanged. It starts from the main version's transcript, speakers and separated
music, so only translation and voices are done again.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .. import languages, shorts
from ..models import VietdubError
from . import options
from .config import Config
from .store import CHECKED, Store


def _copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)  # same disk: no extra space for large audio files
    except OSError:
        shutil.copy2(src, dst)


def seed(main_out: Path, out: Path, target: str) -> bool:
    """Prepare ``out`` from a finished version in another language. False when there is
    nothing to reuse, or ``out`` was started already."""
    src, dst = main_out / "work", out / "work"
    if not (src / "segments.json").exists() or (dst / "segments.json").exists():
        return False
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("audio.wav", "background.wav", "vocals.wav"):
        if (src / name).exists() and not (dst / name).exists():
            _copy(src / name, dst / name)
    if (src / "speakers.json").exists():
        speakers = json.loads((src / "speakers.json").read_text(encoding="utf-8"))
        # who speaks and their gender carry over; the voice, and its approval, belong to the other language
        speakers = {n: {k: v for k, v in info.items() if k not in ("voice", "pitch", "rate", "voice_basis", "confirmed_by", "confirmed_at")}
                    for n, info in speakers.items()}
        (dst / "speakers.json").write_text(json.dumps(speakers, ensure_ascii=False, indent=2), encoding="utf-8")
    (dst / "language.txt").write_text(target, encoding="utf-8")
    segments = json.loads((src / "segments.json").read_text(encoding="utf-8"))
    for s in segments:
        silent = s.get("translation") and not any(c.isalnum() for c in s["translation"])
        s["translation"] = s["translation"] if silent else ""  # lines a reviewer silenced stay silent
    # last: its presence marks the folder as prepared
    (dst / "segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def source_language(cfg: Config, video: dict) -> str | None:
    from ..cli import _language

    known = cfg.dubbing["lang"] or _language(video["language"] or "")
    if known:
        return known
    file = Path(video["out_dir"] or "") / "work" / "segments.json"
    if not video["out_dir"] or not file.exists():
        return None
    return languages.guess([s["text"] for s in json.loads(file.read_text(encoding="utf-8"))])


def create(cfg: Config, store: Store, video: dict, target: str, confirmed: bool = False) -> str:
    """Queue ``video`` in another language and return the new version's id."""
    label = languages.get(target).label
    if video["parent"] or target == languages.MAIN:
        raise VietdubError("Chỉ tạo bản ngôn ngữ khác từ bản tiếng Việt.")
    if video["state"] not in (*CHECKED, "CHECKING"):
        raise VietdubError("Cần có bản tiếng Việt đã qua bước kiểm tra trước khi tạo bản ngôn ngữ khác.")
    if cfg.dubbing["translator"] == "none":
        raise VietdubError(f"Cần bộ dịch để tạo bản {label}; đặt translator trong [dubbing].")
    if cfg.dubbing["tts"] == "piper":
        raise VietdubError(f"Giọng Piper đang dùng là tiếng Việt, không đọc được {label}. Đặt tts = \"edge\".")
    if video["license"] == "licensed" and not confirmed:
        raise VietdubError(f"Video dùng theo văn bản cho phép: cần xác nhận văn bản đó bao gồm cả bản {label}.")
    if source_language(cfg, video) == target:
        raise VietdubError(f"Video gốc đã là {label}; dùng luôn bản gốc.")
    version = f"{video['id']}@{target}"
    row = {k: video[k] for k in ("source", "page_url", "download_url", "license", "attribution", "language", "permission",
                                 "rights_basis", "path", "duration")}
    row |= {"id": version, "title": f"{video['title'] or video['id']} · {label}", "state": "DOWNLOADED", "target": target,
            "parent": video["id"]}
    if not store.add(row):
        if store.get(version)["state"] != "DELETED":
            raise VietdubError(f"Đã có bản {label}.")
        store.release(version, "DOWNLOADED", path=video["path"], attempts=0, next_attempt_at=0, error=None, paused=0)
    return version


def chain(cfg: Config, store: Store, video: dict) -> tuple[dict, list[str]]:
    """What follows by itself once a dub was checked: the other languages, then shorts of
    this one. Everything made here is a draft: a person still approves each version.
    Returns fields to save with the video and notes for the log. Safe to repeat."""
    chosen = options.load(cfg, store)["languages"]
    wanted = [] if video["parent"] else [x for x, o in chosen.items() if o["make"] and x != languages.MAIN]
    cut = chosen[video["target"] or languages.MAIN]["shorts"] > 0
    if not wanted and not cut:
        return {}, []
    if video["license"] == "licensed":
        return {}, ["Video dùng theo văn bản cho phép: tự bấm tạo ngôn ngữ khác và Short sau khi kiểm tra phạm vi cho phép."]
    fields, notes = {}, []
    have = {v["target"] for v in store.versions(video["id"])}
    for target in wanted:
        if target in have:
            continue
        try:
            create(cfg, store, video, target)
            notes.append(f"Đã xếp hàng bản {languages.get(target).label}.")
        except VietdubError as exc:
            notes.append(str(exc))
    if cut and video["shorts"] not in ("QUEUED", "RUNNING"):
        out = Path(video["out_dir"])
        report = json.loads((out / "report.json").read_text(encoding="utf-8")) if (out / "report.json").exists() else None
        made = shorts.load(out / "shorts", out / report["output"]) if report else None
        if report and (made is None or made["stale"]):  # new, or exported again since
            fields = {"shorts": "QUEUED", "shorts_error": None}
            notes.append("Đã xếp hàng cắt Short.")
    return fields, notes
