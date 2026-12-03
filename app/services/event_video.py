"""Cut an event film from camera footage.

Input is one or more moving clips from the event (never still photographs).
Dark, blurry, shaky and idle stretches are dropped; the best moments (faces,
smiles, movement, sound) are kept in the order they were filmed, joined with
dissolves that land on the beat of the built-in music, and framed for 16:9 and
9:16 around the faces. A designed title card opens the film and a designed
thank-you card closes it. Loudness is normalised to about -16 LUFS.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from app.services.film import cutter, titles
from app.services.film.music import BEAT, write_bed

_STILL = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".heif", ".gif", ".bmp", ".dng", ".cr2", ".nef", ".arw"}
_SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
TRANSITION = 0.5  # seconds of dissolve; its middle lands on a beat
TITLE_BEATS = 8
END_BEATS = 8
FPS = 30
MATTE_BLACK = 0.12
PRODUCT = "Album Generation Intelligence"

Progress = Callable[[float, str], None]


def _run(command: list[str]) -> subprocess.CompletedProcess:
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "ffmpeg failed")[-1200:])
    return done


def _probe_duration(path: Path) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)]).stdout
    return float(json.loads(out)["format"]["duration"])


def _video_duration(path: Path) -> float:
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                "stream=nb_read_packets,r_frame_rate", "-of", "json", str(path)]).stdout
    stream = json.loads(out)["streams"][0]
    num, den = (int(v) for v in stream["r_frame_rate"].split("/"))
    return int(stream["nb_read_packets"]) * den / num


def _content_crop(source: cutter.Source) -> tuple[int, int, int, int] | None:
    """Black bars baked into the footage (letterbox / pillarbox) are cut away first."""
    done = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(source.path), "-vf", "fps=2,cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    crop = None
    for line in done.stderr.splitlines():
        if "crop=" in line:
            crop = line.rsplit("crop=", 1)[-1].split()[0]
    if not crop:
        return None
    w, h, x, y = (int(v) for v in crop.split(":"))
    if w >= source.width * 0.97 and h >= source.height * 0.97:
        return None
    if w < source.width * 0.4 or h < source.height * 0.4:
        return None
    return w, h, x, y


def _framing(moment: cutter.Moment, size: tuple[int, int], crop: tuple[int, int, int, int] | None) -> str:
    """Filter that frames one moment for the output size, centred on the faces."""
    width, height = size
    src_w, src_h = moment.source.width, moment.source.height
    off_x = off_y = 0
    prefix = ""
    if crop:
        src_w, src_h, off_x, off_y = crop
        prefix = f"crop={src_w}:{src_h}:{off_x}:{off_y},"
    if moment.faces:
        weights = np.array([f[2] for f in moment.faces]) + 1e-6
        cx = float(np.average([f[0] for f in moment.faces], weights=weights)) * moment.source.width - off_x
        cy = float(np.average([f[1] for f in moment.faces], weights=weights)) * moment.source.height - off_y
    else:
        cx, cy = src_w / 2, src_h / 2
    src_aspect = src_w / src_h
    out_aspect = width / height
    if src_aspect < out_aspect * 0.75:
        # A tall clip in a wide frame: the clip stands in the middle over a blurred, darkened copy of itself.
        fg_h = height
        fg_w = int(round(src_w * fg_h / src_h / 2) * 2)
        return (
            f"{prefix}split=2[bgsrc][fgsrc];"
            f"[bgsrc]scale={width // 4}:{height // 4}:force_original_aspect_ratio=increase,crop={width // 4}:{height // 4},"
            f"gblur=sigma=12,eq=brightness=-0.04:saturation=0.8,scale={width}:{height}[bg];"
            f"[fgsrc]scale={fg_w}:{fg_h}[fg];[bg][fg]overlay=(W-w)/2:0"
        )
    if src_aspect > out_aspect:
        crop_h = src_h
        crop_w = int(round(src_h * out_aspect / 2) * 2)
    else:
        crop_w = src_w
        crop_h = int(round(src_w / out_aspect / 2) * 2)
    x = int(min(max(0, cx - crop_w / 2), src_w - crop_w))
    y = int(min(max(0, cy - crop_h * 0.42), src_h - crop_h))
    sharpen = ",unsharp=5:5:0.35" if crop_w < width * 0.75 else ""
    return f"{prefix}crop={crop_w}:{crop_h}:{x}:{y},scale={width}:{height}:flags=lanczos{sharpen}"


def _render_moment(
    moment: cutter.Moment,
    target: Path,
    size: tuple[int, int],
    seconds: float,
    crop: tuple[int, int, int, int] | None,
    chapter_png: Path | None,
) -> Path:
    width, height = size
    framing = _framing(moment, size, crop)
    # Dim rooms are opened up, then every shot gets the same soft matte grade: lifted blacks
    # (nothing falls below ~12% so faces in shadow stay visible), gentle contrast, warm skin.
    gamma = float(np.clip((105.0 / max(20.0, moment.luma)) ** 0.55, 1.0, 1.55))
    grade = (
        f"eq=contrast=1.04:saturation=1.08:gamma={gamma:.3f},"
        f"curves=master='0/{MATTE_BLACK} 0.25/0.30 0.5/0.54 0.75/0.78 1/0.97',colorbalance=rm=0.03:bm=-0.03"
    )
    command = ["ffmpeg", "-v", "error", "-y", "-ss", f"{moment.start:.3f}", "-t", f"{seconds:.3f}", "-i", str(moment.source.path)]
    # tpad repeats the last frame for a moment so a clip that ends a frame early still fills its slot.
    graph = f"[0:v]setpts=PTS-STARTPTS,fps={FPS},{framing},{grade},setsar=1,tpad=stop_mode=clone:stop_duration=0.2,format=yuv420p[v0]"
    out = "[v0]"
    if chapter_png is not None:
        command += ["-loop", "1", "-t", f"{seconds:.3f}", "-i", str(chapter_png)]
        fade_out = max(1.0, seconds - 1.2)
        graph += (
            f";[1:v]format=rgba,fade=t=in:st=0.45:d=0.7:alpha=1,fade=t=out:st={fade_out:.2f}:d=0.7:alpha=1[lt];"
            f"[v0][lt]overlay=0:0:shortest=1,format=yuv420p[v1]"
        )
        out = "[v1]"
    audio_in = "0:a" if moment.source.has_audio else None
    if audio_in is None:
        command += ["-f", "lavfi", "-t", f"{seconds:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        audio_index = 2 if chapter_png is not None else 1
        graph += f";[{audio_index}:a]anull[a]"
    else:
        graph += ";[0:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,apad[a]"
    command += [
        "-filter_complex", graph, "-map", out, "-map", "[a]", "-t", f"{seconds:.3f}",
        "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-threads", "3", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-map_metadata", "-1", str(target),
    ]
    _run(command)
    return target


def _piece(output: Path, inputs: list[tuple[Path, float, float]]) -> Path:
    """One stretch of the film: a plain body (one input) or a dissolve between two inputs."""
    command = ["ffmpeg", "-v", "error", "-y"]
    for path, _start, _end in inputs:
        command += ["-threads", "2", "-i", str(path)]
    graph = []
    for index, (_path, start, end) in enumerate(inputs):
        graph.append(f"[{index}:v]trim=start={start:.4f}:end={end:.4f},setpts=PTS-STARTPTS,fps={FPS},format=yuv420p[v{index}]")
        graph.append(f"[{index}:a]aresample=48000,apad,atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS[a{index}]")
    if len(inputs) == 2:
        length = inputs[0][2] - inputs[0][1]
        graph.append(f"[v0][v1]xfade=transition=fade:duration={length:.4f}:offset=0[v]")
        graph.append(f"[a0]afade=t=out:st=0:d={length:.4f}[x0];[a1]afade=t=in:st=0:d={length:.4f}[x1];"
                     f"[x0][x1]amix=inputs=2:normalize=0:duration=longest[a]")
        video, audio = "[v]", "[a]"
    else:
        video, audio = "[v0]", "[a0]"
    command += [
        "-filter_complex", ";".join(graph), "-map", video, "-map", audio,
        "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-threads", "3", "-pix_fmt", "yuv420p",
        "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(output),
    ]
    _run(command)
    return output


def _join(parts: list[tuple[Path, float]], output: Path, workers: int = 3) -> None:
    """Dissolve every part into the next; each dissolve is centred on the edge between two slots.

    The film is built as short pieces (bodies and dissolves) and then joined end to end, so only
    two inputs are ever decoded at once and memory stays small however long the film is.
    """
    durations = [_video_duration(path) for path, _slot in parts]
    last = len(parts) - 1
    jobs: list[tuple[Path, list[tuple[Path, float, float]]]] = []
    folder = output.parent / f"{output.stem}-pieces"
    folder.mkdir(parents=True, exist_ok=True)
    for index, (path, _slot) in enumerate(parts):
        if index > 0:
            prev_path = parts[index - 1][0]
            prev_end = durations[index - 1]
            jobs.append((folder / f"{index:03d}-a-dissolve.mkv", [(prev_path, prev_end - TRANSITION, prev_end), (path, 0.0, TRANSITION)]))
        head = TRANSITION if index > 0 else 0.0
        tail = TRANSITION if index < last else 0.0
        jobs.append((folder / f"{index:03d}-b-body.mkv", [(path, head, durations[index] - tail)]))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pieces = list(pool.map(lambda job: _piece(*job), jobs))
    listing = folder / "pieces.txt"
    listing.write_text("".join(f"file '{piece}'\n" for piece in pieces), encoding="utf-8")
    _run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(output)])


def _mix(joined: Path, bed: Path, output: Path, live_level: float = 0.22) -> dict:
    """Music bed plus a little of the room's own sound, normalised to -16 LUFS in two passes."""
    chain = f"[0:a]volume={live_level},highpass=f=120[live];[1:a]volume=1.0[bed];[live][bed]amix=inputs=2:normalize=0:duration=first"
    first = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(joined), "-i", str(bed), "-filter_complex",
         chain + ",loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    text = first.stderr
    measured = json.loads(text[text.rindex("{") : text.rindex("}") + 1])
    norm = (
        f"loudnorm=I=-16:TP=-1.5:LRA=11:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}:linear=true"
    )
    _run([
        "ffmpeg", "-v", "error", "-y", "-i", str(joined), "-i", str(bed),
        "-filter_complex", chain + f",{norm},aresample=48000[a]",
        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-map_metadata", "-1", "-metadata", f"comment={PRODUCT}",
        "-fflags", "+bitexact", "-flags:a", "+bitexact", "-movflags", "+faststart", str(output),
    ])
    return measured


