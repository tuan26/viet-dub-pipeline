"""Connect a TikTok account and send it clips with the official Content Posting API.

A clip arrives in the account's TikTok inbox as a draft and the person posts it from the app. TikTok
shows posts made directly by an unreviewed application to nobody but their author, and does not
review applications made for private use, so a draft is the only way that ends in a public post.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Callable

from . import media, youtube
from .models import TransientError, VietdubError

AUTH = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2"
SCOPES = "user.info.basic,video.upload"
MAX_BYTES = 60_000_000  # sent in one request, which TikTok allows up to 64 MB
SHORTEST, LONGEST = 5, 180  # every account may post three minutes; longer needs a permission not everyone has
_LIMITS = ("spam_risk_too_many_pending_share", "spam_risk_too_many_posts", "rate_limit_exceeded")


def client() -> tuple[str, str]:
    found = os.environ.get("TIKTOK_CLIENT_KEY", ""), os.environ.get("TIKTOK_CLIENT_SECRET", "")
    if not all(found):
        raise VietdubError("Máy chủ chưa có biến môi trường TIKTOK_CLIENT_KEY và TIKTOK_CLIENT_SECRET. Xem docs/INSTALL.md.")
    return found


def configured() -> bool:
    return bool(os.environ.get("TIKTOK_CLIENT_KEY") and os.environ.get("TIKTOK_CLIENT_SECRET"))


def _http(method: str, url: str, headers: dict, data: bytes | None = None) -> tuple[int, dict]:
    try:
        status, _, body = youtube._http(method, url, headers, data)
    except TransientError as exc:
        raise TransientError(str(exc).replace("YouTube", "TikTok")) from None
    try:
        answer = json.loads(body or b"{}")
    except ValueError:
        answer = {}
    return status, answer if isinstance(answer, dict) else {}


def _token(fields: dict) -> dict:
    key, secret = client()
    status, got = _http("POST", f"{API}/oauth/token/", {"Content-Type": "application/x-www-form-urlencoded"},
                        urllib.parse.urlencode({"client_key": key, "client_secret": secret, **fields}).encode())
    if status == 200 and got.get("access_token"):
        return got
    if fields["grant_type"] == "refresh_token" and got.get("error") == "invalid_grant":
        raise VietdubError("Kết nối TikTok đã hết hạn hoặc bị thu hồi. Vào trang Phát hành và kết nối lại.")
    kind = TransientError if status >= 500 or status == 429 else VietdubError
    raise kind(f"TikTok từ chối đăng nhập (HTTP {status}): {got.get('error_description') or got.get('error') or 'không rõ lý do'}")


# --- connecting the account
def auth_url(redirect: str, state: str, verifier: str) -> str:
    # TikTok wants the challenge in hexadecimal, unlike the OAuth standard
    return AUTH + "?" + urllib.parse.urlencode({
        "client_key": client()[0], "redirect_uri": redirect, "response_type": "code", "scope": SCOPES, "state": state,
        "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(), "code_challenge_method": "S256"})


def _file(library: Path) -> Path:
    return library / "tiktok" / "account.json"


def _save(library: Path, account: dict) -> None:
    file = _file(library)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.parent.chmod(0o700)
    tmp = file.with_suffix(f".{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(account, f, ensure_ascii=False)
    tmp.replace(file)


def _load(library: Path) -> dict:
    if not _file(library).exists():
        raise VietdubError("Chưa kết nối tài khoản TikTok. Vào trang Phát hành để kết nối.")
    return json.loads(_file(library).read_text(encoding="utf-8"))


def account(library: Path) -> dict | None:
    """{"id", "name"} of the connected account, without its tokens."""
    return {k: v for k, v in _load(library).items() if k in ("id", "name")} if _file(library).exists() else None


def _keep(got: dict) -> dict:
    return {"access_token": got["access_token"], "expires_at": time.time() + int(got.get("expires_in") or 0),
            "refresh_token": got["refresh_token"]}


def connect(library: Path, code: str, redirect: str, verifier: str) -> dict:
    got = _token({"code": code, "grant_type": "authorization_code", "redirect_uri": redirect, "code_verifier": verifier})
    if "video.upload" not in got.get("scope", "").split(","):
        raise VietdubError("Bạn chưa cho phép quyền tải video lên TikTok. Kết nối lại và bật đủ các quyền.")
    status, who = _http("GET", f"{API}/user/info/?fields=open_id,display_name", {"Authorization": f"Bearer {got['access_token']}"})
    name = ((who.get("data") or {}).get("user") or {}).get("display_name") if status == 200 else None
    _save(library, {"id": got["open_id"], "name": name or "TikTok", **_keep(got)})
    return account(library)


def disconnect(library: Path) -> None:
    key, secret = client()
    try:
        _http("POST", f"{API}/oauth/revoke/", {"Content-Type": "application/x-www-form-urlencoded"},
              urllib.parse.urlencode({"client_key": key, "client_secret": secret, "token": _load(library)["access_token"]}).encode())
    except TransientError:
        pass  # without the file this system can no longer use it anyway
    _file(library).unlink(missing_ok=True)


# --- sending a clip
def _ask(library: Path, path: str, body: dict) -> dict:
    row = _load(library)
    for attempt in (1, 2):
        if row["expires_at"] < time.time() + 300 or attempt == 2:
            row |= _keep(_token({"grant_type": "refresh_token", "refresh_token": row["refresh_token"]}))
            _save(library, row)  # the refresh token may change too
        status, got = _http("POST", f"{API}/{path}", {"Authorization": f"Bearer {row['access_token']}",
                                                      "Content-Type": "application/json; charset=UTF-8"}, json.dumps(body).encode())
        if status != 401:
            break
    error = got.get("error") or {}
    code = error.get("code") or ("ok" if status == 200 else "")
    if status == 200 and code == "ok":
        return got.get("data") or {}
    message = f"TikTok trả về HTTP {status} {code}: {str(error.get('message') or 'không rõ lý do')[:300]}"
    if code == "spam_risk_too_many_pending_share":
        raise youtube.LimitReached("Hộp thư TikTok đang có 5 bản nháp chưa đăng trong 24 giờ, là mức tối đa TikTok cho phép. Hãy đăng bớt trong ứng dụng TikTok.")
    if code in _LIMITS or status == 429:
        raise youtube.LimitReached(message)
    if status in (401, 403) and code in ("scope_not_authorized", "access_token_invalid"):
        raise VietdubError(f"{message}. Ứng dụng TikTok cần được cấp quyền video.upload, rồi kết nối lại ở trang Phát hành.")
    raise (TransientError if status >= 500 or status == 408 else VietdubError)(message)


def upload(library: Path, file: Path, sent: str | None, remember: Callable[[str], None], wait: float = 180, pause: float = 5) -> str:
    """Put one clip in the TikTok inbox. ``sent``: the id of an earlier attempt whose file was
    received, so that trying again never makes a second draft. Returns that id."""
    if not sent:
        size = file.stat().st_size
        if size > MAX_BYTES:
            raise VietdubError(f"File nặng {size / 1e6:.0f} MB, quá mức gửi TikTok ({MAX_BYTES / 1e6:.0f} MB). Hãy cắt lại.")
        got = _ask(library, "post/publish/inbox/video/init/",
                   {"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size, "total_chunk_count": 1}})
        status, _ = _http("PUT", got["upload_url"], {"Content-Type": "video/mp4", "Content-Range": f"bytes 0-{size - 1}/{size}"}, file.read_bytes())
        if status not in (200, 201, 206):
            raise TransientError(f"TikTok không nhận file (HTTP {status}).")
        sent = got["publish_id"]
        remember(sent)
    until = time.monotonic() + wait
    while True:
        now = _ask(library, "post/publish/status/fetch/", {"publish_id": sent})
        if now.get("status") in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return sent
        if now.get("status") == "FAILED":
            remember("")
            raise VietdubError(f"TikTok không nhận video: {now.get('fail_reason') or 'không rõ lý do'}.")
        if time.monotonic() > until:
            raise TransientError("TikTok còn đang xử lý video; sẽ kiểm tra lại.")
        time.sleep(pause)


def fit(file: Path, limit: int = MAX_BYTES) -> bool:
    """Export a clip again with a lower bit rate when it is too large to send. True when it was."""
    if file.stat().st_size <= limit:
        return False
    rate = int(limit * 8 * 0.9 / media.duration(file)) - 160_000
    if rate < 300_000:
        raise VietdubError("Clip quá dài so với dung lượng TikTok nhận.")
    tmp = file.with_name(f"{file.stem}.fit.mp4")
    media._run(["ffmpeg", "-y", "-v", "error", "-i", str(file), "-c:v", "libx264", "-preset", "veryfast", "-b:v", str(rate), "-maxrate", str(rate),
                "-bufsize", str(rate * 2), "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(tmp)])
    tmp.replace(file)
    return True


def hashtags(tags: list[str], most: int = 4) -> str:
    marks = dict.fromkeys(re.sub(r"\W", "", t.title()) for t in tags)
    return " ".join("#" + m for m in [m for m in marks if m and len(m) <= 30 and not m.isdigit()][:most])
