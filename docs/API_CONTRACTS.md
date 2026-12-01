# P2P QR Payment Platform — API Contracts (MVP)

Контракты внутреннего REST API для пользователей (`user`), трейдеров (`trader`) и администраторов
(`admin`), правила аутентификации, идемпотентности и формат ошибок.

**Связанные документы:**

- [AGENTS.md](../AGENTS.md) — карта репозитория, статус миграции кода, команды проверки и порядок
  работы агента;
- [STYLEGUIDE.md](./STYLEGUIDE.md) — критические инварианты и стандарты разработки;
- [ARCHITECTURE.md](./ARCHITECTURE.md) — продуктовые сценарии и роли;
- [STATE_MACHINE.md](./STATE_MACHINE.md) — статусы ордера и допустимые переходы;
- [DATA_MODEL.md](./DATA_MODEL.md) — схема БД, счета и формулы расчетов.

---

## 1. Аутентификация и безопасность запросов

- Все защищенные эндпоинты требуют заголовок `Authorization: Bearer <access_token>` (JWT HS256).
- Доступ разграничивается по claim `role` в токене (`user`, `trader`, `admin`) и проверке
  `is_active == true`.
- Мутирующие запросы создания заявок (`POST /v1/orders`) и вывода средств
  (`POST /v1/wallet/withdraw`) обязаны содержать заголовок `Idempotency-Key: <UUIDv4>` (при
  отсутствии/пустом значении -> `400 INVALID_PAYLOAD`).
- Запросы на вывод средств (`POST /v1/wallet/withdraw`) и установку/смену whitelist-адреса
  (`POST /v1/wallet/whitelist`) дополнительно требуют заголовок `X-2FA-Code: <6-digit TOTP>`.
- JWT-токены, пароли, TOTP-секреты и коды `X-2FA-Code` никогда не попадают в логи и `audit_logs`.

### Эндпоинты аутентификации (`/v1/auth`)

- `POST /v1/auth/register` — регистрация учетной записи (`telegram_id`, `password`,
  `role: "user" | "trader"` — создание `admin` через публичную регистрацию запрещено ->
  `403 FORBIDDEN`).
- `POST /v1/auth/login` — вход по `telegram_id` или `username` + `password` (включая вход
  администратора); возвращает `access_token`, `refresh_token`, `token_type: "bearer"`, `expires_in`.
- `POST /v1/auth/telegram/oauth` — авторизация и авторегистрация через Telegram Login Widget
  (OAuth); валидация HMAC-SHA256 подписи по спецификации Telegram с ключом `SHA-256(bot_token)`.
- `GET /v1/auth/telegram/callback` — OAuth-редирект с query-параметрами Telegram Login Widget (`id`,
  `auth_date`, `hash` и др.).
- `POST /v1/auth/refresh` — обмен валидного refresh-токена на новую пару токенов.
- `POST /v1/auth/2fa/verify` — валидация 6-значного TOTP-кода текущего пользователя.

### Аутентификация администратора (`role = admin`)

- Статичный `admin_api_key` полностью удален из конфигурации платформы.
- Учетные данные администратора (`username = "admin"`, сгенерированный стойкий пароль и стартовый
  JWT-токен) генерируются динамически при запуске приложения (`lifespan`) и выводятся в логи
  сервиса.
- Все маршруты администрирования (`/v1/admin/*`) требуют заголовок
  `Authorization: Bearer <admin_access_token>`. Попытка доступа с правами обычной роли возвращает
  `403 FORBIDDEN`.

---

## 2. Формат денежных значений и ошибок

- Все денежные суммы, балансы, курсы и комиссии в JSON передаются **строкой** (`"5000.00"`,
  `"54.054054"`, `"92.500000"`). Передача float/int/bool-литералов запрещена и отклоняется с
  `400 INVALID_PAYLOAD`.
- Единый формат ошибки:

```json
{
  "error": {
    "code": "QR_DUPLICATE",
    "message": "QR code has already been submitted",
    "trace_id": "7f3c9b1e-..."
  }
}
```

### Таблица стандартных HTTP-статусов и кодов ошибок

