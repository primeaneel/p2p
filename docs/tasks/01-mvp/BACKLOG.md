# Backlog MVP: Платформа P2P-процессинга по QR-кодам

Документ представляет собой операционный бэклог задач базового релиза (`[MVP]`) платформы
P2P-процессинга по QR-кодам (СБП / НСПК). Бэклог фиксирует статус реализации каждого компонента,
приоритет, критерии приемки (DoD) и связь с тестами.

**Связанные документы:**

- [AGENTS.md](../../../AGENTS.md) — корневая инструкция для агентов и команды проверки;
- [docs/STYLEGUIDE.md](../../STYLEGUIDE.md) — Zero-Tolerance правила (запрет `FLOAT`, Double-Entry);
- [docs/ARCHITECTURE.md](../../ARCHITECTURE.md) — системная архитектура и границы MVP;
- [docs/STATE_MACHINE.md](../../STATE_MACHINE.md) — статусы ордера и допустимые переходы;
- [docs/DATA_MODEL.md](../../DATA_MODEL.md) — структура базы данных и шаблоны проводок;
- [docs/API_CONTRACTS.md](../../API_CONTRACTS.md) — контракты Merchant API и webhooks;
- [docs/tasks/README.md](../README.md) — общий реестр инженерных задач;
- [docs/tasks/01-mvp/README.md](./README.md) — паспортизация задачи Task 01.

---

## 1. Сводка прогресса реализации ([MVP])

| Метрика                    | Значение                      | Примечание                                              |
| :------------------------- | :---------------------------- | :------------------------------------------------------ |
| **Текущий статус релиза**  | `Ready for Review / Verified` | Все ключевые сценарии MVP реализованы и покрыты тестами |
| **Всего задач в MVP**      | 62                            | Полный скоуп 10 эпиков                                  |
| **Выполнено (Done)**       | 62 (100%)                     | Все модульные и интеграционные тесты проходят           |
| **В работе (In Progress)** | 0                             | —                                                       |
| **Бэклог V2/V3 (Future)**  | 14                            | Зафиксировано для следующих итераций                    |
| **Тестовое покрытие**      | 97 тестов (100% pass)         | Unit, API, Service, Tasks, State Machine, Security      |

```text
[MVP Completion] [████████████████████████████████████████] 100% (62/62)
```

---

## 2. Матрица эпиков MVP

| Эпик ID     | Название эпика                        | Скоуп / Модули                                              | Задач | Статус |
| :---------- | :------------------------------------ | :---------------------------------------------------------- | :---- | :----- |
| **EPIC-01** | Финансовое ядро и Double-Entry Ledger | `_packages/domain`, `services/ledger.py`, `finance_ops.py`  | 6     | `DONE` |
| **EPIC-02** | QR-валидатор, парсер и курсовой шлюз  | `_packages/domain`, `services/rate_provider.py`             | 5     | `DONE` |
| **EPIC-03** | Merchant Gateway API                  | `api/v1/orders.py`, `services/orders.py`                    | 7     | `DONE` |
| **EPIC-04** | Merchant Portal (ЛК Мерчанта)         | `api/v1/merchant_portal.py`, `services/merchant_portal.py`  | 5     | `DONE` |
| **EPIC-05** | Trader Workspace (ЛК Трейдера)        | `api/v1/trader.py`, `services/trader.py`                    | 11    | `DONE` |
| **EPIC-06** | Admin & Dispute Center (Арбитраж)     | `api/v1/admin.py`, `services/admin.py`                      | 10    | `DONE` |
| **EPIC-07** | Фоновые задачи и Celery Worker/Beat   | `tasks/` (timers, maintenance, webhooks, notifications)     | 10    | `DONE` |
| **EPIC-08** | S3 Хранилище и валидация PDF-чеков    | `services/storage.py`, `_packages/domain/receipt_validator` | 4     | `DONE` |
| **EPIC-09** | Observability, логгер и безопасность  | `_packages/observability`, `core/security.py`               | 5     | `DONE` |
| **EPIC-10** | Тестовая инфраструктура и CI/CD       | `tests/`, `Makefile`, `.github/workflows/ci.yml`            | 4     | `DONE` |

---

## 3. Детализированный бэклог задач по эпикам

### EPIC-01: Финансовое ядро и Double-Entry Ledger

> **Цель:** Обеспечение бескомпромиссной финансовой целостности без плавающей точки, атомарный
> эскроу и защита от двойного списания.

- [x] **LEDGER-01 (P0): Запрет `FLOAT` и финансовые типы**
  - **Описание:** Использование строго `Decimal` / `NUMERIC(18, 6)` (USDT, курсы) и `NUMERIC(18, 2)`
    (RUB) с математическим округлением `ROUND_HALF_UP`.
  - **DoD:** Никаких `float` в схеме БД и коде сервисов; проверка линтером и тестами.
  - **Тест:** `test_finance_and_state_machine.py`

- [x] **LEDGER-02 (P0): Неизменяемый журнал проводок `ledger_entries`**
  - **Описание:** Append-only таблица леджера. Сумма дебетов строго равна сумме кредитов в рамках
    каждого `transaction_id`.
  - **DoD:** Попытка модификации/удаления блокируется архитектурно; дебет равен кредиту.
  - **Тест:** `test_finance_and_state_machine.py::test_double_entry_balance`

