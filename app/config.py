from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    telegram_bot_token: str
    coc_api_token: str
    database_url: str
    reports_dir: Path = Path("/data/reports")
    initial_admin_ids: str = ""
    log_level: str = "INFO"
    http_timeout_seconds: Annotated[int, Field(ge=1, le=120)] = 20
    coc_api_base_url: str = "https://api.clashofclans.com/v1"
    village_progress_enabled: bool = False
    village_profile_sync_enabled: bool = True
    village_profile_interval_seconds: Annotated[int, Field(ge=900, le=86400)] = 21600

    @property
    def bootstrap_admin_ids(self) -> set[int]:
        return {int(value) for value in self.initial_admin_ids.split(",") if value.strip()}
