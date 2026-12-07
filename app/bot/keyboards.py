from __future__ import annotations

from collections.abc import Iterable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

VIEW_LABELS = {
    "clans": "🏰 Мои кланы",
    "war": "⚔️ КВ / Война",
    "war_room": "🎯 Атаки и участники",
    "cwl": "🏆 CWL / Сезон",
    "recommendations": "⚠️ Рекомендации",
    "reports": "📁 Отчёты Excel",
    "settings": "⚙️ Настройки",
}


def main_menu(*, personal: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Что требует внимания", callback_data="attn:all:0")
    for section, label in VIEW_LABELS.items():
        builder.button(text=label, callback_data=f"nav:{section}")
    builder.button(text="🩺 Статус", callback_data="nav:status")
    if personal:
        builder.button(text="📈 Прокачка", callback_data="vp:accounts")
    builder.button(text="❔ Помощь", callback_data="nav:help")
    builder.adjust(1, 2, 2, 2, 2, 1, 1)
    return builder.as_markup()


def clan_picker(
    section: str, clans: Iterable[tuple[int, str, str]], page: int = 0
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    rows = list(clans)
    page = max(0, min(page, max(0, (len(rows) - 1) // 10)))
    for clan_id, name, tag in rows[page * 10 : page * 10 + 10]:
        builder.button(text=f"🏰 {name[:45]} · {tag}", callback_data=f"view:{section}:{clan_id}")
    if page:
        builder.button(text="◀", callback_data=f"pick:{section}:{page - 1}")
    if (page + 1) * 10 < len(rows):
        builder.button(text="▶", callback_data=f"pick:{section}:{page + 1}")
    builder.button(text="🏠 Главное меню", callback_data="nav:main")
    builder.adjust(1)
    return builder.as_markup()


def view_navigation(section: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ К выбору клана", callback_data=f"nav:{section}")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="nav:main")],
        ]
    )


def home_button() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🏠 Главное меню", callback_data="nav:main")]]
    )
