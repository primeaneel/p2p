# P2P QR Payment Platform — MVP Roadmap & Implementation Status

Дорожная карта реализации целевого MVP платформы оплаты QR-кодов (СБП / НСПК) в `RUB` за `USDT`
согласно проектным спецификациям ([docs/ARCHITECTURE.md](./ARCHITECTURE.md),
[docs/API_CONTRACTS.md](./API_CONTRACTS.md), [docs/DATA_MODEL.md](./DATA_MODEL.md),
[docs/STATE_MACHINE.md](./STATE_MACHINE.md), [docs/STYLEGUIDE.md](./STYLEGUIDE.md)).

---

## Сводный прогресс MVP

```text
[===================================================] 100% MVP Scope Completed
```

| Модуль / Слой                                         | Статус | Выполнено | Всего задач |
| :---------------------------------------------------- | :----- | :-------- | :---------- |
| **1. Доменное ядро (`p2p_domain`)**                   | Готово | 8 / 8     | 8           |
| **2. Хранилище и S3 (`p2p_storage`)**                 | Готово | 3 / 3     | 3           |
| **3. Поставщик курсов (`p2p_rates`)**                 | Готово | 4 / 4     | 4           |
| **4. Наблюдаемость и безопасность (`observability`)** | Готово | 5 / 5     | 5           |
| **5. Финансовый учет (Double-Entry Ledger)**          | Готово | 7 / 7     | 7           |
| **6. Фоновые задачи и таймеры (Celery & Redis)**      | Готово | 5 / 5     | 5           |
| **7. Рабочее место трейдера (`/v1/trader`)**          | Готово | 8 / 8     | 8           |
| **8. Центр арбитража и администрирования**            | Готово | 6 / 6     | 6           |
| **9. Аутентификация и клиентский контур (`user`)**    | Готово | 8 / 8     | 8           |
| **10. Миграция схемы БД на единую таблицу `users`**   | Готово | 4 / 4     | 4           |
| **11. Очистка устаревшего B2B-контура**               | Готово | 4 / 4     | 4           |
| **12. Интеграция с Telegram @send (Crypto Pay)**      | Готово | 4 / 4     | 4           |
| **13. Депозитарий TRC-20, Sweeper и Signer**          | Готово | 3 / 3     | 3           |

---

## 1. Доменное ядро (`_packages/domain`)

Чистая библиотека бизнес-логики без I/O:

- [x] **Строгая `Decimal`-математика**: квантование USDT (6 знаков) и RUB (2 знака), запрет
      `float`/`number`
      ([_packages/domain/src/p2p_domain/finance.py](../_packages/domain/src/p2p_domain/finance.py)).
- [x] **Конечный автомат ордера (FSM)**: валидация допустимых переходов статусов и инвариантов
      ([_packages/domain/src/p2p_domain/state_machine.py](../_packages/domain/src/p2p_domain/state_machine.py)).
- [x] **Парсинг и валидация QR-кодов**: поддержка ГОСТ `ST00012` и ссылок СБП/НСПК
      `https://qr.nspk.ru/...`
      ([_packages/domain/src/p2p_domain/qr.py](../_packages/domain/src/p2p_domain/qr.py)).
- [x] **SHA-256 хеширование QR**: вычисление уникального `qr_hash` для дедупликации
      (`409 QR_DUPLICATE`).
- [x] **Генерация проверочных QR-кодов**: создание PNG для превью и сканирования.
- [x] **Валидация банковских PDF-чеков**: валидация Сбер, Т-Банк (Тинькофф), Альфа-Банк, ВТБ по
      regex-шаблонам, суммам и дате
      ([_packages/domain/src/p2p_domain/pdf_receipt.py](../_packages/domain/src/p2p_domain/pdf_receipt.py)).
- [x] **Криптография и 2FA**: TOTP RFC 6238, JWT tokens, симметричное Fernet-шифрование, хеширование
      паролей Argon2
      ([_packages/domain/src/p2p_domain/security.py](../_packages/domain/src/p2p_domain/security.py)).
