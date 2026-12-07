"""Opt-in private Telegram UI. Military handlers and roles are not reused."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any
from zoneinfo import ZoneInfo

from aiogram import BaseMiddleware, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)
from sqlalchemy.exc import SQLAlchemyError

from app.village.canonical import Catalogue
from app.village.catalogue import load_packaged
from app.village.export import MAX_BYTES, InvalidVillageExport
from app.village.facade import VillageFacade
from app.village.hall_history import HallHistoryService
from app.village.history import HistoryService
from app.village.ingestion import ImportService
from app.village.models import VillageLink
from app.village.ownership import OwnershipService
from app.village.preferences import (
    PreferencesService,
    controls,
)
from app.village.presentation import (
    CATEGORY_NAMES,
    card_page_count,
    date_label,
    duration_label,
    object_text,
    quality_details,
    render_card,
    text_chunks,
    view_text,
)
from app.village.profile_history import ProfileHistoryService
from app.village.profile_sync import ProfileSync
from app.village.quality import quality_text
from app.village.security import OwnedAccount, PersonalAccessDenied, PersonalCallbacks, PrivateActor
from app.village.snapshots import SnapshotService
from app.village.upgrade_history import UpgradeHistoryService
from app.village.verification import VerificationUnavailable


class PersonalForm(StatesGroup):
    tag = State()
    code = State()
    export = State()


class SafePersonalErrors(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        try:
            async with asyncio.timeout(30):
                return await handler(event, data)
        except (SQLAlchemyError, TimeoutError, TelegramAPIError):
            # DB exceptions can contain raw JSON bind parameters. Never log exception bodies.
            logging.getLogger(__name__).warning("personal_operation_unavailable")
            message = (
                event
                if isinstance(event, Message)
                else event.message
                if isinstance(event, CallbackQuery)
                else None
            )
            if isinstance(message, Message):
                try:
                    async with asyncio.timeout(5):
                        await message.answer(
                            "Личный раздел временно недоступен. Повторите /progress позже."
                        )
                except (TelegramAPIError, TimeoutError):
                    pass
            return None


class BoundedDownload(io.BytesIO):
    def write(self, buffer: bytes) -> int:  # type: ignore[override]
        if self.tell() + len(buffer) > MAX_BYTES:
            raise InvalidVillageExport("Файл слишком большой.")
        return super().write(buffer)


def actor_of(message: Message, callback: CallbackQuery | None = None) -> PrivateActor:
    if callback is not None and (
        message.from_user is None
        or not message.from_user.is_bot
        or message.bot is None
        or message.from_user.id != message.bot.id
    ):
        raise PersonalAccessDenied("Откройте личное меню этого бота в ЛС.")
    user = callback.from_user if callback else message.from_user
    if user is None:
        raise PersonalAccessDenied("Личный раздел доступен в ЛС.")
    actor = PrivateActor(
        user.id,
        message.chat.id,
        message.chat.type == "private",
        user.is_bot,
        message.forward_origin is not None,
    )
    actor.require()
    return actor


def keyboard(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=data) for label, data in row]
            for row in rows
        ]
    )


async def screen(message: Message, text: str, reply_markup: InlineKeyboardMarkup) -> None:
    """Edit a bot-owned text screen; never retry FloodWait in the ownership gate.

    Photo-to-text has no editText operation, so create one text screen. An expired
    or deleted text message also permits a bounded fallback, not an error storm.
    Actor/message provenance and ownership are checked by the caller.
    """
    chunks = text_chunks(text)
    if len(chunks) > 1:
        # Large imports/warnings are exceptional. Retain every field rather than
        # truncating evidence or sending a message Telegram will reject. Normal
        # object/history navigation remains a single edited, paginated screen.
        for chunk in chunks[:-1]:
            await message.answer(chunk, parse_mode=None)
        text = chunks[-1]
    if (
        message.text
        and message.from_user is not None
        and message.from_user.is_bot
        and message.bot is not None
        and message.from_user.id == message.bot.id
    ):
        try:
            await message.edit_text(text, reply_markup=reply_markup, parse_mode=None)
            return
        except TelegramBadRequest as error:
            reason = error.message.lower()
            if "message is not modified" in reason:
                return
            if not any(
                value in reason
                for value in ("message can't be edited", "message to edit not found")
            ):
                raise
    await message.answer(text, reply_markup=reply_markup, parse_mode=None)


def create_personal_router(
    ownership: OwnershipService,
    key: bytes,
    profile_sync: ProfileSync | None = None,
    catalogue: Catalogue | None = None,
) -> Router:
    router = Router(name="personal-village")
    router.message.middleware(SafePersonalErrors())
    router.callback_query.middleware(SafePersonalErrors())
    signatures = PersonalCallbacks(key)
    catalogue = catalogue if catalogue is not None else load_packaged()
    imports = ImportService(ownership, catalogue)
    facade = VillageFacade(ownership, catalogue)
    history = HistoryService(ownership)
    upgrades = UpgradeHistoryService(ownership)
    profile_history = ProfileHistoryService(ownership)
    hall_history = HallHistoryService(ownership)
    preferences = PreferencesService(ownership)
    snapshots = SnapshotService(ownership)
    render_slots = asyncio.Semaphore(2)
    # Only message IDs returned by our own sendPhoto calls, scoped to the
    # verified owner/generation. No user messages or military screens enter it.
    # Best-effort cache: Telegram may refuse deletion; restart loses this cache.
    shown_cards: OrderedDict[tuple[int, int, str], tuple[int, ...]] = OrderedDict()

    async def discard_cards(message: Message, actor: PrivateActor, account: OwnedAccount) -> None:
        key = (actor.user_id, account.account_id, account.generation)
        ids = shown_cards.pop(key, ())
        if message.bot is None:
            return
        for identifier in ids:
            try:
                await message.bot.delete_message(actor.user_id, identifier)
            except TelegramAPIError:
                # No deletion guarantee for already delivered/saved private
                # copies. A cleanup failure cannot reopen a revoked account.
                pass

    def actions(actor: PrivateActor, account: OwnedAccount, village: str) -> InlineKeyboardMarkup:
        def signed(action: str, side: str = village) -> str:
            return signatures.issue(actor, account, side, action, int(time.time()))

        return keyboard(
            [
                [("🏡 Основная", signed("view", "h")), ("🔨 Строителя", signed("view", "b"))],
                [("📥 Импорт JSON", signed("import")), ("🖼 Карточка", signed("rerender"))],
                [
                    ("🏗 Здания и уровни", signed("d0")),
                    (
                        "📅 История улучшений" if catalogue else "📅 История наблюдений",
                        signed("hist"),
                    ),
                ],
                [("🗂 Категории", signed("g0")), ("📋 Данные и API", signed("w0"))],
                [("🏰 История ратуши", signed("e0")), ("🕒 Сохранённые снимки", signed("s0"))],
                [("Отвязать", signed("unlink")), ("← Аккаунты", "vp:accounts")],
            ]
        )

    async def menu(
        message: Message, actor: PrivateActor, page: int = 0, *, editing: bool = False
    ) -> None:
        async with ownership.account_list(actor, page) as accounts:
            rows = [
                [(a.player_tag, signatures.issue(actor, a, "h", "view", int(time.time())))]
                for a in accounts[:10]
            ]
            if page:
                rows += [[("←", f"vp:accounts:{page - 1}")]]
            if len(accounts) > 10:
                rows += [[("→", f"vp:accounts:{page + 1}")]]
            rows += [[("Привязать аккаунт", "vp:link")]]
            text = "📈 Прокачка\n\nВаши аккаунты и история уровней.\n\n" + (
                "Выберите аккаунт ниже.\n\nПервый запуск: привяжите аккаунт, затем сохраните игровой экспорт через «Импорт JSON»."
                if catalogue is not None
                else "Точные расчёты пока недоступны: каталог не подтверждён."
            )
            if editing:
                await screen(message, text, keyboard(rows))
            else:
                await message.answer(text, reply_markup=keyboard(rows), parse_mode=None)

    @router.message(Command("progress", "accounts"))
    async def entry(message: Message, state: FSMContext) -> None:
        try:
            actor = actor_of(message)
            await state.clear()
            await menu(message, actor)
        except PersonalAccessDenied as error:
            await message.answer(str(error))

    @router.message(Command("cancel_progress"))
    async def cancel(message: Message, state: FSMContext) -> None:
        try:
            actor = actor_of(message)
            await ownership.cancel(actor)
            await state.clear()
            await menu(message, actor)
        except PersonalAccessDenied as error:
            await message.answer(str(error))

    @router.message(Command("link_player"))
    async def link_alias(message: Message, state: FSMContext) -> None:
        try:
            actor_of(message)
            await state.clear()
            await state.set_state(PersonalForm.tag)
            await message.answer("Пришлите тег игрока. Отмена: /cancel_progress")
        except PersonalAccessDenied as error:
            await message.answer(str(error))

    @router.message(Command("unlink_player"))
    async def unlink_alias(message: Message, state: FSMContext) -> None:
        # Never interpret an unverified tag argument as permission to unlink.
        try:
            actor = actor_of(message)
            await state.clear()
            await menu(message, actor)
            await message.answer("Выберите свой аккаунт → Отвязать → Подтвердить отвязку.")
        except PersonalAccessDenied as error:
            await message.answer(str(error))

    @router.callback_query(F.data.startswith("vp:"))
    async def navigation(query: CallbackQuery, state: FSMContext) -> None:
        if not isinstance(query.message, Message):
            await query.answer("Откройте /progress в ЛС.", show_alert=True)
            return
        await query.answer()
        try:
            actor = actor_of(query.message, query)
            await state.clear()
            if query.data == "vp:link":
                await state.set_state(PersonalForm.tag)
                await query.message.answer("Пришлите тег игрока. Отмена: /cancel_progress")
            elif query.data == "vp:accounts" or (query.data or "").startswith("vp:accounts:"):
                parts = (query.data or "").split(":")
                await menu(
                    query.message, actor, int(parts[2]) if len(parts) == 3 else 0, editing=True
                )
        except (PersonalAccessDenied, ValueError, TimeoutError):
            await query.message.answer("Личное меню недоступно. Откройте /progress в ЛС.")

    @router.message(PersonalForm.tag, F.text)
    async def tag(message: Message, state: FSMContext) -> None:
        try:
            actor = actor_of(message)
            nonce = await ownership.begin(actor, message.text or "")
            await state.set_data({"nonce": nonce})
            await state.set_state(PersonalForm.code)
            await message.answer(
                "Пришлите проверочный код игрока из настроек игры. Не пароль/Supercell ID. "
                "Код используется один раз и не сохраняется; сообщение попробую удалить."
            )
        except (PersonalAccessDenied, ValueError):
            await message.answer("Неверный тег или недоступный личный раздел.")

    @router.message(PersonalForm.code, F.text)
    async def code(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        await state.clear()
        try:
            actor = actor_of(message)
            await ownership.verify_and_link(actor, str(data.get("nonce", "")), message.text or "")
            await menu(message, actor)
        except (PersonalAccessDenied, VerificationUnavailable) as error:
            await message.answer(str(error))
        finally:
            try:
                await message.delete()
            except TelegramAPIError:
                pass

    @router.callback_query(F.data.startswith("vp1:"))
    async def account_action(query: CallbackQuery, state: FSMContext) -> None:
        if not isinstance(query.message, Message):
            await query.answer("Откройте /progress в ЛС.", show_alert=True)
            return
        await query.answer()
        try:
            actor = actor_of(query.message, query)
            data = query.data or ""
            accounts = await ownership.accounts(actor)
            account = next((a for a in accounts if str(a.link_id) == data.split(":")[1]), None)
            if account is None:
                raise PersonalAccessDenied("Аккаунт недоступен.")
            side, action = signatures.check(actor, account, data, int(time.time()))
            if action == "api":
                if profile_sync is None:
                    raise ValueError("Personal API polling disabled")
                accepted = await profile_sync.request(actor, account.link_id, account.generation)
                async with ownership.disclosure(actor, account.link_id, account.generation):
                    await screen(
                        query.message,
                        "Обновление профиля поставлено в отдельную очередь. Постройки и таймеры не обновятся: для них нужен экспорт."
                        if accepted
                        else "Запрос уже обрабатывается или действует ограничение 5 минут. Просмотр не запускает запросы API.",
                        actions(actor, account, side),
                    )
            elif action == "import":
                async with ownership.disclosure(actor, account.link_id, account.generation):
                    await state.set_data(
                        {"link": account.link_id, "generation": account.generation}
                    )
                    await state.set_state(PersonalForm.export)
                    await query.message.answer(
                        "Пришлите JSON экспорта текстом или файлом. Отмена: /cancel_progress"
                    )
            elif action == "tz":
                async with ownership.disclosure(actor, account.link_id, account.generation):
                    await screen(
                        query.message,
                        "Часовой пояс календарной истории:",
                        keyboard(
                            [
                                [
                                    (
                                        zone,
                                        signatures.issue(
                                            actor, account, side, f"tz{i}", int(time.time())
                                        ),
                                    )
                                ]
                                for i, zone in enumerate(("Europe/Minsk", "UTC", "Europe/Moscow"))
                            ]
                            + [
                                [
                                    (
                                        "К деревне",
                                        signatures.issue(
                                            actor, account, side, "view", int(time.time())
                                        ),
                                    )
                                ]
                            ]
                        ),
                    )
            elif action in {"tz0", "tz1", "tz2"}:
                await preferences.save_timezone(
                    actor,
                    account.link_id,
                    account.generation,
                    ("Europe/Minsk", "UTC", "Europe/Moscow")[int(action[-1])],
                )
                async with ownership.disclosure(actor, account.link_id, account.generation):
                    await screen(
                        query.message,
                        "Часовой пояс сохранён. Игровой прогресс не изменён.",
                        actions(actor, account, side),
                    )
            elif (
                action in {"cost", "time", "settings", "rates", "rsave", "rcancel", "rback"}
                or action.startswith(("p", "u"))
                and action != "unlink"
            ):
                await state.clear()
                async with ownership.disclosure(actor, account.link_id, account.generation):
                    await screen(
                        query.message,
                        "Расчёты стоимости и сроков удалены. Используйте текущие уровни и максимумы TH/BH.",
                        actions(actor, account, side),
                    )
            elif action == "unlink":
                async with ownership.disclosure(actor, account.link_id, account.generation):
                    confirm = signatures.issue(actor, account, side, "remove", int(time.time()))
                    await query.message.answer(
                        "Отвязать аккаунт? История сохраняется, доступ закрывается.",
                        reply_markup=keyboard(
                            [[("Подтвердить отвязку", confirm), ("Отмена", "vp:accounts")]]
                        ),
                    )
            elif action == "remove":
                await ownership.unlink(actor, account.link_id, account.generation, confirmed=True)
                await discard_cards(query.message, actor, account)
                await state.clear()
                await menu(query.message, actor, editing=True)
            elif action.startswith("s") and action != "settings":
                page = int(action[1:])
                async with snapshots.choices(
                    actor, account.link_id, account.generation, page
                ) as snapshot_page:
                    snapshot_rows = [
                        [
                            (
                                f"№{item.id} · "
                                + (
                                    item.capture_at.strftime("%Y-%m-%d %H:%M UTC")
                                    if item.capture_at
                                    else "дата неизвестна"
                                ),
                                signatures.issue(
                                    actor, account, side, f"x{item.id}", int(time.time())
                                ),
                            )
                        ]
                        for item in snapshot_page.items
                    ]
                    nav = []
                    if page:
                        nav.append(
                            (
                                "←",
                                signatures.issue(
                                    actor, account, side, f"s{page - 1}", int(time.time())
                                ),
                            )
                        )
                    if snapshot_page.has_more and page < 999:
                        nav.append(
                            (
                                "→",
                                signatures.issue(
                                    actor, account, side, f"s{page + 1}", int(time.time())
                                ),
                            )
                        )
                    snapshot_rows += [nav, [("← Аккаунты", "vp:accounts")]]
                    await screen(
                        query.message,
                        "Сохранённые снимки. Выбор только показывает данные и не заменяет текущее состояние."
                        + (
                            "\nСнимков пока нет: используйте Импорт JSON."
                            if not snapshot_page.items
                            else ""
                        ),
                        keyboard(snapshot_rows),
                    )
            elif action == "hall" or action.startswith("e"):
                page = int(action[1:]) if action.startswith("e") else 0
                async with ownership.authorized_session(
                    actor, account.link_id, account.generation
                ) as (session, _):
                    link = await session.get(VillageLink, account.link_id)
                    assert link is not None
                    hall_zone = controls(link.preferences)["timezone"]
                if catalogue is not None:
                    async with hall_history.episodes(
                        actor,
                        account.link_id,
                        account.generation,
                        "home" if side == "h" else "builder",
                        page=page,
                    ) as episodes:
                        rows = []
                        for episode in episodes.episodes:
                            rows.append(f"Ратуша {episode.hall}:")
                            rows.append(
                                "Начало не наблюдалось."
                                if episode.start_lower is None
                                else f"Повышение: ({date_label(episode.start_lower, hall_zone)}, {date_label(episode.start_upper, hall_zone)}]."
                            )
                            rows.append(
                                "Full не подтверждён."
                                if episode.full_upper is None
                                else f"Первое наблюдение full V1: {date_label(episode.full_upper, hall_zone)} · {episode.full_catalogue}."
                            )
                            if episode.duration_upper_seconds is not None:
                                rows.append(
                                    f"До full: {duration_label(episode.duration_lower_seconds)} — {duration_label(episode.duration_upper_seconds)} (интервал, не точная длительность)."
                                )
                            if (
                                episode.promoted_observed_at is not None
                                and episode.full_upper is None
                            ):
                                rows.append(
                                    "Следующее повышение наблюдалось без подтверждённого full этого этапа."
                                )
                        nav = [("← Аккаунты", "vp:accounts")]
                        if page:
                            nav.insert(
                                0,
                                (
                                    "←",
                                    signatures.issue(
                                        actor, account, side, f"e{page - 1}", int(time.time())
                                    ),
                                ),
                            )
                        if episodes.has_more and page < 999:
                            nav.append(
                                (
                                    "→",
                                    signatures.issue(
                                        actor, account, side, f"e{page + 1}", int(time.time())
                                    ),
                                )
                            )
                        await screen(
                            query.message,
                            "Этапы TH/BH, без снаряжения. Даты — границы наблюдений; первый импорт не является датой повышения.\n"
                            f"Часовой пояс: {hall_zone}.\n"
                            + "\n".join(
                                rows or ["Недостаточно датированных расчётных наблюдений."]
                            ),
                            keyboard([nav]),
                        )
                    return
                async with history.observed_halls(
                    actor,
                    account.link_id,
                    account.generation,
                    "home" if side == "h" else "builder",
                    page=page,
                ) as halls:
                    rows = [
                        f"{date_label(h.capture_at, hall_zone)} · уровень {h.level if h.level is not None else 'неизвестен'}"
                        for h in halls.observations
                    ]
                    nav = []
                    if page:
                        nav.append(
                            (
                                "←",
                                signatures.issue(
                                    actor, account, side, f"e{page - 1}", int(time.time())
                                ),
                            )
                        )
                    if halls.has_more and page < 999:
                        nav.append(
                            (
                                "→",
                                signatures.issue(
                                    actor, account, side, f"e{page + 1}", int(time.time())
                                ),
                            )
                        )
                    await screen(
                        query.message,
                        "История наблюдений TH/BH. Первый импорт не означает дату повышения.\n"
                        "Дата достижения full и скорость до full неизвестны без подтверждённого каталога.\n"
                        + "\n".join(rows or ["Датированных наблюдений этой ратуши нет."]),
                        reply_markup=keyboard([nav, [("← Аккаунты", "vp:accounts")]]),
                    )
            elif action.startswith("j"):
                if catalogue is None:
                    async with ownership.disclosure(actor, account.link_id, account.generation):
                        await screen(
                            query.message,
                            "Каталог для сопоставления API-уровней не установлен.",
                            actions(actor, account, side),
                        )
                    return
                page = int(action[1:])
                async with profile_history.page(
                    actor,
                    account.link_id,
                    account.generation,
                    "home" if side == "h" else "builder",
                    catalogue.version,
                    page,
                ) as result:
                    definitions = {d.key: d for d in catalogue.definitions}
                    body = []
                    for item in result.changes:
                        summary: dict[str, int] = {}
                        for milestone_key, count in item.change.completed:
                            definition = definitions.get(milestone_key.rsplit(":", 1)[0])
                            category = (
                                CATEGORY_NAMES.get(definition.category, definition.category)
                                if definition
                                else "Другие"
                            )
                            summary[category] = summary.get(category, 0) + count
                        body.append(
                            f"Ответы {item.before_received.isoformat()} → {item.after_received.isoformat()}: "
                            + (
                                ", ".join(
                                    f"{name}: {n} шагов" for name, n in sorted(summary.items())
                                )
                                or "новых сопоставимых завершённых уровней нет"
                            )
                            + ("; ратуша изменилась" if item.hall_changed else "")
                            + (
                                "; регрессия/неполнота — часть объектов не сопоставлялась"
                                if item.change.regressions or item.change.noncomparable
                                else ""
                            )
                        )
                    nav = [
                        (
                            "К деревне",
                            signatures.issue(actor, account, side, "view", int(time.time())),
                        )
                    ]
                    for label, target in (("←", page - 1), ("→", page + 1)):
                        if 0 <= target <= 999 and (target < page or result.has_more):
                            nav.append(
                                (
                                    label,
                                    signatures.issue(
                                        actor, account, side, f"j{target}", int(time.time())
                                    ),
                                )
                            )
                    await screen(
                        query.message,
                        f"Изменения уровней API · {catalogue.version}\n"
                        "Это даты ответов, не точные игровые даты. Не прибавлять к истории экспорта: изменения могут совпадать. API не подтверждает полный месяц, здания, таймеры или full.\n"
                        + "\n".join(
                            body
                            or [
                                "Первый ответ — baseline, не завершённые улучшения."
                                if result.baseline_only
                                else "Сопоставимых ответов этой версии пока нет."
                            ]
                        ),
                        keyboard([nav, [("← Аккаунты", "vp:accounts")]]),
                    )
            elif action == "hist" or action.startswith("m"):
                async with ownership.authorized_session(
                    actor, account.link_id, account.generation
                ) as (session, _):
                    link = await session.get(VillageLink, account.link_id)
                    assert link is not None
                    zone = controls(link.preferences)["timezone"]
                    now = ownership.clock().astimezone(ZoneInfo(zone))
                year, number, page = now.year, now.month, 0
                if action.startswith("m"):
                    year, number, page = 1970 + int(action[1:4]), int(action[4:6]), int(action[6:9])
                    if (year, number) > (now.year, now.month):
                        raise ValueError("Future month")

                def month_button(label: str, index: int, page: int = 0) -> tuple[str, str]:
                    y, m = divmod(index, 12)
                    code = f"m{y - 1970:03}{m + 1:02}{page:03}"
                    return label, signatures.issue(actor, account, side, code, int(time.time()))

                index = year * 12 + number - 1
                if catalogue is not None:
                    async with upgrades.month(
                        actor,
                        account.link_id,
                        account.generation,
                        "home" if side == "h" else "builder",
                        year,
                        number,
                        zone,
                        catalogue=catalogue.version,
                        page=page,
                    ) as completed:
                        nav = []
                        if index > 1970 * 12:
                            nav.append(month_button("Предыдущий месяц", index - 1))
                        if index < now.year * 12 + now.month - 1:
                            nav.append(month_button("Следующий месяц", index + 1))
                        paging = []
                        if page:
                            paging.append(month_button("← Страница", index, page - 1))
                        if completed.has_more and page < 999:
                            paging.append(month_button("Страница →", index, page + 1))
                        body = []
                        for label, observed in (
                            ("Первое наблюдение месяца", completed.start_observed),
                            ("Последнее наблюдение месяца", completed.end_observed),
                        ):
                            if observed is not None:
                                body.append(
                                    f"{label}: {date_label(observed.at, zone)} · "
                                    f"{observed.completed}/{observed.total} шагов · "
                                    + (
                                        "полный scope"
                                        if observed.exact
                                        else "только известная часть"
                                    )
                                    + "; maxed по модели: "
                                    + (
                                        str(sum(n for _, n in observed.maxed))
                                        if observed.maxed_known
                                        else "неизвестно (архивная модель)"
                                    )
                                    + ". Это дата наблюдения, не граница месяца."
                                )
                        if completed.start_observed is None and completed.end_observed is None:
                            body.append(
                                "Прогресс на краях месяца неизвестен: нет сопоставимого наблюдения или архивной сводки; это не ноль."
                            )
                        body.append(
                            "Смена TH/BH или каталога меняет цель, а не уменьшает выполненные улучшения."
                        )
                        for change in completed.intervals:
                            total = sum(n for _, n in change.completed)
                            body.append(
                                f"({date_label(change.lower, zone)}, {date_label(change.upper, zone)}]: "
                                f"{total} шагов"
                                + (" · месяц неопределён" if not change.confirmed_in_month else "")
                                + (
                                    " · конфликт/неполнота"
                                    if change.quality != "OBSERVED"
                                    or change.regressions
                                    or change.noncomparable
                                    else ""
                                )
                            )
                        await screen(
                            query.message,
                            f"Завершённые шаги {year}-{number:02d} ({zone}), по наблюдаемой сопоставимой части.\n"
                            f"В этом месяце подтверждено: {completed.confirmed_total}. "
                            f"Пересекают границу месяцев: {completed.uncertain_total} (не суммировать с соседними месяцами).\n"
                            f"Каталог: {catalogue.version}. Первый снимок — baseline, не выполненные за месяц улучшения.\n"
                            + "\n".join(
                                f"{CATEGORY_NAMES.get(category, category)}: подтверждено {checked}, на границах {uncertain}."
                                for category, checked, uncertain in completed.categories
                            )
                            + "\n"
                            + "\n".join(body[:12])
                            + (
                                "\nПродолжение интервалов — следующая страница."
                                if len(body) > 12
                                else ""
                            ),
                            keyboard([nav, paging, [("← Аккаунты", "vp:accounts")]]),
                        )
                    return
                async with history.month(
                    actor,
                    account.link_id,
                    account.generation,
                    year,
                    number,
                    timezone=zone,
                    page=page,
                ) as month:
                    nav = []
                    if index > 1970 * 12:
                        nav.append(month_button("Предыдущий месяц", index - 1))
                    if index < now.year * 12 + now.month - 1:
                        nav.append(month_button("Следующий месяц", index + 1))
                    paging = []
                    if page:
                        paging.append(month_button("← Страница", index, page - 1))
                    if month.has_more and page < 999:
                        paging.append(month_button("Страница →", index, page + 1))
                    body = [
                        f"{c.section}: ({c.lower_at.isoformat()}, {c.upper_at.isoformat()}]"
                        + (" · конфликт" if c.quality == "CONFLICT" else "")
                        for c in month.intervals
                    ]
                    await screen(
                        query.message,
                        f"Наблюдения {month.year}-{month.month:02d} ({month.timezone}): "
                        f"{month.observation_count}; без даты всего: {month.undated_observation_count}.\n"
                        "Это изменения наблюдений, не число выполненных улучшений. "
                        "Скорость до фулла пока не рассчитана.\n"
                        + (
                            "Старые наблюдения ещё индексируются; история неполная.\n"
                            if month.chronology_pending
                            else ""
                        )
                        + "\n".join(body),
                        reply_markup=keyboard([nav, paging, [("← Аккаунты", "vp:accounts")]]),
                    )
            else:
                async with facade.view(
                    actor,
                    account.link_id,
                    account.generation,
                    "home" if side == "h" else "builder",
                    observation_id=int(action[1:]) if action.startswith(("x", "k")) else None,
                ) as view:
                    markup = actions(actor, account, side)
                    if action.startswith(("x", "k")):
                        number = int(action[1:])
                        markup = keyboard(
                            [
                                [
                                    (
                                        "Основная",
                                        signatures.issue(
                                            actor, account, "h", f"x{number}", int(time.time())
                                        ),
                                    ),
                                    (
                                        "Строителя",
                                        signatures.issue(
                                            actor, account, "b", f"x{number}", int(time.time())
                                        ),
                                    ),
                                ],
                                [
                                    (
                                        "Карточка этого снимка",
                                        signatures.issue(
                                            actor, account, side, f"k{number}", int(time.time())
                                        ),
                                    )
                                ],
                                [
                                    (
                                        "Другой снимок",
                                        signatures.issue(
                                            actor, account, side, "s0", int(time.time())
                                        ),
                                    ),
                                    (
                                        "Текущее состояние",
                                        signatures.issue(
                                            actor, account, side, "view", int(time.time())
                                        ),
                                    ),
                                ],
                            ]
                        )
                    if action.startswith("a"):
                        page = int(action[1:])
                        profile = json.loads(view.profile_json) if view.profile_json else {}
                        api_village = "home" if side == "h" else "builderBase"
                        profile_items = [
                            f"{collection} · {item['name']}: уровень {item['level']}"
                            for collection in ("troops", "heroes", "spells", "heroEquipment")
                            for item in profile.get(collection, [])
                            if item["village"] == api_village
                        ]
                        total = max(1, (len(profile_items) + 11) // 12)
                        if page >= total:
                            raise ValueError("Invalid API profile page")
                        nav = []
                        if page:
                            nav.append(
                                (
                                    "←",
                                    signatures.issue(
                                        actor, account, side, f"a{page - 1}", int(time.time())
                                    ),
                                )
                            )
                        if page + 1 < total:
                            nav.append(
                                (
                                    "→",
                                    signatures.issue(
                                        actor, account, side, f"a{page + 1}", int(time.time())
                                    ),
                                )
                            )
                        nav.append(
                            (
                                "К деревне",
                                signatures.issue(actor, account, side, "view", int(time.time())),
                            )
                        )
                        await screen(
                            query.message,
                            f"Профиль API · страница {page + 1}/{total}\n"
                            "Уровни — ответ API, не полный снимок деревни. Глобальный maxLevel не используется как cap текущей ратуши. Снаряжение вне расчётов.\n"
                            + (
                                f"Проверен {view.profile_checked_at.isoformat()}. Дата игрового состояния неизвестна.\n"
                                if view.profile_checked_at
                                else "Профиль ещё не получен.\n"
                            )
                            + (
                                "Последний опрос неуспешен; данные могут быть устаревшими.\n"
                                if view.profile_error
                                else ""
                            )
                            + "\n".join(profile_items[page * 12 : (page + 1) * 12]),
                            keyboard([nav]),
                        )
                    elif action == "rerender" or action.startswith("k"):
                        try:
                            async with render_slots:
                                pages = card_page_count(view)
                                # Render bounded pages before sending any, so a
                                # font/layout failure yields one text fallback.
                                images = [await asyncio.to_thread(render_card, view)]
                                for page in range(1, pages):
                                    images.append(
                                        await asyncio.to_thread(render_card, view, page=page)
                                    )
                            await discard_cards(query.message, actor, account)
                            card_key = (actor.user_id, account.account_id, account.generation)
                            for page, image in enumerate(images, 1):
                                sent = await query.message.answer_photo(
                                    BufferedInputFile(image, filename=f"village-{page}.png"),
                                    reply_markup=markup,
                                )
                                shown_cards[card_key] = tuple(
                                    sorted(set(shown_cards.get(card_key, ()) + (sent.message_id,)))
                                )
                                shown_cards.move_to_end(card_key)
                                while len(shown_cards) > 512:
                                    shown_cards.popitem(last=False)
                        except (OSError, ValueError):
                            await screen(query.message, view_text(view), markup)
                    else:
                        if action.startswith("w"):
                            page = int(action[1:])
                            details = quality_details(view)
                            total = max(1, (len(details) + 1) // 2)
                            if page >= total:
                                raise ValueError("Invalid warning page")
                            nav = [
                                (
                                    "К деревне",
                                    signatures.issue(
                                        actor, account, side, "view", int(time.time())
                                    ),
                                )
                            ]
                            if page:
                                nav.insert(
                                    0,
                                    (
                                        "←",
                                        signatures.issue(
                                            actor, account, side, f"w{page - 1}", int(time.time())
                                        ),
                                    ),
                                )
                            if page + 1 < total:
                                nav.append(
                                    (
                                        "→",
                                        signatures.issue(
                                            actor, account, side, f"w{page + 1}", int(time.time())
                                        ),
                                    )
                                )
                            await screen(
                                query.message,
                                f"📋 Качество данных · {page + 1}/{total}\n\n"
                                + "\n\n".join(details[page * 2 : (page + 1) * 2]),
                                keyboard(
                                    [
                                        nav,
                                        [
                                            (
                                                "👤 Профиль API",
                                                signatures.issue(
                                                    actor, account, side, "a0", int(time.time())
                                                ),
                                            ),
                                            (
                                                "📊 Изменения API",
                                                signatures.issue(
                                                    actor, account, side, "j0", int(time.time())
                                                ),
                                            ),
                                        ],
                                        *(
                                            [
                                                [
                                                    (
                                                        "🔄 Обновить API",
                                                        signatures.issue(
                                                            actor,
                                                            account,
                                                            side,
                                                            "api",
                                                            int(time.time()),
                                                        ),
                                                    )
                                                ]
                                            ]
                                            if profile_sync
                                            else []
                                        ),
                                        [
                                            (
                                                "⚙️ Часовой пояс",
                                                signatures.issue(
                                                    actor, account, side, "tz", int(time.time())
                                                ),
                                            )
                                        ],
                                        [("← Аккаунты", "vp:accounts")],
                                    ]
                                ),
                            )
                        elif action.startswith("g"):
                            page = int(action[1:])
                            categories = sorted(
                                {o.category for o in view.projection.objects}
                                if view.projection is not None
                                else {s.section for s in view.sections}
                            )
                            total = max(1, (len(categories) + 7) // 8)
                            if page >= total:
                                raise ValueError("Invalid category page")
                            category_choices = [
                                [
                                    (
                                        CATEGORY_NAMES.get(name, name),
                                        signatures.issue(
                                            actor,
                                            account,
                                            side,
                                            f"c{index:03}p0000",
                                            int(time.time()),
                                        ),
                                    )
                                ]
                                for index, name in enumerate(categories)
                                if page * 8 <= index < (page + 1) * 8
                            ]
                            nav = [
                                (
                                    "Все объекты",
                                    signatures.issue(actor, account, side, "d0", int(time.time())),
                                ),
                                (
                                    "К деревне",
                                    signatures.issue(
                                        actor, account, side, "view", int(time.time())
                                    ),
                                ),
                            ]
                            for label, target in (("←", page - 1), ("→", page + 1)):
                                if 0 <= target < total:
                                    nav.append(
                                        (
                                            label,
                                            signatures.issue(
                                                actor, account, side, f"g{target}", int(time.time())
                                            ),
                                        )
                                    )
                            await screen(
                                query.message,
                                f"Категории объектов {page + 1}/{total}.\n"
                                "Фильтр меняет только просмотр: общий расчёт и история сохраняют все поддерживаемые категории, кроме снаряжения и помощников.",
                                keyboard(category_choices + [nav, [("← Аккаунты", "vp:accounts")]]),
                            )
                        elif action.startswith("d") or action.startswith("c") and action != "cost":
                            page = int(action[1:]) if action.startswith("d") else int(action[5:])
                            records = [
                                (s.section, r)
                                for s in view.sections
                                for r in json.loads(s.records_json)
                            ]
                            objects = view.projection.objects if view.projection is not None else ()
                            category = None
                            if action.startswith("c"):
                                categories = sorted(
                                    {o.category for o in objects}
                                    if view.projection is not None
                                    else {s.section for s in view.sections}
                                )
                                index = int(action[1:4])
                                if index >= len(categories):
                                    raise ValueError("Invalid category")
                                category = categories[index]
                                objects = tuple(o for o in objects if o.category == category)
                                records = [(name, r) for name, r in records if name == category]
                            count = len(objects) if view.projection is not None else len(records)

                            def object_action(target: int) -> str:
                                return (
                                    f"c{int(action[1:4]):03}p{target:04}"
                                    if category is not None
                                    else f"d{target}"
                                )

                            page_size = 4 if view.projection is not None else 12
                            total = max(1, (count + page_size - 1) // page_size)
                            if page >= total:
                                raise ValueError("Invalid page")
                            if view.projection is not None:
                                rows = [
                                    object_text(o, view.projection)
                                    for o in objects[page * 4 : (page + 1) * 4]
                                ]
                            else:
                                rows = [
                                    f"{name} · ID {r['data_id']}: уровень {r['level']}, количество {r['count']}"
                                    + (" · улучшается" if r["timer"] is not None else "")
                                    for name, r in records[
                                        page * page_size : (page + 1) * page_size
                                    ]
                                ]
                            nav = []
                            if page:
                                nav.append(
                                    (
                                        "←",
                                        signatures.issue(
                                            actor,
                                            account,
                                            side,
                                            object_action(page - 1),
                                            int(time.time()),
                                        ),
                                    )
                                )
                            if page + 1 < total:
                                nav.append(
                                    (
                                        "→",
                                        signatures.issue(
                                            actor,
                                            account,
                                            side,
                                            object_action(page + 1),
                                            int(time.time()),
                                        ),
                                    )
                                )
                            nav.append(
                                (
                                    "Категории",
                                    signatures.issue(actor, account, side, "g0", int(time.time())),
                                )
                            )
                            nav.append(
                                (
                                    "К деревне",
                                    signatures.issue(
                                        actor, account, side, "view", int(time.time())
                                    ),
                                )
                            )
                            await screen(
                                query.message,
                                f"Объекты{(' · ' + category) if category is not None else ''} {page + 1}/{total}; "
                                + (
                                    "максимум для текущей ратуши.\n"
                                    if view.projection is not None
                                    else "максимум неизвестен без каталога.\n"
                                )
                                + "\n".join(rows or ["Нет сохранённых объектов."]),
                                reply_markup=keyboard([nav, [("← Аккаунты", "vp:accounts")]]),
                            )
                        else:
                            await screen(
                                query.message,
                                view_text(view),
                                reply_markup=markup,
                            )
        except (PersonalAccessDenied, ValueError, TimeoutError) as error:
            await query.message.answer(
                str(error)
                if isinstance(error, PersonalAccessDenied)
                else "Операция недоступна. Откройте /progress заново."
            )

    @router.message(PersonalForm.export)
    async def upload(message: Message, state: FSMContext) -> None:
        try:
            actor = actor_of(message)
            data = await state.get_data()
            raw: bytes | str = message.text or ""
            if message.document:
                if message.document.file_size is None or message.document.file_size > MAX_BYTES:
                    raise InvalidVillageExport("Файл должен быть не больше 1 МиБ.")
                output = BoundedDownload()
                if message.bot is None:
                    raise ValueError("Unbound Telegram message")
                async with asyncio.timeout(10):
                    await message.bot.download(message.document, destination=output, timeout=10)
                raw = output.getvalue()
            preview = await imports.preview(actor, int(data["link"]), str(data["generation"]), raw)
            await state.clear()
            identity = not preview.identity_confirmed
            label = "Подтверждаю: это выбранный аккаунт" if identity else "Сохранить"
            prefix = "vpi:y:" if identity else "vpi:n:"
            async with ownership.disclosure(
                actor, int(data["link"]), str(data["generation"])
            ) as selected:
                await message.answer(
                    f"Предпросмотр {selected.player_tag}; история ещё не изменена.\n"
                    f"TH: {preview.home_hall if preview.home_hall is not None else '?'}; "
                    f"BH: {preview.builder_hall if preview.builder_hall is not None else '?'}.\n"
                    f"Дата игрового снимка: {preview.source_at.isoformat() if preview.source_at else 'неизвестна'}.\n"
                    "Источник — экспорт владельца. Все ID сохраняются; точность конкретного снимка проверяется после подтверждения по установленному каталогу.\n"
                    + "\n".join(quality_text(q) for q in preview.quality)
                    + (
                        "\nВ экспорте нет тега: требуется отдельное подтверждение аккаунта."
                        if identity
                        else ""
                    ),
                    reply_markup=keyboard(
                        [[(label, prefix + preview.nonce), ("Отмена", "vpi:c:" + preview.nonce)]]
                    ),
                )
        except (PersonalAccessDenied, InvalidVillageExport, ValueError, KeyError, TimeoutError):
            await message.answer(
                "Импорт отклонён. Проверьте JSON и выбранный аккаунт; /progress для возврата."
            )

    @router.callback_query(F.data.startswith("vpi:"))
    async def confirm(query: CallbackQuery, state: FSMContext) -> None:
        if not isinstance(query.message, Message):
            await query.answer("Откройте /progress в ЛС.", show_alert=True)
            return
        await query.answer()
        try:
            actor = actor_of(query.message, query)
            _, decision, nonce = (query.data or "").split(":")
            if decision not in {"y", "n", "c"}:
                raise ValueError
            link, generation, digest = await imports.resolve_preview(actor, nonce)
            if decision == "c":
                await imports.cancel(actor, link, generation, nonce)
            else:
                result = await imports.confirm(
                    actor, link, generation, nonce, digest, confirm_identity=decision == "y"
                )
                async with ownership.disclosure(actor, link, generation):
                    await query.message.answer(
                        f"Сохранено наблюдение №{result.observation_id}.\n"
                        + "\n".join(quality_text(q) for q in result.quality)
                    )
            if decision == "c":
                await query.message.answer("Импорт отменён.")
            await state.clear()
            await menu(query.message, actor)
        except (PersonalAccessDenied, ValueError):
            await query.message.answer("Импорт устарел или недоступен.")

    return router


def callback_key(bot_token: str) -> bytes:
    return hashlib.sha256(("personal-callbacks-v1:" + bot_token).encode()).digest()
