# `_packages/domain` — Pure Domain Kernel Agent Guide

Инструкция для AI-агентов по работе с чистым доменным пакетом `p2p-domain` (`src/p2p_domain/`,
`Python >= 3.15`).

**Контекст и нормативные документы:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Финансовые инварианты: [../../docs/STYLEGUIDE.md](../../docs/STYLEGUIDE.md);
- Конечный автомат: [../../docs/STATE_MACHINE.md](../../docs/STATE_MACHINE.md);
- Формулы расчетов и округления:
  [../../docs/DATA_MODEL.md](../../docs/DATA_MODEL.md#5-формулы-расчетов-и-правила-округления);
- Ошибки и коды:
  [../../docs/API_CONTRACTS.md](../../docs/API_CONTRACTS.md#2-формат-денежных-значений-и-ошибок).

---

## 1. Жесткие границы пакета (Zero-I/O Contract)

`p2p_domain` — это **чистая детерминированная логика без I/O**:

- **Строго запрещено** импортировать `fastapi`, `sqlalchemy`, `redis`, `celery`, `httpx`, `boto3`
  или `p2p_api`, а также выполнять сетевые запросы, работу с БД, чтение env-переменных или запись на
  диск.
- Все зависимости пакета должны быть явно перечислены в `_packages/domain/pyproject.toml`.
  _(Примечание: сейчас `security.py` использует `orjson`, а `blockchain.py` — `tronpy`, хотя эти две
  библиотеки пока не добавлены в `dependencies` внутри `_packages/domain/pyproject.toml` и
  подтягиваются через `_apps/api` в workspace. При правке зависимостей проверь их явное
  объявление.)_
- Все публичные символы экспортируются через `src/p2p_domain/__init__.py` (`__all__`).

---

## 2. Карта модулей

- `enums.py` — канонические `StrEnum`: `AccountType`, `OwnerType`, `LedgerDirection`,
  `LedgerReferenceType`, `OrderStatus`, `ReceiptVerificationStatus`, `DisputeVerdict`,
  `WithdrawalStatus`.
- `exceptions.py` — базовый класс `ApiError(status_code, code, message)` и типизированные
  доменные/HTTP-исключения (`InvalidPayloadError`, `UnauthorizedError`, `ForbiddenError`,
  `OrderNotFoundError`, `QrDuplicateError`, `IdempotencyConflictError`, `InvalidOrderStateError`,
  `QrInvalidFormatError`, `QrAmountMismatchError`, `QrTtlTooLowError`, `MaintenanceModeError` и
  др.).
- `finance.py` — квантование `quantize_usdt` (`0.000001`), `quantize_rub` (`0.01`), `ROUND_HALF_UP`,
  `OrderFinancials`, `RecalculatedSettlement`, `calculate_order_amounts`,
  `recalculate_expired_paid`.
- `state_machine.py` — таблица допустимых переходов `ALLOWED_TRANSITIONS` и проверка
  `assert_transition_allowed(current, target)`.
- `qr.py` — `ParsedQr`, `parse_and_validate_qr` (СБП `https://qr.nspk.ru/` и ГОСТ Р 56042-2014
  `ST00011|`/`ST00012|`, сумма в копейках -> `RUB`, детерминированная нормализация и `SHA-256`,
  проверка TTL/EXP `>= 120` сек; для статического QR без `ttl`/`exp` возвращает
  `qr_expires_at=None`), `generate_qr_png_bytes` (`qrcode`), `decode_qr_image_bytes`
  (`opencv-python-headless`).
- `pdf_receipt.py` — `BLACKLISTED_EDITORS`, `WHITELISTED_GENERATORS`, `ReceiptVerificationResult`,
  `verify_pdf_receipt` (принимает только `application/pdf`, проверяет `/Producer` и `/Creator`,
  сверяет сумму и время `parsed_paid_at > order_accepted_at`; **не бросает исключения** при провале
  проверки PDF, а возвращает `verified=False` с `failure_reason`).
- `security.py` — RFC 6238 TOTP (`pyotp`), JWT HS256 (`pyjwt`), Argon2 (`pwdlib`), симметричное
  шифрование Fernet (`cryptography`), а также legacy HMAC/API-key хелперы.
- `blockchain.py` — `USDT_TRC20_CONTRACT_MAINNET`, `is_valid_trc20_address` (Base58Check),
  `is_usdt_trc20_contract`, `estimate_trc20_transfer_fee_sun`, `sun_to_trx`.

---

## 3. Обязательные инварианты

1. **Финансовая математика (`finance.py`):**
   - Используй исключительно `decimal.Decimal` (создание из `str`), квантование `ROUND_HALF_UP`:
     `USDT_QUANT = Decimal("0.000001")`, `RUB_QUANT = Decimal("0.01")`.
   - Сохраняй точное равенство суммы частей без потери `0.000001` USDT (остаток маржи вычисляется
     вычитанием после квантования).
2. **QR и PDF (`qr.py`, `pdf_receipt.py`):**
   - Нормализация URL НСПК обязана давать стабильный `SHA-256` независимо от порядка
     query-параметров и завершающего `/` в пути.
   - `verify_pdf_receipt` при нечитаемом PDF, запрещенном редакторе, неизвестном генераторе,
     неверной сумме или времени `<= accepted_at` возвращает
     `ReceiptVerificationResult(verified=False, ...)` для перевода ордера в `on_hold`.
3. **Время в чистых функциях:** передавай `now: datetime | None = None` (с fallback
   `datetime.now(UTC)`), чтобы юнит-тесты были полностью детерминированными.

---

## 4. Статус соответствия целевому MVP (`docs/`)

Часть кода в `p2p_domain` еще отражает старую B2B-модель и подлежит приведению к `docs/` при
миграции:

| Модуль             | Текущее состояние в коде                                                                                                                     | Целевой контракт в `docs/`                                                                                                                                            |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `enums.py`         | `MERCHANT_AVAILABLE`, `MERCHANT_FROZEN`, `TRADER_INSURANCE`, `OwnerType.MERCHANT`, `ADJUSTMENT`                                              | `USER_AVAILABLE`, `USER_FROZEN`, `OwnerType.USER`, `PENALTY` (без `MERCHANT_*` и `TRADER_INSURANCE`)                                                                  |
| `finance.py`       | `merchant_payout_usdt = amount_usdt - platform_fee_usdt`; пересчет просрочки через `min(rate_locked, rate_actual)`                           | `service_fee_usdt`, `total_user_usdt = order_usdt + service_fee_usdt`, `trader_reward_usdt`, `platform_net_fee_usdt`; пересчет через `max(rate_locked, rate_actual)`  |
| `state_machine.py` | Отсутствует переход `CREATED -> CANCELED`                                                                                                    | Разрешен `CREATED -> CANCELED` (отмена пользователем до взятия трейдером)                                                                                             |
| `exceptions.py`    | `409 INSUFFICIENT_BALANCE`, `403 TWO_FACTOR_INVALID`, `403 WHITELIST_LOCKED`, `429 TOO_MANY_CANCELLATIONS`, `422 ORDER_AMOUNT_OUT_OF_LIMITS` | `422 INSUFFICIENT_FUNDS`, `401 UNAUTHORIZED`, `403 FORBIDDEN`, `409 CANCEL_LIMIT_EXCEEDED`, `422 AMOUNT_OUT_OF_LIMITS`, `404 DISPUTE_NOT_FOUND`, `409 TRADER_OFFLINE` |
| `security.py`      | Содержит legacy `compute_hmac_sha256` / `verify_hmac_signature` / `generate_api_key` / `generate_api_secret`                                 | В MVP используются JWT, Argon2, TOTP и Fernet; HMAC/API-ключи не расширять                                                                                            |

---

## 5. Команды проверки `_packages/domain`

```sh
uv run --no-sync --all-packages ruff check _packages/domain
uv run --no-sync --all-packages ty check
uv run --no-sync pytest _packages/domain

# После изменения p2p_domain обязательно прогоняй все тесты, т.к. _apps/api зависит от него:
uv run --no-sync --all-packages pytest
```
