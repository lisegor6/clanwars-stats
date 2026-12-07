# Личная прокачка: контракт источников (2026-10-01)

Статус: исследование и независимый backend; **не готовый production-модуль**.
Parser audit fixes: JSON integers are bounded to signed int64 before conversion;
Unicode keys and values are validated before canonical UTF-8 encoding, including
unknown fields and excluded cosmetic sections. Valid Cyrillic/emoji are preserved.
Malformed inputs raise InvalidVillageExport; caller errors such as naive received_at
remain programming errors, not hidden import failures.
Контрольные SHA models.py/handlers.py совпали с r3; архив r3 сохранён без изменений.
Git отсутствует. AGENTS.md в проекте и проверенных родительских каталогах не найден.
Миграции 01–07 опубликованы и не переписываются. Новый код не использует военный Player
как доказательство владения и не вызывает tracker/outbox/recommendations.

## Источники и уровень доказательств

### Актуализация: настоящий GET /players, полученный в этом чате 2026-10-01

Пользователь предоставил выполненный HTTP200 из официального developer portal,
описание endpoint/model и response header `cache-control: max-age=60` без ключей.
Исходный профиль с настоящими tag/name/кланом не сохранялся в файлы/fixtures.
`app/village/profile.py` использует подтверждённые tag/name/townHallLevel/
townHallWeaponLevel/builderHallLevel и необязательные troops/heroes/spells/heroEquipment.
Identity item — (village, collection, name), НЕ универсальный data id: одинаковое
имя существует в Home и Builder. Привязка к export id требует каталога.
maxLevel сохранён как metadata API, не max текущего TH/BH; received_at/checked_at
не являются точной датой игрового состояния. Серверный cache может отставать.
Отдельного pets field в предоставленном model/ответе нет; не объявляем, что API
не умеет возвращать питомцев внутри troops, и не создаём пустой pets snapshot.
Супервойска не преобразуются в permanent milestones на основании одного имени.

Profile sync обновляет отдельные immutable facts/current profile, не fabricated
export и не военные Player/api_snapshots/outbox. Отсутствующий field не заменён
пустым массивом/нулём. Current API и export показаны раздельно; конфликт TH/BH
явно запрещает их незаметное объединение. Equipment только отображается.
Повтор неизменившегося ответа обновляет checked_at, не создаёт дубль fact; A→B→A
создаёт три наблюдения. Отвязка сохраняет account history, отменяет generation jobs.

Настройки: VILLAGE_PROFILE_INTERVAL_SECONDS=21600 (900..86400), feature flag
VILLAGE_PROFILE_SYNC_ENABLED=true действует только при personal feature enabled.
Личный budget — один start за60s глобально в PostgreSQL, один аккаунт/проход,
8s HTTP timeout/10s application timeout, lease30s, claim CAS, seed≤10,
manual cooldown300s. Generation/claim jitter≤299s; экспоненциальный
retry≤3600s, Retry-After≤86400s, invalid credentials circuit3600s, permanent/404 DEAD
до явного запроса владельца. Не отправляет сообщения. Worker уступает активному
war guard/process lock, не держит guard через HTTP и не занимает war semaphore.
Это локальное ограничение нагрузки, НЕ доказательство численной общей квоты
Supercell: серверная квота неизвестна, обрабатывается429. Live bot HTTP не выполнялся.

Следующие исторические заметки об отсутствующем official player schema/scheduler
относятся к прежней foundation стадии и заменены этим подтверждённым контрактом.

