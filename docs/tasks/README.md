# Engineering Tasks Registry

Реестр задач разработки платформы P2P-процессинга по QR-кодам (СБП / НСПК). Каждая крупная итерация
или фича фиксируется отдельным документом в подкаталоге с описанием архитектурных решений,
финансовых инвариантов, реализованных эндпоинтов и результатов проверок.

**Связанные документы:**

- [AGENTS.md](../../AGENTS.md) — корневая инструкция для AI-агентов;
- [docs/STYLEGUIDE.md](../STYLEGUIDE.md) — Zero-Tolerance правила и стандарты кода;
- [docs/ARCHITECTURE.md](../ARCHITECTURE.md) — функциональная структура и границы релизов (`[MVP]`,
  `[V2]`, `[V3]`);
- [docs/STATE_MACHINE.md](../STATE_MACHINE.md) — конечный автомат ордера и эффекты;
- [docs/DATA_MODEL.md](../DATA_MODEL.md) — схема БД и проводки Double-Entry Ledger;
- [docs/API_CONTRACTS.md](../API_CONTRACTS.md) — контракты Merchant API;
- [docs/adr/README.md](../adr/README.md) — журнал архитектурных решений (ADR).

---

## Реестр задач

| ID       | Задача                                                                                                                                           | Релиз   | Статус                      | Документация                                                           |
| :------- | :----------------------------------------------------------------------------------------------------------------------------------------------- | :------ | :-------------------------- | :--------------------------------------------------------------------- |
| `01-mvp` | Полная реализация MVP платформы P2P-процессинга (Core Flow, Double-Entry Ledger, Merchant Portal, Trader Workspace, Dispute Center, Timers & S3) | `[MVP]` | Verified / Ready for Review | [01-mvp/README.md](./01-mvp/README.md) ([Бэклог](./01-mvp/BACKLOG.md)) |
