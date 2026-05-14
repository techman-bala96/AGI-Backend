import boto3
from botocore.client import Config
from ..core.config import settings
import logging

logger = logging.getLogger(__name__)

class StorageService:
    def __init__(self):
        print(f"Connecting to MinIO at {settings.MINIO_ENDPOINT}...")
        self.s3 = boto3.client(
            's3',
            endpoint_url=f"http://{settings.MINIO_ENDPOINT}",
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
            config=Config(signature_version='s3v4'),
            region_name='us-east-1'
        )
        self.bucket_name = settings.MINIO_BUCKET_NAME
        self._ensure_bucket_exists()

    def _ensure_bucket_exists(self):
        try:
            self.s3.head_bucket(Bucket=self.bucket_name)
            
        except Exception:
            logger.info(f"Creating bucket {self.bucket_name}")
            self.s3.create_bucket(Bucket=self.bucket_name)

    def upload_file(self, file_data, object_key: str, content_type: str = None):
        extra_args = {}
        if content_type:
            extra_args['ContentType'] = content_type
        self.s3.upload_fileobj(file_data, self.bucket_name, object_key, ExtraArgs=extra_args)
        return f"{self.bucket_name}/{object_key}"

    def upload_bytes(self, data: bytes, object_key: str, content_type: str = "image/webp"):
        import io
        self.s3.upload_fileobj(io.BytesIO(data), self.bucket_name, object_key, ExtraArgs={"ContentType": content_type})
        return f"{self.bucket_name}/{object_key}"

    def get_presigned_url(self, object_key: str, expires_in: int = 3600):
        return self.s3.generate_presigned_url(
            'get_object',
            Params={'Bucket': self.bucket_name, 'Key': object_key},
            ExpiresIn=expires_in
        )

    def get_presigned_upload_url(self, object_key: str, content_type: str = "image/jpeg", expires_in: int = 3600):
        return self.s3.generate_presigned_url(
            'put_object',
            Params={
                'Bucket': self.bucket_name,
                'Key': object_key,
                'ContentType': content_type,
            },
            ExpiresIn=expires_in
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

storage_service = StorageService()
