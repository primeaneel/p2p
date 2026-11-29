# P2P QR Payment Platform — Data Model & Ledger (MVP)

Каноническая модель данных PostgreSQL, структура счетов Double-Entry Ledger, шаблоны проводок,
блокировки Redis, формулы расчетов/округления и параметры MVP по умолчанию.

**Связанные документы:**

- [AGENTS.md](../AGENTS.md) — карта репозитория, статус миграции кода, команды проверки и порядок
  работы агента;
- [STYLEGUIDE.md](./STYLEGUIDE.md) — критические инварианты (Zero-Tolerance Rules) и стандарты кода;
- [ARCHITECTURE.md](./ARCHITECTURE.md) — функциональная структура и жизненный цикл заявки;
- [STATE_MACHINE.md](./STATE_MACHINE.md) — переходы статусов и триггеры проводок;
- [API_CONTRACTS.md](./API_CONTRACTS.md) — контракты API и коды ошибок.

---

## 1. Денежные типы и точность

- **Криптовалютный контур (`USDT`):** строго `NUMERIC(18, 6)` / `DECIMAL(18, 6)`.
- **Фиатный контур (`RUB`):** строго `NUMERIC(18, 2)` / `DECIMAL(18, 2)`.
- **Курсы (`USDT/RUB`) и ставки/комиссии:** `NUMERIC(18, 6)` (ставки в долях, например `0.020000`
  для `2%`).
- **Временные метки:** `TIMESTAMPTZ` строго в UTC.
- **Запрет:** `FLOAT`, `DOUBLE PRECISION`, `REAL` и JS `number` не допускаются ни в БД, ни в коде.

---

## 2. Основные таблицы

### `users`

Единая таблица учетных записей с ролевой моделью (`user` | `trader` | `admin`):

- `id` (`UUID`, PK), `email` (`TEXT`, nullable, `UNIQUE`), `telegram_id` (`TEXT`, nullable,
  `UNIQUE`), `password_hash` (`TEXT`, Argon2), `role` (`TEXT`: `user` | `trader` | `admin`),
  `is_active` (`BOOLEAN`, default `true` — устанавливается в `false` при постоянной блокировке /
  `Resolved_Penalty`);
- Параметры трейдера: `is_online` (`BOOLEAN`, default `false`), `consecutive_misses` (`INT`, default
  `0`), `min_order_rub` (`NUMERIC(18, 2)`), `max_order_rub` (`NUMERIC(18, 2)`),
  `daily_bank_limit_rub` (`NUMERIC(18, 2)`, nullable), `daily_bank_used_rub` (`NUMERIC(18, 2)`,
  default `0.00`), `daily_bank_reset_at` (`TIMESTAMPTZ`), `telegram_chat_id` (`TEXT`, nullable);
- Безопасность вывода и пополнение: `totp_secret_encrypted` (`TEXT`, nullable — Fernet),
  `is_2fa_enabled` (`BOOLEAN`, default `false`), `deposit_trc20_address` (`TEXT`, nullable,
  `UNIQUE`), `withdrawal_whitelist_address` (`TEXT`, nullable), `whitelist_unlock_at`
  (`TIMESTAMPTZ`, nullable);
- `created_at` (`TIMESTAMPTZ`), `updated_at` (`TIMESTAMPTZ`).

### `accounts` (Счета леджера)

Каждая сторона и сегмент баланса представлены отдельным счетом в `USDT`:

- `id` (`UUID`, PK), `account_type` (`TEXT`), `owner_id` (`UUID`, nullable FK -> `users` для
  клиентских/трейдерских счетов; `NULL` для системных счетов), `owner_key` (`TEXT` — `str(owner_id)`
  либо `"platform"` / `"external"` для исключения дубликатов `NULL` в `UNIQUE`), `balance_usdt`
  (`NUMERIC(18, 6)`, default `0.000000`), `created_at`, `updated_at`.
