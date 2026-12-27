"""The languages a video can be dubbed into, and how text in each is recognised and measured."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .models import VietdubError


@dataclass(frozen=True)
class Language:
    code: str
    label: str  # in Vietnamese, for the interface
    female: str  # edge-tts voices
    male: str
    sample: str


LANGUAGES = {
    "vi": Language("vi", "tiếng Việt", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural", "Xin chào, đây là giọng đọc thử."),
    "en": Language("en", "tiếng Anh", "en-US-JennyNeural", "en-US-GuyNeural", "Hello, this is a voice sample."),
    "ja": Language("ja", "tiếng Nhật", "ja-JP-NanamiNeural", "ja-JP-KeitaNeural", "こんにちは、これは音声サンプルです。"),
}
MAIN = "vi"
ORIGINAL = "orig"  # a version too, but nothing is dubbed: the source video with its own voices
VERSIONS = {ORIGINAL: "video gốc", **{code: lang.label for code, lang in LANGUAGES.items()}}

_CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_VIETNAMESE = re.compile(r"[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
_ENGLISH = set("the a an and is are was were you i it to of in that this we he she they do don't not what have my your for on".split())


def get(code: str) -> Language:
    if code not in LANGUAGES:
        raise VietdubError(f"Chưa hỗ trợ lồng tiếng sang '{code}'. Chọn: {', '.join(LANGUAGES)}.")
    return LANGUAGES[code]


def size(text: str, code: str) -> int:
    """How long a line is: words, or characters for Japanese and Chinese, which have no spaces."""
    return sum(c.isalnum() for c in text) if code in ("ja", "zh") else len(text.split())


def foreign(text: str, code: str) -> bool:
    """True when ``text`` holds writing that does not belong in ``code``."""
    if code == "ja":
        japanese = _KANA.search(text) or _HAN.search(text)
        # a long run of Han characters without any kana is Chinese, not Japanese
        chinese = not _KANA.search(text) and len(_HAN.findall(text)) > 8
        return bool(_HANGUL.search(text) or _VIETNAMESE.search(text) or chinese or (not japanese and len(text.split()) > 3))
    if code == "en":
        return bool(_CJK.search(text) or _VIETNAMESE.search(text))
    return bool(_CJK.search(text))


def guess(texts: list[str]) -> str | None:
    """The language a transcript is written in, or None when it is not clear."""
    text = " ".join(texts)
    letters = sum(c.isalpha() for c in text)
    if not letters:
        return None
    if len(_KANA.findall(text)) / letters > 0.1:
        return "ja"
    if len(_HANGUL.findall(text)) / letters > 0.3:
        return "ko"
    if len(_HAN.findall(text)) / letters > 0.3:
        return "zh"
    if len(_VIETNAMESE.findall(text)) / letters > 0.05:
        return "vi"
    words = re.findall(r"[a-z']+", text.lower())
    return "en" if words and sum(w in _ENGLISH for w in words) / len(words) > 0.2 else None
