"""Fast, low-RAM raw video ingestion, ffprobe validation, thumbnailing, and Google Drive link import."""
from __future__ import annotations

import json
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import httpx

ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mts", ".m2ts"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tiff", ".gif", ".psd"}
ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


class VideoIngestError(ValueError):
    """Raised when an uploaded or imported file is not valid raw video footage."""


class DriveAccessError(VideoIngestError):
    """Raised when a Google Drive link is invalid, private, or contains no readable videos."""


def is_allowed_video_name(filename: str) -> bool:
    ext = Path(filename or "").suffix.lower()
    return ext in ALLOWED_VIDEO_EXTS


def is_image_name(filename: str) -> bool:
    ext = Path(filename or "").suffix.lower()
    return ext in IMAGE_EXTS


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in {"0/0", "N/A"}:
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 2) if d > 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return round(float(rate_str), 2)
    except ValueError:
        return 30.0


def probe_video(path: Path) -> dict[str, Any]:
    """Validate that a file contains a genuine moving video stream and extract metadata."""
    if not path.exists() or path.stat().st_size == 0:
        raise VideoIngestError("File is empty or could not be read.")

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise VideoIngestError("Could not read video stream. Please upload a valid MP4, MOV, MKV, or WebM video.")

    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise VideoIngestError("Could not parse video metadata.") from exc

    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    # Pick the primary moving video stream (ignore attached cover art / mjpeg thumbnails)
    video_streams = [
        s for s in streams
        if s.get("codec_type") == "video"
        and not (s.get("disposition", {}).get("attached_pic") == 1)
        and (s.get("codec_name") or "").lower() not in {"mjpeg", "png", "bmp", "webp", "gif"}
    ]
    if not video_streams:
        raise VideoIngestError(
            "Still images are not supported as raw footage. Please upload genuine moving video clips (MP4, MOV, MKV, WebM)."
        )

    v = video_streams[0]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

    duration = 0.0
    for raw_dur in (fmt.get("duration"), v.get("duration")):
        try:
            if raw_dur is not None and float(raw_dur) > 0:
                duration = float(raw_dur)
                break
        except (TypeError, ValueError):
            pass

    if duration < 0.35:
        raise VideoIngestError("Clip is too short (< 0.35s) or is a single still frame. Please upload real video footage.")

    width = int(v.get("width") or 0)
    height = int(v.get("height") or 0)
    if width < 64 or height < 64:
        raise VideoIngestError("Video resolution is too small to process.")

    fps = _parse_fps(v.get("avg_frame_rate") or v.get("r_frame_rate"))
    if fps <= 0 or fps > 240:
        fps = 30.0

    tags = {**(fmt.get("tags") or {}), **(v.get("tags") or {})}
    creation_time = tags.get("creation_time") or tags.get("com.apple.quicktime.creationdate") or ""

    return {
        "duration_s": round(duration, 2),
        "width": width,
        "height": height,
        "fps": fps,
        "codec": str(v.get("codec_name") or "unknown"),
        "has_audio": bool(audio_streams),
        "size_bytes": int(path.stat().st_size),
        "creation_time": str(creation_time),
    }