- Типы счетов (`account_type`):
  - `user_available` (USDT) — свободный баланс пользователя для оплаты QR и вывода;
  - `user_frozen` (USDT) — средства пользователя, заблокированные в активных ордерах, диспутах или
    выводах;
  - `trader_available` (USDT) — свободный депозит и вознаграждение трейдера;
  - `trader_frozen` (USDT) — обеспечение трейдера под взятые ордера, споры и выводы;
  - `platform_fee` (USDT) — системный счет чистых доходов платформы (маржа со сделок, сетевые
    комиссии, штрафы);
  - `external_settlement` (USDT) — технический транзитный счет для внешних пополнений и выводов
    TRC-20.
- **Обязательные ограничения:**
  - `UNIQUE (account_type, owner_key)` (или `UNIQUE NULLS NOT DISTINCT (account_type, owner_id)` в
    PostgreSQL 15+);
  - `CHECK (account_type = 'external_settlement' OR balance_usdt >= 0)` — **важно:**
    `external_settlement` исключен из проверки `>= 0`, так как пополнения дебетуют его от `0` в
    отрицательную область (отражая суммарные внешние обязательства).
  - Изменение материализованной колонки `balance_usdt` **строго запрещено** без сбалансированных
    строк в `ledger_entries` в той же транзакции БД.

### `ledger_entries` (Append-Only Double-Entry Ledger)

- `id` (`UUID`, PK), `transaction_id` (`UUID` — объединяет дебет и кредит одной операции);
- `account_id` (`UUID`, FK -> `accounts`), `direction` (`DEBIT` | `CREDIT`), `amount_usdt`
  (`NUMERIC(18, 6)`, `CHECK (amount_usdt > 0)`);
- `reference_type` (`order` | `deposit` | `withdrawal` | `dispute` | `penalty`), `reference_id`
  (`UUID`);
- `idempotency_key` (`TEXT`, `UNIQUE` — уникальный ключ **конкретной строки проводки**, например
  `f"{operation_key}:{leg_index}"`, чтобы многострочная проводка не падала на `UNIQUE`);
- `created_at` (`TIMESTAMPTZ`).
- **Инвариант:** для каждого `transaction_id` выполняется $\sum \text{DEBIT} = \sum \text{CREDIT}$.
  Триггер БД и права приложения запрещают `UPDATE` и `DELETE` на `ledger_entries`. В этой модели
  счета являются credit-normal (`CREDIT` увеличивает `balance_usdt`, `DEBIT` уменьшает).

### `orders`

- `id` (`UUID`, PK), `user_id` (`UUID`, FK -> `users`), `trader_id` (`UUID`, nullable, FK ->
  `users`);
- `idempotency_key` (`TEXT` — ключ создания ордера от клиента из заголовка `Idempotency-Key`);
- `status` (`TEXT`, см. [STATE_MACHINE.md](./STATE_MACHINE.md));
- `amount_rub` (`NUMERIC(18, 2)`), `rate_locked` (`NUMERIC(18, 6)`);
- `order_usdt` (`NUMERIC(18, 6)`), `service_fee_usdt` (`NUMERIC(18, 6)`), `total_user_usdt`
  (`NUMERIC(18, 6)`), `trader_reward_usdt` (`NUMERIC(18, 6)`), `trader_collateral_usdt`
  (`NUMERIC(18, 6)`);
- `qr_payload_encrypted` (`TEXT`, Fernet), `qr_hash` (`CHAR(64)` — `SHA-256` от нормализованной
  строки QR), `qr_expires_at` (`TIMESTAMPTZ`, nullable — `NULL` для статических QR);
- `accepted_at` (`TIMESTAMPTZ`, nullable), `expires_at` (`TIMESTAMPTZ`), `receipt_buffer_until`
  (`TIMESTAMPTZ`, nullable), `on_hold_until` (`TIMESTAMPTZ`, nullable), `created_at`
  (`TIMESTAMPTZ`), `updated_at` (`TIMESTAMPTZ`);
