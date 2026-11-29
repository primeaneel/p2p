# P2P QR Payment Platform — Order State Machine (MVP)

Спецификация конечного автомата ордера, допустимых переходов, таймеров, блокировок и финансовых
эффектов для AI-агентов.

**Связанные документы:**

- [AGENTS.md](../AGENTS.md) — карта репозитория, статус миграции кода, команды проверки и порядок
  работы агента;
- [STYLEGUIDE.md](./STYLEGUIDE.md) — критические инварианты (Zero-Tolerance Rules) и стандарты кода;
- [ARCHITECTURE.md](./ARCHITECTURE.md) — продуктовые сценарии и роли;
- [DATA_MODEL.md](./DATA_MODEL.md) — проводки в `ledger_entries`, блокировки и дефолты параметров;
- [API_CONTRACTS.md](./API_CONTRACTS.md) — эндпоинты и коды ошибок.

---

## 1. Статусы ордера

| Статус             | Категория      | Назначение                                                                                                                            |
| ------------------ | -------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `created`          | Активный       | Ордер создан пользователем, QR провалидирован, `total_user_usdt` в `user_frozen`, заявка в общем «Стакане»                            |
| `processing`       | Активный       | Ордер принят трейдером, обеспечение `trader_collateral_usdt` переведено из `trader_available` в `trader_frozen`                       |
| `awaiting_receipt` | Активный       | Трейдер нажал «Я оплатил (Ожидаю чек)», базовый таймер `expires_at` / переброс / отмена заблокированы на буфер `receipt_buffer_until` |
| `on_hold`          | Промежуточный  | Провал авто-проверки PDF-чека или истек буфер ожидания чека (окно проверки `on_hold_until` без авто-отмены)                           |
| `paid`             | Терминальный\* | Чек верифицирован или оплата подтверждена арбитром (`Resolved_Paid`); расчеты завершены, чек доступен пользователю                    |
| `expired`          | Терминальный\* | Истек TTL ордера и остаточный TTL не позволяет вернуть заявку в «Стакан»; заморозки возвращены                                        |
| `canceled`         | Терминальный   | Отменен пользователем до взятия или закрыт арбитром (`Resolved_Failed` / `Resolved_Penalty`)                                          |
| `dispute`          | Арбитражный    | Открыт спор пользователем, трейдером (по просрочке из `expired`) или системой по таймауту `on_hold`                                   |

_\* Из `paid` возможен переход в `dispute` по апелляции пользователя; из `expired` (только при
`trader_id IS NOT NULL`, сохраненном после `processing -> expired`) возможен переход в `dispute` по
апелляции трейдера с приложением PDF-чека._

---

## 2. Матрица допустимых переходов

Все переходы выполняются внутри транзакции БД с блокировкой строки ордера (`SELECT ... FOR UPDATE`),
блокировкой счетов в порядке `account.id ASC` и распределенным локом в Redis
(`order:lock:{order_id}`, `SET NX PX`) для конкурентных операций.

