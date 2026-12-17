"""Print PDF and film renders that run in-process when the worker queue is down.

Original uploads stay on disk. The PDF composites slot crops. The film trims
real footage and mixes uploaded songs with ffmpeg — it is not a photo slideshow.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..db.session import AsyncSessionLocal
from ..models.models import Album, FilmEdit, FilmRenderJob, FootageClip, Image, RenderJob, Sheet, SongTrack
from .storage import storage_service


def _probe(path: Path) -> dict:
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration:stream=width,height,codec_type",
                "-of", "json", str(path),
            ],
            capture_output=True, text=True, timeout=60,
        )
        data = json.loads(proc.stdout or "{}")
    except Exception:
        return {}
    duration = None
    try:
        duration = float((data.get("format") or {}).get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    width = height = None
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "video" and width is None:
            width = stream.get("width")
            height = stream.get("height")
    return {"duration": duration, "width": width, "height": height}


def probe_media(key: str) -> dict:
    if storage_service.mode != "local":
        return {}
    path = storage_service._path(key)
    if not path.is_file():
        return {}
    return _probe(path)


def _apply_edit(img, edit: dict | None):
    from PIL import Image as PILImage, ImageEnhance, ImageOps

    if not edit:
        return img.convert("RGB")
    im = img.convert("RGB")
    crop = edit.get("crop") or {}
    if crop:
        w, h = im.size
        x = int(float(crop.get("x", 0)) / 100 * w)
        y = int(float(crop.get("y", 0)) / 100 * h)
        cw = int(float(crop.get("width", 100)) / 100 * w)
        ch = int(float(crop.get("height", 100)) / 100 * h)
        cw = max(1, min(cw, w - x))
        ch = max(1, min(ch, h - y))
        im = im.crop((x, y, x + cw, y + ch))
    rot = float(edit.get("rotation") or 0)
    if rot:
        im = im.rotate(-rot, expand=True, fillcolor=(20, 17, 15))
    exposure = float(edit.get("exposure") or 0)
    if exposure:
        factor = 2 ** max(-2, min(2, exposure))
        im = ImageEnhance.Brightness(im).enhance(factor)
    contrast = float(edit.get("contrast") or 0)
    if contrast:
        im = ImageEnhance.Contrast(im).enhance(1 + max(-100, min(100, contrast)) / 100)
    vibrance = float(edit.get("vibrance") or 0)
    if vibrance:
        im = ImageEnhance.Color(im).enhance(1 + max(-100, min(100, vibrance)) / 150)
    temp = float(edit.get("temperature") or 0)
    if temp:
        r, g, b = im.split()
        shift = int(max(-40, min(40, temp / 2)))
        r = r.point(lambda p: max(0, min(255, p + shift)))
        b = b.point(lambda p: max(0, min(255, p - shift)))
        im = PILImage.merge("RGB", (r, g, b))
    return im


def _print_px(album) -> tuple[int, int]:
    """300 dpi page. 15x28 landscape is 28in wide by 15in tall."""
    raw = str(getattr(album, "album_size", None) or "15x28").lower().replace("×", "x").replace(" ", "")
    parts = raw.split("x")
    try:
        a, b = float(parts[0]), float(parts[1])
    except Exception:
        a, b = 15.0, 28.0
    short, long_side = (a, b) if a <= b else (b, a)
    landscape = str(getattr(album, "orientation", None) or "LANDSCAPE").upper().startswith("LAND")
    width_in, height_in = (long_side, short) if landscape else (short, long_side)
    return int(round(width_in * 300)), int(round(height_in * 300))


async def render_album_pdf(album_id: int, job_id: int) -> None:
    from PIL import Image as PILImage, ImageDraw

    async with AsyncSessionLocal() as session:
        job = await session.get(RenderJob, job_id)
        album = await session.get(Album, album_id)
        if not job or not album:
            return
        job.status = "RUNNING"
        job.started_at = datetime.now(timezone.utc)
        await session.commit()
        try:
            sheets = (
                await session.execute(
                    select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order).options(selectinload(Sheet.slots))
                )
            ).scalars().unique().all()
            page_w, page_h = _print_px(album)
            preview_dir = Path(__file__).resolve().parent.parent / "static" / "drive"
            pages = []
            qa_notes: list[str] = []
            for sheet in sheets:
                page = PILImage.new("RGB", (page_w, page_h), (243, 238, 230))
                preview_name = str((sheet.layout_json or {}).get("preview_url") or "").rsplit("/", 1)[-1]
                preview_path = preview_dir / preview_name
                if preview_name and preview_path.is_file():
                    bg = PILImage.open(preview_path).convert("RGB").resize((page_w, page_h))
                    page.paste(bg, (0, 0))
                draw = ImageDraw.Draw(page)
                for slot in sheet.slots or []:
                    x = int((slot.x_pct or 0) / 100 * page_w)
                    y = int((slot.y_pct or 0) / 100 * page_h)
                    w = max(1, int((slot.width_pct or 0) / 100 * page_w))
                    h = max(1, int((slot.height_pct or 0) / 100 * page_h))
                    if slot.image_id:
                        img_row = await session.get(Image, slot.image_id)
                        if img_row and storage_service.exists(img_row.storage_path):
                            raw = storage_service.get_bytes(img_row.storage_path)
                            from io import BytesIO
                            photo = PILImage.open(BytesIO(raw))
                            photo = _apply_edit(photo, {**(img_row.edit_params or {}), **(slot.edit_params or {}), "crop": slot.crop_data or (img_row.edit_params or {}).get("crop"), "rotation": slot.rotation or 0})
                            photo = photo.convert("RGBA").resize((w, h))
                            instructions = slot.instructions if isinstance(slot.instructions, dict) else {}
                            mask = instructions.get("mask") if isinstance(instructions.get("mask"), dict) else {}
                            points = mask.get("points") if isinstance(mask.get("points"), list) else None
                            parts = mask.get("parts") if isinstance(mask.get("parts"), list) else None
                            if parts or (points and len(points) >= 3):
                                alpha = PILImage.new("L", (w, h), 0)
                                pen = ImageDraw.Draw(alpha)
                                if parts:
                                    for part in parts:
                                        if part.get("op") == "subtract":
                                            continue
                                        pen.polygon([(float(p[0]) * w, float(p[1]) * h) for p in part.get("points") or []], fill=255)
                                    for part in parts:
                                        if part.get("op") != "subtract":
                                            continue
                                        pen.polygon([(float(p[0]) * w, float(p[1]) * h) for p in part.get("points") or []], fill=0)
                                else:
                                    pen.polygon([(float(p[0]) * w, float(p[1]) * h) for p in points], fill=255)
                                photo.putalpha(alpha)
                                page.paste(photo, (x, y), photo)
                            else:
                                page.paste(photo.convert("RGB"), (x, y))
                            from io import BytesIO
                            from .spread_qa import audit_placed_slot

                            slot_jpeg = BytesIO()
                            photo.convert("RGB").save(slot_jpeg, format="JPEG", quality=90)
                            from .slot_mask import fold_u as page_fold

                            problems = audit_placed_slot(
                                slot_jpeg.getvalue(),
                                shot=str(instructions.get("shot_type") or instructions.get("scene_type") or ""),
                                min_faces=int(instructions.get("min_faces") or 0),
                                max_faces=int(instructions.get("max_faces") if instructions.get("max_faces") is not None else 99),
                                mask_points=points,
                                fold_u=page_fold(float(slot.x_pct or 0), float(slot.width_pct or 0)),
                            )
                            if problems:
                                # Placement quality is advisory: the fill already flags partial matches for review,
                                # and a proof must still render so the user can check and fix the slot.
                                qa_notes.append(f"{slot.slot_id_in_layout or slot.id}: " + "; ".join(problems))
                            continue
                    draw.rectangle([x, y, x + w, y + h], outline=(80, 70, 60))
                pages.append(page)
            if not pages:
                pages.append(PILImage.new("RGB", (page_w, page_h), (243, 238, 230)))
            key = storage_service.key_render(album_id, job_id, "album.pdf")
            from io import BytesIO
            buf = BytesIO()
            pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=300.0)
            storage_service.put_bytes(buf.getvalue(), key, "application/pdf")
            job.status = "COMPLETED"
            job.output_pdf_url = storage_service.playback_url(key)
            job.error_message = ("Quality notes: " + " | ".join(qa_notes))[:2000] if qa_notes else None
            job.finished_at = datetime.now(timezone.utc)
            album.status = "READY"
        except Exception as exc:
            job.status = "FAILED"
            job.error_message = str(exc)
            job.finished_at = datetime.now(timezone.utc)
            album.status = "FAILED"
        await session.commit()


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-800:] or "ffmpeg failed")


async def render_film(album_id: int, job_id: int) -> None:
    async with AsyncSessionLocal() as session:
        job = await session.get(FilmRenderJob, job_id)
        if not job:
            return
        job.status = "RUNNING"
        job.progress = 0.05
        await session.commit()
        work = storage_service.root / "film-work" / str(job_id)
        work.mkdir(parents=True, exist_ok=True)
        try:
            edit = (
                await session.execute(select(FilmEdit).where(FilmEdit.album_id == album_id))
            ).scalar_one_or_none()
            timeline = (edit.timeline_json if edit else None) or {}
            clips = list(timeline.get("clips") or [])
            clips.sort(key=lambda c: int(c.get("order") or 0))
            if not clips:
                raise RuntimeError("Add at least one footage clip to the timeline before rendering.")
            from .film_edit import render_title, slide_together
            from .music_library import track_by_id

            segments: list[Path] = []
            brief = timeline.get("brief") or {}
            if brief:
                photo = None
                key = brief.get("photo_key")
                if key and storage_service.exists(key):
                    photo = storage_service._path(key)
                title = work / "title.mp4"
                render_title(brief, photo, title, str(brief.get("event_slug") or "wedding"))
                segments.append(title)
            for i, clip in enumerate(clips):
                row = await session.get(FootageClip, int(clip["footage_id"]))
                if not row or not storage_service.exists(row.storage_path):
                    raise RuntimeError(f"Footage {clip.get('footage_id')} is missing from storage.")
                src = storage_service._path(row.storage_path)
                seg = work / f"seg{i:03d}.mp4"
                start = float(clip.get("in_sec") or 0)
                end = clip.get("out_sec")
                cmd = ["ffmpeg", "-y", "-ss", str(start)]
                if end is not None and float(end) > start:
                    cmd += ["-to", str(end)]
                cmd += [
                    "-i", str(src), "-an",
                    "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=25",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(seg),
                ]
                _run(cmd)
                segments.append(seg)
                job.progress = 0.1 + 0.4 * ((i + 1) / len(clips))
                await session.commit()
            video_only = work / "video.mp4"
            slide_together(segments, video_only)
            songs = list(timeline.get("songs") or [])
            library = track_by_id(str(timeline.get("music_id") or "")) if timeline.get("music_id") else None
            out = work / "film.mp4"
            if library and Path(library["file"]).is_file() and not songs:
                songs = [{"path": library["file"], "start_sec": 0, "volume_db": -10}]
            if songs:
                probed = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video_only)],
                    capture_output=True, text=True,
                )
                film_dur = max(1.0, float(probed.stdout.strip() or "4"))
                fade_out = max(0.3, film_dur - 1.1)
                inputs = ["-i", str(video_only)]
                filters = []
                for n, song in enumerate(songs):
                    if song.get("path"):
                        audio = song["path"]
                    else:
                        row = await session.get(SongTrack, int(song["song_id"]))
                        if not row or not storage_service.exists(row.storage_path):
                            raise RuntimeError(f"Song {song.get('song_id')} is missing from storage.")
                        audio = str(storage_service._path(row.storage_path))
                    inputs += ["-i", audio]
                    delay = int(float(song.get("start_sec") or 0) * 1000)
                    vol = float(song.get("volume_db") if song.get("volume_db") is not None else (timeline.get("volumes") or {}).get("song", -6))
                    filters.append(
                        f"[{n+1}:a]adelay={delay}|{delay},volume={vol}dB,afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out:.2f}:d=1[a{n}]"
                    )
                mix = "".join(f"[a{n}]" for n in range(len(songs))) + f"amix=inputs={len(songs)}:duration=longest[a]"
                _run(
                    ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters + [mix]),
                     "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)]
                )
            else:
                out = video_only
            key = f"films/{album_id}/{job_id}/film.mp4"
            if storage_service.mode == "local":
                dest = storage_service._path(key)
                dest.parent.mkdir(parents=True, exist_ok=True)
                import shutil
                shutil.copyfile(out, dest)
            else:
                storage_service.put_bytes(out.read_bytes(), key, "video/mp4")
            job.status = "COMPLETED"
            job.progress = 1
            job.output_path = key
            job.finished_at = datetime.now(timezone.utc)
        except Exception as exc:
            job.status = "FAILED"
            job.error_message = str(exc)[:1000]
            job.finished_at = datetime.now(timezone.utc)
        await session.commit()
