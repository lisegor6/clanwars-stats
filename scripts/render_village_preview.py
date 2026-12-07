"""Offline synthetic visual-QA artifact; no personal export or API credentials."""

import json
from datetime import UTC, datetime
from pathlib import Path

from app.village.facade import VillageView
from app.village.presentation import render_card
from app.village.security import OwnedAccount

if __name__ == "__main__":
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "synthetic-generation"),
        "home",
        None,
        (),
        ("buildings", "heroes"),
        (
            "Сохранено: дата игрового снимка неизвестна.",
            "Неполные данные: отсутствуют разделы buildings, heroes.",
            "Каталог не подтверждён: точный процент, стоимость и срок недоступны.",
        ),
        json.dumps(
            {
                "progress_controls": {
                    "version": 1,
                    "home_builders": 4,
                    "builder_builders": None,
                    "timezone": "Europe/Minsk",
                }
            }
        ),
        profile_json=json.dumps({"name": "Синтетический профиль"}),
        profile_checked_at=datetime(2026, 10, 1, tzinfo=UTC),
        profile_error="UNAVAILABLE",
    )
    Path("/preview/village-observed.png").write_bytes(render_card(view))
