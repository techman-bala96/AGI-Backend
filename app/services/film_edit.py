"""Cut unusable footage and build an opening title."""
from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageStat


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-600:] or "ffmpeg failed")


def sample_clip(path: Path, work: Path, step: float = 0.4) -> list[dict]:
    frames = work / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    for old in frames.glob("*.jpg"):
        old.unlink()
    _run(
        [
            "ffmpeg", "-y", "-i", str(path),
            "-vf", f"fps=1/{step}",
            str(frames / "f%04d.jpg"),
        ]
    )
    rows = []
    prev = None
    still = 0.0
    for index, file in enumerate(sorted(frames.glob("*.jpg"))):
        im = Image.open(file).convert("L")
        stat = ImageStat.Stat(im)
        brightness = float(stat.mean[0])
        edges = im.filter(__import__("PIL.ImageFilter", fromlist=["FIND_EDGES"]).FIND_EDGES)
        sharp = float(ImageStat.Stat(edges).var[0])
        small = list(im.resize((32, 18)).getdata())
        motion = 0.0
        if prev is not None:
            motion = sum(abs(a - b) for a, b in zip(small, prev)) / len(small)
        if motion < 0.35:
            still += step
        else:
            still = 0.0
        reasons = []
        if brightness < 28:
            reasons.append("dark")
        elif brightness > 245:
            reasons.append("blank")
        if motion > 90:
            reasons.append("shaky")
        if still >= 2.4:
            reasons.append("idle")
        rows.append({"t": round(index * step, 3), "brightness": brightness, "sharp": sharp, "motion": motion, "bad": reasons})
        prev = small
    if rows:
        ordered = sorted(row["sharp"] for row in rows)
        median = ordered[len(ordered) // 2]
        for row in rows:
            if row["sharp"] < 40 or row["sharp"] < median * 0.35:
                if "blurry" not in row["bad"]:
                    row["bad"].append("blurry")
    return rows


def keep_ranges(rows: list[dict], duration: float, step: float = 0.4) -> list[tuple[float, float]]:
    """Merge samples that are not dark, blank, blurry, shaky, or idle."""
    spans: list[tuple[float, float]] = []
    start = None
    for row in rows:
        if row["bad"]:
            if start is not None:
                spans.append((start, row["t"]))
                start = None
        elif start is None:
            start = row["t"]
    if start is not None:
        spans.append((start, duration))
    merged: list[tuple[float, float]] = []
    for a, b in spans:
        if b - a < 0.6:
            continue
        if merged and a - merged[-1][1] < step:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


TEMPLATES = {
    "wedding": {"bg": (58, 20, 16), "accent": (246, 185, 59), "kicker": "The wedding of"},
    "reception": {"bg": (58, 20, 16), "accent": (246, 185, 59), "kicker": "The reception of"},
    "engagement": {"bg": (58, 20, 16), "accent": (246, 185, 59), "kicker": "The engagement of"},
    "birthday": {"bg": (28, 36, 48), "accent": (127, 182, 232), "kicker": "A birthday for"},
    "baby-shower": {"bg": (48, 28, 36), "accent": (231, 160, 176), "kicker": "A blessing for"},
    "valaikappu": {"bg": (48, 28, 36), "accent": (231, 160, 176), "kicker": "Valaikappu for"},
    "default": {"bg": (20, 17, 15), "accent": (246, 185, 59), "kicker": "Celebrating"},
}


def _font(size: int):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def render_title(brief: dict, photo: Path | None, dest: Path, event: str) -> None:
    spec = TEMPLATES.get(event, TEMPLATES["default"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    frames = dest.parent / "title-frames"
    frames.mkdir(parents=True, exist_ok=True)
    portrait = Image.open(photo).convert("RGB") if photo and photo.is_file() else None
    title = (brief.get("event_name") or brief.get("main_persons") or "This event").strip()
    mains = (brief.get("main_persons") or "").strip()
    if mains and (mains.lower() == title.lower() or mains.lower() in title.lower() or title.lower() in mains.lower()):
        mains = ""
    when = (brief.get("date") or "").strip()
    lines = [
        spec["kicker"],
        title,
        mains,
        " · ".join(bit for bit in [brief.get("parents") and f"Parents {brief.get('parents')}", brief.get("venue"), when] if bit),
    ]
    for index in range(75):
        t = index / 25
        canvas = Image.new("RGB", (1280, 720), spec["bg"])
        if portrait:
            scale = 1.05 + 0.06 * (t / 3)
            pw, ph = portrait.size
            crop_w = pw / scale
            crop_h = crop_w * 9 / 16
            if crop_h > ph:
                crop_h = ph / scale
                crop_w = crop_h * 16 / 9
            cx, cy = pw / 2, ph * 0.42
            box = (int(cx - crop_w / 2), int(cy - crop_h / 2), int(cx + crop_w / 2), int(cy + crop_h / 2))
            frame = portrait.crop(box).resize((1280, 720))
            frame = ImageEnhance.Brightness(frame).enhance(0.55)
            canvas.paste(frame, (0, 0))
        veil = Image.new("RGBA", (1280, 720), (0, 0, 0, int(90 + 40 * min(1, t))))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), veil).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((0, 0, 1280, 8), fill=spec["accent"])
        y = 220
        fonts = [_font(22), _font(64), _font(32), _font(22)]
        colors = [spec["accent"], (243, 238, 230), (243, 238, 230), (200, 190, 176)]
        for line, font, color in zip(lines, fonts, colors):
            if not line:
                continue
            draw.text((80, y), str(line)[:80], font=font, fill=color)
            y += font.size + 18
        canvas.save(frames / f"t{index:03d}.jpg", quality=85)
    _run(
        [
            "ffmpeg", "-y", "-framerate", "25", "-i", str(frames / "t%03d.jpg"),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", "3",
            str(dest),
        ]
    )


def slide_together(parts: list[Path], dest: Path) -> None:
    """Join equal-size clips with a short slide."""
    if not parts:
        raise RuntimeError("Nothing to assemble")
    if len(parts) == 1:
        _run(["ffmpeg", "-y", "-i", str(parts[0]), "-c", "copy", str(dest)])
        return
    durations = []
    for part in parts:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(part)],
            capture_output=True, text=True,
        )
        durations.append(max(0.4, float(proc.stdout.strip() or "1")))
    inputs: list[str] = []
    for part in parts:
        inputs += ["-i", str(part)]
    cursor = durations[0]
    filters = []
    last = "[0:v]"
    for i in range(1, len(parts)):
        offset = max(0.1, cursor - 0.35)
        nxt = f"[x{i}]"
        filters.append(f"{last}[{i}:v]xfade=transition=slideleft:duration=0.35:offset={offset:.3f}{nxt}")
        last = nxt
        cursor = offset + durations[i]
    _run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", last, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest)])
