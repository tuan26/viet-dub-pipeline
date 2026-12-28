from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .models import NoSpeech, ReviewNeeded, Segment, VietdubError
from .rights import ALLOWED, Rights, check_rights


def _engine_options() -> argparse.ArgumentParser:
    e = argparse.ArgumentParser(add_help=False)
    e.add_argument("--lang", help="Ngôn ngữ gốc, ví dụ zh, ko, ja, en (mặc định: tự nhận)")
    e.add_argument("--asr-model", default="small", help="Model faster-whisper (mặc định: small)")
    e.add_argument("--translator", default="ollama",
                   help="auto (dịch vụ đầu tiên có khoá), ollama, gemini, deepseek, openai, hoặc none nếu phụ đề đã là tiếng Việt (mặc định: ollama)")
    e.add_argument("--model", help="Tên model dịch")
    e.add_argument("--base-url", help="Endpoint OpenAI-compatible khác cho bộ dịch")
    e.add_argument("--glossary", type=Path, help="File text: tên riêng và xưng hô cần giữ")
    e.add_argument("--tts", default="edge", help="edge, piper, beep (mặc định: edge)")
    e.add_argument("--voice", help="Giọng edge-tts (vd vi-VN-NamMinhNeural) hoặc file .onnx của Piper")
    e.add_argument("--speakers", nargs="?", const="auto", metavar="N",
                   help="Mỗi nhân vật một giọng; thêm số N nếu biết số nhân vật")
    e.add_argument("--review", action="store_true",
                   help="Dừng sau khi nhận diện người nói để bạn nghe, sửa và duyệt vai trước khi tạo giọng")
    e.add_argument("--cast", metavar="S1=male,S2=female",
                   help="Chỉ định giới tính giọng cho từng nhân vật khi máy đoán sai")
    e.add_argument("--speaker-model", type=Path, default=Path("models/3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx"),
                   help="File model người nói (.onnx, loại sherpa-onnx đọc được)")
    e.add_argument("--separate", action="store_true", help="Dùng Demucs giữ lại nhạc nền, bỏ giọng gốc")
    e.add_argument("--max-speed", type=float, default=1.4, help="Tăng tốc giọng đọc tối đa (mặc định 1.4)")
    e.add_argument("--force", action="store_true", help="Chạy lại mọi bước, bỏ qua kết quả đã lưu")
    return e


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vietdub", description="Tự động lồng tiếng Việt cho video.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    engines = _engine_options()

    r = sub.add_parser("run", parents=[engines], help="Lồng tiếng Việt cho một video")
    r.add_argument("video", type=Path)
    r.add_argument("-o", "--out", type=Path, default=Path("out"), help="Thư mục kết quả (mặc định: out)")
    r.add_argument("--license", help="Quyền sử dụng video: " + ", ".join(sorted(ALLOWED)))
    r.add_argument("--source", help="URL hoặc mô tả nguồn gốc video")
    r.add_argument("--attribution", help="Tên tác giả gốc (bắt buộc với cc-by, cc-by-sa)")
    r.add_argument("--to", default="vi", metavar="vi,en,ja",
                   help="Ngôn ngữ lồng tiếng, cách nhau bằng dấu phẩy (mặc định: vi). Bản khác tiếng Việt nằm trong thư mục con")
    r.add_argument("--shorts", type=int, default=0, metavar="N", help="Cắt thêm N Short 9:16 cho mỗi ngôn ngữ, vào thư mục con shorts")
    r.add_argument("--cut-permitted", action="store_true", help="Văn bản cho phép bao gồm cắt ngắn (giấy phép licensed)")
    r.add_argument("--srt", type=Path, help="Phụ đề có sẵn; bỏ qua bước nhận dạng giọng nói")

    lib = argparse.ArgumentParser(add_help=False)
    lib.add_argument("--library", type=Path, default=Path("library"), help="Thư mục thư viện (mặc định: library)")

    b = sub.add_parser("batch", parents=[engines, lib], help="Lồng tiếng mọi video đã tải trong thư viện")
    b.add_argument("--limit", type=int, default=10)

    ai = sub.add_parser("ai", help="Kiểm tra khoá và model AI bằng một câu dịch thử")
    ai.add_argument("name", nargs="?", choices=["ollama", "gemini", "deepseek", "openai"], help="Bỏ trống: thử mọi dịch vụ đã đặt khoá")
    ai.add_argument("--model", help="Model muốn thử (mặc định: model mặc định của dịch vụ)")
    ai.add_argument("--config", type=Path, default=Path("pipeline.toml"))

    auto = sub.add_parser("auto", help="Luồng tự động: nguồn → tải → lồng tiếng → kiểm tra → chờ duyệt")
    asub = auto.add_subparsers(dest="action", required=True)
    cfg = argparse.ArgumentParser(add_help=False)
    cfg.add_argument("--config", type=Path, default=Path("pipeline.toml"))
    ar = asub.add_parser("run", parents=[cfg], help="Chạy một vòng, hoặc lặp lại theo chu kỳ")
    ar.add_argument("--every", type=float, metavar="PHÚT", help="Lặp lại sau mỗi số phút này (mặc định: chạy một vòng)")
    ar.add_argument("--dry-run", action="store_true", help="Chỉ xem sẽ tìm thấy gì; không ghi, không tải, không lồng tiếng")
    ar.add_argument("--worker", default="worker-1", help="Tên tiến trình, khi chạy nhiều worker song song")
    aw = asub.add_parser("worker", parents=[cfg], help="Chạy một worker liên tục (thường do 'vietdub serve' khởi động)")
    aw.add_argument("--name", default="worker-1")
    asub.add_parser("status", parents=[cfg], help="Xem trạng thái mọi video")
    ash = asub.add_parser("shorts", parents=[cfg], help="Đưa video đã lồng tiếng vào hàng đợi cắt Short")
    ash.add_argument("ids", nargs="+")
    ash.add_argument("--cut-permitted", action="store_true", help="Văn bản cho phép bao gồm cắt ngắn (giấy phép licensed)")
    avr = asub.add_parser("version", parents=[cfg], help="Tạo bản ngôn ngữ khác hoặc bản gốc từ video đã lồng tiếng Việt")
    avr.add_argument("id")
    avr.add_argument("targets", nargs="+", choices=["en", "ja", "orig"], help="orig: giữ nguyên video gốc, không lồng tiếng")
    avr.add_argument("--permitted", action="store_true", help="Văn bản cho phép bao gồm ngôn ngữ này (giấy phép licensed)")
    apu = asub.add_parser("publish", parents=[cfg], help="Đăng bản đã duyệt (video dài và Short) lên kênh YouTube đã kết nối")
    apu.add_argument("ids", nargs="+")
    apu.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    kids = apu.add_mutually_exclusive_group(required=True)
    kids.add_argument("--made-for-kids", dest="kids", action="store_true", help="Nội dung dành cho trẻ em")
    kids.add_argument("--not-for-kids", dest="kids", action="store_false", help="Nội dung không dành cho trẻ em")
    apu.add_argument("--only", choices=["long", "shorts"], help="Chỉ đăng video dài, hoặc chỉ Short")
    apu.add_argument("--permitted", action="store_true", help="Văn bản cho phép bao gồm phát hành trên YouTube (giấy phép licensed)")
    acr = asub.add_parser("create", parents=[cfg], help="Tự tạo một video có lời dẫn và ảnh giấy phép mở")
    acr.add_argument("--topic", default="", help="Chủ đề; bỏ trống thì AI tự chọn")
    acr.add_argument("--minutes", type=float, help="Thời lượng mong muốn, 1–15 phút (mặc định theo [create])")
    for name, text in (("allow", "Xác nhận quyền sử dụng cho video đang chờ duyệt quyền"),
                       ("deny", "Từ chối video đang chờ duyệt quyền"),
                       ("approve", "Duyệt bản lồng tiếng (QC_PASS hoặc NEEDS_REVIEW) → READY"),
                       ("reject", "Loại bản lồng tiếng"), ("redo", "Lồng tiếng lại từ video đã tải"),
                       ("retry", "Đưa video FAILED trở lại hàng đợi")):
        a = asub.add_parser(name, parents=[cfg], help=text)
        a.add_argument("ids", nargs="+")
        if name in ("allow", "approve"):
            a.add_argument("--note", required=True, help="Căn cứ duyệt (ai duyệt, dựa trên gì); được lưu vào nhật ký")
    ad = asub.add_parser("dashboard", parents=[cfg], help="Ghi trang trạng thái HTML")
    ad.add_argument("--out", type=Path, default=Path("dashboard.html"))
    al = asub.add_parser("log", parents=[cfg], help="Xem nhật ký của một video")
    al.add_argument("id")

    sv = sub.add_parser("serve", help="Mở Dashboard web và chạy các worker")
    sv.add_argument("--config", type=Path, default=Path("pipeline.toml"))
    sv.add_argument("--host"); sv.add_argument("--port", type=int)
    sv.add_argument("--workers", type=int, help="Số worker (mặc định theo [server] workers)")
    us = sub.add_parser("user", help="Quản lý tài khoản Dashboard (dùng khi cài đặt bằng script)")
    us.add_argument("action", choices=["add", "password", "list"])
    us.add_argument("username", nargs="?")
    us.add_argument("--role", choices=["viewer", "reviewer", "admin"], default="reviewer")
    us.add_argument("--config", type=Path, default=Path("pipeline.toml"))
    us.add_argument("--password-stdin", action="store_true", help="Đọc mật khẩu từ stdin thay vì hỏi")

    tr = sub.add_parser("trends", parents=[lib], help="Quét kênh YouTube đang được xem nhiều theo chủ đề (cần YOUTUBE_API_KEY)")
    tr.add_argument("query", nargs="?", default="", help="Chủ đề; để trống thì lấy bảng phổ biến của quốc gia")
    tr.add_argument("--region", default="VN"); tr.add_argument("--lang", default="vi")
    tr.add_argument("--days", type=int, default=30, help="Chỉ tính video đăng trong số ngày này (mặc định 30)")
    tr.add_argument("--channels", type=int, default=15)
    tr.add_argument("--all-lengths", action="store_true", help="Tính cả video dài hơn 3 phút")

    sh = sub.add_parser("shorts", help="Cắt đoạn nổi bật của một video thành Short dọc 9:16 có phụ đề")
    sh.add_argument("video", type=Path)
    sh.add_argument("-o", "--out", type=Path, default=Path("shorts"), help="Thư mục kết quả (mặc định: shorts)")
    sh.add_argument("--license", help="Quyền sử dụng video: " + ", ".join(sorted(ALLOWED)))
    sh.add_argument("--source", help="URL hoặc mô tả nguồn gốc video")
    sh.add_argument("--attribution", help="Tên tác giả gốc (bắt buộc với cc-by, cc-by-sa)")
    sh.add_argument("--cut-permitted", action="store_true", help="Với --license licensed: văn bản cho phép bao gồm cắt ngắn")
    sh.add_argument("--srt", type=Path, help="Phụ đề có sẵn; bỏ qua bước nhận dạng giọng nói")
    sh.add_argument("--lang"); sh.add_argument("--asr-model", default="small")
    sh.add_argument("--count", type=int, default=5)
    sh.add_argument("--min", type=float, default=20.0, dest="min_seconds", metavar="GIÂY")
    sh.add_argument("--max", type=float, default=60.0, dest="max_seconds", metavar="GIÂY")
    sh.add_argument("--layout", choices=["blur", "crop"], default="blur", help="blur: nền mờ; crop: cắt giữa khung")
    sh.add_argument("--no-captions", action="store_true")
    sh.add_argument("--ai", choices=["auto", "ollama", "gemini", "deepseek", "openai"], help="Để AI chọn đoạn và đặt tiêu đề")
    sh.add_argument("--model", help="Tên model AI")

    ing = sub.add_parser("ingest", help="Tìm và tải video từ nguồn được phép")
    isub = ing.add_subparsers(dest="action", required=True)
    s = isub.add_parser("search", parents=[lib], help="Tìm video có giấy phép cho phép lồng tiếng")
    s.add_argument("source", choices=["archive", "commons", "youtube"])
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=10)
    y = isub.add_parser("sync", parents=[lib], help="Lấy tập mới từ các kênh đã cấp phép trong sources.toml")
    y.add_argument("--config", type=Path, default=Path("sources.toml"))
    y.add_argument("--limit", type=int, default=20, help="Số video mới nhất xét trên mỗi kênh")
    ls = isub.add_parser("list", parents=[lib], help="Xem thư viện")
    ls.add_argument("--status")
    for name, text in (("approve", "Duyệt các mục đã tìm thấy để tải"), ("reject", "Loại các mục")):
        a = isub.add_parser(name, parents=[lib], help=text)
        a.add_argument("ids", nargs="+", help="Mã mục, hoặc 'all' cho mọi mục đang chờ duyệt")
    f = isub.add_parser("fetch", parents=[lib], help="Tải các mục đã duyệt")
    f.add_argument("--limit", type=int, default=10)
    return p


