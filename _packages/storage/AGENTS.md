# `_packages/storage` — S3 / MinIO Storage Agent Guide (`p2p_storage`)

Guide for AI agents working with object storage for receipts and dispute attachments
(`package = "p2p-storage"`, `Python >= 3.15`).

**Context:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Agent development automation: [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Module Map (`src/p2p_storage/`)

- `__init__.py` — public exports (`S3Config`, `S3ConfigProtocol`, `S3ReceiptStorage`);
- `s3.py` — `S3ReceiptStorage`: non-blocking wrapper over `boto3` (`s3v4`) for a private MinIO / AWS
  S3 bucket:
  - `build_receipt_key(order_id, receipt_id)` -> `receipts/{order_id}/{receipt_id}.pdf`;
  - `build_dispute_attachment_key(order_id, filename, attachment_id)` -> sanitized key
    `disputes/{order_id}/{attachment_id}_{safe_name}`;
  - `upload_receipt_pdf(...)`, dispute attachment uploads, and short-lived presigned URL generation
    with support for a separate `s3_public_endpoint_url`.

---

## 2. Critical Rules for `p2p_storage`

1. **Isolation from `_apps/api`:** configuration is accepted via `S3ConfigProtocol` or `S3Config`.
   Imports from `p2p_api` are forbidden.
2. **Non-blocking event loop:** all synchronous `boto3` calls (`put_object`, `get_object`,
   `generate_presigned_url`, `head_bucket`, etc.) must run via `await asyncio.to_thread(...)`.
3. **Privacy & key safety:**
   - The receipts bucket is always private — expose only short-lived presigned URLs
     (`s3_presign_ttl_seconds`, default `300`s), using `s3_public_endpoint_url` for client-facing
     links;
   - User-supplied filenames in `build_dispute_attachment_key` must always be sanitized against path
     traversal and special characters.
4. **Never log secrets:** `s3_access_key` and `s3_secret_key` must never appear in logs or exception
   messages.

---

## 3. Verification Commands for `_packages/storage`

```sh
uv run --no-sync --all-packages ruff check _packages/storage
uv run --no-sync --all-packages ruff format --check _packages/storage
uv run --no-sync --all-packages ty check
# S3 integration is covered by _apps/api/tests/services/test_s3_storage.py
uv run --no-sync --all-packages pytest _apps/api/tests/services/test_s3_storage.py
```
