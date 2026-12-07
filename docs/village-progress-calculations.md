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

# Независимые расчётные функции — не production tracker

## Актуальное подключение head13

Canonical adapter, forecast и versioned completed/hall history подключены к
ImportService, maintenance и read-only facade/router. Они не принимают research
JSON как approved scope. Отсутствует установленный complete runtime catalogue,
поэтому наличие engine не означает готовность реальных exact игровых расчётов.
Последующие исторические заявления «adapter не подключён» заменены этим разделом.

Переходы взвешиваются по copies; ordinal construction отдельно моделирует цену
каждого лагеря, не выдуманные уровни и не бесплатный первый лагерь для всех.
Crafted modules имеют shared lock своей защиты плюс обычные builder capacities.
Feasible schedule проверяется независимым oracle, нижняя граница включает workload
эксклюзивных locks. Это не доказанный optimum или прогноз накопления ресурсов.
Supercharge — отдельная ветвь с обычным prerequisite, не ordinary maximum;
таймер родителя без доказанной attribution делает pending payment неизвестной.
Пока остаются неизвестные игровые binding/reset/season/merge правила, общий ETA
и exact/full не выдаются. Непрокачиваемый Prospector не создаёт платных уровней.

Immutable calculation points записываются в той же транзакции, что подтверждённый
импорт. Late snapshots уточняют соседние интервалы, conflict/patch/version baseline
не создают upgrades. Месячные totals считаются SQL по всей истории, не по одной
странице, отдельно confirmed и пересекающие границу месяца; есть category sums.
Первый full V1 сохраняется после новых backlog/patch; доказательство новой версии
не применяется к снимку до effective patch timestamp.

Поддерживаемые API-уровни объединяются с export только при согласованной ратуше,
без maxLevel caps, зданий, таймеров или invented capture date. Mixed source portions
показываются отдельно. API-only history имеет versioned observed/highest counters;
восстановление после cached rollback не считается новыми уровнями. Она не
суммируется с пересекающейся историей экспорта и не подтверждает точный месяц/full.

Discount engine проверен на synthetic policies. Реальные scoped policy inputs,
validity/provenance/rounding и кнопочная интеграция скидок остаются незавершёнными.
Ни legacy owner JSON, ни найденный source feed не превращаются автоматически в
игровую discount policy. Текущий facade показывает base known costs/times честно.

## Новый forecast engine

`app/village/forecast.py` принимает canonical WorkStep/DAG, не сырые lvl/feed.
Цена и длительность сценария меняются отдельно по (village, work kind).
Ненулевая скидка допустима только с явным DiscountRule: допустимые проценты,
валюты, quantum стоимости/времени и rounding down/up/half_up. Integer arithmetic,
округление каждого перехода до суммирования; неизменённая базовая цена не округляется
повторно. Это механизм правил, НЕ утверждение конкретных правил Gold Pass.
Builder/Home currencies валидируются раздельно. Alternative payment не может
одновременно быть mandatory. Active confirmed-paid не начисляется повторно,
неизвестная оплата помечена unresolved. Active remaining timer не дисконтируется.

Workload — worker-seconds по очередям. При неизвестном времени или capacity
не выдаётся calendar estimate. Нижняя граница = max(critical path,
ceil(queue workload/capacity)); feasible timeline проверяется отдельным sweep oracle:
нет пересечения сверх capacity, потерянных работ или старта раньше dependencies.
Instant milestones могут открыть timed prerequisites, но не занимают builders.
Очереди/зависимости/скидки ещё не перенесены из неподтверждённого игрового каталога.
Таймерный прогноз не утверждает full и не предсказывает накопление ресурсов.

Историческое описание primitives ниже сохраняется; claims об отсутствии нижних
границ/forecast DTO/скидочного механизма заменены этим разделом. Runtime game adapter
по-прежнему отсутствует, поэтому реальные exact суммы/проценты в UI не активированы.

app/village/calculations.py не подключён к main/router/Tracker и не читает research
feed. Pure inputs — уже канонические milestones/jobs; это не raw lvl из экспорта.
Сейчас они проверяются на явно synthetic hand-calculated fixtures. Catalogue
mapping/game discounts/DAG/hall milestones ещё нужны. Imports, observed facade/history,
opt-in UI/renderer существуют, но не используют primitives для fake game totals.

## Прогресс и scope

Версия scope: home-builder-without-equipment-v1. Исключается только equipment,
исходные objects не мутируются. C/D суммируются по milestones с учётом copies;
стены не получают вес одной категории. Paid active steps не completed.
Exact percent/full_selected_scope допустимы только при complete required scope,
verified catalogue и известном состоянии каждого включённого объекта. Caller
не вправе подставить true для неподтверждённого feed; observed application facade всегда
возвращает exact_percent/full=None, пока нет approved version/state adapter.
Пустой знаменатель не full. Display ROUND_DOWN не округляет99.999 в100.
Unknown objects имеют отдельную неопределённость, known percent не full всей деревни.

## Будущие расходы

Суммируются отдельные integer currencies для незавершённых неоплаченных milestones.
Активный уже оплаченный step не включается повторно. Walls alternatives остаются
отдельным выбором gold OR elixir, не двумя обязательными суммами. Unknown resource
vectors/state показываются unresolved, не нулевой стоимостью. Скидки и их игровые
правила здесь ещё не реализованы; generic base costs не заменяют прошлые расходы.

## Очереди

Stable-ID feasible list scheduling по explicit DAG с независимыми capacity queues.
Сначала active remaining jobs на t=0; затем ready jobs с worker/dependency constraints.
Поддерживаются sequential dependencies и jobs с несколькими workers. Cycles,
unknown dependencies/capacity и overbooked active jobs отклоняются.
Предполагаются доступные ресурсы и отсутствие ускорений/простоя; это не оптимум,
не дата full, не доказательство реальной игровой очереди. Instant walls/equipment
не получают выдуманный worker slot. Привязка jobs к реальной механике, workload/
critical-path lower bounds, пользовательские скидки и forecast DTO ещё не реализованы.