_LANG = {"eng": "en", "chi": "zh", "zho": "zh", "cmn": "zh", "jpn": "ja", "kor": "ko", "fra": "fr",
         "fre": "fr", "deu": "de", "ger": "de", "spa": "es", "rus": "ru", "tha": "th",
         "english": "en", "chinese": "zh", "japanese": "ja", "korean": "ko"}


def _language(code: str) -> str | None:
    """Catalog languages come as 'eng', 'English', 'zh'...; whisper wants two letters."""
    code = code.strip().lower()
    if len(code) == 2:
        return code
    return _LANG.get(code)  # unknown: let speech recognition detect it


def _job(args: argparse.Namespace, video: Path, out: Path, rights: Rights, srt: Path | None,
         language: str | None):
    target = getattr(args, "to", "vi")
    from . import pipeline
    from .engines import tts
    from .engines.translate import ChatConfig

    if not 1.0 <= args.max_speed <= 2.0:
        raise VietdubError("--max-speed phải nằm trong khoảng 1.0–2.0.")
    chat = None
    if args.translator != "none":
        chat = ChatConfig.from_preset(args.translator, args.model, args.base_url).chat
    transcribe = None
    if not srt:
        from .engines.asr import transcribe as asr

        def transcribe(audio: Path):
            return asr(audio, language, args.asr_model)

    separate = None
    if args.separate:
        from .engines.separate import separate_background as separate

    diarize = cast = None
    if args.speakers:
        if args.tts != "edge":
            raise VietdubError("--speakers hiện chỉ dùng được với --tts edge.")
        if args.speakers != "auto" and not (args.speakers.isdigit() and int(args.speakers) > 0):
            raise VietdubError("--speakers nhận một số nguyên dương, hoặc để trống để tự đếm.")
        from .engines import casting, diarize as dia

        embed = dia.embedder(args.speaker_model)
        count = None if args.speakers == "auto" else int(args.speakers)

        def diarize(audio: Path, segments):
            return dia.assign_speakers(audio, segments, embed, count)

        forced = {}
        for pair in filter(None, (args.cast or "").split(",")):
            name, _, gender = pair.partition("=")
            if gender not in ("male", "female"):
                raise VietdubError("--cast có dạng S1=male,S2=female.")
            forced[name.strip()] = gender

        def cast(speakers: dict):
            for name, gender in forced.items():
                if name in speakers:
                    speakers[name]["gender"] = gender
            for info in speakers.values():
                info["voice_basis"] = "người duyệt" if info.get("gender") or info.get("voice") else "máy gợi ý"
            return {s: tts.edge(v.name, pitch=v.pitch, rate=v.rate) for s, v in casting.cast(speakers, target).items()}

    return pipeline.Job(
        diarize=diarize, cast=cast, review=bool(args.review and args.speakers),
        video=video, out_dir=out, rights=rights, target=target, synth=tts.get(args.tts, args.voice, target), chat=chat,
        transcribe=transcribe, separate=separate, subtitles=srt, source_language=language,
        glossary=args.glossary.read_text(encoding="utf-8") if args.glossary and target == "vi" else "",  # Vietnamese forms of address
        max_speed=args.max_speed, force=args.force,
    )


