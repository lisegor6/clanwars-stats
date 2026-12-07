# Вклад в ClanWars Stats / Contributing to ClanWars Stats

## Русский

Спасибо за интерес к проекту. Ошибки, идеи и pull request можно присылать на русском или английском.

### С чего начать

- Для ошибки откройте GitHub Issue по шаблону Bug report.
- Для крупного изменения сначала создайте Feature request или Issue: так можно согласовать решение до написания большого объёма кода.
- Перед созданием Issue или PR проверьте, нет ли уже похожего обсуждения.

### Рабочий процесс

1. Создайте fork репозитория.
2. Создайте отдельную ветку от `main`, например `fix/report-timezone` или `feat/cwl-summary`.
3. Внесите одно логически связное изменение и добавьте или обновите документацию.
4. Запустите проверки, которые относятся к вашему изменению.
5. Откройте pull request в ветку `main`, опишите причину и результат, укажите выполненные проверки.

Не отправляйте изменения напрямую в `main`. Поддерживайте pull request небольшим и объяснимым; если он решает несколько несвязанных задач, разделите его.

### Локальная разработка

Требуется Python 3.12. Для полной проверки используется Docker Engine и Docker Compose v2.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
bash scripts/verify.sh
```

Скрипт `scripts/verify.sh` выполняет набор проверок в отдельном временном Compose-проекте, включая проверки PostgreSQL. Он удаляет только созданные им временные контейнеры и тома. Для точечной проверки доступны:

```bash
.venv/bin/ruff check app migrations tests scripts
.venv/bin/ruff format --check app migrations tests scripts
.venv/bin/mypy app
.venv/bin/pytest -q
```

Проверки с маркером `integration` требуют тестовой PostgreSQL из `docker-compose.test.yml`. Не запускайте тесты и эксперименты против рабочей базы.

### Правила для изменений

- Сохраняйте границы данных между кланами и повторно проверяйте права на действия, меняющие настройки.
- Не подменяйте неизвестные или неполные данные нулями и не выдавайте их за точные. Если API не вернул сведения, сохраняйте состояние `PARTIAL`.
- Не смешивайте CWL с обычными войнами и рекомендациями по обычным войнам.
- Бот не должен автоматически исключать игроков из клана.
- Изменения схемы PostgreSQL оформляйте отдельной миграцией Alembic. Укажите последствия миграции и способ безопасного развёртывания.
- Для примеров и тестов используйте синтетические данные. Не добавляйте реальные ответы API, данные игроков, Telegram ID пользователей, пароли, токены, файлы `.env`, дампы базы или производственные Excel-отчёты.
- Обновляйте README или документацию, если меняются команды, настройки, правила подсчёта или поведение сервиса.

### Pull request

В PR укажите проблему, предлагаемое решение, проверенные сценарии и ограничения. Отметьте, затрагивает ли изменение схему БД, приватные данные или поведение сообщений бота. Если проверку выполнить не удалось, укажите причину.

### Лицензия

В репозитории пока нет файла лицензии. Публичная видимость кода сама по себе не задаёт условия его повторного использования. До добавления лицензии не предполагайте, что код можно включать в другие проекты или распространять на иных условиях.

## English

Thanks for your interest in the project. Issues and pull requests are welcome in English or Russian.

### Before you start

- Report a bug using the Bug report issue form.
- For a larger change, open a Feature request or Issue first so the approach can be discussed before substantial implementation work.
- Check for an existing issue or pull request before opening a new one.

### Workflow

1. Fork the repository.
2. Create a focused branch from `main`, for example `fix/report-timezone` or `feat/cwl-summary`.
3. Make one coherent change and update the documentation where needed.
4. Run the checks relevant to your change.
5. Open a pull request against `main`, explaining the motivation, result, and checks performed.

Do not push directly to `main`. Keep pull requests focused and easy to review; split unrelated changes.

### Local development

Python 3.12 is required. The full verification workflow uses Docker Engine and Docker Compose v2.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
bash scripts/verify.sh
```

`scripts/verify.sh` runs the verification suite in a uniquely named temporary Compose project, including PostgreSQL checks. It removes only the temporary containers and volumes it created. For focused checks:

```bash
.venv/bin/ruff check app migrations tests scripts
.venv/bin/ruff format --check app migrations tests scripts
.venv/bin/mypy app
.venv/bin/pytest -q
```

Tests marked `integration` require the test PostgreSQL service from `docker-compose.test.yml`. Never run tests or experiments against the production database.

### Change guidelines

- Preserve per-clan data isolation and re-check permissions for actions that change settings.
- Do not turn unknown or incomplete data into zeroes or claim it is exact. Keep unavailable API data marked as `PARTIAL`.
- Keep CWL separate from regular wars and regular-war recommendations.
- The bot must not automatically remove players from a clan.
- Put PostgreSQL schema changes in a dedicated Alembic migration. Describe migration impact and a safe deployment approach.
- Use synthetic data in examples and tests. Do not add real API responses, player data, Telegram user IDs, passwords, tokens, `.env` files, database dumps, or production Excel reports.
- Update the README or docs when commands, settings, calculation rules, or service behavior change.

### Pull requests

Explain the problem, proposed solution, tested scenarios, and limitations. State whether the change affects the database schema, private data, or bot messaging behavior. If you could not run a check, explain why.

### License

This repository does not have a license file yet. Public visibility alone does not define the terms for reusing the code. Until a license is added, do not assume the code can be included in or redistributed with other projects.
