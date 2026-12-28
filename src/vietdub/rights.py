"""Rights gate: the pipeline only runs on content the user declares they may dub."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .models import VietdubError

ALLOWED = {
    "owned": "Tôi sở hữu video này",
    "licensed": "Tôi có giấy phép/văn bản cho phép dịch và lồng tiếng",
    "public-domain": "Phạm vi công cộng",
    "cc0": "Creative Commons Zero",
    "cc-by": "Creative Commons Attribution",
    "cc-by-sa": "Creative Commons Attribution-ShareAlike",
}
CREATED = "created"  # the source name of videos this system made itself
_CREATED = {
    "vi": "Video dựng tự động bằng vietdub: lời dẫn do AI viết dựa trên tài liệu tham khảo ở trên và do giọng máy đọc.",
    "en": "Made automatically with vietdub: the narration was written by AI from the references above and is read by a synthetic voice.",
    "ja": "vietdubによる自動制作動画です。ナレーションは上記の参考記事をもとにAIが作成し、合成音声で読み上げています。",
}
_CREDITS = {
    "en": ("Source", "License", "Original author", "English dub generated automatically with vietdub; the content was modified from the original.",
           "This is a clip from the original video and was modified."),
    "ja": ("出典", "ライセンス", "原作者", "日本語吹き替えはvietdubで自動生成され、元の内容から変更されています。", "元の動画から切り抜き、編集したものです。"),
}
NEEDS_ATTRIBUTION = {"cc-by", "cc-by-sa"}


@dataclass
class Rights:
    license: str
    source: str
    attribution: str = ""
    created: bool = False  # made by this system; ``attribution`` lists what it is based on

    def to_dict(self) -> dict:
        return asdict(self)

    def credits(self, language: str = "vi", cut: bool = False, kept: bool = False) -> str:
        """Text for the description of a published video, in that video's language, or English when
        there is no text for it. ``kept``: published as it was, neither dubbed nor cut."""
        if self.created:
            return f"{self.attribution}\n\n{_CREATED[language]}\n"
        if language != "vi":
            source, license, author, dubbed, clipped = _CREDITS.get(language, _CREDITS["en"])
            lines = [f"{source}: {self.source}", f"{license}: {self.license}"]
            if self.attribution:
                lines.append(f"{author}: {self.attribution}")
            return "\n".join(lines + ([] if kept else [clipped if cut else dubbed])) + "\n"
        lines = [f"Nguồn: {self.source}", f"Giấy phép: {self.license} ({ALLOWED[self.license]})"]
        if self.attribution:
            lines.append(f"Tác giả gốc: {self.attribution}")
        if kept:
            return "\n".join(lines) + "\n"
        lines.append("Đây là đoạn cắt từ video gốc, đã được chỉnh sửa." if cut else
                     "Bản lồng tiếng Việt được tạo tự động bằng vietdub; nội dung đã được chỉnh sửa so với bản gốc.")
        return "\n".join(lines) + "\n"


def check_rights(license: str | None, source: str | None, attribution: str | None) -> Rights:
    if not license:
        raise VietdubError(
            "Thiếu --license. Hãy khai báo quyền sử dụng video: " + ", ".join(sorted(ALLOWED))
        )
    key = license.strip().lower()
    if "nc" in key.split("-") or "nd" in key.split("-"):
        raise VietdubError(
            f"Giấy phép '{license}' không cho phép tạo bản phái sinh hoặc dùng thương mại; không thể lồng tiếng."
        )
    if key not in ALLOWED:
        raise VietdubError(
            f"Giấy phép '{license}' không được hỗ trợ. Chọn một trong: " + ", ".join(sorted(ALLOWED))
        )
    if not source or not source.strip():
        raise VietdubError("Thiếu --source (URL hoặc mô tả nguồn gốc video).")
    if key in NEEDS_ATTRIBUTION and not (attribution or "").strip():
        raise VietdubError(f"Giấy phép '{key}' yêu cầu ghi công: thêm --attribution \"Tên tác giả\".")
    return Rights(key, source.strip(), (attribution or "").strip())


def rights_of(video: dict) -> Rights:
    """The rights of a video in the database, checked again."""
    source = (video["page_url"] or "") + (f" — {video['permission']}" if video["permission"] else "")
    rights = check_rights(video["license"], source, video["attribution"])
    rights.created = video["source"] == CREATED
    return rights