def _summary(job, output: Path) -> None:
    rep = job.report
    print(f"Xong: {output}")
    print(f"  {rep['segments']} câu, {rep['sped_up']} câu phải tăng tốc, "
          f"{len(rep['truncated'])} câu bị cắt, {rep['elapsed_seconds']}s xử lý")
    if rep.get("speakers") and not rep.get("speakers_reviewed"):
        print("  Vai và giọng do máy tự gán, chưa có người duyệt (dùng --review để duyệt trước khi xuất).")
    if rep.get("untranslated"):
        print("  Câu bộ dịch chưa dịch được (cần sửa tay):", ", ".join(map(str, rep["untranslated"])))
    if rep["truncated"]:
        print("  Câu bị cắt (nên rút gọn bản dịch):", ", ".join(map(str, rep["truncated"])))


def _run(args: argparse.Namespace) -> int:
    import json

    from . import languages, pipeline, shorts
    from .auto import versions

    rights = check_rights(args.license, args.source, args.attribution)
    targets = [t.strip() for t in args.to.split(",") if t.strip()]
    if not targets or len(set(targets)) != len(targets):
        raise VietdubError("--to nhận danh sách ngôn ngữ không trùng nhau, ví dụ: vi,en,ja")
    for t in targets:
        languages.get(t)
    if len(targets) > 1 and args.translator == "none":
        raise VietdubError("Cần bộ dịch để tạo nhiều ngôn ngữ; bỏ --translator none.")
    if args.shorts:
        shorts.check_options({"count": args.shorts})
        shorts.check_cut_rights(rights.license, args.cut_permitted)
    first = None
    for t in targets:
        args.to, out = t, args.out if t == "vi" else args.out / t
        if first:
            versions.seed(first, out, t)
            args.review = False  # the speakers were settled in the first version
        print(f"== Bản {languages.get(t).label}")
        job = _job(args, args.video, out, rights, args.srt, args.lang)
        output = pipeline.run(job)
        _summary(job, output)
        if args.shorts:
            lines = [Segment.from_dict(d) for d in json.loads((out / "work" / "segments.json").read_text(encoding="utf-8"))]
            try:
                made = shorts.make(output, [s for s in lines if any(c.isalnum() for c in s.translation)], out / "shorts", rights,
                                   {"count": args.shorts}, job.chat, args.cut_permitted, target=t)
                print(f"  {len(made)} Short trong {out / 'shorts'}")
            except VietdubError as exc:  # the long video is done either way
                print(f"  Không cắt được Short: {exc}")
        first = first or out
    return 0


