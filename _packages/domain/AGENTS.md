# `_packages/domain` — Pure Domain Core Agent Guide (`p2p_domain`)

Инструкция для AI-агентов по разработке чистого доменного ядра (`package = "p2p-domain"`,
`Python >= 3.15`). Пакет **не имеет сетевого, файлового и БД I/O** и используется как единый
источник бизнес-логики для `_apps/api` и `_packages/rates`.

**Контекст:**

- Корневые правила: [../../AGENTS.md](../../AGENTS.md);
- Автоматизация разработки агентом:
  [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Карта модулей (`src/p2p_domain/`)

- `__init__.py` — публичный экспорт пакета (`__all__`);
- `enums.py` — канонические `StrEnum`: `AccountType`, `OwnerType`, `UserRole`, `LedgerDirection`,
  `LedgerReferenceType`, `OrderStatus` (`created`, `processing`, `awaiting_receipt`, `on_hold`,
  `paid`, `expired`, `canceled`, `dispute`), `ReceiptVerificationStatus`, `DisputeVerdict`
  (`Resolved_Paid`, `Resolved_Failed`, `Resolved_Penalty`), `WithdrawalStatus`;
- `exceptions.py` — доменные исключения на базе `ApiError(status_code, code, message)`:
  `InvalidPayloadError`, `UnauthorizedError`, `ForbiddenError`, `ResourceNotFoundError` /
  `NotFoundError`, `OrderNotFoundError`, `QrDuplicateError`, `IdempotencyConflictError`,
  `InvalidOrderStateError`, `InsufficientBalanceError`, `QrInvalidFormatError`,
  `QrAmountMismatchError`, `QrTtlTooLowError`, `MaintenanceModeError`, `FeeStationError` и др.;
- `finance.py` — точная `Decimal`-математика (`USDT_QUANT = Decimal("0.000001")`,
  `RUB_QUANT = Decimal("0.01")`, `ROUND_HALF_UP`), `quantize_usdt()`, `quantize_rub()`,
  `OrderFinancials`, `RecalculatedSettlement`, `calculate_order_amounts()`, расчёты пересчёта при
  просрочке и комиссиях;
- `state_machine.py` — `ALLOWED_TRANSITIONS` и `assert_transition_allowed(current, target)` для
  конечного автомата ордера;
- `qr.py` — парсер и валидатор QR-платежей НСПК СБП (`https://qr.nspk.ru/...`) и ГОСТ Р 56042-2014
  (`ST00011|` / `ST00012|`), `ParsedQr`, `parse_and_validate_qr()`, `decode_qr_image_bytes()`,
  `generate_qr_png_bytes()`;
- `pdf_receipt.py` — автоверификация PDF-чеков через `pypdf`: `WHITELISTED_GENERATORS`,
  `BLACKLISTED_EDITORS`, `ReceiptVerificationResult`, `compute_receipt_content_hash()`,
  `verify_pdf_receipt()`;
- `security.py` — криптография и аутентификация: Argon2-хэши паролей (`pwdlib`), JWT (`pyjwt`), TOTP
  RFC 6238 (`pyotp`), симметричное шифрование (`cryptography`), HMAC-SHA256 подписи, валидация
  Telegram WebApp `initData` и Telegram Login Widget OAuth;
- `blockchain.py` — Tron / USDT TRC-20 примитивы (`tronpy`): BIP-39 / BIP-44 деривация адресов и
  ключей (`m/44'/195'/...`), валидация адресов (`is_valid_trc20_address`, `normalize_tron_address`),
  разбор событий перевода `parse_trc20_transfer_event()`, оценка Energy (`32_000` / `65_000`) и
  расчёт экономии Fee Station (`calculate_energy_savings()`);
- `crypto_pay.py` — доменные модели и проверка подписи Telegram Crypto Pay (`@send` / `@CryptoBot`):
  `CryptoPayInvoice`, `CryptoPayTransfer`, `compute_crypto_pay_signature()`,
  `verify_crypto_pay_signature()`.

---

## 2. Критические правила для `p2p_domain`

1. **Строгий Zero-I/O:** в `_packages/domain` запрещены импорты `sqlalchemy`, `redis`, `httpx`,
   `boto3`, `celery`, `fastapi`, сетевые вызовы, обращение к переменным окружения и файловой
   системе. Все внешние данные передаются аргументами функций (bytes, `str`, `Decimal`, `datetime`).
2. **Финансовая точность:**
   - Никакого `float` в денежных расчётах — только `Decimal` из `str`/`Decimal`;
   - Все суммы в `USDT` и курсы округляются до 6 знаков (`quantize_usdt`), в `RUB` — до 2 знаков
     (`quantize_rub`) через `ROUND_HALF_UP`.
3. **FSM и исключения:** новые статусы, переходы и ошибки добавляются сначала в `enums.py`,
   `state_machine.py` и `exceptions.py`, и только затем используются в `_apps/api`.
4. **Контракт времени:** функции, зависящие от текущего времени (проверка TTL QR, Telegram
   `auth_date`, `verify_pdf_receipt`), должны принимать `now: datetime | None = None` (UTC) для
   детерминированного тестирования.
5. **Публичный экспорт:** при добавлении символов в модули обновляй `src/p2p_domain/__init__.py`
   (`__all__`) при необходимости их использования за пределами домена.

---

## 3. Команды проверки `_packages/domain`

```sh
# Линтинг, форматирование, типы и модульные тесты (из корня репозитория)
uv run --no-sync --all-packages ruff check _packages/domain
uv run --no-sync --all-packages ruff format --check _packages/domain
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _packages/domain/tests
```