- [x] **LEDGER-03 (P0): Атомарный эскроу `Available -> Frozen`**
  - **Описание:** Заморозка USDT трейдера при взятии заявки с `SELECT ... FOR UPDATE` и локом в
    Redis.
  - **DoD:** Невозможно уйти в отрицательный баланс; конкурентные запросы сериализуются.
  - **Тест:** `test_trader_workspace.py::test_accept_order_insufficient_balance`

- [x] **LEDGER-04 (P0): Финализация сделки и начисление профита**
  - **Описание:** Списание `Frozen USDT` трейдера в пользу мерчанта (`Merchant Available`) за
    вычетом комиссии платформы (`Platform Fee`) и начисление спреда трейдеру (`Trader Available`).
  - **DoD:** Балансы всех 4 счетов корректно сходятся с точностью до 6 знаков.
  - **Тест:** `test_orders_and_qr.py::test_order_settlement_ledger_balances`

- [x] **LEDGER-05 (P0): Защита от проскальзывания курса (Slippage Protection)**
  - **Описание:** Пересчет просроченного ордера при `Resolved_Paid` по худшему курсу
    $\min(rate_{locked}, rate_{actual})$.
  - **DoD:** Дополнительные риски курса берет на себя трейдер, нарушивший регламент.
  - **Тест:** `test_disputes_and_admin.py::test_resolve_dispute_paid_with_slippage`

- [x] **LEDGER-06 (P1): Вывод средств с эскроу и сетевой комиссией**
  - **Описание:** Заморозка суммы вывода + сетевой комиссии при создании заявки; окончательное
    списание при ончейн-подтверждении или возврат при сбое.
  - **DoD:** Поддержка 2FA TOTP, белого списка адресов с задержкой 24 часа.
  - **Тест:** `test_merchant_portal.py::test_merchant_withdrawal_flow`

---

### EPIC-02: QR-валидатор, парсер и курсовой шлюз

> **Цель:** Безопасное распознавание QR СБП/НСПК, фильтрация коллизий и поставка курсов.

- [x] **QR-01 (P0): Декодирование и валидация URL НСПК СБП**
  - **Описание:** Парсинг схем `https://qr.nspk.ru/...` с извлечением параметров суммы и валюты.
  - **DoD:** Некорректный синтаксис отсекается с кодом ошибки `422 QR_INVALID_FORMAT`.
  - **Тест:** `test_qr_and_pdf.py::test_nspk_qr_parsing`

- [x] **QR-02 (P0): Поддержка ГОСТ Р 56042-2014 (ST00012)**
  - **Описание:** Парсинг статических/динамических QR по стандарту ГОСТ с валидацией реквизитов.
  - **DoD:** Поддержка кириллических тегов, банковских реквизитов и сумм в копейках.
  - **Тест:** `test_qr_and_pdf.py::test_gost_qr_parsing`

- [x] **QR-03 (P0): Контроль остаточного срока жизни динамического QR**
  - **Описание:** Проверка остаточного TTL QR (`>= 120` сек) при приеме ордера и ремаршрутизации.
  - **DoD:** Отказ в создании с `422 QR_TTL_TOO_LOW` при остатке менее 2 минут.
  - **Тест:** `test_orders_and_qr.py::test_order_creation_ttl_too_low`

- [x] **QR-04 (P0): Дедупликация QR по SHA-256**
  - **Описание:** Расчет хеша полезной нагрузки QR и проверка уникальности активных заявок.
  - **DoD:** Запрет повторного создания одинакового QR с ошибкой `409 QR_DUPLICATE`.
  - **Тест:** `test_orders_and_qr.py::test_order_creation_duplicate_qr_conflict`

- [x] **QR-05 (P1): Rate Provider с кэшированием в Redis**
  - **Описание:** Поставщик курсов USDT/RUB с кэшированием в ключе `rate:usdt_rub:latest`, fallback
    при сбоях и принудительным обновлением.
  - **DoD:** Время ответа курса < 5мс из кэша; при отказе mock-сервера используется кэшированный
    курс.
  - **Тест:** `test_rate_provider.py::test_rate_provider_redis_cache`

---

### EPIC-03: Merchant Gateway API

> **Цель:** Высоконагруженный защищенный шлюз приема платежей мерчантов.

- [x] **MERCHANT-API-01 (P0): HMAC-SHA256 аутентификация по сырому телу**
  - **Описание:** Проверка заголовков `X-Api-Key` и `X-Signature` по `raw request body` до парсинга
    JSON с `hmac.compare_digest`.
  - **DoD:** 401 при несовпадении подписи или отсутствии ключа.
  - **Тест:** `test_api_contracts.py::test_merchant_hmac_authentication`

- [x] **MERCHANT-API-02 (P0): Эндпоинт `POST /v1/orders/create`**
  - **Описание:** Создание ордера с фиксацией курса на 10 минут (`rate_locked`).
  - **DoD:** Возврат `201 Created` с деталями ордера и таймером `expires_at`.
  - **Тест:** `test_orders_and_qr.py::test_create_order_success`