| Из статуса         | В статус           | Актор / Триггер                                                                          | Предусловие                                                                                                                                           | Эффект в `ledger_entries`, БД и системе                                                                                                                                                                                                                                                                                       |
| ------------------ | ------------------ | ---------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| —                  | `created`          | Пользователь (`POST /v1/orders`)                                                         | Валидный QR, нет дубля `qr_hash`, maintenance выкл., `user_available >= total_user_usdt`, лимит `RUB`                                                 | `user_available -> user_frozen` (`total_user_usdt`), фиксация `rate_locked`, `expires_at = now + 600s`, публикация в «Стакан»                                                                                                                                                                                                 |
| `created`          | `canceled`         | Пользователь (`POST /v1/orders/{order_id}/cancel`)                                       | `trader_id IS NULL`                                                                                                                                   | Возврат `user_frozen -> user_available` (`total_user_usdt`), закрытие ордера                                                                                                                                                                                                                                                  |
| `created`          | `expired`          | Система (Celery Beat)                                                                    | `now >= expires_at` или `qr_expires_at <= now`, `trader_id IS NULL`                                                                                   | Возврат `user_frozen -> user_available` (`total_user_usdt`), закрытие ордера                                                                                                                                                                                                                                                  |
| `created`          | `processing`       | Трейдер (`POST /v1/trader/orders/{order_id}/accept`)                                     | Трейдер активен и «На линии», `now < expires_at`, `trader_available >= trader_collateral_usdt`, хватает `daily_bank_limit_rub`                        | `trader_available -> trader_frozen` (`trader_collateral_usdt`), `daily_bank_used_rub += amount_rub`, запись `trader_id` и `accepted_at = now`                                                                                                                                                                                 |
| `processing`       | `created`          | Трейдер (`POST /v1/trader/orders/{order_id}/cancel`)                                     | `trader_id == current_user.id`, эффективный остаточный TTL `> 120` сек, `< 3` отмен за последний час                                                  | Возврат `trader_frozen -> trader_available`, уменьшение `daily_bank_used_rub`, сброс `trader_id = NULL` и `accepted_at = NULL`, запись отмены (Re-route)                                                                                                                                                                      |
| `processing`       | `created`          | Система (Celery Beat)                                                                    | `now >= expires_at` (или `qr_expires_at <= now` не применимо — см. ниже), эффективный остаточный TTL `> 120` сек                                      | Возврат `trader_frozen -> trader_available`, уменьшение `daily_bank_used_rub`, сброс `trader_id = NULL` и `accepted_at = NULL`, `consecutive_misses += 1` (авто-офлайн при `>= 3`)                                                                                                                                            |
| `processing`       | `expired`          | Трейдер (`cancel`) или Система (таймаут)                                                 | Эффективный остаточный TTL `<= 120` сек (при таймауте — истек `expires_at` или `qr_expires_at`)                                                       | Возврат `trader_frozen -> trader_available` и `user_frozen -> user_available`, уменьшение `daily_bank_used_rub`; **`trader_id` и `accepted_at` сохраняются** для апелляции; при таймауте `consecutive_misses += 1`                                                                                                            |
| `processing`       | `awaiting_receipt` | Трейдер (`POST .../confirm-payment`)                                                     | `trader_id == current_user.id`, `now < expires_at`                                                                                                    | Блокировка re-route/отмены и базового таймаута `expires_at`; `receipt_buffer_until = now + 300s` (дефолт), `consecutive_misses = 0`                                                                                                                                                                                           |
| `processing`       | `paid`             | Трейдер (`POST .../receipt`)                                                             | `trader_id == current_user.id`, авто-проверка PDF пройдена (`application/pdf`, whitelist, `amount`, `paid_at > accepted_at`)                          | Settlement: списание `user_frozen`, выплата + спред трейдеру, возврат `trader_frozen`, чистая маржа в `platform_fee`, `consecutive_misses = 0`, сохранение чека                                                                                                                                                               |
| `processing`       | `on_hold`          | Трейдер (`POST .../receipt`)                                                             | Провал авто-проверки PDF                                                                                                                              | **Без отмены**; удержание `user_frozen` и `trader_frozen`, `on_hold_until = now + 3600s` (дефолт), ответ HTTP `200 OK`                                                                                                                                                                                                        |
| `awaiting_receipt` | `paid`             | Трейдер (`POST .../receipt`)                                                             | `trader_id == current_user.id`, авто-проверка PDF пройдена (допускается в пределах `receipt_buffer_until`, даже если базовый `expires_at` уже прошел) | Settlement: списание `user_frozen`, выплата + спред трейдеру, возврат `trader_frozen`, `platform_fee`, `consecutive_misses = 0`                                                                                                                                                                                               |
| `awaiting_receipt` | `on_hold`          | Трейдер (невалидный PDF) или Система (`now >= receipt_buffer_until`)                     | Провал авто-проверки PDF или истек буфер ожидания чека                                                                                                | **Без авто-отмены**; удержание `user_frozen` и `trader_frozen`, `on_hold_until = now + 3600s`                                                                                                                                                                                                                                 |
| `on_hold`          | `paid`             | Арбитр / повторная верификация                                                           | Подтверждена оплата QR (для повторной загрузки или ручного подтверждения)                                                                             | Settlement (при просрочке `paid_at > expires_at` или `now > expires_at` вне буфера — пересчет по [DATA_MODEL.md](./DATA_MODEL.md#5-формулы-расчетов-и-правила-округления))                                                                                                                                                    |
| `on_hold`          | `dispute`          | Система (`now >= on_hold_until`) или Пользователь (`POST /v1/orders/{order_id}/dispute`) | Платеж не подтвержден в окне `on_hold`                                                                                                                | Создание записи `disputes`, удержание `user_frozen` и `trader_frozen`, передача в арбитраж                                                                                                                                                                                                                                    |
| `paid`             | `dispute`          | Пользователь (`POST /v1/orders/{order_id}/dispute`)                                      | Ордер принадлежит пользователю; апелляция на непоступившую оплату / поддельный чек                                                                    | Повторный резерв обеспечения трейдера `trader_available -> trader_frozen` (до `order_usdt + trader_reward_usdt`, блокировка вывода; если средств не хватает — резерв доступного остатка с фиксацией дефицита без ухода в минус), создание `disputes`                                                                          |
| `expired`          | `dispute`          | Трейдер (`POST /v1/trader/orders/{order_id}/dispute`)                                    | `trader_id == current_user.id`, приложен PDF-чек (`application/pdf`)                                                                                  | Повторный резерв `trader_collateral_usdt` (`trader_available -> trader_frozen`) и `total_user_usdt` (`user_available -> user_frozen`, либо фиксация дефицита, если пользователь уже вывел баланс), создание `disputes`                                                                                                        |
| `dispute`          | `paid`             | Арбитр (`Resolved_Paid`)                                                                 | Оплата QR подтверждена; если ордер просрочен — передан `actual_rate`                                                                                  | **Pre-settlement (`on_hold`/`expired`):** пересчет по `max(rate_locked, rate_actual)` при просрочке, settlement, возврат `Delta` пользователю, разблокировка `trader_frozen`. **Post-settlement (`paid`):** без повторного settlement; разблокировка повторно зарезервированного `trader_frozen -> trader_available`          |
| `dispute`          | `canceled`         | Арбитр (`Resolved_Failed`)                                                               | Оплата не прошла / технический сбой                                                                                                                   | **Pre-settlement:** возврат `user_frozen -> user_available` и `trader_frozen -> trader_available`, откат `daily_bank_used_rub`. **Post-settlement (`paid`):** возврат `total_user_usdt` пользователю за счет списания `order_usdt + trader_reward_usdt` с трейдера и `platform_net_fee_usdt` с `platform_fee`                 |
| `dispute`          | `canceled`         | Арбитр (`Resolved_Penalty`)                                                              | Доказан фрод со стороны трейдера                                                                                                                      | Возврат `total_user_usdt` пользователю (из `user_frozen` при pre-settlement или реверсом выплаты + `platform_fee` при post-settlement), удержание штрафа `penalty_usdt` в `platform_fee` (остаток `trader_frozen` возвращается в `trader_available`), блокировка аккаунта трейдера (`is_active = false`, `is_online = false`) |

_Примечание по эффективному остаточному TTL:_
`effective_remaining_seconds = min((expires_at - now), (qr_expires_at - now))` если
`qr_expires_at IS NOT NULL`, иначе `(expires_at - now)`. На переброс `processing -> created` (в т.ч.
по таймауту взятия, если внутренний таймаут обработки меньше `expires_at`) ордер возвращается только
при `effective_remaining_seconds > 120`.

---

## 3. Вердикты арбитража и финансовые правила

- **`Resolved_Paid`:** подтверждение оплаты QR; итоговый статус — `paid`.
  - Если спор открыт до расчета (из `on_hold` или `expired`) и оплата/подтверждение вышло за базовый
    TTL (`expires_at`), расчет выполняется по худшему для трейдера курсу
    `max(rate_locked, rate_actual)` (`RUB` за `1 USDT`), а курсовая разница `Delta` возвращается
    пользователю (см. [DATA_MODEL.md](./DATA_MODEL.md)).
  - Если спор открыт после `paid` (апелляция пользователя отклонена), повторный settlement в
    `ledger_entries` **запрещен** — выполняется только снятие повторного резерва с `trader_frozen`
    на `trader_available`.
- **`Resolved_Failed`:** закрытие ордера со статусом `canceled` с полным возвратом средств обеим
  сторонам без начисления вознаграждения и без бана трейдера.
- **`Resolved_Penalty`:** закрытие ордера со статусом `canceled`, полный возврат `total_user_usdt`
  пользователю, удержание штрафа `penalty_usdt` (`0 < penalty_usdt <= trader_collateral_usdt` из
  `trader_frozen` в `platform_fee`) и постоянная блокировка аккаунта трейдера (`is_active = false`,
  `is_online = false`).

---

## 4. Таймеры и анти-саботаж (MVP Defaults)

Каноническая таблица имен параметров и значений по умолчанию приведена в
[DATA_MODEL.md](./DATA_MODEL.md#6-параметры-mvp-по-умолчанию).

- **Базовый TTL заявки:** `600` секунд (`10` минут) с момента создания (`created`).
- **Буфер ожидания чека (`awaiting_receipt`):** `300` секунд (`5` минут по умолчанию; допустимый
  конфигурируемый диапазон `180–300` секунд) после нажатия «Я оплатил (Ожидаю чек)».
- **Окно Re-route:** возврат в «Стакан» допускается только при эффективном остаточном TTL `> 120`
  секунд.
- **Окно `on_hold`:** `3600` секунд (`60` минут по умолчанию; допустимый конфигурируемый диапазон
  `900–3600` секунд) без автоматической отмены.
- **Лимит отмен трейдером:** не более `3` добровольных отмен за скользящий `1` час (при попытке
  `4`-й отмены — `409 CANCEL_LIMIT_EXCEEDED`).
- **Авто-офлайн за пропуски и баланс:** `consecutive_misses` увеличивается на `+1` при системном
  таймауте в статусе `processing` (но **не** при добровольной отмене) и сбрасывается в `0` при
  `confirm-payment`, `paid` или выходе «На линии». При достижении `3` пропусков подряд (порог `2–3`)
  или падении `trader_available < trader_min_available_usdt` трейдер автоматически переводится в
  «Офлайн» (`is_online = false`).

---

## 5. Запрещенные переходы

- Запрещен переход `created -> paid` напрямую (минуя взятие трейдером и двусторонний эскроу);
- Запрещена отмена пользователем после принятия ордера трейдером (`processing` / `awaiting_receipt`
  / `on_hold` -> `canceled` от имени `user`);
- Запрещена автоматическая отмена (`on_hold -> canceled` или `on_hold -> expired`) при провале
  авто-проверки PDF или истечении буфера ожидания чека;
- Запрещено изменение `accounts.balance_usdt` без сбалансированной записи в `ledger_entries`;
- Запрещен повторный settlement (двойное списание/начисление) по ордеру, уже закрытому через `paid`;
- Запрещен повторный re-route или одновременный захват при гонке таймера и действий трейдера
  (гарантируется `SELECT ... FOR UPDATE` + Redis Lock `order:lock:{order_id}`).