- [x] **TRC-20 валидация**: проверка корректности Tron Base58-адресов и расчет энергии/комиссий
      ([_packages/domain/src/p2p_domain/blockchain.py](../_packages/domain/src/p2p_domain/blockchain.py)).
- [x] **Адаптация формул P2P C2B**: приведение полей `OrderFinancials` к целевой модели
      (`service_fee_usdt`, `total_user_usdt`, `trader_reward_usdt`, `platform_net_fee_usdt`,
      `trader_collateral_usdt`)
      ([_packages/domain/src/p2p_domain/finance.py](../_packages/domain/src/p2p_domain/finance.py)).

---

## 2. Модульные пакеты инфраструктуры (`_packages/storage`, `_packages/rates`)

- [x] **Пакет объектного хранилища `p2p-storage` (`_packages/storage`)**:
  - Выделенный non-blocking S3/MinIO клиент `S3ReceiptStorage`;
  - Загрузка приватных PDF-чеков и файлов споров;
  - Генерация безопасных presigned GET URL;
  - Протокол конфигурации `S3ConfigProtocol` для изоляции от фреймворка API.
- [x] **Пакет поставщика курсов `p2p-rates` (`_packages/rates`)**:
  - Асинхронный клиент `RateProvider` с поддержкой Redis-кеширования;
  - Фоновый WebSocket-стример Bybit V5 (`BybitRateStreamer`) с подпиской на спот-тикер `USDTRUB`;
  - Синглтон-соединение в lifespan приложения без создания отдельных сокетов на каждого клиента;
  - Непрерывная запись свежего курса в Redis-кеш (`rate:usdt_rub:latest`) с TTL;
  - Heartbeat-пинг каждые 20с и автоматическое переподключение с экспоненциальным backoff;
  - Экспоненциальные повторные попытки (tenacity);
  - Защитный fallback на базовый курс платформы;
  - Протокол конфигурации `RateConfigProtocol`.

---

## 3. Финансовый учет и Double-Entry Ledger (`_apps/api`)

- [x] **Балансировка проводок**: строгое соблюдение `SUM(debit) == SUM(credit)` внутри единой
      транзакции БД
      ([_apps/api/src/p2p_api/services/ledger.py](../_apps/api/src/p2p_api/services/ledger.py)).
- [x] **Положительные суммы**: запрет отрицательных проводок (`amount > 0`).
- [x] **Финансовая блокировка счетов**: строгий порядок сортировки `ORDER BY id ASC FOR UPDATE` для
      предотвращения дедлоков PostgreSQL.
- [x] **Резервирование под ордер (Escrow)**: заморозка средств при создании и назначении заявки.
- [x] **Выплаты и комиссии**: разблокировка и начисление вознаграждения трейдеру и комиссии
      платформы при подтверждении оплаты.
- [x] **USDT-выводы**: холд средств, 24-часовой lock белого списка адресов, списание сети и
      обработка вердиктов.

---

## 3. Фоновые процессы и Celery-таймеры (`_apps/api/tasks`)

- [x] **TTL-таймер ордера**: перевод невостребованного ордера из `pending` в `expired` через 15
      минут с возвратом средств в доступный баланс
      ([_apps/api/src/p2p_api/tasks/timers.py](../_apps/api/src/p2p_api/tasks/timers.py)).
- [x] **SLA-таймер оплаты трейдером**: отслеживание 10-минутного дедлайна после взятия в работу
      (`trader_assigned`); автоматический re-route или возврат при неоплате.
- [x] **Периодический опрос курса RUB/USDT**: кеширование актуального курса в Redis со временем
      жизни TTL
      ([_apps/api/src/p2p_api/services/rate_provider.py](../_apps/api/src/p2p_api/services/rate_provider.py)).
- [x] **Распределенные Redis-блокировки**: атомарное взятие `order:lock:{order_id}` в фоновых
      воркерах с защитой от race conditions.
- [x] **Telegram-уведомления**: доставка алертов трейдерам и арбитрам через `aiogram` / HTTP
      fallback
      ([_apps/api/src/p2p_api/services/notifications.py](../_apps/api/src/p2p_api/services/notifications.py)).

---

## 4. Рабочее место трейдера (`/v1/trader`)

