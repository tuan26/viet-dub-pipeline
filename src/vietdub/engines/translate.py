"""Translation through any OpenAI-compatible chat endpoint (Ollama, Gemini, Groq, ...)."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .. import keys, languages, usage
from ..models import Segment, TransientError, VietdubError

PRESETS = {
    # name: (base_url, default model, env var holding the API key or None)
    "ollama": ("http://localhost:11434/v1", "gemma3:12b", None),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash-lite", "GEMINI_API_KEY"),
    "deepseek": ("https://api.deepseek.com", "deepseek-flash", "DEEPSEEK_API_KEY"),
    "openai": ("https://api.openai.com/v1", "gpt-6-luna", "OPENAI_API_KEY"),
}
KEY_PAGES = {"gemini": "https://aistudio.google.com/apikey", "deepseek": "https://platform.deepseek.com/api_keys",
             "openai": "https://platform.openai.com/api-keys"}
PRIORITY = ("deepseek", "openai", "gemini")  # the order in which "auto" tries the services that have a key
NAMES = ("auto", *PRESETS)
LABELS = {"ollama": "Ollama (trên máy này)", "gemini": "Gemini", "deepseek": "DeepSeek", "openai": "OpenAI", "none": "không dùng AI"}
on_switch: Callable[[str], None] = print  # told when "auto" gives up on a service
# These think before answering unless told not to, which is slow and billed; dubbing lines do not need it.
_NO_THINKING = ("deepseek", "openai")

SYSTEM = (
    "Bạn là biên dịch viên lồng tiếng phim. Dịch từng câu thoại sang tiếng Việt tự nhiên, "
    "đúng xưng hô theo quan hệ nhân vật, ngắn gọn để đọc vừa thời lượng câu gốc. "
    "Giữ nhất quán tên riêng. Chỉ trả về một mảng JSON các chuỗi, đúng số lượng và thứ tự câu được đưa vào."
)

# Candidate prompt: explicit rules for the error types seen in real runs.
SYSTEM_STRICT = (
    "Bạn là biên dịch viên lồng tiếng phim, dịch hội thoại sang tiếng Việt.\n"
    "Quy tắc bắt buộc:\n"
    "1. Giữ đúng nghĩa phủ định, so sánh (ít hơn/nhiều hơn/chưa đến), con số, giờ giấc, ngày tháng.\n"
    "2. Thành ngữ, tiếng lóng: dịch theo NGHĨA, không dịch từng chữ.\n"
    "3. Không để sót từ nước ngoài; chỉ giữ nguyên tên riêng. Tên người Trung Quốc chuyển sang âm Hán-Việt.\n"
    "4. Xưng hô theo quan hệ nhân vật trong ngữ cảnh (mẹ-con, sếp-nhân viên, bạn bè) và giữ nhất quán.\n"
    "5. Câu ngắn gọn, tự nhiên như lời nói, đọc vừa thời lượng câu gốc.\n"
    "Chỉ trả về một mảng JSON các chuỗi, đúng số lượng và thứ tự câu được đưa vào, không giải thích."
)
PROMPTS = {"basic": SYSTEM, "strict": SYSTEM_STRICT}

# Other target languages. The Vietnamese prompts above stay as they were measured.
_TARGET_NOTES = {
    "en": "4. Write natural spoken American English with contractions; keep each character's tone consistent.\n",
    "ja": "4. Write natural spoken Japanese in kanji and kana, with the politeness level that fits the characters' "
          "relationship, used consistently. Write foreign names in katakana.\n",
}
_TARGET_NAMES = {"en": "English", "ja": "Japanese"}


def system_for(target: str) -> str:
    if target == "vi":
        return SYSTEM_STRICT
    name = _TARGET_NAMES[target]
    return (f"You are a film dubbing translator. Translate dialogue into {name}.\nRules:\n"
            "1. Keep negation, comparisons, numbers, times and dates exactly.\n"
            "2. Translate idioms and slang by meaning, not word for word.\n"
            f"3. Leave no words in any language other than {name}, except proper names.\n" + _TARGET_NOTES[target] +
            "5. Keep lines short and easy to say within the length of the original line.\n"
            "Return only a JSON array of strings, the same number of lines in the same order, with no explanation.")


ChatFn = Callable[[str, str], str]


class KeyRejected(VietdubError):
    """The service does not accept this key."""


@dataclass
class ChatConfig:
    base_url: str
    model: str
    api_key: str | None = None
    temperature: float = 0.0
    reasoning_effort: str | None = None
    timeout: float = 300
    service: str = ""

    @classmethod
    def from_preset(cls, name: str, model: str | None, base_url: str | None, key: str | None = None) -> "ChatConfig | AutoChat":
        if name == "auto":
            if model or base_url:
                raise VietdubError("model và base_url chỉ dùng khi chọn một dịch vụ cụ thể, không dùng với auto.")
            return AutoChat()
        if name not in PRESETS:
            raise VietdubError(f"Bộ dịch '{name}' không có. Chọn: {', '.join(NAMES)}, none.")
        url, default_model, key_env = PRESETS[name]
        key = key or (keys.get(key_env) if key_env else None)
        if key_env and not key:
            raise VietdubError(f"Thiếu khoá của '{name}'. Nhập ở trang Khoá AI trên dashboard, hoặc đặt biến môi trường {key_env}.")
        return cls(base_url or url, model or default_model, key, reasoning_effort="none" if name in _NO_THINKING else None, service=name)

    def chat(self, system: str, user: str) -> str:
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(self.base_url.rstrip("/") + "/chat/completions", json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.load(resp)
            host = urllib.parse.urlsplit(self.base_url).hostname
            usage.record(self.service, self.model, data, local=self.service == "ollama" and host in ("localhost", "127.0.0.1", "ollama"))
            return data["choices"][0]["message"]["content"] or ""
        except urllib.error.HTTPError as exc:
            message, code = _error(exc)
            if self.api_key and len(self.api_key) >= 8:
                message = message.replace(self.api_key, "…")
            # not every model takes these two settings: drop the one it names and ask again
            for name in ("temperature", "reasoning_effort"):
                if exc.code == 400 and name in body and name in message:
                    setattr(self, name, None)
                    return self.chat(system, user)
            raise self._explain(exc.code, message, code)
        except (OSError, KeyError, IndexError, ValueError) as exc:
            raise TransientError(f"Gọi bộ dịch tại {self.base_url} thất bại: {exc}")

    def _explain(self, status: int, message: str, code: str) -> VietdubError:
        """What a person can do about it. Only problems that pass by themselves are retried."""
        host = urllib.parse.urlsplit(self.base_url).netloc
        if status == 401 or status == 403 or re.search(r"api key not valid|valid api key", message, re.I):
            # the answer may quote part of the key, so it is not repeated
            return KeyRejected(f"{host} từ chối khoá API (HTTP {status}). Kiểm tra lại khoá và quyền của khoá.")
        if status == 402 or code == "insufficient_quota":
            return VietdubError(f"Tài khoản tại {host} đã hết tiền hoặc chưa nạp tiền.")
        if status == 404:
            return VietdubError(f"{host} không có model '{self.model}'. Đặt tên model khác trong [dubbing] model. {message}".strip())
        kind = TransientError if status in (408, 409, 425, 429) or status >= 500 else VietdubError
        return kind(f"Gọi AI tại {host} thất bại: HTTP {status} {message}".strip())


def available() -> list[str]:
    """The services that have a key, best first."""
    return [n for n in PRIORITY if keys.get(PRESETS[n][2])]


class AutoChat:
    """Uses the first service in ``PRIORITY`` that has a key and works. One that fails is left
    out for the rest of this job; the next job starts from the top again."""

    def __init__(self):
        self.left = [(n, ChatConfig.from_preset(n, None, None)) for n in available()]
        if not self.left:
            raise VietdubError("Chưa có khoá AI nào. Nhập khoá DeepSeek, OpenAI hoặc Gemini ở trang Khoá AI trên dashboard.")
        self.problems: list[tuple[str, VietdubError]] = []

    def chat(self, system: str, user: str) -> str:
        while self.left:
            name, service = self.left[0]
            try:
                return service.chat(system, user)
            except VietdubError as exc:
                self.problems.append((name, exc))
                self.left.pop(0)
                if self.left:
                    on_switch(f"{LABELS[name]} không dùng được, chuyển sang {LABELS[self.left[0][0]]}. Lý do: {exc}")
        kind = TransientError if any(isinstance(e, TransientError) for _, e in self.problems) else VietdubError
        raise kind("Không dịch vụ AI nào dùng được. " + " | ".join(f"{LABELS[n]}: {e}" for n, e in self.problems))


def _error(exc: urllib.error.HTTPError) -> tuple[str, str]:
    """(message, code) from an OpenAI-style error answer."""
    try:
        data = json.loads(exc.read())
        data = data[0] if isinstance(data, list) else data  # Gemini wraps it in a list
        error = data.get("error") or {}
        return (str(error.get("message") or "")[:300], str(error.get("code") or "")) if isinstance(error, dict) else (str(error)[:300], "")
    except (ValueError, AttributeError, IndexError, OSError):
        return "", ""


def _parse_list(reply: str, expected: int) -> list[str] | None:
    match = re.search(r"\[.*\]", reply, re.S)
    if not match:
        return None
    try:
        items = json.loads(match.group(0))
    except ValueError:
        return None
    if len(items) != expected or not all(isinstance(x, str) and x.strip() for x in items):
        return None
    return [x.strip() for x in items]


_FOREIGN = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")  # Chinese, kana, Korean
REMINDER = "\nLưu ý: chỉ viết bằng tiếng Việt, không để lại chữ Trung, Nhật, Hàn hay nguyên văn câu gốc."


def _suspect(source: str, translation: str, target: str = "vi") -> bool:
    """A line the model failed to translate: foreign script left in, or the source echoed back."""
    if target != "vi" and languages.foreign(translation, target):
        return True
    return (target != "ja" and bool(_FOREIGN.search(translation))) or (
        len(source.split()) > 2 and translation.strip().lower() == source.strip().lower())


def _plain_line(reply: str) -> str:
    """Models answer a one-line request as bare text, a JSON array, a JSON object or a
    fenced block; take the first string whichever it is."""
    body = re.sub(r"^```\w*\s*|\s*```$", "", reply.strip())
    try:
        value = json.loads(body)
        while isinstance(value, (list, dict)) and value:
            value = next(iter(value.values())) if isinstance(value, dict) else value[0]
        body = value if isinstance(value, str) else ""
    except ValueError:
        body = body.splitlines()[0] if body else ""
    return body.strip().strip('"“”').strip()


@usage.step("shorten")
def shorten(seg: Segment, chat: ChatFn, max_words: int, target: str = "vi") -> str | None:
    """Ask for a tighter wording of a line that does not fit its time slot.
    Returns None when the model does not produce a shorter line in the target language."""
    if target != "vi":
        name, unit = _TARGET_NAMES[target], "characters" if target == "ja" else "words"
        reply = chat(
            f"You edit dubbing dialogue. Rewrite the {name} line to be shorter. Keep the main meaning, numbers and "
            "negation. Return only the rewritten line, with no explanation.",
            f"Original: {seg.text}\nCurrent {name} line: {seg.translation}\nRewrite in at most {max_words} {unit}.")
    else:
        reply = chat(
            "Bạn biên tập lời thoại lồng tiếng. Viết lại câu tiếng Việt cho ngắn hơn, giữ ý chính, "
            "giữ nguyên xưng hô, con số và phủ định. Chỉ trả về đúng câu đã viết lại, không giải thích.",
            f"Câu gốc: {seg.text}\nBản dịch hiện tại: {seg.translation}\nViết lại trong tối đa {max_words} tiếng.",
        )
    text = _plain_line(reply)
    if not text or _suspect(seg.text, text, target):
        return None
    return text if languages.size(text, target) < languages.size(seg.translation, target) else None


@usage.step("translate")
def translate(
    segments: list[Segment],
    chat: ChatFn,
    source_language: str | None = None,
    glossary: str = "",
    batch_size: int = 40,
    system: str | None = None,
    retries: int = 2,
    target: str = "vi",
) -> list[int]:
    """Fill ``translation`` on every segment and return the indexes of lines that are
    still not in the target language after retrying. Batches keep context between lines; a malformed
    batch reply, or a line left untranslated, is retried one line at a time."""
    system = system or system_for(target)
    unresolved: list[int] = []

    def ask(count: int) -> str:
        if target == "vi":
            return f"Dịch {count} câu thoại sau{lang}.{notes}"
        return f"Translate the following {count} line(s) of dialogue into {_TARGET_NAMES[target]}{lang}.{notes}"

    def one(seg: Segment, extra: str = "") -> str | None:
        for _ in range(retries + 1):
            single = _parse_list(
                chat(system, f"{ask(1)}{extra}\n" + json.dumps([seg.text], ensure_ascii=False)), 1)
            if single is not None and not _suspect(seg.text, single[0], target):
                return single[0]
        return single[0] if single is not None else None

    origin = "ngôn ngữ gốc" if target == "vi" else "source language"
    lang = f" ({origin}: {source_language})" if source_language else ""
    reminder = REMINDER if target == "vi" else f"\nNote: write only in {_TARGET_NAMES[target]}; do not repeat the original line."
    notes = f"\nBảng tên riêng và xưng hô cần tuân theo:\n{glossary}\n" if glossary.strip() else ""
    for start in range(0, len(segments), batch_size):
        batch = segments[start : start + batch_size]
        prompt = (
            f"{ask(len(batch))}\n"
            + json.dumps([s.text for s in batch], ensure_ascii=False)
        )
        result = _parse_list(chat(system, prompt), len(batch))
        if result is None:
            result = []
            for seg in batch:
                text = one(seg)
                if text is None:
                    raise VietdubError(f"Bộ dịch trả về sai định dạng ở câu {seg.index}: {seg.text!r}")
                result.append(text)
        for seg, text in zip(batch, result):
            if _suspect(seg.text, text, target):
                text = one(seg, reminder) or text
                if _suspect(seg.text, text, target):
                    unresolved.append(seg.index)
            seg.translation = text
    return unresolved


@usage.step("check")
def try_out(chat: ChatConfig) -> str:
    """Translate one short line to see whether the key and the model work. Returns the translation."""
    line = Segment(1, 0.0, 3.0, "Good morning, how are you today?")
    chat.timeout = 60
    translate([line], chat.chat, "en")
    return line.translation
