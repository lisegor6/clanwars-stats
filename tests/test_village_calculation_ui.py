"""Calculated screens through actual Dispatcher and isolated PostgreSQL."""

import asyncio
import io
import json
import threading
from dataclasses import replace
from datetime import timedelta

import pytest
from aiogram import Dispatcher
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageText,
    SendMessage,
    SendPhoto,
)
from PIL import Image
from sqlalchemy import func, select
from test_village_canonical import calculate, record, tower
from test_village_hall_episodes import catalogue, data
from test_village_ingestion import ACTOR, NOW, accept
from test_village_navigation import signed
from test_village_ui import KEY, click

from app.village.canonical import Definition, Transition, project
from app.village.facade import VillageFacade, VillageView
from app.village.models import VillageCalculationPoint, VillageObservation, VillageUpgradeInterval
from app.village.presentation import (
    card_page_count,
    card_text,
    date_label,
    duration_label,
    object_text,
    render_card,
    text_chunks,
    view_text,
)
from app.village.router import create_personal_router
from app.village.security import OwnedAccount

pytest_plugins = ("test_village_ui",)


@pytest.fixture
async def calculated_ui(ui):
    _, bot, recording, imports, account = ui
    imports.catalogue = catalogue()
    await accept(imports, account, data(3, 2, NOW))
    dispatcher = Dispatcher()
    dispatcher.include_router(
        create_personal_router(imports.ownership, KEY, catalogue=imports.catalogue)
    )
    return dispatcher, bot, recording, imports, account


async def fingerprint(factory):
    async with factory() as session:
        return tuple(
            [
                await session.scalar(select(func.count()).select_from(t))
                for t in (VillageCalculationPoint, VillageObservation, VillageUpgradeInterval)
            ]
        )


@pytest.mark.parametrize(
    "action",
    ["view", "cost", "time", "d0", "g0", "c000p0000", "w0", "hall", "hist", "rerender", "j0"],
)
async def test_calculated_buttons_never_write_game_history(calculated_ui, pg_factory, action):
    _, _, recording, _, account = calculated_ui
    before = await fingerprint(pg_factory)
    await click(calculated_ui, signed(account, action))
    assert await fingerprint(pg_factory) == before
    assert sum(isinstance(c, AnswerCallbackQuery) for c in recording.calls) == 1
    payloads = [
        c for c in recording.calls if isinstance(c, (SendMessage, EditMessageText, SendPhoto))
    ]
    assert payloads
    for payload in payloads:
        if isinstance(payload, (SendMessage, EditMessageText)):
            assert len(payload.text.encode("utf-16-le")) // 2 <= 4096
            assert "Операция недоступна" not in payload.text
        for row in payload.reply_markup.inline_keyboard:
            for button in row:
                assert len(button.callback_data.encode()) <= 64


async def test_calculated_object_details_and_same_dto_card(calculated_ui):
    _, _, recording, imports, account = calculated_ui
    await click(calculated_ui, signed(account, "d0"))
    assert "Synthetic hero" in recording.calls[-1].text
    assert "2 / 3" in recording.calls[-1].text
    async with VillageFacade(imports.ownership, imports.catalogue).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert view.projection is not None
        assert view.projection.progress.completed == 5  # hall 1–3 + hero 1–2
        assert "5 / 6" in view_text(view)
        with Image.open(io.BytesIO(render_card(view))) as image:
            assert image.width == 1080 and image.height <= 4096


async def test_category_filter_is_not_a_calculation_scope(calculated_ui, pg_factory):
    _, _, recording, imports, account = calculated_ui
    before = await fingerprint(pg_factory)
    await click(calculated_ui, signed(account, "g0"))
    payload = recording.calls[-1]
    assert "Фильтр меняет только просмотр" in payload.text
    buttons = {b.text: b.callback_data for row in payload.reply_markup.inline_keyboard for b in row}
    await click(calculated_ui, buttons["Герои"])
    assert "Synthetic hero" in recording.calls[-1].text
    assert "Synthetic hall" not in recording.calls[-1].text
    assert "Категории" in {
        b.text for row in recording.calls[-1].reply_markup.inline_keyboard for b in row
    }
    async with VillageFacade(imports.ownership, imports.catalogue).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert view.projection.progress.completed == 5
        assert len(view.projection.objects) == 2
    assert await fingerprint(pg_factory) == before


@pytest.mark.parametrize("action", ["g999", "c999p0000", "c000p9999"])
async def test_category_navigation_rejects_out_of_range(calculated_ui, pg_factory, action):
    before = await fingerprint(pg_factory)
    await click(calculated_ui, signed(calculated_ui[-1], action))
    assert "Операция недоступна" in calculated_ui[2].calls[-1].text
    assert await fingerprint(pg_factory) == before


