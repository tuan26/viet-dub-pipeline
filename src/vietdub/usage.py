"""What the AI services charge for, per step of each video. Token counts come from the
service's own answers; money is those counts times the price list below."""
from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable

STEPS = {"script": "Chọn chủ đề, viết kịch bản", "translate": "Dịch lời thoại", "shorten": "Rút gọn câu đọc không kịp",
         "title": "Dịch tiêu đề", "shorts": "Chọn đoạn hay để cắt Short", "describe": "Viết tiêu đề, mô tả, thẻ", "topic": "Gợi ý chủ đề, từ khoá tìm video", "check": "Thử khoá AI", "other": "Khác"}
# USD per million tokens: input, input the service had cached, output. From the services' price pages, 2026-12-26.
PRICES = {"gpt-6-luna": (0.10, 0.01, 0.50), "deepseek-flash": (0.15, 0.003, 0.60), "gemini-3.5-flash-lite": (0.30, 0.03, 2.50)}
_PEAK_DOUBLE = ("deepseek-flash",)  # twice the price at 01-04 and 06-10 UTC on weekdays

prices: dict[str, tuple] = dict(PRICES)
sink: Callable[..., None] | None = None  # receives every call: video_id, step, service, model, tokens_in, tokens_out, cost
_step: ContextVar[str | None] = ContextVar("step", default=None)
_video: ContextVar[str | None] = ContextVar("video", default=None)


@contextmanager
def step(name: str):
    """Calls inside belong to this step. The outermost one counts: translating a title is "title"."""
    token = _step.set(_step.get() or name)
    try:
        yield
    finally:
        _step.reset(token)


@contextmanager
def video(video_id: str):
    token = _video.set(video_id)
    try:
        yield
    finally:
        _video.reset(token)


def cost(model: str, tokens_in: int, cached: int, tokens_out: int, at: float | None = None) -> float | None:
    """In USD; None when the price is not known."""
    if model not in prices:
        return None
    new, old, out = prices[model]
    total = ((tokens_in - cached) * new + cached * old + tokens_out * out) / 1e6
    t = time.gmtime(at)
    peak = model in _PEAK_DOUBLE and prices[model] == PRICES.get(model) and t.tm_wday < 5 and (1 <= t.tm_hour < 4 or 6 <= t.tm_hour < 10)
    return total * 2 if peak else total


def record(service: str, model: str, answer: dict, local: bool = False) -> None:
    """Note one answered call. Trouble here must never cost the answer that was just paid for."""
    if sink is None:
        return
    try:
        u = answer.get("usage") or {}
        tokens_in, tokens_out = u.get("prompt_tokens"), u.get("completion_tokens")
        known = tokens_in is not None and tokens_out is not None
        if known:
            # some services leave the billed thinking out of completion_tokens but count it in the total
            tokens_out = max(tokens_out, (u.get("total_tokens") or 0) - tokens_in)
            cached = min((u.get("prompt_tokens_details") or {}).get("cached_tokens") or u.get("prompt_cache_hit_tokens") or 0, tokens_in)
        money = 0.0 if local else cost(model, tokens_in, cached, tokens_out) if known else None
        sink(_video.get(), _step.get() or "other", service, model, tokens_in or 0, tokens_out or 0, money)
    except Exception as exc:
        print(f"Không ghi được chi phí AI: {type(exc).__name__}: {exc}", file=sys.stderr)
