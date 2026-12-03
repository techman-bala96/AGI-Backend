"""Object storage: MinIO/S3 when it is reachable, otherwise files on disk.

Uploads are addressed by presigned URLs so the browser can PUT each chunk
directly and never has to buffer a whole video in JavaScript memory.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
import uuid
from pathlib import Path

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from ..core.config import settings

# PR #9 local-objects path (studio_uploads / film_bridge). Also used as a fallback
# when files were written before the var/storage layout existed.
LOCAL_ROOT = Path(__file__).resolve().parents[2] / "storage" / "local-objects"

logger = logging.getLogger(__name__)


class StorageService:
    def __init__(self) -> None:
        self.bucket_name = settings.MINIO_BUCKET_NAME
        self.root = Path(__file__).resolve().parents[2] / "var" / "storage"
        self.s3 = None
        self.mode = "local"
        backend = (settings.STORAGE_BACKEND or "auto").lower()
        if backend != "local":
            try:
                self.s3 = boto3.client(
                    "s3",
                    endpoint_url=f"http://{settings.MINIO_ENDPOINT}",
                    aws_access_key_id=settings.MINIO_ACCESS_KEY,
                    aws_secret_access_key=settings.MINIO_SECRET_KEY,
                    config=Config(
                        signature_version="s3v4",
                        connect_timeout=2,
                        read_timeout=5,
                        retries={"max_attempts": 1},
                    ),
                    region_name="us-east-1",
                )
                self._ensure_bucket_exists()
                self.mode = "s3"
                logger.info("Storage: MinIO bucket %s", self.bucket_name)
            except Exception as exc:
                if backend == "s3":
                    logger.warning("MinIO required but unavailable (%s); using local disk", exc)
                else:
                    logger.info("MinIO not reachable (%s); using local disk", exc)
                self.s3 = None
                self.mode = "local"
        if self.mode == "local":
            self.root.mkdir(parents=True, exist_ok=True)

    def _ensure_bucket_exists(self) -> None:
        assert self.s3 is not None
        try:
            self.s3.head_bucket(Bucket=self.bucket_name)
        except Exception:
            logger.info("Creating bucket %s", self.bucket_name)
            self.s3.create_bucket(Bucket=self.bucket_name)

    def _path(self, key: str) -> Path:
        safe = key.lstrip("/").replace("..", "")
        path = (self.root / safe).resolve()
        if not str(path).startswith(str(self.root.resolve())):
            raise ValueError("Invalid storage key")
        return path

    def _legacy_path(self, key: str) -> Path:
        safe = key.lstrip("/").replace("..", "")
        path = (LOCAL_ROOT / safe).resolve()
        if not str(path).startswith(str(LOCAL_ROOT.resolve())):
            raise ValueError("Invalid storage key")
        return path

    def save_local(self, data: bytes, object_key: str) -> str:
        path = self._legacy_path(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return object_key

    def local_path(self, object_key: str) -> Path | None:
        if not object_key:
            return None
        for candidate in (self._legacy_path(object_key), self._path(object_key)):
            if candidate.is_file():
                return candidate
        return None

    def read_bytes(self, object_key: str) -> bytes:
        local = self.local_path(object_key)
        if local is not None:
            return local.read_bytes()
        return self.get_bytes(object_key)

    def sign(self, key: str, exp: int) -> str:
        msg = f"{key}:{exp}".encode()
        return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()

    def verify(self, key: str, exp: int, sig: str) -> bool:
        if exp < int(time.time()):
            return False
        expected = self.sign(key, exp)
        return hmac.compare_digest(expected, sig or "")

    def local_url(self, key: str, *, expires_in: int = 3600, method: str = "GET") -> str:
        exp = int(time.time()) + expires_in
        sig = self.sign(key, exp)
        base = settings.PUBLIC_BASE_URL.rstrip("/")
        route = "media" if method == "GET" else "uploads/direct"
        return f"{base}{settings.API_V1_STR}/{route}?key={key}&exp={exp}&sig={sig}"

    def put_bytes(self, data: bytes, object_key: str, content_type: str = "application/octet-stream") -> str:
        if self.mode == "s3" and self.s3 is not None:
            self.s3.put_object(Bucket=self.bucket_name, Key=object_key, Body=data, ContentType=content_type)
        else:
            path = self._path(object_key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return object_key

    def upload_file(self, file_data, object_key: str, content_type: str | None = None) -> str:
        data = file_data.read() if hasattr(file_data, "read") else bytes(file_data)
        return self.put_bytes(data, object_key, content_type or "application/octet-stream")

    def upload_bytes(self, data: bytes, object_key: str, content_type: str = "image/webp") -> str:
        return self.put_bytes(data, object_key, content_type)

    def get_bytes(self, object_key: str) -> bytes:
        local = self.local_path(object_key)
        if local is not None:
            return local.read_bytes()
        if self.mode == "s3" and self.s3 is not None:
            resp = self.s3.get_object(Bucket=self.bucket_name, Key=object_key)
            return resp["Body"].read()
        return self._path(object_key).read_bytes()

    def exists(self, object_key: str) -> bool:
        if self.mode == "s3" and self.s3 is not None:
            try:
                self.s3.head_object(Bucket=self.bucket_name, Key=object_key)
                return True
            except (ClientError, BotoCoreError):
                return False
        return self.local_path(object_key) is not None

    def get_presigned_url(self, object_key: str, expires_in: int = 3600) -> str:
        if not object_key:
            return ""
        if object_key.startswith("http://") or object_key.startswith("https://"):
            return object_key
        if self.mode == "s3" and self.s3 is not None:
            return self.s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket_name, "Key": object_key},
                ExpiresIn=expires_in,
            )
        return self.local_url(object_key, expires_in=expires_in, method="GET")

    def get_presigned_upload_url(self, object_key: str, content_type: str = "image/jpeg", expires_in: int = 3600) -> str:
        if self.mode == "s3" and self.s3 is not None:
            return self.s3.generate_presigned_url(
                "put_object",
                Params={"Bucket": self.bucket_name, "Key": object_key, "ContentType": content_type},
                ExpiresIn=expires_in,
            )
        return self.local_url(object_key, expires_in=expires_in, method="PUT")

    def playback_url(self, object_key: str | None) -> str | None:
        if not object_key:
            return None
        return self.get_presigned_url(object_key)

    def write_part(self, upload_id: str, part_number: int, data: bytes) -> str:
        path = self.root / "multipart" / upload_id / f"{part_number:05d}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return hashlib.md5(data).hexdigest()

    def assemble_parts(self, upload_id: str, object_key: str, part_numbers: list[int]) -> int:
        dest = self._path(object_key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        with dest.open("wb") as out:
            for n in part_numbers:
                part = self.root / "multipart" / upload_id / f"{n:05d}"
                blob = part.read_bytes()
                out.write(blob)
                total += len(blob)
        return total

    def create_s3_multipart(self, object_key: str, content_type: str) -> str | None:
        if self.mode != "s3" or self.s3 is None:
            return None
        resp = self.s3.create_multipart_upload(Bucket=self.bucket_name, Key=object_key, ContentType=content_type)
        return resp["UploadId"]

    def presign_s3_part(self, object_key: str, upload_id: str, part_number: int, expires_in: int = 3600) -> str:
        assert self.s3 is not None
        return self.s3.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self.bucket_name,
                "Key": object_key,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=expires_in,
        )

    def complete_s3_multipart(self, object_key: str, upload_id: str, parts: list[dict]) -> None:
        assert self.s3 is not None
        self.s3.complete_multipart_upload(
            Bucket=self.bucket_name,
            Key=object_key,
            UploadId=upload_id,
            MultipartUpload={"Parts": parts},
        )

    def abort_s3_multipart(self, object_key: str, upload_id: str) -> None:
        if self.s3 is None:
            return
        self.s3.abort_multipart_upload(Bucket=self.bucket_name, Key=object_key, UploadId=upload_id)

    def part_put_url(self, upload_id: str, part_number: int, expires_in: int = 3600) -> str:
        key = f"multipart/{upload_id}/{part_number}"
        exp = int(time.time()) + expires_in
        sig = self.sign(key, exp)
        base = settings.PUBLIC_BASE_URL.rstrip("/")
        return (
            f"{base}{settings.API_V1_STR}/uploads/parts/{upload_id}/{part_number}"
            f"?exp={exp}&sig={sig}"
        )

    def key_raw_upload(self, album_id: int, unique_id: str, extension: str) -> str:
        return f"raw-uploads/{album_id}/{unique_id}.{extension}"

    def key_preview(self, album_id: int, image_id: int) -> str:
        return f"previews/{album_id}/{image_id}.webp"

    def key_render(self, album_id: int, job_id: int, filename: str) -> str:
        return f"renders/{album_id}/{job_id}/{filename}"

    def key_template_asset(self, template_id: int, filename: str) -> str:
        return f"templates/{template_id}/{filename}"

    def key_identity_sample(self, album_id: int, identity_id: int, unique_id: str, extension: str = "jpg") -> str:
        return f"identity-samples/{album_id}/{identity_id}/{unique_id}.{extension}"

    def new_object_key(self, album_id: int, kind: str, filename: str) -> str:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
        return f"{kind}/{album_id}/{uuid.uuid4().hex}.{ext}"


storage_service = StorageService()
