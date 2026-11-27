# P2P Processing Platform — API & Webhook Contracts

Контракты Merchant API (`[MVP]`), правила аутентификации, формат ошибок, идемпотентность и схема
доставки webhooks.

**Связанные документы:**

- [AGENTS.md](../AGENTS.md) — карта репозитория, команды проверки и порядок работы агента;
- [STYLEGUIDE.md](./STYLEGUIDE.md) — критические инварианты и стандарты разработки;
- [ARCHITECTURE.md](./ARCHITECTURE.md) — продуктовые сценарии шлюза мерчанта;
- [STATE_MACHINE.md](./STATE_MACHINE.md) — статусы ордера и моменты генерации событий;
- [DATA_MODEL.md](./DATA_MODEL.md) — хранение `merchant_order_id`, `qr_hash` и сумм.

---

## 1. Аутентификация и подпись запросов (`[MVP]`)

Каждый запрос к Merchant API обязан содержать заголовки:

- `X-Api-Key`: публичный ключ мерчанта;
- `X-Signature`: `HMAC-SHA256` в формате hex lowercase от **сырого тела запроса**
  (`raw request body`) с использованием секретного ключа мерчанта (для `GET`-запросов без тела
  подписывается пустая строка `""`, без модификации байтов тела парсером).

**Правила безопасности:**

- Подпись проверяется **до** десериализации и бизнес-обработки;
- Сравнение подписей выполняется в constant-time (`hmac.compare_digest`);
- При невалидном ключе или подписи возвращается `401 Unauthorized`;
- Секрет мерчанта и значения заголовков `X-Signature` / `X-Api-Key` (кроме маскированного префикса)
  никогда не попадают в логи.

---

## 2. Формат денежных значений и ошибок

- Все денежные суммы и курсы в JSON передаются **строкой** (`"1500.00"`, `"16.216216"`,
  `"92.500000"`). Передача float-литералов запрещена.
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

| HTTP | `error.code`           | Условие                                                                                 |
| ---- | ---------------------- | --------------------------------------------------------------------------------------- |
| 400  | `INVALID_PAYLOAD`      | Некорректный JSON или нарушение валидации полей                                         |
| 401  | `UNAUTHORIZED`         | Отсутствует или неверен `X-Api-Key` / `X-Signature`                                     |
| 404  | `ORDER_NOT_FOUND`      | Ордер не найден или не принадлежит текущему мерчанту                                    |
| 409  | `QR_DUPLICATE`         | Совпадение `SHA-256` хэша нормализованного QR с существующим в базе                     |
| 409  | `IDEMPOTENCY_CONFLICT` | Тот же `merchant_order_id` передан с другими параметрами (`amount`/QR)                  |
| 409  | `INVALID_ORDER_STATE`  | Недопустимая операция для текущего статуса (см. [STATE_MACHINE.md](./STATE_MACHINE.md)) |
| 422  | `QR_INVALID_FORMAT`    | QR не соответствует `https://qr.nspk.ru/` или ГОСТ Р 56042-2014                         |
| 422  | `QR_AMOUNT_MISMATCH`   | Сумма в payload QR не совпадает с `amount_rub`                                          |
| 422  | `QR_TTL_TOO_LOW`       | Остаточный срок жизни динамического QR `< 120` секунд                                   |
| 503  | `MAINTENANCE_MODE`     | Активен флаг `system:maintenance_mode` в Redis (только для создания)                    |

---

## 3. Эндпоинты Merchant API (`[MVP]`)

### `POST /v1/orders/create`

Создает новую заявку на оплату QR-кода или возвращает существующую при идемпотентном повторе.

**Проверка режима обслуживания:** при `system:maintenance_mode == "1"` в Redis возвращает `503`
(`MAINTENANCE_MODE`).

**Запрос:**

```json
{
  "merchant_order_id": "m-ord-10045",
  "amount_rub": "5000.00",
  "qr_payload": "https://qr.nspk.ru/AD1000...",
  "webhook_url": "https://merchant.example.com/webhooks/p2p"
}
```

**Ответ `201 Created` (новый ордер) или `200 OK` (идемпотентный повтор
`(merchant_id, merchant_order_id)` с теми же параметрами):**

```json
{
  "order_id": "9d8a2c44-...",
  "merchant_order_id": "m-ord-10045",
  "status": "created",
  "amount_rub": "5000.00",
  "amount_usdt": "54.054054",
  "rate_locked": "92.500000",
  "expires_at": "2026-11-28T00:10:00Z"
}
```

### `GET /v1/orders/{id}`

Возвращает актуальный статус и финансовые параметры ордера, принадлежащего текущему мерчанту. Поле
`receipt_url` равно `null` до перехода ордера в статус `paid`; после верификации чека содержит
временную подписанную ссылку (или защищенный endpoint скачивания), формируемую по `storage_key` из
`receipts` ([DATA_MODEL.md](./DATA_MODEL.md)).

**Ответ `200 OK`:**

```json
{
  "order_id": "9d8a2c44-...",
  "merchant_order_id": "m-ord-10045",
  "status": "paid",
  "amount_rub": "5000.00",
  "amount_usdt": "54.054054",
  "rate_locked": "92.500000",
  "receipt_url": "https://...",
  "updated_at": "2026-11-28T00:04:12Z"
}
```

### `POST /v1/orders/{id}/dispute`

Программно открывает апелляцию со стороны мерчанта с передачей данных/чека от клиента (см.
[STATE_MACHINE.md](./STATE_MACHINE.md)). Для ордеров в статусе `expired` допустимо только при
наличии назначенного трейдера (`trader_id IS NOT NULL`), иначе возвращается
`409 INVALID_ORDER_STATE`.

**Запрос:**

```json
{
  "reason": "Client paid QR, status expired",
  "evidence_url": "https://merchant.example.com/evidence/10045.pdf",
  "comment": "Payment confirmed by client bank"
}
```

**Ответ `201 Created` (новый диспут) или `200 OK` (идемпотентный повтор при уже открытом споре с тем
же payload):**

```json
{
  "dispute_id": "4e12a9b0-...",
  "order_id": "9d8a2c44-...",
  "status": "dispute",
  "reason": "Client paid QR, status expired",
  "evidence_url": "https://merchant.example.com/evidence/10045.pdf",
  "created_at": "2026-11-28T00:12:00Z"
}
```

---

## 4. Контракт Webhooks (`[MVP]`)

- **Доставка:** асинхронно через очередь задач при любом значимом переходе статуса ордера.
- **Retry Policy:** экспоненциальный backoff с интервалами `5с`, `30с`, `2м`, `10м`, `1ч` до
  получения ответа HTTP `2xx` от сервера мерчанта.
- **Безопасность:** запрос подписывается заголовком `X-Signature` (`HMAC-SHA256` от raw JSON body
  секретом мерчанта), чтобы мерчант мог проверить подлинность уведомления.
- **Идемпотентность на стороне мерчанта:** каждое событие содержит `event_id`, `order_id` и
  `status`; повторная доставка того же `event_id` при сетевых таймаутах не должна приводить к
  повторному зачислению на стороне мерчанта.

**Пример тела Webhook (`POST` на `webhook_url`):**

```json
{
  "event_id": "evt-3b11...",
  "event_type": "order.status_changed",
  "order_id": "9d8a2c44-...",
  "merchant_order_id": "m-ord-10045",
  "status": "paid",
  "amount_rub": "5000.00",
  "amount_usdt": "54.054054",
  "rate_locked": "92.500000",
  "receipt_url": "https://...",
  "occurred_at": "2026-11-28T00:04:12Z"
}
```