- [x] **MERCHANT-API-03 (P0): Идемпотентность создания ордеров**
  - **Описание:** Составной ключ идемпотентности `(merchant_id, merchant_order_id)`.
  - **DoD:** Повторный запрос с теми же параметрами возвращает `200 OK` и тот же `order_id`; при
    изменении параметров — `409 IDEMPOTENCY_CONFLICT`.
  - **Тест:** `test_api_contracts.py::test_order_creation_idempotency`

- [x] **MERCHANT-API-04 (P0): Эндпоинт `GET /v1/orders/{id}`**
  - **Описание:** Получение актуального статуса заявки с presigned-ссылкой на PDF-чек при статусе
    `paid`.
  - **DoD:** Изоляция доступа: мерчант видит только свои заявки (`404` для чужих).
  - **Тест:** `test_orders_and_qr.py::test_get_order_details`

- [x] **MERCHANT-API-05 (P1): Открытие спора мерчантом `POST /v1/orders/{id}/dispute`**
  - **Описание:** Инициация апелляции при неполучении средств клиентом с push-оповещением
    назначенного трейдера в Telegram.
  - **DoD:** Перевод ордера в статус `dispute`, создание записи спора, аудит-лога и Telegram-алерта.
  - **Тест:** `test_disputes_and_admin.py::test_merchant_open_dispute`,
    `test_merchant_open_dispute_endpoint_notifies_trader`

- [x] **MERCHANT-API-06 (P1): Чат спора `GET/POST /v1/orders/{id}/dispute/messages`**
  - **Описание:** Обмен сообщениями и доказательствами между мерчантом и арбитром.
  - **DoD:** Сохранение истории сообщений и ссылок на вложения.
  - **Тест:** `test_disputes_and_admin.py::test_dispute_messages_flow`

- [x] **MERCHANT-API-07 (P1): Глобальный рубильник `503 MAINTENANCE_MODE`**
  - **Описание:** Блокировка создания новых ордеров при активном флаге в Redis.
  - **DoD:** Возврат `503 Service Unavailable` без остановки завершения текущих сделок.
  - **Тест:** `test_api_contracts.py::test_maintenance_mode_rejection`

---

### EPIC-04: Merchant Portal (Личный кабинет мерчанта)

> **Цель:** Финансовое управление, аналитика и выводы средств для мерчантов.

- [x] **MERCHANT-PORTAL-01 (P1): Профиль и раздельные балансы**
  - **Описание:** Эндпоинты `GET /v1/merchant/profile` и `GET /v1/merchant/balances` с отображением
    `Available` и `Frozen`.
  - **DoD:** Полная согласованность с записями леджера.
  - **Тест:** `test_merchant_portal.py::test_merchant_profile_and_balances`

- [x] **MERCHANT-PORTAL-02 (P1): Реестр ордеров и просмотр заявки с чеком**
  - **Описание:** `GET /v1/merchant/orders` с фильтрами и `GET /v1/merchant/orders/{order_id}` с
    presigned-ссылкой на PDF-чек.
  - **DoD:** Быстрая выгрузка реестра сделок и получение деталей отдельного заказа в кабинете.
  - **Тест:** `test_merchant_portal.py::test_merchant_orders_registry`,
    `test_merchant_portal_get_order_by_id`

- [x] **MERCHANT-PORTAL-03 (P1): Счетчики аналитики и конверсии**
  - **Описание:** `GET /v1/merchant/analytics` (суточный/месячный объем в RUB/USDT, % успешных).
  - **DoD:** Точные финансовые агрегаты без плавающей точки.
  - **Тест:** `test_merchant_portal.py::test_merchant_analytics`

- [x] **MERCHANT-PORTAL-04 (P0): Вывод USDT с 2FA TOTP и белым списком**
  - **Описание:** `POST /v1/merchant/withdrawals` (мин. 50 USDT, сетевая комиссия, проверка TOTP).
  - **DoD:** Отказ при невалидном TOTP или незарегистрированном адресе вывода.
  - **Тест:** `test_merchant_portal.py::test_merchant_withdrawal_flow`

- [x] **MERCHANT-PORTAL-05 (P0): Настройка белого адреса с задержкой 24 часа**
  - **Описание:** `POST /v1/merchant/whitelist` с обязательной валидацией 2FA.
  - **DoD:** Вывод на новый адрес заблокирован до истечения 24-часового окна безопасности.
  - **Тест:** `test_merchant_portal.py::test_whitelist_delay_lock`

---

### EPIC-05: Trader Workspace (Рабочее место трейдера)

> **Цель:** Оперативный интерфейс трейдера для исполнения QR-заявок с защитой от саботажа.

- [x] **TRADER-01 (P0): Профиль трейдера и балансы**
  - **Описание:** `GET /v1/trader/me` с сегментами `Available`, `Frozen`, `Insurance Deposit`.
  - **DoD:** Возврат статуса смены, тира (Starter) и привязанного Telegram.
  - **Тест:** `test_trader_workspace.py::test_trader_profile`

- [x] **TRADER-02 (P0): Управление сменой (На линии / Офлайн)**
  - **Описание:** `POST /v1/trader/shift` для выхода на линию и завершения смены.
  - **DoD:** Запрет выхода на линию при балансе ниже 15 USDT или отсутствии активного банка.
  - **Тест:** `test_trader_workspace.py::test_trader_shift_requires_active_bank_and_min_balance`

