# Актуальное изменение требований — 2026-10-02

Текущий выпуск: levels-r2 / schema20261002_14. L01–L03 исправлены;
совместимость архивных сводок и реконструкция API-memory описаны в
[village-levels-r2.md](village-levels-r2.md). Ниже сохранены прошлые этапы.

Пользователь отменил расчёт стоимости, времени/ETA и учёт помощников.
Текущая метрика: `Σ(current_level × copies) / Σ(max_at_current_TH_BH × copies)`.
Начатые уровни не считаются завершёнными. Снаряжение и помощники исключены;
сырые экспорты, прежние настройки и неизменяемая история сохраняются.
Поглощённые здания сохраняются в исторических событиях, но не считаются
физическими зданиями в текущем проценте. Сезонные уровни показываются отдельно.

Удалены runtime-модули forecast/discount_policy, планировщик, суммирование
стоимости и сценарные UI/FSM. В интерфейсе остаётся настройка календарного
часового пояса. Старые подписанные callback-кнопки не запускают удалённые
функции. Удалённые реализации/тесты доступны в локальных резервных архивах
outputs/village-*-before-*-20261002.tar.gz; в production они не включаются.

Ниже — исторические записи разработки. Их требования к стоимости, скидкам,
ETA и помощникам **отменены пользователем**, а не являются блокерами релиза.
Каталог включён в сборку; итоговая проверка выпуска фиксируется отдельно от исторических записей ниже.

# Прокачка — фактический статус этапов

## Текущий незавершённый этап — 2026-10-02

Найдены и закреплены первичные числовые CSV Supercell по публичному asset hash
`edaa611bbb095ac871fc3a692ae1a3251b5f2843`, Last-Modified 2026-09-08.
17 основных таблиц и 3 дополнительные специальные таблицы сохранены как research
с оригинальными контейнерами, декодированными байтами и SHA-256. Подпись контейнера
криптографически не проверена; этот факт и отсутствие гарантии последнего патча
не скрываются. Эти raw snapshots не предназначены для production archive.

Offline compiler теперь принимает `--primary-buildings SNAPSHOT` и переносит
target-level цены/время обычных зданий, поуровневую альтернативную оплату стен,
ловушки и six explicit weapon phases; research prices берутся из **предыдущей**
строки уровня, laboratory requirement — из **текущей**. Пустая цена/полностью
пустой таймер не становятся нулём. Currency Gold2/Elixir2 не смешиваются с Home.
Пять обычных Builder's Huts имеют ordinal Gem acquisitions из globals; defence
levels остаются отдельными. Восстановлена явная модель B.O.T.O 1000047; её
междеревенское условие получения пока остаётся видимым ограничением.

Последний draft: `outputs/canonical-candidate-bob-entitlement-20261002.json`,
221 definitions, `candidate-5bcfcbd23439ccfe59a0a487`. Coverage всё ещё false:
counts/merge lineage/seasonal scope/часть специальных prerequisites и скидочных
правил ещё проверяются. Число definitions и краткий список compiler gaps не
являются доказательством полноты. Runtime approved catalogue ещё не установлен.

Владелец выбрал первичные значения Supercell вместо прежних сообщений:
Inferno target5 = 4 000 000 gold/3d; Hero Hall target1 = 30 000 elixir/1h.
Исторические решения сохранены в ledger как superseded. Helper upgrade duration
подтверждён владельцем как instantaneous; работа/cooldown не считаются upgrade.
Scoped discount buttons/draft/save, обе деревни, отдельные cost/time параметры и
owner timezone уже реализованы; reviewed game policy JSON ещё не выпущен.

Общий промежуточный Python3.12.14/PostgreSQL прогон: **964 passed, 0 skipped**,
83.39s. Ruff, mypy (66 source files), `alembic check` прошли. Coverage:
`outputs/verification-canonical-20261001/coverage-detail-history-20261002.json`.
После этого отдельные 51 source-contract tests проверили нормализацию одинаковых
facility prerequisites; изменение compiler требует включения в следующий полный
release-прогон. Это не acceptance готового архива: свежий production build,
critical coverage и extracted archive acceptance ещё впереди.

