# Task 01: Полная реализация MVP платформы P2P-процессинга

Документ фиксирует скоуп, архитектурные решения, реализованные подсистемы, финансовые инварианты и
чек-лист верификации базового релиза платформы P2P-процессинга по QR-кодам (`[MVP]`).

**Связанные документы:**

- [AGENTS.md](../../../AGENTS.md) — карта репозитория и обязательные команды проверки;
- [STYLEGUIDE.md](../../STYLEGUIDE.md) — Zero-Tolerance правила (запрет `FLOAT`, Double-Entry
  Ledger);
- [ARCHITECTURE.md](../../ARCHITECTURE.md) — границы MVP и продуктовые сценарии;
- [STATE_MACHINE.md](../../STATE_MACHINE.md) — матрица допустимых переходов и таймеры;
- [DATA_MODEL.md](../../DATA_MODEL.md) — структура таблиц, проводки и формулы расчетов;
- [API_CONTRACTS.md](../../API_CONTRACTS.md) — контракты Merchant API, webhooks и ошибки;
- [adr/README.md](../../adr/README.md) — принятые архитектурные решения (ADR 0001–0003).

---

## 1. Цели и границы релиза ([MVP])

Главная цель задачи — запуск отказоустойчивого ядра платформы с бескомпромиссным соблюдением
финансовой целостности, защиты юнит-экономики и защищенного взаимодействия мерчантов, трейдеров и
администраторов.

**Включено в скоуп задачи (`[MVP]`):**

1. **Merchant Gateway API & Security:**
   - Эндпоинты `POST /v1/orders/create`, `GET /v1/orders/{id}`, `POST /v1/orders/{id}/dispute`,
     `GET/POST /v1/orders/{id}/dispute/messages`;
   - Проверка HMAC-SHA256 подписи (`X-Api-Key`, `X-Signature`) по сырому телу запроса до
     десериализации;
   - Идемпотентность по составному ключу `(merchant_id, merchant_order_id)`;
   - Декодирование и валидация QR-кодов НСПК СБП (`https://qr.nspk.ru/`) и ГОСТ Р 56042-2014;
   - Проверка остаточного TTL динамического QR (`>= 120` сек) и дедупликация по `SHA-256` хешу;
   - Фиксация курса `USDT/RUB` (`rate_locked = rate_exchange + spread_platform`) и суммы в `USDT` на
     10 минут;
   - Проверка глобального рубильника `system:maintenance_mode` в Redis (`503 MAINTENANCE_MODE`).

2. **Merchant Portal:**
   - Отображение раздельных балансов `Available` и `Frozen` в `USDT`;
   - Реестр ордеров мерчанта с получением presigned-ссылок на верифицированные PDF-чеки;
   - Счетчики аналитики (суточный и месячный оборот в RUB/USDT и конверсия);
   - Вывод средств (`USDT`) с обязательной двухфакторной аутентификацией (`2FA TOTP`), задержкой
     активации белых адресов (`24 часа`) и проверкой минимальной суммы/сетевой комиссии.

3. **Trader Workspace:**
   - Профиль трейдера (`GET /v1/trader/me`) с сегментированными балансами (`Available`, `Frozen`,
     `Insurance Deposit`);
   - Управление сменой (`POST /v1/trader/shift`, On/Off line) с авто-отключением при падении баланса
     ниже 15 USDT или пропуске 3 заявок подряд;
   - Настройка банковских ЛК (базовый уровень Starter: 1 активный профиль, лимит оборота в RUB);
   - Лента «Стакан» (`GET /v1/trader/orders/pool`) по принципу First-Come, First-Served;
   - Атомарное взятие заявки (`POST /v1/trader/orders/{id}/accept`) с переводом
     `Available -> Frozen`;
   - Просмотр информации по ордеру (`GET /v1/trader/orders/{id}`) и получение deep link
     (`GET /v1/trader/orders/{id}/qr`) для оплаты в 1 клик в банковском приложении;
   - Фиксация перевода «Я оплатил (Ожидаю чек)» (`POST /v1/trader/orders/{id}/awaiting-receipt`) с
     буфером 3–5 минут;
   - Загрузка PDF-квитанции (`POST /v1/trader/orders/{id}/receipt`) с автоматической верификацией
     метаданных генератора банка, суммы и времени;
   - Отказ от ордера (`POST /v1/trader/orders/{id}/cancel`) с лимитом отмен (не более 3 в час) и
     ремаршрутизацией (Re-route) при остаточном TTL QR `> 120` сек;
   - Вывод средств в USDT с 2FA TOTP, whitelist-адресами и ограничением частоты (1 раз в 24 часа для
     Starter).

