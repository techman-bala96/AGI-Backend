"""High-performance parallel chunked FFmpeg renderer with editorial title cards, slow-mo, transitions & audio mix."""
from __future__ import annotations

import math
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

from .video_themes import (
    get_aspect_ratio,
    get_event_profile,
    get_film_mode,
    get_theme,
    resolve_font,
)

FPS = 30
AUDIO_RATE = 44100


def _run_ffmpeg(cmd: list[str], label: str = "ffmpeg") -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        lines = [
            ln.strip() for ln in (proc.stderr or "").splitlines()
            if ln.strip() and not ln.startswith(("[libx264", "[aac @", "frame=", "[out#"))
            and "mb " not in ln and "Press [q]" not in ln
        ]
        tail = " | ".join(lines[-4:])[-600:] or (proc.stderr or "")[-400:]
        raise RuntimeError(f"{label} failed: {tail}")


def _load_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = resolve_font(kind)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _create_editorial_card_png(
    out_png: Path,
    width: int,
    height: int,
    theme: dict[str, Any],
    kicker: str,
    title: str,
    subtitle: str,
    footer: str = "",
) -> Path:
    """Render an ultra-crisp anti-aliased editorial title/outro/chapter card."""
    bg = theme["bg_rgb"]
    glow = theme["bg_glow_rgb"]
    accent = theme["accent_rgb"]
    text_rgb = theme["text_rgb"]
    muted = theme["muted_rgb"]

    # Render radial luxury vignette canvas
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img, "RGBA")

    cx, cy = width // 2, height // 2
    max_r = int(math.hypot(cx, cy))
    for step in range(18, 0, -1):
        frac = step / 18.0
        r = int(max_r * frac)
        alpha = int(28 * (1.0 - frac))
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*glow, alpha))

    # Subtle outer editorial frame border
    pad = max(24, int(min(width, height) * 0.055))
    draw.rectangle((pad, pad, width - pad, height - pad), outline=(*accent, 55), width=2)

    scale = min(width, height) / 720.0
    kicker_font = _load_font("sans_bold", max(14, int(18 * scale)))
    title_font = _load_font(theme.get("title_font", "serif_bold"), max(34, int(58 * scale)))
    sub_font = _load_font("sans", max(16, int(22 * scale)))
    foot_font = _load_font("sans", max(12, int(15 * scale)))

    # Auto-fit title width gracefully
    clean_title = (title or "Album Intelligence").strip()
    while title_font.getlength(clean_title) > width * 0.82 and getattr(title_font, "size", 32) > 26:
        title_font = _load_font(theme.get("title_font", "serif_bold"), int(title_font.size * 0.88))

    # Spaced uppercase kicker
    spaced_kicker = "  ".join(list((kicker or "").upper()))
    y_center = cy - int(18 * scale)

    if spaced_kicker:
        kw = draw.textlength(spaced_kicker, font=kicker_font)
        draw.text((cx - kw / 2, y_center - int(74 * scale)), spaced_kicker, fill=(*accent, 235), font=kicker_font)

    # Expanding gold hairline above title
    line_w = int(min(width * 0.24, 190 * scale))
    draw.line((cx - line_w // 2, y_center - int(34 * scale), cx + line_w // 2, y_center - int(34 * scale)), fill=(*accent, 190), width=2)

    tw = draw.textlength(clean_title, font=title_font)
    draw.text((cx - tw / 2, y_center - int(14 * scale)), clean_title, fill=(*text_rgb, 255), font=title_font)

    if subtitle:
        sw = draw.textlength(subtitle, font=sub_font)
        draw.text((cx - sw / 2, y_center + int(68 * scale)), subtitle, fill=(*muted, 235), font=sub_font)

    if footer:
        fw = draw.textlength(footer, font=foot_font)
        draw.text((cx - fw / 2, height - pad - int(34 * scale)), footer, fill=(*muted, 175), font=foot_font)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png


def _create_lower_third_png(
    out_png: Path,
    width: int,
    height: int,
    theme: dict[str, Any],
    chapter_number: str,
    chapter_label: str,
    bottom_inset: int = 0,
) -> Path:
    """Create a sleek transparent lower-third chapter title overlay."""
    accent = theme["accent_rgb"]
    text_rgb = theme["text_rgb"]
    bg = theme["bg_rgb"]

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    scale = min(width, height) / 720.0
    num_font = _load_font("sans_bold", max(14, int(17 * scale)))
    lbl_font = _load_font("sans_bold", max(15, int(19 * scale)))

    text_num = f"{chapter_number}  ·  "
    text_lbl = chapter_label.upper()

    w_num = draw.textlength(text_num, font=num_font)
    w_lbl = draw.textlength(text_lbl, font=lbl_font)
    pill_w = int(w_num + w_lbl + 44 * scale)
    pill_h = int(42 * scale)

    x0 = int(42 * scale)
    y0 = height - int(84 * scale) - int(bottom_inset)

    draw.rounded_rectangle(
        (x0, y0, x0 + pill_w, y0 + pill_h),
        radius=int(8 * scale),
        fill=(*bg, 172),
        outline=(*accent, 145),
        width=2,
    )
    # Left gold accent bar
    draw.rectangle((x0 + 8, y0 + 9, x0 + 11, y0 + pill_h - 9), fill=(*accent, 235))

    ty = y0 + int(10 * scale)
    draw.text((x0 + int(22 * scale), ty), text_num, fill=(*accent, 245), font=num_font)
    draw.text((x0 + int(22 * scale) + w_num, ty), text_lbl, fill=(*text_rgb, 245), font=lbl_font)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png



SPEED_PRESETS = (0.5, 0.68, 1.0)
TRANSITION_STYLES = ("dissolve", "warm_light_leak", "film_fade", "clean_cut")
GRADE_INTENSITIES = ("natural", "cinematic", "rich_film")
EXPORT_QUALITIES = ("720p", "1080p")

_WARM_LEAK_EXPR = (
    "A*(1-P)+B*P+sin(PI*P)*(0.55+0.45*(1-X/W))*"
    "(if(eq(PLANE,0),210,if(eq(PLANE,1),140,50)))"
)


def grade_for_intensity(theme: dict[str, Any], intensity: str | None) -> str:
    """Theme grade scaled by the director's intensity: natural (soft), cinematic (theme), rich_film (deeper)."""
    base = theme["grade_vf"]
    key = (intensity or "cinematic").strip().lower()
    if key == "natural":
        return "eq=contrast=1.02:brightness=0.005:saturation=1.02"
    if key == "rich_film":
        return f"{base},eq=contrast=1.07:saturation=1.08:gamma=0.97,curves=preset=medium_contrast"
    return base


def letterbox_bar_height(width: int, height: int, ratio: float = 2.35) -> int:
    """Height of each black bar that turns the frame into a 2.35:1 cinema window (even number)."""
    window = width / ratio
    bar = int(round((height - window) / 2.0))
    bar -= bar % 2
    return max(0, bar)


def letterbox_filter(bar: int) -> str:
    return (
        f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
        f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill"
    )


def _render_card_clip(
    png_path: Path,
    out_mp4: Path,
    duration_s: float,
    width: int,
    height: int,
    letterbox_bar: int = 0,
) -> Path:
    """Turn a static editorial PNG card into a smoothly animated, fading 30fps video clip with silent audio."""
    frames = max(30, int(round(duration_s * FPS)))
    fade_out_st = max(0.2, duration_s - 0.55)
    # Gentle subtle zoom (1.0 -> 1.035) + crisp fade in/out
    vf = (
        f"scale={width}:{height},"
        f"zoompan=z='1+0.035*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={FPS},"
        f"fade=t=in:st=0:d=0.55,fade=t=out:st={fade_out_st:.2f}:d=0.50,"
        + (f"{letterbox_filter(letterbox_bar)}," if letterbox_bar > 0 else "")
        + "format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(png_path),
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r={AUDIO_RATE}:cl=stereo",
        "-t",
        f"{duration_s:.2f}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        str(AUDIO_RATE),
        "-ac",
        "2",
        "-shortest",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd, f"card:{out_mp4.name}")
    return out_mp4


def _render_shot_segment(
    shot: dict[str, Any],
    out_mp4: Path,
    width: int,
    height: int,
    theme: dict[str, Any],
    lower_third_png: Path | None = None,
    grade_intensity: str = "cinematic",
    letterbox_bar: int = 0,
) -> tuple[Path, float]:
    """Render one normalized, colour-graded shot segment (with optional slow-mo & lower-third overlay)."""
    src = Path(shot["source_path"])
    start_s = float(shot["start_s"])
    raw_dur = max(0.4, float(shot["end_s"]) - float(shot["start_s"])) if shot.get("end_s") is not None else max(0.8, float(shot["duration_s"]))
    slow_mo = bool(shot.get("slow_mo", False))
    src_fps = float(shot.get("fps") or 30.0)
    has_audio = bool(shot.get("has_audio", False))

    speed = shot.get("speed")
    if speed is not None:
        speed = float(speed)
        stretch = 1.0 if speed >= 0.999 else max(1.0, 1.0 / max(0.25, speed))
        slow_mo = stretch > 1.001
    elif slow_mo:
        # Slow-mo stretch factor: 1.55x for high-fps footage (native smooth), 1.35x with fast linear blend for 24-30fps
        stretch = 1.55 if src_fps >= 48.0 else 1.35
    else:
        stretch = 1.0
    out_dur = round(raw_dur * stretch, 2)

    scale_crop = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1"
    )
    grade = grade_for_intensity(theme, grade_intensity)
    if letterbox_bar > 0:
        grade = f"{grade},{letterbox_filter(letterbox_bar)}"

    if slow_mo:
        if src_fps >= 48.0:
            speed_vf = f"setpts={stretch:.3f}*PTS,fps={FPS}"
        else:
            # Fast smooth frame blending (runs in <0.5s vs 30s for optical flow)
            speed_vf = f"setpts={stretch:.3f}*PTS,framerate=fps={FPS}:interp_start=0:interp_end=255:scene=8.2"
    else:
        speed_vf = f"fps={FPS}"

    base_vf = f"{scale_crop},{speed_vf},{grade}"

    cmd = ["ffmpeg", "-y", "-ss", f"{start_s:.2f}", "-t", f"{raw_dur:.2f}", "-i", str(src)]

    # Attach silent audio generator if clip has no audio stream
    if not has_audio:
        cmd.extend(["-f", "lavfi", "-t", f"{out_dur:.2f}", "-i", f"anullsrc=r={AUDIO_RATE}:cl=stereo"])

    if lower_third_png and lower_third_png.exists():
        lt_idx = 1 if has_audio else 2
        cmd.extend(["-loop", "1", "-t", f"{out_dur:.2f}", "-i", str(lower_third_png)])
        lt_out_st = max(1.2, min(out_dur - 0.55, 2.8))
        fc = (
            f"[0:v]{base_vf}[base];"
            f"[{lt_idx}:v]format=rgba,fade=t=in:st=0.35:d=0.40:alpha=1,fade=t=out:st={lt_out_st:.2f}:d=0.45:alpha=1[lt];"
            f"[base][lt]overlay=0:0:shortest=1,format=yuv420p[vout]"
        )
        cmd.extend(["-filter_complex", fc, "-map", "[vout]"])
    else:
        cmd.extend(["-vf", f"{base_vf},format=yuv420p", "-map", "0:v:0"])

    if has_audio:
        if slow_mo:
            atempo = max(0.5, min(1.0, 1.0 / stretch))
            cmd.extend(["-map", "0:a:0", "-af", f"atempo={atempo:.3f},aresample={AUDIO_RATE}"])
        else:
            cmd.extend(["-map", "0:a:0", "-af", f"aresample={AUDIO_RATE}"])
    else:
        cmd.extend(["-map", "1:a"])

    cmd.extend(
        [
            "-t",
            f"{out_dur:.2f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            str(AUDIO_RATE),
            "-ac",
            "2",
            str(out_mp4),
        ]
    )
    _run_ffmpeg(cmd, f"seg:{out_mp4.name}")
    return out_mp4, out_dur



def _gain(percent: Any, default: float) -> float:
    """Director slider 0..100 -> linear gain; None keeps the film mode default."""
    if percent is None:
        return default
    try:
        return max(0.0, min(1.0, float(percent) / 100.0))
    except (TypeError, ValueError):
        return default


def _transition_spec(style: str | None, theme_transition: str, theme_dur: float) -> tuple[str, float]:
    """Map a director transition style to an ffmpeg xfade name and duration."""
    if style == "dissolve":
        return "fade", 0.5
    if style == "warm_light_leak":
        return "custom", 0.6
    if style == "film_fade":
        return "fadeblack", 0.55
    if style == "clean_cut":
        return "fade", 0.04
    return theme_transition, theme_dur


def _xfade_batch(
    clips: list[tuple[Path, float]],
    out_mp4: Path,
    transition: str,
    trans_dur: float,
    edge_styles: list[str | None] | None = None,
) -> tuple[Path, float]:
    """Smoothly join a batch of segments using xfade + acrossfade.

    edge_styles[i] is the director's transition into clips[i + 1] (None = theme default).
    """
    if len(clips) == 1:
        return clips[0]

    cmd = ["ffmpeg", "-y"]
    for p, _ in clips:
        cmd.extend(["-i", str(p)])

    v_parts: list[str] = []
    a_parts: list[str] = []
    cur_v = "[0:v]"
    cur_a = "[0:a]"
    timeline_dur = clips[0][1]

    for i in range(1, len(clips)):
        next_dur = clips[i][1]
        style = edge_styles[i - 1] if edge_styles and i - 1 < len(edge_styles) else None
        xname, want = _transition_spec(style, transition, trans_dur)
        td = min(want, timeline_dur * 0.35, next_dur * 0.35)
        td = max(0.04 if style == "clean_cut" else 0.15, round(td, 2))
        offset = max(0.02, round(timeline_dur - td, 3))
        out_v = f"[v{i}]"
        out_a = f"[a{i}]"
        if xname == "custom":
            v_parts.append(
                f"{cur_v}format=gbrp[ga{i}];[{i}:v]format=gbrp[gb{i}];"
                f"[ga{i}][gb{i}]xfade=transition=custom:duration={td:.2f}:offset={offset:.3f}:expr='{_WARM_LEAK_EXPR}',"
                f"format=yuv420p{out_v}"
            )
        else:
            v_parts.append(f"{cur_v}[{i}:v]xfade=transition={xname}:duration={td:.2f}:offset={offset:.3f}{out_v}")
        a_parts.append(f"{cur_a}[{i}:a]acrossfade=d={td:.2f}:c1=tri:c2=tri{out_a}")
        cur_v = out_v
        cur_a = out_a
        timeline_dur = timeline_dur + next_dur - td

    fc = ";".join(v_parts + a_parts)
    cmd.extend(
        [
            "-filter_complex",
            fc,
            "-map",
            cur_v,
            "-map",
            cur_a,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            str(AUDIO_RATE),
            "-ac",
            "2",
            str(out_mp4),
        ]
    )
    _run_ffmpeg(cmd, f"xfade:{out_mp4.name}")
    return out_mp4, round(timeline_dur, 2)


def _concat_chunks(chunks: list[Path], out_mp4: Path, work_dir: Path) -> Path:
    if len(chunks) == 1:
        return chunks[0]
    listing = work_dir / "chunks.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in chunks), encoding="utf-8")
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
        "-c",
        "copy",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd, "concat_chunks")
    return out_mp4


