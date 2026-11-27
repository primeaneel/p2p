# P2P Processing Platform — Data Model & Ledger

Каноническая модель данных PostgreSQL, структура счетов Double-Entry Ledger, шаблоны проводок,
блокировки Redis и точные формулы расчетов/округления для `[MVP]`.

**Связанные документы:**

- [AGENTS.md](../AGENTS.md) — карта репозитория, команды проверки и порядок работы агента;
- [STYLEGUIDE.md](./STYLEGUIDE.md) — критические инварианты (Zero-Tolerance Rules) и стандарты кода;
- [ARCHITECTURE.md](./ARCHITECTURE.md) — функциональная структура и жизненный цикл заявки;
- [STATE_MACHINE.md](./STATE_MACHINE.md) — переходы статусов и триггеры проводок;
- [API_CONTRACTS.md](./API_CONTRACTS.md) — внешние контракты API.

---

## 1. Денежные типы и точность

- **Криптовалютный контур (`USDT`):** строго `NUMERIC(18, 6)` / `DECIMAL(18, 6)`.
- **Фиатный контур (`RUB`):** строго `NUMERIC(18, 2)` / `DECIMAL(18, 2)`.
- **Курсы (`USDT/RUB`) и ставки/комиссии:** `NUMERIC(18, 6)` (ставки/проценты в долях или
  `NUMERIC(10, 6)`).
- **Временные метки:** `TIMESTAMPTZ` в UTC.
- **Запрет:** `FLOAT`, `DOUBLE PRECISION`, `REAL` и JS `number` не допускаются ни в БД, ни в коде.

---

## 2. Основные таблицы (`[MVP]`)

### `merchants` и `traders`

- Учетные записи мерчантов и трейдеров, статус активности (`is_online`, статус верификации/бана),
  индивидуальная ставка комиссии мерчанта (`fee_rate`), спред трейдера (`spread_rate`), настройки
  `2FA` и whitelist-адреса вывода с временем задержки смены реквизитов (`whitelist_unlock_at`).

### `accounts` (Счета леджера)

- Каждая сторона и сегмент баланса представлены отдельным счетом:
  - `trader_available` (USDT)
  - `trader_frozen` (USDT)
  - `trader_insurance` (USDT)
  - `merchant_available` (USDT)
  - `platform_fee` (USDT)
  - `external_settlement` (технический транзитный счет для пополнений и выводов USDT)
- Для быстрого чтения допускаются материализованные колонки баланса (`available_usdt`,
  `frozen_usdt`, `insurance_deposit_usdt`), но их изменение **строго запрещено** без вставки
  сбалансированных строк в `ledger_entries` в той же транзакции БД.

### `ledger_entries` (Append-Only Double-Entry Ledger)

- `id` (`UUID` / `BIGINT`), `transaction_id` (`UUID` — связывает дебет и кредит одной операции);
- `account_id` (ссылка на счет), `direction` (`DEBIT` | `CREDIT`), `amount_usdt` (`NUMERIC(18, 6)`,
  `CHECK (amount_usdt > 0)`);
- `reference_type` (`order` | `withdrawal` | `deposit` | `dispute` | `adjustment`), `reference_id`;
- `idempotency_key` (`TEXT`, `UNIQUE` — защита от двойного проведения операции);
- `created_at` (`TIMESTAMPTZ`).
- **Инвариант:** для каждого `transaction_id` выполняется $\sum \text{DEBIT} = \sum \text{CREDIT}$.
  `UPDATE` и `DELETE` для `ledger_entries` запрещены на уровне приложения и прав БД.

### `orders`

- `id` (`UUID`), `merchant_id`, `merchant_order_id`, `trader_id` (nullable до принятия);
- `status` (см. [STATE_MACHINE.md](./STATE_MACHINE.md));
- `amount_rub` (`NUMERIC(18, 2)`), `rate_locked` (`NUMERIC(18, 6)`), `amount_usdt`
  (`NUMERIC(18, 6)`), `platform_fee_usdt` (`NUMERIC(18, 6)`), `trader_spread_usdt`
  (`NUMERIC(18, 6)`);