- **Обязательные ограничения:** `UNIQUE (user_id, idempotency_key)` для идемпотентности создания и
  `UNIQUE (qr_hash)` для блокировки повторного использования QR (`409 QR_DUPLICATE`). Индекс
  `(status, expires_at)`.

### `trader_cancellations`, `receipts` и `disputes`

- `trader_cancellations`: `id` (`UUID`), `trader_id` (`UUID`, FK -> `users`), `order_id` (`UUID`, FK
  -> `orders`), `created_at` (`TIMESTAMPTZ`); индекс `(trader_id, created_at)` для подсчета лимита
  `< 3` отмен в час.
- `receipts`: `id` (`UUID`), `order_id` (`UUID`, FK -> `orders`, **не-`UNIQUE` индекс**, чтобы
  поддерживать повторные попытки загрузки из `on_hold` и историю проверок), `uploaded_by` (`UUID`,
  FK -> `users`), `mime_type` (`application/pdf`), `pdf_producer`, `pdf_creator`,
  `parsed_amount_rub` (`NUMERIC(18, 2)`, nullable), `parsed_paid_at` (`TIMESTAMPTZ`, nullable),
  `verification_status` (`verified` | `failed_auto`), `failure_reason` (`TEXT`, nullable),
  `storage_key` (`TEXT`), `created_at` (`TIMESTAMPTZ`).
- `disputes`: `id` (`UUID`), `order_id` (`UUID`, FK -> `orders`, `UNIQUE`), `opened_by_role`
  (`user` | `trader` | `system`), `opened_by_user_id` (`UUID`, nullable, FK -> `users` — `NULL`,
  если спор открыт системой по таймауту `on_hold`), `reason` (`TEXT`), `comment` (`TEXT`, nullable),
  `evidence_storage_key` (`TEXT`, nullable), `verdict` (`Resolved_Paid` | `Resolved_Failed` |
  `Resolved_Penalty`, nullable), `actual_rate` (`NUMERIC(18, 6)`, nullable), `penalty_usdt`
  (`NUMERIC(18, 6)`, nullable), `admin_comment` (`TEXT`, nullable), `resolved_by` (`UUID`, nullable,
  FK -> `users`), `resolved_at` (`TIMESTAMPTZ`, nullable), `created_at` (`TIMESTAMPTZ`).

### `withdrawals`, `audit_logs` и глобальные настройки

- `withdrawals`: `id` (`UUID`), `user_id` (`UUID`, FK -> `users`), `idempotency_key` (`TEXT`),
  `target_address` (`TEXT`), `amount_usdt` (`NUMERIC(18, 6)`), `network_fee_usdt`
  (`NUMERIC(18, 6)`), `tx_hash` (`TEXT`, nullable), `status` (`pending` | `completed` | `failed` |
  `canceled`), `failure_reason` (`TEXT`, nullable), `completed_at` (`TIMESTAMPTZ`, nullable),
  `created_at` (`TIMESTAMPTZ`), `updated_at` (`TIMESTAMPTZ`).
  - Ограничения: `UNIQUE (user_id, idempotency_key)`, `CHECK (amount_usdt > 0)`,
    `CHECK (amount_usdt > network_fee_usdt)`, `amount_usdt >= min_withdrawal_usdt`, подтверждение
    `X-2FA-Code`, активный whitelist (`now() >= whitelist_unlock_at`); для трейдеров — не более `1`
    вывода в `24` часа (считается по не-отмененным заявкам за последние `24` часа).
- `audit_logs` (Append-Only, триггер запрета `UPDATE`/`DELETE`): `id` (`UUID`), `actor_role`,
  `actor_id`, `action`, `trace_id`, `order_id` (nullable), `user_id` (nullable), `trader_id`
  (nullable), `payload_sanitized` (`JSONB` — без секретов и токенов), `created_at` (`TIMESTAMPTZ`).
- `platform_settings` (singleton/key-value таблица или настройки + Redis override, управляемые
  `admin`): `spread_platform`, `service_fee_rate`, `trader_reward_rate`, `min_order_rub`,
  `max_order_rub`, `min_withdrawal_usdt`, `network_fee_usdt`, `trader_min_available_usdt`.

