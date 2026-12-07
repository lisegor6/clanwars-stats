# ClanWars Stats

Релиз levels-r2 исправляет продвижение TH/BH, счётчик физических maxed и
память API-истории при неполных ответах. Миграция14 строит отдельные производные
history/memory таблицы из прежних доказательств; исходные факты не меняются.
Старый неоднозначный maxed зданий показывается как неизвестный, не как ноль.

«Прокачка» использует текущие завершённые уровни и максимумы для текущей TH/BH:
`Σ(уровень × количество) / Σ(максимум × количество) × 100%`.
Стоимость, прогнозы сроков, скидки, число строителей, снаряжение и помощники
не участвуют. Начатый уровень не засчитывается до нового подтверждённого
наблюдения. Поглощённые здания остаются в истории, но не в текущем проценте.
Временные crafted-улучшения показываются отдельно от постоянного full.

Личный раздел: проверка владения аккаунтом, несколько аккаунтов, импорт JSON
с предварительным просмотром/подтверждением, приватные кнопки, карточки,
месячная история и история TH/BH, отдельное обновление поддерживаемых уровней
из официального API. Здания доступны только из игрового экспорта. Неполные,
неизвестные или конфликтующие данные не выдаются за точный общий процент.
Закреплённый каталог датирован 2026-09-08; версия и ограничения источников
сохраняются в `app/village/data/level-review.json`. Это не обещание, что игровой
баланс никогда не изменится. Схема БД: `20261002_14`.

Включение: `VILLAGE_PROGRESS_ENABLED=true` в собственном `.env`, затем кнопка
«Прокачка» или `/progress` в ЛС боту. Старый r3 и его архив сохранены отдельно.
Инструкция обновления без вмешательства во второй бот: [UPDATE_VPS.md](UPDATE_VPS.md).

Production-oriented Russian-language Telegram bot for tracking Clash of Clans clan wars. It uses the official Supercell API, PostgreSQL, Alembic, Docker Compose, and long polling. It never removes players automatically.

## What it does

* Supports isolated data and administrator access for multiple clans.
* Tracks normal wars from preparation through finish, snapshots roster/attacks, detects missed and configurable bad attacks, and sends one `.xlsx` report per completed war.
* Sends deduplicated normal-war reminders at configurable 24h/18h/12h/6h/45m thresholds.
* Recommends review only after three selected normal wars; CWL and players not selected for a war are excluded.
* Discovers CWL rounds and produces one separate Excel report per completed own round. CWL sends no automatic messages and never affects normal recommendations; an authorized on-demand season overview is available.
* War Room shows persisted roster, remaining attacks, recent/bad attacks and player details with pagination. Refresh never calls Clash API or changes reports/recommendations/outbox.
* Uses a transactional outbox: intents are committed before Telegram delivery and retry after restart. Delivery is at-least-once because Telegram does not offer an idempotency key; an unacknowledged process crash after Telegram accepts a request can still duplicate it.

Release **20261002-levels-r2**, schema **20261002_14**, preserving the military baseline from **20261001-r3**. The implemented military API contract and verification limits are in [docs/api-contract.md](docs/api-contract.md). Normal-war identity uses a deterministic composite with conservative missing-time reconciliation.

## Requirements

