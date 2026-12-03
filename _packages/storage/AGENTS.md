# `_packages/storage` — S3 / MinIO Storage Agent Guide (`p2p_storage`)

Инструкция для AI-агентов по работе с объектным хранилищем чеков и вложений споров
(`package = "p2p-storage"`, `Python >= 3.15`).

**Контекст:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Автоматизация разработки агентом:
  [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Карта модулей (`src/p2p_storage/`)

- `__init__.py` — публичный экспорт (`S3Config`, `S3ConfigProtocol`, `S3ReceiptStorage`);
- `s3.py` — `S3ReceiptStorage`: неблокирующая обёртка над `boto3` (`s3v4`) для работы с приватным
  бакетом MinIO / AWS S3:
  - `build_receipt_key(order_id, receipt_id)` -> `receipts/{order_id}/{receipt_id}.pdf`;
  - `build_dispute_attachment_key(order_id, filename, attachment_id)` -> санитизированный ключ
    `disputes/{order_id}/{attachment_id}_{safe_name}`;
  - `upload_receipt_pdf(...)`, загрузка вложений споров и генерация краткоживущих presigned URL с
    поддержкой раздельного `s3_public_endpoint_url`.

---

## 2. Критические правила для `p2p_storage`

1. **Изоляция от `_apps/api`:** конфигурация принимается через `S3ConfigProtocol` или `S3Config`.
   Запрещены импорты из `p2p_api`.
2. **Неблокирующий event loop:** любые синхронные вызовы `boto3` (`put_object`, `get_object`,
   `generate_presigned_url`, `head_bucket` и т.д.) обязаны выполняться через
   `await asyncio.to_thread(...)`.
3. **Приватность и безопасность ключей:**
   - Бакет чеков всегда приватный — наружу отдаются только presigned URL с ограниченным TTL
     (`s3_presign_ttl_seconds`, по умолчанию `300` сек), а для клиентского доступа учитывается
     `s3_public_endpoint_url`;
   - Пользовательские имена файлов в `build_dispute_attachment_key` всегда очищаются от path
     traversal и спецсимволов.
4. **Не логируй секреты:** `s3_access_key` и `s3_secret_key` никогда не должны попадать в логи или
   тексты исключений.

---

## 3. Команды проверки `_packages/storage`

```sh
uv run --no-sync --all-packages ruff check _packages/storage
uv run --no-sync --all-packages ruff format --check _packages/storage
uv run --no-sync --all-packages ty check
# S3-интеграция покрывается тестами _apps/api/tests/services/test_s3_storage.py
uv run --no-sync --all-packages pytest _apps/api/tests/services/test_s3_storage.py
```
