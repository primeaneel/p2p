# `_packages/storage` — Object Storage Service Agent Guide

Инструкция для AI-агентов по работе с пакетом объектного хранилища `p2p-storage`
(`src/p2p_storage/`, `Python >= 3.15`).

**Контекст и нормативные документы:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Стандарты безопасности и приватности чеков: [../../docs/STYLEGUIDE.md](../../docs/STYLEGUIDE.md);
- Контракты работы с чеками и спорами: [../../docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md);
- Инфраструктура MinIO / S3:
  [../../infrastructure/docker-compose.yml](../../infrastructure/docker-compose.yml).

---

## 1. Назначение и границы пакета

`p2p_storage` отвечает за:

1. Неблокирующую работу с S3-совместимыми хранилищами (MinIO в dev/staging, AWS S3 / Cloudflare R2 в
   production) через `boto3`;
2. Генерацию детерминированных приватных ключей для чеков (`receipts/{order_id}/{receipt_id}.pdf`) и
   файлов доказательств в спорах (`disputes/{order_id}/{attachment_id}_{filename}`);
3. Генерацию временных подписанных ссылок (Presigned URLs) для безопасного скачивания файлов
   пользователями, трейдерами и администраторами без публичного доступа к бакетам.

**Границы пакета:**

- Пакет зависит только от `boto3` и стандартной библиотеки Python (см. `pyproject.toml`);
- **Запрещено** импортировать `_apps/api`, `sqlalchemy`, `fastapi` или модели БД;
- Все синхронные вызовы сетевого I/O в `boto3` (`put_object`, `get_object`,
  `generate_presigned_url`) обязаны оборачиваться в `asyncio.to_thread(...)`.

---

## 2. Карта модулей и контрактов

- `src/p2p_storage/s3.py`:
  - `S3ConfigProtocol` — structural subtyping протокол с настройками эндпоинта, ключей, региона и
    бакета (позволяет принимать `Settings` из `p2p_api.core.config` без прямой связи пакетов);
  - `S3Config` — легковесный frozen dataclass для явной конфигурации хранилища в тестах или
    независимых сервисах;
  - `S3ReceiptStorage` — основной класс управления объектами:
    - `build_receipt_key(order_id, receipt_id=None)` — детерминированный ключ пути чека;
    - `build_dispute_attachment_key(order_id, filename, attachment_id=None)` — санитизация имени
      файла и формирование пути вложения к спору;
    - `upload_receipt(order_id, content, content_type="application/pdf", receipt_id=None)` —
      загрузка чека в бакет с метаданными;
    - `upload_dispute_attachment(order_id, filename, content, content_type=None, attachment_id=None)`
      — загрузка доказательств по спору;
    - `get_receipt_bytes(storage_key)` — чтение содержимого файла (для серверной валидации);
    - `generate_presigned_download_url(storage_key, expires_in_seconds=None)` — генерация временного
      URL (с поддержкой замены внутреннего `s3_endpoint_url` на публичный `s3_public_endpoint_url`
      при работе за reverse-proxy / в Docker).

- `src/p2p_storage/__init__.py`:
  - Экспорт: `S3Config`, `S3ConfigProtocol`, `S3ReceiptStorage`.

---

## 3. Критические правила и безопасность

1. **Приватность данных и Zero-Trust доступ:**
   - Бакеты чеков и доказательств споров **никогда** не должны быть публичными (`public-read`).
   - Доступ к скачиванию файлов клиентами разрешен **только** по подписанным ссылкам с ограниченным
     TTL (`s3_presign_ttl_seconds`, по умолчанию `300` секунд).
2. **Санитизация имен файлов:**
   - Метод `build_dispute_attachment_key` очищает имя файла от попыток Path Traversal (`../`, слеши,
     служебные символы) и ограничивает длину безопасной части до 64 символов.
3. **Неблокирующий I/O:**
   - Все методы `S3ReceiptStorage` являются асинхронными корутинами (`async def`), синхронный вызов
     `boto3` в event loop FastAPI категорически запрещен.

---

## 4. Команды проверки `_packages/storage`

```sh
# Проверка стилей и линтинг
uv run --no-sync --all-packages ruff check _packages/storage

# Проверка статической типизации
uv run --no-sync --all-packages ty check

# Запуск тестов всего репозитория
uv run --no-sync --all-packages pytest
```
