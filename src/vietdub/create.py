"""Make a narrated video from nothing: topic -> reference article -> script -> pictures -> film.

The result is a silent film plus the narration as timed Vietnamese lines. Reading it aloud,
checking, other languages and shorts are the ordinary pipeline. Every step is saved in the
work folder, so an interrupted run continues.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from . import languages, media, usage
from .engines.tts import SynthFn
from .ingest import net
from .ingest.commons import API as COMMONS, _plain
from .ingest.licenses import normalize
from .models import Segment, VietdubError

ChatFn = Callable[[str, str], str]
GetJson = Callable[[str, dict], dict]
MIN_REFERENCE = 2000  # characters; less than this is not enough for a video
IMAGE_LICENSES = ("cc0", "public-domain", "cc-by")  # share-alike would bind the whole film
MAX_IMAGES = 14  # each one is credited in the description, which has a size limit
FPS, SIZE = 25, "1920x1080"

_EDITOR = ("Bạn là biên tập viên của một kênh video kiến thức tiếng Việt. Chỉ trả về JSON đúng dạng được yêu cầu, "
           "không giải thích, không thêm chữ nào khác.")


@dataclass
class Picture:
    file: str
    credit: str


def _json(reply: str, kind: type):
    """The first JSON value of the wanted kind in a model's reply, or None."""
    opening = "[" if kind is list else "{"
    decoder = json.JSONDecoder()
    for m in re.finditer(re.escape(opening), reply):
        try:
            value, _ = decoder.raw_decode(reply[m.start():])
        except ValueError:
            continue
        if isinstance(value, kind):
            return value
    return None


# --- topic
def suggest_topics(chat: ChatFn, theme: str, used: list[str], trending: list[str]) -> list[dict]:
    """[{"title", "wiki", "search"}], best first. Titles of popular videos only show what people like."""
    user = (f"Lĩnh vực của kênh: {theme}\n"
            + ("Tiêu đề đang được xem nhiều (chỉ để biết người xem quan tâm gì, không được chép lại):\n- "
               + "\n- ".join(trending[:20]) + "\n" if trending else "")
            + ("Đã làm rồi, không được trùng:\n- " + "\n- ".join(used[-40:]) + "\n" if used else "")
            + "Đề xuất 6 chủ đề cho một video giải thích ngắn. Mỗi chủ đề phải có bài riêng trên Wikipedia tiếng Việt.\n"
            "Không chọn: lời khuyên sức khoẻ hoặc tài chính, chính trị, tội phạm, thảm hoạ, người đang sống.\n"
            'Dạng trả về: [{"title": "tiêu đề hấp dẫn nhưng đúng sự thật, dưới 80 ký tự", "wiki": "tên bài Wikipedia", "search": "1-4 English words to find videos about it"}]')
    seen = {t.lower() for t in used}
    for _ in range(2):
        rows = _json(chat(_EDITOR, user), list) or []
        good = [{"title": str(r["title"]).strip()[:100], "wiki": str(r["wiki"]).strip()[:100], "search": str(r.get("search") or "").strip()[:100]} for r in rows
                if isinstance(r, dict) and str(r.get("title") or "").strip() and str(r.get("wiki") or "").strip()]
        good = [g for g in good if g["title"].lower() not in seen]
        if good:
            return good
        user += "\nLần trước bạn trả lời sai dạng hoặc trùng chủ đề cũ. Hãy trả về đúng mảng JSON với chủ đề mới."
    raise VietdubError("AI không đề xuất được chủ đề mới.")


def reference(topic: str, get_json: GetJson = net.get_json) -> dict | None:
    """The Wikipedia article about ``topic``, Vietnamese first; None when none is long enough."""
    for code in ("vi", "en"):
        data = get_json(f"https://{code}.wikipedia.org/w/api.php", {
            "action": "query", "format": "json", "generator": "search", "gsrsearch": topic, "gsrlimit": "1", "gsrnamespace": "0",
            "prop": "extracts|info|pageprops", "explaintext": "1", "inprop": "url"})
        for page in (data.get("query", {}).get("pages") or {}).values():
            text = re.split(r"\n==+ *(?:Tham khảo|Chú thích|Xem thêm|Liên kết ngoài|References|See also|External links|Notes) *==+",
                            page.get("extract") or "")[0]
            if len(text) >= MIN_REFERENCE and "disambiguation" not in page.get("pageprops", {}):
                return {"title": page["title"], "url": page.get("fullurl", ""), "text": text, "language": code}
    return None


