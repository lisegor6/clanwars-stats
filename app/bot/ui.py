"""Presentation-only UI policy for replies to interactive Telegram updates.

The context is deliberately absent in scheduler/outbox tasks: automatic delivery
payloads, persisted reports and recommendations are never reformatted here.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from html import escape
from typing import Any

from aiogram import BaseMiddleware, F, Router
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.methods import (
    EditMessageCaption,
    EditMessageReplyMarkup,
    EditMessageText,
    SendDocument,
    SendMessage,
    SendPhoto,
)
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.bot.keyboards import main_menu

interactive_chat: ContextVar[int | None] = ContextVar("interactive_chat", default=None)


def with_home(markup: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup:
    rows = [list(row) for row in markup.inline_keyboard] if markup else []
    # Put home consistently last and alone; never alter signed action payloads.
    rows = [[button for button in row if button.callback_data != "nav:main"] for row in rows]
    rows = [row for row in rows if row]
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="nav:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def readable_html(text: str) -> str:
    """Escape all data before modest emphasis; keep evidence/values unchanged."""
    lines = text.strip().splitlines()
    rendered = []
    headings = {
        "📊 Прогресс",
        "🗂 Источники данных",
        "ℹ️ Как считается",
        "⚔️ Войны",
        "🎯 Правила рекомендаций",
        "🔔 Уведомления",
        "🕒 Обновление",
        "📨 Очередь доставки",
        "🏰 Отслеживание",
        "🕒 Обновления кланов",
        "🎯 Атаки",
        "📈 Прокачка",
        "🏠 Навигация",
    }
    for index, line in enumerate(lines):
        if index == 0 and 0 < len(line) <= 120:
            rendered.append(f"<b>{escape(line)}</b>")
            if len(lines) > 1 and lines[1].strip():
                rendered.append("")
            continue
        if line in headings:
            rendered.append(f"<b>{escape(line)}</b>")
            continue
        if re.match(r"^\d+\. [🔴🟡🔵] ", line):
            rendered.append(f"<b>{escape(line)}</b>")
            continue
        label = re.fullmatch(r"([^\d\s][^:]{1,38}:)( .*)?", line)
        if label and not line.startswith(("/", "http", "•", "  ")):
            rendered.append(f"<b>{escape(label[1])}</b>{escape(label[2] or '')}")
        else:
            rendered.append(escape(line))
    return "\n".join(rendered)


class InteractiveScope(BaseMiddleware):
    async def __call__(self, handler: Any, event: Any, data: dict[str, Any]) -> Any:
        update = getattr(event, "event", event)
        message = update.message if isinstance(update, CallbackQuery) else update
        chat = message.chat.id if isinstance(message, Message) else None
        token = interactive_chat.set(chat)
        try:
            return await handler(event, data)
        finally:
            interactive_chat.reset(token)


class InteractivePresentation(BaseRequestMiddleware):
    async def __call__(self, make_request: Any, bot: Any, method: Any) -> Any:
        supported = (
            SendMessage,
            EditMessageText,
            SendPhoto,
            SendDocument,
            EditMessageCaption,
            EditMessageReplyMarkup,
        )
        if (
            interactive_chat.get() is not None
            and isinstance(method, supported)
            and method.chat_id == interactive_chat.get()
        ):
            markup = method.reply_markup
            if markup is None or isinstance(markup, InlineKeyboardMarkup):
                changes: dict[str, Any] = {"reply_markup": with_home(markup)}
                field = "text" if isinstance(method, (SendMessage, EditMessageText)) else "caption"
                text = getattr(method, field, None)
                entities = getattr(
                    method, "entities" if field == "text" else "caption_entities", None
                )
                if text and not entities:
                    changes[field] = readable_html(text)
                    changes["parse_mode"] = "HTML"
                method = method.model_copy(update=changes)
        return await make_request(bot, method)


def install_ui(bot: Any, dispatcher: Any, application: Any, *, personal_enabled: bool) -> None:
    dispatcher.update.outer_middleware(InteractiveScope())
    bot.session.middleware(InteractivePresentation())
    navigation = Router(name="universal-home")

    async def content(user: Any, chat_type: str):
        admin = await application.bootstrap_admin(user.id, user.username, user.full_name)
        personal = personal_enabled and chat_type == "private"
        if admin:
            return (
                "🏠 Главное меню\n\n"
                "📋 Что требует внимания — сводка важных пунктов.\n"
                "⚔️ Войны — текущий КВ, атаки и сезон CWL.\n"
                "🏰 Кланы — информация, отчёты и настройки.\n"
                + ("📈 Прокачка — ваши аккаунты и уровни деревень.\n" if personal else "")
                + "\nВыберите раздел кнопкой ниже.",
                main_menu(personal=personal),
            )
        rows = []
        if personal:
            rows.append(
                [InlineKeyboardButton(text="📋 Что требует внимания", callback_data="attn:all:0")]
            )
            rows.append([InlineKeyboardButton(text="📈 Прокачка", callback_data="vp:accounts")])
        return (
            "🏠 Главное меню\n\n"
            + (
                "📈 Прокачка\nАккаунты, импорт деревни и история уровней.\n\nВыберите раздел ниже."
                if personal
                else "Разделы кланов доступны только администраторам."
            ),
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    @navigation.callback_query(F.data == "nav:main")
    async def home(callback: CallbackQuery, state: FSMContext) -> None:
        message = callback.message
        if (
            not isinstance(message, Message)
            or message.from_user is None
            or message.from_user.id != bot.id
        ):
            await callback.answer("Откройте /menu заново.", show_alert=True)
            return
        await callback.answer()
        await state.clear()
        text, markup = await content(callback.from_user, message.chat.type)
        if message.text:
            try:
                await message.edit_text(text, reply_markup=markup)
                return
            except TelegramBadRequest as exc:
                if "message is not modified" in str(exc).lower():
                    return
                if not any(s in str(exc).lower() for s in ("can't be edited", "not found")):
                    raise
        # A photo/file cannot be converted to a text message by editText.
        await message.answer(text, reply_markup=markup)

    @navigation.message(Command("start", "menu"))
    async def home_command(message: Message, state: FSMContext) -> None:
        if message.from_user is None:
            return
        await state.clear()
        text, markup = await content(message.from_user, message.chat.type)
        await message.answer(text, reply_markup=markup)

    # Must precede FSM input handlers: /menu is never treated as a tag or token.
    dispatcher.include_router(navigation)