def extract_thumbnail(video_path: Path, thumb_path: Path, duration_s: float = 0.0) -> Path:
    """Extract a crisp 480px JPEG thumbnail from ~20% into the clip in a single fast seek."""
    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    seek_s = max(0.0, min(duration_s * 0.2, 3.0)) if duration_s > 0.6 else 0.0
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{seek_s:.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale=480:-2",
        "-q:v",
        "4",
        str(thumb_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=20)
    if proc.returncode != 0 or not thumb_path.exists():
        # Retry from 0.0s in case keyframe seek missed
        cmd[3] = "0.00"
        subprocess.run(cmd, capture_output=True, timeout=20)
    return thumb_path


# ---------------------------------------------------------------------------
# Google Drive URL parsing & streaming importer
# ---------------------------------------------------------------------------

_FOLDER_RE = re.compile(r"drive\.google\.com/(?:drive/(?:u/\d+/)?folders|folderview\?id=)([A-Za-z0-9_-]{10,})")
_FOLDER_PATH_RE = re.compile(r"drive\.google\.com/drive/(?:u/\d+/)?folders/([A-Za-z0-9_-]{10,})")
_FILE_D_RE = re.compile(r"drive\.google\.com/file/d/([A-Za-z0-9_-]{10,})")
_ID_PARAM_RE = re.compile(r"[?&]id=([A-Za-z0-9_-]{10,})")


def parse_drive_url(url: str) -> dict[str, str]:
    """Parse a Google Drive file or folder URL into {'kind': 'file'|'folder', 'id': '...'}."""
    raw = (url or "").strip()
    if not raw:
        raise DriveAccessError("Please paste a Google Drive file or folder link.")
    if "drive.google.com" not in raw and "docs.google.com" not in raw and "drive.usercontent.google.com" not in raw:
        raise DriveAccessError("That does not look like a Google Drive link. Paste a drive.google.com file or folder URL.")

    m = _FOLDER_PATH_RE.search(raw) or _FOLDER_RE.search(raw)
    if m:
        return {"kind": "folder", "id": m.group(1)}
    m = _FILE_D_RE.search(raw)
    if m:
        return {"kind": "file", "id": m.group(1)}
    m = _ID_PARAM_RE.search(raw)
    if m:
        kind = "folder" if "folder" in raw.lower() else "file"
        return {"kind": kind, "id": m.group(1)}
    raise DriveAccessError(
        "Could not find a Google Drive file or folder ID in that link. "
        "Please copy the full share link from Google Drive."
    )


def _list_public_drive_folder(folder_id: str, client: httpx.Client) -> list[dict[str, str]]:
    """List video files inside a publicly shared Google Drive folder via embeddedfolderview."""
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    resp = client.get(url, follow_redirects=True)
    if resp.status_code in {401, 403, 404}:
        raise DriveAccessError(
            "This Google Drive folder is private or unavailable. "
            "Set sharing to 'Anyone with the link can view' and try again."
        )
    html = resp.text or ""
    if "accounts.google.com/ServiceLogin" in str(resp.url) or "Sign in" in html[:1500] and "flip-entry" not in html:
        raise DriveAccessError(
            "This Google Drive folder requires sign-in. "
            "Set sharing to 'Anyone with the link can view' and try again."
        )

    # Parse entries from embeddedfolderview HTML: href="https://drive.google.com/file/d/<ID>/view..." and title
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    entry_re = re.compile(
        r'href="https://drive\.google\.com/file/d/([A-Za-z0-9_-]{10,})/[^"]*"[^>]*>.*?class="flip-entry-title">([^<]+)<',
        re.DOTALL,
    )
    for file_id, title in entry_re.findall(html):
        if file_id in seen:
            continue
        seen.add(file_id)
        clean_name = title.strip()
        if is_allowed_video_name(clean_name):
            items.append({"id": file_id, "name": clean_name})

    # Fallback pattern if HTML structure varies slightly
    if not items:
        for file_id in re.findall(r"https://drive\.google\.com/file/d/([A-Za-z0-9_-]{10,})/", html):
            if file_id not in seen:
                seen.add(file_id)
                items.append({"id": file_id, "name": f"drive_{file_id[:8]}.mp4"})

    if not items:
        raise DriveAccessError(
            "No video files were found in that Google Drive folder (or the folder is private). "
            "Ensure the folder contains MP4/MOV/MKV/WebM videos and is shared as 'Anyone with the link can view'."
        )
    return items


def _filename_from_headers(headers: httpx.Headers, fallback: str) -> str:
    cd = headers.get("content-disposition") or ""
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.IGNORECASE)
    if m:
        return urllib.parse.unquote(m.group(1)).strip().strip('"')
    m = re.search(r'filename="?([^";]+)"?', cd, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return fallback


def _stream_drive_file(file_id: str, dest_dir: Path, fallback_name: str, client: httpx.Client) -> Path:
    """Stream a single Google Drive file directly to disk without buffering in RAM."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    candidate_urls = [
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&confirm=t&id={file_id}",
    ]

    last_error = "Could not download video from Google Drive."
    for dl_url in candidate_urls:
        with client.stream("GET", dl_url, follow_redirects=True) as resp:
            ctype = (resp.headers.get("content-type") or "").lower()
            if resp.status_code in {401, 403, 404}:
                raise DriveAccessError(
                    "This Google Drive file is private or unavailable. "
                    "Set sharing to 'Anyone with the link can view' and try again."
                )
            if "text/html" in ctype:
                body = resp.read().decode("utf-8", errors="ignore")[:8000]
                if "accounts.google.com" in str(resp.url) or "Sign in" in body or "You need access" in body:
                    raise DriveAccessError(
                        "This Google Drive link is private or restricted. "
                        "Please set sharing to 'Anyone with the link can view' and try again."
                    )
                # Check if Drive returned a virus-scan confirm form with uuid
                uuid_m = re.search(r'name="uuid"\s+value="([^"]+)"', body)
                if uuid_m:
                    confirm_url = (
                        f"https://drive.usercontent.google.com/download"
                        f"?id={file_id}&export=download&confirm=t&uuid={uuid_m.group(1)}"
                    )
                    with client.stream("GET", confirm_url, follow_redirects=True) as resp2:
                        if resp2.status_code == 200 and "text/html" not in (resp2.headers.get("content-type") or "").lower():
                            fname = _filename_from_headers(resp2.headers, fallback_name)
                            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", fname)
                            if not Path(safe).suffix:
                                safe += ".mp4"
                            out_path = dest_dir / safe
                            with out_path.open("wb") as fh:
                                for chunk in resp2.iter_bytes(chunk_size=1024 * 256):
                                    fh.write(chunk)
                            return out_path
                last_error = "Google Drive returned a web page instead of the raw video file. Ensure sharing is set to 'Anyone with the link can view'."
                continue

            if resp.status_code >= 400:
                last_error = f"Google Drive download failed with status {resp.status_code}."
                continue

            fname = _filename_from_headers(resp.headers, fallback_name)
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", fname)
            if not Path(safe).suffix:
                safe += ".mp4"
            out_path = dest_dir / safe
            with out_path.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)
            return out_path

    raise DriveAccessError(last_error)


def import_from_drive(
    url: str,
    dest_dir: Path,
    progress_cb: Callable[[int, int, str], None] | None = None,
    max_files: int = 40,
) -> list[Path]:
    """Import one or more raw video files from a Google Drive file or folder link."""
    parsed = parse_drive_url(url)
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}
    downloaded: list[Path] = []

    with httpx.Client(headers=headers, timeout=httpx.Timeout(30.0, read=180.0)) as client:
        if parsed["kind"] == "file":
            if progress_cb:
                progress_cb(1, 1, "Downloading video 1 of 1 from Google Drive…")
            path = _stream_drive_file(parsed["id"], dest_dir, f"drive_{parsed['id'][:8]}.mp4", client)
            downloaded.append(path)
        else:
            entries = _list_public_drive_folder(parsed["id"], client)[:max_files]
            total = len(entries)
            for idx, item in enumerate(entries, start=1):
                if progress_cb:
                    progress_cb(idx, total, f"Downloading {idx} of {total}: {item['name']}")
                path = _stream_drive_file(item["id"], dest_dir, item["name"], client)
                downloaded.append(path)

    return downloaded