# --- script
def _relevant(text: str, about: str, limit: int) -> str:
    """The paragraphs that share most words with ``about``, in their original order: small
    models lose track of long references."""
    words = {w for w in re.findall(r"\w+", about.lower()) if len(w) > 2}
    parts = [p.strip() for p in text.split("\n") if len(p.strip()) > 40]
    ranked = sorted(range(len(parts)), key=lambda i: (-len(words & set(re.findall(r"\w+", parts[i].lower()))), i))
    chosen, size = [], 0
    for i in ranked:
        if size + len(parts[i]) > limit and chosen:
            continue
        chosen.append(i)
        size += len(parts[i])
    return "\n".join(parts[i] for i in sorted(chosen))[:limit]


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[.,](?=\d)", "", n).lstrip("0") or "0" for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


def check_lines(lines: list, known_numbers: set[str]) -> tuple[list[str], list[str]]:
    """(usable lines, what was wrong with the others)."""
    good, problems = [], []
    for raw in lines:
        line = " ".join(raw.split()).strip("-•* ") if isinstance(raw, str) else ""
        invented = _numbers(line) - known_numbers
        if not 3 <= len(line.split()) <= 45:
            problems.append(f"độ dài không phù hợp: {line[:60]}")
        elif languages.foreign(line, "vi") or re.search(r"https?:|[{}\[\]<>#]", line):
            problems.append(f"có ký tự lạ: {line[:60]}")
        elif invented:
            problems.append(f"số {', '.join(sorted(invented))} không có trong tài liệu: {line[:60]}")
        else:
            good.append(line)
    return good, problems


def write_script(chat: ChatFn, topic: str, article: dict, minutes: float, log: Callable[[str], None]) -> dict | None:
    """{"title", "sections": [{"heading", "image", "lines"}]}; None when the article does not cover the topic."""
    count = max(3, min(10, round(minutes * 1.5)))
    per_section = max(4, round(minutes * 60 / 5.5 / count))  # a spoken line takes about 5.5 seconds
    outline = None
    ask = (f"Chủ đề: {topic}\nTài liệu “{article['title']}”:\n{_relevant(article['text'], topic, 5000)}\n\n"
           f"Lập dàn ý video gồm đúng {count} phần, chỉ dựa vào tài liệu. Nếu tài liệu không nói về chủ đề này, trả về {{\"ok\": false}}.\n"
           'Dạng trả về: {"ok": true, "title": "tiêu đề đúng với tài liệu, dưới 80 ký tự", '
           '"sections": [{"heading": "tên phần, dưới 8 từ", "image": "2-4 English words describing a photo for this part"}]}')
    for _ in range(2):
        outline = _json(chat(_EDITOR, ask), dict)
        if outline and outline.get("ok") is False:
            return None
        rows = (outline or {}).get("sections")
        if isinstance(rows, list) and len(rows) >= 2 and all(isinstance(r, dict) and str(r.get("heading") or "").strip() for r in rows):
            break
        outline = None
    if not outline:
        raise VietdubError("AI không lập được dàn ý đúng dạng.")
    sections, said, numbers = [], set(), _numbers(article["text"])
    rows = outline["sections"][:count]
    for n, row in enumerate(rows):
        heading = " ".join(str(row["heading"]).split())[:80]
        log(f"Viết kịch bản {n + 1}/{len(rows)}: {heading}")
        role = ("Mở đầu bằng một câu gây tò mò rồi vào nội dung." if n == 0 else
                "Kết thúc bằng một câu tóm lại điều đáng nhớ." if n == len(rows) - 1 else "Nối tiếp phần trước, không chào lại.")
        ask = (f"Video: {outline.get('title') or topic}\nDàn ý: {'; '.join(str(r['heading']) for r in rows)}\n"
               f"Tài liệu:\n{_relevant(article['text'], heading + ' ' + topic, 4500)}\n\n"
               + (f"Câu vừa đọc: {sections[-1]['lines'][-1]}\n" if sections else "")
               + f"Viết lời dẫn cho phần “{heading}”: khoảng {per_section} câu, mỗi câu 10–25 từ, văn nói tự nhiên, dễ nghe. {role}\n"
               "Chỉ dùng thông tin có trong tài liệu, diễn đạt lại bằng lời của bạn, không chép nguyên câu. "
               "Số liệu viết bằng chữ số, đúng như tài liệu.\n"
               'Dạng trả về: ["câu 1", "câu 2"]')
        best: list[str] = []
        for _ in range(3):
            good, problems = check_lines(_json(chat(_EDITOR, ask), list) or [], numbers)
            good = [x for x in dict.fromkeys(good) if x.lower() not in said]
            best = max(best, good, key=len)
            if len(best) >= per_section * 0.6:
                break
            ask += "\nLần trước chưa đạt" + (": " + "; ".join(problems[:4]) if problems else ": thiếu câu hoặc sai dạng") + ". Viết lại."
        if len(best) < 2:
            raise VietdubError(f"AI không viết được lời dẫn đạt yêu cầu cho phần “{heading}”.")
        said.update(x.lower() for x in best)
        sections.append({"heading": heading, "image": " ".join(str(row.get("image") or "").split())[:80], "lines": best})
    title = " ".join(str(outline.get("title") or topic).split())[:100]
    return {"title": title, "sections": sections}