- [x] **TRADER-03 (P0): Банковские профили и учет суточных лимитов**
  - **Описание:** `POST /v1/trader/bank-accounts` (уровень Starter: 1 активный профиль).
  - **DoD:** Автоматический трекинг оборота в RUB; блокировка при превышении суточного лимита;
    восстановление лимита при `Resolved_Failed`.
  - **Тест:** `test_trader_workspace.py::test_bank_limits_enforcement_and_dispute_failed_reversal`

- [x] **TRADER-04 (P0): Лента «Стакан» (Order Pool)**
  - **Описание:** `GET /v1/trader/orders/pool` по принципу FCFS с фильтрацией по мин/макс суммам.
  - **DoD:** Отображение доступных заявок в статусе `created` с активным TTL.
  - **Тест:** `test_orders_and_qr.py::test_order_pool_visibility`

- [x] **TRADER-05 (P0): Атомарное взятие заявки в работу**
  - **Описание:** `POST /v1/trader/orders/{id}/accept` с переводом `Available -> Frozen`.
  - **DoD:** Redis distributed lock + `SELECT ... FOR UPDATE` в транзакции PostgreSQL.
  - **Тест:** `test_trader_workspace.py::test_accept_order_escrow`

- [x] **TRADER-06 (P0): 1-Click оплата через Deep Link СБП**
  - **Описание:** `GET /v1/trader/orders/{id}/qr` с генерацией ссылки `https://qr.nspk.ru/...`.
  - **DoD:** Мгновенный переход в приложение банка трейдера.
  - **Тест:** `test_trader_workspace.py::test_trader_order_details_and_deeplink`

- [x] **TRADER-07 (P0): Буфер подтверждения «Я оплатил (Ожидаю чек)»**
  - **Описание:** `POST /v1/trader/orders/{id}/awaiting-receipt` со сменой статуса и буфером 3–5
    минут.
  - **DoD:** Приостановка автоматической отмены ордера на время формирования чека банком.
  - **Тест:** `test_trader_workspace.py::test_awaiting_receipt_transition`

- [x] **TRADER-08 (P0): Загрузка и валидация PDF-квитанции**
  - **Описание:** `POST /v1/trader/orders/{id}/receipt` с верификацией метаданных чека.
  - **DoD:** Перевод ордера в `paid` при успешной верификации; в `on_hold` при сомнениях.
  - **Тест:** `test_trader_workspace.py::test_upload_receipt_verified`

- [x] **TRADER-09 (P0): Отказ от ордера и анти-саботаж (Max 3/час)**
  - **Описание:** `POST /v1/trader/orders/{id}/cancel` с возвратом в стакан (Re-route) при TTL >
    120с.
  - **DoD:** Ограничение не более 3 отмен в час; блокировка при превышении с
    `429 TOO_MANY_CANCELLATIONS`.
  - **Тест:** `test_trader_workspace.py::test_trader_cancellation_limit`

- [x] **TRADER-10 (P1): Telegram-оповещения трейдера**
  - **Описание:** `POST /v1/trader/telegram` для привязки Telegram ID и получения push-уведомлений.
  - **DoD:** Мгновенная доставка алертов о появлении заявок в пуле и изменениях сделок.
  - **Тест:** `test_trader_workspace.py::test_trader_telegram_binding`

- [x] **TRADER-11 (P0): Вывод профита в USDT с 2FA и кулдауном 24ч**
  - **Описание:** `POST /v1/trader/withdrawals` с контролем 24-часового кулдауна для Starter.
  - **DoD:** Отказ при нарушении частоты выводов или неподтвержденном белом адресе.
  - **Тест:** `test_trader_workspace.py::test_trader_withdrawal_api_flow`,
    `test_merchant_portal.py::test_owner_withdrawals_totp_whitelist_and_cooldown`

---

### EPIC-06: Admin & Dispute Center (Арбитраж и управление)

> **Цель:** Разрешение конфликтов, split-screen интерфейс и финансовые вердикты.

- [x] **ADMIN-01 (P0): Split-Screen просмотр спора**
  - **Описание:** `GET /v1/admin/disputes/{id}`: слева — данные мерчанта, QR и лог вебхуков; справа
    — чек трейдера, метаданные и таймлайн.
  - **DoD:** Полная агрегация контекста для объективного арбитража.
  - **Тест:** `test_disputes_and_admin.py::test_admin_dispute_split_screen`

- [x] **ADMIN-02 (P1): Чат арбитража с файловыми вложениями**
  - **Описание:** `GET/POST /v1/admin/disputes/{id}/messages` с загрузкой вложений в S3.
  - **DoD:** Фиксация авторства сообщений (арбитр, мерчант, трейдер).
  - **Тест:** `test_disputes_and_admin.py::test_dispute_attachments_flow`

- [x] **ADMIN-03 (P0): Вердикт `Resolved_Paid` (В пользу трейдера)**
  - **Описание:** `POST /v1/admin/disputes/{id}/resolve` со статусом `paid`, выплатой спреда и
    пересчетом по худшему курсу при просрочке.
  - **DoD:** Защита мерчанта от проскальзывания курса; корректные бухгалтерские проводки.
  - **Тест:** `test_disputes_and_admin.py::test_resolve_dispute_paid_with_slippage`,
    `test_disputes_and_admin.py::test_resolve_dispute_on_already_paid_order`

