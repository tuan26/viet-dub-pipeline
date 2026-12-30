"""Which voice reads a video in Vietnamese. Decided once, when its first sentence is read, and
kept, so a film never changes its voice halfway."""
from __future__ import annotations

from ..engines import voices
from ..ingest.catalog import Item
from ..models import VietdubError
from .config import Config
from .store import Store

_KEY, _NEXT = "narrator", "narrator_next"


def _free(cfg: Config) -> bool:
    """False when pipeline.toml names an engine or a voice: that is then the default."""
    return cfg.dubbing["tts"] == "edge" and not cfg.dubbing["voice"]


def chosen(cfg: Config, store: Store) -> str:
    """The choice for new videos: ROTATE, a voice's id, or "" for what pipeline.toml says."""
    saved = store.setting(_KEY)
    if saved and (saved == voices.ROTATE or saved in {n.id for n in voices.available()}):
        return saved
    return voices.ROTATE if _free(cfg) and voices.installed() else ""


def _check(choice: str) -> None:
    if choice == voices.ROTATE and voices.installed():
        return
    if choice not in {n.id for n in voices.available()}:
        raise VietdubError("Giọng đọc này không có, hoặc chưa cài. Hãy tải lại trang và chọn lại.")


def choose(store: Store, choice: str) -> None:
    _check(choice)
    store.set_setting(_KEY, choice)


def _pick(store: Store, choice: str) -> str:
    if choice != voices.ROTATE:
        return choice
    n = int(store.setting(_NEXT) or 0)
    store.set_setting(_NEXT, str(n + 1))
    return voices.ROTATION[n % len(voices.ROTATION)]


def assign(store: Store, video_id: str, choice: str) -> None:
    """Give one video its voice before it is made."""
    _check(choice)
    store.set_setting(f"narrator:{video_id}", _pick(store, choice))


def of(cfg: Config, store: Store, video: dict) -> str | None:
    if cfg.dubbing["tts"] != "edge":
        return cfg.dubbing["voice"]
    saved = store.setting(f"narrator:{video['id']}")
    if saved:
        return saved
    slug = Item(id=video["id"], source=video["source"], title=video["title"] or "", page_url="", license="owned").slug()
    folders = {cfg.library / "dubbed" / slug, *([] if not video["out_dir"] else [cfg.library / video["out_dir"]])}
    if any(next(f.glob("work/clips/*_raw.*"), None) for f in folders):
        return cfg.dubbing["voice"]  # begun before voices could be chosen
    voice = _pick(store, chosen(cfg, store))
    if voice:
        store.set_setting(f"narrator:{video['id']}", voice)
    return voice or cfg.dubbing["voice"]