- `qr_hash` (`CHAR(64)` — `SHA-256` от нормализованной строки QR);
- `accepted_at` (`TIMESTAMPTZ`, nullable), `expires_at` (`TIMESTAMPTZ`), `receipt_buffer_until`
  (`TIMESTAMPTZ`, nullable);
- **Обязательные ограничения:** `UNIQUE (merchant_id, merchant_order_id)` для идемпотентности
  создания и `UNIQUE (qr_hash)` (или отдельная таблица `qr_registry` с `UNIQUE (qr_hash)`) для
  блокировки повторного использования QR (`409 Conflict`).

### `receipts` и `disputes`

- `receipts`: `order_id`, `mime_type` (`application/pdf`), `pdf_producer`, `pdf_creator`,
  `parsed_amount_rub` (`NUMERIC(18, 2)`), `parsed_paid_at` (`TIMESTAMPTZ`), `verification_status`,
  `storage_key`;
- `disputes`: `order_id`, `opened_by`, `verdict` (`Resolved_Paid` | `Resolved_Failed` |
  `Resolved_Penalty`), `actual_rate` (`NUMERIC(18, 6)`, nullable), `resolved_at`.

### `withdrawals`

- `id`, `owner_type` (`trader` | `merchant`), `owner_id`, `target_address`, `amount_usdt`
  (`NUMERIC(18, 6)`), `network_fee_usdt` (`NUMERIC(18, 6)`), `status`, `created_at`;
- Ограничения: `amount_usdt >= min_withdrawal_usdt`, `amount_usdt > network_fee_usdt`, подтверждение
  `2FA`, проверка `target_address` в активном whitelist (прошедшем 24-часовую задержку); для
  трейдеров на уровне `Starter` (`[MVP]`) — не более `1` вывода профита в `24` часа.

### `audit_logs` (Append-Only)

- `id`, `actor_type`, `actor_id`, `action`, `trace_id`, `order_id`, `merchant_id`, `trader_id`,
  `payload_sanitized` (`JSONB` — без секретов и приватных ключей), `created_at`.

---

## 3. Шаблоны проводок (Double-Entry Templates)

1. **Принятие заявки трейдером (Escrow Lock):**
   - `DEBIT`: `trader_available` (`amount_usdt`)
   - `CREDIT`: `trader_frozen` (`amount_usdt`)
2. **Отказ / истечение таймера с возвратом средств (Escrow Release):**
   - `DEBIT`: `trader_frozen` (`amount_usdt`)
   - `CREDIT`: `trader_available` (`amount_usdt`)
3. **Успешное закрытие ордера (Settlement — `paid`):**
   - `DEBIT`: `trader_frozen` (`amount_usdt`)
   - `CREDIT`: `merchant_available` (`merchant_payout_usdt`)
   - `CREDIT`: `platform_fee` (`platform_fee_usdt`)
   - (Отдельно или в той же группе) начисление спреда: `DEBIT`: `platform_fee` (или
     `spread_expense`) / `CREDIT`: `trader_available` (`trader_spread_usdt`) — при единой модели
     доходов/расходов сумма дебета и кредита в `transaction_id` всегда сходится к `0`.
4. **Вердикт `Resolved_Failed`:**
   - `DEBIT`: `trader_frozen` (`amount_usdt`)
   - `CREDIT`: `trader_available` (`amount_usdt`)
5. **Вердикт `Resolved_Penalty`:**
   - `DEBIT`: `trader_frozen` (`amount_usdt`) -> `CREDIT`: `merchant_available`
     (`merchant_payout_usdt`) + `CREDIT`: `platform_fee` (`platform_fee_usdt`) (без начисления
     спреда трейдеру);
   - Дополнительно: удержание штрафа `penalty_usdt` в строгом порядке: сначала из `trader_available`
     (в пределах доступного остатка `>= 0`), недостающую часть — из `trader_insurance` (`DEBIT`:
     `trader_available` / `trader_insurance` -> `CREDIT`: `platform_fee`). Остаток на счетах не
     должен становиться отрицательным без явной записи долгового обязательства.