4. **Admin & Dispute Resolution Center:**
   - Split-screen интерфейс просмотра данных спора (ордер, QR, PDF-чек с метаданными, чат спора,
     неизменяемый лог действий);
   - Программный чат спора (`GET/POST /v1/admin/disputes/{id}/messages`) с вложениями в S3;
   - Строгая финансовая арбитражная резолюция:
     - `Resolved_Paid`: списание Frozen USDT мерчанту с защитой от проскальзывания курса при
       просрочке ($\min(\text{rate}_{\text{locked}}, \text{rate}_{\text{actual}})$) и начисление
       спреда трейдеру;
     - `Resolved_Failed`: возврат Frozen USDT трейдеру без спреда, отмена ордера (`canceled`);
     - `Resolved_Penalty`: принудительное списание Frozen USDT мерчанту, удержание штрафа из
       Available/Insurance трейдера, блокировка аккаунта;
   - Управление глобальным режимом обслуживания (`POST /v1/admin/maintenance`);
   - P&L отчетность платформы (объем, заработанные комиссии со сделок и сетевые сборы выводов);
   - Журнал аудита (`GET /v1/admin/audit-logs`) с маскированием конфиденциальных данных.

5. **Фоновые задачи и инфраструктура:**
   - Celery таймеры: экспирация невостребованных ордеров, таймауты обработки, буфер ожидания чека,
     эскалация зависших `on_hold` ордеров в `dispute`;
   - Доставка вебхуков мерчантам с экспоненциальным backoff (5с, 30с, 2м, 10м, 1ч) и HMAC-подписью;
   - MinIO / S3 хранилище чеков и вложений споров с генерацией временных presigned URL;
   - Mock-сервер курсов валют и эмуляции банковских платежей СБП;
   - Логирование в формате JSON с сквозным `trace_id` и маскированием чувствительных данных
     (`[REDACTED]`).

---

## 2. Финансовые инварианты (Zero-Tolerance Audit)

| Инвариант                  | Реализация в коде                                                                                                                              | Статус    |
| :------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------- | :-------- |
| **Запрет `FLOAT`**         | Все суммы и курсы строго в `Decimal` / `NUMERIC(18, 6)` и `NUMERIC(18, 2)` с округлением `ROUND_HALF_UP`                                       | Соблюдено |
| **Double-Entry Ledger**    | Таблица `ledger_entries` неизменяема (append-only), дебет равен кредиту для каждого `transaction_id`, защита от дублей через `idempotency_key` | Соблюдено |
| **Атомарный эскроу**       | Перевод `Available -> Frozen` в PostgreSQL транзакции с `SELECT ... FOR UPDATE` и локом в Redis                                                | Соблюдено |
| **Rate Lock & Slippage**   | Фиксация курса при создании; при `Resolved_Paid` в споре пересчет по худшему курсу $\min(rate_{locked}, rate_{actual})$                        | Соблюдено |
| **Анти-саботаж трейдеров** | Не более 3 отмен в час, авто-офлайн при 3 пропусках подряд, заморозка страхового депозита на 5 дней                                            | Соблюдено |
| **Безопасность выводов**   | Проверка `2FA TOTP`, белый список адресов с задержкой 24 часа, мин. сумма 50 USDT, сетевая комиссия                                            | Соблюдено |

---

## 3. Структура кодовой базы

```text
_packages/
├── domain/src/p2p_domain/            # Финансовая математика, State Machine, QR/PDF валидаторы, TOTP/HMAC
└── observability/src/p2p_observability/ # Структурированное JSON-логирование, маскирование, OpenTelemetry

_apps/api/
├── alembic/versions/                 # Миграции схемы БД PostgreSQL
├── src/p2p_api/
│   ├── api/v1/                       # REST-эндпоинты (orders, merchant_portal, trader, admin)
│   ├── core/                         # Конфигурация pydantic-settings
│   ├── db/                           # Модели SQLAlchemy, сессии, Redis-клиент
│   ├── services/                     # Бизнес-сервисы (ledger, orders, finance_ops, trader, merchant, admin, storage)
│   ├── tasks/                        # Celery задачи (timers, webhooks)
│   └── main.py                       # FastAPI фабрика и обработчики ошибок
└── tests/                            # Интеграционные и E2E тесты полного цикла MVP
```

---

## 4. Верификация и команды проверки

Все проверки запускаются локально и в GitHub Actions CI:

```sh
make format     # oxfmt --write . && ruff format .
make lint       # oxlint . && ruff check .
make typecheck  # uv run --all-packages ty check
make test       # uv run --all-packages pytest
```
