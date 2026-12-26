"""Connect YouTube channels (OAuth) and upload videos with the official Data API.

The application's own id and secret come from the environment. Each connected channel is a
file in ``library/youtube`` that only the owner can read; its token is never shown or logged.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from .ingest.net import USER_AGENT
from .models import TransientError, VietdubError

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://youtube.googleapis.com/youtube/v3"
UPLOAD = "https://youtube.googleapis.com/resumable/upload/youtube/v3/videos"
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
CHUNK = 8 * 1024 * 1024  # must be a multiple of 256 KiB
PRIVACY = {"private": "Riêng tư", "unlisted": "Không công khai (ai có link đều xem được)", "public": "Công khai"}
_LIMITS = ("quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded")


class LimitReached(Exception):
    """YouTube accepts no more uploads for now."""


class Unauthorized(Exception):
    pass


def client() -> tuple[str, str]:
    found = os.environ.get("YOUTUBE_CLIENT_ID", ""), os.environ.get("YOUTUBE_CLIENT_SECRET", "")
    if not all(found):
        raise VietdubError("Máy chủ chưa có biến môi trường YOUTUBE_CLIENT_ID và YOUTUBE_CLIENT_SECRET. Xem docs/INSTALL.md.")
    return found


def configured() -> bool:
    return bool(os.environ.get("YOUTUBE_CLIENT_ID") and os.environ.get("YOUTUBE_CLIENT_SECRET"))


def _http(method: str, url: str, headers: dict | None = None, data: bytes | None = None) -> tuple[int, dict, bytes]:
    """One request. Any HTTP status is returned; only an unreachable server raises."""
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()
    except (urllib.error.URLError, OSError) as exc:
        raise TransientError(f"Không kết nối được YouTube: {getattr(exc, 'reason', exc)}")


def _fail(status: int, body: bytes) -> None:
    """Turn an error answer into the exception that says what to do about it."""
    try:
        error = json.loads(body).get("error") or {}
    except (ValueError, AttributeError):
        error = {}
    if not isinstance(error, dict):
        error = {"message": str(error)}
    reasons = [e.get("reason", "") for e in error.get("errors", []) if isinstance(e, dict)]
    message = f"YouTube trả về HTTP {status}: {(error.get('message') or 'không rõ lý do')[:300]}"
    if any(r in _LIMITS for r in reasons):
        raise LimitReached(message)
    if status == 401:
        raise Unauthorized(message)
    if status in (408, 429) or status >= 500:
        raise TransientError(message)
    raise VietdubError(message)


def _post_form(url: str, fields: dict) -> dict:
    status, _, body = _http("POST", url, {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode(fields).encode())
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        data = {}
    if status == 200:
        return data
    if data.get("error") == "invalid_grant":
        raise VietdubError("Kết nối kênh đã hết hạn hoặc bị thu hồi. Vào trang Phát hành và kết nối lại kênh. "
                           "(Ứng dụng Google ở chế độ Testing hết hạn sau 7 ngày.)")
    kind = TransientError if status >= 500 or status == 429 else VietdubError
    raise kind(f"Google từ chối đăng nhập (HTTP {status}): {data.get('error_description') or data.get('error') or 'không rõ lý do'}")


# --- connecting a channel
def auth_url(redirect: str, state: str, verifier: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH + "?" + urllib.parse.urlencode({
        "client_id": client()[0], "redirect_uri": redirect, "response_type": "code", "scope": SCOPES, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent select_account"})


def connect(library: Path, code: str, redirect: str, verifier: str) -> dict:
    """Finish the sign-in and save the channel. Languages nobody publishes yet go to it."""
    cid, secret = client()
    got = _post_form(TOKEN, {"client_id": cid, "client_secret": secret, "code": code, "code_verifier": verifier,
                             "grant_type": "authorization_code", "redirect_uri": redirect})
    if "youtube.upload" not in got.get("scope", ""):
        raise VietdubError("Bạn chưa cho phép quyền tải video lên. Kết nối lại và đánh dấu đủ các quyền.")
    if not got.get("refresh_token"):
        raise VietdubError("Google không cấp quyền truy cập lâu dài. Hãy kết nối lại.")
    status, _, body = _http("GET", f"{API}/channels?part=snippet&mine=true", {"Authorization": f"Bearer {got['access_token']}"})
    if status != 200:
        try:
            _fail(status, body)
        except (LimitReached, Unauthorized) as exc:
            raise VietdubError(str(exc))
    items = json.loads(body).get("items") or []
    if not items:
        raise VietdubError("Tài khoản Google này chưa có kênh YouTube.")
    from . import languages

    known = channels(library)
    mine = next((c["languages"] for c in known if c["id"] == items[0]["id"]), None)
    taken = {x for c in known for x in c["languages"]}
    channel = {"id": items[0]["id"], "title": items[0]["snippet"]["title"], "refresh_token": got["refresh_token"], "connected_at": time.time(),
               "languages": mine if mine is not None else [x for x in languages.LANGUAGES if x not in taken]}
    _save(library, channel)
    return channel


def _file(library: Path, channel_id: str) -> Path:
    if not re.fullmatch(r"[\w-]{1,64}", channel_id or ""):
        raise VietdubError("Kênh không hợp lệ.")
    return library / "youtube" / f"{channel_id}.json"


def _save(library: Path, channel: dict) -> None:
    file = _file(library, channel["id"])
    file.parent.mkdir(parents=True, exist_ok=True)
    file.parent.chmod(0o700)
    tmp = file.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(channel, f, ensure_ascii=False)
    tmp.replace(file)


def channels(library: Path) -> list[dict]:
    """Connected channels, without their tokens."""
    rows = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((library / "youtube").glob("*.json"))]
    return [{k: v for k, v in r.items() if k != "refresh_token"} for r in rows]


def _load(library: Path, channel_id: str) -> dict:
    file = _file(library, channel_id)
    if not file.exists():
        raise VietdubError("Kênh này không còn được kết nối. Vào trang Phát hành để kết nối lại.")
    return json.loads(file.read_text(encoding="utf-8"))


def assign(library: Path, choice: dict[str, str]) -> None:
    """``choice``: {language: channel id or ""}."""
    for row in channels(library):
        full = _load(library, row["id"])
        full["languages"] = [x for x, cid in choice.items() if cid == row["id"]]
        _save(library, full)


def disconnect(library: Path, channel_id: str) -> None:
    channel = _load(library, channel_id)
    try:
        _http("POST", REVOKE, {"Content-Type": "application/x-www-form-urlencoded"},
              urllib.parse.urlencode({"token": channel["refresh_token"]}).encode())
    except TransientError:
        pass  # without the file this system can no longer use it anyway
    _file(library, channel_id).unlink(missing_ok=True)


# --- uploading
def upload(library: Path, channel_id: str, file: Path, body: dict, session: str | None,
           save_session: Callable[[str | None], None], progress: Callable[[int], None] = lambda sent: None) -> str:
    """Upload ``file`` and return the video id. ``session`` is the address of an interrupted
    upload: it continues there, so a retry never makes a second video."""
    cid, secret = client()
    refresh = _load(library, channel_id)["refresh_token"]
    token = ""

    def call(method: str, url: str, headers: dict, data: bytes | None = None) -> tuple[int, dict, bytes]:
        nonlocal token
        for attempt in (1, 2):
            if not token or attempt == 2:  # a long upload outlives its one-hour token
                token = _post_form(TOKEN, {"client_id": cid, "client_secret": secret, "refresh_token": refresh,
                                           "grant_type": "refresh_token"})["access_token"]
            answer = _http(method, url, {**headers, "Authorization": f"Bearer {token}"}, data)
            if answer[0] != 401:
                break
        return answer

    def finished(status: int, headers: dict, answer: bytes) -> tuple[str | None, int]:
        """(video id, 0) when done, otherwise (None, bytes received so far)."""
        if status in (200, 201):
            return json.loads(answer)["id"], 0
        if status == 308:
            got = next((v for k, v in headers.items() if k.lower() == "range"), "")
            return None, int(got.rsplit("-", 1)[1]) + 1 if "-" in got else 0
        if status in (404, 410):
            save_session(None)
            raise VietdubError("Phiên tải lên đã hết hạn giữa chừng. Mở YouTube Studio xem video đã lên chưa; nếu chưa có, bấm Thử lại.")
        _fail(status, answer)
        raise AssertionError

    size, sent = file.stat().st_size, 0
    try:
        if session:
            video, sent = finished(*call("PUT", session, {"Content-Range": f"bytes */{size}"}, b""))
            if video:
                return video
        else:
            status, headers, answer = call("POST", f"{UPLOAD}?uploadType=resumable&part=snippet,status", {
                "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(size)}, json.dumps(body, ensure_ascii=False).encode())
            if status != 200:
                _fail(status, answer)
            session = next((v for k, v in headers.items() if k.lower() == "location"), "")
            where, home = urllib.parse.urlsplit(session), urllib.parse.urlsplit(UPLOAD)
            if (where.scheme, where.netloc) != (home.scheme, home.netloc) and not (
                    where.scheme == "https" and (where.hostname or "").endswith(".googleapis.com")):
                raise VietdubError("YouTube trả về địa chỉ tải lên không hợp lệ.")
            save_session(session)  # before the first byte, so another worker can continue
        with open(file, "rb") as f:
            while True:
                f.seek(sent)
                part = f.read(CHUNK)
                if not part:
                    raise TransientError("YouTube đã nhận đủ dữ liệu nhưng chưa xác nhận.")
                video, sent = finished(*call("PUT", session, {
                    "Content-Type": "video/mp4", "Content-Range": f"bytes {sent}-{sent + len(part) - 1}/{size}"}, part))
                if video:
                    return video
                progress(sent)
    except Unauthorized as exc:
        raise VietdubError(f"{exc}. Vào trang Phát hành và kết nối lại kênh.")