async def test_completed_history_and_full_screen_show_canonical_not_raw_changes(calculated_ui):
    _, _, recording, imports, account = calculated_ui
    # Ownership clock and receive time must advance with this synthetic capture.
    imports.ownership.clock = lambda: NOW + timedelta(days=2)
    await accept(imports, account, data(3, 3, NOW + timedelta(days=2)))
    await click(calculated_ui, signed(account, "hall"))
    assert "full V1" in recording.calls[-1].text
    assert "synthetic-v1" in recording.calls[-1].text
    await click(calculated_ui, signed(account, "m05610000"))
    assert "подтверждено: 1" in recording.calls[-1].text
    assert "Герои: подтверждено 1, на границах 0" in recording.calls[-1].text


@pytest.mark.parametrize("text", ["😀" * 5000, "a\n" * 5000, "a" * 3800 + "\n😀", ""])
def test_text_transport_is_lossless_and_utf16_bounded(text):
    chunks = text_chunks(text)
    assert "".join(chunks) == text
    assert all(len(c.encode("utf-16-le")) // 2 <= 3800 for c in chunks)


@pytest.mark.parametrize("limit", [True, 1, 4097, "3800"])
def test_text_transport_rejects_invalid_limits(limit):
    with pytest.raises(ValueError):
        text_chunks("x", limit)


def test_history_labels_use_owner_timezone_without_rounding_bounds():
    assert date_label(NOW, "Europe/Minsk").endswith("+03:00")
    assert date_label(NOW, "UTC").endswith("+00:00")
    assert date_label(None, "UTC") == "неизвестно"
    assert duration_label(86461) == "1 д 0 ч 1 мин 1 с"
    assert duration_label(0) == "0 д 0 ч 0 мин 0 с"
    assert duration_label(None) == "неизвестно"
    with pytest.raises(ValueError):
        date_label(NOW.replace(tzinfo=None), "UTC")


@pytest.mark.parametrize("active", [False, True])
def test_seasonal_card_and_text_keep_cost_workload_and_full_separate(active):
    c = catalogue()
    special = Definition(
        "seasonal",
        1000097,
        "home",
        "buildings",
        "crafted",
        "Synthetic seasonal",
        "level",
        ((3, 1),),
        (Transition(1, 3, (), 0, None), Transition(2, 3, (("gold", 1234),), 60, "builders")),
        ("synthetic",),
        classification="seasonal_upgradeable",
    )
    c = replace(c, definitions=c.definitions + (special,))
    records = tuple(
        {
            "section": section,
            "data_id": identifier,
            "level": level,
            "timer": 15 if active and identifier == 1000097 else None,
            "count": 1,
            "details_json": "{}",
        }
        for section, identifier, level in (
            ("buildings", 1000001, 3),
            ("heroes", 28000000, 3),
            ("buildings", 1000097, 1),
        )
    )
    p = project(
        c, "home", 3, records, frozenset({"buildings", "heroes"}), observation_consistent=True
    )
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        3,
        (),
        (),
        (),
        "{}",
        catalogue_version=c.version,
        projection=p,
    )
    assert "Золото" not in card_text(view)
    assert p.progress.completed == p.progress.total == 6 and p.progress.full_selected_scope
    assert "6 / 6" in view_text(view) and "1/2 известных уровней" in view_text(view)
    with Image.open(io.BytesIO(render_card(view))) as image:
        assert image.width == 1080 and image.height <= 4096


def test_object_detail_costs_are_scoped_to_level_group_and_exclude_paid_active_step():
    p = calculate([record(0), record(1), record(1, timer=7)])
    texts = {(o.current, o.active_target): object_text(o, p) for o in p.objects}
    assert "0 / 2" in texts[0, None]
    assert "50.00%" in texts[1, None]
    assert "Золото:" not in texts[1, 2]
    assert "Начатый уровень" in texts[1, 2]
    assert len({key for o in p.objects for key in o.work_ids}) == len(p.work)


def test_object_detail_alternative_wall_costs_are_not_summed():
    d = tower(
        transitions=(Transition(1, 2, (), 0, None, alternatives=(("gold", 10), ("elixir", 10))),)
    )
    from app.village.canonical import Catalogue

    p = calculate([], catalogue=Catalogue("synthetic", (d,), (("home", 2, True),)))
    text = object_text(p.objects[0], p)
    assert "Золото" not in text
    assert "Золото" not in text
    assert "Золото: 60" not in text
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        2,
        (),
        (),
        (),
        "{}",
        projection=p,
    )
    assert "Золото" not in card_text(view)
    assert "Золото" not in text


def test_unknown_price_and_duration_are_visible_in_object_and_cost_screens():
    from app.village.canonical import Catalogue

    d = tower(transitions=(Transition(1, 2, None, None, "builders"),))
    p = calculate([], catalogue=Catalogue("synthetic", (d,), (("home", 2, True),)))
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        2,
        (),
        (),
        (),
        "{}",
        projection=p,
    )
    assert "0 / 1" in object_text(p.objects[0], p)
    assert "Стоимость" not in view_text(view)