Более поздний полный прогон: **987 passed, 0 skipped**, 83.72s,
`outputs/verification-canonical-20261001/coverage-hall-camps-20261002.json`.
Ruff прошёл. Первая команда mypy ошибочно ссылалась на несуществующий файл
`restore_village_fixture.py`; повторная команда проверила app и три primary
адаптера: 65 source files, успешно. `alembic check` повторно чистый.
Следующие availability/BH6 изменения проверены отдельным прогоном **151 passed**;
они требуют нового полного прогона перед release acceptance.

Следующий полный прогон до worker/SC изменений: **995 passed**, coverage
`coverage-primary-counts-stage-20261002.json`, app statement 89.00%, combined 87.15%.
После schema v4: **1056 passed, 2 failed** (84.54s). Он выявил, что intrinsic
Master Builder capacity нельзя назначать непроверенному generic gear-up, и
старый source compiler должен сохранять cross-village review warning до
primary normalization. Исправлены обе причины; **146 targeted tests passed**.
Прогон после исправления обязан пройти целиком; прежний failed run не является
release acceptance. Coverage этого failed run сохранён, не скрыт:
`coverage-worker-sc-20261002.json`.

Дополнительные закрытые изменения:

- Canonical schema v4: явные проверяемые mechanics (`gear_up`, `boto`, `bob`,
  `bob_hut`, `supercharge`); v1–v3 читаются без выдумывания новых условий.
  Фактическое завершение gear-up/B.O.B/B.O.T.O признаётся напрямую. Для будущих
  действий нужен один согласованный export обеих деревень; API и разные даты
  не подменяют его. Конфликт внешней деревни проверен через PostgreSQL facade.
- Три GearUpCost/GearUpTime сверены по точному parent level/numeric counterpart;
  время переводится из минут, counterpart gate из zero-based значения. Builder
  activity не считается доказанно чужой занятостью. Manual capacities сохраняются.
- B.O.B objective levels бесплатные и мгновенные, не неиспользованные CSV цены.
  Все четыре задания проверяются независимо от порядка; наблюдение current level
  не заменяется автоматически на max. Планирование ещё невыполненных OR-задач
  и неопределённого освобождения Master Builder остаётся незавершённым.
- Supercharge depends on the SAME anonymous ordinary copy: matching by observed
  parent level, injective pairing and fixed binding across the branch. Another
  maxed defense cannot unlock a low-level copy's branch. Contradictory completed
  SC counters are excluded from history evidence. Versioned phase counters remain
  separate from unknown re-purchase entitlement: payable future price is unknown
  when the half-price reset rule cannot be proved, not falsely charged at full cost.
- Primary weapon references/whole level sequences are validated; old paid
  TH12–16 levels are not resurrected. Runtime ambiguous parent timers still do
  not credit a level or confirm a branch payment.

- Canonical schema v3: типизированные hall-scoped review limitations; v1/v2
  читаются без выдуманных метаданных. Неизвестная merge lineage начиная с TH16
  не блокирует ранние TH. Ограничения не выводятся из текста сообщений.
- August announcement TH18 для Builder's Hut/Monolith SC исправляет ровно эти
  поля primary CSV TH17; иные свойства/reset/half-price остаются проверяемыми.
- Camp ordinal prices/times из globals; первая Reinforcement Camp — бесплатный
  automatic BH6 unlock по официальному анонсу. Price arrays не становятся
  искусственными уровнями. Пропуски чисел остаются неизвестными.
- Primary availability: exact numeric ID/internal name → sparse count-change
  table, explicit hall identities; inheritance применяется только к count
  columns. Не применяется к blank prices/timers. Исправлены в том числе два
  storage slots, ошибочно доступные в прежнем feed уже на BH5 вместо BH6.
