"""S3-compatible object storage (Neon Object Storage, R2, AWS S3, MinIO)."""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any
from uuid import UUID

from app.core.config import Settings
from app.services.storage.base import StoredObject


class S3ObjectStorage:
    backend_name = "s3"

    def __init__(self, settings: Settings) -> None:
        import boto3
        from botocore.config import Config

        if not settings.r2_bucket or not settings.r2_access_key_id:
            raise RuntimeError("S3 storage needs R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY")
        self.bucket = settings.r2_bucket
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint or None,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name=settings.s3_region or None,
            config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
        )

    async def save_bytes(self, *, storage_key: str, data: bytes, mime_type: str) -> StoredObject:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self.bucket,
            Key=storage_key,
            Body=data,
            ContentType=mime_type,
        )
        return StoredObject(
            storage_key=storage_key,
            byte_size=len(data),
            checksum_sha256=hashlib.sha256(data).hexdigest(),
            mime_type=mime_type,
        )

    async def read_bytes(self, *, storage_key: str) -> bytes:
        def _get() -> bytes:
            return self._client.get_object(Bucket=self.bucket, Key=storage_key)["Body"].read()

        return await asyncio.to_thread(_get)

    async def exists(self, *, storage_key: str) -> bool:
        from botocore.exceptions import ClientError

        def _head() -> bool:
            try:
                self._client.head_object(Bucket=self.bucket, Key=storage_key)
                return True
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                    return False
                raise

        return await asyncio.to_thread(_head)

    async def delete(self, *, storage_key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self.bucket, Key=storage_key)

    async def signed_download_url(
        self, *, storage_key: str, expires_seconds: int = 3600
    ) -> str | None:
        if not await self.exists(storage_key=storage_key):
            return None
        return await asyncio.to_thread(
            self._client.generate_presigned_url,
            "get_object",
            Params={"Bucket": self.bucket, "Key": storage_key},
            ExpiresIn=expires_seconds,
        )

    async def ensure_tenant_folders(self, *, organization_id: str) -> None:
        # S3 has no real folders; prefixes exist implicitly once objects are written.
        UUID(organization_id)