def _batch(args: argparse.Namespace) -> int:
    from . import pipeline
    from .ingest.catalog import Catalog

    catalog = Catalog(args.library)
    todo = catalog.with_status("fetched")[: args.limit]
    if not todo:
        print("Không có video nào đã tải đang chờ lồng tiếng.")
        return 0
    failed = waiting = 0
    for item in todo:
        print(f"\n== {item.id}: {item.title}")
        try:
            source = item.page_url + (f" — {item.permission}" if item.permission else "")
            rights = check_rights(item.license, source, item.attribution)
            job = _job(args, Path(item.path), args.library / "dubbed" / item.slug(), rights, None,
                       args.lang or _language(item.language))
            _summary(job, pipeline.run(job))
            item.status, item.error = "dubbed", ""
        except ReviewNeeded as stop:
            print(f"Chờ duyệt vai: {stop} (sửa lines.tsv, cast.json rồi chạy lại lệnh batch)")
            waiting += 1
        except VietdubError as exc:
            item.status, item.error = "failed", str(exc)
            failed += 1
            print(f"Lỗi: {exc}", file=sys.stderr)
        catalog.save()
    return 1 if failed else 3 if waiting else 0


def _ingest(args: argparse.Namespace) -> int:
    from .ingest import archive, channels, commons, fetch, ytdlp
    from .ingest.catalog import STATUSES, Catalog

    catalog = Catalog(args.library)
    if args.action == "search":
        finder = {"archive": archive.search, "commons": commons.search,
                  "youtube": ytdlp.search_youtube_cc}[args.source]
        found = finder(args.query, args.limit)
        new = [i for i in found if catalog.add(i)]
        catalog.save()
        print(f"Tìm thấy {len(found)} video có giấy phép phù hợp, {len(new)} mục mới (chờ duyệt):")
        for i in new:
            print(f"  {i.id}  [{i.license}]  {i.title}  — {i.attribution or 'không rõ tác giả'}")
        if new:
            print("Xem từng trang nguồn để chắc giấy phép là thật, rồi: vietdub ingest approve <mã>")
    elif args.action == "sync":
        total = 0
        for channel in channels.load(args.config):
            new = [i for i in channels.sync(channel, args.limit) if catalog.add(i)]
            total += len(new)
            print(f"{channel.name}: {len(new)} tập mới")
        catalog.save()
        print(f"Tổng cộng {total} tập mới, sẵn sàng tải bằng: vietdub ingest fetch")
    elif args.action == "list":
        if args.status and args.status not in STATUSES:
            raise VietdubError("Trạng thái hợp lệ: " + ", ".join(STATUSES))
        items = catalog.with_status(args.status) if args.status else list(catalog.items.values())
        for i in items:
            print(f"{i.status:9} {i.id}  [{i.license}]  {i.title}" + (f"  ! {i.error}" if i.error else ""))
        print(f"{len(items)} mục")
    elif args.action in ("approve", "reject"):
        targets = catalog.with_status("found") if args.ids == ["all"] else [catalog.get(x) for x in args.ids]
        new_status = "approved" if args.action == "approve" else "rejected"
        for item in targets:
            retry = item.status == "failed" and not item.path  # a download that failed
            if args.action == "approve" and item.status != "found" and not retry:
                raise VietdubError(f"{item.id} đang ở trạng thái '{item.status}', không duyệt được.")
            item.status = new_status
        catalog.save()
        print(f"{len(targets)} mục → {new_status}")
    elif args.action == "fetch":
        done = fetch.fetch_approved(catalog, args.limit)
        print(f"Đã tải {done} video. Lồng tiếng bằng: vietdub batch")
    return 0