- [x] **ADMIN-04 (P0): Вердикт `Resolved_Failed` (Оплата не прошла)**
  - **Описание:** `POST /v1/admin/disputes/{id}/resolve` со статусом `canceled` и возвратом Frozen
    на Available трейдера без профита.
  - **DoD:** Разморозка депозита трейдера, отмена ордера.
  - **Тест:** `test_disputes_and_admin.py::test_resolve_dispute_failed`

- [x] **ADMIN-05 (P0): Вердикт `Resolved_Penalty` (Фрод трейдера)**
  - **Описание:** Принудительное списание Frozen в пользу мерчанта, штраф из Available/Insurance и
    бан трейдера.
  - **DoD:** Статус ордера `paid`, спред трейдеру не начисляется, аккаунт блокируется.
  - **Тест:** `test_disputes_and_admin.py::test_resolve_dispute_penalty`,
    `test_disputes_and_admin.py::test_resolve_dispute_on_already_paid_order`

- [x] **ADMIN-06 (P1): Управление режимом обслуживания платформы**
  - **Описание:** `POST /v1/admin/maintenance` для включения/выключения рубильника в Redis.
  - **DoD:** Немедленная остановка приема новых заявок мерчантов по API.
  - **Тест:** `test_disputes_and_admin.py::test_admin_maintenance_toggle`

- [x] **ADMIN-07 (P1): Финансовая P&L отчетность платформы**
  - **Описание:** `GET /v1/admin/analytics/pnl` (объем, заработанные комиссии, сетевые сборы).
  - **DoD:** Точный расчет прибыли платформы по данным леджера.
  - **Тест:** `test_disputes_and_admin.py::test_admin_pnl_analytics`

- [x] **ADMIN-08 (P1): Неизменяемый журнал аудита `GET /v1/admin/audit-logs`**
  - **Описание:** Просмотр действий администраторов, системы и финансовых операций с маскированием
    секретов.
  - **DoD:** Защита конфиденциальных данных (`[REDACTED]`).
  - **Тест:** `test_disputes_and_admin.py::test_admin_audit_logs_sanitization`,
    `test_logging_and_redaction.py::test_sensitive_data_redaction`

- [x] **ADMIN-09 (P0): Онбординг и управление мерчантами**
  - **Описание:** `POST /v1/admin/merchants` с генерацией API-ключей/секретов,
    `GET /v1/admin/merchants` (фильтры/пагинация), `GET /v1/admin/merchants/{id}` с балансами
    леджера, `PATCH /v1/admin/merchants/{id}` и `POST /v1/admin/merchants/{id}/deposit` (прямое
    пополнение Available USDT через Double-Entry Ledger).
  - **DoD:** Автогенерация защищенных токенов, фиксация аудита действий администратора, балансировка
    леджера.
  - **Тест:** `test_disputes_and_admin.py::test_admin_merchants_management_flow`

- [x] **ADMIN-10 (P0): Онбординг, мониторинг и блокировка трейдеров**
  - **Описание:** `POST /v1/admin/traders` с генерацией токена API, `GET /v1/admin/traders` с
    фильтрами, `GET /v1/admin/traders/{id}` с сегментированными балансами и активным банковским
    профилем, `POST /v1/admin/traders/{id}/ban` и `POST /v1/admin/traders/{id}/unban`.
  - **DoD:** Мгновенный перевод заблокированного трейдера в оффлайн, запись в аудит-лог.
  - **Тест:** `test_disputes_and_admin.py::test_admin_traders_management_flow`

---

### EPIC-07: Фоновые задачи и Celery Worker/Beat

> **Цель:** Гарантированное соблюдение SLA ордеров, доставка вебхуков и фоновое обслуживание.

- [x] **TASKS-01 (P0): Изолированные Celery очереди и маршрутизация**
  - **Описание:** Конфигурация очередей `webhooks`, `notifications`, `timers`, `maintenance` в
    `celery_app.py`.
  - **DoD:** Задачи разных типов не блокируют друг друга; health-check брокера.
  - **Тест:** `test_webhooks_and_notifications.py::test_check_celery_broker_health`

- [x] **TASKS-02 (P0): Таймер экспирации созданных заявок (`_expire_unclaimed_created_orders`)**
  - **Описание:** Экспирация невостребованных ордеров при истечении `expires_at` или
    `qr_expires_at <= now`.
  - **DoD:** Переход в `expired`, запись в аудит, отправка вебхука мерчанту.
  - **Тест:** `test_timers.py::test_expire_unclaimed_created_orders_qr_expired`

- [x] **TASKS-03 (P0): Таймер обработки и авто-офлайн трейдеров
      (`_handle_expired_processing_orders`)**
  - **Описание:** Ремаршрутизация или экспирация ордеров, взятых трейдером, при истечении таймаута;
    учет пропусков подряд (`consecutive_skips >= 3` -> offline).
  - **DoD:** Возврат в стакан при остаточном TTL QR > 120с, перевод трейдера в офлайн.
  - **Тест:** `test_timers.py::test_handle_expired_processing_orders`

- [x] **TASKS-04 (P0): Таймер буфера чека и эскалация в диспут**
  - **Описание:** `awaiting_receipt` -> `on_hold` по истечении буфера; `on_hold` -> `dispute` при
    превышении времени ожидания.
  - **DoD:** Оповещение трейдера в Telegram и создание записи спора.
  - **Тест:** `test_timers.py::test_handle_awaiting_receipt_timeouts`,
    `test_handle_on_hold_timeouts`

