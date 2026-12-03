"""Proxies and a content-hash cache. Full resolution stays out of matching and the UI."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image

PROXY_LONG_SIDE = 1600
UI_LONG_SIDE = 800
CHUNK_SIZE = 5 * 1024 * 1024


def content_hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def open_rgb(payload: bytes) -> Image.Image:
    """Open a JPEG, PNG, TIFF, or a camera RAW file. RAW needs rawpy."""
    try:
        return Image.open(io.BytesIO(payload)).convert("RGB")
    except Exception:
        try:
            import rawpy
        except ImportError as exc:
            raise RuntimeError("This file is not a JPEG, PNG, or TIFF, and rawpy is not installed.") from exc
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".dng") as handle:
            handle.write(payload)
            handle.flush()
            with rawpy.imread(handle.name) as raw:
                rgb = raw.postprocess()
        return Image.fromarray(rgb)


def make_proxy(payload: bytes, *, long_side: int = PROXY_LONG_SIDE) -> bytes:
    image = open_rgb(payload)
    image.thumbnail((long_side, long_side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


class DerivativeCache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, digest: str) -> Path:
        return self.root / digest[:2] / f"{digest}.jpg"

    def get(self, digest: str) -> bytes | None:
        path = self.path_for(digest)
        if path.exists():
            return path.read_bytes()
        return None

    def put(self, digest: str, proxy: bytes) -> Path:
        path = self.path_for(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(proxy)
        return path

    def proxy_for(self, payload: bytes) -> tuple[str, bytes, bool]:
        digest = content_hash(payload)
        cached = self.get(digest)
        if cached is not None:
            return digest, cached, True
        proxy = make_proxy(payload)
        self.put(digest, proxy)
        return digest, proxy, False


class ChunkedUpload:
    def __init__(self, root: Path, *, chunk_size: int = CHUNK_SIZE) -> None:
        self.root = root
        self.chunk_size = chunk_size
        self.root.mkdir(parents=True, exist_ok=True)

    def start(self, upload_id: str, size: int, digest: str) -> dict:
        folder = self.root / upload_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "meta.txt").write_text(f"{size}\n{digest}\n", encoding="utf-8")
        return {"upload_id": upload_id, "chunk_size": self.chunk_size, "size": size, "sha256": digest}

    def write_chunk(self, upload_id: str, index: int, payload: bytes) -> None:
        folder = self.root / upload_id
        (folder / f"{index:08d}.part").write_bytes(payload)

    def complete(self, upload_id: str) -> bytes:
        folder = self.root / upload_id
        parts = sorted(folder.glob("*.part"))
        data = b"".join(part.read_bytes() for part in parts)
        expected_size, expected_hash = (folder / "meta.txt").read_text(encoding="utf-8").splitlines()
        if len(data) != int(expected_size):
            raise ValueError(f"Upload is {len(data)} bytes, expected {expected_size}.")
        actual = content_hash(data)
        if actual != expected_hash:
            raise ValueError("Upload bytes do not match the declared sha256.")
        return data