- BH6 automatic copies: Outpost, ресурсы, Archer Tower, десять стен. Бесплатно
  только получение этих экземпляров, не все новые копии/последующие уровни.
  При агрегатном экспорте подтверждённые automatic acquisitions учитываются
  раньше платных; недостаточное наблюдаемое количество не фабрикуется в history.
- Regression old immutable point without observed_progress + same-time new
  equivalent point подтверждает одинаковый semantic hash и отсутствие ложного
  конфликта; старый payload остаётся неизменным.

Закрытые изменения этого этапа:

- Builder heroes: начальный уровень — один бесплатный unlock, платится только
  алтарь; Battle Copter не получает вымышленных уровней 1–14/второй покупки.
  Получение требует единственной явной `HeroType`-связи; BH gate учитывает обе
  первичные зависимости, а не только ошибочно низкий gate алтаря.
- Guardians: export ID → pinned TID → primary guardian → `UpgradeData`.
  Три активных стража сверены; deprecated prototypes не становятся улучшениями.
  Logger blank Level corroborated by explicit publisher levels and primary
  `CharacterLevels`, не числовым ID из позиции строки.
- Builder Hall: собственный предыдущий hall читается из явно заполненного
  `CapitalHallLevel` первичной строки с нужным `BuildingLevel`, не из blank Home
  gate и не из индекса строки. Поздние Hero/Pet цены по-прежнему source-level.
- Entity unlock и позднее повышение одной facility свёрнуты в сильнейшее AND
  условие. Все 35 ложных pet prerequisite disagreements закрыты; это не удаление
  неизвестных условий или разрешение отсутствующих facilities.
- Crafted modules отдельно от permanent full, но сохраняются в карточках,
  объектах, базовых ценах/нагрузках. Активная/неизвестная сезонная работа не
  позволяет считать общего строителя свободным. Parent IDs проверяются.
  Crafting Station — неповышаемый сезонный контейнер, не покупка TH18. Официальный
  August phase TH11 corroborates module caps; end-date не выдуман.
- Детальный объект содержит цену/работу своей level/count группы; sibling groups
  не оплачиваются повторно. Active payment исключён только при подтверждении.
- Карточка компактна, максимум восемь категорий на странице; все страницы
  рендерятся до отправки, при ошибке есть text fallback. Повторный render/unlink
  best-effort удаляет только ID собственных ранее отправленных карточек в
  bounded owner/generation cache; restart/Telegram/saved copies ограничены явно.
- Месяц: actual first/last observations, completed/total и maxed-by-category.
  Optional metadata не меняет старые semantic hashes/даты и не переписывает
  immutable архив; missing/конфликтная сводка неизвестна, не ноль.

Full-row restore, ownership/revoke, sequences и новые default-ID writes снова
прошли на отдельной временной БД. Проверка запускает текущие исходники, не stale
scripts из прежнего test image. Временные restore databases удалены штатно.
Новые visual QA artifacts содержат только синтетическое состояние; личный
экспорт, имя/тег пользователя и его уровни не сохранялись в релизных файлах.

Ниже сохранены исторические этапы; их утверждения о неизвестной duration helpers,
отсутствии scoped buttons и прежних ценах superseded этим разделом.

Новый модуль **не готов к установке на VPS**. Релиз r3 и старые военные правила сохранены.
Актуальный development head13 добавляет canonical projection/forecast, сохраняемую
историю завершённых шагов/этапов TH/BH, catch-up по версиям каталога и поддерживаемые
API-уровни. Есть opt-in личный Telegram UI, категории, выбор сохранённого снимка,
кнопочные параметры и отдельное обновление official player profile;
исторические результаты ниже относятся к своим этапам, не к готовой полной функции.
Не перепутать observed UI с завершённым exact tracker. Текущий контракт интерфейса:
[village-progress-ui.md](village-progress-ui.md). Исторические записи ниже описывают
свою прежнюю стадию; актуальная матрица находится в начале этого файла.