6. **Заявка на вывод средств (`Withdrawal`):**
   - При создании заявки (резервирование): `DEBIT`: `<owner>_available` (`amount_usdt`) -> `CREDIT`:
     `<owner>_frozen` (`amount_usdt`);
   - При подтверждении блокчейн-транзакции: `DEBIT`: `<owner>_frozen` (`amount_usdt`) -> `CREDIT`:
     `external_settlement` (`amount_usdt - network_fee_usdt`) + `CREDIT`: `platform_fee`
     (`network_fee_usdt`);
   - При сбое/отмене вывода: `DEBIT`: `<owner>_frozen` (`amount_usdt`) -> `CREDIT`:
     `<owner>_available` (`amount_usdt`).

---

## 4. Блокировки и ключи Redis

- `order:lock:{order_id}` — распределенный лок (`SET NX PX`) при взятии заявки, отмене, перебросе и
  таймаутах;
- `trader:balance:lock:{trader_id}` — опциональная координация конкурентных операций по счетам
  трейдера в дополнение к `SELECT ... FOR UPDATE` в PostgreSQL;
- `system:maintenance_mode` — глобальный флаг (`"1"` / `"0"`), блокирующий только
  `POST /v1/orders/create` (`503 Service Unavailable`).

---

## 5. Формулы расчетов и правила округления

### Контекст округления

- Все расчеты выполняются в `decimal.Decimal` с округлением `ROUND_HALF_UP`:
  - `USDT` квантуется до `0.000001` (`6` знаков после запятой);
  - `RUB` квантуется до `0.01` (`2` знака после запятой).

### Базовая фиксация курса и суммы (`[MVP]`)

1. `rate_locked = quantize_6(rate_exchange + spread_platform)` (курс в `RUB` за `1 USDT`).
2. `amount_usdt = quantize_6(amount_rub / rate_locked)`.
3. `platform_fee_usdt = quantize_6(amount_usdt * merchant_fee_rate)`.
4. `merchant_payout_usdt = amount_usdt - platform_fee_usdt` (вычисляется вычитанием после
   квантования `platform_fee_usdt`, чтобы сумма зачислений строго равнялась `amount_usdt` без
   расхождения в 1 минимальную единицу).
5. `trader_spread_usdt = quantize_6(amount_usdt * trader_spread_rate)`.

### Пересчет просроченного ордера при `Resolved_Paid` (Защита от проскальзывания)

Если оплата подтверждена через арбитраж по просроченной заявке (котировка `USDT/RUB` — количество
`RUB` за `1 USDT`):

1. Определяется **худший для трейдера
   курс**: $$\text{rate}_{\text{effective}} = \min(\text{rate}_{\text{locked}}, \text{rate}_{\text{actual}})$$
   (чем ниже курс `USDT/RUB`, тем больше `USDT` требуется для покрытия фиксированной суммы
   `amount_rub`).
2. Пересчитанная сумма в
   `USDT`: $$\text{recalculated\_usdt} = \text{quantize\_6}\left(\frac{\text{amount\_rub}}{\text{rate}_{\text{effective}}}\right)$$
3. Поскольку $\text{recalculated\_usdt} \ge \text{amount\_usdt}$ (замороженного при взятии),
   списание и расчет выплаты мерчанту / комиссии выполняются на базе `recalculated_usdt`:
   - `amount_usdt` списывается из `trader_frozen`;
   - положительная дельта $\Delta = \text{recalculated\_usdt} - \text{amount\_usdt}$ дополнительно
     удерживается из `trader_available` (или `trader_insurance` при нехватке на `Available`) в той
     же группе проводок `ledger_entries`.
