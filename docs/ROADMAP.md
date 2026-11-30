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
      (`0004_mvp_users_table_and_order_user_id (head)`).
- [x] **Таблица `users`**: создание единой сущности пользователей платформы (`id`, `telegram_id`,
      `role: user | trader | admin`, `totp_secret`, `is_2fa_enabled`, `is_banned`, `password_hash`,
      `deposit_trc20_address`, `whitelist_address`, `whitelist_unlock_at`).
- [x] **Связь `orders` -> `users`**: добавление колонок `user_id` (FK `users.id`) в схему и модель.
- [x] **Счета пользователей**: поддержка счетов `user_available` и `user_frozen` в `AccountType`,
      таблице `accounts`, `ledger` и `finance_ops`.

---

## План следующих шагов реализации

1. **Шаг 1 (Auth & User Model):** [ГОТОВО] Таблица `users`, единая модель пользователей и эндпоинты
   авторизации через Telegram WebApp (`POST /v1/auth/register`, `/v1/auth/login`,
   `/v1/auth/2fa/verify`, `/v1/auth/refresh`).
2. **Шаг 2 (User Orders API):** [ГОТОВО] Роутер `_apps/api/src/p2p_api/api/v1/user.py` с методами
   `parse-qr`, `estimate`, `create`, `cancel`, `dispute`, `get`, `list`.
3. **Шаг 3 (Wallet & Balance API):** [ГОТОВО] Роутер `_apps/api/src/p2p_api/api/v1/wallet.py`
   (баланс, TRC-20 адрес пополнения, 2FA, whitelist с 24ч холдом, вывод с заморозкой в леджере).
4. **Шаг 4 (Cleanup Legacy Gateway):** Удалить устаревший B2B HMAC-контроллер `orders.py`, фоновые
   задачи `tasks/webhooks.py` и legacy-модели `Merchant` / `WebhookDelivery` после полного перевода
   клиентов.