# action -> (states it applies to, new state)
_MOVES = {"allow": (("AWAITING_RIGHTS",), "APPROVED"), "deny": (("AWAITING_RIGHTS",), "REJECTED"),
          "approve": (("QC_PASS", "NEEDS_REVIEW"), "READY"), "reject": (("QC_PASS", "NEEDS_REVIEW", "READY"), "REJECTED"),
          "redo": (("QC_PASS", "NEEDS_REVIEW", "READY", "FAILED"), "DOWNLOADED"),
          "retry": (("FAILED",), None)}


def _ai(args: argparse.Namespace) -> int:
    import time

    from . import keys
    from .auto import config as auto_config
    from .engines.translate import PRESETS, ChatConfig, try_out

    if args.config.exists():
        auto_config.load(args.config)  # so that keys saved on the dashboard are found
    if args.model and not args.name:
        raise VietdubError("--model cần kèm tên dịch vụ, ví dụ: vietdub ai openai --model ...")
    names = [args.name] if args.name else [n for n, (_, _, env) in PRESETS.items() if env and keys.get(env)]
    for name, (_, _, env) in PRESETS.items():
        if not args.name and env and name not in names:
            print(f"{name}: chưa có khoá ({env})")
    if not names:
        raise VietdubError("Chưa có khoá của dịch vụ nào. Nhập ở trang Khoá AI trên dashboard.")
    failed = 0
    for name in names:
        try:
            chat, started = ChatConfig.from_preset(name, args.model, None), time.time()
            text = try_out(chat)
            print(f"{name} ({chat.model}): dùng được, {time.time() - started:.1f}s — “{text}”")
        except VietdubError as exc:
            failed += 1
            print(f"{name}: LỖI — {exc}")
    return 2 if failed else 0


