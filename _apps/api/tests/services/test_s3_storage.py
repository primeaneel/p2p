"""Tests for S3/MinIO receipt storage and presigned URL generation."""

from __future__ import annotations

from uuid import uuid4

import pytest
from p2p_api.core.config import Settings
from p2p_api.services.storage import S3ReceiptStorage
from pytest_mock import MockerFixture


@pytest.mark.anyio
async def test_s3_upload_and_presigned_url_use_private_bucket_and_public_endpoint(
    mocker: MockerFixture,
) -> None:
    fake_client = mocker.MagicMock()
    fake_client.generate_presigned_url.side_effect = lambda *, Params, **_: (
        f"http://localhost:9000/{Params['Bucket']}/{Params['Key']}?X-Amz-Signature=abc"
    )
    boto_client_spy = mocker.patch(
        "p2p_api.services.storage.boto3.client",
        return_value=fake_client,
    )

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
    assert [call.kwargs["endpoint_url"] for call in boto_client_spy.call_args_list] == [
        "http://minio:9000",
        "http://localhost:9000",
    ]
    fake_client.put_object.assert_called_once_with(
        Bucket="p2p-receipts",
        Key=key,
        Body=b"%PDF-1.4...",
        ContentType="application/pdf",
    )
    fake_client.generate_presigned_url.assert_called_once_with(
        ClientMethod="get_object",
        Params={"Bucket": "p2p-receipts", "Key": key},
        ExpiresIn=300,
    )
    assert f"p2p-receipts/{key}" in url
