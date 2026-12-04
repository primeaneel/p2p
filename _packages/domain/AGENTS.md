# `_packages/domain` — Pure Domain Core Agent Guide (`p2p_domain`)

Guide for AI agents developing the pure domain core (`package = "p2p-domain"`, `Python >= 3.15`).
This package has **no network, file, or database I/O** and serves as the single source of business
logic for `_apps/api` and `_packages/rates`.

**Context:**

- Root rules: [../../AGENTS.md](../../AGENTS.md);
- Agent development automation: [../../docs/AGENT_AUTOMATION.md](../../docs/AGENT_AUTOMATION.md).

---

## 1. Module Map (`src/p2p_domain/`)

- `__init__.py` — public package exports (`__all__`);
- `enums.py` — canonical `StrEnum`s: `AccountType`, `OwnerType`, `UserRole`, `LedgerDirection`,
  `LedgerReferenceType`, `OrderStatus` (`created`, `processing`, `awaiting_receipt`, `on_hold`,
  `paid`, `expired`, `canceled`, `dispute`), `ReceiptVerificationStatus`, `DisputeVerdict`
  (`Resolved_Paid`, `Resolved_Failed`, `Resolved_Penalty`), `WithdrawalStatus`;
- `exceptions.py` — domain exceptions based on `ApiError(status_code, code, message)`:
  `InvalidPayloadError`, `UnauthorizedError`, `ForbiddenError`, `ResourceNotFoundError` /
  `NotFoundError`, `OrderNotFoundError`, `QrDuplicateError`, `IdempotencyConflictError`,
  `InvalidOrderStateError`, `InsufficientBalanceError`, `QrInvalidFormatError`,
  `QrAmountMismatchError`, `QrTtlTooLowError`, `MaintenanceModeError`, `FeeStationError`, etc.;
- `finance.py` — exact `Decimal` math (`USDT_QUANT = Decimal("0.000001")`,
  `RUB_QUANT = Decimal("0.01")`, `ROUND_HALF_UP`), `quantize_usdt()`, `quantize_rub()`,
  `OrderFinancials`, `RecalculatedSettlement`, `calculate_order_amounts()`, recalculation helpers
  for expiration and fees;
- `state_machine.py` — `ALLOWED_TRANSITIONS` and `assert_transition_allowed(current, target)` for
  the order finite-state machine;
- `qr.py` — parser and validator for NSPK SBP QR codes (`https://qr.nspk.ru/...`) and GOST R
  56042-2014 (`ST00011|` / `ST00012|`), `ParsedQr`, `parse_and_validate_qr()`,
  `decode_qr_image_bytes()`, `generate_qr_png_bytes()`;
- `pdf_receipt.py` — automated PDF receipt verification via `pypdf`: `WHITELISTED_GENERATORS`,
  `BLACKLISTED_EDITORS`, `ReceiptVerificationResult`, `compute_receipt_content_hash()`,
  `verify_pdf_receipt()`;
- `security.py` — cryptography and authentication: Argon2 password hashing (`pwdlib`), JWT
  (`pyjwt`), TOTP RFC 6238 (`pyotp`), symmetric encryption (`cryptography`), HMAC-SHA256 signatures,
  Telegram WebApp `initData` and Telegram Login Widget OAuth validation;
- `blockchain.py` — Tron / USDT TRC-20 primitives (`tronpy`): BIP-39 / BIP-44 address and key
  derivation (`m/44'/195'/...`), address validation (`is_valid_trc20_address`,
  `normalize_tron_address`), transfer event parsing `parse_trc20_transfer_event()`, Energy
  estimation (`32_000` / `65_000`), and Fee Station savings calculation
  (`calculate_energy_savings()`);
- `crypto_pay.py` — domain models and signature verification for Telegram Crypto Pay (`@send` /
  `@CryptoBot`): `CryptoPayInvoice`, `CryptoPayTransfer`, `compute_crypto_pay_signature()`,
  `verify_crypto_pay_signature()`.

---

## 2. Critical Rules for `p2p_domain`

1. **Strict Zero-I/O:** imports of `sqlalchemy`, `redis`, `httpx`, `boto3`, `celery`, or `fastapi`,
   as well as network calls, environment variable access, and filesystem access are **forbidden** in
   `_packages/domain`. Pass all external inputs as function arguments (`bytes`, `str`, `Decimal`,
   `datetime`).
2. **Financial precision:**
   - Never use `float` in monetary calculations — only `Decimal` from `str`/`Decimal`;
   - All `USDT` amounts and rates are rounded to 6 decimal places (`quantize_usdt`), and `RUB`
     amounts to 2 decimal places (`quantize_rub`), using `ROUND_HALF_UP`.
3. **FSM & exceptions:** add new statuses, transitions, and exceptions to `enums.py`,
   `state_machine.py`, and `exceptions.py` first before referencing them in `_apps/api`.
4. **Time contract:** functions that depend on the current time (QR TTL checks, Telegram
   `auth_date`, `verify_pdf_receipt`) must accept `now: datetime | None = None` (UTC) for
   deterministic testing.
5. **Public exports:** when adding symbols to modules, update `src/p2p_domain/__init__.py`
   (`__all__`) if they are needed outside the domain package.

---

## 3. Verification Commands for `_packages/domain`

```sh
# Linting, formatting, typecheck, and unit tests (from repo root)
uv run --no-sync --all-packages ruff check _packages/domain
uv run --no-sync --all-packages ruff format --check _packages/domain
uv run --no-sync --all-packages ty check
uv run --no-sync --all-packages pytest _packages/domain/tests
```
