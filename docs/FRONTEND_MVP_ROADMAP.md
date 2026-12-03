# Frontend MVP Roadmap & Playbook (`_apps/web`)

Пошаговый план разработки рабочего Frontend MVP в [`_apps/web`](../_apps/web/AGENTS.md) на базе
[`@p2p/ui`](../_packages/ui/AGENTS.md) и OpenAPI-контрактов [`_apps/api`](../_apps/api/AGENTS.md)
для сквозного сценария: **пользователь сканирует QR-код и создаёт заявку -> трейдер принимает её из
пула, оплачивает QR и загружает PDF-чек**.

---

## 0. Исходное состояние и доступные строительные блоки

- **Маршруты Next.js 16:** [`_apps/web/app/[locale]/`](../_apps/web/app/%5Blocale%5D/layout.tsx)
  (`/`, `/auth`, `/user`, `/trader`, `/wallet`, `/admin`) с редиректом локали в
  [`proxy.ts`](../_apps/web/proxy.ts);
- **Глобальные провайдеры:**
  [`AuthProvider`, `I18nProvider`, `QueryProvider`, `ThemeProvider`](../_apps/web/src/app/providers/index.ts);
- **Сетевой слой и Orval-хуки:**
  [`_apps/web/src/shared/api/mutator.ts`](../_apps/web/src/shared/api/mutator.ts) (автоматический
  `Authorization`, `X-Trader-Key`, `Idempotency-Key`, auto-refresh через `/v1/auth/refresh`) и
  автогенерируемые хуки в
  [`_apps/web/generated/endpoints/`](../_apps/web/generated/endpoints/index.ts);
- **Утилиты:** [`generateQrMatrix`](../_apps/web/src/shared/lib/qr.ts),
  [`useDebouncedValue`, `useThrottledCallback`](../_apps/web/src/shared/lib/timing.ts);
- **UI-компоненты:** [`_packages/ui/src/index.ts`](../_packages/ui/src/index.ts) (`Button`, `Card`,
  `GlassPanel`, `Dialog`, `Tabs`, `Select`, `Switch`, `Table`, `Input`, `Label`, `Badge`, `Alert`,
  `Skeleton`, `Toaster` и др.).

### Канонические статусы ордера (`OrderStatus` в `p2p_domain.enums`)

UI обязан поддерживать все значения `OrderStatus`: `created` -> `processing` -> `awaiting_receipt`
-> `paid` (плюс ветки `on_hold`, `expired`, `canceled`, `dispute`).

---

## Этап 1. Каркас приложения, навигация и аутентификация

**Цель:** пользователь и трейдер могут зарегистрироваться, войти в систему, восстановить сессию и
переключаться между ролями.

- **Слой `widgets/` (`app-shell`):**
  - Единая шапка/навигация с переходом на `/[locale]/user`, `/[locale]/trader`, `/[locale]/wallet`;
  - Переключатель языка (`ru` / `en`) с обновлением URL-префикса;
  - Отображение текущего состояния авторизации (`useAuth`) и кнопка `logout()`.
  - Подключение в [`_apps/web/app/[locale]/layout.tsx`](../_apps/web/app/%5Blocale%5D/layout.tsx).
- **Слой `features/auth-guard`:**
  - Клиентская защита страниц `/user`, `/trader`, `/wallet` с редиректом на `/[locale]/auth` при
    отсутствии `accessToken` (без hydration mismatch — опираться на `useAuth()` /
    `useSyncExternalStore`).
- **Страница `/auth` (`views/auth`):**
  - Вход: `useLoginUserV1AuthLoginPost` (`POST /v1/auth/login`), вход трейдера:
    `useTraderLoginV1AuthTokenTraderPost` (`POST /v1/auth/token/trader`);
  - Регистрация: `useRegisterUserV1AuthRegisterPost` (`POST /v1/auth/register`, с выбором роли
    `user` или `trader`);
  - Сохранение `access_token` и `refresh_token` в `useAuth().setTokens(...)` (и `trader_key` при
    необходимости через `setTraderKey(...)`).

**Критерий готовности этапа 1:** вход и регистрация работают end-to-end; обновление страницы
сохраняет сессию, неавторизованный доступ к `/user` или `/trader` перенаправляет на `/auth`.