- [x] **Профиль и балансы**: `GET /v1/trader/profile` с разделением балансов (`available`,
      `frozen`).
- [x] **Управление банковскими реквизитами**: добавление, список и лимиты карт/счетов трейдера
      ([_apps/api/src/p2p_api/api/v1/trader.py](../_apps/api/src/p2p_api/api/v1/trader.py)).
- [x] **Управление сменой**: `POST /v1/trader/shift` (онлайн/оффлайн, мин./макс. сумма заявки в
      рублях).
- [x] **Пул активных заявок**: `GET /v1/trader/orders/pool` с фильтрацией по подходящим суммам и
      лимитам.
- [x] **Взятие заявки в работу**: `POST /v1/trader/orders/{order_id}/accept` с фиксацией дедлайна
      оплаты.
- [x] **Загрузка чека**: `POST /v1/trader/orders/{order_id}/upload-receipt` с загрузкой в S3/MinIO и
      валидацией чека.
- [x] **Подтверждение оплаты и споры**: `confirm` и открытие диспута со стороны трейдера.

---

## 5. Центр арбитража и администрирования (`/v1/admin`)

- [x] **Реестр споров**: `GET /v1/admin/disputes` с фильтрацией по статусам.
- [x] **Детали диспута**: агрегация ордера, чеков, presigned S3 URL, истории переходов и логов
      аудита.
- [x] **Вердикты арбитража ([docs/STATE_MACHINE.md](./STATE_MACHINE.md))**:
  - `Resolved_Paid`: признание оплаты, закрытие ордера в `paid`, выплата трейдеру;
  - `Resolved_Failed`: возврат депозита пользователю, штраф репутации;
  - `Resolved_Penalty`: возврат пользователю + списание компенсации с трейдера в пользу
    пользователя;
  - `Resolved_Overdue`: пересчет по штрафному курсу `max(rate_locked, rate_actual)`.
- [x] **Ручная корректировка баланса**: `POST /v1/admin/traders/{trader_id}/deposit` с фиксацией в
      леджере.
- [x] **Блокировка трейдеров**: `POST /v1/admin/traders/{trader_id}/ban`.
- [x] **Режим обслуживания**: `POST /v1/admin/maintenance` с блокировкой создания новых заявок.

---

## 6. Очистка устаревшего B2B-контура (Out-of-Scope MVP)

- [x] **Удаление роутера Merchant Portal**: удален файл
      `_apps/api/src/p2p_api/api/v1/merchant_portal.py` и отключен роут в `main.py`.
- [x] **Удаление сервиса Merchant Portal**: удален файл
      `_apps/api/src/p2p_api/services/merchant_portal.py`, вызовы переведены на ledger.
- [x] **Очистка OpenAPI схем**: удалены схемы аналитики и профиля мерчанта
      (`MerchantProfileResponse`, `MerchantBalancesResponse`, `MerchantAnalyticsResponse`).
- [x] **Переход на User API**: реализован полнофункциональный JWT-роутер пользователя
      `/v1/user/orders/*` и `/v1/orders/*` (`quote`, `create`, `cancel`, `dispute`, `messages`,
      `list`, `get`) взамен устаревшего B2B-шлюза.
- [x] **Изоляция legacy-контура мерчантов**: контур зафиксирован только для обратной совместимости,
      основная модель и контракты переведены на C2B (`User <-> Trader <-> Admin`).

---

## 7. Аутентификация и клиентский контур пользователя (`user`)

- [x] **Генерация и валидация JWT**: выпуск пар access/refresh токенов
      (`_apps/api/src/p2p_api/api/v1/auth.py`).
- [x] **Обновление токена**: эндпоинт `POST /v1/auth/refresh`.
- [x] **Регистрация / вход через Telegram WebApp и OAuth (Login Widget)**:
  - `POST /v1/auth/register` (валидация `initData` Telegram WebApp по HMAC SHA-256);
  - `POST /v1/auth/login` (вход по `telegram_id` или `username` + пароль, включая учетные данные
    админа);
  - `POST /v1/auth/telegram/oauth` (валидация данных Telegram Login Widget по HMAC SHA-256);
  - `GET /v1/auth/telegram/callback` (OAuth-редирект с query-параметрами);
  - `POST /v1/auth/2fa/verify`.