| HTTP | `error.code`                  | Условие                                                                                                                               |
| ---- | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| 400  | `INVALID_PAYLOAD`             | Некорректный JSON, float вместо строки, нарушение валидации полей, отсутствует `Idempotency-Key`                                      |
| 401  | `UNAUTHORIZED`                | Отсутствует, истек или неверен JWT-токен / неверный `X-2FA-Code`                                                                      |
| 403  | `FORBIDDEN`                   | Недостаточно прав роли, аккаунт заблокирован (`is_active = false`), не включен `2FA` или не настроен/не разблокирован whitelist (24ч) |
| 404  | `ORDER_NOT_FOUND`             | Ордер не найден или не принадлежит текущему пользователю/трейдеру                                                                     |
| 404  | `DISPUTE_NOT_FOUND`           | Спор не найден                                                                                                                        |
| 409  | `QR_DUPLICATE`                | Совпадение `SHA-256` хэша нормализованного QR с существующим в базе                                                                   |
| 409  | `IDEMPOTENCY_CONFLICT`        | Тот же `Idempotency-Key` (или повторное открытие спора) передан с другими параметрами                                                 |
| 409  | `ORDER_ALREADY_TAKEN`         | Заявка из «Стакана» уже принята другим трейдером                                                                                      |
| 409  | `INVALID_ORDER_STATE`         | Недопустимая операция для текущего статуса (см. [STATE_MACHINE.md](./STATE_MACHINE.md))                                               |
| 409  | `CANCEL_LIMIT_EXCEEDED`       | Превышен лимит добровольных отмен трейдером (`>= 3` отмен за последний час)                                                           |
| 409  | `TRADER_OFFLINE`              | Трейдер не в статусе «На линии» (`is_online = false`)                                                                                 |
| 422  | `INSUFFICIENT_FUNDS`          | Недостаточно средств на балансе `Available` в `USDT` (создание ордера, принятие, смена, вывод)                                        |
| 422  | `AMOUNT_OUT_OF_LIMITS`        | Сумма `amount_rub` вне лимитов (`1000.00–15000.00`), `min_order_rub > max_order_rub` или превышен дневной лимит карты трейдера        |
| 422  | `WITHDRAWAL_POLICY_VIOLATION` | Сумма `< min_withdrawal_usdt`, `<= network_fee_usdt`, невалидный адрес TRC-20 или превышен лимит `1` вывод/24ч у трейдера             |
| 422  | `QR_INVALID_FORMAT`           | QR не соответствует `https://qr.nspk.ru/` или ГОСТ Р 56042-2014                                                                       |
| 422  | `QR_AMOUNT_MISMATCH`          | Сумма в payload QR не совпадает с `amount_rub`                                                                                        |
| 422  | `QR_TTL_TOO_LOW`              | Остаточный срок жизни динамического QR `< 120` секунд                                                                                 |
| 422  | `INVALID_RECEIPT_FORMAT`      | Загружен пустой файл или MIME-тип, отличный от `application/pdf`                                                                      |
| 503  | `MAINTENANCE_MODE`            | Активен флаг `system:maintenance_mode == "1"` в Redis (только для `POST /v1/orders`)                                                  |

---

## 3. Эндпоинты Пользователя (`role = user`)

### `POST /v1/orders/quote`

Возвращает предварительный расчет оплаты QR-кода в `USDT` без создания заявки и блокировки средств.
Выполняет валидацию лимитов `amount_rub`, формата QR, суммы в QR и остаточного TTL (`>= 120` сек).

**Запрос:**

```json
{
  "amount_rub": "5000.00",
  "qr_payload": "https://qr.nspk.ru/AD1000..."
}
```

**Ответ `200 OK`:**

```json
{
  "amount_rub": "5000.00",
  "rate_preview": "92.500000",
  "order_usdt": "54.054054",
  "service_fee_usdt": "1.081081",
  "total_user_usdt": "55.135135"
}
```

### `POST /v1/orders`

Создает заявку на оплату QR-кода, фиксирует курс на `600` сек (`10` минут), атомарно переводит
`total_user_usdt` из `user_available` в `user_frozen` и публикует ордер в «Стакан». Требует
заголовок `Idempotency-Key`.

**Проверка режима обслуживания:** при `system:maintenance_mode == "1"` в Redis возвращает `503`
(`MAINTENANCE_MODE`).

