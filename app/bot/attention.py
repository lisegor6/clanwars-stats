"""Private, paginated attention screen; navigation always rereads authorization."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.exc import SQLAlchemyError

from app.bot.keyboards import home_button
from app.services.attention_service import AttentionService, AttentionSummary
from app.village.security import PersonalAccessDenied, PrivateActor

TABS = {
    "all": "Все",
    "urgent": "🔴 Срочно",
    "wars": "⚔️ Войны",
    "delivery": "📨 Доставка",
    "data": "🗂 Данные",
}
PAGE_SIZE = 5


def render_attention(summary: AttentionSummary, tab: str = "all", page: int = 0):
    if tab not in TABS or type(page) is not int or not 0 <= page <= 10000:
        raise ValueError("Invalid attention page")
    counts = {
        key: sum(
            item.priority == 0 if key == "urgent" else item.category == key
            for item in summary.items
        )
        for key in TABS
        if key != "all"
    }
    counts["all"] = len(summary.items)
    selected = [
        item
        for item in summary.items
        if tab == "all" or (tab == "urgent" and item.priority == 0) or item.category == tab
    ]
    pages = max(1, (len(selected) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages - 1)
    visible = selected[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
    lines = [
        "📋 Что требует внимания",
        "",
        f"Кланов: {summary.clan_count} · аккаунтов: {summary.account_count}",
        f"Всего пунктов: {counts['all']} · из них срочно: {counts['urgent']}",
        f"⚔️ Войны: {counts['wars']} · 📨 Доставка: {counts['delivery']} · 🗂 Данные: {counts['data']}",
        "",
        f"{TABS[tab]} · пунктов: {len(selected)}",
        "",
    ]
    buttons: list[list[InlineKeyboardButton]] = []
    for index, item in enumerate(visible, page * PAGE_SIZE + 1):
        marker = "🔴" if item.priority == 0 else "🟡" if item.priority == 1 else "🔵"
        lines.extend([f"{index}. {marker} {item.title}", item.detail, ""])
        if len(item.target.encode()) > 64:
            raise ValueError("Attention callback too long")
        buttons.append(
            [InlineKeyboardButton(text=f"{index}. {item.button}", callback_data=item.target)]
        )
    if not selected:
        if not summary.clan_count and not summary.account_count:
            lines.append(
                "Пока нет доступных кланов или привязанных аккаунтов.\nДобавьте их через главное меню."
            )
        elif tab == "all":
            lines.append("✅ По сохранённым данным сейчас нет пунктов для внимания.")
        else:
            lines.append("✅ В этом разделе сейчас нет пунктов для внимания.")
    lines.extend(
        [
            "",
            "Срочно — до 6 ч до конца войны. Экспорт считаем устаревшим через 7 дней.",
            "Просмотр не запускает отправку отчётов или опрос игры.",
            f"Сводка на {summary.checked_at:%d.%m · %H:%M} UTC · страница {page + 1}/{pages}",
        ]
    )
    if summary.limited:
        lines.append("Показаны первые 200 кланов и аккаунтов; сводка не исчерпывающая.")
    filters = [
        InlineKeyboardButton(
            text=f"{'✓ ' if key == tab else ''}{label} · {counts[key]}",
            callback_data=f"attn:{key}:0",
        )
        for key, label in TABS.items()
    ]
    filters_rows = [filters[:2], filters[2:4], filters[4:]]
    nav = []
    if page:
        nav.append(InlineKeyboardButton(text="← Назад", callback_data=f"attn:{tab}:{page - 1}"))
    if page + 1 < pages:
        nav.append(InlineKeyboardButton(text="Далее →", callback_data=f"attn:{tab}:{page + 1}"))
    buttons = filters_rows + buttons + ([nav] if nav else [])
    buttons.extend(
        [
            [InlineKeyboardButton(text="🔄 Обновить сводку", callback_data=f"attn:{tab}:{page}")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="nav:main")],
        ]
    )
    result = "\n".join(lines)
    if len(result.encode("utf-16-le")) // 2 > 3900:
        raise ValueError("Attention screen too large")
    return result, InlineKeyboardMarkup(inline_keyboard=buttons)


def create_attention_router(service: AttentionService) -> Router:
    router = Router(name="attention")

    async def show(message: Message, user, state: FSMContext, tab="all", page=0, *, editing=False):
        actor = PrivateActor(
            user.id,
            message.chat.id,
            message.chat.type == "private",
            user.is_bot,
            message.forward_origin is not None,
        )
        try:
            actor.require()
            await state.clear()
            async with service.view(actor) as summary:
                body, keyboard = render_attention(summary, tab, page)
                if editing and message.text:
                    try:
                        await message.edit_text(body, reply_markup=keyboard)
                        return
                    except TelegramBadRequest as exc:
                        if "message is not modified" in str(exc).lower():
                            return
                        if not any(s in str(exc).lower() for s in ("can't be edited", "not found")):
                            raise
                await message.answer(body, reply_markup=keyboard)
        except PersonalAccessDenied:
            await message.answer(
                "📋 Сводка доступна в личном чате с ботом.\nОткройте там /attention.",
                reply_markup=home_button(),
            )
        except (SQLAlchemyError, TimeoutError, ValueError):
            logging.getLogger(__name__).warning("attention_unavailable")
            await message.answer(
                "Не удалось обновить сводку. Попробуйте ещё раз через главное меню.",
                reply_markup=home_button(),
            )

    @router.message(Command("attention"))
    async def attention_command(message: Message, state: FSMContext):
        if message.from_user:
            await show(message, message.from_user, state)

    @router.callback_query(F.data.startswith("attn:"))
    async def attention_callback(query: CallbackQuery, state: FSMContext):
        await query.answer()
        message = query.message
        if (
            not isinstance(message, Message)
            or message.from_user is None
            or message.bot is None
            or message.from_user.id != message.bot.id
        ):
            return
        try:
            _, tab, raw_page = (query.data or "").split(":")
            page = int(raw_page)
            if tab not in TABS or not 0 <= page <= 10000:
                raise ValueError
        except ValueError:
            await message.answer(
                "Кнопка устарела. Откройте /attention заново.", reply_markup=home_button()
            )
            return
        try:
            await show(message, query.from_user, state, tab, page, editing=True)
        except TelegramAPIError:
            logging.getLogger(__name__).warning("attention_response_unavailable")

    return router