| Требование | Реализация | Проверка | Live |
|---|---|---|---|
| Источники/настоящий export | data-contract + bounded parser | anonymized shape/negative/reorder tests | Пользователь предоставил обе деревни; не API |
| Обычный user без военных ролей | users/accounts/links + private router/main wiring | Actual Dispatcher + PostgreSQL; no military writes | Не проверен настоящий Telegram |
| Единственный активный владелец | partial unique index + serialized service | PostgreSQL race/direct constraint | Нет |
| Token no persistence, TTL/cancel/rate | verification adapter + ownership flows | HTTP contract mocks + PostgreSQL | Нет |
| Private/revoke/callback scope | gate + signed callbacks + runtime FSM | actor/generation/foreign/group/restart/cancel tests | Нет live |
| Новые миграции после 07 | 08 ownership,09 import,10 chronology,11 profile,12 canonical points/intervals,13 calculation cursor | Fresh, populated07→head13, metadata, restore | Production не трогали |
| Каталог всех permanent categories | **не реализован production-каталог** | Найден pinned MIT candidate; нужен completeness/mechanics audit | Нет |
| Сохраняемый импорт | Service + Telegram text/file preview/confirm | PostgreSQL rollback/retry/concurrency/revoke + actual FSM restart | Нет live |
| Progress/cost/DAG/history | Canonical adapter + forecast, copy-weighted milestones, ordinal acquisition, exclusive crafted locks, versioned completed/month/hall history | Hand-calculated oracles + PostgreSQL late/conflict/version/rollback; discount UI/game policies и complete catalogue ещё нужны | Нет |
| Кнопки/карточки | Private router, категории/объекты, completed месяцы/TH-BH/API, настройки, offline Pillow PNG/OFL font; общий immutable DTO | Actual Dispatcher/read-only fingerprints; категории не меняют scope; synthetic PNG визуально проверен | Нет live |
| Scheduled player sync | Bounded durable queue; supported levels overlay without timers/global caps; append-only versioned API counters/high-water history; periodic/manual, cooldown/circuit/revoke CAS | Schema пользователя; mocked HTTP/PostgreSQL; API rollback/recovery не считается новыми upgrades; не складывается с export totals | Live запрос нашим ключом не проверен |
| IH chronology/data quality | Versioned active intervals, late reconciliation, immutable raw facts, undated facade | PostgreSQL late lower/upper/conflicts, timeout, bounded cleanup/backfill | Это не canonical upgrade history |
| Production archive нового модуля | **не собран** | Старый r3 сохранён; нельзя выдавать его за новый | Нет |

Следующий незавершённый этап — complete approved catalogue с field/patch provenance,
weapon/gear-up/merge/seasonal mechanics, интеграция scoped discount policies/кнопок,
load/performance/critical coverage и extracted release acceptance.
Наличие passing foundation tests не закрывает Definition of Done всего MASTER PROMPT.

## Продолжение: head13, навигация и API-история

792 passed,0 skipped на Python3.12.14/PostgreSQL16; statement88.28%, combined86.18%.
Mypy61 module и alembic check чистые. Точная evidence:
outputs/verification-canonical-20261001/coverage-navigation-api-history.json.
Это результат текущей suite, не результат проверки нового production archive.
Restore drill с полными строками/sequences прошёл после добавления API-истории,
категорий monthly totals и post-restore private read/default-ID/link/revoke действий.
Предыдущие архивы, миграции01–11 и военные сервисы не переписаны.

API-история сохраняется атомарно в `_canonical_progress` append-only profile facts.
Она содержит source-versioned observed и highest counters: cached rollback/recovery
не создаёт повторное улучшение. Даты ответов не превращаются в точные игровые даты
или подтверждённую месячную историю. Изменения API и export могут перекрываться,
поэтому UI запрещает их суммирование. Выбранный старый export не дополняется API.
В mixed разделах показываются отдельные source portions/даты retained export.