* VPS with a stable public IPv4 address, Docker Engine, and Docker Compose v2.
* A Telegram bot token from [@BotFather](https://t.me/BotFather).
* A Clash of Clans developer API key from the [official Supercell developer portal](https://developer.clashofclans.com/).

Python 3.12+ is the supported non-container runtime. Docker provides Python 3.12.

## First deployment

```bash
git clone <your-repository-url> clanwars-stats
cd clanwars-stats
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD, DATABASE_URL, COC_API_TOKEN,
# TELEGRAM_BOT_TOKEN, and INITIAL_ADMIN_IDS
docker compose up -d --build
docker compose logs -f bot
```

`bot` executes `alembic upgrade head` before starting; PostgreSQL has a health check. Data/reports are stored in named volumes. Existing installations must use the stopped-writer checkpoint and upgrade procedure below, not a blind unpack or migration alongside the old writer.

For an existing archive-based VPS installation, follow the backup, staged extraction,
migration check and rollback procedure in [UPDATE_VPS.md](UPDATE_VPS.md). Keep the same
Compose project/directory name so the existing PostgreSQL and report volumes are reused.
This Compose file publishes no host ports and sets no global `container_name`, so it can
coexist with another bot in a different directory/Compose project.

To restart, use `docker compose restart bot`. The polling service reads persisted wars and report delivery state; it does not depend on scheduler memory.

## Environment variables

| Variable | Required | Meaning |
|---|---:|---|
| `TELEGRAM_BOT_TOKEN` | yes | Token issued by BotFather. Keep secret. |
| `COC_API_TOKEN` | yes | Supercell Developer Portal API key, not a player verification code. |
| `POSTGRES_PASSWORD` | yes | Password used by the Compose PostgreSQL service. |
| `DATABASE_URL` | yes | SQLAlchemy async URL; must match the database password. |
| `INITIAL_ADMIN_IDS` | yes | Comma-separated numeric Telegram IDs allowed to bootstrap access. |
| `REPORTS_DIR` | no | Report directory; default `/data/reports`. |
| `COC_API_BASE_URL` | no | Default official API v1 URL. |
| `HTTP_TIMEOUT_SECONDS` | no | API timeout; default 20. |
| `LOG_LEVEL` | no | Default `INFO`. |

Never commit `.env`, send either token through Telegram, or put a token into a log message.

## Getting the Clash API key

Sign in at the official developer portal, create an API key, and enter the VPS's stable **outbound public IP address** in the allowed-IP list. Store the resulting key only as `COC_API_TOKEN`. A player-account authorization/verification code is a different mechanism and cannot replace this key. If the VPS egress IP changes, update/recreate the allowed key; a `403` is treated as a configuration failure, not as missing game data.

The API can throttle with `429`; this app centralizes calls and retries only transient failures. Supercell does not publish a numeric quota in the reference, so polling is conservative and configurable (default 120 seconds). Detailed war attacks are only available around the current war; this service cannot reconstruct data it was not running to record. Those cases remain `PARTIAL` rather than being filled with zeroes.

## Telegram operations

First message `/start` from an ID listed in `INITIAL_ADMIN_IDS` creates the bootstrap administrator. Add a clan with `/add_clan #TAG`; the bot validates tag format and asks the official API for its name. The same administrator automatically receives access to that clan.

| Command | Use |
|---|---|
| `/clans` | List accessible active clans. |
| `/menu` | Open the Russian inline main menu; clan screens use buttons instead of tags. |
| `/add_clan #P0LYQ2` | Validate and connect a clan. |
| `/remove_clan #P0LYQ2` | Disable tracking without deleting history. |
| `/clan #P0LYQ2` | Show clan configuration. |
| `/war #P0LYQ2` | Show the persisted current normal-war state. |
| `/war_room` | Choose a clan; roster/filter/player details, read-only. |
| `/cwl` | Choose a clan/season; own rounds, report readiness and participation, read-only. |
| `/recommendations #CLAN #PLAYER` | Explain whether a player should be considered. |
| `/settings #TAG` | Show settings. |
| `/settings #TAG percent 50` | Set bad-attack percentage limit. |
| `/settings #TAG stars 1` | Set bad-attack star limit. |
| `/settings #TAG operator AND` | Select `AND` or `OR`. |
| `/settings #TAG min_wars 3` | Set minimum participating normal wars. |
| `/settings #TAG min_issues 2` | Set issue threshold. |
| `/settings #TAG polling 120` | Set polling interval, 30–3600 seconds. |
| `/timezone #TAG Europe/Minsk` | Set a validated IANA timezone. |
| `/threshold #TAG 6h ON` | Enable or disable one reminder threshold. |
| `/destination #TAG group\|admins` | Deliver to the bound group or every authorized clan admin. |
| `/set_group #TAG` | Run inside the target Telegram group to bind notification/report delivery. |
| `/grant_admin #TAG USER_ID` | Owner grants clan access by numeric Telegram ID. |
| `/revoke_admin #TAG USER_ID` | Owner revokes clan access; owner access cannot be revoked. |
| `/retry_reports #TAG` | Immediately requeue failed/blocked normal-report deliveries. |
| `/status` | Show bot/DB counters and persisted Clash API attempt/success/error health. |
| `/reports` | Choose a clan with buttons and view recent Excel report status. |

The main menu is intentionally read-only. Opening clan, war, recommendation, report, or
settings screens does not trigger synchronization, rebuild analytics, generate reports,
send files, or change recommendation data. Every clan callback re-checks access by numeric
Telegram user ID. Commands with no clan tag (`/war`, `/clan`, `/recommendations`,
`/settings`, `/reports`) open the same clan picker; tag arguments remain available as a
shortcut.

Only authorized numeric Telegram IDs can mutate configuration. Usernames are never used as identity. The first admin who connects a clan is stored as its owner and alone can grant/revoke that clan's administrator access. The bot must be a member of the target group for `/set_group`; the command rejects private chats and calls Telegram to verify the group is accessible.

## Rules and reports

Normal-war expected attacks come from the API's `attacksPerMember` and are stored on the war. For a selected member, `missed = max(expected - actual, 0)`. A missed attack is blank (`—`) in Excel, not a fictitious zero-percent attack.

With default settings, a bad attack has `percentage <= 50` **and** `stars <= 1`. With `OR`, either condition is sufficient. Per selected normal war the bot stores missed attacks, bad attacks, stars and average destruction. A recommendation is possible only after at least three selected normal wars and only when the sum of missed+bad issues over the three latest such wars reaches the default threshold of 2. It is a recommendation for administrator review, never a kick action.

Normal report worksheet `War Stats` contains nickname, attacker TH, two actual attacks (percentage, stars, defender TH), missed attacks, bad attacks, tag, map position, total stars, average percentage, and data status. CWL worksheet `CWL Stats` contains nickname, TH, defender TH, percentage, stars, tag, and map position. Text from the API is escaped before writing so formula-like player names cannot execute as spreadsheet formulas. Files use collision-resistant identities such as `ClanWarsStats_P0LYQ2_20260927_a1b2c3d4e5f6.xlsx`.

## Backups and recovery

Back up PostgreSQL regularly. For the Compose deployment:

```bash
docker compose exec -T postgres pg_dump -U clanwars clanwars > clanwars-$(date +%F).sql
```

Also retain the Docker report volume or export its report files. A restart safely re-fetches active wars, but downtime during a war can leave unknown detail permanently unavailable from the official API. The bot marks this as `PARTIAL` and does not manufacture history. Stored raw snapshots permit deterministic analytics/report rebuilding from recorded data without recalling an old API response.

## Development and validation

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
.venv/bin/ruff check app tests
docker compose config
docker compose -f docker-compose.test.yml up --build --abort-on-container-exit --exit-code-from tests
```

Run `bash scripts/verify.sh` for reproducible isolated PostgreSQL verification (coverage gate 78.39%, no omitted handlers/services, personal branch coverage gate 90%). It creates a unique Compose project and cleans only its disposable volumes. Fixtures are synthetic contract examples, not captured real API payloads. Evidence and live-check limitations: [RELEASE_NOTES.md](RELEASE_NOTES.md), [docs/acceptance-matrix.md](docs/acceptance-matrix.md).

`INITIAL_ADMIN_IDS` grants a durable global DB role. Removing an env ID does not revoke it. The host-only `operator-role` command records explicit changes; see [UPDATE_VPS.md](UPDATE_VPS.md). Group destination changes cancel old recipients at dispatch; group migration requires explicit rebinding.

## Known limitations

* The official API does not document a stable ID or attack timestamp for normal wars. The composite identity and API `order` are deliberately used instead.
* Detailed historical normal-war attacks cannot be backfilled from the summary war log; tracking starts when the bot observes a war.
* A report can be generated while Telegram is temporarily unavailable; its persisted report file can be retried. Configure a valid private/group destination to receive automatic uploads.
* No web dashboard, rankings, player ratings, Capital Raid, Clan Games, Builder Base, loot tracking, or auto-kick feature is implemented by design.
