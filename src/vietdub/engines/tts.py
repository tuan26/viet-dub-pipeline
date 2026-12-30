from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

from .. import languages
from . import voices
from ..models import TransientError, VietdubError, VoiceBusy

SynthFn = Callable[[str, Path], Path]  # (text, path without suffix) -> written audio file


def edge(voice: str = "vi-VN-HoaiMyNeural", retries: int = 6, pause: float = 2,
         pitch: str = "+0Hz", rate: str = "+0%") -> SynthFn:
    """Microsoft Edge online voices via the unofficial edge-tts package (needs internet)."""
    try:
        import edge_tts
    except ImportError:
        raise VietdubError("Chưa cài edge-tts. Chạy: pip install 'vietdub[tts]' — hoặc dùng --tts piper.")
    import asyncio
    import os

    # aiohttp ignores proxy environment variables unless told, so pass it explicitly.
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")

    def synth(text: str, stem: Path) -> Path:
        out = stem.with_suffix(".mp3")
        # The service drops a request now and then; when it is busy it needs a minute or two,
        # so each wait is twice the one before (2, 4, 8, 16, 32 seconds).
        for attempt in range(1, retries + 1):
            try:
                asyncio.run(edge_tts.Communicate(text, voice, proxy=proxy, pitch=pitch, rate=rate).save(str(out)))
                time.sleep(pause * 0.15)  # a film is over a hundred requests: do not send them in one burst
                return out
            except Exception as exc:  # the library raises many network error types
                out.unlink(missing_ok=True)
                if isinstance(exc, ValueError) and str(exc).startswith("Invalid"):  # a wrong voice name: waiting will not help
                    raise VietdubError(f"Giọng đọc “{voice}” không dùng được: {exc}") from None
                if attempt == retries:
                    # "No audio" can be the sentence's own fault, so that one may not wait for ever.
                    silent = type(exc).__name__ == "NoAudioReceived" or "No audio" in str(exc)
                    raise (TransientError if silent else VoiceBusy)(
                        f"Máy chủ giọng đọc miễn phí (edge-tts) không trả lời sau {retries} lần thử. Các câu đã đọc vẫn được giữ. "
                        f"Câu đang đọc: {text[:60]!r}. Chi tiết: {str(exc)[:200]}") from None
                time.sleep(pause * 2 ** (attempt - 1))
        return out

    return synth


_local = None  # the loaded model: a gigabyte of memory, so one for the whole process


def vieneu(voice: str) -> SynthFn:
    """Voices that run on this machine. The first use downloads about 600 MB."""
    name = voice.removeprefix(voices.LOCAL)
    if not voices.installed():
        raise VietdubError("Chưa cài bộ giọng đọc trên máy. Chạy: pip install -e '.[all]' rồi thử lại.")
    tempo = next((n.tempo for n in voices.NARRATORS if n.id == voice), None)
    if tempo is None:
        raise VietdubError(f"Giọng đọc “{name}” không có trong danh sách.")

    def synth(text: str, stem: Path) -> Path:
        global _local
        import os

        out = stem.with_suffix(".wav")
        plain, part = (stem.with_name(f"{kind}-{stem.name}.wav") for kind in ("plain", "part"))  # "<stem>.*" would count as finished
        if _local is None:
            from vieneu import Vieneu

            threads = int(os.environ.get("VIETDUB_CPU_THREADS") or 0)
            try:
                _local = Vieneu(**({"threads": threads} if threads else {}))
            except Exception as exc:  # the download needs the network once; later runs do not
                raise VoiceBusy(f"Chưa tải xong bộ giọng đọc trên máy (cần mạng ở lần đầu, khoảng 600 MB): {str(exc)[:200]}") from None
        import subprocess

        import soundfile

        audio = _local.infer(text, voice=name)
        if not len(audio):
            raise TransientError(f"Giọng “{name}” không đọc được câu {text[:60]!r}.")
        soundfile.write(str(plain), audio, 48000, format="WAV")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(plain), "-af", f"atempo={tempo}", "-f", "wav", str(part)], check=True)
        plain.unlink()
        part.replace(out)  # a half-written clip must never be taken for a finished one
        return out

    return synth


def speak(voice: str, pitch: str = "+0Hz", rate: str = "+0%", retries: int = 6) -> SynthFn:
    """A voice by its name, whichever engine it belongs to."""
    return vieneu(voice) if voice.startswith(voices.LOCAL) else edge(voice, retries=retries, pitch=pitch, rate=rate)


def piper(model: str | None) -> SynthFn:
    """Offline Piper voices. ``model`` is the path to a Vietnamese .onnx voice file."""
    import importlib.util
    import sys

    # Installed in the same environment it is run as a module, so it works without
    # the environment's bin directory on PATH.
    if importlib.util.find_spec("piper") is not None:
        command = [sys.executable, "-m", "piper"]
    elif shutil.which("piper"):
        command = ["piper"]
    else:
        raise VietdubError("Không tìm thấy Piper. Cài bằng: pip install piper-tts")
    if not model:
        raise VietdubError("Piper cần --voice trỏ tới file giọng .onnx tiếng Việt.")

    def synth(text: str, stem: Path) -> Path:
        out = stem.with_suffix(".wav")
        proc = subprocess.run(
            [*command, "--model", model, "--output_file", str(out)],
            input=text, capture_output=True, text=True,
        )
        if proc.returncode != 0 or not out.exists():
            raise VietdubError("piper lỗi:\n" + "\n".join(proc.stderr.strip().splitlines()[-3:]))
        return out

    return synth


def beep() -> SynthFn:
    """Placeholder voice: a tone whose length follows the text. For dry runs and tests."""

    def synth(text: str, stem: Path) -> Path:
        out = stem.with_suffix(".wav")
        seconds = max(0.3, len(text.split()) * 0.28)
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
             f"sine=frequency=440:duration={seconds:.2f}", str(out)],
            check=True,
        )
        return out

    return synth


def get(name: str, voice: str | None, target: str = "vi", retries: int = 6) -> SynthFn:
    if target != "vi":
        voice = None  # the configured voice is a Vietnamese one
        if name == "piper":
            raise VietdubError("Piper ở đây chỉ dùng cho giọng tiếng Việt; dùng --tts edge cho ngôn ngữ khác.")
    if name == "edge":
        return speak(voice or languages.get(target).female, retries=retries)
    if name == "piper":
        return piper(voice)
    if name == "beep":
        return beep()
    raise VietdubError(f"Bộ giọng đọc '{name}' không có. Chọn: edge, piper, beep.")