- [x] **TASKS-05 (P1): Мониторинг SLA арбитража (24ч)**
  - **Описание:** `_check_unresolved_dispute_slas` выявляет зависшие споры старше 24ч.
  - **DoD:** Предупреждающий лог и запись `dispute.sla_breach` в аудит-лог.
  - **Тест:** `test_timers.py::test_check_unresolved_dispute_slas_records_audit_log`

- [x] **TASKS-06 (P0): Самовосстановление зависших состояний (`_heal_stuck_order_states`)**
  - **Описание:** Обнаружение и восстановление ордеров с потерянными таймерами, ордеров-сирот без
    трейдера или со старыми привязками.
  - **DoD:** Автоматическое устранение рассинхронизаций без ручного вмешательства.
  - **Тест:** `test_timers.py::test_heal_stuck_orphan_processing_and_stale_trader`

- [x] **TASKS-07 (P1): Ежесуточный сброс банковских лимитов (`reset_daily_bank_limits`)**
  - **Описание:** Сброс использованного оборота `daily_used_rub = 0.00` в полночь UTC.
  - **DoD:** Обновление меток сброса `daily_reset_at`.
  - **Тест:** `test_maintenance.py::test_reset_daily_bank_limits`

- [x] **TASKS-08 (P1): Разморозка страховых депозитов и очистка устаревших записей**
  - **Описание:** `unlock_expired_insurance_deposits`, `cleanup_old_cancellations` (24ч) и
    `prune_old_webhook_deliveries` (14 дней).
  - **DoD:** Автоматическое поддержание компактности и гигиены базы данных.
  - **Тест:** `test_maintenance.py::test_unlock_expired_insurance_deposits`,
    `test_cleanup_old_cancellations`, `test_prune_old_webhook_deliveries`

- [x] **TASKS-09 (P1): Авто-отключение трейдеров с низким балансом и контроль зависших выводов**
  - **Описание:** `offline_depleted_traders` (баланс < 15 USDT) и `monitor_stale_withdrawals`
    (выводы > 24ч).
  - **DoD:** Telegram-оповещение трейдеру, предупреждающий аудит-лог.
  - **Тест:** `test_maintenance.py::test_offline_depleted_traders`, `test_monitor_stale_withdrawals`

- [x] **TASKS-10 (P0): Доставка вебхуков с Exponential Backoff**
  - **Описание:** Доставка HMAC-подписанных вебхуков с интервалами 5с, 30с, 2м, 10м, 1ч и
    сохранением истории попыток в `webhook_deliveries`.
  - **DoD:** Ручная повторная отправка арбитром `POST /v1/admin/orders/{id}/webhooks/redeliver`.
  - **Тест:** `test_webhooks_and_notifications.py::test_deliver_order_webhook_success_and_failure`,
    `test_redeliver_order_webhook`

---

### EPIC-08: S3 Хранилище и валидация PDF-чеков

> **Цель:** Надежное хранение чеков и вложений споров с криптографической верификацией.

- [x] **STORAGE-01 (P0): S3 / MinIO клиент и временные Presigned URLs**
  - **Описание:** Загрузка файлов чеков и вложений чата в защищенный бакет с генерацией временных
    ссылок на чтение.
  - **DoD:** Прямой доступ к бакету закрыт; ссылки действуют заданное время.
  - **Тест:** `test_s3_storage.py::test_s3_presigned_url_generation`

- [x] **STORAGE-02 (P0): Авто-проверка формата PDF и размера чека**
  - **Описание:** Проверка MIME-типа `application/pdf`, валидация сигнатуры `%PDF-` и ограничение
    размера (до 10 МБ).
  - **DoD:** Спуфинг расширения файла отсекается с ошибкой верификации.
  - **Тест:** `test_qr_and_pdf.py::test_pdf_signature_verification`

- [x] **STORAGE-03 (P0): Верификация банковских метаданных квитанции**
  - **Описание:** Проверка совпадения суммы, даты/времени перевода и банковского штампа СБП в чеке.
  - **DoD:** При несовпадении суммы чек помечается `rejected`, ордер переводится в `on_hold`.
  - **Тест:** `test_qr_and_pdf.py::test_pdf_metadata_extraction`

- [x] **STORAGE-04 (P1): Изоляция вложений споров**
  - **Описание:** Сохранение скриншотов и доказательств диспута в отдельном префиксе хранилища с
    привязкой к тикету.
  - **DoD:** Доступ к доказательствам только у участников спора и арбитра.
  - **Тест:** `test_s3_storage.py::test_dispute_attachments_storage`

---

### EPIC-09: Observability, логирование и безопасность

> **Цель:** Прозрачность операций, сквозной трейсинг и защита от утечки чувствительных данных.

- [x] **OBS-01 (P0): Структурированное JSON-логирование**
  - **Описание:** Форматирование логов в стандарте ECS / OpenTelemetry с полями `@timestamp`,
    `level`, `logger`, `trace_id`.
  - **DoD:** Машиночитаемые логи во всех сервисах и Celery-воркерах.
  - **Тест:** `test_logging_and_redaction.py::test_structured_json_logging`