- [x] **Динамическая генерация учетных данных админа**:
  - Удален статичный `admin_api_key`;
  - Автоматическая генерация учетной записи администратора (`username`, стойкий пароль, стартовый
    токен) в `lifespan` при старте приложения;
  - Доступ ко всем `/v1/admin/*` эндпоинтам через `Authorization: Bearer <admin_token>`.
- [x] **Эндпоинты Пользователя (`/v1/user/orders`)**:
  - `POST /v1/user/orders/parse-qr` — декодирование QR, извлечение суммы и реквизитов;
  - `POST /v1/user/orders/estimate` — расчет курса и комиссии до создания заявки;
  - `POST /v1/user/orders/create` — создание заявки с заморозкой `user_frozen` баланса;
  - `GET /v1/user/orders/{order_id}` — статус ордера и прогресс оплаты;
  - `POST /v1/user/orders/{order_id}/cancel` — отмена пользователем до взятия трейдером;
  - `POST /v1/user/orders/{order_id}/dispute` — открытие спора пользователем;
  - `GET /v1/user/orders` — история заявок пользователя.
- [x] **Эндпоинты кошелька (`/v1/wallet`)**:
  - `GET /v1/wallet/balance` (и `/balances`) — остатки `user_available` и `user_frozen`;
  - `POST /v1/wallet/deposit/address` — генерация/получение адреса пополнения TRC-20;
  - `POST /v1/wallet/2fa/setup` и `POST /v1/wallet/2fa/enable` — настройка и активация 2FA;
  - `POST /v1/wallet/whitelist` — настройка TRC-20 адреса с 24ч блокировкой;
  - `POST /v1/wallet/withdraw` — запрос вывода USDT с проверкой 2FA и Double-Entry Hold;
  - `GET /v1/wallet/withdrawals` — история выводов пользователя.

---

## 8. Миграция схемы БД на единую таблицу `users`

- [x] **Alembic миграции**: единая цепочка миграций без веток
      (`0005_add_receipt_content_hash (head)`).
- [x] **Таблица `users`**: создание единой сущности пользователей платформы (`id`, `telegram_id`,
      `role: user | trader | admin`, `totp_secret`, `is_2fa_enabled`, `is_banned`, `password_hash`,
      `deposit_trc20_address`, `whitelist_address`, `whitelist_unlock_at`).
- [x] **Связь `orders` -> `users`**: добавление колонок `user_id` (FK `users.id`) в схему и модель.
- [x] **Счета пользователей**: поддержка счетов `user_available` и `user_frozen` в `AccountType`,
      таблице `accounts`, `ledger` и `finance_ops`.

---

## 9. Production-Ready Hardening & Release (Целевой релизный контур)

Задачи предрелизной подготовки и обеспечения отказоустойчивости промышленной эксплуатации:

### 9.1. Безопасность, контекст запросов и защита периметра

- [x] **Rate Limiting & Brute-Force Protection**: Redis-based Rate Limiter (Sliding Window) для
      чувствительных эндпоинтов:
  - `/v1/auth/login`, `/v1/auth/telegram/*` (защита от брутфорса и credential stuffing);
  - `/v1/auth/2fa/verify` (жесткий лимит попыток ввода TOTP: 3–5 попыток с блокировкой);
  - `/v1/user/orders/create` и `/v1/orders/create` (защита от спама ордерами и исчерпания пула
    трейдеров).
- [x] **Контекст запроса (Client IP & User-Agent Middleware)**: Извлечение реального IP клиента (с
      учетом `X-Forwarded-For` / `X-Real-IP`) и `User-Agent`, проброс в `request.state` и
      `bind_log_context`.
- [x] **CORS & HTTP Security Headers**:
  - Настройка `CORSMiddleware` со строгим списком `allow_origins` из конфигурации;
  - Заголовки безопасности: HSTS (`Strict-Transport-Security`), `X-Content-Type-Options: nosniff`,
    `X-Frame-Options: DENY`, `Content-Security-Policy`.