---

## 3. Шаблоны проводок (Double-Entry Templates)

> [!NOTE]
> Нулевые строки (`amount_usdt == 0`) в `ledger_entries` не вставляются. Если для события
> присутствует проверка идемпотентности settlement, повторное проведение по уже закрытому ордеру
> блокируется.

1. **Создание заявки пользователем (User Escrow Lock — `created`):**
   - `DEBIT`: `user_available` (`total_user_usdt`)
   - `CREDIT`: `user_frozen` (`total_user_usdt`)
2. **Принятие заявки трейдером (Trader Collateral Lock — `processing`):**
   - `DEBIT`: `trader_available` (`trader_collateral_usdt`)
   - `CREDIT`: `trader_frozen` (`trader_collateral_usdt`)
3. **Отказ трейдера / Re-route (`processing -> created`):**
   - `DEBIT`: `trader_frozen` (`trader_collateral_usdt`)
   - `CREDIT`: `trader_available` (`trader_collateral_usdt`)
   - _(Средства пользователя `total_user_usdt` остаются в `user_frozen`.)_
4. **Отмена пользователем до взятия (`created -> canceled`) или истечение TTL
   (`created -> expired`):**
   - `DEBIT`: `user_frozen` (`total_user_usdt`)
   - `CREDIT`: `user_available` (`total_user_usdt`)
5. **Истечение TTL после взятия (`processing -> expired`):**
   - `DEBIT`: `trader_frozen` (`trader_collateral_usdt`) -> `CREDIT`: `trader_available`
     (`trader_collateral_usdt`);
   - `DEBIT`: `user_frozen` (`total_user_usdt`) -> `CREDIT`: `user_available` (`total_user_usdt`).
6. **Успешное закрытие ордера (Settlement — `paid`):**
   - Расчет за оплаченный QR:
     - `DEBIT`: `user_frozen` (`total_user_usdt`)
     - `CREDIT`: `trader_available` (`order_usdt + trader_reward_usdt`)
     - `CREDIT`: `platform_fee` (`platform_net_fee_usdt`, если `> 0`)
   - Возврат обеспечения трейдера:
     - `DEBIT`: `trader_frozen` (`trader_collateral_usdt`)
     - `CREDIT`: `trader_available` (`trader_collateral_usdt`)
7. **Апелляция из терминальных/закрытых статусов (`paid -> dispute` / `expired -> dispute`):**
   - Из `paid -> dispute`: повторный резерв обеспечения трейдера `DEBIT`: `trader_available` ->
     `CREDIT`: `trader_frozen` (`min(trader_available, order_usdt + trader_reward_usdt)`; при
     нехватке на `trader_available` фиксируется дефицит без ухода счета в минус).
   - Из `expired -> dispute`: повторный резерв `trader_collateral_usdt`
     (`trader_available -> trader_frozen`) и `total_user_usdt` (`user_available -> user_frozen`,
     либо резерв остатка с фиксацией дефицита для арбитра).
8. **Вердикт `Resolved_Failed` (`dispute -> canceled`):**
   - **Pre-settlement (`on_hold` / `expired`):**
     - `DEBIT`: `user_frozen` (`total_user_usdt`) -> `CREDIT`: `user_available` (`total_user_usdt`);
     - `DEBIT`: `trader_frozen` (`trader_collateral_usdt`) -> `CREDIT`: `trader_available`
       (`trader_collateral_usdt`).
   - **Post-settlement (`paid -> dispute`):**
     - `DEBIT`: `trader_frozen` / `trader_available` (`order_usdt + trader_reward_usdt`) + `DEBIT`:
       `platform_fee` (`platform_net_fee_usdt`, если `> 0`) -> `CREDIT`: `user_available`
       (`total_user_usdt`).
