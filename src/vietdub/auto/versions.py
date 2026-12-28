"""Other versions of a dubbed video, English, Japanese or the untouched original, and the chain
that makes them by itself.

A version is a row of its own, so the queue, checks, review page, edit history and shorts
work on it unchanged. It starts from the main version's transcript, speakers and separated
music, so only translation and voices are done again.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from .. import languages, media, shorts, srt
from ..models import Segment, VietdubError
from ..rights import CREATED, Rights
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


def keep_original(cfg: Config, store: Store, video: dict, out: Path, rights: Rights) -> None:
    """Lay out the source video like a dub, so shorts, checks, approval and publishing work on it.
    Its lines are what was heard, from the main version's transcript."""
    started, main = time.time(), store.get(video["parent"])
    src, dst = Path(main["out_dir"] or "") / "work", out / "work"
    if not main["out_dir"] or not (src / "segments.json").exists():
        raise VietdubError("Bản tiếng Việt không còn trên máy nên không có lời thoại để dùng; hãy lồng tiếng lại bản đó trước.")
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("audio.wav", "vocals.wav"):
        if (src / name).exists() and not (dst / name).exists():
            _copy(src / name, dst / name)
    source, spoken = Path(video["path"]), source_language(cfg, main)
    total = media.duration(source)
    rows = [{"index": s["index"], "start": s["start"], "end": s["end"], "text": s["text"], "translation": s["text"]}
            for s in json.loads((src / "segments.json").read_text(encoding="utf-8")) if s["start"] < total]
    (dst / "language.txt").write_text(languages.ORIGINAL, encoding="utf-8")
    (dst / "segments.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    output = out / f"{source.stem}.{languages.ORIGINAL}.mp4"
    media.to_mp4(source, output)
    text = srt.write_srt([Segment.from_dict(r) for r in rows])
    for file in (output.with_suffix(".srt"), out / "source.srt"):
        file.write_text(text, encoding="utf-8")
    (out / "CREDITS.txt").write_text(rights.credits(spoken or "", kept=True), encoding="utf-8")
    took = round(time.time() - started, 1)
    (out / "report.json").write_text(json.dumps(
        {"video": source.name, "output": output.name, "language": languages.ORIGINAL, "spoken_language": spoken, "rights": rights.to_dict(),
         "duration_seconds": round(total, 2), "segments": len(rows), "sped_up": 0, "truncated": [], "untranslated": [], "speakers": {},
         "background": "original", "stage_seconds": {}, "output_bytes": output.stat().st_size, "elapsed_seconds": took},
        ensure_ascii=False, indent=2), encoding="utf-8")


def spoken(video: dict) -> str:
    """The language heard in a version; empty when it is an original in an unknown one."""
    if video["target"] != languages.ORIGINAL:
        return video["target"] or languages.MAIN
    return json.loads((Path(video["out_dir"]) / "report.json").read_text(encoding="utf-8"))["spoken_language"] or ""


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
    """Queue another version of ``video`` and return the new version's id."""
    kept = target == languages.ORIGINAL
    label = languages.VERSIONS[target] if kept else languages.get(target).label
    if video["parent"] or target == languages.MAIN:
        raise VietdubError("Chỉ tạo bản khác từ bản tiếng Việt.")
    if video["state"] not in (*CHECKED, "CHECKING"):
        raise VietdubError("Cần có bản tiếng Việt đã qua bước kiểm tra trước khi tạo bản khác.")
    if kept and video["source"] == CREATED:
        raise VietdubError("Video do máy tự tạo: bản tiếng Việt chính là bản gốc.")
    if not kept and cfg.dubbing["translator"] == "none":
        raise VietdubError(f"Cần bộ dịch để tạo bản {label}; đặt translator trong [dubbing].")
    if not kept and cfg.dubbing["tts"] == "piper":
        raise VietdubError(f"Giọng Piper đang dùng là tiếng Việt, không đọc được {label}. Đặt tts = \"edge\".")
    if video["license"] == "licensed" and not confirmed:
        raise VietdubError(f"Video dùng theo văn bản cho phép: cần xác nhận văn bản đó bao gồm cả bản {label}.")
    if not kept and source_language(cfg, video) == target:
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
    from . import clips, planned

    chosen = options.load(cfg, store)["languages"]
    wanted = [] if video["parent"] else [x for x, o in chosen.items() if o["make"] and x != languages.MAIN
                                       and not (x == languages.ORIGINAL and video["source"] == CREATED)]
    folders = ["shorts"] if chosen[video["target"] or languages.MAIN]["shorts"] > 0 or planned.load(store, video["id"]) else []
    folders += [clips.FOLDER] if clips.wanted(store, video["target"]) else []
    cut = bool(folders)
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
            notes.append(f"Đã xếp hàng bản {languages.VERSIONS[target]}.")
        except VietdubError as exc:
            notes.append(str(exc))
    if cut and video["shorts"] not in ("QUEUED", "RUNNING"):
        out = Path(video["out_dir"])
        report = json.loads((out / "report.json").read_text(encoding="utf-8")) if (out / "report.json").exists() else None
        made = [shorts.load(out / f, out / report["output"]) for f in folders] if report else []
        if any(m is None or m["stale"] for m in made):  # new, or exported again since
            fields = {"shorts": "QUEUED", "shorts_error": None}
            notes.append("Đã xếp hàng cắt Short.")
    return fields, notes