**Запрос:**

```json
{
  "amount_rub": "5000.00",
  "qr_payload": "https://qr.nspk.ru/AD1000..."
}
```

**Ответ `201 Created` (новый ордер) или `200 OK` (идемпотентный повтор `(user_id, idempotency_key)`
с теми же `amount_rub` и нормализованным QR; при расхождении параметров —
`409 IDEMPOTENCY_CONFLICT`):**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "created",
  "amount_rub": "5000.00",
  "rate_locked": "92.500000",
  "order_usdt": "54.054054",
  "service_fee_usdt": "1.081081",
  "total_user_usdt": "55.135135",
  "expires_at": "2026-11-28T00:10:00Z"
}
```

### `GET /v1/orders` и `GET /v1/orders/{order_id}`

- `GET /v1/orders` — список ордеров текущего пользователя (история операций с пагинацией и фильтром
  `status`).
- `GET /v1/orders/{order_id}` — актуальный статус и финансовые параметры ордера текущего
  пользователя. Поле `receipt_url` равно `null` до перехода в `paid`; после верификации чека
  содержит временную подписанную S3-ссылку (формируется по `storage_key` из `receipts`).

**Ответ `GET /v1/orders/{order_id}` (`200 OK`):**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "paid",
  "amount_rub": "5000.00",
  "rate_locked": "92.500000",
  "order_usdt": "54.054054",
  "service_fee_usdt": "1.081081",
  "total_user_usdt": "55.135135",
  "receipt_url": "https://...",
  "expires_at": "2026-11-28T00:10:00Z",
  "updated_at": "2026-11-28T00:04:12Z"
}
```

### `POST /v1/orders/{order_id}/cancel`

Отменяет заявку пользователя, если её еще не взял трейдер (`status == "created"`,
`trader_id IS NULL`). Возвращает `total_user_usdt` из `user_frozen` в `user_available`. Если ордер
уже взят или в ином статусе — `409 INVALID_ORDER_STATE`.

**Ответ `200 OK`:**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "canceled",
  "updated_at": "2026-11-28T00:02:10Z"
}
```

### `POST /v1/orders/{order_id}/dispute`

Открывает спор со стороны пользователя (допустимо из статусов `on_hold` и `paid`). Поддерживает
прикрепление комментария и ключа вложения `evidence_storage_key` (скриншот/видео из магазина или
терминала). При открытии из `paid` выполняет повторный резерв обеспечения трейдера.

**Запрос:**

```json
{
  "reason": "Payment not received by merchant terminal",
  "comment": "Cashier confirmed transaction did not arrive",
  "evidence_storage_key": "disputes/9d8a2c44-.../terminal.jpg"
}
```

**Ответ `201 Created` (или `200 OK` при идемпотентном повторе с тем же телом; с другим —
`409 IDEMPOTENCY_CONFLICT`):**

```json
{
  "dispute_id": "4e12a9b0-...",
  "order_id": "9d8a2c44-...",
  "status": "dispute",
  "reason": "Payment not received by merchant terminal",
  "created_at": "2026-11-28T00:12:00Z"
}
```

---

## 4. Эндпоинты Трейдера (`role = trader`)

### `POST /v1/trader/shift`

Переключает статус смены (`is_online: true | false`) и обновляет фильтр диапазона сумм
(`min_order_rub`, `max_order_rub`) и дневной лимит карты/ЛК (`daily_bank_limit_rub`). Переход в
`true` запрещен (`422 INSUFFICIENT_FUNDS`), если `trader_available < trader_min_available_usdt`.

**Запрос:**

```json
{
  "is_online": true,
  "min_order_rub": "1000.00",
  "max_order_rub": "15000.00",
  "daily_bank_limit_rub": "150000.00"
}
```

**Ответ `200 OK`:**

```json
{
  "is_online": true,
  "min_order_rub": "1000.00",
  "max_order_rub": "15000.00",
  "daily_bank_limit_rub": "150000.00",
  "daily_bank_used_rub": "0.00",
  "available_usdt": "500.000000",
  "frozen_usdt": "0.000000"
}
```

### `GET /v1/trader/orderbook`

Возвращает список активных заявок в общем «Стакане» (`status = "created"`, `expires_at > now`),
подходящих под лимит сумм, остаток `daily_bank_limit_rub` и доступный баланс `trader_available`.
**Безопасность:** поле `qr_payload` в «Стакане» не раскрывается до `accept`.

**Ответ `200 OK`:**

```json
[
  {
    "order_id": "9d8a2c44-...",
    "amount_rub": "5000.00",
    "rate_locked": "92.500000",
    "order_usdt": "54.054054",
    "expected_reward_usdt": "0.540541",
    "expires_at": "2026-11-28T00:10:00Z"
  }
]
```

### `POST /v1/trader/orders/{order_id}/accept`

Атомарно закрепляет ордер за трейдером (`created -> processing`) под Redis Lock
`order:lock:{order_id}` и `SELECT ... FOR UPDATE`, блокирует `trader_collateral_usdt`
(`trader_available -> trader_frozen`) и резервирует `daily_bank_used_rub`. При конкурентном захвате
другим трейдером возвращает `409 ORDER_ALREADY_TAKEN`, при нехватке баланса —
`422 INSUFFICIENT_FUNDS`, если трейдер офлайн — `409 TRADER_OFFLINE`.

**Ответ `200 OK`:**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "processing",
  "amount_rub": "5000.00",
  "qr_payload": "https://qr.nspk.ru/AD1000...",
  "collateral_usdt": "54.054054",
  "expected_payout_usdt": "54.594595",
  "expected_reward_usdt": "0.540541",
  "expires_at": "2026-11-28T00:10:00Z"
}
```

