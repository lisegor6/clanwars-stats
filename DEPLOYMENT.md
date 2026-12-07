# Deployment template

1. Copy `.env.example` to `.env` and set your own Telegram, Clash API, and database credentials locally.
2. Keep `.env` out of Git. The repository's `.gitignore` already excludes it.
3. Review the Compose files and choose the intended production override for the target server.
4. Start the services with Docker Compose and confirm the bot and PostgreSQL health checks before moving production data.

A live database dump, production credentials, and generated reports are kept in the separate encrypted migration archive, not in this repository.