@pytest.mark.parametrize("valid", [False, True])
def test_archived_unscoped_preferences_are_visible_but_not_applied(valid):
    settings = {"version": 1}
    if valid:
        settings.update(
            home_builders=6,
            builder_builders=3,
            cost_discount=10,
            time_discount=15,
            timezone="Europe/Minsk",
        )
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        None,
        (),
        (),
        (),
        json.dumps({"progress": settings}),
    )
    text = view_text(view)
    assert "скидка" not in text and "Строители" not in text


def test_long_category_and_player_name_do_not_clip_or_break_card():
    p = calculate([record(2, 3)])
    p = replace(p, categories=(("Ш" * 64, p.progress),))
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        2,
        (),
        (),
        (),
        "{}",
        profile_json=json.dumps({"name": "Ш" * 128}),
        projection=p,
    )
    with Image.open(io.BytesIO(render_card(view))) as image:
        assert image.width == 1080 and image.height < 2000


def test_object_detail_unknown_activity_does_not_claim_confirmed_payment():
    p = calculate([record(1, timer=7)], consistent=False)
    # Unknown observations must not become an exact date or confirmed expense.
    from dataclasses import replace

    steps = tuple(
        replace(s, state="unknown", payment_confirmed=None, active_remaining=None)
        if s.state != "completed"
        else s
        for s in p.work
    )
    p = replace(p, work=steps)
    active = next(o for o in p.objects if o.active_target is not None)
    text = object_text(active, p)
    assert "уже оплачено" not in text
    assert "Состояние объекта не подтверждено" in text


def test_card_category_pages_are_bounded_complete_and_mobile_sized():
    c = catalogue()
    hero = c.definitions[1]
    definitions = tuple(
        replace(hero, key=f"hero{i}", data_id=28000000 + i, category=f"category{i}")
        for i in range(17)
    )
    from app.village.canonical import Catalogue

    c = Catalogue("synthetic-pages", definitions, (("home", 3, True),))
    records = tuple(
        {
            "section": d.section,
            "data_id": d.data_id,
            "level": 2,
            "timer": None,
            "count": 1,
            "details_json": "{}",
        }
        for d in definitions
    )
    p = project(c, "home", 3, records, frozenset({"heroes"}), observation_consistent=True)
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        3,
        (),
        (),
        (),
        "{}",
        projection=p,
    )
    assert card_page_count(view) == 3
    assert "34/51" in card_text(view)
    for page in range(3):
        with Image.open(io.BytesIO(render_card(view, page=page))) as image:
            assert image.width == 1080 and 360 <= image.height < 2000
    for page in (-1, 3, True):
        with pytest.raises(ValueError, match="page"):
            render_card(view, page=page)
    oversized = replace(p, categories=p.categories * 4)
    with pytest.raises(ValueError, match="pages"):
        render_card(replace(view, projection=oversized))


async def test_repeated_card_replaces_only_tracked_bot_photos(calculated_ui, pg_factory):
    _, _, recording, _, account = calculated_ui
    before = await fingerprint(pg_factory)
    await click(calculated_ui, signed(account, "rerender"))
    assert not any(isinstance(c, DeleteMessage) for c in recording.calls)
    await click(calculated_ui, signed(account, "rerender"))
    deletions = [c for c in recording.calls if isinstance(c, DeleteMessage)]
    assert (
        len(deletions) == 1
        and deletions[0].message_id == 2
        and deletions[0].chat_id == ACTOR.user_id
    )
    assert await fingerprint(pg_factory) == before
    await click(calculated_ui, signed(account, "remove"))
    assert len([c for c in recording.calls if isinstance(c, DeleteMessage)]) == 2


@pytest.mark.parametrize("seconds", [True, -1, "3600", 1.5])
def test_history_duration_labels_reject_invalid_values(seconds):
    with pytest.raises(ValueError):
        duration_label(seconds)


async def test_projection_does_not_block_the_polling_event_loop(calculated_ui, monkeypatch):
    import app.village.facade as module

    _, _, _, imports, account = calculated_ui
    original = module.project
    started, release = threading.Event(), threading.Event()

    def guarded(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "project", guarded)

    async def read():
        async with VillageFacade(imports.ownership, imports.catalogue).view(
            ACTOR, account.link_id, account.generation, "home"
        ) as view:
            assert view.projection is not None

    task = asyncio.create_task(read())
    try:
        async with asyncio.timeout(2):
            assert await asyncio.to_thread(started.wait, 1)
            await asyncio.sleep(0)  # polling/war tasks can run while the pure worker waits
            assert not task.done()
    finally:
        release.set()
        await task