Compiler теперь создаёт211 definitions (предыдущий193 плюс18 supercharge ветвей),
но coverage по-прежнему false: это не complete approved runtime catalogue.
Источник: outputs/canonical-candidate-supercharge-20261001.json,
version candidate-af6a899c7e8f5eb2e06a019d. Число definitions не доказывает
полноту или правильность игровых правил. Runtime файл ещё не установлен.
Helper numeric mapping разрешён отдельным versioned publisher contract, не
owner levels; official Prospector mechanics исключают выдуманные семь Gem upgrades.
Helper duration остаётся unknown (boost_time не считается upgrade_time).

Ниже — исторические записи прежних этапов; их заявления об отсутствии новых
adapter/UI/history возможностей и unresolved numeric binding superseded этим разделом.

## Продолжение: head11

Проверка текущего кода:643 passed,0 skipped наPython3.12/PostgreSQL;
statement87.41%, app combined85.36%, personal combined95.73%. Coverage включает
greenlet/thread concurrency SQLAlchemy async bridge; нет исключения сложных путей.
Подробности, реальные незавершённые этапы и восстановление:
outputs/VILLAGE_HEAD11_STATUS_20261001.md. Это не DoD полной функции.

Число строителей вводится кнопками как ручной параметр (не определено = unknown),
timezone выбирается отдельно; черновик сохраняется только явной кнопкой. Чтение
экранов не запускает API, импорт, перерасчёт истории или военные операции. Выбор
старого снимка не добавляет к нему свежие API сведения. Text callbacks редактируют
экран, насколько допускает Telegram; ошибки edit не запускают безусловный resend.

Новый forecast работает на явно канонических входах: eligibility и integer rounding
для каждого перехода, scoped currencies, активные уже оплаченные работы, неизвестные
длительности/оплаты, DAG lower bound и проверяемое feasible расписание. Это не
подключённый игровой калькулятор: production catalogue и преобразование экспорта
в полный набор game operations ещё отсутствуют. Никакие реальные проценты/цены
не выдаются на основании synthetic forecast fixtures.

Player API хранится отдельно от export и не приписывает таймеры/здания/дату снимка.
Global maxLevel не принимается за максимум текущего TH/BH. Новые четыре таблицы
head11 добавлены без изменения опубликованных01–10. Очередь сохраняет lease,
nonce/generation, backoff, global cooldown; после отвязки старый ответ не фиксируется.
Наличие scheduler не означает готовое объединение уровней с canonical game history.

Обнаружен конкретный data gap: equipment id90000061 из реального экспорта отсутствует
в проверенном pinned MIT candidate. Нельзя прятать этот id или называть каталог полным.
Подробности и проверенные альтернативы — в data-contract. Исходный пользовательский
export с tag не записан на диск; публикация исследования содержит только публичные game ids.

Пользователь подтвердил: сохранить все категории и искать полный catalogue; partial mode
не разрешён. Свежие ClashKing live feed/clashy.py/clashy.go и дополнительный mapping
также проверены; неизвестный id не найден. Полные результаты исследования — data-contract.
Продолжение зависит от нового подтверждённого источника, а не от переименования partial в full.

## Проверка backend foundation

Финальный лог: outputs/verification-village-foundation-20261001-validated.log.
279 passed, 0 skipped (включая прежние222), общий statement coverage80.64%.
Отдельный прогон56 personal tests с branch instrumentation: combined coverage99.01%.
Это **не** 99.01% общей suite и **не** доказательство всех игровых механик.
Непокрытые personal paths: платформенные ошибки преобразования Unix timestamp и
no-op cancel без flow/flow nonce race/no flow при unlink. Сложные строки не исключены.
Ruff/check-format, mypy app, compileall, fresh migration/alembic check успешны.
Populated07→08 тест сравнивает содержимое всех прежних таблиц, не только counts.
Dump/restore drill включает новые ownership tables и checksum archived preferences/links.
Runtime/dev hashlocked dependencies и установленная тестовая среда проходят pip-audit.