### `GET /v1/trader/orders/{order_id}/qr`

Возвращает `qr_payload`, Deep Link и PNG-изображение QR (либо query `?format=png` с `image/png`) для
взятого ордера (`order.trader_id == current_user.id`).

### `POST /v1/trader/orders/{order_id}/confirm-payment`

Обрабатывает нажатие **«Я оплатил (Ожидаю чек)»**, переводит ордер из `processing` в
`awaiting_receipt`, блокирует re-route/отмену и устанавливает `receipt_buffer_until` (`+300` сек по
умолчанию).

**Ответ `200 OK`:**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "awaiting_receipt",
  "receipt_buffer_until": "2026-11-28T00:13:00Z"
}
```

### `POST /v1/trader/orders/{order_id}/receipt`

Принимает банковский чек (`multipart/form-data`, поле `file`, строго `application/pdf`). Выполняет
авто-верификацию PDF (метаданные `Producer`/`Creator`, сумма, время `> accepted_at`):

- при прохождении переводит ордер в `paid` с проведением Settlement (`200 OK`);
- при провале авто-проверки переводит ордер в `on_hold` (`200 OK`, **без** ошибки 4xx и без
  авто-отмены);
- только пустой файл или MIME-тип != `application/pdf` возвращает `422 INVALID_RECEIPT_FORMAT`.

**Ответ `200 OK`:**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "paid",
  "receipt_id": "2c7f1d90-...",
  "verification_status": "verified",
  "failure_reason": null
}
```

### `POST /v1/trader/orders/{order_id}/cancel`

Отказ трейдера от заявки в статусе `processing` (проверяет лимит `< 3` отмен в час; при нарушении —
`409 CANCEL_LIMIT_EXCEEDED`): переводит ордер обратно в `created` (если эффективный остаточный TTL
`> 120` сек) либо в `expired` (`<= 120` сек), возвращая `trader_frozen -> trader_available`.

**Ответ `200 OK`:**

```json
{
  "order_id": "9d8a2c44-...",
  "status": "created",
  "updated_at": "2026-11-28T00:05:12Z"
}
```

### `POST /v1/trader/orders/{order_id}/dispute`

Открывает спор со стороны трейдера по ордеру в статусе `expired` (только при
`order.trader_id == current_user.id`) в формате `multipart/form-data` (`file`: обязательный чек
`application/pdf`, `reason`: строка, `comment`: опционально), если оплата прошла с опозданием после
истечения таймера.

**Ответ `201 Created`:**

```json
{
  "dispute_id": "7b19e3c1-...",
  "order_id": "9d8a2c44-...",
  "status": "dispute",
  "reason": "Delayed SBP settlement confirmed by bank receipt",
  "created_at": "2026-11-28T00:14:00Z"
}
```