---

## Этап 2. Кошелёк и пополнение баланса (`/wallet`)

**Цель:** у пользователя есть баланс `USDT` для создания заявки, а у трейдера — доступный баланс для
блокировки эскроу при принятии заявки.

- **Страница `/wallet` (`views/wallet` + `features/wallet-*`):**
  - Отображение `available_usdt` и `frozen_usdt` через `useGetWalletBalancesV1WalletBalanceGet`
    (`GET /v1/wallet/balance`, тип `WalletBalanceResponse`);
  - Получение адреса депозита TRC-20: `useGetOrCreateDepositAddressV1WalletDepositAddressPost`
    (`POST /v1/wallet/deposit/address`) и рендер QR через `generateQrMatrix`;
  - Для MVP-тестирования: форма/кнопка симуляции депозита через
    `useSimulateWalletDepositV1WalletDepositSimulatePost` (`POST /v1/wallet/deposit/simulate`) с
    инвалидацией запроса баланса;
  - История выводов: `useGetWalletWithdrawalsV1WalletWithdrawalsGet`.

**Критерий готовности этапа 2:** после симуляции пополнения пользователь и трейдер видят обновлённый
`available_usdt` (форматированный строкой без float-искажений).

---

## Этап 3. Поток Пользователя: сканирование QR и создание ордера (`/user`)

**Цель:** пользователь сканирует/загружает/вставляет QR-код СБП/ГОСТ, получает квоту в `USDT` и
отслеживает статус оплаты.

- **Компонент сканера QR (`features/qr-scanner`):**
  - Сканирование с камеры (нативный `BarcodeDetector` с fallback-библиотекой вроде `jsqr` /
    `html5-qrcode` для Safari и десктопа);
  - Распознавание QR из загруженного изображения (скриншот/фото);
  - Текстовое поле для ручной вставки `qr_payload` (`https://qr.nspk.ru/...` или `ST00012|...`).
- **Парсинг и расчёт квоты:**
  - При получении `qr_payload` вызов `useParseQrV1UserOrdersParseQrPost`
    (`POST /v1/user/orders/parse-qr` -> `ParseQrResponse`: `amount_rub`, `merchant_name`,
    `bank_name`, `payment_purpose`, `qr_hash`);
  - Если сумма в QR не зафиксирована — ввод `amount_rub` строкой (`"1500.00"`), затем расчёт квоты
    через `useEstimateOrderV1UserOrdersEstimatePost` (`POST /v1/user/orders/estimate` ->
    `rate_locked`, `amount_usdt`, `service_fee_usdt`, `total_user_usdt`).
- **Создание и трекинг ордеров (`entities/order` + `views/user`):**
  - Создание ордера: `useCreateOrderEndpointV1UserOrdersPost` (`POST /v1/user/orders`, тело
    `CreateUserOrderRequest`: `{ qr_payload, amount_rub }`);
  - Список заявок и автополлинг активной заявки: `useListOrdersEndpointV1UserOrdersGet` и
    `useGetOrderEndpointV1UserOrdersOrderIdGet` (`refetchInterval` для нефинальных статусов
    `created`, `processing`, `awaiting_receipt`, `on_hold`, `dispute`);
  - Отображение прогресса FSM, таймера до `expires_at`, ссылки на чек `receipt_url` после перехода в
    `paid` и кнопки отмены `useCancelOrderEndpointV1UserOrdersOrderIdCancelPost` для статуса
    `created`.

**Критерий готовности этапа 3:** пользователь может отсканировать или вставить QR-строку, увидеть
расчёт в `USDT`, создать заявку и видеть её в статусе `created` с корректным таймером.

---

## Этап 4. Поток Трейдера: пул заявок, оплата QR и загрузка PDF-чека (`/trader`)

**Цель:** трейдер выходит на смену, забирает заявку из пула, оплачивает QR-код в банке и загружает
PDF-чек, переводя заявку в `paid`.

