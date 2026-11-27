"""Tests for S3/MinIO receipt storage and presigned URL generation."""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from p2p_api.core.config import Settings
from p2p_api.services.storage import S3ReceiptStorage


@pytest.mark.anyio
async def test_s3_upload_and_presigned_url_use_private_bucket_and_public_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    class _FakeS3Client:
        def put_object(self, **kwargs: object) -> None:
            calls.append({"method": "put_object", **kwargs})

        def generate_presigned_url(
            self,
            *,
            ClientMethod: str,
            Params: dict[str, str],
            ExpiresIn: int,
        ) -> str:
            calls.append(
                {
                    "method": "presign",
                    "client_method": ClientMethod,
                    "params": Params,
                    "expires_in": ExpiresIn,
                }
            )
            return f"http://localhost:9000/{Params['Bucket']}/{Params['Key']}?X-Amz-Signature=abc"

    fake_client = _FakeS3Client()
    created_endpoints: list[str] = []

    def _fake_boto3_client(service_name: str, **kwargs: object) -> MagicMock:
        assert service_name == "s3"
        created_endpoints.append(str(kwargs["endpoint_url"]))
        return fake_client  # type: ignore[return-value]

    monkeypatch.setattr("p2p_api.services.storage.boto3.client", _fake_boto3_client)

    settings = Settings(
        s3_endpoint_url="http://minio:9000",
        s3_public_endpoint_url="http://localhost:9000",
        s3_bucket_receipts="p2p-receipts",
        s3_presign_ttl_seconds=300,
    )
    storage = S3ReceiptStorage(settings)
    order_id = uuid4()
    receipt_id = uuid4()

    key = await storage.upload_receipt_pdf(
        order_id=order_id,
        receipt_id=receipt_id,
        pdf_bytes=b"%PDF-1.4...",
    )
    url = await storage.get_presigned_receipt_url(key)

    assert key == f"receipts/{order_id}/{receipt_id}.pdf"
    assert created_endpoints == ["http://minio:9000", "http://localhost:9000"]
    assert calls[0]["method"] == "put_object"
    assert calls[0]["Bucket"] == "p2p-receipts"
    assert calls[0]["ContentType"] == "application/pdf"
    assert calls[1]["expires_in"] == 300
    assert f"p2p-receipts/{key}" in url
