# Решения по игровому каталогу

Machine-readable ledger: village-catalog-resolution.json. Он отделён от downloader,
source adapters и comparator; не является runtime override с молчаливым приоритетом.
Все источники являются кандидатами, production catalogue пока не утверждён.

## Новое решение по ID помощников

Версионированный публичный SDK ClashKing `clashy.py` 26.9.1, commit
`c7bc3027280fbd5fd71e8c632b1695ccb4c7651a`, преобразует `helpers[].data` экспорта
через ID таблицы StaticData. Это отдельно проверенный контракт издателя данных,
а не предположение из одинаковых уровней пользователя:
93000000 — Builder's Apprentice; 93000001 — Lab Assistant;
93000002 — Alchemist; 93000003 — Prospector.
[Исходный контракт](https://raw.githubusercontent.com/ClashKingInc/clashy.py/c7bc3027280fbd5fd71e8c632b1695ccb4c7651a/coc/game_data.py).

Новое решение `publisher:helper-export-ids` заменяет статус исторического пробела
по ID ниже именно для закреплённых версий. Старые записи сохранены как история
исследования. Это не подтверждение числовых ID самим Supercell и не разрешение
автоматически доверять будущему live feed. Изменившийся ID/name-контракт требует
нового решения и отклоняется компилятором.

Механика Prospector берётся отдельно из первичного описания Supercell: сезонный
непрокачиваемый помощник. Его семь платных уровней feed не входят в расчёт.
Помощники остальных трёх видов сохраняются. `boost_time` не является временем
их повышения: неподтверждённая длительность остаётся неизвестной, а не 0.

## Подтверждённая механика

Supercell Gold Pass announcement опубликован16 февраля2026; изменения вступают
в силу1 марта. Проверен1 октября2026. Prospector сезонный, без улучшений и платы
в Gems. Поэтому его семь paid levels из feed запрещено принимать как permanent
steps. Сохраняем observed record; будущий UI показывает информационный статус.
Источник: https://supercell.com/en/games/clashofclans/blog/news/big-changes-are-coming-to-gold-pass/ .
Числовой ID не подтверждён официальным текстом; symbolic mechanics нельзя
автоматически привязать к93000002 или93000003. Alchemist, Apprentice и Lab Assistant
не исключаются. ID collision — отдельная unresolved запись ledger.

Уточнение владельца1 октября: в интерфейсе есть Apprentice, Lab Assistant,
Alchemist и обмен руды через Gold Pass. Реальные уровни остаются только в разговоре,
не копируются в catalogue/release fixtures. У двух helper records одинаковый lvl,
поэтому уточнение подтверждает состав функций, но не однозначную numeric binding
93000002/93000003. Production override по этому сообщению не включён.

## Конкретные незакрытые поля

Дополнение1 октября2026: владелец сообщил базовые значения без скидки:
Inferno4→5 —4200000Gold/432000s; первое строительство HeroHall1 —800000Elixir/86400s.
Эти поля внесены в ledger с явной provenance owner_reported. TH4 у HeroHall1
подтверждён отдельно официальной поддержкой. Значения цены/времени не приписываются
официальной статье. Два поля больше не считаются отсутствующими; эта запись не
подтверждает всю серию уровней/приобретение/число объектов или весь каталог.

История до этого уточнения: спорные поля Inferno5 и HeroHall1 описаны ниже.
Unlock TH4 подтверждён текущей официальной поддержкой:
https://support.supercell.com/clash-of-clans/en/articles/about-heroes-pets-9.html .
May Update26 мая2026 подтверждает раннее открытие Barbarian King:
https://supercell.com/en/games/clashofclans/blog/release-notes/may-update/ .
Требуются текущие игровые значения цены/времени без скидки
или официальные patch values с проверенной семантикой. Токены/пароли не нужны.
Согласие зеркал и дата commit сами по себе не подтверждают эти правила.

Остальной gap list структурирован в новом JSON evidence: missing entities/steps,
ordinary/special caps, explicit hall caps, counts/prerequisites, currency vectors,
unknown fields и skipped reasons. Altar↔hero различия раскрыты, но не разрешены
по похожему имени: строительная операция не равна улучшению героя.
Дополнительно локализована гипотеза shifted steps: Barbarian cost в feed level1
равен pinned target-level2, а duration не полностью совпадает. Пока не доказана
source semantics, запрещено автоматически сдвигать все уровни или объявлять
тысячи raw differences тысячами подтверждённых ошибок игрового каталога.

## Офлайн-воспроизведение

`python -m scripts.audit_village_catalog_coverage --offline outputs/catalogue-snapshots/ff2b72ec8a71b403-c6967314d728`

CLI без явного выбора режима не скачивает latest. `--refresh` — отдельное явное
обновление публичных данных, создаёт content-addressed snapshot. Каждый файл
сверяется с manifest SHA/size. Новая evidence записывается через `--output` только
в новый JSON непосредственно в outputs; существующий файл не перезаписывается.
Raw research fixtures сохраняют source shape; исключение equipment применяется
при нормализации, не уничтожает source evidence или игровые наблюдения.

## Границы доказательства и использования

Required-category inventory включает pets даже при pets=[] в присланном примере.
Пустые levels означают unknown/non-upgradeable до отдельной классификации, не max.
Counts/hall caps из источников не считаются canonical текущего hall без unlock/DAG.
Unknown duration не превращается в0; special branch не заменяет ordinary max.
Cost counters являются raw scalar comparisons, не проверкой денежной эквивалентности;
currency vectors и operation semantics публикуются отдельно. Старые counters superseded.
Публичные snapshots — только research: MIT исходного кода не blanket license всех
game assets. Images не скачиваются, snapshot не включается в production archive.
