"""The Vietnamese voices to choose from. The local ones (VieNeu-TTS, Apache 2.0) run on this
machine, so no online service can drop them; "vieneu:<name>" is how they are written everywhere."""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass

LOCAL = "vieneu:"
ROTATE = "rotate"  # each video the next voice of ROTATION


@dataclass(frozen=True)
class Narrator:
    id: str
    label: str
    gender: str
    region: str
    sample: str  # file in web/static/voices
    tempo: float = 1.0  # evens out how fast the local voices read


def _local(name: str, gender: str, region: str, style: str, sample: str, tempo: float = 1.0) -> Narrator:
    return Narrator(LOCAL + name, f"{name}: {'nam' if gender == 'male' else 'nữ'} miền {region}, {style}", gender, region, sample, tempo)


# Picked from the package's own voices by having speech recognition listen to them.
NARRATORS = (
    _local("Thiện Minh", "male", "Bắc", "kể chuyện", "thien-minh", 0.9),
    _local("Thanh Bình", "male", "Bắc", "kể chuyện", "thanh-binh", 0.9),
    _local("Hải Đăng", "male", "Bắc", "tự nhiên", "hai-dang", 0.92),
    _local("Quỳnh Anh", "female", "Bắc", "đọc truyện", "quynh-anh"),
    _local("Ngọc Linh", "female", "Bắc", "kể chuyện", "ngoc-linh"),
    _local("Mai Anh", "female", "Bắc", "tin tức", "mai-anh"),
    _local("Quang Sơn", "male", "Trung", "tự nhiên", "quang-son"),
    _local("Ngọc Trân", "female", "Trung", "tự nhiên", "ngoc-tran"),
    _local("Đức Trí", "male", "Nam", "đọc truyện", "duc-tri", 1.1),
    _local("Thái Sơn", "male", "Nam", "kể chuyện", "thai-son"),
    _local("Minh Triết", "male", "Nam", "tin tức", "minh-triet", 0.9),
    _local("Thục Đoan", "female", "Nam", "kể chuyện", "thuc-doan"),
    _local("Mỹ Duyên", "female", "Nam", "đọc truyện", "my-duyen", 1.05),
    _local("Kim Thanh", "female", "Nam", "đọc truyện", "kim-thanh", 1.12),
    Narrator("vi-VN-HoaiMyNeural", "Hoài My: nữ, giọng qua mạng của Microsoft (giọng cũ)", "female", "Nam", "hoai-my"),
    Narrator("vi-VN-NamMinhNeural", "Nam Minh: nam, giọng qua mạng của Microsoft", "male", "Bắc", "nam-minh"),
)
ROTATION = tuple(LOCAL + n for n in ("Thiện Minh", "Quỳnh Anh", "Đức Trí", "Mai Anh", "Thanh Bình", "Thục Đoan", "Hải Đăng", "Kim Thanh"))


def installed() -> bool:
    return importlib.util.find_spec("vieneu") is not None


def available() -> list[Narrator]:
    here = installed()
    return [n for n in NARRATORS if here or not n.id.startswith(LOCAL)]