- [ ] **Управление секретами (Secret Management)**: Исключение хранения боевых приватных ключей
      Tron, API-ключей Bybit/Telegram и JWT-секретов в открытых `.env`-файлах; интеграция с
      HashiCorp Vault / AWS Secrets Manager / KMS.
- [ ] **L7 Защита и WAF**: Cloudflare / Reverse-proxy фильтрация ботнетов, Slowloris-атак и
      маскирование реальных IP-адресов бэкенд-серверов.

### 9.2. Финансовый контроль, аудит и антифрод

- [x] **Фоновый аудит леджера (Continuous Ledger Invariant Watchdog)**:
  - Периодическая Celery-задача (каждые 5 минут):
    1. Проверка инварианта `SUM(debit) == SUM(credit)` по всей таблице `ledger_entries`;
    2. Совпадение текущего баланса каждого счета `accounts.balance` с дельтой его проводок.
  - Автоматический **Circuit Breaker** (Redis-флаг блокировки выплат и зачислений) и P1-алерт при
    любом рассинхроне.
- [x] **Верификация и защита чеков**:
  - Детекция дубликатов загруженных чеков по Perceptual Hash / OCR хешам (защита от повторного
    использования одного чека в разных ордерах);
  - Проверка соответствия реквизитов и времени транзакции в чеке данным ордера (окно времени, банк,
    сумма).
- [x] **Динамические лимиты и рейтинг трейдеров**:
  - Ограничение суммы и емкости одновременно взятых ордеров в зависимости от депозита
    (`trader_available` / Collateral Capacity);
  - Автоматическая приостановка трейдера (`is_online = False`) при достижении порога споров (>= 3
    открытых споров подряд).

### 9.3. База данных, очереди и инфраструктура

- [x] **Connection Pooling (PgBouncer)**: PgBouncer перед PostgreSQL 18 для пулинга соединений
      FastAPI и Celery.
- [x] **Таймауты транзакций и блокировок**:
  - Конфигурация PostgreSQL через `connect_args`:
    - `statement_timeout = 5000` (5 секунд);
    - `idle_in_transaction_session_timeout = 3000` (3 секунды);
    - `lock_timeout = 2000` (2 секунды) для исключения дедлоков и зависших сессий.
- [ ] **Disaster Recovery (Резервное копирование и PITR)**: Непрерывное архивирование WAL в S3
      (через `pgBackRest` / `WAL-G`) с поддержкой восстановления на любой момент времени (PITR).
- [ ] **Отказоустойчивость Redis**: Конфигурация Redis Sentinel / Cluster с персистентностью
      `appendonly yes` (`appendfsync everysec`).

### 9.4. TRC-20 блокчейн контур

- [x] **Подтверждения глубины блоков (Block Confirmations & Reorg)**: Зачисление депозитов USDT
      только после 19–20 подтверждений сети Tron (`tron_min_confirmations = 19`) для защиты от
      реорганизации блокчейна и Double-Spending.
- [x] **Оптимизация Tron Energy (Fee Station)**: Аренда энергии Tron через стейкинг TRX / пулы
      (Feee.io / JustLend) для снижения комиссий за перевод TRC-20 USDT с ~$2.5–3.0 до ~$0.5.

### 9.5. Наблюдаемость и алертинг

- [x] **Метрики Prometheus (`/metrics`)**: RED-метрики API (Rate, Errors, Latency) и бизнес-метрики
      (активные ордера, конверсия, время в Escrow, объем ликвидности).
- [x] **Алертинг (Telegram Ops)**: Алерты на отвал Bybit WS > 30с, лаг Tron поллинга, всплеск 5xx >
      0.5%, остаток TRX/USDT на горячем кошельке ниже порога, Circuit Breaker.

### 9.6. Интеграция с Telegram @send (Crypto Pay API / @CryptoBot)

- [x] **Клиент Crypto Pay API (`p2p_api.services.crypto_pay`)**:
  - Асинхронный HTTP-клиент к `pay.crypt.bot/api/` (и testnet);
  - Методы `get_me()`, `get_balance()`, `create_invoice()`, `transfer()`, `get_invoices()`;
  - Настройки `crypto_pay_api_token`, `crypto_pay_base_url`, `crypto_pay_enabled`.