- **Профиль, смена и банки (`views/trader` + `features/trader-banks`):**
  - Загрузка профиля: `useGetTraderProfileV1TraderMeGet` (`GET /v1/trader/me`);
  - Переключатель смены On/Off: `useToggleTraderShiftV1TraderShiftPost` (`POST /v1/trader/shift`,
    при необходимости с `min_order_rub` / `max_order_rub`);
  - Просмотр и добавление банков: `useGetTraderBanksV1TraderBanksGet`,
    `useSaveTraderBankV1TraderBanksPost`.
- **Пул доступных заявок (Orderbook):**
  - Поллинг пула каждые 3–5 секунд: `useGetOrderPoolV1TraderOrdersPoolGet`
    (`GET /v1/trader/orders/pool`);
  - Кнопка «Принять заявку»: `useAcceptPoolOrderV1TraderOrdersOrderIdAcceptPost`
    (`POST /v1/trader/orders/{order_id}/accept`) — переводит ордер в `processing` и замораживает
    эскроу трейдера.
- **Активная оплата QR и отправка чека:**
  - Список своих заявок: `useGetMyOrdersV1TraderOrdersGet` (`GET /v1/trader/orders`);
  - Получение QR-реквизитов для оплаты: `useGetTraderOrderQrV1TraderOrdersOrderIdQrGet`
    (`GET /v1/trader/orders/{order_id}/qr` -> `TraderOrderQrResponse`: `qr_payload`, `deep_link`,
    `amount_rub`, `expires_at`):
    - Отрисовка QR-кода через `generateQrMatrix` для сканирования камерой банковского приложения;
    - Кнопка открытия `deep_link` и кнопка копирования `qr_payload` и `amount_rub`.
  - Подтверждение платежа («Я оплатил / Жду чек»):
    `useConfirmIPaidV1TraderOrdersOrderIdConfirmPaymentPost`
    (`POST /v1/trader/orders/{order_id}/confirm-payment`) — переводит заявку в `awaiting_receipt`,
    защищая от re-route;
  - Загрузка PDF-чека (`multipart/form-data`):
    `useUploadOrderReceiptV1TraderOrdersOrderIdReceiptPost`
    (`POST /v1/trader/orders/{order_id}/receipt` с файлом `.pdf`) — запускает автоверификацию и
    расчёт (`paid`);
  - Кнопка отмены до оплаты: `useCancelAcceptedOrderV1TraderOrdersOrderIdCancelPost`.

**Критерий готовности этапа 4:** трейдер включает смену, принимает заявку пользователя, видит QR и
`deep_link`, нажимает «Я оплатил», загружает валидный PDF-чек — и заявка у обоих участников
переходит в статус `paid`.

---

## Этап 5. Обработка ошибок, fallback на споры и E2E-проверка

1. **Унифицированный разбор ошибок API (`ErrorEnvelope`):**
   - Понятные локализованные сообщения в UI (`Toaster` / `Alert`) для `409 QR_DUPLICATE`,
     `409 INSUFFICIENT_BALANCE`, `409 INVALID_ORDER_STATE`, `422 QR_INVALID_FORMAT`,
     `422 QR_TTL_TOO_LOW`, `422 QR_AMOUNT_MISMATCH`.
2. **Минимальный поток спора (на случай отклонения автоверификации чека):**
   - Открытие спора пользователем (`useDisputeOrderEndpointV1UserOrdersOrderIdDisputePost`) и
     трейдером (`useCreateTraderDisputeV1TraderOrdersOrderIdDisputePost`), просмотр сообщений спора.
3. **Тесты (Unit + E2E):**
   - Unit-тесты (Vitest) для QR-парсинга/валидации форм, форматирования сумм и переходов карточек;
   - E2E-сценарий в
     [`_apps/web/e2e/critical-flows.spec.ts`](../_apps/web/e2e/critical-flows.spec.ts): обновить под
     актуальную разметку и покрыть сквозной цикл
     `login -> deposit -> parse-qr & create order -> trader accept & qr view & confirm-payment & receipt upload -> paid`.

### Команды проверки после каждого этапа

```sh
pnpm exec oxfmt --check _apps/web
pnpm exec oxlint _apps/web
./_apps/web/node_modules/.bin/tsc -p _apps/web/tsconfig.json --noEmit
pnpm --filter web test
pnpm --filter web build
pnpm --filter web test:e2e
```