9. **Вердикт `Resolved_Penalty` (Фрод со стороны трейдера — `dispute -> canceled`):**
   - **Pre-settlement (`on_hold` / `expired`):**
     - Возврат пользователю: `DEBIT`: `user_frozen` (`total_user_usdt`) -> `CREDIT`:
       `user_available` (`total_user_usdt`);
     - Удержание штрафа `penalty_usdt` (`0 < penalty_usdt <= trader_collateral_usdt`):
       - `DEBIT`: `trader_frozen` (`trader_collateral_usdt`)
       - `CREDIT`: `platform_fee` (`penalty_usdt`)
       - `CREDIT`: `trader_available` (`trader_collateral_usdt - penalty_usdt`, если `> 0`).
   - **Post-settlement (`paid -> dispute`):**
     - Возврат `total_user_usdt` на `user_available` за счет списания
       `order_usdt + trader_reward_usdt` с повторно заблокированного `trader_frozen` /
       `trader_available` и `platform_net_fee_usdt` с `platform_fee`;
     - Списание штрафа `penalty_usdt` из оставшихся `trader_frozen` / `trader_available` на
       `platform_fee` (без ухода клиентских/трейдерских счетов в минус без явной записи долгового
       обязательства).
10. **Ввод и вывод средств (`Deposit` / `Withdrawal`):**
    - Пополнение TRC-20: `DEBIT`: `external_settlement` (`amount_usdt`) -> `CREDIT`:
      `<role>_available` (`amount_usdt`);
    - Резервирование вывода: `DEBIT`: `<role>_available` (`amount_usdt`) -> `CREDIT`:
      `<role>_frozen` (`amount_usdt`);
    - Подтверждение транзакции вывода: `DEBIT`: `<role>_frozen` (`amount_usdt`) -> `CREDIT`:
      `external_settlement` (`amount_usdt - network_fee_usdt`) + `CREDIT`: `platform_fee`
      (`network_fee_usdt`, если `> 0`);
    - Сбой/отмена вывода: `DEBIT`: `<role>_frozen` (`amount_usdt`) -> `CREDIT`: `<role>_available`
      (`amount_usdt`).

---

## 4. Блокировки и ключи Redis

- `order:lock:{order_id}` — распределенный лок (`SET NX PX`, освобождение строго через Lua
  compare-and-delete по токену) при взятии заявки, отмене, перебросе и срабатывании таймеров;
- `account:lock:{user_id}` — опциональная координация конкурентных операций по счетам участника в
  дополнение к `SELECT ... FOR UPDATE` в PostgreSQL;
- `rate:usdt_rub:latest` — кэш актуального биржевого курса `USDT/RUB`;
- `system:maintenance_mode` — глобальный флаг (`"1"` / `"0"`), блокирующий только `POST /v1/orders`
  (`503 MAINTENANCE_MODE`).

---

## 5. Формулы расчетов и правила округления

### Контекст округления

- Все расчеты выполняются в `decimal.Decimal` (сконструированном из `str`) с округлением
  `ROUND_HALF_UP`:
  - `USDT` и курсы/ставки квантуются до `0.000001` (`6` знаков после запятой);
  - `RUB` квантуется до `0.01` (`2` знака после запятой).

### Базовая фиксация курса и суммы

1. `rate_locked = quantize_6(rate_exchange + spread_platform)` (курс в `RUB` за `1 USDT`, строго
   `> 0`).
2. `order_usdt = quantize_6(amount_rub / rate_locked)`.
3. `trader_collateral_usdt = order_usdt`.
4. `service_fee_usdt = quantize_6(order_usdt * service_fee_rate)`.
5. `total_user_usdt = order_usdt + service_fee_usdt`.
6. `trader_reward_usdt = quantize_6(order_usdt * trader_reward_rate)` (инвариант:
   `0 <= trader_reward_rate <= service_fee_rate`).
7. `platform_net_fee_usdt = service_fee_usdt - trader_reward_usdt` (вычисляется вычитанием после
   квантования, чтобы сумма кредитов строго равнялась `total_user_usdt` без расхождения в `0.000001`
   USDT).

### Пересчет просроченного ордера при `Resolved_Paid` (Защита от проскальзывания)

