from __future__ import annotations

import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.clash_client import ClashApiClient
from app.api.exceptions import ClashApiError
from app.bot.inspection_views import render_inspection, render_text
from app.bot.keyboards import (
    VIEW_LABELS,
    clan_picker,
    home_button,
    view_navigation,
)
from app.bot.keyboards import (
    main_menu as build_main_menu,
)
from app.services.authorization_service import AddClanOutcome
from app.services.bot_application_service import BotApplicationService
from app.services.inspection_service import CWLSeasonOverviewQueryService, WarRoomQueryService

router = Router()


class AddClanForm(StatesGroup):
    waiting_for_tag = State()


def register_handlers(
    dispatcher: Dispatcher,
    factory: async_sessionmaker,
    client: ClashApiClient,
    bootstrap_admin_ids: set[int],
    *,
    personal_enabled: bool = False,
) -> None:
    def main_menu():
        return build_main_menu(personal=personal_enabled)

    application = BotApplicationService(factory, client, bootstrap_admin_ids)
    war_room = WarRoomQueryService(factory)
    cwl_overview = CWLSeasonOverviewQueryService(factory)
    refresh_times: dict[tuple[int, int], float] = {}
    acknowledged: dict[int, CallbackQuery] = {}

    async def answer_once(
        callback: CallbackQuery, text: str | None = None, *, show_alert: bool = False
    ) -> None:
        key = id(callback)
        if acknowledged.get(key) is callback:
            # Telegram permits one acknowledgement. A later error replaces the same
            # screen with a generic recovery path, never sends another message.
            if text and isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        text + "\nВернитесь в меню или откройте /menu.", reply_markup=home_button()
                    )
                except TelegramAPIError:
                    pass
            return
        if len(acknowledged) >= 1000:
            acknowledged.clear()
        acknowledged[key] = callback
        try:
            await callback.answer(text, show_alert=show_alert)
        except TelegramAPIError:
            pass

    async def is_admin(message: Message, clan_id: int | None = None) -> bool:
        if not message.from_user:
            return False
        allowed = await application.bootstrap_admin(
            message.from_user.id, message.from_user.username, message.from_user.full_name
        )
        return allowed and (
            clan_id is None or await application.can_access(message.from_user.id, clan_id)
        )

    async def accessible_clans(telegram_user_id: int) -> list[tuple[int, str, str]]:
        return await application.accessible_clans(telegram_user_id)

    async def callback_admin(callback: CallbackQuery) -> bool:
        await answer_once(callback)
        allowed = await application.bootstrap_admin(
            callback.from_user.id,
            callback.from_user.username,
            callback.from_user.full_name,
        )
        if not allowed:
            await answer_once(callback, "Нет прав администратора.", show_alert=True)
            return False
        return True

    async def edit_callback(callback: CallbackQuery, text: str, reply_markup) -> None:
        await answer_once(callback)
        if not isinstance(callback.message, Message):
            return
        try:
            await callback.message.edit_text(text, reply_markup=reply_markup)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                return
        except TelegramRetryAfter:
            return

    async def send_clan_picker(message: Message, section: str) -> None:
        if not message.from_user:
            return
        clans = await accessible_clans(message.from_user.id)
        text = (
            f"{VIEW_LABELS[section]}\n\nВыберите клан:"
            if clans
            else "У вас нет доступных активных кланов."
        )
        await message.answer(text, reply_markup=clan_picker(section, clans))

    async def normalized_tag_or_reply(message: Message, raw_tag: str) -> str | None:
        try:
            return client.normalized_tag(raw_tag)
        except ValueError:
            await message.answer("Неверный тег Clash of Clans. Пример: #P0LYQ2")
            return None

    async def war_screen(clan_id: int) -> str:
        return await application.war_screen(clan_id)

    async def clan_screen(clan_id: int) -> str:
        return await application.clan_screen(clan_id)

    async def settings_screen(clan_id: int) -> str:
        return await application.settings_screen(clan_id)

    async def reports_screen(clan_id: int) -> str:
        return await application.reports_screen(clan_id)

    async def recommendations_screen(clan_id: int) -> str:
        return await application.recommendations_screen(clan_id)

    async def status_screen(telegram_user_id: int) -> str:
        return await application.status_screen(telegram_user_id)

    @router.callback_query(F.data == "nav:main")
    async def menu_callback(callback: CallbackQuery) -> None:
        if not await callback_admin(callback):
            return
        await edit_callback(callback, "🏠 ClanWars Stats\nВыберите раздел:", main_menu())

    @router.callback_query(F.data.startswith("nav:"))
    async def navigation_callback(callback: CallbackQuery) -> None:
        if not await callback_admin(callback):
            return
        parts = (callback.data or "").split(":")
        section = parts[1]
        if section == "help":
            await edit_callback(
                callback,
                "❔ Как пользоваться ботом\n\n"
                "⚔️ Войны\nВыберите клан, чтобы посмотреть КВ, атаки или CWL. Тег вводить не нужно.\n\n"
                "📈 Прокачка\nПривяжите аккаунт и сохраните игровой JSON через «Импорт JSON». "
                "API обновляет поддерживаемые уровни армии; здания требуют свежего экспорта.\n\n"
                "📁 Отчёты\nЗдесь показаны сохранённые Excel и состояние доставки.\n\n"
                "🏠 Навигация\n«Главное меню» доступно на каждом экране. Во время ввода оно отменяет диалог. "
                "Просмотр не меняет отчёты и рекомендации.\n\n"
                "Команды управления и проверки: /help.",
                home_button(),
            )
            return
        if section == "status":
            try:
                page = int(parts[2]) if len(parts) == 3 else 0
            except ValueError:
                await answer_once(callback, "Некорректная страница.")
                return
            screen = render_text(
                await status_screen(callback.from_user.id), "nav:status", home_button(), page
            )
            await edit_callback(callback, screen.text, screen.keyboard)
            return
        if section not in VIEW_LABELS:
            await answer_once(callback, "Неизвестный раздел.", show_alert=True)
            return
        clans = await accessible_clans(callback.from_user.id)
        text = (
            f"{VIEW_LABELS[section]}\n\nВыберите клан:"
            if clans
            else "У вас нет доступных активных кланов."
        )
        await edit_callback(callback, text, clan_picker(section, clans))

    @router.callback_query(F.data.startswith("view:"))
    async def clan_view_callback(callback: CallbackQuery) -> None:
        parts = (callback.data or "").split(":")
        if len(parts) not in {3, 4} or parts[1] not in VIEW_LABELS:
            await answer_once(callback, "Некорректная кнопка.", show_alert=True)
            return
        section = parts[1]
        try:
            clan_id = int(parts[2])
            page = int(parts[3]) if len(parts) == 4 else 0
        except ValueError:
            await answer_once(callback, "Некорректный клан.", show_alert=True)
            return
        await answer_once(callback)
        if not await application.can_access(callback.from_user.id, clan_id):
            await answer_once(callback, "Нет доступа к этому клану.", show_alert=True)
            return
        if section in {"war_room", "cwl"}:
            if (
                isinstance(callback.message, Message)
                and callback.message.chat.type != ChatType.PRIVATE
            ):
                await answer_once(
                    callback, "Откройте этот экран в личном чате с ботом.", show_alert=True
                )
                return
            try:
                dto = await (
                    war_room.read(callback.from_user.id, clan_id)
                    if section == "war_room"
                    else cwl_overview.read(callback.from_user.id, clan_id)
                )
            except PermissionError:
                await answer_once(callback, "Доступ к клану изменился.", show_alert=True)
                return
            screen = render_inspection(
                dto,
                callback.from_user.id,
                "wr1" if section == "war_room" else "cw1",
                "all" if section == "war_room" else "overview",
            )
            await edit_callback(callback, screen.text, screen.keyboard)
            return
        renderers = {
            "clans": clan_screen,
            "war": war_screen,
            "recommendations": recommendations_screen,
            "reports": reports_screen,
            "settings": settings_screen,
        }
        keyboard = view_navigation(section)
        if section == "war":
            from aiogram.types import InlineKeyboardButton

            keyboard.inline_keyboard.insert(
                0,
                [InlineKeyboardButton(text="⚔️ War Room", callback_data=f"view:war_room:{clan_id}")],
            )
        screen = render_text(
            await renderers[section](clan_id), f"view:{section}:{clan_id}", keyboard, page
        )
        await edit_callback(callback, screen.text, screen.keyboard)

    @router.callback_query(F.data.startswith("pick:"))
    async def picker_page(callback: CallbackQuery) -> None:
        if not await callback_admin(callback):
            return
        try:
            _, section, raw_page = (callback.data or "").split(":")
            page = int(raw_page)
            if section not in VIEW_LABELS or not 0 <= page <= 10000:
                raise ValueError
        except ValueError:
            await answer_once(callback, "Некорректная страница.")
            return
        clans = await accessible_clans(callback.from_user.id)
        await edit_callback(callback, "Выберите клан:", clan_picker(section, clans, page))

    @router.callback_query(F.data.startswith("wr1:") | F.data.startswith("cw1:"))
    async def inspection_callback(callback: CallbackQuery) -> None:
        try:
            parts = (callback.data or "").split(":")
            if len(parts) not in {7, 9}:
                raise ValueError
            prefix, raw_actor, raw_clan, raw_object, tab, raw_page, raw_detail = parts[:7]
            actor, clan_id, object_id, page, detail = map(
                int, (raw_actor, raw_clan, raw_object, raw_page, raw_detail)
            )
            if (
                actor != callback.from_user.id
                or min(clan_id, object_id, page, detail) < 0
                or page > 10000
            ):
                raise ValueError
            if (
                isinstance(callback.message, Message)
                and callback.message.chat.type != ChatType.PRIVATE
            ):
                raise PermissionError("Откройте экран в личном чате.")
            message_id = getattr(callback.message, "message_id", 0)
            key = (actor, message_id)
            if time.monotonic() - refresh_times.get(key, 0) < 0.7:
                await answer_once(callback)
                return
            refresh_times[key] = time.monotonic()
            if len(refresh_times) > 1000:
                refresh_times.clear()
            await answer_once(callback)
            dto = await (
                war_room.read(actor, clan_id, object_id, detail)
                if prefix == "wr1"
                else cwl_overview.read(actor, clan_id, object_id, detail)
            )
            if tab in {"player", "day"} and not dto.sections.get(tab):
                raise PermissionError("Выбранный объект недоступен.")
            screen = render_inspection(
                dto,
                actor,
                prefix,
                tab,
                page,
                detail,
                parts[7] if len(parts) == 9 else "all" if prefix == "wr1" else "overview",
                int(parts[8]) if len(parts) == 9 else 0,
            )
        except (ValueError, PermissionError) as exc:
            await answer_once(callback, str(exc) or "Некорректная кнопка.", show_alert=True)
            return
        await edit_callback(callback, screen.text, screen.keyboard)

    @router.message(Command("war_room", "cwl"))
    async def inspection_command(message: Message, command: CommandObject) -> None:
        if not await is_admin(message) or not message.from_user:
            await message.answer("Нет прав администратора.")
            return
        if message.chat.type != ChatType.PRIVATE:
            await message.answer("Откройте /war_room или /cwl в личном чате с ботом.")
            return
        section = "war_room" if command.command == "war_room" else "cwl"
        if not command.args:
            await send_clan_picker(message, section)
            return
        tag = await normalized_tag_or_reply(message, command.args)
        clan_id = await application.clan_id_for_tag(message.from_user.id, tag) if tag else None
        if not clan_id:
            await message.answer("Клан не найден или нет прав.")
            return
        dto = await (
            war_room.read(message.from_user.id, clan_id)
            if section == "war_room"
            else cwl_overview.read(message.from_user.id, clan_id)
        )
        screen = render_inspection(
            dto,
            message.from_user.id,
            "wr1" if section == "war_room" else "cw1",
            "all" if section == "war_room" else "overview",
        )
        await message.answer(screen.text, reply_markup=screen.keyboard)

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        if not message.from_user:
            return
        if not await is_admin(message):  # Creates/recovers the configured bootstrap record.
            if personal_enabled and message.chat.type == "private":
                await message.answer(
                    "📈 Личный раздел: /progress",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[
                            [InlineKeyboardButton(text="📈 Прокачка", callback_data="vp:accounts")]
                        ]
                    ),
                )
                return
            await message.answer("Нет прав администратора.")
            return
        await message.answer("🏠 ClanWars Stats\nВыберите раздел:", reply_markup=main_menu())

    @router.message(Command("menu"))
    async def menu_command(message: Message) -> None:
        if not await is_admin(message):
            if personal_enabled and message.chat.type == "private":
                await message.answer(
                    "📈 Личный раздел: /progress",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[
                            [InlineKeyboardButton(text="📈 Прокачка", callback_data="vp:accounts")]
                        ]
                    ),
                )
                return
            await message.answer("Нет прав администратора.")
            return
        await message.answer("🏠 ClanWars Stats\nВыберите раздел:", reply_markup=main_menu())

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        if personal_enabled and message.chat.type == "private" and not await is_admin(message):
            await message.answer(
                "/progress или /accounts — личные аккаунты и деревни\n"
                "/link_player — привязать с проверочным кодом игры\n"
                "/unlink_player — выбрать аккаунт и подтвердить отвязку\n"
                "/cancel_progress — отменить личный диалог\n"
                "Импорт, история и выбор снимка доступны кнопками. "
                "Экспорт не доказывает владение; пароль и Supercell ID не нужны.",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="📈 Прокачка", callback_data="vp:accounts")]
                    ]
                ),
            )
            return
        await message.answer(
            "/menu — открыть меню с кнопками\n/clans — мои кланы\n/add_clan #TAG — добавить клан\n/remove_clan #TAG — отключить клан\n/clan #TAG — информация\n/war #TAG — текущий КВ\n/recommendations #TAG PLAYER_TAG — рекомендации\n/settings #TAG — настройки\n/timezone #TAG Europe/Minsk — часовой пояс\n/threshold #TAG 6h ON — напоминание\n/destination #TAG group|admins — получатели\n/set_group #TAG — привязать этот чат\n/grant_admin #TAG USER_ID — выдать доступ\n/revoke_admin #TAG USER_ID — отозвать доступ\n/retry_reports #TAG — повторить неудачные доставки\n/status — состояние сервиса",
            reply_markup=main_menu(),
        )

    async def add_clan_by_tag(message: Message, tag: str) -> None:
        if not message.from_user or not await is_admin(message):
            await message.answer("Нет прав администратора.")
            return
        try:
            result = await application.add_clan(message.from_user.id, tag)
            if result.outcome is AddClanOutcome.EXISTS_WITHOUT_ACCESS:
                await message.answer(
                    "Этот клан уже зарегистрирован другим владельцем. Публичный тег не даёт доступа."
                )
                return
            if result.outcome is AddClanOutcome.OPERATOR_REQUIRED:
                await message.answer("Добавлять новые кланы может только глобальный оператор.")
                return
            clan = result.clan
            if clan is None:
                await message.answer("Не удалось подключить клан.")
                return
            labels = {
                AddClanOutcome.CREATED: "Клан подключён",
                AddClanOutcome.REENABLED: "Отслеживание клана снова включено",
                AddClanOutcome.ALREADY_OWNED: "Клан уже подключён",
            }
            await message.answer(f"{labels[result.outcome]}: {clan.clan_name} ({clan.clan_tag}).")
        except (ValueError, ClashApiError, PermissionError):
            await message.answer(
                "Не удалось получить клан из Clash of Clans API. Проверьте тег и доступность API."
            )

    @router.message(Command("add_clan"))
    async def add_clan(message: Message, command: CommandObject, state: FSMContext) -> None:
        if not await is_admin(message):
            await message.answer("Нет прав администратора.")
            return
        if command.args:
            await add_clan_by_tag(message, command.args.split()[0])
            return
        await state.set_state(AddClanForm.waiting_for_tag)
        await message.answer("Отправьте тег клана, например #P0LYQ2.")

    @router.message(AddClanForm.waiting_for_tag)
    async def add_clan_tag_reply(message: Message, state: FSMContext) -> None:
        if not message.text:
            await message.answer("Нужен текстовый тег клана, например #P0LYQ2.")
            return
        await add_clan_by_tag(message, message.text.split()[0])
        await state.clear()

    @router.message(Command("clans"))
    async def clans(message: Message) -> None:
        if not message.from_user:
            return
        if not await is_admin(message):
            await message.answer("Нет прав администратора.")
            return
        clans = await accessible_clans(message.from_user.id)
        await message.answer(
            "🏰 Мои кланы: выберите клан кнопкой." if clans else "Нет подключённых кланов.",
            reply_markup=clan_picker("clans", clans),
        )

    @router.message(Command("remove_clan"))
    async def remove_clan(message: Message, command: CommandObject) -> None:
        if not command.args:
            await message.answer("Укажите тег: /remove_clan #P0LYQ2")
            return
        tag = await normalized_tag_or_reply(message, command.args.split()[0])
        if tag is None:
            return
        if not message.from_user or not await application.disable_clan(message.from_user.id, tag):
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer("Клан отключён. История и отчёты сохранены.")

    @router.message(Command("war"))
    async def war(message: Message, command: CommandObject) -> None:
        if not command.args:
            await send_clan_picker(message, "war")
            return
        tag = await normalized_tag_or_reply(message, command.args.split()[0])
        if tag is None:
            return
        if not message.from_user:
            return
        clan_id = await application.clan_id_for_tag(message.from_user.id, tag)
        if clan_id is None:
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer(await application.war_screen(clan_id))

    @router.message(Command("clan"))
    async def clan_info(message: Message, command: CommandObject) -> None:
        if not command.args:
            await send_clan_picker(message, "clans")
            return
        tag = await normalized_tag_or_reply(message, command.args.split()[0])
        if tag is None:
            return
        if not message.from_user:
            return
        clan_id = await application.clan_id_for_tag(message.from_user.id, tag)
        if clan_id is None:
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer(await application.clan_screen(clan_id))

    @router.message(Command("recommendations"))
    async def recommendations(message: Message, command: CommandObject) -> None:
        parts = (command.args or "").split()
        if not parts:
            await send_clan_picker(message, "recommendations")
            return
        if len(parts) != 2:
            await message.answer("Формат: /recommendations #CLAN_TAG #PLAYER_TAG")
            return
        clan_tag = await normalized_tag_or_reply(message, parts[0])
        player_tag = await normalized_tag_or_reply(message, parts[1])
        if clan_tag is None or player_tag is None:
            return
        if not message.from_user:
            return
        result = await application.recommendation(message.from_user.id, clan_tag, player_tag)
        if result is None:
            await message.answer("Клан не найден или нет прав.")
            return
        marker = (
            "⚠️ Рекомендация к рассмотрению"
            if result.recommended
            else "ℹ️ Рекомендация не сформирована"
        )
        await message.answer(
            f"{marker}\n{result.reason}\nУчастий: {result.participating_wars}; пропущено: {result.missed_attacks}; плохих: {result.bad_attacks}."
        )

    @router.message(Command("settings"))
    async def settings(message: Message, command: CommandObject) -> None:
        parts = (command.args or "").split()
        if not parts:
            await send_clan_picker(message, "settings")
            return
        tag = await normalized_tag_or_reply(message, parts[0])
        if tag is None:
            return
        if not message.from_user:
            return
        clan_id = await application.clan_id_for_tag(message.from_user.id, tag)
        if clan_id is None:
            await message.answer("Клан не найден или нет прав.")
            return
        if len(parts) == 3:
            key_map = {
                "percent": "bad_attack_percentage_threshold",
                "stars": "bad_attack_stars_threshold",
                "operator": "bad_attack_operator",
                "min_wars": "minimum_participating_wars",
                "min_issues": "minimum_combined_issues",
                "polling": "polling_interval_seconds",
            }
            field = key_map.get(parts[1].lower())
            if not field:
                await message.answer("Неизвестная настройка.")
                return
            value: str | int
            if field == "bad_attack_operator":
                value = parts[2].upper()
            else:
                try:
                    value = int(parts[2])
                except ValueError:
                    await message.answer("Значение должно быть числом.")
                    return
            if field == "bad_attack_operator" and value not in {"AND", "OR"}:
                await message.answer("Оператор: AND или OR.")
                return
            if field == "polling_interval_seconds" and not 30 <= int(value) <= 3600:
                await message.answer("Polling допустим от 30 до 3600 секунд.")
                return
            if field == "bad_attack_percentage_threshold" and not 0 <= int(value) <= 100:
                await message.answer("Процент должен быть от 0 до 100.")
                return
            if field == "bad_attack_stars_threshold" and not 0 <= int(value) <= 3:
                await message.answer("Звёзды должны быть от 0 до 3.")
                return
            if field == "minimum_participating_wars" and not 3 <= int(value) <= 10:
                await message.answer("Минимум войн: от 3 до 10.")
                return
            if field == "minimum_combined_issues" and int(value) < 1:
                await message.answer("Минимум проблем должен быть не меньше 1.")
                return
            await application.update_setting(message.from_user.id, tag, field, value)
            await message.answer("Настройка сохранена.")
            return
        await message.answer(await application.settings_screen(clan_id))

    @router.message(Command("set_group"))
    async def set_group(message: Message, command: CommandObject, bot: Bot) -> None:
        if not command.args:
            await message.answer("Вызовите команду в нужной группе: /set_group #CLAN_TAG")
            return
        if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
            await message.answer("Эту команду нужно вызвать внутри нужной Telegram-группы.")
            return
        tag = await normalized_tag_or_reply(message, command.args.split()[0])
        if tag is None:
            return
        if not message.from_user:
            return
        try:
            chat = await bot.get_chat(message.chat.id)
            me = await bot.get_me()
            membership = await bot.get_chat_member(message.chat.id, me.id)
            if membership.status in {ChatMemberStatus.LEFT, ChatMemberStatus.KICKED}:
                raise PermissionError("Бот не является участником этой группы.")
            permissions = getattr(chat, "permissions", None)
            checks = (
                getattr(permissions, "can_send_messages", True),
                getattr(permissions, "can_send_documents", True),
                getattr(membership, "can_send_messages", True),
                getattr(membership, "can_send_documents", True),
            )
            if membership.status not in {
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.CREATOR,
            } and any(value is False for value in checks):
                raise PermissionError("У бота нет прав отправлять сообщения или документы.")
        except PermissionError as exc:
            await message.answer(f"Группа не привязана: {exc}")
            return
        except TelegramAPIError:
            await message.answer("Не удалось проверить доступ бота к этому чату.")
            return
        if not await application.bind_group(message.from_user.id, tag, message.chat.id):
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer("Группа привязана для уведомлений и Excel.")

    @router.message(Command("timezone"))
    async def timezone_command(message: Message, command: CommandObject) -> None:
        parts = (command.args or "").split()
        if len(parts) != 2:
            await message.answer("Формат: /timezone #CLAN Europe/Minsk")
            return
        try:
            ZoneInfo(parts[1])
            tag = client.normalized_tag(parts[0])
        except (ValueError, ZoneInfoNotFoundError):
            await message.answer("Неверный тег или IANA timezone.")
            return
        if not message.from_user or not await application.update_timezone(
            message.from_user.id, tag, parts[1]
        ):
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer("Часовой пояс сохранён.")

    @router.message(Command("threshold"))
    async def threshold_command(message: Message, command: CommandObject) -> None:
        parts = (command.args or "").split()
        if (
            len(parts) != 3
            or parts[1] not in {"24h", "18h", "12h", "6h", "45m"}
            or parts[2].upper() not in {"ON", "OFF"}
        ):
            await message.answer("Формат: /threshold #CLAN 6h ON")
            return
        try:
            tag = client.normalized_tag(parts[0])
        except ValueError:
            await message.answer("Неверный тег.")
            return
        if not message.from_user or not await application.update_threshold(
            message.from_user.id, tag, parts[1], parts[2].upper() == "ON"
        ):
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer("Настройка напоминания сохранена.")

    @router.message(Command("destination"))
    async def destination_command(message: Message, command: CommandObject) -> None:
        parts = (command.args or "").split()
        if len(parts) != 2 or parts[1].lower() not in {"group", "admins"}:
            await message.answer("Формат: /destination #CLAN group|admins")
            return
        try:
            tag = client.normalized_tag(parts[0])
        except ValueError:
            await message.answer("Неверный тег.")
            return
        if not message.from_user or not await application.update_destination(
            message.from_user.id, tag, parts[1].lower()
        ):
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer("Назначение доставки сохранено.")

    async def owner_clan_id(message: Message, raw_tag: str) -> int | None:
        if not message.from_user:
            return None
        tag = await normalized_tag_or_reply(message, raw_tag)
        if tag is None:
            return None
        clan_id = await application.clan_id_for_tag(message.from_user.id, tag)
        if clan_id is None:
            await message.answer("Клан не найден или нет прав.")
            return None
        if not await application.is_owner(message.from_user.id, clan_id):
            await message.answer("Управлять администраторами может только владелец клана.")
            return None
        return clan_id

    @router.message(Command("grant_admin"))
    async def grant_admin(message: Message, command: CommandObject) -> None:
        if not message.from_user:
            return
        parts = (command.args or "").split()
        if len(parts) != 2:
            await message.answer("Формат: /grant_admin #CLAN TELEGRAM_USER_ID")
            return
        try:
            telegram_user_id = int(parts[1])
            if telegram_user_id <= 0:
                raise ValueError
        except ValueError:
            await message.answer("Telegram user ID должен быть положительным числом.")
            return
        clan_id = await owner_clan_id(message, parts[0])
        if clan_id is None:
            return
        try:
            await application.grant_admin(message.from_user.id, clan_id, telegram_user_id)
        except PermissionError:
            await message.answer("Клан или владелец не найден.")
            return
        await message.answer(
            "Доступ администратора выдан. Получателю нужно сначала отправить боту /start."
        )

    @router.message(Command("revoke_admin"))
    async def revoke_admin(message: Message, command: CommandObject) -> None:
        if not message.from_user:
            return
        parts = (command.args or "").split()
        if len(parts) != 2:
            await message.answer("Формат: /revoke_admin #CLAN TELEGRAM_USER_ID")
            return
        try:
            telegram_user_id = int(parts[1])
        except ValueError:
            await message.answer("Telegram user ID должен быть числом.")
            return
        clan_id = await owner_clan_id(message, parts[0])
        if clan_id is None:
            return
        try:
            await application.revoke_admin(message.from_user.id, clan_id, telegram_user_id)
        except ValueError:
            await message.answer("Нельзя отозвать доступ у владельца клана.")
            return
        except PermissionError:
            await message.answer("Клан или владелец не найден.")
            return
        await message.answer("Доступ администратора отозван.")

    @router.message(Command("retry_reports"))
    async def retry_reports(message: Message, command: CommandObject) -> None:
        if not command.args:
            await message.answer("Формат: /retry_reports #CLAN")
            return
        tag = await normalized_tag_or_reply(message, command.args.split()[0])
        if tag is None:
            return
        if not message.from_user:
            return
        count = await application.retry_reports(message.from_user.id, tag)
        if count is None:
            await message.answer("Клан не найден или нет прав.")
            return
        await message.answer(f"Поставлено в очередь доставок: {count}.")

    @router.message(Command("status"))
    async def status(message: Message) -> None:
        if not message.from_user or not await is_admin(message):
            await message.answer("Нет прав администратора.")
            return
        screen = render_text(await status_screen(message.from_user.id), "nav:status", home_button())
        await message.answer(screen.text, reply_markup=screen.keyboard)

    @router.message(Command("reports"))
    async def reports_command(message: Message) -> None:
        if not await is_admin(message):
            await message.answer("Нет прав администратора.")
            return
        await send_clan_picker(message, "reports")

    dispatcher.include_router(router)