def _auto(args: argparse.Namespace) -> int:
    import json
    import time

    from .auto import config as auto_config
    from .auto import clips, creating, dashboard, orchestrator, publishing, versions
    from .auto.store import Store

    cfg = auto_config.load(args.config)
    if args.action == "worker":
        import os

        if cfg.server.get("cpu_threads"):
            n = str(int(cfg.server["cpu_threads"]))
            for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VIETDUB_CPU_THREADS"):
                os.environ.setdefault(key, n)
        if cfg.server.get("nice"):
            os.nice(int(cfg.server["nice"]))
        orchestrator.work(cfg, Store(cfg.database), args.name, log=lambda m: print(f"[{args.name}] {m}", flush=True))
        return 0
    store = Store(cfg.database)
    if args.action == "run":
        while True:
            summary = orchestrator.run_once(cfg, store, args.worker, args.dry_run)
            d = summary["discover"]
            print(f"Vòng chạy: {d['new']} video mới ({d['awaiting_rights']} chờ duyệt quyền), {summary['processed']} bước xử lý, "
                  f"{summary['recovered']} video khôi phục. Kết quả: {summary['states'] or 'không có'}")
            if not args.every or args.dry_run:
                return 0
            time.sleep(args.every * 60)
    if args.action == "status":
        for v in store.videos():
            qc = "; ".join(json.loads(v["qc"]).get("reasons", [])) if v["qc"] else ""
            print(f"{v['state']:15s} {v['id']}  [{v['license']}]  {v['title']}" + (f"\n{'':15s} ! {qc or v['error']}" if qc or v["error"] else ""))
        waiting = len(store.videos("AWAITING_RIGHTS")), len(store.videos("NEEDS_REVIEW")), len(store.videos("QC_PASS"))
        print(f"{len(store.videos())} video. Chờ duyệt quyền: {waiting[0]}. Cần xem lại: {waiting[1]}. Đạt kiểm tra, chờ duyệt: {waiting[2]}.")
        return 0
    if args.action == "dashboard":
        print(f"Đã ghi {dashboard.write(store, args.out)}")
        return 0
    if args.action == "log":
        for ev in reversed(store.events(args.id, 200)):
            took = f" ({ev['seconds']:.0f}s)" if ev["seconds"] and ev["level"] != "done" else ""
            print(f"{time.strftime('%m-%d %H:%M:%S', time.localtime(ev['ts']))} {ev['stage']:9s} {ev['level']:7s} {ev['message']}{took}")
        return 0
    if args.action == "version":
        for t in args.targets:
            new = versions.create(cfg, store, store.get(args.id), t, args.permitted)
            store.log(new, "human", "info", f"Tạo từ {args.id}" + (" (xác nhận được phép)" if args.permitted else ""))
            print(f"{new} → chờ lồng tiếng")
        return 0
    if args.action == "create":
        vid = creating.add(cfg, store, args.topic, args.minutes)
        if not vid:
            raise VietdubError("Có tiến trình khác vừa tạo video; hãy chạy lại lệnh.")
        store.log(vid, "human", "info", f"Yêu cầu tạo video: {args.topic or 'AI tự chọn chủ đề'}")
        print(f"{vid} → chờ tạo (worker hoặc 'vietdub auto run' sẽ làm)")
        return 0
    if args.action == "publish":
        for video_id in args.ids:
            video = store.get(video_id)
            channel = publishing.channel_for(cfg.library, video["target"])
            if not channel:
                raise VietdubError("Chưa có kênh YouTube cho ngôn ngữ này. Kết nối ở trang Phát hành của dashboard.")
            rows = publishing.items(store, video)
            wanted = {r["kind"]: r["title"] for r in rows
                      if not r["done"] and (not args.only or (r["kind"] == "long") == (args.only == "long"))}
            n = publishing.queue(cfg, store, video, wanted, channel["id"], privacy=args.privacy, made_for_kids=args.kids,
                                 synthetic=publishing.synthetic_default(cfg, video), texts=publishing.prepared(rows), permitted=args.permitted)
            print(f"{video_id} → {n} video chờ đăng lên {channel['title']}")
        return 0
    if args.action == "shorts":
        from .shorts import check_cut_rights

        for video_id in args.ids:
            video = store.get(video_id)
            check_cut_rights(video["license"], args.cut_permitted)
            if not store.queue_shorts(video_id):
                raise VietdubError(f"{video_id}: chỉ cắt được video đã lồng tiếng, kiểm tra xong và chưa nằm trong hàng đợi cắt Short.")
            store.log(video_id, "human", "info", "Yêu cầu cắt Short" + (" (xác nhận được phép cắt)" if args.cut_permitted else ""))
            print(f"{video_id} → chờ cắt Short")
        return 0
    allowed, target = _MOVES[args.action]
    for video_id in args.ids:
        video = store.get(video_id)
        if video["state"] not in allowed:
            raise VietdubError(f"{video_id} đang ở trạng thái {video['state']}; lệnh '{args.action}' chỉ dùng cho: {', '.join(allowed)}.")
        if args.action == "redo" and (video["shorts"] == "RUNNING" or store.uploading(video_id)):
            raise VietdubError(f"{video_id} đang được cắt Short hoặc đăng YouTube; hãy chờ xong rồi làm lại.")
        if args.action == "retry":
            target_state = "DOWNLOADED" if video["path"] and Path(video["path"]).exists() else "APPROVED"
            store.release(video_id, target_state, attempts=0, next_attempt_at=0, error=None)
        elif args.action == "redo":
            store.release(video_id, target, attempts=0, next_attempt_at=0, error=None, qc=None)
        else:
            store.release(video_id, target)
        store.log(video_id, "human", "info", f"{args.action}: {getattr(args, 'note', '') or ''}".strip())
        print(f"{video_id} → {store.get(video_id)['state']}")
        for step in (publishing, clips) if args.action == "approve" else ():
            if not (message := step.after_approval(cfg, store, video_id)):
                continue
            print(f"  {message}")
    return 0


