# Действующий режим — уровни без стоимости и таймеров (2026-10-02)

Выпуск использует установленный каталог `levels-20261002-b5a7630b959694b7acaf83db`
и прогресс `Σ(завершённый уровень × копии) / Σ(максимум текущей TH/BH × копии)`.
Снаряжение и помощники исключены. Расчёты стоимости, ETA, скидок и числа
строителей удалены из runtime и меню. Исторические даты наблюдений сохраняются;
они не являются прогнозом. Источник максимумов закреплён на 2026-09-08;
неизвестные/неполные данные явно препятствуют подтверждению full.

Ниже сохранён журнал прежних этапов. Указанные там отменённые требования и
отсутствие старого каталога не описывают текущую сборку. Текущий статус:
[village-progress-implementation-status.md](village-progress-implementation-status.md).

# Матрица приёмки: незавершённый personal release

Актуализация head13: canonical adapter/forecast, private category navigation,
persisted completed intervals/month/category totals, hall/full V1 episodes,
bounded per-version calculation catch-up и partial supported API-level projection
реализованы. Versioned API-only observed/high-water history сохраняется атомарно
с API facts, не складывается с export totals. Mapping helpers разрешён по pinned
publisher contract; duration/часть специальных mechanics/complete runtime catalogue
и scoped discount integration ещё не закрыты. Таблица ниже — историческая матрица
head11; актуальный построчный статус: village-progress-implementation-status.md.
792 passed без skips, Python3.12.14/PostgreSQL16, app statement88.28%/combined86.18%,
Mypy61 и alembic check успешны. Restore drill full rows/sequences и private
canonical/API history/default-ID writes после восстановления проходят.
Это не acceptance нового extracted production archive: он ещё не собран.

| Требование | Реализация | Проверка | Приёмка |
|---|---|---|---|
| F01 валюты Home/Builder | Единая currency_name до векторов альтернатив; incompatible→unknown | Неизменённая независимая регрессия; все3 encodings,0, namespace/incompatible cases | Закрыто на уровне research adapter, не игровых правил |
| F02 content identity | Manifestv2: full revision + canonical path/size/SHA каждого файла и feed; full folder digest; atomic stage→validate→rename | Независимая регрессия, changed path/bytes/revision, concurrent saves, interrupted fsync, collision/partial target; legacy read | Закрыто, исторический v1 не переписан |
| F03 flags | Literal bool для approval/scope/state/job и private actor flags | Все8 независимых regressions + parameterized invalid types | Закрыто как hardening; approval runtime version ещё не существует |
| Private ownership | Existing service + shared authorized_session reused | Original PostgreSQL ownership suite + импорт/revoke/view tests | Backend закрыт; live Telegram flow не закрыт |
| Preview/confirm | Persisted TTL/nonce/hash/generation + opt-in private text/file FSM | Rollback/retry/concurrent/expiry + actual Dispatcher restart/cancel/tagless confirmation | Implemented, live pending |
| Observation provenance | Raw/gameplay/import hashes, capture≠received; all raw gameplay categories/unknown IDs | Same state newer date refresh; duplicate/stale/equal-date/unknown-time; partial merge | Export facts закрыты; API source merge pending |
| History persistence / IH01 | Immutable DB facts + revisioned capture-order chronology + calendar read service | Late lower/upper refinement, conflicts, month/DST/December; PostgreSQL rollback/retry | Implemented observed model; canonical milestone history/hall episodes blocked |
| IH02/IH03 quality/undated | Server-derived quality DTO/facade, selected/fallback observations, unknown totals | Undated first import, selected conflicts, old capture/no rollback, foreign denial | Implemented; not approved catalogue/state adapter |
| IH04 lifecycle | TTL cleanup100, catch-up5×10, durable fairness reservation, finite gates | PostgreSQL cleanup/source immutability, failure job/cursor retry, timeout/unlink | Implemented; large-scale load/query-plan evidence still pending |
| Catalogue all categories | Research ledger/snapshots; no approved runtime catalogue | Unknown/alias/branch/cost disagreements preserved | Блокировано data proof; equipment-only exclusion сохранено |
| Real count progress/cost/discounts | Existing canonical-input primitives only | Synthetic oracles не выдаются за реальные prices | Не закрыто |
| Real DAG/ETA | Generic forecast: integer discounts, alternatives/paid active jobs, critical-path/workload bounds, feasible timeline oracle | Synthetic per-transition/DAG/10k chain tests | Canonical game adapter/rules не закрыты |
| Personal UI/render | Opt-in main wiring/private router, object/month/TH-BH pages, preferences, offline Pillow/NotoSans | Actual Dispatcher/FSM/errors/owner isolation, enabled/disabled startup, actual PNG visual QA | Observed UI implemented; exact game cards blocked by catalogue; live pending |
| Official limited auto-sync | Separate player projection/durable bounded scheduler, manual refresh and API read pages | User-supplied official response/schema; HTTP mocks and PostgreSQL races | Backend реализован; canonical merge/live не закрыты |
| Military isolation | Only4 old app integration files changed: main/config/handlers/keyboards; military services and01–09 not rewritten | Full old suite, no military writes;38/42 archived files byte-identical | Local invariants checked; no production deployment |
| Restore | Full-row/sequences for all tables, nonempty synthetic imports/history, separate recovered writes | restore_drill + check_village_restore | Backend проверка; archive/live pending |
| Release/archive | r3 hash unchanged, новый archive не выпущен | Нет extracted new archive run | Не закрыто |

Точность блокируют оставшиеся ledger поля: numeric helper mapping93000002,
troop target-level semantics, counts/unlocks/caps/prerequisites/special branches и
effective game patch/usage разрешение полного набора. Эти вопросы не являются
основанием отказаться от UI/renderer/сохраняемых настроек и других независимых этапов.
Работа добавила actual observed UI/renderer/settings и новую chronology, но не объявляет
full implementation done. Builders/timezone имеют кнопочный черновик/подтверждение;
advanced legacy JSON сохранён. Это не законченная
настройка всех игровых очередей/helpers/events. Canonical game history не подменяется
API profile или наблюдениями. Production archive не выпускается.

Историческое уточнение владельца от1 октября (superseded выбором первичного
Supercell source, см. ledger): Inferno4→5Gold4200000/5days и HeroHall1
Elixir800000/1day записаны как owner_reported. Эти два расхождения сняты на уровне
конкретных полей, не превращая остальные уровни или весь catalogue в approved.