def _mix_bgm_and_finalize(
    video_mp4: Path,
    music_path: Path | None,
    out_mp4: Path,
    total_dur: float,
    orig_gain: float,
    bgm_gain: float,
) -> Path:
    """Mix looped beat-synced BGM with calibrated original footage audio & smooth fade-in/fade-out."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    fade_out_st = max(0.5, total_dur - 1.6)

    if not music_path or not music_path.exists():
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_mp4),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        _run_ffmpeg(cmd, "finalize_no_bgm")
        return out_mp4

    fc = (
        f"[0:a]volume={orig_gain:.2f},aresample={AUDIO_RATE}[orig];"
        f"[1:a]aresample={AUDIO_RATE},volume={bgm_gain:.2f},"
        f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st:.2f}:d=1.5[bgm];"
        f"[orig][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
        f"alimiter=limit=0.95[aout]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_mp4),
        "-stream_loop",
        "-1",
        "-i",
        str(music_path),
        "-filter_complex",
        fc,
        "-map",
        "0:v",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(AUDIO_RATE),
        "-ac",
        "2",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd, "mix_bgm")
    return out_mp4


def render_studio_film(
    project: dict[str, Any],
    shots: list[dict[str, Any]],
    music_path: Path | None,
    work_dir: Path,
    out_mp4: Path,
    progress_cb: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Render the complete Album Intelligence film in parallel chunks."""
    work_dir.mkdir(parents=True, exist_ok=True)
    profile = get_event_profile(project.get("event_type"))
    theme = get_theme(project.get("theme_id"))
    mode_cfg = get_film_mode(project.get("film_mode"))
    ratio = get_aspect_ratio(project.get("aspect_ratio"))

    director = project.get("director") or {}
    export_quality = str(director.get("export_quality") or "720p")
    if export_quality == "1080p":
        width = int(ratio.get("hd_width") or ratio["width"])
        height = int(ratio.get("hd_height") or ratio["height"])
    else:
        width = int(ratio["width"])
        height = int(ratio["height"])
    grade_intensity = str(director.get("grade_intensity") or "cinematic")
    letterbox_on = bool(director.get("letterbox", False))
    bar = letterbox_bar_height(width, height) if letterbox_on else 0

    active_shots = [dict(s) for s in shots if s.get("included", True)]
    if not active_shots:
        raise ValueError("No active shots selected in the timeline.")

    def _prog(pct: int, stage: str) -> None:
        if progress_cb:
            progress_cb(pct, stage)

    # 1. Render Intro & Outro editorial title cards
    _prog(38, "Rendering animated editorial title cards…")
    title = project.get("title") or "Our Celebration"
    date_str = (project.get("event_date") or "").strip()
    venue_str = (project.get("venue") or "").strip()
    subtitle = "  ·  ".join([x for x in (date_str, venue_str) if x])

    intro_png = _create_editorial_card_png(
        work_dir / "intro.png",
        width,
        height,
        theme,
        kicker=profile["kicker"],
        title=title,
        subtitle=subtitle,
    )
    outro_png = _create_editorial_card_png(
        work_dir / "outro.png",
        width,
        height,
        theme,
        kicker=title,
        title=profile["outro_line"],
        subtitle=subtitle,
        footer="Crafted with Album Intelligence",
    )

    intro_dur = 2.8
    outro_dur = 2.6

    # Lower-thirds appear when a chapter begins, numbered 01, 02, 03... in playback order
    # (never the profile's template number, so the film never opens on "03").
    lt_map: dict[int, Path] = {}
    prev_key: str | None = None
    chapter_seq = 0
    for idx, shot in enumerate(active_shots):
        ch_id = str(shot.get("chapter_id") or shot.get("chapter_label") or "")
        if not ch_id:
            continue
        if ch_id != prev_key:
            prev_key = ch_id
            chapter_seq += 1
            shot["chapter_number"] = f"{chapter_seq:02d}"
            lt_png = _create_lower_third_png(
                work_dir / f"lt_{idx:03d}.png",
                width,
                height,
                theme,
                chapter_number=f"{chapter_seq:02d}",
                chapter_label=str(shot.get("chapter_label") or "HIGHLIGHT"),
                bottom_inset=bar,
            )
            lt_map[idx] = lt_png

    # 2. Render intro, outro, and all shot segments in parallel!
    _prog(48, f"Applying colour grade, slow-mo & effects across {len(active_shots)} shots…")
    max_workers = min(4, max(1, os.cpu_count() or 2))

    ordered_segments: list[tuple[Path, float]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        f_intro = pool.submit(_render_card_clip, intro_png, work_dir / "000_intro.mp4", intro_dur, width, height, bar)
        f_outro = pool.submit(_render_card_clip, outro_png, work_dir / "999_outro.mp4", outro_dur, width, height, bar)
        f_shots = [
            pool.submit(
                _render_shot_segment,
                shot,
                work_dir / f"seg_{idx:03d}.mp4",
                width,
                height,
                theme,
                lt_map.get(idx),
                grade_intensity,
                bar,
            )
            for idx, shot in enumerate(active_shots)
        ]

        intro_mp4 = f_intro.result()
        ordered_segments.append((intro_mp4, intro_dur))
        for fut in f_shots:
            ordered_segments.append(fut.result())
        outro_mp4 = f_outro.result()
        ordered_segments.append((outro_mp4, outro_dur))

    # 3. Assemble in chunks of up to 8 clips with xfade dissolves (scales cleanly to 1-hour films)
    _prog(76, "Assembling beat-synced transitions & story chapters…")
    transition = theme.get("transition", "fade")
    trans_dur = float(theme.get("transition_duration", 0.45))

    # Edge style into ordered_segments[k]: intro->first shot and last shot->outro use the theme;
    # shot j -> shot j+1 uses shot j's chosen transition when set.
    edge_styles: list[str | None] = [None]
    for j in range(len(active_shots) - 1):
        edge_styles.append(active_shots[j].get("transition") or None)
    edge_styles.append(None)

    chunk_size = 8
    chunks: list[tuple[Path, float]] = []
    boundary_styles: list[str | None] = []
    for c_idx in range(0, len(ordered_segments), chunk_size):
        batch = ordered_segments[c_idx : c_idx + chunk_size]
        chunk_mp4, chunk_dur = _xfade_batch(
            batch,
            work_dir / f"chunk_{c_idx // chunk_size:03d}.mp4",
            transition=transition,
            trans_dur=trans_dur,
            edge_styles=edge_styles[c_idx : c_idx + len(batch) - 1],
        )
        if chunks:
            boundary_styles.append(edge_styles[c_idx - 1])
        chunks.append((chunk_mp4, chunk_dur))

    # Join chunks with the same transitions (instead of a hard concat) so chapter boundaries stay smooth.
    assembled_mp4, total_dur = _xfade_batch(
        chunks,
        work_dir / "assembled.mp4",
        transition=transition,
        trans_dur=trans_dur,
        edge_styles=boundary_styles,
    )
    total_dur = round(total_dur, 2)

    # 4. Mix BGM + calibrated original audio and write fast-start HD MP4
    _prog(90, "Mixing studio soundtrack & exporting HD MP4…")
    _mix_bgm_and_finalize(
        assembled_mp4,
        music_path,
        out_mp4,
        total_dur=total_dur,
        orig_gain=_gain(director.get("original_audio_volume"), float(mode_cfg["orig_audio_gain"])),
        bgm_gain=_gain(director.get("music_volume"), float(mode_cfg["bgm_gain"])),
    )
    _prog(100, "Film ready")

    return {
        "output_path": str(out_mp4),
        "duration_s": round(total_dur, 2),
        "width": width,
        "height": height,
        "export_quality": export_quality,
        "letterbox": letterbox_on,
        "shot_count": len(active_shots),
        "size_bytes": int(out_mp4.stat().st_size) if out_mp4.exists() else 0,
    }