---

## 5. Кошелек и Администрирование

### Кошелек (`role = user | trader`)

- `GET /v1/wallet/balances` — возвращает `available_usdt`, `frozen_usdt`, `deposit_trc20_address`,
  `is_2fa_enabled`, `withdrawal_whitelist_address`, `whitelist_unlock_at`:

```json
{
  "available_usdt": "150.000000",
  "frozen_usdt": "55.135135",
  "deposit_trc20_address": "T...",
  "is_2fa_enabled": true,
  "withdrawal_whitelist_address": "T...",
  "whitelist_unlock_at": "2026-11-29T00:00:00Z"
}
```

- `POST /v1/wallet/2fa/setup` и `POST /v1/wallet/2fa/enable` — генерация TOTP-секрета +
  `provisioning_uri` и активация `is_2fa_enabled = true` по подтвержденному 6-значному коду.
- `POST /v1/wallet/whitelist` — устанавливает/меняет `withdrawal_whitelist_address` (требует
  `X-2FA-Code`, валидирует Base58Check TRC-20 адрес, включает `24`-часовую задержку
  `whitelist_unlock_at`). Запрос: `{"address": "T..."}` -> `200 OK`
  `{"withdrawal_whitelist_address": "T...", "whitelist_unlock_at": "..."}`.
- `POST /v1/wallet/withdraw` — создает заявку на вывод `USDT` (требует `Idempotency-Key` и
  `X-2FA-Code`; проверяет `amount_usdt >= min_withdrawal_usdt`, `amount_usdt > network_fee_usdt`,
  валидный TRC-20 адрес, активный whitelist `now() >= whitelist_unlock_at` и для `trader` — лимит
  `1` вывод в `24` часа). Атомарно переводит `amount_usdt` из `<role>_available` в `<role>_frozen`.

**Запрос `POST /v1/wallet/withdraw`:**

```json
{
  "target_address": "T...",
  "amount_usdt": "100.000000"
}
```

**Ответ `201 Created` (или `200 OK` при идемпотентном повторе):**

```json
{
  "withdrawal_id": "8a41c2d9-...",
  "status": "pending",
  "target_address": "T...",
  "amount_usdt": "100.000000",
  "network_fee_usdt": "1.500000",
  "created_at": "2026-11-28T00:20:00Z"
}
```

### Администрирование (`role = admin`)

- `GET /v1/admin/disputes` и `GET /v1/admin/disputes/{dispute_id}` — очередь споров и split-screen
  представление (данные ордера, расшифрованный QR, чеки с метаданными и presigned URL, вложения,
  таймлайн `audit_logs`).
- `POST /v1/admin/disputes/{dispute_id}/resolve` — выносит вердикт (`Resolved_Paid`,
  `Resolved_Failed`, `Resolved_Penalty`) с обязательным непустым `comment` для `audit_logs`,
  `actual_rate` (обязателен для пересчета просрочки в `Resolved_Paid`, когда ордер не был рассчитан
  до `expires_at`) и `penalty_usdt` (для `Resolved_Penalty`).

**Запрос `POST /v1/admin/disputes/{dispute_id}/resolve`:**

```json
{
  "verdict": "Resolved_Paid",
  "actual_rate": "95.000000",
  "penalty_usdt": null,
  "comment": "Confirmed late SBP receipt against bank reference"
}
```

**Ответ `200 OK`:**

```json
{
  "dispute_id": "4e12a9b0-...",
  "order_id": "9d8a2c44-...",
  "order_status": "paid",
  "verdict": "Resolved_Paid",
  "resolved_at": "2026-11-28T00:35:00Z"
}
```

- `POST /v1/admin/maintenance` — переключает `system:maintenance_mode` в Redis (`{"enabled": true}`
  -> `200 OK` `{"maintenance_mode": true}`).
- `PATCH /v1/admin/settings` — обновление глобальных параметров MVP (`spread_platform`,
  `service_fee_rate`, `trader_reward_rate`, `min_order_rub`, `max_order_rub`) с проверкой
  `trader_reward_rate <= service_fee_rate` и записью в `audit_logs`.
- `GET /v1/admin/reports/pnl` — базовый отчет по обороту и прибыли платформы (`platform_fee`).
