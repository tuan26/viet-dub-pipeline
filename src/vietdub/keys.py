"""API keys of the AI services: saved from the dashboard, or taken from the environment.

A saved key wins, because entering it is the more recent and deliberate act. The file is
read on every use, so the workers see a new key without a restart.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .models import VietdubError

_file: Path | None = None


def use(library: Path) -> None:
    """Which library's saved keys this process works with."""
    global _file
    _file = Path(library) / "keys" / "ai.json"


def _saved() -> dict:
    try:
        return json.loads(_file.read_text(encoding="utf-8")) if _file else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise VietdubError(f"Không đọc được file khoá {_file}. Xoá file đó rồi nhập lại khoá ở trang Khoá AI.")


def get(env: str) -> str | None:
    return _saved().get(env) or os.environ.get(env) or None


def describe(env: str) -> dict:
    """{"origin": "saved" | "env" | None, "tail"}: enough to recognise a key, not to use it."""
    key = get(env)
    return {"origin": None if not key else "saved" if _saved().get(env) else "env", "tail": key[-4:] if key and len(key) >= 16 else ""}


def clean(key: str) -> str:
    key = key.strip().strip("\"'")
    if not re.fullmatch(r"[!-~]{8,400}", key):
        raise VietdubError("Khoá không hợp lệ: phải là một chuỗi liền, không dấu cách, không dấu tiếng Việt. Hãy sao chép lại.")
    return key


def save(env: str, key: str | None) -> None:
    """Store a key for the current user of this computer only; None forgets it."""
    if _file is None:
        raise VietdubError("Chưa có thư viện để lưu khoá.")
    data = _saved()
    data.pop(env, None)
    if key:
        data[env] = clean(key)
    _file.parent.mkdir(parents=True, exist_ok=True)
    _file.parent.chmod(0o700)
    tmp = _file.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f)
    tmp.replace(_file)