- [x] **OBS-02 (P0): Маскирование чувствительных данных ([REDACTED])**
  - **Описание:** Автоматическое скрытие номеров банковских карт, секретных ключей, паролей и
    токенов в логах и аудите.
  - **DoD:** Никакие PII/секреты не попадают в stdout и таблицы `audit_logs`.
  - **Тест:** `test_logging_and_redaction.py::test_sensitive_data_redaction`

- [x] **OBS-03 (P1): OpenTelemetry инструментация**
  - **Описание:** Единая трассировка FastAPI, SQLAlchemy, Redis, Celery и HTTP-клиентов.
  - **DoD:** Сквозной `trace_id` передается от HTTP-запроса через задачи Celery к БД.
  - **Тест:** `test_logging_and_redaction.py::test_trace_context_propagation`

- [x] **OBS-04 (P0): Защита 2FA TOTP (RFC 6238)**
  - **Описание:** Двухфакторная аутентификация для критических финансовых операций (вывод средств,
    смена белых адресов).
  - **DoD:** Constant-time валидация 6-значных кодов с защитой от replay-атак.
  - **Тест:** `test_totp_security.py::test_totp_verification_and_drift`

- [x] **OBS-05 (P1): Mock-сервер для локальной разработки и тестирования**
  - **Описание:** Эмуляторы шлюза курсов валют и банковских платежей СБП (`adr/0004`).
  - **DoD:** Автономное тестирование без внешних сетевых зависимостей.
  - **Тест:** `test_mock_server.py::test_mock_server_rate_and_payment`

---

### EPIC-10: Тестовая инфраструктура и CI/CD

> **Цель:** 100% стабильность сборок, непрерывная интеграция и соответствие стандартам.

- [x] **QA-01 (P0): Автоматизация проверок в Makefile**
  - **Описание:** Таргеты `make format`, `make lint`, `make typecheck`, `make test`.
  - **DoD:** Единый запуск всех линтеров и тестов одной командой.
  - **Тест:** Проверено локально и в CI.

- [x] **QA-02 (P0): Контроль типов Python (uv run --all-packages ty check)**
  - **Описание:** Строгая проверка статических типов во всех пакетах монорепозитория.
  - **DoD:** 0 ошибок типизации.
  - **Тест:** `make typecheck`

- [x] **QA-03 (P0): Декомпозированный тестовый набор (pytest)**
  - **Описание:** Разделение тестов по пакетам и слоям (`tests/api/`, `tests/services/`,
    `tests/tasks/`, `domain/tests/`).
  - **DoD:** Время прогона полного сьюта < 2 секунд.
  - **Тест:** 95 пройденных тестов в `make test`.

- [x] **QA-04 (P0): CI Конвейер GitHub Actions (`.github/workflows/ci.yml`)**
  - **Описание:** Автоматический запуск линтеров, тайпчека, тестов, commitlint, проверки миграций
    Alembic и валидации Docker Compose/Build на ветках `main` и `develop`.
  - **DoD:** Двухстадийный конвейер (`check` + `docker`), блокировка мерджа при сбоях.
  - **Тест:** Соответствие пайплайну CI.

---

## 4. Бэклог следующих релизов ([V2] и [V3] — Out of Scope MVP)

Зафиксированные требования продуктового развития платформы для последующих этапов разработки:

| ID        | Область       | Описание задачи                                                                         | Релиз  |
| :-------- | :------------ | :-------------------------------------------------------------------------------------- | :----- |
| **V2-01** | Subscriptions | Конструктор тиров трейдеров (_Starter_, _Pro_, _VIP_) с разной сеткой спредов и прав    | `[V2]` |
| **V2-02** | Banks         | Расширенные банковские профили: месячные лимиты, лимит транзакций в час, кулдауны       | `[V2]` |
| **V2-03** | Routing       | Фильтрация стакана по конкретным банкам-эмитентам QR                                    | `[V2]` |
| **V2-04** | Disputes      | Вердикт арбитража `Partial_Recalculate` (пересчет по частичной сумме чека)              | `[V2]` |
| **V2-05** | Disputes      | Real-time WebSocket чат диспута между саппортом, мерчантом и трейдером                  | `[V2]` |
| **V2-06** | Team Lead     | Портал тимлида: управление подчиненными трейдерами, реферальные отчисления              | `[V2]` |
| **V2-07** | Notifications | Web/Mobile Push-уведомления трейдерам                                                   | `[V2]` |
| **V2-08** | Whitelist     | Управление белыми списками получателей QR (ИНН/ТСП) для мерчантов                       | `[V2]` |
| **V2-09** | AML / KYT     | Интеграция с автоматизированными сервисами крипто-комплаенса (Crystal, Chainalysis)     | `[V2]` |
| **V2-10** | Analytics     | Расширенный P&L с учетом подписок, выплат тимлидам и сетевых комиссий                   | `[V2]` |
| **V3-01** | APK Bridge    | Android-приложение для VIP-трейдеров с перехватом push/SMS банков СБП для авто-закрытия | `[V3]` |
| **V3-02** | Matching      | AI-маршрутизация ордеров на основе скоринга надежности и скорости закрытия трейдеров    | `[V3]` |
| **V3-03** | Liquidity     | Автоматический ребалансинг крипто-пулов ликвидности на централизованных биржах          | `[V3]` |
| **V3-04** | PnL Hedging   | Деривативное хеджирование курсового риска USDT/RUB во время удержания заявок            | `[V3]` |

