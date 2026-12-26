import re
from pathlib import Path

from app.config import settings


def sanitize_segment(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_\-+ ]", "", value.strip())
    cleaned = cleaned.replace(" ", "_").replace("+", "_")
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned or "unknown"


def style_segment(style_type: str) -> str:
    return sanitize_segment(style_type)


def build_template_folder(
    event_type: str,
    orientation: str,
    sheet_size: str,
    style_type: str,
    template_id: str,
) -> Path:
    root = settings.storage_root / settings.templates_root
    return (
        root
        / sanitize_segment(event_type)
        / sanitize_segment(orientation)
        / sanitize_segment(sheet_size)
        / style_segment(style_type)
        / template_id
    )


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def public_storage_url(relative_path: str) -> str:
    base = settings.public_base_url.rstrip("/")
    rel = relative_path.replace("\\", "/").lstrip("/")
    return f"{base}/storage/{rel}"


def relative_to_storage(path: Path) -> str:
    return path.relative_to(settings.storage_root).as_posix()