- [x] **Криптографическая верификация вебхуков (`p2p_domain.crypto_pay`)**:
  - Проверка заголовка `crypto-pay-api-signature` алгоритмом `HMAC-SHA256(SHA256(token), raw_body)`;
  - Timing-safe сравнение подписей и защита от подделки запросов.
- [x] **Мгновенные депозиты через @send (`/v1/wallet/crypto-pay/invoice` и
      `/v1/webhooks/crypto-pay`)**:
  - Генерация инвойсов Crypto Pay с прямой ссылкой на оплату в Telegram (`t.me/send` /
    `@CryptoBot`);
  - Вебхук обработки события `invoice_paid` с идемпотентным зачислением на счет `user_available`
    через Double-Entry Ledger.
- [x] **Мгновенные выплаты через @send (`/v1/wallet/crypto-pay/payout`)**:
  - Вывод средств напрямую на Telegram ID пользователя через метод `transfer`;
  - Гарантия защиты от повторных списаний через `spend_id` и резервирование в Escrow леджера.

### 9.7. Депозитарий TRC-20, Sweeper и Signer

- [x] **HD Wallet (BIP-44) для адресов депозита (`p2p_domain.blockchain`)**:
  - Детерминированная генерация Base58 Tron-адресов по пути `m/44'/195'/0'/0/{index}` из
    мастер-мнемоники / seed;
  - Хранение `deposit_account_index` у пользователей для гарантированного восстановления приватного
    ключа;
  - Исключение потери пользовательских депозитов.
- [x] **Sweeping-воркер сбора ликвидности (`p2p_api.tasks.blockchain`,
      `p2p_api.services.sweeper`)**:
  - Фоновый периодический мониторинг депозитных адресов с USDT-балансом выше порога;
  - Проверка и обеспечение энергии/TRX для оплаты комиссии сети;
  - Автоматический перевод USDT на центральный Hot Wallet платформы с аудитом и статусом.
- [x] **Автоматизация / полуавтоматизация выплат с Hot Wallet (`p2p_api.services.tron_signer`)**:
  - Модуль подписания транзакций вывода (Signer Service) приватным ключом Hot Wallet;
  - Проверка суточных и разовых лимитов и резервирования энергии через Fee Station перед отправкой;
  - Верификация транзакции, эндпоинт `/v1/admin/withdrawals/{withdrawal_id}/auto-payout` и
    обновление статуса вывода в БД с получением `tx_hash`.

---

## План следующих шагов реализации

1. **Шаг 1 (HD Wallet BIP-44):** Реализация функции деривации адресов и ключей
   `m/44'/195'/0'/0/{index}` в `p2p_domain.blockchain`, добавление `deposit_account_index` в модель
   `User` и миграция Alembic.
2. **Шаг 2 (Sweeper Worker):** Сервис и Celery-задача сбора ликвидности с депозитных адресов
   пользователей на Hot Wallet платформы.
3. **Шаг 3 (Tron Signer Service):** Модуль автоматизированного подписания выплат с Hot Wallet с
   проверкой лимитов и оптимизацией энергии.

---

## 10. Клиентское веб-приложение (`_apps/web` и `_packages/ui`)

Дорожная карта развития frontend-части платформы (`Next.js 16`, `FSD`, `TanStack Query v5`, `Orval`,
`i18next`, `@p2p/ui` Liquid Glass):

### 10.1. Базовая архитектура и инфраструктура (Выполнено)

- [x] **UI-Kit `@p2p/ui` (`_packages/ui`)**:
  - Настроен пакет `@p2p/ui` на базе `shadcn/ui` + `Tailwind CSS v4` + `liquid-glass-react`;
  - Реализованы Liquid Glass компоненты: `GlassPanel`, `Button`, `Card`, `Dialog`, `Tabs`, `Select`,
    `Switch`, `Table`, `Input`, `Textarea`, `Label`, `Badge`, `Alert`, `Skeleton`, `Separator`,
    `Tooltip`, `Avatar`.