def _trends(args: argparse.Namespace) -> int:
    from .ingest import trends

    report = trends.scan(trends.api_client(), args.query, args.region, args.lang, args.days, args.channels, not args.all_lengths)
    path = trends.save(args.library, report)
    print(f"{len(report['channels'])} kênh, video đăng trong {args.days} ngày qua, xếp theo lượt xem mỗi ngày:")
    for n, c in enumerate(report["channels"], 1):
        subs = "ẩn" if c["subscribers"] is None else f"{c['subscribers']:,}"
        print(f"{n:2}. {c['name']}{'  [kênh nhỏ bật nhanh]' if c['breakout'] else ''}\n"
              f"    {c['views_per_day']:,} lượt xem/ngày · {subs} đăng ký · {c['uploads_per_week']} video/tuần · "
              f"thường dài {c['median_seconds']}s · {c['url']}")
    if report["keywords"]:
        print("Từ hay gặp trong tiêu đề:", ", ".join(report["keywords"]))
    print(f"{len(report['reusable'])} video Creative Commons cùng chủ đề. Tìm để tải: vietdub ingest search youtube \"...\"")
    print(f"Đã lưu {path} (tự xoá sau {trends.KEEP_DAYS} ngày)")
    return 0


def _shorts(args: argparse.Namespace) -> int:
    import tempfile

    from . import media, shorts, srt
    from .engines.translate import ChatConfig

    rights = check_rights(args.license, args.source, args.attribution)
    shorts.check_cut_rights(rights.license, args.cut_permitted)
    options = shorts.check_options({"count": args.count, "min_seconds": args.min_seconds, "max_seconds": args.max_seconds,
                                    "layout": args.layout, "captions": not args.no_captions})
    if not args.video.is_file():
        raise VietdubError(f"Không tìm thấy video: {args.video}")
    chat = ChatConfig.from_preset(args.ai, args.model, None).chat if args.ai else None
    lines = []
    if args.srt:
        if not args.srt.is_file():
            raise VietdubError(f"Không tìm thấy phụ đề: {args.srt}")
        lines = srt.parse_srt(args.srt.read_text(encoding="utf-8"))
    elif media.has_audio(args.video):
        from .engines import asr

        with tempfile.TemporaryDirectory() as tmp:
            media.extract_audio(args.video, Path(tmp) / "audio.wav")
            try:
                lines = asr.transcribe(Path(tmp) / "audio.wav", args.lang, args.asr_model)
            except NoSpeech:
                print("Video không có lời thoại; chọn đoạn theo âm lượng.")
    for row in shorts.make(args.video, lines, args.out, rights, options, chat, args.cut_permitted):
        print(f"  {args.out / row['file']}  {row['start']:.0f}–{row['end']:.0f}s  {row['title']}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    from .serve import serve

    return serve(args.config, args.host, args.port, args.workers)


def _user(args: argparse.Namespace) -> int:
    import getpass

    from .auto import config as auto_config
    from .auto.store import Store
    from .web.auth import hash_password, validate_password

    store = Store(auto_config.load(args.config).database)
    if args.action == "list":
        for u in store.users():
            print(f"{u['username']:20s} {u['role']:9s} {'(khoá)' if u['disabled'] else ''}")
        return 0
    if not args.username:
        raise VietdubError("Cần tên tài khoản.")
    password = sys.stdin.readline().rstrip("\n") if args.password_stdin else getpass.getpass("Mật khẩu: ")
    validate_password(password)
    if args.action == "add":
        if not store.add_user(args.username, hash_password(password), args.role):
            raise VietdubError(f"Tài khoản '{args.username}' đã có.")
    else:
        if not store.user(args.username):
            raise VietdubError(f"Không có tài khoản '{args.username}'.")
        store.set_user(args.username, password_hash=hash_password(password))
    print(f"Đã lưu tài khoản {args.username}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return {"run": _run, "batch": _batch, "ingest": _ingest, "auto": _auto, "serve": _serve, "user": _user,
                "ai": _ai, "trends": _trends, "shorts": _shorts}[args.command](args)
    except ReviewNeeded as stop:
        print(f"\nĐã dừng để bạn duyệt vai. Mở thư mục: {stop}\n"
              "  1. Nghe các file .wav của từng người nói.\n"
              "  2. Sửa cột speaker (và translation nếu cần) trong lines.tsv; dấu ? là câu máy không chắc.\n"
              "  3. Trong cast.json điền gender (male/female) hoặc voice cho từng người, đổi reviewed thành true.\n"
              "  4. Chạy lại đúng lệnh này để tạo giọng và xuất video.")
        return 3
    except VietdubError as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
