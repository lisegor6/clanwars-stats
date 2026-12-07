<div align="center">

# ClanWars Stats

**Telegram-бот для статистики войн кланов и CWL в Clash of Clans**

[Русский](#русский) · [English](#english)

`Python 3.12` · `PostgreSQL 16` · `Docker Compose` · официальный Supercell API

</div>

---

## Русский

### О проекте

**ClanWars Stats** собирает статистику обычных войн и Лиги войн кланов (CWL), хранит историю в PostgreSQL и отправляет администраторам напоминания и Excel-отчёты. Бот работает через Telegram и официальный API Clash of Clans.

Сервис рассчитан на постоянную работу на VPS: Python 3.12, асинхронный доступ к PostgreSQL, миграции Alembic и запуск через Docker Compose. Данные разных кланов и права их администраторов разделяются.

> **Важно:** этот репозиторий содержит исходный код и безопасные шаблоны конфигурации. Производственная база, секреты из `.env` и созданные отчёты хранятся отдельно. Не добавляйте их в GitHub — даже в приватный репозиторий.

### Возможности

- **Обычные войны:** бот наблюдает за войной от подготовки до завершения и сохраняет состав участников и атаки, которые успел получить из API.
- **Пропущенные и неудачные атаки:** сравниваются ожидаемые и фактические атаки. Порог неудачной атаки настраивается для каждого клана.
- **Напоминания:** настраиваемые интервалы до окончания войны — по умолчанию 24, 18, 12, 6 часов и 45 минут. Бот устраняет повторы и отправляет сообщения в привязанную группу либо администраторам клана. Часовой пояс задаётся для каждого клана.
- **Excel-отчёты:** отдельный файл для каждой завершённой обычной войны и отдельные отчёты по раундам CWL.
- **CWL:** бот находит сезон и раунды лиги, сохраняет доступные данные и показывает состояние подготовки отчёта. CWL не запускает обычные напоминания и не влияет на рекомендации по обычным войнам.
- **War Room:** показывает сохранённый состав, оставшиеся атаки, недавние атаки и карточки игроков. Просмотр и обновление экрана используют сохранённые данные и сами по себе не обращаются к игровому API.
- **Рекомендации для администратора:** учитывают пропущенные и неудачные атаки за выбранные обычные войны. Бот только предлагает проверить игрока — автоматического кика нет.
- **Несколько кланов:** отдельные настройки, история и доступы для каждого клана.
- **Личный раздел «Прокачка» (опционально):** проверка владения игровым профилем, несколько аккаунтов, импорт JSON с предварительным просмотром и подтверждением, приватные карточки и история прогресса TH/BH. Поддерживаемые уровни могут обновляться из официального API. Список зданий доступен только из игрового экспорта. Неполные или неизвестные данные не превращаются в выдуманный точный процент.

### Как считается статистика

- Число ожидаемых атак берётся из поля API `attacksPerMember`.
- Пропущено: `max(ожидаемые атаки − фактические атаки, 0)`. В Excel пропущенная атака остаётся пустой, а не записывается как атака с нулевым процентом.
- Настройки по умолчанию считают атаку неудачной, если разрушение `≤ 50%` **и** получено `≤ 1 звезды`. Администратор может выбрать оператор `AND` или `OR` и изменить пороги.
- Рекомендации появляются после минимального числа выбранных обычных войн (по умолчанию 3) и сравнивают накопленные проблемы с порогом (по умолчанию 2). CWL не участвует в этом расчёте.
- Пропущенные исторические атаки нельзя восстановить из краткой истории войны: бот начинает собирать подробности с момента, когда сам увидел войну. Если данных API недостаточно, результат помечается как частичный.

### Команды Telegram

Команды доступны только пользователям с нужными правами. `#TAG` — тег клана, `USER_ID` — числовой Telegram ID.

| Команда | Назначение |
|---|---|
| `/start` | Первый запуск администратора, чей ID указан в `INITIAL_ADMIN_IDS`. |
| `/menu` | Открыть главное меню. |
| `/clans` | Показать кланы, доступные пользователю. |
| `/add_clan #TAG` | Подключить клан и проверить его через официальный API. |
| `/remove_clan #TAG` | Остановить отслеживание, сохранив историю. |
| `/clan #TAG` | Показать настройки клана. |
| `/war #TAG` | Показать сохранённое состояние текущей обычной войны. |
| `/war_room` | Открыть состав и детали текущей войны. |
| `/cwl` | Выбрать клан и сезон CWL, посмотреть раунды и готовность отчёта. |
| `/recommendations #CLAN #PLAYER` | Показать основание рекомендации для проверки игрока. |
| `/settings #TAG` | Посмотреть настройки клана. |
| `/settings #TAG percent 50` | Установить порог разрушения для неудачной атаки. |
| `/settings #TAG stars 1` | Установить порог звёзд. |
| `/settings #TAG operator AND` | Выбрать `AND` или `OR` для правил атаки. |
| `/settings #TAG min_wars 3` | Задать минимальное число выбранных обычных войн. |
| `/settings #TAG min_issues 2` | Задать порог проблем для рекомендации. |
| `/settings #TAG polling 120` | Интервал опроса API в секундах (от 30 до 3600). |
| `/timezone #TAG Europe/Minsk` | Установить часовой пояс клана. |
| `/threshold #TAG 6h ON` | Включить или отключить интервал напоминания. |
| `/destination #TAG group` / `/destination #TAG admins` | Выбрать группу или администраторов получателями сообщений. |
| `/set_group #TAG` | Запустить в целевой Telegram-группе, чтобы привязать её для отчётов и напоминаний. |
| `/grant_admin #TAG USER_ID` | Владельцу клана — выдать доступ администратору. |
| `/revoke_admin #TAG USER_ID` | Владельцу клана — отозвать доступ администратора. |
| `/retry_reports #TAG` | Повторно поставить неудачную доставку обычных отчётов в очередь. |
| `/reports` | Посмотреть недавние отчёты и их статус. |
| `/status` | Посмотреть состояние бота, БД и обращений к игровому API. |
| `/progress` | Открыть личный раздел «Прокачка», если он включён. |

Первый пользователь, подключивший клан, становится его владельцем. Владелец управляет доступом к этому клану. Бот проверяет права по числовым Telegram ID, а не по изменяемым именам пользователей. Команда `/set_group` должна выполняться внутри целевой группы.

### Запуск на VPS

**Потребуется:** VPS со стабильным исходящим публичным IPv4, Docker Engine и Docker Compose v2; токен Telegram-бота; ключ разработчика Clash of Clans.

1. Создайте ключ на [портале разработчика Supercell](https://developer.clashofclans.com/) и добавьте в список разрешённых IP стабильный **исходящий IP VPS**. Этот ключ отличается от кода подтверждения игрового аккаунта.
2. Клонируйте репозиторий и подготовьте локальный файл окружения:

~~~bash
git clone <URL-репозитория> clanwars-stats
cd clanwars-stats
cp .env.example .env
~~~

3. Заполните `.env` своими токенами, паролем БД и Telegram ID администратора. Не отправляйте токены в чат и не сохраняйте `.env` в Git.
4. Запустите сервисы:

~~~bash
docker compose up -d --build
docker compose logs -f bot
~~~

Контейнер сначала применяет миграции Alembic, затем запускает бота. Бот начнёт работу после проверки готовности PostgreSQL. Первый администратор отправляет `/start`, затем подключает клан командой `/add_clan #TAG`.

Compose использует именованные тома `postgres_data` и `reports`. Порты на хост не публикуются. Чтобы перенести работающий проект на новый VPS, одного GitHub-репозитория недостаточно: понадобятся отдельные резервная копия PostgreSQL, файлы отчётов и секретный `.env`. Подготовка сервера описана в [DEPLOYMENT.md](DEPLOYMENT.md).

### Переменные окружения

Полный шаблон находится в [`.env.example`](.env.example).

| Переменная | Обязательна | Назначение |
|---|:---:|---|
| `TELEGRAM_BOT_TOKEN` | Да | Токен бота от BotFather. |
| `COC_API_TOKEN` | Да | Ключ API Supercell с разрешённым IP сервера. |
| `POSTGRES_PASSWORD` | Да | Пароль пользователя PostgreSQL внутри Compose. |
| `DATABASE_URL` | Да | Асинхронный URL подключения к PostgreSQL; пароль должен совпадать. |
| `INITIAL_ADMIN_IDS` | Да | Числовые Telegram ID администраторов для первоначального доступа. |
| `REPORTS_DIR` | Нет | Каталог отчётов; по умолчанию `/data/reports`. |
| `LOG_LEVEL` | Нет | Уровень логирования; по умолчанию `INFO`. |
| `HTTP_TIMEOUT_SECONDS` | Нет | Тайм-аут HTTP-запроса; по умолчанию 20 секунд. |
| `COC_API_BASE_URL` | Нет | Адрес API; по умолчанию официальный Clash of Clans API v1. |
| `VILLAGE_PROGRESS_ENABLED` | Нет | Включает личный раздел прогресса деревни. |
| `VILLAGE_PROFILE_SYNC_ENABLED` | Нет | Разрешает синхронизацию поддерживаемых данных профиля из API; зависит от предыдущего параметра. |
| `VILLAGE_PROFILE_INTERVAL_SECONDS` | Нет | Интервал синхронизации профиля; в шаблоне 21600 секунд. |

### Данные, отчёты и восстановление

Бот использует транзакционную очередь доставки: событие и задача на отправку сначала сохраняются в PostgreSQL, а после перезапуска очередь обрабатывается снова. Доставка имеет семантику «как минимум один раз»: если Telegram принял сообщение, а процесс завершился до фиксации ответа, при повторе возможно дублирование.

Регулярно сохраняйте базу и отдельно копируйте том отчётов. Пример дампа PostgreSQL:

~~~bash
docker compose exec -T postgres pg_dump -U clanwars clanwars > clanwars-$(date +%F).sql
~~~

Ключи API, `.env`, дампы базы и сгенерированные отчёты держите в защищённом резервном хранилище, отдельно от GitHub. Если бот не работал во время войны, API может уже не предоставить часть атак; такие данные останутся частичными.

### Структура репозитория

| Путь | Что находится |
|---|---|
| `app/bot` | Telegram-команды, обработчики и пользовательские сценарии. |
| `app/api` | Клиент и модели официального игрового API. |
| `app/services` | Синхронизация, логика войн, аналитика, напоминания и доставка. |
| `app/database` | Работа приложения с базой данных. |
| `app/reports` | Формирование Excel-отчётов. |
| `app/village` | Личный прогресс деревни, импорт и данные уровней. |
| `migrations` | Версионируемые миграции схемы PostgreSQL через Alembic. |
| `docs` | Контракт API, матрица приёмки и технические заметки. |
| `scripts` | Вспомогательные и эксплуатационные скрипты. |
| `tests` | Автоматизированные проверки проекта. |
| `Dockerfile`, `docker-compose.yml` | Сборка приложения и запуск бота с PostgreSQL. |

### Участие в разработке

Сообщество может сообщать об ошибках и предлагать улучшения через GitHub Issues, а изменения присылать через pull request из fork. Перед крупной работой сначала обсудите предложение в Issue. Порядок разработки, локальные проверки, требования к данным и миграциям описаны в [CONTRIBUTING.md](CONTRIBUTING.md).

- [Сообщить об ошибке](.github/ISSUE_TEMPLATE/bug_report.yml)
- [Предложить улучшение](.github/ISSUE_TEMPLATE/feature_request.yml)
- [Шаблон pull request](.github/PULL_REQUEST_TEMPLATE.md)


### Документация

- [Развёртывание и перенос](DEPLOYMENT.md)
- [Контракт игрового API](docs/api-contract.md)
- [Матрица приёмки](docs/acceptance-matrix.md)
- [Заметки о выпусках](RELEASE_NOTES.md)

---

## English

### Project overview

**ClanWars Stats** collects statistics for regular Clan Wars and the Clan War League (CWL), stores history in PostgreSQL, and sends administrators reminders and Excel reports. The bot runs in Telegram and reads game data through the official Clash of Clans API.

It is designed for continuous VPS operation: Python 3.12, asynchronous PostgreSQL access, Alembic migrations, and Docker Compose. Clan data and administrator access are isolated per clan.

> **Important:** this repository contains source code and safe configuration templates. Production database dumps, secrets from `.env`, and generated reports are stored separately. Do not commit them to GitHub, including to a private repository.

### Features

- **Regular wars:** tracks a war from preparation through completion and stores the roster and attacks observed from the API.
- **Missed and low-performing attacks:** compares expected and actual attacks. Each clan can configure its own thresholds.
- **Reminders:** configurable time windows before a war ends — 24, 18, 12, 6 hours and 45 minutes by default. Duplicate reminders are suppressed. Notifications go to a bound group or clan administrators, using a per-clan time zone.
- **Excel reports:** one file for each completed regular war, plus separate reports for CWL rounds.
- **CWL:** discovers the season and league rounds, stores available data, and shows report readiness. CWL does not trigger regular-war reminders and is excluded from regular-war recommendations.
- **War Room:** displays the persisted roster, remaining attacks, recent attacks, and player cards. Viewing or refreshing the screen uses stored data and does not itself call the game API.
- **Administrator recommendations:** considers missed and low-performing attacks across selected regular wars. The bot suggests a review; it never kicks a player automatically.
- **Multiple clans:** separate settings, history, and access controls for every clan.
- **Personal Village Progress (optional):** profile ownership verification, multiple accounts, JSON import with preview and confirmation, private cards, and TH/BH progress history. Supported levels can be synced from the official API. Building data is available only through a game export. Incomplete or unknown data is never presented as a fabricated exact percentage.

### How statistics are calculated

- Expected attacks come from the API's `attacksPerMember` field.
- Missed attacks: `max(expected attacks − actual attacks, 0)`. In Excel, a missed attack is left blank rather than represented as a fictitious zero-percent attack.
- By default, an attack is considered low-performing when destruction is `≤ 50%` **and** the attack earns `≤ 1 star`. Administrators can choose `AND` or `OR` and adjust both thresholds.
- Recommendations are available after the minimum number of selected regular wars (3 by default) and compare accumulated issues against a threshold (2 by default). CWL is excluded.
- Historical attacks cannot be reconstructed from the short war log. Detailed collection starts when the bot observes a war. If the API does not provide enough data, results remain marked as partial.

### Telegram commands

Commands require the appropriate access. `#TAG` is a clan tag; `USER_ID` is a numeric Telegram ID.

| Command | Purpose |
|---|---|
| `/start` | Bootstrap the administrator whose ID is listed in `INITIAL_ADMIN_IDS`. |
| `/menu` | Open the main menu. |
| `/clans` | List clans available to the user. |
| `/add_clan #TAG` | Connect a clan and validate it through the official API. |
| `/remove_clan #TAG` | Stop tracking while retaining history. |
| `/clan #TAG` | Show clan settings. |
| `/war #TAG` | Show persisted state of the current regular war. |
| `/war_room` | Open war roster and player details. |
| `/cwl` | Choose a clan and CWL season, then view rounds and report readiness. |
| `/recommendations #CLAN #PLAYER` | Explain why a player should be reviewed. |
| `/settings #TAG` | View clan settings. |
| `/settings #TAG percent 50` | Set the low-performing attack destruction threshold. |
| `/settings #TAG stars 1` | Set the star threshold. |
| `/settings #TAG operator AND` | Choose `AND` or `OR` for attack rules. |
| `/settings #TAG min_wars 3` | Set the minimum number of selected regular wars. |
| `/settings #TAG min_issues 2` | Set the issue threshold for recommendations. |
| `/settings #TAG polling 120` | Set API polling interval in seconds (30–3600). |
| `/timezone #TAG Europe/Minsk` | Set the clan's time zone. |
| `/threshold #TAG 6h ON` | Enable or disable a reminder window. |
| `/destination #TAG group` / `/destination #TAG admins` | Choose the bound group or clan administrators as recipients. |
| `/set_group #TAG` | Run this command inside the target Telegram group to bind it for reports and reminders. |
| `/grant_admin #TAG USER_ID` | Let the clan owner grant access to an administrator. |
| `/revoke_admin #TAG USER_ID` | Let the clan owner revoke administrator access. |
| `/retry_reports #TAG` | Requeue failed regular-report deliveries. |
| `/reports` | View recent reports and their status. |
| `/status` | View bot, database, and game API health counters. |
| `/progress` | Open Personal Village Progress, if enabled. |

The first administrator to connect a clan becomes its owner and manages access to that clan. The bot checks permissions using numeric Telegram user IDs, not usernames. `/set_group` must be run inside the target group.

### Deploy on a VPS

**Requirements:** a VPS with a stable outbound public IPv4 address, Docker Engine, and Docker Compose v2; a Telegram bot token; and a Clash of Clans developer API key.

1. Create a key in the [Supercell Developer Portal](https://developer.clashofclans.com/) and add the VPS's stable **outbound IP** to its allowed-IP list. This key is different from an in-game account verification code.
2. Clone the repository and prepare a local environment file:

~~~bash
git clone <your-repository-url> clanwars-stats
cd clanwars-stats
cp .env.example .env
~~~

3. Fill in `.env` with your own tokens, database password, and administrator Telegram ID. Never send tokens in chat or commit `.env` to Git.
4. Start the services:

~~~bash
docker compose up -d --build
docker compose logs -f bot
~~~

The container applies Alembic migrations before starting the bot. It waits until PostgreSQL passes its health check. The initial administrator sends `/start` and then connects a clan with `/add_clan #TAG`.

Compose uses named `postgres_data` and `reports` volumes. No host ports are published. To move a running installation to a new VPS, the GitHub repository alone is not enough: you also need a separate PostgreSQL backup, report files, and the secret `.env` file. See [DEPLOYMENT.md](DEPLOYMENT.md) for the server setup template.

### Environment variables

The complete template is [`.env.example`](.env.example).

| Variable | Required | Purpose |
|---|:---:|---|
| `TELEGRAM_BOT_TOKEN` | Yes | Bot token from BotFather. |
| `COC_API_TOKEN` | Yes | Supercell API key with the server IP allowlisted. |
| `POSTGRES_PASSWORD` | Yes | PostgreSQL password used by Compose. |
| `DATABASE_URL` | Yes | Async PostgreSQL connection URL; its password must match. |
| `INITIAL_ADMIN_IDS` | Yes | Numeric Telegram IDs allowed to bootstrap access. |
| `REPORTS_DIR` | No | Report directory; defaults to `/data/reports`. |
| `LOG_LEVEL` | No | Logging level; defaults to `INFO`. |
| `HTTP_TIMEOUT_SECONDS` | No | HTTP request timeout; defaults to 20 seconds. |
| `COC_API_BASE_URL` | No | API endpoint; defaults to the official Clash of Clans API v1. |
| `VILLAGE_PROGRESS_ENABLED` | No | Enables Personal Village Progress. |
| `VILLAGE_PROFILE_SYNC_ENABLED` | No | Enables supported profile data sync; requires the previous flag. |
| `VILLAGE_PROFILE_INTERVAL_SECONDS` | No | Profile sync interval; the template uses 21600 seconds. |

### Data, reports, and recovery

The bot uses a transactional delivery queue: an event and its delivery task are committed to PostgreSQL first, then retried after a restart. Delivery is at-least-once. If Telegram accepts a message but the process stops before recording the response, a retry may send a duplicate.

Back up the database regularly and retain the reports volume separately. Example PostgreSQL dump:

~~~bash
docker compose exec -T postgres pg_dump -U clanwars clanwars > clanwars-$(date +%F).sql
~~~

Keep API keys, `.env`, database dumps, and generated reports in a protected backup separate from GitHub. If the bot was offline during a war, the API may no longer provide some attacks; those records will remain partial.

### Repository layout

| Path | Contents |
|---|---|
| `app/bot` | Telegram commands, handlers, and user flows. |
| `app/api` | Official game API client and models. |
| `app/services` | Synchronization, war logic, analytics, reminders, and delivery. |
| `app/database` | Application database access. |
| `app/reports` | Excel report generation. |
| `app/village` | Personal progression, imports, and level data. |
| `migrations` | Versioned PostgreSQL schema migrations managed by Alembic. |
| `docs` | API contract, acceptance matrix, and technical notes. |
| `scripts` | Helper and operations scripts. |
| `tests` | Automated project checks. |
| `Dockerfile`, `docker-compose.yml` | Application image and bot/PostgreSQL services. |

### Contributing

Community members can report bugs and suggest improvements through GitHub Issues, then submit changes in a pull request from a fork. Discuss larger changes in an Issue first. The development workflow, local checks, data handling, and migration requirements are in [CONTRIBUTING.md](CONTRIBUTING.md).

- [Report a bug](.github/ISSUE_TEMPLATE/bug_report.yml)
- [Request a feature](.github/ISSUE_TEMPLATE/feature_request.yml)
- [Pull request template](.github/PULL_REQUEST_TEMPLATE.md)


### Documentation

- [Deployment and migration template](DEPLOYMENT.md)
- [Game API contract](docs/api-contract.md)
- [Acceptance matrix](docs/acceptance-matrix.md)
- [Release notes](RELEASE_NOTES.md)