- [x] **OpenAPI Codegen (`Orval` + `TanStack Query v5`)**:
  - Настроен `orval.config.ts` с генерацией хуков и моделей в `_apps/web/generated/` на основе
    `_apps/api/src/p2p_api/api/openapi.py`;
  - Реализован Axios-мутатор (`src/shared/api/mutator.ts`) с автоподстановкой `Authorization`,
    `X-Trader-Key` и `Idempotency-Key`.
- [x] **Архитектура FSD (`_apps/web/src`)**:
  - Разделение на слои `app` -> `views` -> `widgets` -> `features` -> `entities` -> `shared`;
  - Тонкие маршруты Next.js 16 App Router в `_apps/web/app/[locale]/`.
- [x] **Локализация `i18next` через URL (`ru`, `en`)**:
  - Настроен Next.js 16 `proxy.ts` для автоматического определения и редиректа `/ru/*` и `/en/*`;
  - Реализован `LanguageSwitcher` с переключением языка в URL без потери текущего маршрута.
- [x] **Базовые разделы клиента (`src/views/*`)**:
  - Обзор и статус API (`/health/live`), Аутентификация (`/v1/auth/*` + `X-Trader-Key`), Заявки
    пользователя (`/v1/user/orders/*`), Кошелёк TRC-20 (`/v1/wallet/*`), Рабочее место трейдера
    (`/v1/trader/*`), Панель администратора (`/v1/admin/*`).

### 10.2. Следующие этапы развития клиентской части

- [x] **Этап 1 — Аутентификация, 2FA и Refresh Token Flow (Выполнено)**:
  - Автоматическое обновление истёкшего `access_token` через `/v1/auth/refresh` в Axios interceptor
    (`src/shared/api/mutator.ts`, синхронизация с `AuthProvider`);
  - Полноценный экран настройки и подтверждения TOTP 2FA (`/v1/wallet/2fa/setup`,
    `/v1/wallet/2fa/enable`, `/v1/auth/2fa/verify`) с локальной генерацией QR-кода
    (`TotpSetupCard`);
  - Поддержка входа через Telegram WebApp `initData`, Telegram OAuth (`TelegramAuthCard`) и
    JWT-входа трейдера (`/v1/auth/token/trader`).
- [x] **Этап 2 — Полноценный User Flow оплаты QR (Выполнено)**:
  - Сканирование QR-кода с камеры (WebRTC / `BarcodeDetector`) и загрузка изображения QR
    (`QrScanner`);
  - Таймер обратного отсчёта TTL ордера (`OrderTtlTimer`), прогресс статусов FSM
    (`OrderFsmProgress`: `created` -> `processing` -> `awaiting_receipt` -> `paid`) и скачивание
    PDF-чека по presigned URL;
  - Интерактивный диалог открытия спора и чат спора (`/v1/user/orders/{order_id}/dispute`,
    `/v1/user/orders/{order_id}/dispute/messages`) в `OrderDisputeDialog`.
- [x] **Этап 3 — Расширенное рабочее место трейдера и админ-арбитраж (Выполнено)**:
  - Загрузка банковского PDF-чека (`multipart/form-data` на `/v1/trader/orders/{order_id}/receipt`)
    с предпросмотром (`TraderReceiptUploadDialog`);
  - Управление банковскими профилями и суточными лимитами (`/v1/trader/banks`) и белым списком
    TRC-20 (`TraderBanksCard`);
  - Split-screen центр арбитража администратора (`/v1/admin/disputes/{order_id}`,
    `AdminDisputeSplitScreen`) с вынесением вердикта и мониторингом `audit_logs`.
- [x] **Этап 4 — Тестирование и UX-полировка (Выполнено)**:
  - Unit и RTL-тесты критической клиентской логики (`Vitest` + `@testing-library/react`:
    refresh-interceptor, `OrderTtlTimer`, `TotpSetupCard`, `OrderDisputeDialog`);
  - E2E-тесты (`Playwright` в `e2e/critical-flows.spec.ts`) для критических пользовательских
    сценариев (`ru` / `en`, создание ордера, смена трейдера);
  - Адаптивная мобильная навигация (`AppShell` bottom glass bar) и уведомления в реальном времени
    (`LiveNotificationsBar`).