---

## 5. Журнал изменений бэклога (Changelog)

- **2026-11-28:**
  - Создан структурированный операционный бэклог `docs/tasks/01-mvp/BACKLOG.md`;
  - Проведена полная инвентаризация 60 задач MVP по 10 эпикам (100% статус `DONE`);
  - Зафиксирован бэклог релизов `[V2]` и `[V3]` (14 задач);
  - Обновлен CI конвейер `.github/workflows/ci.yml`: добавлены ветка `develop`, валидация
    Conventional Commits на PR, кэш `uv.lock`, проверка миграций Alembic и отдельная джоба `docker`
    (валидация Compose + сборка образов API/Mocks);
  - Реализован эндпоинт `GET /v1/merchant/orders/{order_id}` в `merchant_portal.py` для просмотра
    деталей отдельного заказа в личном кабинете мерчанта;
  - Добавлено push-оповещение назначенного трейдера в Telegram при открытии мерчантом спора по
    заказу (`open_merchant_dispute`);
  - Реализован эндпоинт `GET /v1/merchant/profile` в `merchant_portal.py` для просмотра профиля
    мерчанта, комиссии, 2FA и балансов;
  - Добавлена строгая валидация наличия активного банковского профиля при выходе трейдера на линию
    (`POST /v1/trader/shift`);
  - Реализован автоматический откат зарезервированного суточного банковского оборота трейдера
    (`daily_used_rub`) при вердикте арбитража `Resolved_Failed`;
  - Реализован генератор кода и схемы OpenAPI (`p2p_api.codegen`): автоматический экспорт
    `openapi.json` (OpenAPI 3.1 со схемами авторизации и тегами) и типизированного асинхронного
    Python-клиента (`client.py`); логика генерации TypeScript исключена из генератора;
  - Добавлены команды `make codegen` и `pnpm run codegen`, а также поддержка флага `--check` для
    контроля дрифта схемы в CI;
  - Реализовано безопасное разрешение споров по ранее финализированным (оплаченным) ордерам
    (`resolve_dispute`): исключение повторного списания эскроу при `Resolved_Paid`, возврат
    начисленного спреда трейдера в пользу платформы при `Resolved_Penalty` и запрет некорректного
    `Resolved_Failed`;
  - Расширено маскирование чувствительных данных в `p2p_observability.logging` (номера банковских
    карт `card_number`, `card`, `pan`, `cvv`, `token`);
  - Реализован эндпоинт `GET /v1/admin/withdrawals` в `admin.py` и `list_withdrawals` в
    `finance_ops.py` для управления очередью заявок на вывод средств администратором;
  - Реализованы эндпоинты реестра и поиска заказов администратором `GET /v1/admin/orders` и
    `GET /v1/admin/orders/{order_id}` с генерацией presigned-ссылки на PDF-чек при статусе `paid`;
  - Добавлены интеграционные тесты подтверждения и отмены выводов средств администратором с
    проверкой баланса леджера (`test_admin_withdrawals_management_flow`) и поиска ордеров
    (`test_admin_orders_lookup_and_registry`);
  - Интегрированы Prometheus и Grafana в инфраструктурный контур (`infrastructure/`): настроен
    экспорт метрик OpenTelemetry Collector (`:8889`), скрейпинг временных рядов в `Prometheus`,
    алертинг по SLA/ошибкам, авто-провижининг дашбордов и источников данных (`Prometheus`,
    `Elasticsearch`) в `Grafana` (`:3000`);
  - Исправлен `_apps/api/Dockerfile`: заменен несуществующий образ
    `ghcr.io/astral-sh/uv:python3.15-bookworm-slim` на `python:3.15-slim` с копированием бинарников
    `uv` из `ghcr.io/astral-sh/uv:latest` для успешной сборки в CI;
  - Реализованы эндпоинты онбординга и управления мерчантами в Admin Portal:
    `POST /v1/admin/merchants` (генерация `pk_` и `sk_`), `GET /v1/admin/merchants`,
    `GET /v1/admin/merchants/{id}` с балансами леджера, `PATCH /v1/admin/merchants/{id}`
    (комиссия/активность) и `POST /v1/admin/merchants/{id}/deposit` (прямое пополнение баланса
    Available USDT через Double-Entry Ledger);
  - Реализованы эндпоинты онбординга и контроля трейдеров: `POST /v1/admin/traders` (генерация
    `tk_`), `GET /v1/admin/traders`, `GET /v1/admin/traders/{id}` (сегментированные балансы и банк),
    а также `POST /v1/admin/traders/{id}/ban` и `POST /v1/admin/traders/{id}/unban` с автоматическим
    переводом заблокированного трейдера в офлайн;
  - Добавлены функции безопасной генерации ключей и секретов `generate_api_key` и
    `generate_api_secret` в `p2p_domain.security`;
  - Добавлены интеграционные сквозные тесты управления мерчантами и трейдерами
    (`test_admin_merchants_management_flow`, `test_admin_traders_management_flow`);
  - Тестовое покрытие: 97 тестов (100% pass в `make test`).
