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

# Личный интерфейс: development head13, не полный production tracker

Текущий router умеет показывать immutable canonical DTO: прогресс/cost/forecast,
current/max при текущей ратуше, category filtering с пагинацией, quality warnings,
completed month/category totals и bounded TH/BH/full V1 episodes. Категория меняет
только экран: никакие scope/history/Excel/recommendations/outbox не меняются.
При отсутствии runtime catalogue сохраняется прежний observed интерфейс.

«Изменения уровней API» показывает отдельную версионированную API-историю,
не дублирует её в итогах экспорта. «Качество данных» сохраняет все причины,
а не обрезает первые длинные строки. Telegram plain-text transport измеряет
UTF-16 units и losslessly разделяет исключительные oversized screens.
PNG строится offline из того же DTO, показывает копий-взвешенные category bars,
known scope/unknowns и источник; NotoSans OFL. Synthetic PNG визуально проверен
в outputs/verification-canonical-20261001/card-synthetic-v2.png.

История экспорта/TH-BH отображает даты в выбранном owner timezone. Начало первого
импорта не является датой повышения; границы full/продолжительности не округляются
до фиктивной точной даты. UI/callbacks/read services проверены Actual Dispatcher
и отдельной PostgreSQL; настоящий Telegram/Supercell доступ не использовался.
Историческое описание head11 ниже сохраняется как описание предыдущего этапа.

Новые read-only кнопки: «Выбрать снимок» (10/страница), Home/Builder выбранного
наблюдения и карточка именно этого снимка. Это не запись latest projection.
«Профиль API» показывает отдельные API items (12/страница); maxLevel не выдаётся
за cap текущего hall, личные запросы не выполняются при просмотре. Явная кнопка
«Обновить профиль API» только ставит bounded job с cooldown, не обещает buildings.
Scheduler описан в data-contract; maintenance остаётся отдельным cleanup/backfill.

Текстовые экраны бота редактируют одно сообщение. Not-modified — no-op;
deleted/uneditable — один fallback; FloodWait не вызывает циклические повторы.
Фото-to-text требует нового текста, это ограничение Telegram. Пользовательские
сообщения не пытаемся редактировать. Dynamic text явно без parse_mode.

«Параметры кнопками»: отдельно manual Home/Builder builders (неизвестно по умолчанию),
IANA timezone, черновик TTL15min, явные «Сохранить»/«Отмена». До save — только FSM,
после — current-link progress_controls; observations/history не меняются.
Старый строгий JSON scenario flow сохранён как advanced control, не замена кнопкам.
Aliases /link_player и /unlink_player используют те же ownership/confirmation flows.
Обычный private /help не перечисляет административные команды вместо personal help.

Следующие подробности относятся также к предыдущей стадии head10; API polling
и snapshot picker теперь реализованы, exact canonical calculations — ещё нет.

`VILLAGE_PROGRESS_ENABLED=false` по умолчанию. При false не регистрируются ни
personal router, ни verifier, ни personal maintenance job; старый военный интерфейс
работает как прежде. При true появляются `/progress`, `/accounts`, личная кнопка
в старом меню и private FSM. Это opt-in **для локальной проверки**, не разрешение
обновлять рабочий VPS незавершённым модулем.

В ЛС: Прокачка → свои аккаунты → Основная/Строителя. На каждом экране есть возврат
к аккаунтам. Список аккаунтов по10, объекты по15, история по25; подписи ограничены64bytes.
Объекты пока показываются с игровыми ID и наблюдаемыми уровнями: неподтверждённые
названия/max не подставляются из research feed. Стоимость/срок имеют честные экраны
недоступности, а не нулевые суммы/выдуманные даты. Это не законченный калькулятор.

Привязка: тег → игровой verification code. Код не кладётся в FSM/DB/callback/log;
FSM содержит только nonce, сообщение с кодом удаляется best-effort. Telegram не E2E.
После ошибки код не используется повторно автоматически. Live официальный контракт
ещё не проверен: isolated transport tests не заменяют настоящую ручную проверку.

Импорт: выбор собственного аккаунта → JSON текст/файл ≤1MiB → preview с server-derived
quality → явное подтверждение. Без тега отдельная кнопка подтверждает выбранную identity.
Никаких raw JSON в FSM. Preview nonce связан с active link/generation; подтверждение
восстанавливается из БД после restart и идемпотентно. /cancel_progress отменяет FSM/flow;
preview имеет отдельную кнопку отмены и TTL10min. После confirm показан observation ID
и фактические статусы. Pending preview не является фактом истории.

Настройки сохраняются только отдельным действием в namespace `preferences.progress`
конкретной привязки. Home/Builder builders — ручные целые1–64, не подтверждённые игровые
лимиты; временные строители не включаются. Скидки стоимости/времени раздельно0/10/15/20
как whitelist сценария, не доказательство действующего pass/округления/прошлых расходов.
Timezone — IANA. Настройки нового владельца не наследуют старые archived preferences.
До catalogue/queue approval эти параметры **не выдают точный ETA/full**.

История месяцев читает active derived intervals по времени игрового снимка, UTC facts
не переписываются. Интервал через месяцы не превращается в точную дату улучшения.
Отдельно показаны undated и pending legacy indexing. TH/BH экран показывает датированные
наблюдения, не автоматически дату повышения/начала прокачки/достижения full. Canonical
milestone totals, hall episodes и скорость до full требуют утверждённого каталога.

Text/card используют один immutable VillageView. PNG рисуется Pillow офлайн; кириллический
Noto Sans и OFL включены. Нет скачивания картинок, ImageGen или игрового пересчёта на view.
Render failure даёт text fallback внутри ownership gate. Account disclosure ≤15s, весь
personal handler ≤30s, download ≤10s и фактический размер bounded независимо от file_size.
Ошибки БД не логируют exception body, который мог бы содержать JSON bind parameters.

Maintenance раз в60s: удаление ≤100 expired previews; ≤5 accounts × ≤10 observations,
один job instance, коалесцирование, отдельный fairness reservation и finite timeouts.
Это cleanup/legacy chronology catch-up, **не player API auto-sync**. Views не вызывают HTTP,
не изменяют observations/history/settings, recommendations/Excel/outbox/клановые роли.

Релиз r3 не заменён. Новая схема10 additive; source observations/raw audit/chronology
points/revisions защищены UPDATE/DELETE triggers. Derived interval.active и cursor меняются
при reconciliation. Backup содержит все таблицы; restored write-copy проверяет импорт
и чтение derived history. Принятые facts не удаляются по TTL.
