"""S3-compatible object storage service (MinIO/AWS S3) for private PDF receipts and attachments."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID, uuid4

import boto3
from botocore.config import Config


class S3ConfigProtocol(Protocol):
    """Protocol for S3 storage configuration settings."""

    @property
    def s3_endpoint_url(self) -> str: ...

    @property
    def s3_access_key(self) -> str: ...

    @property
    def s3_secret_key(self) -> str: ...

    @property
    def s3_region(self) -> str: ...

    @property
    def s3_bucket_receipts(self) -> str: ...

    @property
    def s3_presign_ttl_seconds(self) -> int: ...

    @property
    def s3_public_endpoint_url(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class S3Config:
    """Explicit configuration parameters for S3 storage."""

    s3_endpoint_url: str
    s3_access_key: str
    s3_secret_key: str
    s3_region: str
    s3_bucket_receipts: str
    s3_presign_ttl_seconds: int = 300
    s3_public_endpoint_url: str | None = None


class S3ReceiptStorage:
    """Non-blocking wrapper around boto3 S3 client for private receipt PDFs and dispute files."""

    def __init__(self, settings: S3ConfigProtocol | S3Config) -> None:
        self._settings = settings

    def _create_client(self, *, endpoint_url: str) -> Any:
        """Create configured boto3 S3 client instance."""
        return boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=self._settings.s3_access_key,
            aws_secret_access_key=self._settings.s3_secret_key,
            region_name=self._settings.s3_region,
            config=Config(signature_version="s3v4"),
        )

    @staticmethod
    def build_receipt_key(order_id: UUID, receipt_id: UUID | None = None) -> str:
        """Build deterministic private S3 object key for a PDF receipt."""
        resolved_receipt_id = receipt_id or uuid4()
        return f"receipts/{order_id}/{resolved_receipt_id}.pdf"

    @staticmethod
    def build_dispute_attachment_key(
        order_id: UUID,
        filename: str,
        attachment_id: UUID | None = None,
    ) -> str:
        """Build private S3 object key for a dispute evidence attachment."""
        resolved_id = attachment_id or uuid4()
        safe_name = "".join(
            ch for ch in filename if ch.isalnum() or ch in ("-", "_", ".")
        ).strip(".")
        if not safe_name:
            safe_name = "attachment.bin"
        return f"disputes/{order_id}/{resolved_id}_{safe_name[:64]}"

    def _put_object_sync(
        self,
        *,
        storage_key: str,
        content: bytes,
        content_type: str,
    ) -> None:
        """Synchronously upload object bytes to S3 bucket."""
        client = self._create_client(endpoint_url=self._settings.s3_endpoint_url)
        client.put_object(
            Bucket=self._settings.s3_bucket_receipts,
            Key=storage_key,
            Body=content,
            ContentType=content_type,
        )

    async def upload_receipt_pdf(
        self,
        *,
        order_id: UUID,
        pdf_bytes: bytes,
        mime_type: str = "application/pdf",
        receipt_id: UUID | None = None,
    ) -> str:
        """Upload a receipt PDF to S3/MinIO off the event loop and return storage_key."""
        storage_key = self.build_receipt_key(order_id=order_id, receipt_id=receipt_id)
        await asyncio.to_thread(
            self._put_object_sync,
            storage_key=storage_key,
            content=pdf_bytes,
            content_type=mime_type,
        )
        return storage_key

    async def upload_dispute_attachment(
        self,
        *,
        order_id: UUID,
        content: bytes,
        content_type: str,
        filename: str,
        attachment_id: UUID | None = None,
    ) -> str:
        """Upload a dispute evidence file/video to private S3/MinIO storage."""
        storage_key = self.build_dispute_attachment_key(
            order_id=order_id,
            filename=filename,
            attachment_id=attachment_id,
        )
        await asyncio.to_thread(
            self._put_object_sync,
            storage_key=storage_key,
            content=content,
            content_type=content_type,
        )
        return storage_key

    def _presign_get_sync(self, *, storage_key: str) -> str:
        """Synchronously generate presigned GET URL for private object."""
        presign_endpoint = (
            self._settings.s3_public_endpoint_url or self._settings.s3_endpoint_url
        )
        client = self._create_client(endpoint_url=presign_endpoint)
        return str(
            client.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": self._settings.s3_bucket_receipts,
                    "Key": storage_key,
                },
                ExpiresIn=self._settings.s3_presign_ttl_seconds,
            )
        )

    async def get_presigned_receipt_url(self, storage_key: str) -> str:
        """Generate a short-lived presigned GET URL for an existing receipt object."""
        return await asyncio.to_thread(
            self._presign_get_sync,
            storage_key=storage_key,
        )