При повторном прогоне выявлена старая зависимость polling-health test от uptime>60s;
локальные часы только этого теста зафиксированы на1000s, ни один прежний assert не удалён.
Рабочие polling_health.py/models.py/handlers.py/main.py не изменены.
Новые таблицы истории, production fonts/image, Telegram personal UI и extracted new release
не проверены, поскольку пока отсутствуют. Production архив не создавался.

## Исправления аудита VP01–VP03

Лог: outputs/verification-village-foundation-fixes-20261001.log.
Python 3.12.14 / PostgreSQL: **307 passed, 0 skipped**, общий statement coverage80.67%.
Отдельно84 personal/parser tests: combined statement/branch coverage99.03%.
Оба исходных отказа парсера включены в suite вместе с отрицательными/граничными
числами, вложенными ключами/значениями, косметическими полями и допустимыми emoji.
Ruff/check-format, mypy app, compileall, fresh migration/alembic check,
populated07→08 и три dependency-audit проверки проходят.

Restore drill теперь дополнительно создаёт отдельную schema-only БД с фиксированными
синтетическими данными: все пять personal tables, непустые архивные preferences,
новый владелец того же аккаунта, несколько пользователей/аккаунтов, все flow statuses,
nonce/deadline и actor/tag rate buckets. После pg_dump/restore сравниваются полные
канонические строки всех таблиц, а не только counts. Проверяются восстановленные
права и unique active-owner constraint; проверки не меняют восстановленные строки.
Старый военный drill сохранён. Временные тестовые БД/контейнер/сеть удалены.
Каталог и полный пользовательский раздел остаются незавершёнными; live API не проверен.

## Новый scope: без снаряжения

Пользователь разрешил узкое исключение equipment при расчёте остальных категорий.
Результат проверки — outputs/VILLAGE_SCOPE_WITHOUT_EQUIPMENT_20261001.md:
в объединении двух публичных кандидатов найдены все154 наблюдавшихся IDs вне
equipment, включая вложенные modules. Но есть конфликт helper identity и
расхождения prices/timers/hall prerequisites; точный production-калькулятор
этой проверкой не создан и не активирован. Другие категории не исключены.
Прежнее «partial mode не разрешён» относится теперь к дополнительным скрытым
исключениям; equipment — явное пользовательское исключение, не потеря данных.

## CF01–CF03 и независимый расчётный этап

Лог: outputs/verification-catalog-restore-cf-20261001-final.log.
Python3.12/PostgreSQL:386 passed,0 skipped, общий statement coverage81.38%.
Personal/parser/calculation117 tests: combined coverage99.30%; research46 tests:
combined coverage98.43%. Pure calculations141 statements/64 branches:100% на
synthetic fixtures, не доказательство игровых правил. Прежние84 cases сохранены.

Source-specific ordinary/attached/boolean supercharge adapters, immutable offline
snapshots, explicit skipped/caps/resources evidence, official-resolution ledger
реализованы. CF01 independent test проходит без изменения expected assertions.
CF03 фиксирован: per-sequence seed state, before/after dump equality и отдельная
mutating restored copy с default-ID users/accounts/links, повторной привязкой и revoke.
Full-row/read-only checks сохранены. Fresh/populated migrations, alembic check,
Ruff/mypy/compileall и три lock audits проходят. Общий coverage gate повышен до80.67%.
Непокрытые research paths: nested non-object roots, нецелая unknown cost форма
в scalar compare и duplicate snapshot paths; строки не исключены из coverage.

Prospector mechanics подтверждены official source; numeric mapping unresolved.
Hero Hall unlock TH4 подтверждён официальной поддержкой, cost/time всё ещё unresolved.
Canonical production catalogue, сохраняемый preview-confirm import, permanent
monthly/TH-BH history, personal UI/renderer и player scheduler пока отсутствуют.
Новый архив не выпущен; live API не проверялся. Военные app-files и migrations01–07
byte-identical r3. Временные own Docker resources удаляются после проверки.
