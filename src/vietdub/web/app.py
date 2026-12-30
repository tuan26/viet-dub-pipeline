"""The dashboard. Server-rendered pages (Jinja2) plus two small JSON endpoints for the
review editor; no build step, no JavaScript framework, so it is easy to install and to
maintain. Heavy work never runs in a request: the dashboard only changes state, and the
workers pick it up.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .. import __version__
from ..auto import config as auto_config
from ..auto import qc as qc_module
from ..auto import clips, creating, describe, flow, narration, options, planned, publishing, review_edit, topics, versions
from ..auto.orchestrator import _free_ram_gb, import_sources
from ..auto.store import STATES, Store
from .. import keys, languages, usage
from .. import shorts as shorts_module
from .. import tiktok, youtube
from ..engines import translate, voices
from ..ingest import trends as trends_module
from ..models import VietdubError
from .auth import ROLE_LABELS, ROLES, Throttle, allowed, hash_password, validate_password, verify_password

HERE = Path(__file__).parent
STATE_LABELS = {
    "AWAITING_RIGHTS": "Chờ xác minh quyền", "APPROVED": "Chờ tải", "DOWNLOADING": "Đang tải",
    "DOWNLOADED": "Chờ lồng tiếng", "DUBBING": "Đang lồng tiếng", "DUBBED": "Chờ kiểm tra", "CHECKING": "Đang kiểm tra",
    "QC_PASS": "Đạt kiểm tra — chờ duyệt", "NEEDS_REVIEW": "Cần duyệt", "READY": "Đã duyệt", "REJECTED": "Đã từ chối",
    "DUPLICATE": "Trùng nội dung", "FAILED": "Lỗi", "DELETED": "Đã xoá",
}
UPLOAD_LABELS = {"QUEUED": "Chờ đăng", "RUNNING": "Đang đăng", "DONE": "Đã đăng", "FAILED": "Lỗi", "CANCELLED": "Đã huỷ", "REMOVED": "Đã xoá trên YouTube"}
STATE_GROUP = {
    "AWAITING_RIGHTS": "wait", "APPROVED": "queue", "DOWNLOADED": "queue", "DUBBED": "queue",
    "DOWNLOADING": "busy", "DUBBING": "busy", "CHECKING": "busy", "QC_PASS": "review", "NEEDS_REVIEW": "review",
    "READY": "done", "REJECTED": "off", "DUPLICATE": "off", "DELETED": "off", "FAILED": "error",
}
SOURCE_TYPES = {"folder": "Thư mục trên máy", "manifest": "Danh sách file (TOML)", "channel": "Kênh đã cấp phép (yt-dlp)",
                "archive": "Internet Archive (tìm kiếm)", "commons": "Wikimedia Commons (tìm kiếm)",
                "youtube_cc": "YouTube Creative Commons (tìm kiếm)"}
EDITABLE = ("QC_PASS", "NEEDS_REVIEW", "READY", "REJECTED")
# action: (allowed states, role needed, label)
ACTIONS = {
    "allow": (("AWAITING_RIGHTS",), "admin", "Xác nhận quyền"),
    "deny": (("AWAITING_RIGHTS",), "admin", "Từ chối quyền"),
    "pause": (("AWAITING_RIGHTS", "APPROVED", "DOWNLOADED", "DUBBED", "FAILED", "DOWNLOADING", "DUBBING", "CHECKING"), "reviewer", "Tạm dừng"),
    "resume": (STATES, "reviewer", "Tiếp tục"),
    "retry": (("FAILED",), "reviewer", "Thử lại"),
    "redo": (("QC_PASS", "NEEDS_REVIEW", "READY", "REJECTED", "FAILED"), "reviewer", "Lồng tiếng lại"),
    "recheck": (("QC_PASS", "NEEDS_REVIEW", "READY"), "reviewer", "Chạy lại kiểm tra"),
    "approve": (("QC_PASS", "NEEDS_REVIEW"), "reviewer", "Duyệt bản cuối"),
    "reject": (("QC_PASS", "NEEDS_REVIEW", "READY"), "reviewer", "Từ chối bản cuối"),
    "delete": (tuple(s for s in STATES if s not in ("DOWNLOADING", "DUBBING", "CHECKING", "DELETED")), "admin", "Xoá"),
}


def _ts(value) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(value)) if value else ""


def _ago(value) -> str:
    if not value:
        return ""
    s = int(time.time() - value)
    return f"{s}s trước" if s < 90 else f"{s // 60} phút trước" if s < 5400 else f"{s // 3600} giờ trước" if s < 172800 else _ts(value)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _slug(text: str) -> str:
    return re.sub(r"[^\w.-]+", "_", text)[:60] or "x"


def create_app(config_path: Path) -> Starlette:
    cfg = auto_config.load(Path(config_path))
    local = threading.local()

    def db() -> Store:
        if getattr(local, "store", None) is None:
            local.store = Store(cfg.database)
        return local.store

    boot = db()
    import_sources(cfg, boot)
    usage.sink = lambda *row: db().add_usage(*row)
    secret = boot.setting("secret_key")
    throttle = Throttle()
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.filters.update(ts=_ts, ago=_ago, minutes=lambda s: f"{(s or 0) / 60:.1f}",
                                 secs=lambda s: f"{s:.0f}s" if s is not None else "")
    templates.env.globals.update(STATE_LABELS=STATE_LABELS, STATE_GROUP=STATE_GROUP, ROLE_LABELS=ROLE_LABELS,
                                 SOURCE_TYPES=SOURCE_TYPES, QC_LABELS=qc_module.LABELS, LINE_FLAGS=qc_module.LINE_FLAGS,
                                 version=__version__, allowed=allowed, VERSIONS=languages.VERSIONS, ORIGINAL=languages.ORIGINAL, ACTIONS=ACTIONS)

    def cutting(video_id: str) -> bool:
        """Its files are being read right now, so they must not be replaced or removed."""
        return db().get(video_id)["shorts"] == "RUNNING" or db().uploading(video_id)

    def money(usd: float, unpriced: int = 0) -> str:
        """An amount for people: dong first, dollars for comparing with the bill."""
        dong = usd * cfg.cost["usd_vnd"]
        text = "0đ" if not usd else "dưới 1đ" if dong < 1 else f"{dong:,.0f}đ".replace(",", ".") + f" (${usd:.4f})"
        return text if not unpriced else f"{text} + {unpriced} lần gọi chưa có giá" if usd else f"{unpriced} lần gọi chưa có giá"

    templates.env.filters["money"] = money
    templates.env.filters["when"] = lambda t: time.strftime("%H:%M %d/%m", time.localtime(t))
    templates.env.filters["cap"] = _cap

    # --- request helpers
    def user_of(request: Request) -> dict | None:
        name = request.session.get("user")
        if not name:
            return None
        u = db().user(name)
        return u if u and not u["disabled"] else None

    def flash(request: Request, message: str, kind: str = "ok") -> None:
        request.session["flash"] = [*request.session.get("flash", []), [kind, message]]  # assigned, so the session notices

    def render(request: Request, name: str, status: int = 200, **ctx) -> Response:
        u = user_of(request)
        messages = request.session.pop("flash", [])
        paused = db().setting("paused") == "1"
        return templates.TemplateResponse(request, name, {"user": u, "csrf": request.session.get("csrf", ""),
                                                          "messages": messages, "system_paused": paused, **ctx},
                                          status_code=status)

    def guard(role: str):
        """Decorator: login required, at least ``role``; POST requests must carry the CSRF token."""
        def wrap(fn):
            async def endpoint(request: Request):
                u = user_of(request)
                if u is None:
                    if request.url.path.startswith("/api/") or request.headers.get("accept", "").startswith("application/json"):
                        return JSONResponse({"error": "Cần đăng nhập."}, status_code=401)
                    return RedirectResponse(f"/login?next={request.url.path}", status_code=303)
                if not allowed(u["role"], role):
                    return render(request, "error.html", 403, message="Tài khoản của bạn không có quyền làm việc này.")
                if request.method == "POST":
                    token = request.headers.get("x-csrf")
                    if token is None and request.headers.get("content-type", "").startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
                        token = (await request.form()).get("csrf")
                    if not token or not secrets.compare_digest(str(token), request.session.get("csrf", "")):
                        return render(request, "error.html", 403, message="Phiên làm việc hết hạn hoặc yêu cầu không hợp lệ. Hãy tải lại trang.")
                request.state.user = u
                return await fn(request)
            return endpoint
        return wrap

    def video_or_404(video_id: str) -> dict | None:
        try:
            return db().get(video_id)
        except VietdubError:
            return None

    # --- login
    async def login(request: Request):
        if not db().users():
            return RedirectResponse("/setup", status_code=303)
        if request.method == "GET":
            return render(request, "login.html", next=request.query_params.get("next", "/"))
        form = await request.form()
        name, password = str(form.get("username", "")).strip(), str(form.get("password", ""))
        nxt = str(form.get("next", "/"))
        nxt = nxt if nxt.startswith("/") and not nxt.startswith("//") else "/"
        key = f"{name}|{request.client.host if request.client else ''}"
        wait = throttle.blocked(key)
        if wait:
            return render(request, "login.html", 429, next=nxt, error=f"Sai quá nhiều lần. Thử lại sau {wait:.0f} giây.")
        u = db().user(name)
        ok = u is not None and not u["disabled"] and await run_in_threadpool(verify_password, password, u["password_hash"])
        if not ok:
            throttle.fail(key)
            return render(request, "login.html", 401, next=nxt, error="Sai tên đăng nhập hoặc mật khẩu.")
        throttle.ok(key)
        request.session.clear()
        request.session.update(user=name, csrf=secrets.token_urlsafe(24))
        db().set_user(name, last_login=time.time())
        return RedirectResponse(nxt, status_code=303)

    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    async def setup(request: Request):
        """The very first account. Available only while the database has no account."""
        if db().users():
            return RedirectResponse("/login", status_code=303)
        if request.method == "GET":
            return render(request, "setup.html")
        form = await request.form()
        name, password = str(form.get("username", "")).strip(), str(form.get("password", ""))
        try:
            if not re.fullmatch(r"[\w.\-]{3,30}", name):
                raise VietdubError("Tên đăng nhập 3–30 ký tự: chữ, số, . _ -")
            validate_password(password)
            if password != form.get("password2"):
                raise VietdubError("Hai lần nhập mật khẩu không khớp.")
        except VietdubError as exc:
            return render(request, "setup.html", 400, error=str(exc), username=name)
        db().add_user(name, await run_in_threadpool(hash_password, password), "admin")
        db().log(None, "human", "info", f"Tạo tài khoản quản trị đầu tiên '{name}'", username=name)
        request.session.clear()
        request.session.update(user=name, csrf=secrets.token_urlsafe(24))
        return RedirectResponse("/", status_code=303)

    # --- dashboard
    def resources() -> dict:
        disk = shutil.disk_usage(cfg.library if cfg.library.exists() else cfg.library.parent)
        try:
            load = os.getloadavg()[0]
        except OSError:
            load = None
        return {"disk_free_gb": disk.free / 1e9, "disk_total_gb": disk.total / 1e9, "ram_free_gb": _free_ram_gb(),
                "load": load, "cpus": os.cpu_count(), "limits": cfg.limits}

    def worker_rows() -> list[dict]:
        rows = db().workers()
        limit = cfg.server["heartbeat_seconds"] * 3 + cfg.server["poll_seconds"] + 30
        for w in rows:
            w["alive"] = w["status"] != "stopped" and time.time() - (w["last_seen"] or 0) < limit
        return rows

    @guard("viewer")
    async def dashboard(request: Request):
        store = db()
        return render(request, "dashboard.html", stats=store.stats(), res=resources(), workers=worker_rows(),
                      sources=store.source_rows(), events=store.events(limit=25), now=time.time())

    @guard("viewer")
    async def flow_page(request: Request):
        spent = {(r["step"], bool(r["version"])): r for r in db().usage_by_step(time.time() - 30 * 86400)}
        rows = flow.stages(cfg, db())
        for r in rows:
            mine = [spent[k] for k in r["paid"] if k in spent]
            r["money"], r["unpriced"] = sum(x["cost"] for x in mine), sum(x["unpriced"] for x in mine)
        return render(request, "flow.html", rows=rows, MODES=flow.MODES, rate=cfg.cost["usd_vnd"],
                      total=sum(x["cost"] for x in spent.values()), unpriced=sum(x["unpriced"] for x in spent.values()),
                      check_calls=sum(x["calls"] for k, x in spent.items() if k[0] == "check"))

    @guard("viewer")
    async def api_status(request: Request):
        store = db()
        return JSONResponse({"stats": store.stats(), "workers": worker_rows(), "paused": store.setting("paused") == "1"})

    @guard("admin")
    async def system(request: Request):
        form = await request.form()
        action = form.get("action")
        if action in ("pause", "resume"):
            db().set_setting("paused", "1" if action == "pause" else "0")
            db().log(None, "human", "info", "Tạm dừng toàn hệ thống" if action == "pause" else "Tiếp tục toàn hệ thống",
                     username=request.state.user["username"])
            flash(request, "Đã tạm dừng: worker sẽ không nhận việc mới." if action == "pause" else "Hệ thống tiếp tục chạy.")
        return RedirectResponse(form.get("back") or "/", status_code=303)

    # --- videos
    @guard("viewer")
    async def videos(request: Request):
        state, q, source = (request.query_params.get(k, "") for k in ("state", "q", "source"))
        group = request.query_params.get("group", "")
        rows = [v for v in db().videos() if (not state or v["state"] == state) and (not source or v["source"] == source)
                and (not group or STATE_GROUP.get(v["state"]) == group)
                and (not q or q.lower() in (v["title"] or "").lower() or q.lower() in v["id"].lower())
                and (state == "DELETED" or v["state"] != "DELETED")]
        for v in rows:
            v["qc_summary"] = json.loads(v["qc"]) if v["qc"] else {}
        return render(request, "videos.html", videos=rows, state=state, q=q, source=source, group=group,
                      minutes=creating.choices(cfg, db())["minutes"], lengths=lengths(),
                      sources=[s["name"] for s in db().source_rows()])

    def family(v: dict) -> list[dict]:
        """The main video and its versions in other languages, from any one of them."""
        store = db()
        main = store.get(v["parent"]) if v["parent"] else v
        return [main, *store.versions(main["id"])]

    def outputs(v: dict) -> dict:
        """What can be downloaded for one version right now."""
        out = Path(v["out_dir"] or "")
        files = {"id": v["id"], "target": v["target"] or languages.MAIN, "state": v["state"], "shorts": v["shorts"], "clips": [],
                 "dubbed": False, "original": bool(v["path"]) and Path(v["path"]).is_file(), "source_srt": False}
        if v["out_dir"] and (out / "report.json").exists():
            output = out / json.loads((out / "report.json").read_text(encoding="utf-8"))["output"]
            files["dubbed"] = output.exists()
            files["source_srt"] = (out / "source.srt").exists()
            files["clips"] = (shorts_module.load(out / "shorts", output) or {}).get("shorts", [])
        return files

    @guard("viewer")
    async def video(request: Request):
        v = video_or_404(request.query_params.get("id", ""))
        if v is None:
            return render(request, "error.html", 404, message="Không có video này.")
        out = Path(v["out_dir"]) if v["out_dir"] else None
        qc = json.loads((out / "qc.json").read_text(encoding="utf-8")) if out and (out / "qc.json").exists() else None
        report = json.loads((out / "report.json").read_text(encoding="utf-8")) if out and (out / "report.json").exists() else None
        made = shorts_module.load(out / "shorts", out / report["output"]) if report else None
        spent = [{**r, "label": usage.STEPS.get(r["step"], r["step"]), "target": x["target"] or languages.MAIN}
                 for x in family(v) for r in db().usage(x["id"])]
        return render(request, "video.html", tiktok=clips.options(db()), tiktok_wanted=clips.wanted(db(), v["target"]),
                      tiktok_account=tiktok.account(cfg.library), clips=clips.items(db(), v) if v["state"] in ("QC_PASS", "NEEDS_REVIEW", "READY") else [], versions=[outputs(x) for x in family(v)], v=v, spent=spent, AI=translate.LABELS,
                      publishable=publishing.items(db(), v) if v["state"] in ("QC_PASS", "NEEDS_REVIEW", "READY") else [], publish_mode=options.of(cfg, db(), v["target"])["publish"], channels=youtube.channels(cfg.library),
                      channel=publishing.channel_for(cfg.library, v["target"]), PRIVACY=youtube.PRIVACY, defaults={**cfg.youtube, "synthetic": publishing.synthetic_default(cfg, v)}, qc=qc, report=report, events=db().events(v["id"], 200),
                      edits=db().edits(v["id"], 200), shorts=made, has_output=bool(report and (out / report["output"]).exists()))

    @guard("viewer")
    async def video_action(request: Request):
        form = await request.form()
        u = request.state.user
        v = video_or_404(str(form.get("id", "")))
        action = str(form.get("action", ""))
        back = f"/video?id={v['id']}" if v else "/videos"
        if v is None or action not in ACTIONS:
            flash(request, "Yêu cầu không hợp lệ.", "error")
            return RedirectResponse("/videos", status_code=303)
        states, role, label = ACTIONS[action]
        if not allowed(u["role"], role):
            flash(request, f"Cần quyền {ROLE_LABELS[role]} để {label.lower()}.", "error")
            return RedirectResponse(back, status_code=303)
        if v["state"] not in states:
            flash(request, f"Không thể {label.lower()} khi video đang ở trạng thái “{STATE_LABELS[v['state']]}”.", "error")
            return RedirectResponse(back, status_code=303)
        note = str(form.get("note", "")).strip()
        store = db()
        try:
            if action in ("redo", "delete") and cutting(v["id"]):
                raise VietdubError("Đang cắt Short hoặc đăng video này; hãy chờ xong rồi làm lại.")
            if action in ("allow", "approve") and not note:
                raise VietdubError("Cần ghi chú căn cứ duyệt (ai duyệt, dựa trên gì).")
            if action == "approve":
                qc = json.loads(v["qc"]) if v["qc"] else {}
                if qc.get("critical") and form.get("override") != "1":
                    raise VietdubError("Bản này còn lỗi nghiêm trọng. Đánh dấu “Tôi đã kiểm tra các lỗi nghiêm trọng” nếu vẫn muốn duyệt.")
                store.release(v["id"], "READY")
            elif action == "allow":
                store.release(v["id"], "APPROVED", rights_basis=f"Xác nhận bởi {u['username']}: {note}")
            elif action in ("deny", "reject"):
                store.release(v["id"], "REJECTED")
            elif action == "pause":
                store.update(v["id"], paused=1)
            elif action == "resume":
                store.update(v["id"], paused=0)
            elif action == "retry":
                target = "DOWNLOADED" if v["path"] and Path(v["path"]).exists() else "APPROVED"
                store.release(v["id"], target, attempts=0, next_attempt_at=0, error=None, paused=0)
            elif action == "redo":
                store.release(v["id"], "DOWNLOADED", attempts=0, next_attempt_at=0, error=None, qc=None, paused=0)
            elif action == "recheck":
                store.release(v["id"], "DUBBED", attempts=0, next_attempt_at=0, error=None, paused=0)
            elif action == "delete":
                removed = []
                for target in (v["out_dir"], v["path"]):
                    if not target or (target == v["path"] and store.path_shared(v["id"], target)):
                        continue  # nothing to remove, or another language version still needs the file
                    p = Path(target).resolve()
                    if cfg.library in p.parents and p.exists():  # only files the system made itself
                        shutil.rmtree(p) if p.is_dir() else p.unlink()
                        removed.append(p.name)
                # the row stays so the same video is not downloaded again
                store.release(v["id"], "DELETED", out_dir=None, qc=None, path=None if removed else v["path"])
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse(back, status_code=303)
        store.log(v["id"], "human", "info", f"{label}" + (f": {note}" if note else ""), username=u["username"])
        flash(request, f"Đã {label.lower()}.")
        for step in (publishing, clips) if action == "approve" else ():
            if message := step.after_approval(cfg, store, v["id"], u["username"]):
                flash(request, message)
        return RedirectResponse(back, status_code=303)

    # --- review
    @guard("viewer")
    async def review(request: Request):
        v = video_or_404(request.query_params.get("id", ""))
        if v is None or not v["out_dir"] or not (Path(v["out_dir"]) / "work" / "segments.json").exists():
            return render(request, "error.html", 404, message="Video này chưa có bản lồng tiếng để duyệt.")
        if v["target"] == languages.ORIGINAL:  # no translation or voices to correct
            return RedirectResponse(f"/video?id={quote(v['id'], safe='')}", status_code=303)
        out = Path(v["out_dir"])
        data = await run_in_threadpool(review_edit.load, out)
        report = data["report"]
        version = int((out / report["output"]).stat().st_mtime) if report.get("output") and (out / report["output"]).exists() else 0
        can_edit = allowed(request.state.user["role"], "reviewer") and v["state"] in EDITABLE
        return render(request, "review.html", v=v, data=data, media_version=version, can_edit=can_edit,
                      edits=db().edits(v["id"], 50), editable_states=[STATE_LABELS[s] for s in EDITABLE])

    @guard("reviewer")
    async def review_save(request: Request):
        body = await request.json()
        v = video_or_404(str(body.get("id", "")))
        if v is None:
            return JSONResponse({"error": "Không có video này."}, status_code=404)
        if v["target"] == languages.ORIGINAL:
            return JSONResponse({"error": "Video gốc giữ nguyên, không có bản dịch để sửa."}, status_code=409)
        if v["state"] not in EDITABLE:
            return JSONResponse({"error": f"Không sửa được khi video đang “{STATE_LABELS[v['state']]}”."}, status_code=409)
        if body.get("then") == "rerender" and cutting(v["id"]):
            return JSONResponse({"error": "Đang cắt Short từ video này; hãy chờ xong rồi xuất lại."}, status_code=409)
        u = request.state.user["username"]
        try:
            summary = await run_in_threadpool(review_edit.apply, db(), v["id"], Path(v["out_dir"]), u,
                                              list(body.get("lines") or []), dict(body.get("cast") or {}),
                                              bool(body.get("confirm_speakers")))
        except VietdubError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        store = db()
        then = body.get("then")
        if then == "rerender":
            store.release(v["id"], "DOWNLOADED", attempts=0, next_attempt_at=0, error=None, qc=None, paused=0)
            message = "Đã lưu. Worker sẽ xuất lại video (chỉ làm lại các câu đã sửa)."
        elif summary["changed_lines"] or summary["voice_changes"]:
            if v["state"] == "READY":
                store.release(v["id"], "NEEDS_REVIEW")  # an approved dub that changed needs approving again
            message = "Đã lưu. Bấm “Lưu và xuất lại” để tạo video mới với các thay đổi."
        else:
            message = "Đã lưu."
        store.log(v["id"], "human", "info",
                  f"Sửa bản lồng tiếng: {summary['changed_lines']} thay đổi câu, {summary['voice_changes']} đổi giọng"
                  + ("; xuất lại" if then == "rerender" else ""), username=u)
        return JSONResponse({"ok": True, "message": message, "summary": summary, "state": store.get(v["id"])["state"]})

    @guard("reviewer")
    async def review_preview(request: Request):
        body = await request.json()
        v = video_or_404(str(body.get("id", "")))
        if v is None or not v["out_dir"]:
            return JSONResponse({"error": "Không có video này."}, status_code=404)
        try:
            path = await run_in_threadpool(review_edit.preview, Path(v["out_dir"]), {**cfg.dubbing, "voice": narration.of(cfg, db(), v)},
                                           str(body.get("text", "")), body.get("voice") or None)
        except VietdubError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse({"url": f"/media?id={quote(v['id'], safe='')}&kind=preview&name={path.name}"})

    # --- media: only files the database points at
    @guard("viewer")
    async def media(request: Request):
        v = video_or_404(request.query_params.get("id", ""))
        kind = request.query_params.get("kind", "")
        if v is None:
            return Response("Không có video này.", status_code=404)
        out = Path(v["out_dir"]) if v["out_dir"] else None
        report = json.loads((out / "report.json").read_text(encoding="utf-8")) if out and (out / "report.json").exists() else {}
        path, download = None, None
        if kind == "original" and v["path"]:
            path = Path(v["path"])
        elif kind in ("dubbed", "srt", "credits", "source_srt") and report:
            name = {"dubbed": report["output"], "srt": Path(report["output"]).with_suffix(".srt").name, "credits": "CREDITS.txt",
                    "source_srt": "source.srt"}[kind]
            path = out / name
            download = name if request.query_params.get("download") else None
        elif kind in ("short", "tiktok") and out:
            name = request.query_params.get("name", "")
            if re.fullmatch(r"short_\d{2}\.(mp4|txt)", name):
                path = out / ("shorts" if kind == "short" else clips.FOLDER) / name
                download = f"{_slug(v['title'] or v['id'])}_{'tiktok' if kind == 'tiktok' else 'short'}{name[5:]}" if request.query_params.get("download") else None
        elif kind == "preview" and out:
            name = request.query_params.get("name", "")
            if re.fullmatch(r"[0-9a-f]{16}\.(mp3|wav)", name):
                path = out / "work" / "previews" / name
        elif kind == "sample" and out:
            try:
                path = await run_in_threadpool(review_edit.sample, out, request.query_params.get("speaker", ""))
            except (VietdubError, Exception):
                path = None
        if path is None or not path.is_file():
            return Response("Không có file.", status_code=404)
        return FileResponse(path, filename=download) if download else FileResponse(path)

    # --- sources
    @guard("viewer")
    async def sources(request: Request):
        store = db()
        counts: dict[str, dict] = {}
        for v in store.videos():
            c = counts.setdefault(v["source"], {"total": 0, "waiting": 0})
            c["total"] += 1
            c["waiting"] += v["state"] == "AWAITING_RIGHTS"
        return render(request, "sources.html", sources=store.source_rows(), counts=counts, now=time.time())

    def source_form_values(form) -> dict:
        keys = ("name", "type", "query", "url", "permission", "attribution", "language", "file", "path", "license",
                "interval_minutes", "limit", "rights")
        return {k: str(form.get(k, "")).strip() for k in keys} | {"enabled": form.get("enabled") == "1"}

    async def save_source(request: Request, existing: dict | None):
        form = await request.form()
        values = source_form_values(form)
        if existing:
            values["name"] = existing["name"]
        options = {k: values[k] for k in ("query", "url", "permission", "attribution", "language", "file", "path", "license") if values[k]}
        evidence = Path(existing["evidence"]) if existing and existing.get("evidence") else None
        upload = form.get("evidence")
        store = db()
        try:
            if not existing and values["name"] in {r["name"] for r in store.source_rows(include_deleted=True)}:
                raise VietdubError(f"Đã có nguồn tên '{values['name']}'.")
            for key in ("path", "file"):
                if options.get(key) and not Path(options[key]).exists():
                    raise VietdubError(f"Không thấy {'thư mục' if key == 'path' else 'file'} {options[key]} trên máy chủ.")
            if upload is not None and getattr(upload, "filename", ""):
                data = await upload.read(int(cfg.server["max_upload_mb"] * 1e6) + 1)
                if len(data) > cfg.server["max_upload_mb"] * 1e6:
                    raise VietdubError(f"File bằng chứng lớn hơn {cfg.server['max_upload_mb']:.0f} MB.")
                folder = cfg.evidence_dir / _slug(values["name"])
                folder.mkdir(parents=True, exist_ok=True)
                evidence = folder / f"{time.strftime('%Y%m%d-%H%M%S')}_{_slug(Path(upload.filename).name)}"
                evidence.write_bytes(data)
            src = auto_config.validate_source(values["name"], values["type"], options, values["rights"] or "needs_approval",
                                              evidence, values["interval_minutes"] or 360, values["limit"] or 10, values["enabled"])
        except VietdubError as exc:
            return render(request, "source_form.html", 400, values=values, existing=existing, error=str(exc))
        store.upsert_source(auto_config.source_to_row(src), "web")
        store.log(None, "human", "info", f"{'Sửa' if existing else 'Thêm'} nguồn {src.name} ({src.type}, quyền: {src.rights})",
                  username=request.state.user["username"])
        flash(request, f"Đã lưu nguồn {src.name}.")
        return RedirectResponse("/sources", status_code=303)

    @guard("admin")
    async def source_new(request: Request):
        if request.method == "GET":
            return render(request, "source_form.html", values={"type": "folder", "rights": "needs_approval", "interval_minutes": "360",
                                                                "limit": "10", "enabled": True}, existing=None)
        return await save_source(request, None)

    @guard("admin")
    async def source_edit(request: Request):
        name = request.query_params.get("name") or ""
        try:
            row = db().source_row(name)
        except VietdubError:
            return render(request, "error.html", 404, message="Không có nguồn này.")
        if request.method == "GET":
            values = {"name": row["name"], "type": row["type"], "interval_minutes": row["interval_minutes"], "limit": row["item_limit"],
                      "rights": row["rights"], "enabled": bool(row["enabled"]), **row["options"]}
            return render(request, "source_form.html", values=values, existing=row)
        return await save_source(request, row)

    @guard("admin")
    async def source_action(request: Request):
        form = await request.form()
        name, action = str(form.get("name", "")), str(form.get("action", ""))
        store = db()
        try:
            store.source_row(name)
        except VietdubError:
            flash(request, "Không có nguồn này.", "error")
            return RedirectResponse("/sources", status_code=303)
        labels = {"enable": "Bật nguồn", "disable": "Tắt nguồn", "check_now": "Kiểm tra ngay", "delete": "Xoá nguồn"}
        if action == "enable":
            store.set_source(name, enabled=1)
        elif action == "disable":
            store.set_source(name, enabled=0)
        elif action == "check_now":
            store.set_source(name, last_checked=None)
        elif action == "delete":
            store.set_source(name, deleted=1, enabled=0)  # kept so pipeline.toml does not bring it back
        else:
            flash(request, "Yêu cầu không hợp lệ.", "error")
            return RedirectResponse("/sources", status_code=303)
        store.log(None, "human", "info", f"{labels[action]} {name}", username=request.state.user["username"])
        flash(request, f"Đã {labels[action].lower()} {name}." + (" Worker sẽ kiểm tra trong vòng chờ kế tiếp." if action == "check_now" else ""))
        return RedirectResponse("/sources", status_code=303)

    @guard("viewer")
    async def source_evidence(request: Request):
        try:
            row = db().source_row(request.query_params.get("name", ""))
        except VietdubError:
            return Response("Không có nguồn này.", status_code=404)
        if not row.get("evidence") or not Path(row["evidence"]).is_file():
            return Response("Nguồn này không có file bằng chứng.", status_code=404)
        return FileResponse(row["evidence"], filename=Path(row["evidence"]).name)

    # --- shorts and trends
    @guard("reviewer")
    async def video_shorts(request: Request):
        form = await request.form()
        v = video_or_404(str(form.get("id", "")))
        if v is None:
            flash(request, "Không có video này.", "error")
            return RedirectResponse("/videos", status_code=303)
        store, confirmed = db(), form.get("cut_permitted") == "1"
        try:
            shorts_module.check_cut_rights(v["license"], confirmed)
            if not store.queue_shorts(v["id"]):
                raise VietdubError("Chỉ cắt được video đã lồng tiếng, kiểm tra xong và chưa nằm trong hàng đợi cắt Short.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
        else:
            store.log(v["id"], "human", "info", "Yêu cầu cắt Short" + (" (xác nhận được phép cắt)" if confirmed else ""),
                      username=request.state.user["username"])
            flash(request, "Đã đưa vào hàng đợi. Worker sẽ cắt Short khi rảnh.")
        return RedirectResponse(f"/video?id={quote(v['id'], safe='')}", status_code=303)

    @guard("reviewer")
    async def video_version(request: Request):
        form = await request.form()
        v = video_or_404(str(form.get("id", "")))
        if v is None:
            flash(request, "Không có video này.", "error")
            return RedirectResponse("/videos", status_code=303)
        store, confirmed = db(), form.get("permitted") == "1"
        try:
            new = versions.create(cfg, store, v, str(form.get("target", "")), confirmed)
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse(f"/video?id={quote(v['id'], safe='')}", status_code=303)
        store.log(new, "human", "info", f"Tạo từ {v['id']}" + (" (xác nhận được phép)" if confirmed else ""),
                  username=request.state.user["username"])
        flash(request, "Đã đưa vào hàng đợi.")
        return RedirectResponse(f"/video?id={quote(new, safe='')}", status_code=303)

    @guard("reviewer")
    async def video_create(request: Request):
        form = await request.form()
        topic = str(form.get("topic", "")).strip()
        try:
            try:
                minutes = float(form["minutes"]) if form.get("minutes") else None
            except ValueError:
                raise VietdubError("Thời lượng phải là số phút.") from None
            vid = creating.add(cfg, db(), topic, minutes, str(form.get("article", "")))
            if not vid:
                raise VietdubError("Có người khác vừa tạo video; hãy bấm lại.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/videos", status_code=303)
        db().log(vid, "human", "info", f"Yêu cầu tạo video khoảng {minutes or creating.choices(cfg, db())['minutes']:g} phút: {topic or 'AI tự chọn chủ đề'}", username=request.state.user["username"])
        flash(request, "Đã xếp hàng. Worker sẽ chọn chủ đề, viết kịch bản và dựng video.")
        return RedirectResponse(f"/video?id={quote(vid, safe='')}", status_code=303)

    # --- topics: find a video to reuse, or make one
    def lengths() -> list[float]:
        return sorted({1, 2, 3, 4, 6, 8, 10, 15, creating.choices(cfg, db())["minutes"]})

    found_items: dict = {}  # what searches returned; the licence is taken from here, never from the page

    @guard("viewer")
    async def find(request: Request):
        return render(request, "find.html", auto=creating.choices(cfg, db()), after_hours=cfg.create["after_hours"], lengths=lengths(), PLACES=topics.PLACES,
                      stories=creating.stories(db()), kids=options.load(cfg, db())["kids"], **narrators())

    def topic_api(work):
        """A JSON request that may ask the AI or another site."""
        @guard("reviewer")
        async def endpoint(request: Request):
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    raise ValueError
                return JSONResponse(await run_in_threadpool(work, {k: str(v)[:200] for k, v in body.items()}))
            except VietdubError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            except ValueError:
                return JSONResponse({"error": "Yêu cầu không hợp lệ."}, status_code=400)
        return endpoint

    def find_search(body: dict) -> dict:
        items = topics.search(body.get("place", ""), body.get("query", ""))
        known = {v["id"] for v in db().videos()}
        for item in items:
            found_items.pop(item.id, None)
            found_items[item.id] = item
        while len(found_items) > 500:
            found_items.pop(next(iter(found_items)))
        return {"videos": [{"id": i.id, "title": i.title, "url": i.page_url, "license": i.license, "author": i.attribution,
                            "language": i.language, "seconds": i.seconds, "known": i.id in known} for i in items]}

    @guard("admin")
    async def find_add(request: Request):
        item = found_items.get(str((await request.form()).get("id", "")))
        try:
            if item is None:
                raise VietdubError("Kết quả tìm đã cũ. Hãy tìm lại.")
            row = {k: getattr(item, k) for k in ("id", "source", "title", "page_url", "download_url", "license", "attribution", "language")}
            if not db().add(row | {"state": "AWAITING_RIGHTS", "rights_basis": "chờ duyệt: giấy phép do người đăng tự khai"}):
                raise VietdubError("Video này đã có trong danh sách.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/find", status_code=303)
        db().log(item.id, "human", "info", "Thêm từ trang Chủ đề", username=request.state.user["username"])
        flash(request, "Đã thêm. Kiểm tra giấy phép ở trang gốc rồi xác nhận quyền để tải và lồng tiếng.")
        return RedirectResponse(f"/video?id={quote(item.id, safe='')}", status_code=303)

    @guard("admin")
    async def find_story(request: Request):
        try:
            vid = creating.add_story(db(), str((await request.form()).get("story", "")))
            if not vid:
                raise VietdubError("Có video khác vừa được thêm. Hãy bấm lại.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/find", status_code=303)
        db().log(vid, "human", "info", "Làm phim người que từ kịch bản có sẵn", username=request.state.user["username"])
        flash(request, "Đã thêm. Máy đọc lời, vẽ hình rồi làm các bản đã chọn trong Cài đặt.")
        return RedirectResponse(f"/video?id={quote(vid, safe='')}", status_code=303)

    @guard("admin")
    async def find_plan(request: Request):
        form = await request.form()
        try:
            made = await run_in_threadpool(planned.start, cfg, db(), [str(x) for x in form.getlist("story")], form.get("films"),
                                           form.get("first"), form.get("last"), str(form.get("kids", "")), str(form.get("voice", "")))
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/find#stories", status_code=303)
        for vid in made:
            db().log(vid, "human", "info", "Làm phim người que và lên lịch đăng", username=request.state.user["username"])
        flash(request, f"Đã xếp hàng {len(made)} phim. Máy làm lần lượt; phim nào xong thì bạn xem và bấm Duyệt, máy tự hẹn giờ đăng cả phim lẫn Short.")
        return RedirectResponse("/find#stories", status_code=303)

    @guard("admin")
    async def find_watch(request: Request):
        form = await request.form()
        try:
            for source in topics.watch(str(form.get("topic", "")), str(form.get("query", ""))):
                db().upsert_source(auto_config.source_to_row(source), "web")
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/find", status_code=303)
        db().log(None, "human", "info", f"Tự tìm mỗi ngày: {form.get('topic')}", username=request.state.user["username"])
        flash(request, "Đã thêm vào Nguồn. Mỗi ngày máy tìm tối đa 3 video ở mỗi nơi; video tìm được chờ bạn xác nhận quyền.")
        return RedirectResponse("/sources", status_code=303)

    @guard("admin")
    async def find_auto(request: Request):
        form = await request.form()
        try:
            creating.choose(cfg, db(), form.get("enabled") == "yes", str(form.get("theme", "")), form.get("per_week"), form.get("minutes"), str(form.get("topics", "")))
        except VietdubError as exc:
            flash(request, f"Chưa lưu: {exc}", "error")
        else:
            c = creating.choices(cfg, db())
            db().log(None, "human", "info", f"Tự làm video khi hết nguồn: {'bật' if c['enabled'] else 'tắt'}, {len(c['topics'])} chủ đề chỉ định", username=request.state.user["username"])
            flash(request, "Đã lưu.")
        return RedirectResponse("/find", status_code=303)

    @guard("viewer")
    async def trends(request: Request):
        saved = await run_in_threadpool(trends_module.reports, cfg.library)
        key = request.query_params.get("key")
        current = next((r for r in saved if r["key"] == key), None) if key else (saved[0] if saved else None)
        known = {v["id"] for v in db().videos()}
        return render(request, "trends.html", reports=saved, report=current, known=known,
                      has_key=bool(os.environ.get("YOUTUBE_API_KEY")), keep_days=trends_module.KEEP_DAYS)

    @guard("reviewer")
    async def trends_scan(request: Request):
        form = await request.form()

        def scan() -> dict:
            try:
                days, count = int(str(form.get("days") or 30)), int(str(form.get("channels") or 15))
            except ValueError:
                raise VietdubError("Số ngày và số kênh phải là số nguyên.")
            report = trends_module.scan(trends_module.api_client(), str(form.get("query", ""))[:100], str(form.get("region") or "VN"),
                                        days=days, channels=count, shorts_only=form.get("shorts_only") == "1")
            trends_module.save(cfg.library, report)
            return report

        try:
            report = await run_in_threadpool(scan)
            flash(request, f"Đã quét {len(report['channels'])} kênh.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
        return RedirectResponse("/trends", status_code=303)

    @guard("admin")
    async def trends_add(request: Request):
        """Queue a Creative Commons video from a saved report. The licence is read from the
        report on disk, never from the form."""
        form = await request.form()
        key, video_id = str(form.get("key", "")), str(form.get("video", ""))
        report = next((r for r in trends_module.reports(cfg.library) if r["key"] == key), {})
        try:
            found = next((x for x in report.get("reusable", []) if x["id"] == video_id), None)
            if found is None:
                raise VietdubError("Không thấy video này trong báo cáo.")
            item = trends_module.to_item(found)
            row = {k: getattr(item, k) for k in ("id", "source", "title", "page_url", "license", "attribution", "language")}
            if not db().add(row | {"state": "AWAITING_RIGHTS", "rights_basis": "chờ duyệt: giấy phép do người đăng tự khai"}):
                raise VietdubError("Video này đã có trong danh sách.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse(f"/trends?key={quote(key, safe='')}", status_code=303)
        db().log(item.id, "human", "info", "Thêm từ trang Xu hướng", username=request.state.user["username"])
        flash(request, "Đã thêm. Kiểm tra giấy phép ở trang gốc rồi xác nhận quyền để tải.")
        return RedirectResponse(f"/video?id={quote(item.id, safe='')}", status_code=303)

    # --- users
    @guard("admin")
    async def users(request: Request):
        if request.method == "POST":
            form = await request.form()
            name, password, role = (str(form.get(k, "")).strip() for k in ("username", "password", "role"))
            try:
                if not re.fullmatch(r"[\w.\-]{3,30}", name):
                    raise VietdubError("Tên đăng nhập 3–30 ký tự: chữ, số, . _ -")
                if role not in ROLES:
                    raise VietdubError("Vai trò không hợp lệ.")
                validate_password(password)
                if not db().add_user(name, await run_in_threadpool(hash_password, password), role):
                    raise VietdubError(f"Đã có tài khoản '{name}'.")
            except VietdubError as exc:
                flash(request, str(exc), "error")
                return RedirectResponse("/users", status_code=303)
            db().log(None, "human", "info", f"Tạo tài khoản {name} ({ROLE_LABELS[role]})", username=request.state.user["username"])
            flash(request, f"Đã tạo tài khoản {name}.")
            return RedirectResponse("/users", status_code=303)
        return render(request, "users.html", users=db().users())

    def narrators() -> dict:
        return {"voices": voices.available(), "voice": narration.chosen(cfg, db()), "local_voices": voices.installed(), "ROTATE": voices.ROTATE,
                "rotation": [n.label.split(":")[0] for i in voices.ROTATION for n in voices.NARRATORS if n.id == i]}

    @guard("admin")
    async def settings_voice(request: Request):
        try:
            narration.choose(db(), str((await request.form()).get("voice", "")))
        except VietdubError as exc:
            flash(request, str(exc), "error")
        else:
            db().log(None, "human", "info", f"Đổi giọng đọc: {narration.chosen(cfg, db())}", username=request.state.user["username"])
            flash(request, "Đã lưu giọng đọc. Áp dụng cho video chưa bắt đầu đọc; video đang làm giữ giọng cũ.")
        return RedirectResponse("/settings#voice", status_code=303)

    @guard("viewer")
    async def settings(request: Request):
        chosen = options.load(cfg, db())
        rows = []
        for code, label in languages.VERSIONS.items():
            channel = publishing.channel_for(cfg.library, code)
            rows.append({"code": code, "label": _cap(label), "original": code == languages.ORIGINAL, "main": code == languages.MAIN,
                         "channel": channel["title"] if channel else None, **chosen["languages"][code]})
        made = [r for r in rows if r["make"]]
        if draft := request.session.pop("settings_draft", None):  # refused: show again what was filled in
            rows = [{**r, **draft["languages"][r["code"]]} for r in rows]
            chosen = {**chosen, "privacy": draft["privacy"], "kids": draft["kids"], "texts": draft["texts"]}
        return render(request, "settings.html", rows=rows, made=made, options=chosen, PUBLISH=options.PUBLISH,
                      PRIVACY=youtube.PRIVACY, MAX_SHORTS=options.MAX_SHORTS, **narrators())

    @guard("admin")
    async def settings_save(request: Request):
        form = await request.form()
        reset = form.get("action") == "reset"
        wanted = {"languages": {x: {"make": form.get(f"make_{x}") == "yes", "shorts": str(form.get(f"shorts_{x}", ""))[:5],
                                    "publish": str(form.get(f"publish_{x}", ""))[:10]} for x in languages.VERSIONS},
                  "privacy": str(form.get("privacy", ""))[:10], "kids": {"yes": True, "no": False}.get(str(form.get("kids", ""))),
                  "texts": "manual" if form.get("texts") == "manual" else "auto"}
        try:
            options.save(db(), None if reset else wanted)
        except VietdubError as exc:
            request.session["settings_draft"] = wanted
            flash(request, f"Chưa lưu: {exc}", "error")
        else:
            now = "theo pipeline.toml" if reset else "; ".join(
                f"{languages.VERSIONS[x]}: {'tạo' if o['make'] else 'không tạo'}, {o['shorts']} Short, {options.PUBLISH[o['publish']].lower()}"
                for x, o in options.load(cfg, db())["languages"].items())
            db().log(None, "human", "info", f"Đổi cài đặt đầu ra: {now}", username=request.state.user["username"])
            flash(request, "Đã lưu.")
        return RedirectResponse("/settings", status_code=303)

    @guard("admin")
    async def ai_keys(request: Request):
        d = cfg.dubbing
        services = {n: translate.PRESETS[n][2] for n in translate.PRIORITY}

        def model(name: str) -> str | None:
            return d["model"] if name == d["translator"] else None

        if request.method == "GET":
            ready = translate.available()
            auto = d["translator"] == "auto"
            return render(request, "keys.html", auto=auto, current=(ready or [""])[0] if auto else d["translator"], ready=ready, LABELS=translate.LABELS, services=[
                {"name": n, "env": env, "label": translate.LABELS[n], "page": translate.KEY_PAGES[n],
                 "model": model(n) or translate.PRESETS[n][1], **keys.describe(env)} for n, env in services.items()])
        form = await request.form()
        name, action = str(form.get("service", "")), str(form.get("action", ""))
        env, who = services.get(name), request.state.user["username"]
        try:
            if not env or action not in ("save", "check", "remove"):
                raise VietdubError("Yêu cầu không hợp lệ.")
            label = translate.LABELS[name]
            if action == "remove":
                keys.save(env, None)
                db().log(None, "human", "info", f"Xoá khoá {label}", username=who)
                flash(request, f"Đã xoá khoá {label}.")
                return RedirectResponse("/keys", status_code=303)
            key = keys.clean(str(form.get("key", ""))) if action == "save" else None
            chat = translate.ChatConfig.from_preset(name, model(name), d["base_url"] if name == d["translator"] else None, key)
            problem = text = ""
            try:
                text = await run_in_threadpool(translate.try_out, chat)
            except translate.KeyRejected as exc:
                raise VietdubError(f"{exc} Khoá này không được lưu." if key else str(exc))
            except VietdubError as exc:
                problem = str(exc)
            if key:
                keys.save(env, key)
                db().log(None, "human", "info", f"Lưu khoá {label}", username=who)
            if problem:
                flash(request, f"{'Đã lưu khoá ' + label + ', nhưng chưa dùng được: ' if key else ''}{problem}", "error")
            else:
                flash(request, f"{'Đã lưu. ' if key else ''}{label} dùng được, dịch thử: “{text}”")
        except VietdubError as exc:
            flash(request, str(exc), "error")
        return RedirectResponse("/keys", status_code=303)

    @guard("admin")
    async def user_action(request: Request):
        form = await request.form()
        me = request.state.user["username"]
        name, action = str(form.get("username", "")), str(form.get("action", ""))
        store = db()
        target = store.user(name)
        try:
            if not target:
                raise VietdubError("Không có tài khoản này.")
            admins = [u for u in store.users() if u["role"] == "admin" and not u["disabled"]]
            removing_admin = target["role"] == "admin" and (action == "disable" or (action == "role" and form.get("role") != "admin"))
            if removing_admin and len(admins) <= 1:
                raise VietdubError("Phải còn ít nhất một tài khoản quản trị đang hoạt động.")
            if name == me and action in ("disable", "role"):
                raise VietdubError("Không tự khoá hoặc tự đổi vai trò của chính mình.")
            if action == "disable":
                store.set_user(name, disabled=1)
            elif action == "enable":
                store.set_user(name, disabled=0)
            elif action == "role":
                role = str(form.get("role", ""))
                if role not in ROLES:
                    raise VietdubError("Vai trò không hợp lệ.")
                store.set_user(name, role=role)
            elif action == "password":
                password = str(form.get("password", ""))
                validate_password(password)
                store.set_user(name, password_hash=await run_in_threadpool(hash_password, password))
            else:
                raise VietdubError("Yêu cầu không hợp lệ.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/users", status_code=303)
        store.log(None, "human", "info", f"Tài khoản {name}: {action}", username=me)
        flash(request, "Đã cập nhật tài khoản.")
        return RedirectResponse("/users", status_code=303)

    # --- history and future phases
    @guard("viewer")
    async def history(request: Request):
        store = db()
        human = [e for e in store.events(limit=400) if e["stage"] == "human"][:150]
        return render(request, "history.html", edits=store.edits(limit=150), human=human)

    @guard("viewer")
    async def publish(request: Request):
        rows = db().uploads()
        for r in rows:
            r["title"] = json.loads(r["body"])["snippet"]["title"]
            r["status"] = json.loads(r["body"])["status"]
        sent = {r["video_id"] for r in rows if r["channel"] != publishing.TIKTOK and r["state"] not in ("CANCELLED", publishing.REMOVED)}
        return render(request, "publish.html", ready=[v for v in db().videos("READY") if v["id"] not in sent], uploads=rows,
                      channels=youtube.channels(cfg.library), configured=youtube.configured(), PRIVACY=youtube.PRIVACY,
                      UPLOAD_LABELS=UPLOAD_LABELS, options=options.load(cfg, db()), TIKTOK=publishing.TIKTOK,
                      tiktok=clips.options(db()), tiktok_account=tiktok.account(cfg.library), tiktok_ready=tiktok.configured(), SEND=clips.SEND)

    def _start(request: Request, service, callback: str):
        """Send the person to a service to sign in, remembering what the answer must match."""
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        redirect = str(request.url.replace(path=callback, query="", fragment=""))
        try:
            url = service.auth_url(redirect, state, verifier)
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse("/publish", status_code=303)
        # kept in the database: the session cookie is signed but readable
        db().set_setting(f"{service.__name__.split('.')[-1]}_oauth", json.dumps(
            {"state": state, "verifier": verifier, "redirect": redirect, "user": request.state.user["username"], "at": time.time()}))
        return RedirectResponse(url, status_code=303)

    async def _finish(request: Request, service, label: str) -> dict | None:
        """Check the answer and connect. None, with a message for the person, when it cannot."""
        store, key = db(), f"{service.__name__.split('.')[-1]}_oauth"
        wait = json.loads(store.setting(key) or "{}")
        given = request.query_params.get("state", "")
        try:
            if not wait or not secrets.compare_digest(given.encode(), wait["state"].encode()) or time.time() - wait["at"] > 900 \
                    or wait["user"] != request.state.user["username"]:
                raise VietdubError("Yêu cầu kết nối không hợp lệ hoặc đã quá 15 phút. Hãy bấm kết nối lại.")
            store.set_setting(key, "")  # one use
            if request.query_params.get("error") or not request.query_params.get("code"):
                raise VietdubError(f"Bạn đã huỷ hoặc {label} từ chối kết nối.")
            return await run_in_threadpool(service.connect, cfg.library, request.query_params["code"], wait["redirect"], wait["verifier"])
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return None

    @guard("admin")
    async def tiktok_connect(request: Request):
        return _start(request, tiktok, "/tiktok/callback")

    @guard("admin")
    async def tiktok_callback(request: Request):
        if account := await _finish(request, tiktok, "TikTok"):
            db().log(None, "publish", "info", f"Kết nối TikTok {account['name']}", username=request.state.user["username"])
            flash(request, f"Đã kết nối TikTok {account['name']}.")
        return RedirectResponse("/publish#tiktok", status_code=303)

    @guard("admin")
    async def tiktok_save(request: Request):
        form = await request.form()
        try:
            if form.get("disconnect"):
                await run_in_threadpool(tiktok.disconnect, cfg.library)
                flash(request, "Đã ngắt kết nối TikTok.")
            else:
                clips.choose(db(), *(str(form.get(k, "")) for k in ("send", "version", "count", "min_seconds", "max_seconds")))
                db().log(None, "human", "info", f"Đổi cài đặt TikTok: {clips.SEND[clips.options(db())['send']].lower()}", username=request.state.user["username"])
                flash(request, "Đã lưu cài đặt TikTok.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
        return RedirectResponse("/publish#tiktok", status_code=303)

    @guard("reviewer")
    async def video_tiktok(request: Request):
        form = await request.form()
        v = video_or_404(str(form.get("id", "")))
        if v is None:
            flash(request, "Không có video này.", "error")
            return RedirectResponse("/videos", status_code=303)
        try:
            n = clips.queue(cfg, db(), v, [str(k) for k in form.getlist("kind")], permitted=form.get("permitted") == "1",
                            again=form.get("again") == "1", username=request.state.user["username"])
            flash(request, f"Đã xếp hàng gửi {n} clip. Gửi xong, mở TikTok trên điện thoại, vào Hộp thư để đăng.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
        return RedirectResponse(f"/video?id={quote(v['id'], safe='')}#tiktok", status_code=303)

    @guard("admin")
    async def youtube_connect(request: Request):
        return _start(request, youtube, "/youtube/callback")

    @guard("admin")
    async def youtube_callback(request: Request):
        if channel := await _finish(request, youtube, "Google"):
            db().log(None, "publish", "info", f"Kết nối kênh YouTube {channel['title']}", username=request.state.user["username"])
            flash(request, f"Đã kết nối kênh {channel['title']}.")
        return RedirectResponse("/publish", status_code=303)

    @guard("admin")
    async def youtube_channels(request: Request):
        form = await request.form()
        try:
            if form.get("disconnect"):
                await run_in_threadpool(youtube.disconnect, cfg.library, str(form["disconnect"]))
                flash(request, "Đã ngắt kết nối kênh.")
            else:
                youtube.assign(cfg.library, {x: str(form.get(f"lang_{x}", "")) for x in languages.VERSIONS})
                flash(request, "Đã lưu kênh cho từng ngôn ngữ.")
        except VietdubError as exc:
            flash(request, str(exc), "error")
        return RedirectResponse("/publish", status_code=303)

    @guard("reviewer")
    async def video_publish(request: Request):
        form = await request.form()
        v = video_or_404(str(form.get("id", "")))
        if v is None:
            flash(request, "Không có video này.", "error")
            return RedirectResponse("/videos", status_code=303)
        try:
            if form.get("kids") not in ("yes", "no"):
                raise VietdubError("Hãy khai báo video có dành cho trẻ em hay không.")
            when = str(form.get("publish_at", ""))
            try:
                publish_at = time.mktime(time.strptime(when, "%Y-%m-%dT%H:%M")) if when else None
            except (ValueError, OverflowError):
                raise VietdubError("Giờ hẹn không hợp lệ.")
            wanted = {str(k): str(form.get(f"title_{k}", "")) for k in form.getlist("kind")}
            texts = {k: {"intro": str(form.get(f"intro_{k}", "")), "tags": str(form.get(f"tags_{k}", ""))} for k in wanted if f"intro_{k}" in form}
            n = publishing.queue(cfg, db(), v, wanted, str(form.get("channel", "")), privacy=str(form.get("privacy", "")),
                                 made_for_kids=form["kids"] == "yes", synthetic=form.get("synthetic") == "1",
                                 intro=str(form.get("intro", "")), tags=str(form.get("tags", "")), publish_at=publish_at,
                                 permitted=form.get("permitted") == "1", again=form.get("again") == "1", texts=texts,
                                 username=request.state.user["username"])
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return RedirectResponse(f"/video?id={quote(v['id'], safe='')}#publish", status_code=303)
        flash(request, f"Đã xếp hàng đăng {n} video. Worker sẽ tải lên khi rảnh.")
        return RedirectResponse("/publish", status_code=303)

    @guard("reviewer")
    async def video_describe(request: Request):
        """AI texts for one file of a version; the page fills them in for a person to check."""
        body = await request.json()
        v = video_or_404(str(body.get("id", "")))
        try:
            if v is None or v["state"] not in ("QC_PASS", "NEEDS_REVIEW", "READY"):
                raise VietdubError("Video này chưa làm xong.")
            return JSONResponse(await run_in_threadpool(describe.suggest, cfg, db(), v, str(body.get("kind", ""))))
        except VietdubError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # --- the videos on a connected channel
    def _back(channel: str, video_id: str = "", page: str = "") -> RedirectResponse:
        where = f"/channel/video?channel={quote(channel, safe='')}&id={quote(video_id, safe='')}" if video_id else \
            f"/channel?channel={quote(channel, safe='')}" + (f"&page={quote(page, safe='')}" if page else "")
        return RedirectResponse(where, status_code=303)

    @guard("viewer")
    async def channel_videos(request: Request):
        known = youtube.channels(cfg.library)
        chosen = next((c for c in known if c["id"] == request.query_params.get("channel")), known[0] if known else None)
        found, error, page = {"videos": []}, None, request.query_params.get("page", "")
        if chosen:
            try:
                found = await run_in_threadpool(youtube.list_videos, cfg.library, chosen["id"], page)
            except VietdubError as exc:
                error = str(exc)
        return render(request, "channel.html", channels=known, channel=chosen, found=found, error=error, page=page, PRIVACY=youtube.PRIVACY)

    @guard("viewer")
    async def channel_video(request: Request):
        channel, vid = request.query_params.get("channel", ""), request.query_params.get("id", "")
        try:
            item = await run_in_threadpool(youtube.get_video, cfg.library, channel, vid)
        except VietdubError as exc:
            flash(request, str(exc), "error")
            return _back(channel)
        row = db().upload_of(vid)
        manage = next((c.get("manage") for c in youtube.channels(cfg.library) if c["id"] == channel), False)
        return render(request, "channel_video.html", item=item, channel=channel, manage=manage, source=db().get(row["video_id"]) if row else None,
                      PRIVACY=youtube.PRIVACY)

    @guard("reviewer")
    async def channel_describe(request: Request):
        body = await request.json()

        def work() -> dict:
            return describe.suggest_again(cfg, db(), youtube.get_video(cfg.library, str(body.get("channel", "")), str(body.get("id", ""))))

        try:
            return JSONResponse(await run_in_threadpool(work))
        except VietdubError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    def _note(channel: str, video_id: str, message: str, who: str, **changes) -> None:
        """Log it, and keep our own record of the upload in step with YouTube."""
        store, row = db(), db().upload_of(video_id)
        store.log(row["video_id"] if row else None, "channel", "info", f"{message}: https://youtu.be/{video_id}", username=who)
        if row and changes:
            body = json.loads(row["body"])
            if "title" in changes:
                body["snippet"]["title"] = changes["title"]
            if "privacy" in changes:
                body["status"]["privacyStatus"] = changes["privacy"]
                body["status"].pop("publishAt", None)
            store.set_upload(row["id"], body=json.dumps(body, ensure_ascii=False))

    @guard("reviewer")
    async def channel_save(request: Request):
        form = await request.form()
        channel, vid, who = str(form.get("channel", "")), str(form.get("id", "")), request.state.user["username"]
        try:
            title = publishing.clean_title(str(form.get("title", "")))
            about = str(form.get("description", "")).replace("\r\n", "\n").replace("<", "").replace(">", "").strip()
            if not title:
                raise VietdubError("Tiêu đề không được trống.")
            if len(about.encode()) > 5000:
                raise VietdubError("Mô tả quá dài (tối đa 5000 byte).")
            row = db().upload_of(vid)
            if row and publishing.missing_credit(db().get(row["video_id"]), about):
                raise VietdubError("Mô tả thiếu phần ghi công tác giả mà giấy phép bắt buộc phải có.")
            changes = {"title": title, "description": about, "tags": publishing.split_tags(str(form.get("tags", ""))),
                       "privacy": str(form.get("privacy", "")), "kids": {"yes": True, "no": False}.get(str(form.get("kids", ""))),
                       "synthetic": form.get("synthetic") == "1", "unschedule": form.get("unschedule") == "1"}
            await run_in_threadpool(youtube.update_video, cfg.library, channel, vid, changes, str(form.get("seen", "")))
        except VietdubError as exc:
            manage = next((c.get("manage") for c in youtube.channels(cfg.library) if c["id"] == channel), False)
            try:
                item = await run_in_threadpool(youtube.get_video, cfg.library, channel, vid)
            except VietdubError:
                flash(request, str(exc), "error")
                return _back(channel)
            row = db().upload_of(vid)
            typed = {**item, "title": str(form.get("title", "")), "description": str(form.get("description", "")),
                     "tags": [t.strip() for t in str(form.get("tags", "")).split(",") if t.strip()], "privacy": str(form.get("privacy", ""))}
            flash(request, f"Chưa xong: {exc}", "error")
            return render(request, "channel_video.html", item=typed, channel=channel, manage=manage,
                          source=db().get(row["video_id"]) if row else None, PRIVACY=youtube.PRIVACY)
        _note(channel, vid, "Sửa video trên YouTube", who, title=title, **({} if form.get("scheduled") and changes["privacy"] == "private"
              and not changes["unschedule"] else {"privacy": changes["privacy"]}))
        flash(request, "Đã lưu lên YouTube.")
        return _back(channel, vid)

    @guard("reviewer")
    async def channel_privacy(request: Request):
        form = await request.form()
        channel, privacy = str(form.get("channel", "")), str(form.get("privacy", ""))
        try:
            done, problems = await run_in_threadpool(youtube.set_privacy, cfg.library, channel, [str(x) for x in form.getlist("id")], privacy)
        except VietdubError as exc:
            flash(request, str(exc), "error")
        else:
            for vid in done:
                _note(channel, vid, f"Đổi hiển thị trên YouTube thành {youtube.PRIVACY[privacy].lower()}", request.state.user["username"], privacy=privacy)
            if done:
                flash(request, f"Đã đổi {len(done)} video thành {youtube.PRIVACY[privacy].lower()}.")
            for p in problems[:10]:
                flash(request, f"Chưa đổi được “{p}”", "error")
        return _back(channel, page=str(form.get("page", "")))

    @guard("admin")
    async def channel_delete(request: Request):
        form = await request.form()
        channel, vid = str(form.get("channel", "")), str(form.get("id", ""))
        try:
            if form.get("sure") != "1":
                raise VietdubError("Hãy đánh dấu ô xác nhận trước khi xoá.")
            title = await run_in_threadpool(youtube.delete_video, cfg.library, channel, vid)
        except VietdubError as exc:
            flash(request, f"Chưa xoá: {exc}", "error")
            return _back(channel, vid)
        _note(channel, vid, f"Xoá “{title}” khỏi YouTube", request.state.user["username"])
        if row := db().upload_of(vid):
            db().set_upload(row["id"], state=publishing.REMOVED)
        flash(request, f"Đã xoá “{title}” khỏi YouTube. File trên máy vẫn còn.")
        return _back(channel)

    @guard("reviewer")
    async def upload_action(request: Request):
        form = await request.form()
        cancel = form.get("action") == "cancel"
        try:
            row = db().move_upload(int(str(form.get("id", ""))), "CANCELLED" if cancel else "QUEUED")
        except ValueError:
            row = None
        if row:
            db().log(row["video_id"], "publish", "info", "Huỷ đăng" if cancel else "Thử đăng lại", username=request.state.user["username"])
            flash(request, "Đã huỷ." if cancel else "Đã đưa lại vào hàng đợi.")
        else:
            flash(request, "Không làm được: lượt đăng này đã đổi trạng thái.", "error")
        return RedirectResponse("/publish", status_code=303)

    async def health(request: Request):
        try:
            db().sql("SELECT 1")
            return JSONResponse({"ok": True, "version": __version__})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=503)

    routes = [
        Route("/login", login, methods=["GET", "POST"]), Route("/logout", logout, methods=["POST"]),
        Route("/setup", setup, methods=["GET", "POST"]), Route("/healthz", health),
        Route("/", dashboard), Route("/flow", flow_page), Route("/api/status", api_status), Route("/system", system, methods=["POST"]),
        Route("/videos", videos), Route("/video", video), Route("/video/action", video_action, methods=["POST"]),
        Route("/review", review), Route("/review/save", review_save, methods=["POST"]),
        Route("/review/preview", review_preview, methods=["POST"]), Route("/media", media),
        Route("/find", find), Route("/find/add", find_add, methods=["POST"]), Route("/find/watch", find_watch, methods=["POST"]),
        Route("/find/auto", find_auto, methods=["POST"]), Route("/find/story", find_story, methods=["POST"]), Route("/find/plan", find_plan, methods=["POST"]), Route("/find/search", topic_api(find_search), methods=["POST"]),
        Route("/find/suggest", topic_api(lambda b: {"topics": topics.suggest(cfg, db(), b.get("field", ""))}), methods=["POST"]),
        Route("/find/keywords", topic_api(lambda b: {"query": topics.keywords(cfg, b.get("topic", ""))}), methods=["POST"]),
        Route("/sources", sources), Route("/source/new", source_new, methods=["GET", "POST"]),
        Route("/source/edit", source_edit, methods=["GET", "POST"]), Route("/source/action", source_action, methods=["POST"]),
        Route("/source/evidence", source_evidence),
        Route("/channel", channel_videos), Route("/channel/video", channel_video), Route("/channel/save", channel_save, methods=["POST"]),
        Route("/channel/privacy", channel_privacy, methods=["POST"]), Route("/channel/delete", channel_delete, methods=["POST"]),
        Route("/channel/describe", channel_describe, methods=["POST"]), Route("/video/describe", video_describe, methods=["POST"]),
        Route("/settings", settings, methods=["GET"]), Route("/settings", settings_save, methods=["POST"]),
        Route("/settings/voice", settings_voice, methods=["POST"]),
        Route("/keys", ai_keys, methods=["GET", "POST"]), Route("/users", users, methods=["GET", "POST"]), Route("/user/action", user_action, methods=["POST"]),
        Route("/video/create", video_create, methods=["POST"]), Route("/video/version", video_version, methods=["POST"]),
        Route("/video/shorts", video_shorts, methods=["POST"]), Route("/trends", trends),
        Route("/trends/scan", trends_scan, methods=["POST"]), Route("/trends/add", trends_add, methods=["POST"]),
        Route("/history", history), Route("/publish", publish),
        Route("/tiktok/connect", tiktok_connect, methods=["POST"]), Route("/tiktok/callback", tiktok_callback),
        Route("/tiktok/save", tiktok_save, methods=["POST"]), Route("/video/tiktok", video_tiktok, methods=["POST"]),
        Route("/youtube/connect", youtube_connect, methods=["POST"]), Route("/youtube/callback", youtube_callback),
        Route("/youtube/channels", youtube_channels, methods=["POST"]), Route("/video/publish", video_publish, methods=["POST"]),
        Route("/upload/action", upload_action, methods=["POST"]),
        Mount("/static", StaticFiles(directory=str(HERE / "static")), name="static"),
    ]
    middleware = [Middleware(SessionMiddleware, secret_key=secret, session_cookie="vietdub_session", max_age=12 * 3600,
                             same_site="lax", https_only=bool(os.environ.get("VIETDUB_HTTPS_ONLY")))]
    app = Starlette(routes=routes, middleware=middleware)
    app.state.config = cfg
    return app