Если трейдер оплатил QR после базового TTL (`expires_at`) и незакрытая заявка (из `on_hold` или
`expired`) закрывается арбитром со статусом `Resolved_Paid` (котировка `USDT/RUB` — количество `RUB`
за `1 USDT`):

1. Определяется **худший для трейдера
   курс**: $$\text{rate}_{\text{effective}} = \max(\text{rate}_{\text{locked}}, \text{rate}_{\text{actual}})$$
   _(чем выше курс `RUB` за `1 USDT`, тем меньше `USDT` трейдер получает за фиксированную сумму
   `amount_rub`; при падении курса ниже `rate_locked` пользователь не платит больше
   `total_user_usdt`, а трейдер все равно не выигрывает от просрочки)._
2. Пересчитанные суммы:
   - $\text{recalc\_order\_usdt} =
     \text{quantize\_6}\left(\frac{\text{amount\_rub}}{\text{rate}_{\text{effective}}}\right)$
   - $\text{recalc\_service\_fee} = \text{quantize\_6}(\text{recalc\_order\_usdt} \cdot
     \text{service\_fee\_rate})$
   - $\text{recalc\_reward} = \text{quantize\_6}(\text{recalc\_order\_usdt} \cdot
     \text{trader\_reward\_rate})$
   - $\text{recalc\_platform\_fee} = \text{recalc\_service\_fee} - \text{recalc\_reward}$
   - $\text{recalc\_total\_user} = \text{recalc\_order\_usdt} + \text{recalc\_service\_fee}$
3. Поскольку $\text{rate}_{\text{effective}} \ge \text{rate}_{\text{locked}}$ и квантование
   `ROUND_HALF_UP` монотонно, $\text{recalc\_total\_user} \le \text{total\_user\_usdt}$. Разница
   $\Delta = \text{total\_user\_usdt} - \text{recalc\_total\_user}$ возвращается пользователю из
   `user_frozen` на `user_available` в той же транзакции `ledger_entries`:
   - `DEBIT`: `user_frozen` (`total_user_usdt`)
   - `CREDIT`: `trader_available` (`recalc_order_usdt + recalc_reward`)
   - `CREDIT`: `platform_fee` (`recalc_platform_fee`, если `> 0`)
   - `CREDIT`: `user_available` (`Delta`, если `> 0`)
   - и разблокировка `trader_frozen -> trader_available` (`trader_collateral_usdt`).

---

## 6. Параметры MVP по умолчанию

| Параметр                           | Значение по умолчанию  | Допустимые границы / примечание          |
| ---------------------------------- | ---------------------- | ---------------------------------------- |
| `order_ttl_seconds`                | `600` сек (`10` мин)   | Базовый TTL ордера                       |
| `qr_min_remaining_ttl_seconds`     | `120` сек              | Создание `>= 120`, Re-route `> 120`      |
| `awaiting_receipt_buffer_seconds`  | `300` сек (`5` мин)    | Конфигурируемо: `180–300` сек            |
| `on_hold_timeout_seconds`          | `3600` сек (`60` мин)  | Конфигурируемо: `900–3600` сек           |
| `trader_max_cancels_per_hour`      | `3`                    | Скользящее окно `1` час                  |
| `trader_consecutive_misses_limit`  | `3`                    | Порог авто-офлайн: `2–3` таймаута подряд |
| `min_order_rub` / `max_order_rub`  | `1000.00` / `15000.00` | Строгий диапазон MVP                     |
| `trader_min_available_usdt`        | `15.000000`            | Минимум для выхода «На линии»            |
| `min_withdrawal_usdt`              | `50.000000`            | Порог вывода (`> network_fee_usdt`)      |
| `default_network_fee_usdt`         | `1.500000`             | Фиксированная комиссия TRC-20 вывода     |
| `whitelist_unlock_delay_hours`     | `24` ч                 | Задержка активации нового адреса вывода  |
| `trader_withdrawal_cooldown_hours` | `24` ч                 | Лимит: `1` вывод трейдером в `24` часа   |