# --- pictures
def find_pictures(query: str, limit: int, get_json: GetJson = net.get_json) -> list[dict]:
    """[{"id", "url", "credit"}] from Wikimedia Commons, only licences that allow this use."""
    data = get_json(COMMONS, {
        "action": "query", "format": "json", "generator": "search", "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": "6",
        "gsrlimit": str(limit * 5), "prop": "imageinfo", "iiprop": "url|extmetadata|size|mime", "iiurlwidth": "1920"})
    found = []
    for page in sorted((data.get("query", {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        meta = {k: str(v.get("value", "")) for k, v in info.get("extmetadata", {}).items()}
        license, artist = normalize(meta.get("License") or meta.get("LicenseShortName")), _plain(meta.get("Artist", ""))[:80]
        if (license not in IMAGE_LICENSES or info.get("mime") not in ("image/jpeg", "image/png") or info.get("width", 0) < 1000
                or not 0.5 <= info.get("width", 0) / max(info.get("height", 0), 1) <= 3 or (license == "cc-by" and not artist)):
            continue
        name = re.sub(r"\.\w+$", "", page.get("title", "").removeprefix("File:"))[:80]
        found.append({"id": page["pageid"], "url": info.get("thumburl") or info["url"],
                      "credit": f"{name} — {artist or 'không rõ tác giả'} ({meta.get('LicenseShortName') or license}) "
                                f"https://commons.wikimedia.org/?curid={page['pageid']}"})
        if len(found) == limit:
            break
    return found


def collect_pictures(script: dict, folder: Path, get_json: GetJson, download: Callable[[str, Path], None],
                     log: Callable[[str], None]) -> list[list[Picture]]:
    """Pictures for every section. One without a match borrows from the others."""
    folder.mkdir(parents=True, exist_ok=True)
    problem: VietdubError | None = None
    used, result, each = set(), [], max(1, min(3, MAX_IMAGES // len(script["sections"])))
    for n, section in enumerate(script["sections"], 1):
        log(f"Tìm ảnh {n}/{len(script['sections'])}")
        chosen: list[Picture] = []
        try:
            for item in find_pictures(section["image"], each + 3, get_json) if section["image"] else []:
                if item["id"] in used or len(chosen) == each:
                    continue
                file = folder / f"{item['id']}{'.png' if item['url'].lower().endswith('.png') else '.jpg'}"
                try:
                    if not file.exists():
                        download(item["url"], file)
                    media._run(["ffmpeg", "-v", "error", "-i", str(file), "-frames:v", "1", "-f", "null", "-"])  # a real picture?
                except VietdubError:
                    file.unlink(missing_ok=True)
                    continue
                used.add(item["id"])
                chosen.append(Picture(file.name, item["credit"]))
        except VietdubError as exc:
            problem = exc
        result.append(chosen)
    found = [p for row in result for p in row]
    if not found:
        raise problem or VietdubError("Không tìm được ảnh nào có giấy phép phù hợp cho chủ đề này. Hãy thử chủ đề khác.")
    return [row or [found[(2 * n) % len(found)]] for n, row in enumerate(result)]


# --- film
def lay_out(script: dict, synth: SynthFn, clips: Path, rest: float = 0.3) -> tuple[list[Segment], list[tuple[float, float]]]:
    """Read every line aloud and give it a slot a little longer than it takes, because the
    same slots must hold the translations. Returns the lines and each section's span."""
    clips.mkdir(parents=True, exist_ok=True)
    lines, spans, at, index = [], [], 0.6, 0
    for section in script["sections"]:
        begin = at
        for text in section["lines"]:
            index += 1
            stem = clips / f"{index:05d}_raw"
            ready = [p for p in clips.glob(f"{stem.name}.*") if p.stat().st_size]
            raw = ready[0] if ready else synth(text, stem)
            tight = clips / f"{index:05d}_trim.wav"
            media.trim_silence(raw, tight)
            slot = max(media.duration(tight), 0.5) * 1.12 + rest
            lines.append(Segment(index, round(at, 2), round(at + slot - 0.1, 2), text, text))
            at += slot
        at += 0.7
        spans.append((0.0 if not spans else begin, at))
    spans[-1] = (spans[-1][0], at + 0.8)
    return lines, spans


def render(pictures: list[list[Picture]], spans: list[tuple[float, float]], folder: Path, out: Path,
           log: Callable[[str], None]) -> None:
    """A silent film of slowly moving pictures. No text on it: every language shares it."""
    shots = []
    for images, (start, end) in zip(pictures, spans):
        n = len(images)
        marks = [round((start + (end - start) * i / n) * FPS) for i in range(n + 1)]  # whole frames, so nothing drifts
        shots += [(images[i], marks[i + 1] - marks[i]) for i in range(n)]
    names = []
    for i, (image, frames) in enumerate(shots, 1):
        log(f"Dựng hình {i}/{len(shots)}")
        name = f"shot_{i:03d}.mp4"
        zoom = f"1+0.08*on/{frames}" if i % 2 else f"1.08-0.08*on/{frames}"
        graph = ("[0:v]format=yuv420p,split[a][b];[a]scale=2560:1440:force_original_aspect_ratio=increase,crop=2560:1440,boxblur=30:2,"
                 "eq=brightness=-0.15[bg];[b]scale=2560:1440:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,"
                 f"zoompan=z='{zoom}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={SIZE}:fps={FPS}")
        media._run(["ffmpeg", "-y", "-v", "error", "-i", str((folder / "images" / image.file).resolve()), "-filter_complex", graph + ",setsar=1,format=yuv420p[v]", "-map", "[v]",
                    "-frames:v", str(frames), "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", name], cwd=folder)
        names.append(name)
    (folder / "shots.txt").write_text("".join(f"file '{n}'\n" for n in names), encoding="utf-8")
    media._run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "shots.txt", "-c", "copy", "-movflags", "+faststart",
                "film.mp4"], cwd=folder)
    out.parent.mkdir(parents=True, exist_ok=True)
    (folder / "film.mp4").replace(out)
    for n in names:
        (folder / n).unlink(missing_ok=True)


@usage.step("script")
def make(out_dir: Path, film: Path, chat: ChatFn, synth: SynthFn, minutes: float, topic: str = "", theme: str = "",
         used: list[str] | None = None, trending: list[str] | None = None, get_json: GetJson = net.get_json,
         download: Callable[[str, Path], None] = net.download, log: Callable[[str], None] = print, article: str = "") -> dict:
    """Write ``film`` and the narration in ``out_dir/work``. Returns {"title", "credits", "source"}."""
    work, folder = out_dir / "work", out_dir / "work" / "create"
    folder.mkdir(parents=True, exist_ok=True)
    plan_file = folder / "script.json"
    if plan_file.exists():
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
    else:
        log("Chọn chủ đề")
        ideas = [{"title": topic, "wiki": article or topic}] if topic else suggest_topics(chat, theme, used or [], trending or [])
        plan = None
        for idea in ideas:
            article = reference(idea["wiki"], get_json)
            script = write_script(chat, idea["title"], article, minutes, log) if article else None
            if script:
                plan = {**script, "article": {k: article[k] for k in ("title", "url", "language")}}
                break
            log(f"Bỏ chủ đề “{idea['title']}”: không có tài liệu phù hợp")
        if not plan:
            raise VietdubError("Không tìm được bài Wikipedia đủ thông tin cho chủ đề" + (f" “{topic}”." if topic else " nào được đề xuất."))
        plan_file.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    pictures_file = folder / "pictures.json"
    if pictures_file.exists():
        pictures = [[Picture(**p) for p in row] for row in json.loads(pictures_file.read_text(encoding="utf-8"))]
    else:
        pictures = collect_pictures(plan, folder / "images", get_json, download, log)
        pictures_file.write_text(json.dumps([[asdict(p) for p in row] for row in pictures], ensure_ascii=False, indent=2), encoding="utf-8")
    log("Đọc lời dẫn")
    lines, spans = lay_out(plan, synth, work / "clips")
    render(pictures, spans, folder, film, log)
    (work / "language.txt").write_text("vi", encoding="utf-8")
    (work / "segments.json").write_text(json.dumps([s.to_dict() for s in lines], ensure_ascii=False, indent=2), encoding="utf-8")
    credits = [f"Wikipedia: {plan['article']['title']} (CC BY-SA 4.0) {plan['article']['url']}"]
    credits += list(dict.fromkeys(f"Photo: {p.credit}" for row in pictures for p in row))
    return {"title": plan["title"], "credits": "\n".join(credits), "source": plan["article"]["url"]}
