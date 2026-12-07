# Сохраняемый импорт и наблюдаемая история

Workflow подключён к opt-in private Telegram UI, но не является полным калькулятором.
Миграции09/10 additive; applied migrations01–09 не переписываются.

`ImportService.preview` использует существующий ownership gate, вызывает bounded parser
и сохраняет временный preview. Итоговые observations/projections/history не меняются.
Один PENDING preview на link; новый preview отменяет предыдущий. TTL10 минут, nonce32hex,
actor/account/generation проверяются в PostgreSQL, gameplay hash проверяется при confirm.
Отсутствующий export tag требует отдельного literal `confirm_identity=True`: экспорт всё
равно остаётся предоставленным владельцем снимком, а не доказательством владения.

Confirm в одной transaction под account advisory lock сохраняет observation, состояния
всех присутствующих разделов и интервалы семантических изменений. Этот же gate использует
unlink. Crash откатывает все записи; повтор nonce возвращает тот же observation ID.
Предыдущий временный payload после confirm/cancel/unlink очищается. До подключения
фонового обслуживания expired rows очищаются пачкой100 при новом preview; при включённом
flag отдельный job также удаляет ≤100 expired previews раз в60s. DONE receipts имеют
тот же10min deadline; затем повторный upload дедуплицируется immutable import key.

Account history не содержит идентичность владельца или его preferences. Новый verified
owner получает игровые facts, не чужие archived link settings. Read services держат
ownership gate до завершения caller render/send; caller обязан ограничить время выдачи.
Ни один сервис не вызывает военные API, recommendations, Excel или outbox.

Таблицы:

- `village_import_previews`: bounded JSON, nonce/link/generation/TTL/status, raw hash;
- `village_observations`: принятые parser records/details/extra, raw/gameplay hashes,
  capture и received times отдельно, уникальный account/import key;
- `village_section_states`: последняя датированная observation и monotonic revision
  отдельно для каждого присутствующего раздела;
- `village_state_changes`: immutable через сервис факты изменения раздела в интервале
  `(старое наблюдение, новое наблюдение]`, before/after и ссылка на observation.

Все equipment/unknown IDs сохраняются. Это **не canonical catalogue projection**:
отсутствуют подтверждённые prices/caps/steps. `state_change` не означает выполненный
upgrade. Countdown/cooldown и перегруппировка одинаковых copies сами не создают change.
Unknown capture сохраняется как observation, но не заменяет dated projection и не
создаёт историческую игровую дату. Старый capture не откатывает более новый. Равное время
с иными данными сохраняется как observation без last-writer-wins replacement.
Отсутствующий раздел не удаляет старые facts; пустой явно присутствующий раздел известен.
Нельзя выдавать смесь разных capture/hall generations за согласованный полный snapshot.

Gameplay hash и capture time образуют idempotency identity. То же состояние при новой
capture date обновляет freshness, не дублирует change. Exact repeat capture/gameplay
дедуплицируется. При неизвестной capture identity включает received time: не притворяется
достоверным повторным наблюдением игры.

`HistoryService.month` — read-only bounded pagination25. IANA timezone определяет
календарные границы; оригинальные UTC timestamps неизменны. Интервал через границу месяца
показывается как uncertain в пересекаемых месяцах, confirmation month выделен отдельно.
Недатированные observations считаются отдельно и не назначаются в исторический месяц.
Completed canonical milestone count сейчас `None`, не0: утверждённого адаптера ещё нет.

Backup/restore seed включает непустые новые JSON/projections/intervals/previews; full rows
и все serial sequences сравниваются. В отдельной восстановленной write-copy сервис создаёт
новые observations/default IDs и changes, повторяет confirm/view и отзывает доступ.

Migration10 добавляет append-only points/revisions, derived intervals и catch-up cursors.
Поздний снимок пересчитывает соседние интервалы затронутого account/section/capture;
предыдущие derived versions остаются inactive, raw audit facts неизменны. Same-state late
fact уточняет bounds без выдуманного upgrade. Equal-time conflict сохраняет unresolved
branch. Legacy09 facts индексируются bounded job, pending отображается в facade/history.
Undated observation доступна владельцу (по умолчанию fallback, если нет dated state);
capture никогда не подменяется received. Selected observations также показывают conflicts.

Остаток: canonical catalogue adapter, hall episodes/full revisions, game milestone
monthly aggregates и limited API merge/sync. Preview/confirm/FSM, TTL cleanup и
наблюдаемый личный интерфейс реализованы, см. village-progress-ui.md.
Эта реализация их не подменяет и не разрешает exact/full на неподтверждённых данных.
