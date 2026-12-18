"""High-performance parallel chunked FFmpeg renderer with editorial title cards, slow-mo, transitions & audio mix."""
from __future__ import annotations

import math
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

from .video_render_queue import get_ffmpeg_threads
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


def _probe_duration(path: Path) -> float:
    """Return actual media duration in seconds using ffprobe (0.0 if unreadable)."""
    if not path.exists():
        return 0.0
    for args in (
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
    ):
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=15)
            val = (proc.stdout or "").strip().splitlines()
            if proc.returncode == 0 and val:
                dur = float(val[0])
                if dur > 0.0:
                    return dur
        except Exception:
            continue
    return 0.0


def _load_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = resolve_font(kind)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _draw_thoranam_crest(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, accent: tuple[int, int, int]) -> None:
    """Draw a minimal, crisp Thoranam Frame geometric crest centered at (cx, cy)."""
    w = max(24, size)
    h = int(round(w * 0.78))
    x0 = cx - w // 2
    y0 = cy - h // 2
    stroke = max(2, int(round(w * 0.085)))
    draw.rounded_rectangle(
        (x0, y0, x0 + w, y0 + h),
        radius=max(4, int(round(w * 0.18))),
        outline=(*accent, 195),
        width=stroke,
    )
    # Three delicate hanging thoranam droplets from the top frame bar
    droplet_xs = (cx - int(w * 0.19), cx, cx + int(w * 0.19))
    droplet_hs = (int(h * 0.34), int(h * 0.44), int(h * 0.34))
    droplet_w = max(3, int(round(w * 0.11)))
    top_y = y0 + stroke // 2
    for dx, dh in zip(droplet_xs, droplet_hs):
        poly = [
            (dx, top_y),
            (dx + droplet_w // 2, top_y + int(dh * 0.55)),
            (dx, top_y + dh),
            (dx - droplet_w // 2, top_y + int(dh * 0.55)),
        ]
        draw.polygon(poly, fill=(*accent, 215))


# Gentle Ken Burns push-in applied to the static intro/outro cards (see _render_card_clip).
CARD_ZOOM_MAX = 1.035


def letterbox_bar_height(width: int, height: int, ratio: float = 2.35) -> int:
    """Height of each black bar that turns the frame into a 2.35:1 cinema window (even number).

    Single source of truth: the FFmpeg drawbox mattes, the chapter lower-third pill and the
    editorial intro/outro cards all derive their bar height from this helper.
    """
    window = width / ratio
    bar = int(round((height - window) / 2.0))
    bar -= bar % 2
    return max(0, bar)


def letterbox_safe_margin(height: int) -> int:
    """Breathing room kept between cinema-window content and the black matte edges."""
    return max(36, int(height * 0.04))


def letterbox_safe_window(width: int, height: int, letterbox_bar: int) -> tuple[int, int]:
    """Vertical [top, bottom] band in which overlays/cards must sit.

    With letterbox on, the band is [bar + margin, height - bar - margin] using the SAME bar
    height as the FFmpeg drawbox; otherwise it is the full frame.
    """
    if letterbox_bar and letterbox_bar > 0:
        bar = letterbox_bar_height(width, height)
        margin = letterbox_safe_margin(height)
        return bar + margin, height - bar - margin
    return 0, height


def chapter_key(shot: dict[str, Any]) -> str:
    """Identity of the chapter a shot belongs to, as the viewer sees it.

    The visible chapter title (chapter_label) wins: when the director renames a clip's chapter
    (e.g. THE CEREMONY -> RECEPTION) the underlying chapter_id stays the same, so keying on
    chapter_id would silently hide the new chapter's lower-third.
    """
    label = str(shot.get("chapter_label") or "").strip()
    if label:
        return "label:" + " ".join(label.upper().split())
    return "id:" + str(shot.get("chapter_id") or "").strip()


def _create_editorial_card_png(
    out_png: Path,
    width: int,
    height: int,
    theme: dict[str, Any],
    kicker: str,
    title: str,
    subtitle: str,
    footer: str = "",
    letterbox_bar: int = 0,
) -> Path:
    """Render an ultra-crisp anti-aliased editorial title/outro/chapter card."""
    bg = theme["bg_rgb"]
    glow = theme["bg_glow_rgb"]
    accent = theme["accent_rgb"]
    text_rgb = theme["text_rgb"]
    muted = theme["muted_rgb"]

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img, "RGBA")

    cx, cy = width // 2, height // 2
    max_r = int(math.hypot(cx, cy))
    for step in range(18, 0, -1):
        frac = step / 18.0
        r = int(max_r * frac)
        alpha = int(28 * (1.0 - frac))
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*glow, alpha))

    pad_x = max(24, int(min(width, height) * 0.055))
    letterboxed = bool(letterbox_bar and letterbox_bar > 0)
    if letterboxed:
        # Safe band inside the 2.35:1 window, measured from the same bar height FFmpeg draws.
        safe_top, safe_bot = letterbox_safe_window(width, height, letterbox_bar)
        # The card clip gently zooms in (CARD_ZOOM_MAX); pull the layout inward so that even at
        # maximum zoom the border + footer stay strictly inside the safe band.
        zoom_pad = int(math.ceil((safe_bot - safe_top) * (CARD_ZOOM_MAX - 1.0) / 2.0)) + 4
        top_pad = safe_top + zoom_pad
        bot_pad = safe_bot - zoom_pad
    else:
        top_pad = pad_x
        bot_pad = height - pad_x

    # Subtle outer editorial frame border strictly inside safe cinema window
    draw.rectangle((pad_x, top_pad, width - pad_x, bot_pad), outline=(*accent, 58), width=2)

    scale = min(width, height) / 720.0
    kicker_font = _load_font("sans_bold", max(14, int(18 * scale)))
    title_font = _load_font(theme.get("title_font", "serif_bold"), max(34, int(58 * scale)))
    sub_font = _load_font("sans", max(16, int(22 * scale)))
    foot_font = _load_font("sans", max(12, int(15 * scale)))

    # Auto-fit title width gracefully
    clean_title = (title or "Album Intelligence").strip()
    while title_font.getlength(clean_title) > width * 0.82 and getattr(title_font, "size", 32) > 26:
        title_font = _load_font(theme.get("title_font", "serif_bold"), int(title_font.size * 0.88))

    spaced_kicker = "  ".join(list((kicker or "").upper()))
    y_center = cy - int(10 * scale)

    # Subtle Thoranam Frame crest above the kicker when vertical space allows
    crest_size = max(26, int(34 * scale))
    crest_y = y_center - int(116 * scale)
    if crest_y - crest_size // 2 > top_pad + int(12 * scale):
        _draw_thoranam_crest(draw, cx, crest_y, crest_size, accent)

    if spaced_kicker:
        kw = draw.textlength(spaced_kicker, font=kicker_font)
        draw.text((cx - kw / 2, y_center - int(70 * scale)), spaced_kicker, fill=(*accent, 235), font=kicker_font)

    # Expanding gold hairline above title
    line_w = int(min(width * 0.24, 190 * scale))
    draw.line((cx - line_w // 2, y_center - int(32 * scale), cx + line_w // 2, y_center - int(32 * scale)), fill=(*accent, 190), width=2)

    tw = draw.textlength(clean_title, font=title_font)
    draw.text((cx - tw / 2, y_center - int(14 * scale)), clean_title, fill=(*text_rgb, 255), font=title_font)

    if subtitle:
        sw = draw.textlength(subtitle, font=sub_font)
        draw.text((cx - sw / 2, y_center + int(66 * scale)), subtitle, fill=(*muted, 235), font=sub_font)

    if footer:
        fw = draw.textlength(footer, font=foot_font)
        # Anchor by the glyphs' real bottom so the whole footer sits above the border with padding.
        fb = draw.textbbox((0, 0), footer, font=foot_font)
        foot_gap = int((26 if letterboxed else 32) * scale)
        foot_y = bot_pad - foot_gap - fb[3]
        draw.text((cx - fw / 2, foot_y), footer, fill=(*muted, 195), font=foot_font)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png


def lower_third_geometry(width: int, height: int, letterbox_bar: int = 0) -> dict[str, int]:
    """Compute safe-zone coordinates for the chapter lower-third pill.

    When letterbox_bar > 0, positions the pill strictly above the bottom black
    bar with at least 4.5% frame height breathing clearance so it never touches
    or overlaps the matte edge.
    """
    scale = min(width, height) / 720.0
    pill_h = int(round(42 * scale))
    x0 = int(round(42 * scale))
    letterboxed = bool(letterbox_bar and letterbox_bar > 0)
    bar = letterbox_bar_height(width, height) if letterboxed else 0
    if letterboxed:
        # box_y + box_h must stay strictly above height - bar_h - max(36, 4% of height)
        _, safe_bottom = letterbox_safe_window(width, height, bar)
        y1 = safe_bottom - 2
        y0 = max(bar + letterbox_safe_margin(height), y1 - pill_h)
        bottom_margin = height - (y0 + pill_h)
    else:
        bottom_margin = int(round(42 * scale))
        y1 = height - bottom_margin
        y0 = y1 - pill_h

    return {
        "x0": x0,
        "y0": y0,
        "y1": y0 + pill_h,
        "pill_h": pill_h,
        "bottom_margin": bottom_margin,
        "bar_top_y": height - bar,
    }


def _create_lower_third_png(
    out_png: Path,
    width: int,
    height: int,
    theme: dict[str, Any],
    chapter_number: str,
    chapter_label: str,
    bottom_inset: int = 0,
) -> Path:
    """Create a sleek transparent lower-third chapter title overlay strictly in the safe zone."""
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

    geom = lower_third_geometry(width, height, letterbox_bar=bottom_inset)
    x0 = geom["x0"]
    y0 = geom["y0"]
    pill_h = geom["pill_h"]

    draw.rounded_rectangle(
        (x0, y0, x0 + pill_w, y0 + pill_h),
        radius=int(8 * scale),
        fill=(*bg, 178),
        outline=(*accent, 155),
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
    threads: int = 2,
) -> tuple[Path, float]:
    """Turn a static editorial PNG card into a smoothly animated, fading 30fps video clip with silent audio."""
    frames = max(30, int(round(duration_s * FPS)))
    fade_out_st = max(0.2, duration_s - 0.55)
    vf = (
        f"scale={width}:{height},"
        f"zoompan=z='1+{CARD_ZOOM_MAX - 1.0:.3f}*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={FPS},"
        f"fade=t=in:st=0:d=0.55,fade=t=out:st={fade_out_st:.2f}:d=0.50,"
        + (f"{letterbox_filter(letterbox_bar)}," if letterbox_bar > 0 else "")
        + "format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-threads",
        str(threads),
        "-loop",
        "1",
        "-i",
        str(png_path),
        "-f",
        "lavfi",
        "-t",
        f"{duration_s:.3f}",
        "-i",
        f"anullsrc=r={AUDIO_RATE}:cl=stereo",
        "-t",
        f"{duration_s:.3f}",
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
        str(out_mp4),
    ]
    _run_ffmpeg(cmd, f"card:{out_mp4.name}")
    actual = _probe_duration(out_mp4) or duration_s
    return out_mp4, round(actual, 3)


def _render_shot_segment(
    shot: dict[str, Any],
    out_mp4: Path,
    width: int,
    height: int,
    theme: dict[str, Any],
    lower_third_png: Path | None = None,
    grade_intensity: str = "cinematic",
    letterbox_bar: int = 0,
    threads: int = 2,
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
        stretch = 1.55 if src_fps >= 48.0 else 1.35
    else:
        stretch = 1.0
    out_dur = round(raw_dur * stretch, 3)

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
            speed_vf = f"setpts={stretch:.3f}*PTS,framerate=fps={FPS}:interp_start=0:interp_end=255:scene=8.2"
    else:
        speed_vf = f"fps={FPS}"

    base_vf = f"{scale_crop},{speed_vf},{grade}"

    cmd = ["ffmpeg", "-y", "-threads", str(threads), "-ss", f"{start_s:.3f}", "-t", f"{raw_dur:.3f}", "-i", str(src)]

    if not has_audio:
        cmd.extend(["-f", "lavfi", "-t", f"{out_dur:.3f}", "-i", f"anullsrc=r={AUDIO_RATE}:cl=stereo"])

    if lower_third_png and lower_third_png.exists():
        lt_idx = 1 if has_audio else 2
        cmd.extend(["-loop", "1", "-t", f"{out_dur:.3f}", "-i", str(lower_third_png)])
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
            cmd.extend(["-map", "0:a:0", "-af", f"atempo={atempo:.3f},aresample={AUDIO_RATE},apad=whole_dur={out_dur:.3f}"])
        else:
            cmd.extend(["-map", "0:a:0", "-af", f"aresample={AUDIO_RATE},apad=whole_dur={out_dur:.3f}"])
    else:
        cmd.extend(["-map", "1:a"])

    cmd.extend(
        [
            "-t",
            f"{out_dur:.3f}",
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
    actual = _probe_duration(out_mp4) or out_dur
    return out_mp4, round(actual, 3)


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
    threads: int = 2,
) -> tuple[Path, float]:
    """Smoothly join a batch of segments using xfade + acrossfade with verified durations."""
    if len(clips) == 1:
        p, est = clips[0]
        return p, round(_probe_duration(p) or est, 3)

    # Probe actual durations so xfade offsets can never overshoot and drop trailing clips/outro
    verified: list[tuple[Path, float]] = []
    for p, est in clips:
        real_dur = _probe_duration(p)
        verified.append((p, real_dur if real_dur > 0.1 else max(0.2, est)))

    cmd = ["ffmpeg", "-y", "-threads", str(threads)]
    for p, _ in verified:
        cmd.extend(["-i", str(p)])

    v_parts: list[str] = []
    a_parts: list[str] = []
    cur_v = "[0:v]"
    cur_a = "[0:a]"
    timeline_dur = verified[0][1]

    for i in range(1, len(verified)):
        next_dur = verified[i][1]
        style = edge_styles[i - 1] if edge_styles and i - 1 < len(edge_styles) else None
        xname, want = _transition_spec(style, transition, trans_dur)
        td = min(want, timeline_dur * 0.35, next_dur * 0.35)
        td = max(0.04 if style == "clean_cut" else 0.15, round(td, 2))
        # Clamp strictly inside timeline_dur so xfade always reaches clip i
        offset = max(0.02, round(max(0.02, timeline_dur - td), 3))
        if offset + td > timeline_dur:
            offset = max(0.02, round(timeline_dur - td - 0.01, 3))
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
        timeline_dur = offset + next_dur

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
    actual = _probe_duration(out_mp4) or timeline_dur
    return out_mp4, round(actual, 3)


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
    threads: int = 2,
) -> float:
    """Mix looped beat-synced BGM with calibrated original audio & smooth fade-out, preserving full video duration."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    actual_dur = _probe_duration(video_mp4) or total_dur
    fade_out_d = min(1.6, max(0.6, actual_dur * 0.25))
    fade_out_st = max(0.2, actual_dur - fade_out_d)
    orig_fade_st = max(0.2, actual_dur - 0.8)

    if not music_path or not music_path.exists():
        cmd = [
            "ffmpeg",
            "-y",
            "-threads",
            str(threads),
            "-i",
            str(video_mp4),
            "-af",
            f"aresample={AUDIO_RATE},apad=whole_dur={actual_dur:.3f},afade=t=out:st={orig_fade_st:.2f}:d=0.75",
            "-t",
            f"{actual_dur:.3f}",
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
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        _run_ffmpeg(cmd, "finalize_no_bgm")
        return round(_probe_duration(out_mp4) or actual_dur, 2)

    fc = (
        f"[0:a]volume={orig_gain:.2f},aresample={AUDIO_RATE},apad=whole_dur={actual_dur:.3f},"
        f"afade=t=out:st={orig_fade_st:.2f}:d=0.75[orig];"
        f"[1:a]aresample={AUDIO_RATE},atrim=0:{actual_dur:.3f},asetpts=PTS-STARTPTS,volume={bgm_gain:.2f},"
        f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st:.2f}:d={fade_out_d:.2f}[bgm];"
        f"[orig][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
        f"alimiter=limit=0.95[aout]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-threads",
        str(threads),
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
        "-t",
        f"{actual_dur:.3f}",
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
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    _run_ffmpeg(cmd, "mix_bgm")
    return round(_probe_duration(out_mp4) or actual_dur, 2)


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
    ffmpeg_threads = get_ffmpeg_threads(export_quality)

    active_shots = [dict(s) for s in shots if s.get("included", True)]
    if not active_shots:
        raise ValueError("No active shots selected in the timeline.")

    def _prog(pct: int, stage: str) -> None:
        if progress_cb:
            progress_cb(pct, stage)

    # 1. Render Intro & Outro editorial title cards (letterbox-safe)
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
        letterbox_bar=bar,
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
        letterbox_bar=bar,
    )

    intro_dur = 2.8
    outro_dur = 2.8

    # Lower-thirds appear when a chapter begins, numbered 01, 02, 03... in playback order
    lt_map: dict[int, Path] = {}
    prev_key: str | None = None
    chapter_seq = 0
    for idx, shot in enumerate(active_shots):
        if not (str(shot.get("chapter_label") or "").strip() or str(shot.get("chapter_id") or "").strip()):
            continue
        ch_id = chapter_key(shot)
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

    # 2. Render intro, outro, and all shot segments in parallel (RAM-safe worker cap for 1080p)
    _prog(48, f"Applying colour grade, slow-mo & effects across {len(active_shots)} shots…")
    cpu_workers = max(1, os.cpu_count() or 2)
    max_workers = min(2, cpu_workers) if export_quality == "1080p" else min(4, cpu_workers)

    ordered_segments: list[tuple[Path, float]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        f_intro = pool.submit(_render_card_clip, intro_png, work_dir / "000_intro.mp4", intro_dur, width, height, bar, ffmpeg_threads)
        f_outro = pool.submit(_render_card_clip, outro_png, work_dir / "999_outro.mp4", outro_dur, width, height, bar, ffmpeg_threads)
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
                ffmpeg_threads,
            )
            for idx, shot in enumerate(active_shots)
        ]

        ordered_segments.append(f_intro.result())
        for fut in f_shots:
            ordered_segments.append(fut.result())
        ordered_segments.append(f_outro.result())

    # 3. Assemble in chunks of up to 8 clips with verified-duration xfade dissolves
    _prog(76, "Assembling beat-synced transitions & story chapters…")
    transition = theme.get("transition", "fade")
    trans_dur = float(theme.get("transition_duration", 0.45))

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
            threads=ffmpeg_threads,
        )
        if chunks:
            boundary_styles.append(edge_styles[c_idx - 1])
        chunks.append((chunk_mp4, chunk_dur))

    assembled_mp4, total_dur = _xfade_batch(
        chunks,
        work_dir / "assembled.mp4",
        transition=transition,
        trans_dur=trans_dur,
        edge_styles=boundary_styles,
        threads=ffmpeg_threads,
    )

    # 4. Mix BGM + calibrated original audio and write fast-start HD MP4 (full outro guaranteed)
    _prog(90, "Mixing studio soundtrack & exporting HD MP4…")
    final_dur = _mix_bgm_and_finalize(
        assembled_mp4,
        music_path,
        out_mp4,
        total_dur=total_dur,
        orig_gain=_gain(director.get("original_audio_volume"), float(mode_cfg["orig_audio_gain"])),
        bgm_gain=_gain(director.get("music_volume"), float(mode_cfg["bgm_gain"])),
        threads=ffmpeg_threads,
    )
    _prog(100, "Film ready")

    return {
        "output_path": str(out_mp4),
        "duration_s": round(final_dur, 2),
        "width": width,
        "height": height,
        "export_quality": export_quality,
        "letterbox": letterbox_on,
        "shot_count": len(active_shots),
        "size_bytes": int(out_mp4.stat().st_size) if out_mp4.exists() else 0,
    }
