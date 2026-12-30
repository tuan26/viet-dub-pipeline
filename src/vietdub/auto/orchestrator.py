"""One pass of the unattended flow: discover -> download -> dub -> check.

Each video moves through the states in store.py. A step that fails for a passing reason
(network, a service not answering, not enough disk or memory right now) is retried later
with a growing delay; any other failure stops that video and is shown to the user.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import socket
import threading
import time
import traceback
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import languages, media
from .. import shorts as shorts_module
from ..ingest import fetch as ingest_fetch
from ..ingest import net
from ..ingest.catalog import Item
from ..models import Segment, TransientError, VietdubError, VoiceBusy
from .. import usage
from ..engines import translate
from ..rights import CREATED, check_rights, rights_of
from . import qc as qc_module
from . import sources as sources_module
from . import clips, creating, describe, narration, options, planned, publishing, versions
from .config import Config, Source, source_from_row, source_to_row
from .store import BACK, Store


VOICE_WAIT = 900  # seconds before asking a busy voice service again


class Defer(Exception):
    """Not a failure: the video waits until ``until`` (budget used up for today)."""

    def __init__(self, until: float, reason: str):
        super().__init__(reason)
        self.until = until


def _item(video: dict) -> Item:
    return Item(id=video["id"], source=video["source"], title=video["title"] or "", page_url=video["page_url"] or "",
                license=video["license"] or "", attribution=video["attribution"] or "", language=video["language"] or "",
                download_url=video["download_url"] or "", permission=video["permission"] or "", path=video["path"] or "")


def _free_ram_gb() -> float | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1e6
    except OSError:
        pass
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def download(cfg: Config, store: Store, video: dict) -> dict:
    limits = cfg.limits
    cfg.library.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(cfg.library).free / 1e9
    if free < limits["min_free_gb"]:
        raise TransientError(f"Đĩa chỉ còn {free:.1f} GB, dưới mức tối thiểu {limits['min_free_gb']} GB.")
    made: dict = {}
    if video["source"] == CREATED:
        def progress(message: str) -> None:
            store.update(video["id"], progress=message[:200])

        made = creating.build(cfg, store, video, progress)
        video = {**video, "path": str(made.pop("path"))}
    item = _item(video)
    local = bool(item.path) and Path(item.path).is_file()
    if local:
        path = Path(item.path)
    else:
        if item.download_url:
            try:
                req = urllib.request.Request(item.download_url, method="HEAD", headers={"User-Agent": net.USER_AGENT})
                size = int(urllib.request.urlopen(req, timeout=30).headers.get("Content-Length") or 0)
            except Exception:
                size = 0  # the server gave no size; the limit is checked again after the download
            if size > limits["max_download_mb"] * 1e6:
                raise VietdubError(f"File {size / 1e6:.0f} MB vượt giới hạn {limits['max_download_mb']} MB.")
        path = ingest_fetch.fetch_item(item, cfg.library)
    try:
        if path.stat().st_size > limits["max_download_mb"] * 1e6:
            raise VietdubError(f"File {path.stat().st_size / 1e6:.0f} MB vượt giới hạn {limits['max_download_mb']} MB.")
        seconds = media.duration(path)
        if seconds > limits["max_video_minutes"] * 60:
            raise VietdubError(f"Video dài {seconds / 60:.1f} phút, vượt giới hạn {limits['max_video_minutes']} phút.")
        digest = _sha256(path)
    except VietdubError:
        if not local:
            path.unlink(missing_ok=True)
        raise
    # a version in another language has the same picture as its main video on purpose
    twin = None if video["parent"] else store.by_hash(digest, video["id"])
    if twin:
        if not local:
            path.unlink(missing_ok=True)
        return {"state": "DUPLICATE", "content_hash": digest, "duration": seconds, "error": f"Trùng nội dung với {twin['id']}"}
    return {"state": "DOWNLOADED", "content_hash": digest, "duration": seconds, "path": str(path), "download_url": item.download_url} | made


def dub(cfg: Config, store: Store, video: dict) -> dict:
    from .. import cli, pipeline

    if video["target"] == languages.ORIGINAL:  # nothing to dub, so no daily minutes are used
        out_dir = cfg.library / "dubbed" / f"{_item(store.get(video['parent'])).slug()}.{languages.ORIGINAL}"
        versions.keep_original(cfg, store, video, out_dir, rights_of(video))
        return {"state": "DUBBED", "out_dir": str(out_dir)}
    limits = cfg.limits
    ram = _free_ram_gb()
    if ram is not None and ram < limits["min_free_ram_gb"]:
        raise TransientError(f"RAM trống {ram:.1f} GB, dưới mức tối thiểu {limits['min_free_ram_gb']} GB.")
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    used = store.minutes_dubbed_since(midnight)
    minutes = (video["duration"] or 0) / 60
    if used + minutes > limits["daily_minutes"]:
        raise Defer(midnight + 86400, f"Hết hạn mức hôm nay ({used:.0f}/{limits['daily_minutes']:.0f} phút); chờ sang ngày mai.")
    rights = rights_of(video)
    args = argparse.Namespace(**{k: (Path(v) if k in ("glossary", "speaker_model") and v else v) for k, v in cfg.dubbing.items()})
    if rights.created:  # the narration is ready: nothing to recognise, separate or tell apart
        args.separate, args.speakers, args.force = False, None, False
    out_dir = cfg.library / "dubbed" / _item(video).slug()
    args.to = video["target"] or "vi"
    if args.to == "vi":
        args.voice = narration.of(cfg, store, video)
    if video["parent"]:
        main = store.get(video["parent"])
        out_dir = out_dir.with_name(f"{_item(main).slug()}.{args.to}")  # slugs are cut short, so name it after the main one
        if main["out_dir"]:
            versions.seed(Path(main["out_dir"]), out_dir, args.to)
    job = cli._job(args, Path(video["path"]), out_dir, rights, None, args.lang or cli._language(video["language"] or ""))
    def progress(message: str) -> None:
        try:
            store.update(video["id"], progress=message.strip()[:200])
        except Exception:
            pass  # progress is only for display; a database hiccup must not stop the dub

    job.log = progress
    started = time.time()
    pipeline.run(job)
    store.log(video["id"], "dub", "done", f"Lồng tiếng xong trong {time.time() - started:.0f}s", seconds=video["duration"])
    return {"state": "DUBBED", "out_dir": str(out_dir)}


def check(cfg: Config, store: Store, video: dict) -> dict:
    result = qc_module.check(Path(video["out_dir"]), cfg.qc)
    publishing.write_title(cfg, store, video)
    creating.describe_story(store, video)
    describe.prepare(cfg, store, video, long=True)
    fields, notes = versions.chain(cfg, store, video)
    for text in notes:
        store.log(video["id"], "chain", "info", text)
    return fields | {"state": result["status"], "qc": {"status": result["status"], "reasons": result["reasons"],
                                               "critical": result["critical"], "warnings": result["warnings"]}}


def cut_shorts(cfg: Config, store: Store, video: dict) -> int:
    """Shorts of a dubbed video, in the language of that dub."""
    from ..engines.translate import ChatConfig

    out = Path(video["out_dir"] or "")
    if not video["out_dir"] or not (out / "report.json").is_file():
        raise VietdubError("Video này chưa có bản lồng tiếng để cắt.")
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    lines = [Segment.from_dict(d) for d in json.loads((out / "work" / "segments.json").read_text(encoding="utf-8"))]
    lines = [s for s in lines if any(c.isalnum() for c in s.translation)]  # the others are silent in the dub
    d, chat = cfg.dubbing, None
    if d["translator"] != "none":
        chat = ChatConfig.from_preset(d["translator"], d["model"], d["base_url"]).chat

    def progress(message: str) -> None:
        try:
            store.update(video["id"], progress=message[:200])
        except Exception:
            pass

    # someone may ask for shorts by hand where none are cut automatically: then the configured number applies
    count, for_tiktok = options.of(cfg, store, video["target"])["shorts"], clips.wanted(store, video["target"])
    # the confirmation for a written permission was required when the job was queued
    made, story, plan = 0, creating.story_of(store, video), planned.load(store, video["id"])
    if count or plan or not for_tiktok:
        marked = story.shorts[:None if plan else count or cfg.shorts["count"]] if story else None
        made = len(shorts_module.make(out / report["output"], lines, out / "shorts",
                                      rights_of(video), {**cfg.shorts, "count": count or cfg.shorts["count"]}, chat,
                                      cut_confirmed=True, log=progress, target=versions.spoken(video), marked=marked))
    if for_tiktok:
        progress("Cắt clip TikTok")
        made += clips.cut(cfg, store, video, out / report["output"], lines, rights_of(video), chat, progress)
    progress("Viết mô tả và thẻ cho Short")
    creating.describe_story(store, video)
    describe.prepare(cfg, store, video, long=False)
    return made


@dataclass
class Steps:
    discover: Callable = sources_module.discover
    download: Callable = download
    dub: Callable = dub
    check: Callable = check
    shorts: Callable = cut_shorts
    publish: Callable = publishing.send


def import_sources(cfg: Config, store: Store) -> int:
    """pipeline.toml only seeds the source list: a source already in the database (even one
    deleted in the dashboard) is left as it is, so dashboard edits win."""
    return sum(store.upsert_source(source_to_row(s), "toml", replace=False) for s in cfg.sources)


def active_sources(cfg: Config, store: Store, write: bool = True) -> list[Source]:
    if write:
        import_sources(cfg, store)
        return [source_from_row(r) for r in store.source_rows() if r["enabled"] and r["type"]]
    known = {r["name"] for r in store.source_rows(include_deleted=True)}
    return ([source_from_row(r) for r in store.source_rows() if r["enabled"] and r["type"]]
            + [s for s in cfg.sources if s.name not in known])


def discover(cfg: Config, store: Store, steps: Steps, dry_run: bool, log: Callable[[str], None]) -> dict:
    counts = {"new": 0, "awaiting_rights": 0, "known": 0, "bad_licence": 0, "source_errors": 0}
    for source in active_sources(cfg, store, write=not dry_run):
        if not dry_run and not store.claim_source(source.name, source.interval_minutes):
            continue  # not due yet, or another worker is checking it
        try:
            items = steps.discover(source)
        except VietdubError as exc:
            counts["source_errors"] += 1
            log(f"Nguồn {source.name}: lỗi — {exc}")
            if not dry_run:
                store.source_checked(source.name, 0, str(exc))
                store.log(None, "discover", "error", f"{source.name}: {exc}")
            continue
        new = 0
        for item in items:
            try:
                check_rights(item.license, item.page_url, item.attribution)
            except VietdubError as exc:
                counts["bad_licence"] += 1
                log(f"  bỏ {item.id}: {exc}")
                continue
            verified = source.rights == "verified"
            basis = (f"nguồn đã xác minh ({source.evidence.name if source.evidence else 'tự sở hữu'})" if verified
                     else "chờ duyệt: quyền sử dụng chưa được xác minh")
            row = {"id": item.id, "source": source.name, "title": item.title, "page_url": item.page_url,
                   "download_url": item.download_url, "license": item.license, "attribution": item.attribution,
                   "language": item.language, "permission": item.permission, "path": item.path,
                   "rights_basis": basis, "state": "APPROVED" if verified else "AWAITING_RIGHTS"}
            if dry_run:
                log(f"  [chạy thử] {row['state']:15s} {item.id}  [{item.license}]  {item.title}")
                continue
            if store.add(row):
                new += 1
                counts["new"] += 1
                counts["awaiting_rights"] += not verified
                store.log(item.id, "discover", "info", f"Mới từ nguồn {source.name}: {basis}")
            else:
                counts["known"] += 1
        if not dry_run:
            store.source_checked(source.name, new, None)
        log(f"Nguồn {source.name}: {len(items)} video, {new} mới")
    return counts


def _attempt(cfg: Config, store: Store, video: dict, waiting_state: str, stage: str, fn: Callable, log) -> str:
    started = time.time()
    try:
        with usage.video(video["id"]):
            fields = fn(cfg, store, video)
        state = fields.pop("state")
        store.release(video["id"], state, error=fields.pop("error", None), **fields)
        store.log(video["id"], stage, "info", f"→ {state} [{video.get('locked_by') or ''}]", time.time() - started)
        return state
    except (KeyboardInterrupt, SystemExit):
        # stopped from outside: the video goes back to its queue, its work folder is kept
        store.release(video["id"], waiting_state)
        store.log(video["id"], stage, "warning", "Worker dừng giữa chừng; video trở lại hàng đợi")
        raise
    except Defer as wait:
        store.release(video["id"], waiting_state, next_attempt_at=wait.until, error=str(wait))
        store.log(video["id"], stage, "info", str(wait))
        return waiting_state
    except VoiceBusy as exc:
        # The sentences already read are kept, so every new try gets further. Not counted as a failure.
        store.release(video["id"], waiting_state, next_attempt_at=time.time() + VOICE_WAIT, error=f"Tự thử lại sau {VOICE_WAIT // 60} phút. {exc}")
        store.log(video["id"], stage, "warning", f"Chờ giọng đọc, tự thử lại sau {VOICE_WAIT // 60} phút: {exc}", time.time() - started)
        log(f"  {video['id']}: chờ giọng đọc, tự thử lại sau {VOICE_WAIT // 60} phút")
        return waiting_state
    except Exception as exc:
        permanent = isinstance(exc, VietdubError) and not isinstance(exc, TransientError)
        detail = str(exc) if isinstance(exc, VietdubError) else "".join(traceback.format_exception_only(type(exc), exc)).strip()
        attempts = video["attempts"] + 1
        if permanent or attempts >= cfg.limits["max_attempts"]:
            store.release(video["id"], "FAILED", attempts=attempts, error=detail)
            store.log(video["id"], stage, "error", f"Dừng hẳn sau {attempts} lần [{video.get('locked_by') or ''}]: {detail}", time.time() - started)
            log(f"  {video['id']}: FAILED — {detail}")
            return "FAILED"
        delay = cfg.limits["retry_minutes"] * 60 * 2 ** (attempts - 1)
        store.release(video["id"], waiting_state, attempts=attempts, next_attempt_at=time.time() + delay, error=detail)
        store.log(video["id"], stage, "warning", f"Lỗi lần {attempts} [{video.get('locked_by') or ''}], thử lại sau {delay:.0f}s: {detail}", time.time() - started)
        log(f"  {video['id']}: lỗi lần {attempts}, sẽ thử lại — {detail}")
        return waiting_state


def run_shorts(cfg: Config, store: Store, worker: str, steps: Steps, log, beat: "Heartbeat | None" = None) -> bool:
    """Make the shorts of one queued video. A failure is shown on the video and leaves its
    dub alone. False when nothing is waiting."""
    video = store.claim_shorts(worker)
    if not video:
        return False
    if beat:
        beat.status, beat.video_id, beat.stage = "busy", video["id"], "shorts"
        store.worker_beat(worker, os.getpid(), socket.gethostname(), "busy", video["id"], "shorts")
    log(f"shorts: {video['id']}")
    started = time.time()
    try:
        with usage.video(video["id"]):
            made = steps.shorts(cfg, store, video)
        store.finish_shorts(video["id"], "DONE")
        store.log(video["id"], "shorts", "info", f"Đã cắt {made} video ngắn [{worker}]", time.time() - started)
        if planned.load(store, video["id"]) and store.get(video["id"])["state"] == "READY":  # approved before they were cut
            planned.schedule(cfg, store, video["id"])
    except (KeyboardInterrupt, SystemExit):
        store.finish_shorts(video["id"], "QUEUED")
        raise
    except Exception as exc:
        detail = str(exc) if isinstance(exc, VietdubError) else f"{type(exc).__name__}: {exc}"
        store.finish_shorts(video["id"], "FAILED", detail)
        store.log(video["id"], "shorts", "error", f"Không cắt được Short: {detail}", time.time() - started)
        log(f"  {video['id']}: cắt Short lỗi — {detail}")
    finally:
        if beat:
            beat.status, beat.video_id, beat.stage = "idle", None, None
    return True


def run_upload(cfg: Config, store: Store, worker: str, steps: Steps, log, beat: "Heartbeat") -> bool:
    def started(row: dict) -> None:
        beat.status, beat.video_id, beat.stage = "busy", row["video_id"], "publish"
        store.worker_beat(worker, os.getpid(), socket.gethostname(), "busy", row["video_id"], "publish")

    try:
        return publishing.run_next(cfg, store, worker, steps.publish, log, started)
    finally:
        beat.status, beat.video_id, beat.stage = "idle", None, None


def run_once(cfg: Config, store: Store, worker: str = "worker-1", dry_run: bool = False,
             steps: Steps | None = None, log: Callable[[str], None] = print) -> dict:
    translate.on_switch = lambda message: store.log(None, "ai", "warning", message)
    usage.sink = store.add_usage
    steps = steps or Steps()
    summary = {"recovered": 0, "processed": 0, "states": {}}
    if not dry_run:
        summary["recovered"] = len(store.recover_stale(cfg.limits["stale_minutes"] * 60))
    summary["discover"] = discover(cfg, store, steps, dry_run, log)
    if dry_run:
        return summary
    creating.when_idle(cfg, store)
    budget = cfg.limits["max_items_per_run"]
    stages = (("APPROVED", "download", steps.download), ("DOWNLOADED", "dub", steps.dub), ("DUBBED", "check", steps.check))
    done = dict.fromkeys(("download", "dub", "check"), 0)
    # twice: checking a video may queue its other languages, which are finished in the same round
    for waiting, stage, fn in stages * 2:
        while done[stage] < budget and (video := store.claim(waiting, worker)):
            log(f"{stage}: {video['id']}")
            state = _attempt(cfg, store, video, waiting, stage, fn, log)
            summary["states"][state] = summary["states"].get(state, 0) + 1
            summary["processed"] += 1
            done[stage] += 1
    summary["shorts"] = 0
    while summary["shorts"] < budget and run_shorts(cfg, store, worker, steps, log):
        summary["shorts"] += 1
    summary["published"] = 0
    while summary["published"] < budget and publishing.run_next(cfg, store, worker, steps.publish, log):
        summary["published"] += 1
    return summary


STAGES = (("DUBBED", "check", "check"), ("DOWNLOADED", "dub", "dub"), ("APPROVED", "download", "download"))


class Heartbeat(threading.Thread):
    """Keeps the worker row and the claimed video's lock fresh while a long step runs, on
    its own connection. A worker that dies stops beating and its video is recovered."""

    def __init__(self, url: str, name: str, every: float):
        super().__init__(daemon=True)
        self.url, self.name, self.every = url, name, every
        self.video_id: str | None = None
        self.stage: str | None = None
        self.status = "idle"
        self._stop = threading.Event()

    def run(self) -> None:
        store = None
        while not self._stop.wait(self.every):
            try:
                store = store or Store(self.url)
                store.worker_beat(self.name, os.getpid(), socket.gethostname(), self.status, self.video_id, self.stage)
                if self.video_id:
                    store.touch(self.video_id, self.name)
            except Exception:
                store = None  # database unreachable for now; try again on the next beat

    def stop(self) -> None:
        self._stop.set()


def work(cfg: Config, store: Store, name: str, steps: Steps | None = None, max_cycles: int | None = None,
         log: Callable[[str], None] = print) -> None:
    """Run until stopped: check due sources, then take one job at a time (finishing work
    first: checks, then dubbing, then downloads). SIGTERM finishes cleanly: the current
    video goes back to its queue and is resumed by the next worker."""
    translate.on_switch = lambda message: store.log(None, "ai", "warning", message)
    usage.sink = store.add_usage
    steps = steps or Steps()
    srv = cfg.server
    beat = Heartbeat(store.url, name, srv["heartbeat_seconds"])
    store.worker_beat(name, os.getpid(), socket.gethostname(), "idle", started=True)
    beat.start()

    def stop(signum, frame):
        # one stop request is enough; a second one must not interrupt the clean-up below
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
    except ValueError:
        pass  # not the main thread (tests)
    cycles = 0
    held: tuple[str, str] | None = None
    try:
        while max_cycles is None or cycles < max_cycles:
            cycles += 1
            try:
                if store.setting("paused") == "1":
                    beat.status = "paused"
                    store.worker_beat(name, os.getpid(), socket.gethostname(), "paused")
                    time.sleep(srv["poll_seconds"])
                    continue
                for vid in store.recover_stale(cfg.limits["stale_minutes"] * 60):
                    log(f"Khôi phục {vid}")
                discover(cfg, store, steps, False, log)
                creating.when_idle(cfg, store)
                video = None
                for waiting, stage, fn_name in STAGES:
                    video = store.claim(waiting, name)
                    if video:
                        break
                if not video and (run_shorts(cfg, store, name, steps, log, beat) or run_upload(cfg, store, name, steps, log, beat)):
                    continue
                if not video:
                    beat.status, beat.video_id, beat.stage = "idle", None, None
                    store.worker_beat(name, os.getpid(), socket.gethostname(), "idle")
                    time.sleep(srv["poll_seconds"])
                    continue
                beat.status, beat.video_id, beat.stage = "busy", video["id"], stage
                held = (video["id"], waiting)
                store.worker_beat(name, os.getpid(), socket.gethostname(), "busy", video["id"], stage)
                log(f"{stage}: {video['id']}")
                _attempt(cfg, store, video, waiting, stage, getattr(steps, fn_name), log)
                held = None
                beat.status, beat.video_id, beat.stage = "idle", None, None
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception as exc:  # database gone for a moment, a bug in one step: keep the worker alive
                log(f"Lỗi vòng lặp worker: {type(exc).__name__}: {exc}")
                beat.status, beat.video_id, beat.stage = "idle", None, None  # stop vouching for the video
                while held:  # a video this worker took must not stay locked: hand it back once the database answers
                    try:
                        store.release(held[0], held[1])
                        store.log(held[0], "recover", "warning", f"{name} trả video về hàng đợi sau lỗi: {type(exc).__name__}")
                        held = None
                    except Exception:
                        time.sleep(srv["poll_seconds"])
                time.sleep(srv["poll_seconds"])
    except (KeyboardInterrupt, SystemExit):
        log("Worker dừng.")
    finally:
        beat.stop()
        try:
            store.worker_beat(name, os.getpid(), socket.gethostname(), "stopped")
        except Exception:
            pass