def loudness(path: Path) -> float:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    lines = [line for line in done.stderr.splitlines() if line.strip().startswith("I:")]
    return float(lines[-1].split()[1]) if lines else float("nan")


def _sources(footage: Path | Iterable[Path], chapters: list[str] | None) -> list[cutter.Source]:
    paths = [Path(footage)] if isinstance(footage, (str, Path)) else [Path(p) for p in footage]
    if not paths:
        raise ValueError("Add at least one video clip from the event.")
    found = []
    for index, path in enumerate(paths):
        if path.suffix.lower() in _STILL:
            raise ValueError("Event video is cut from footage. A still photograph cannot be the source.")
        if not path.exists():
            raise FileNotFoundError(str(path))
        chapter = (chapters[index] if chapters and index < len(chapters) else "") or ""
        found.append(cutter.probe(path, index, chapter))
    if all(source.created for source in found):
        found.sort(key=lambda s: s.created)
        for order, source in enumerate(found):
            source.order = order
    return found


def render_event_films(
    footage: Path | Iterable[Path],
    folder: Path,
    *,
    event: str,
    honoree: str = "",
    people: str = "",
    venue: str = "",
    date: str = "",
    title: str = "",
    chapters: list[str] | None = None,
    aspects: Iterable[str] = ("16:9", "9:16"),
    target_seconds: float = 40.0,
    stem: str = "highlight",
    progress: Progress | None = None,
    keep_work: bool = False,
) -> dict:
    """Analyse the footage once and render one film per aspect. Returns a report."""
    def report(fraction: float, message: str) -> None:
        if progress is not None:
            progress(round(min(1.0, fraction), 3), message)

    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not installed.")
    started = time.perf_counter()
    aspects = list(aspects)
    sources = _sources(footage, chapters)
    folder.mkdir(parents=True, exist_ok=True)
    work = folder / f"{stem}-work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    report(0.02, f"reading {len(sources)} clip(s)")
    analysed: list[tuple[cutter.Source, list[cutter.Sample]]] = []
    rejected = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(cutter.analyse, sources))
    for source, samples in zip(sources, results):
        motion = float(np.median([s.motion for s in samples])) if samples else 0.0
        if samples and motion < 0.15 and samples[-1].shot == 0 and max(s.motion for s in samples) < 1.0:
            rejected.append({"clip": source.path.name, "reason": "the picture never moves - a still photograph saved as video"})
            continue
        analysed.append((source, samples))
    if not analysed:
        raise ValueError("None of the clips has moving footage. Upload the event videos, not photographs.")
    analysis_seconds = time.perf_counter() - started
    report(0.35, "scored faces, smiles, sharpness, shake, movement and sound")

    moments = cutter.choose(analysed, target_seconds=target_seconds, transition=TRANSITION)
    if not moments:
        raise RuntimeError("Every part of the footage was dark, blurry, shaky or idle. Nothing good enough to keep.")
    report(0.4, f"keeping {len(moments)} moments")

    crops = {source.order: _content_crop(source) for source, _samples in analysed}
    hero = max(moments, key=lambda m: m.score)
    lead, word = titles.event_line(event, honoree, title)
    names = people or honoree
    details = "  ·  ".join(part for part in (venue, date) if part)
    kicker = titles.KICKERS.get(event, "Together we celebrate")

    def crop_filter(source: cutter.Source) -> str:
        crop = crops.get(source.order)
        return f"crop={crop[0]}:{crop[1]}:{crop[2]}:{crop[3]}," if crop else ""

    outputs: dict[str, dict] = {}
    for aspect in aspects:
        size = _SIZES[aspect]
        tag = aspect.replace(":", "x")
        aspect_started = time.perf_counter()
        base = 0.4 + 0.55 * (len(outputs) / max(1, len(aspects)))
        span = 0.55 / max(1, len(aspects))
        report(base, f"{aspect}: drawing the title and thank-you cards")
        title_seconds = TITLE_BEATS * BEAT + TRANSITION / 2
        end_seconds = END_BEATS * BEAT + TRANSITION / 2
        title_layers, title_metrics = titles.title_layers(size, kicker=kicker, lead=lead, word=word, names=names, details=details)
        end_layers, end_metrics = titles.end_layers(size, names=names, details=date)
        closing = moments[len(moments) // 2 :] or moments
        closing = [m for m in closing if m is not hero] or closing
        last = max(closing, key=lambda m: m.score)  # the end card sits on a strong late moment, not the title's
        jobs = []
        parts: list[tuple[Path, float]] = []
        with ThreadPoolExecutor(max_workers=3) as pool:
            title_file = work / f"{tag}-title.mp4"
            end_file = work / f"{tag}-end.mp4"
            jobs.append(pool.submit(titles.render_card, title_file, (hero.source.path, hero.start, hero.seconds, crop_filter(hero.source)), size, title_layers, title_seconds))
            seen_chapters = set()
            for index, moment in enumerate(moments):
                seconds = moment.seconds + TRANSITION
                chapter_png = None
                chapter = moment.source.chapter
                if chapter and chapter not in seen_chapters:
                    seen_chapters.add(chapter)
                    chapter_png = titles.lower_third(work / f"{tag}-chapter-{index:02d}.png", size, chapter)
                target = work / f"{tag}-moment-{index:02d}.mp4"
                jobs.append(pool.submit(_render_moment, moment, target, size, seconds, crops.get(moment.source.order), chapter_png))
                parts.append((target, moment.seconds))
            jobs.append(pool.submit(titles.render_card, end_file, (last.source.path, last.start, last.seconds, crop_filter(last.source)), size, end_layers, end_seconds, exit_at=end_seconds - 1.25))
            for number, job in enumerate(jobs):
                job.result()
                report(base + span * 0.75 * (number + 1) / len(jobs), f"{aspect}: rendered {number + 1} of {len(jobs)} pieces")
        parts = [(title_file, TITLE_BEATS * BEAT), *parts, (end_file, END_BEATS * BEAT)]
        joined = work / f"{tag}-joined.mkv"
        report(base + span * 0.8, f"{aspect}: dissolving the cuts on the beat")
        _join(parts, joined)
        duration = _probe_duration(joined)
        bed = write_bed(work / f"{tag}-bed.wav", duration, intro_beats=TITLE_BEATS - 2)
        report(base + span * 0.92, f"{aspect}: mixing the music and setting loudness to -16 LUFS")
        output = folder / f"{stem}-{tag}.mp4"
        _mix(joined, bed, output)
        outputs[aspect] = {
            "path": str(output),
            "bytes": output.stat().st_size,
            "duration": round(_probe_duration(output), 2),
            "size": f"{size[0]}x{size[1]}",
            "loudness_lufs": loudness(output),
            "render_seconds": round(time.perf_counter() - aspect_started, 1),
            "title": title_metrics,
            "end": end_metrics,
        }
    if not keep_work:
        shutil.rmtree(work, ignore_errors=True)
    report(1.0, "done")
    timeline = []
    clock = TITLE_BEATS * BEAT
    for moment in moments:
        timeline.append(
            {
                "clip": moment.source.path.name,
                "chapter": moment.source.chapter,
                "source_start": round(moment.start, 2),
                "seconds": round(moment.seconds, 3),
                "film_start": round(clock, 3),
                "score": round(moment.score, 3),
                "faces": len(moment.faces) > 0,
            }
        )
        clock += moment.seconds
    return {
        "event": event,
        "title": f"{lead} {word}".strip(),
        "films": outputs,
        "kept": timeline,
        "sources": [
            {"clip": source.path.name, "seconds": round(source.duration, 2), **cutter.summary(samples)} for source, samples in analysed
        ],
        "rejected": rejected,
        "removed_reasons": sorted({reason for _s, samples in analysed for sample in samples for reason in sample.bad}),
        "analysis_seconds": round(analysis_seconds, 1),
        "total_seconds": round(time.perf_counter() - started, 1),
        "beat_seconds": BEAT,
    }


def render_event_film(
    footage: Path | Iterable[Path],
    output: Path,
    *,
    event: str,
    people: str,
    venue: str,
    date: str,
    honoree: str = "",
    title: str = "",
    aspect: str = "16:9",
    target_seconds: float = 40.0,
    progress: Progress | None = None,
) -> dict:
    """One film in one aspect (16:9 or 9:16). Kept for callers that render a single file."""
    if isinstance(footage, (str, Path)) and Path(footage).suffix.lower() in _STILL:
        raise ValueError("Event video is cut from footage. A still photograph cannot be the source.")
    result = render_event_films(
        footage, output.parent, event=event, honoree=honoree, people=people, venue=venue, date=date, title=title,
        aspects=(aspect,), target_seconds=target_seconds, stem=output.stem + "-tmp", progress=progress,
    )
    produced = Path(result["films"][aspect]["path"])
    produced.replace(output)
    film = result["films"][aspect]
    return {
        "path": str(output),
        "bytes": output.stat().st_size,
        "aspect": aspect,
        "kept": result["kept"],
        "removed_reasons": result["removed_reasons"],
        "sampled_frames": sum(s["samples"] for s in result["sources"]),
        "bad_frames": sum(s["bad_samples"] for s in result["sources"]),
        "duration": film["duration"],
        "loudness_lufs": film["loudness_lufs"],
        "title": result["title"],
    }