- [Официальный портал](https://developer.clashofclans.com/#/documentation).
  Публичные HTML и api-docs/index.html проверены. Swagger URL и временный Bearer
  получаются из authenticated cookies после login. Без разрешённого доступа актуальную
  официальную schema не удалось прочитать. Cookies/ключи пользователя не искались.
- [Исходный клиент coc.py](https://github.com/mathsman5133/coc.py/blob/master/coc/client.py)
  и [HTTP adapter](https://github.com/mathsman5133/coc.py/blob/master/coc/http.py):
  POST /players/{tag}/verifytoken, JSON token, успех только status == "ok";
  SDK явно отключает cache для проверки. Это подтверждение реализации клиента,
  **не замена актуальному официальному/live контракту**. Verification adapter включается
  только opt-in flag в явном private link flow. Player auto-sync пока не реализован.
- [Описание Data Export](https://www.clash.ninja/blog/one-tap-village-updating-is-here):
  Settings → More Settings → Data Export → Copy. Это ручной снимок. Статья указывает
  ограничения forge/helper/boost/pass; актуальные поля ещё требуют реального экспорта.
  Код и данные Clash Ninja не используются.
- Найден MIT-каталог [chiefpansancolt/clash-of-clans-data](https://github.com/chiefpansancolt/clash-of-clans-data),
  release 0.18.0, commit c6967314d7281bb87c362993e2635e58cd77b351 (2026-09-20).
  LICENSE и CHANGELOG проверены; sample cannon.json содержит dataId, уровни,
  TH requirements, costs/time, countAfterMerges. Это кандидат, **ещё не утверждённый
  полный актуальный каталог**: coverage, mappings, crafted/supercharge/guardian,
  права на underlying game data и актуальность относительно официальных patch notes
  нужно проверить отдельно. Images не копируются. Нельзя считать MIT кода разрешением
  на любые игровые assets. Statscell — второй кандидат; не импортирован.

## Capability matrix

| Поле / действие | Endpoint / поле | Единицы / свежесть | Гарантии и ограничения |
|---|---|---|---|
| Проверка владельца | POST /players/{encodedTag}/verifytoken; request token, response status | текущий запрос, без cache | Только точное строковое ok даёт разрешение; 200/invalid/network/403/429 не доказывают владение. Live не проверено. |
| tag/name/TH/BH | GET /players/{encodedTag}; предполагаемые tag/name/townHallLevel/builderHallLevel | уровни integer; время получения, не точный game timestamp | Endpoint подтверждён SDK; официальный field contract ещё не принят. Не используется для расчёта/перезаписи. |
| troops/heroes/spells/equipment/pets | player profile, mappings ещё не приняты | completed levels; village identity требует проверки | Нельзя использовать name или глобальный maxLevel как cap текущего TH. API adapter нормализации пока отсутствует. |
| buildings/walls/traps/active jobs | Export: buildings/traps/buildings2/traps2; data/lvl/cnt/timer; weapon/gear_up/types/modules | timestamp: Unix seconds; timer: remaining seconds | Пользовательский пример получен; lvl — текущий завершённый уровень, подтвердил владелец. Нет устойчивых instance ids. Отсутствие поля ≠ 0. |
| builders | export при подтверждённом поле; иначе настройка владельца | отдельные Home/Builder total/busy | Нельзя угадывать по TH; нет данных → только workload, без даты full. |
| discounts/timezone | настройки текущей связи | Decimal percentages / IANA timezone | Не игровые факты и не прошлые расходы. Defaults 0%, Europe/Minsk; правила игры ещё не приняты. |
| caps/costs/durations/unlocks/counts | версия утверждённого каталога | integer currencies, seconds | Сейчас production-каталог не поставляется; total/full недоступны. |

## Блокеры и следующий шаг

1. Получен настоящий текст игрового экспорта обеих деревень; исходный текст не сохраняется
   в fixtures/архив. Тесты используют изменённые tag/counts/levels/time и только shape.
2. Не подтверждён полный production-каталог. Player shape теперь подтверждён
   предоставленным официальным ответом выше; запросы нашего бота без токена не проверялись.
3. По актуальному continuation разрешены observed private UI/card/import/settings до
   каталога с явными неизвестными. Это не разрешает exact game calculations/full или
   fake auto-sync. Флаг по умолчанию false; production DoD остаётся незакрытым.

### Конкретный пробел каталога

Read-only inventory исследовал **240 Home/Builder JSON файлов** pinned candidate
c6967314d7281bb87c362993e2635e58cd77b351. В equipment имеются 42 id, но **90000061**
из полученного реального экспорта отсутствует. У alchemist нет dataId; назначать
его по имени/порядку/догадке нельзя. Это не основание молча удалить эти сущности из
знаменателя. Инвентаризация и SHA отдельных файлов: outputs/village-catalog-candidate-inventory-20261001.json.

Проверены альтернативы: coc.py static_data.json (последнее изменение в найденной ветке
2025-12-01, commit 12e8230dbdc93afcf65dde937cdf75dcbe11e506) также не содержит _id 90000061.
Statscell commit 7c30a6da56a337aee9d6f2b4e0e6be3a5861b350, 2026-04-30, equipment.json содержит
41 запись; fingerprint версии18.350.7 не является доказательством полного текущего набора
и пригодного mapping. Он не принят как актуальный полный catalogue.
Официальные [August patch notes](https://supercell.com/en/games/clashofclans/blog/release-notes/august-update-3/)
дают изменения, но не полный каталог per-level costs/id/prerequisites/counts.

Владелец задачи явно выбрал: **сохранить все категории, искать полный каталог**.
Partial mode не согласован и не должен подменять исходную Definition of Done.

После этого дополнительно проверены:

- ClashKingInc/clashy.py static_data.json, commit c7bc3027280fbd5fd71e8c632b1695ccb4c7651a,
  2026-09-28: MIT, но _id90000061 отсутствует. Проверены также dataId/id, не только _id.
- ClashKingInc/clashy.go daily-assets и live `https://assets.clashk.ing/static_data.json` /
  `static_data/equipment.json`: публичная схема подтверждена source build_constants.go
  и API static-metadata.ts. Last-Modified 2026-09-28T02:16:39Z, size2069136,
  ETag901b8b38746cda87f18a5d61a0a7a084; 42 equipment id, максимальный90000060, нет90000061.
  Публичный latest feed, а не приватный/«секретный API». Не используется для player data.
- pghant mapping gist0717bb1e0e4e0d1373e90bdb3057d9dd, updated2026-08-18: нет90000061;
  это mapping без исчерпывающих цен/таймеров, не каталог.
- cerealkillahh/clash-of-clans-data и Enjoyop2/Clash-of-Clans-data-assets: лицензия в GitHub
  metadata не указана. Без установления разрешения на использование не включать данные.
- Указанный в Statscell `storage.googleapis.com/game-assets-clashofclans.appspot.com/raw_json.zip`
  возвращает HTTP403. Не обходить запрет и не извлекать game files перехватом/эмулятором.
- [Supercell Fan Content Policy](https://supercell.com/en/fan-content-policy/) проверена:
  необходимо соблюдение условий некоммерческого fan content и unofficial disclaimer;
  отсутствие endorsement, игровых действий и unpublished content. Это не blanket license
  для копирования чужой закрытой базы/изображений.

Зависимая часть остановлена по явному правилу MASTER PROMPT: в проверенных доступных
источниках нет доказанно полного актуального разрешённого каталога. Независимый backend
реализован и проверен. Для продолжения full acceptance нужен дополнительный источник /
обновлённый catalogue с подтверждённым id mapping, caps, costs, timings, prerequisites.
Для запроса обновления у внешнего поставщика нужно отдельное разрешение пользователя:
не создавать issue/не отправлять export/сообщения третьим лицам автоматически.

## Уточнение scope и проверка без снаряжения

Пользователь разрешил исключить всю категорию снаряжения, если именно она мешает
расчёту остальных категорий. Это узкое исключение, не разрешение молча удалять
помощников, специальные ветви или недостоверные цены. В интерфейсе будущего
расчёта исключение должно быть видно; full означает full выбранного scope,
а не всей деревни. Import parser продолжает сохранять equipment: просмотр/смена
scope не должны уничтожать исходные наблюдения или историю.

Повторная read-only проверка198 pinned JSON файлов без hero-equipment учитывает
вложенные modules. Все154 различных gameplay IDs из примера вне equipment
найдены в объединении кандидата и ClashKing feed. Это покрытие идентификаторов
конкретного примера, не доказательство completeness всех доступных/отсутствующих
объектов или правильности игровых цен. Девять modules находятся внутри crafted
defenses; прежняя top-level inventory не отражала их наличие.

В pinned candidate нет93000003 и1000047. Feed содержит93000003 как Prospector и
1000047 как B.O.T.O’s Shack с пустыми levels. Но pinned candidate назначает
Prospector ID93000002, тогда как feed относит93000002 к Alchemist. Нельзя считать
эти записи взаимозаменяемыми. Цены/время/условия также расходятся: например,
Inferno Tower level5 имеет4200000 vs4000000, Hero Hall level1 —800000 vs30000,
86400 vs3600 seconds и TH7 vsTH4. Ни один источник автоматически не объявлен
правильным по дате загрузки. Суперзаряды не сравниваются с обычными уровнями.

Исследование воспроизводимо через scripts/audit_village_catalog_coverage.py;
результат outputs/village-catalog-coverage-without-equipment-20261001.json содержит
checksums, coverage и сравнения, но production_approved=false. Все JSON pinned
файлов сверены с прежними SHA. До разрешения противоречий точный общий прогресс,
стоимость и full-date по остальным категориям также не подтверждены.

CF follow-up: исходные counters этого сравнения superseded из-за attached
supercharge schema. Source-specific adapters и immutable snapshot теперь дают
воспроизводимый offline audit; details в village-catalog-resolution.md и
outputs/VILLAGE_CF_FIXES_20261001.md. Prospector non-upgradeable mechanics и
Hero Hall unlock TH4 подтверждены официально; numeric helper binding и часть
prices/time/step semantics остаются конкретными unresolved ledger entries.

## Подтверждённый наблюдаемый export shape

Получены tag, timestamp, helpers, buildings/traps/units/siege_machines/heroes/spells/pets/
equipment и buildings2/traps2/units2/heroes2. `data` — игровой type id (integer), `lvl` —
уровень, `cnt` — количество одинаковых объектов; одиночные записи могут не иметь cnt.
`timer` — незавершённая работа, текущий lvl ещё не повышается. Владелец подтвердил
на примере героя: lvl 70 с timer означает 70→71, а не уже выполненный 71.
Детали gear_up/weapon/helper_cooldown/types/modules сохраняются отдельно, но без
каталогового контракта не преобразуются в выполненные upgrades. `boosts` сохраняется
как ограниченный JSON, а не считается выключенным. Неизвестные gameplay ids остаются
видимыми, без молчаливого исключения. Нет доказанного total builder count; owner заявил
6 Home + временный событийный гоблин и 3 Builder. Это manual scenario, не universal rule.

Реальный пример **опровергает** старый список ограничений статьи: helpers и cooldown
присутствуют. Наличие одного поля не доказывает полноту helpers/forge/discount/boost state.
Категории обеих деревень разделены по исходным section keys, не по локализованному имени.
Декорации, skins/sceneries/house_parts/obstacles не участвуют в progress.

Parser: UTF-8 JSON ≤1 MiB, depth≤16, nodes≤12000, objects≤10000, lvl 0..1000,
integer-only numeric values, duplicate keys/secret-named fields запрещены. Tag mismatch
запрещён. Отсутствие tag требует отдельного подтверждения identity в будущем import flow.
Timestamp не подменяется received_at; future >5min запрещён. Поля extra/details ограничены
теми же лимитами. Никаких URL fetch, eval, paths, archive unpack. Canonical content hash
игнорирует порядок обычных records, разбиение cnt, cosmetics и timestamp; received/source
time остаются отдельными. Parser сам не сохраняет observation, не подтверждает ownership,
не проверяет catalog completeness и не разрешает stale/conflicting projection.

Нужно дополнительно проверить вариации экспорта после завершения upgrade, повышение hall,
supercharge, merge, crafting/guardians, отсутствующий BH, payment/boost/forge semantics.
Один пример не доказывает контракт всей игры.

История будет принадлежать игровому аккаунту; настройки — конкретной привязке.
Отвязка не удаляет игровую историю. Новая подтверждённая связь не наследует настройки
или Telegram-идентичность предыдущего владельца. Экспорт сам по себе прав не даёт.
