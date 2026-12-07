from dataclasses import dataclass

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.services.inspection_service import Inspection, short


@dataclass(frozen=True)
class Screen:
    text: str
    keyboard: InlineKeyboardMarkup


def render_text(
    text: str, callback_prefix: str, keyboard: InlineKeyboardMarkup, page: int = 0
) -> Screen:
    """Bound every legacy text screen too; navigation rereads authorized persisted data."""
    lines = [
        (line[offset : offset + 1500], 0)
        for line in text.splitlines()
        for offset in range(0, max(1, len(line)), 1500)
    ]
    pages = paginate(lines, 3500, count=24)
    page = max(0, min(page, len(pages) - 1))
    buttons = list(keyboard.inline_keyboard)
    navigation = []
    if page:
        navigation.append(
            InlineKeyboardButton(text="◀", callback_data=f"{callback_prefix}:{page - 1}")
        )
    if page + 1 < len(pages):
        navigation.append(
            InlineKeyboardButton(text="▶", callback_data=f"{callback_prefix}:{page + 1}")
        )
    if navigation:
        buttons.insert(0, navigation)
    return Screen(
        "\n".join(line for line, _ in pages[page])
        + (f"\n\nСтраница {page + 1}/{len(pages)}" if len(pages) > 1 else ""),
        InlineKeyboardMarkup(inline_keyboard=buttons),
    )


def paginate(
    rows: list[tuple[str, int]], budget: int, count: int = 8
) -> list[list[tuple[str, int]]]:
    pages: list[list[tuple[str, int]]] = [[]]
    size = 0
    for row in rows:
        if len(row[0]) > budget:
            raise ValueError("An inspection row exceeds the display budget")
        if pages[-1] and (size + len(row[0]) + 2 > budget or len(pages[-1]) >= count):
            pages.append([])
            size = 0
        pages[-1].append(row)
        size += len(row[0]) + 2
    return pages


def render_inspection(
    dto: Inspection,
    actor: int,
    prefix: str,
    tab: str,
    page: int = 0,
    detail: int = 0,
    return_tab: str = "all",
    return_page: int = 0,
) -> Screen:
    if tab not in dto.sections:
        raise ValueError("Unknown inspection tab")
    pages = paginate(dto.sections[tab], max(500, 3800 - len(dto.title)))
    page = max(0, min(page, len(pages) - 1))
    rows = pages[page]
    buttons: list[list[InlineKeyboardButton]] = []

    def callback(
        new_tab: str, new_page: int = 0, object_id: int | None = None, new_detail: int = 0
    ) -> str:
        value = f"{prefix}:{actor}:{dto.clan_id}:{dto.object_id if object_id is None else object_id}:{new_tab}:{new_page}:{new_detail}"
        if new_tab in {"player", "day"}:
            back_tab, back_page = (
                (return_tab, return_page) if tab in {"player", "day"} else (tab, page)
            )
            value += f":{back_tab}:{back_page}"
        if len(value.encode()) > 64:
            raise ValueError("Callback exceeds Telegram byte limit")
        return value

    def button(label: str, value: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=label, callback_data=value)

    if prefix == "wr1":
        final = dto.war_state == "warEnded"
        proven = dto.war_completeness == "COMPLETE"
        tabs = [
            ("Все", "all"),
            ("Не атаковали", "zero"),
            (
                "Пропущена 1"
                if final and proven
                else "Не наблюдалась 1"
                if final
                else "Осталась 1",
                "one",
            ),
            (
                "Есть пропущенные"
                if final and proven
                else "Есть ненаблюдавшиеся"
                if final
                else "Есть оставшиеся",
                "remaining",
            ),
            ("Последние атаки", "recent"),
            ("Плохие атаки", "bad"),
        ]
    else:
        tabs = [
            ("Обзор", "overview"),
            ("Участие", "participants"),
            ("Дни / раунды", "rounds"),
            ("Другой сезон", "seasons"),
        ]
    for start in range(0, len(tabs), 2):
        buttons.append([button(label, callback(key)) for label, key in tabs[start : start + 2]])
    for row, key in rows:
        if key and tab not in {"player", "day"}:
            next_tab = "player" if prefix == "wr1" or tab == "participants" else "day"
            value = (
                callback("overview", object_id=key)
                if tab == "seasons"
                else callback(next_tab, new_detail=key)
            )
            buttons.append([button(short(row.split("\n")[0], 42), value)])
    nav = []
    if page:
        nav.append(button("◀", callback(tab, page - 1, new_detail=detail)))
    if page + 1 < len(pages):
        nav.append(button("▶", callback(tab, page + 1, new_detail=detail)))
    if nav:
        buttons.append(nav)
    if tab in {"player", "day"}:
        buttons.append([button("⬅️ Назад", callback(return_tab, return_page))])
    buttons.append([button("🔄 Обновить", callback(tab, page, new_detail=detail))])
    buttons.append(
        [
            button("К выбору клана", f"nav:{'war_room' if prefix == 'wr1' else 'cwl'}"),
            button("🏠 Главное меню", "nav:main"),
        ]
    )
    text = (
        dto.title
        + "\n\n"
        + "\n\n".join(row for row, _ in rows)
        + f"\n\nСтраница {page + 1}/{len(pages)}"
    )
    if not rows:
        text = dto.title + "\nНет данных по этому фильтру.\n" + f"Страница {page + 1}/{len(pages)}"
    if prefix == "cw1" and tab in {"participants", "player"}:
        text += "\n\n✅ Атаковал · ⌛ Ожидается · ○ Атака не наблюдалась\n· Не выбран · ? Нет данных · — День не объявлен"
    if len(text) > 4096:
        raise ValueError("Screen exceeds Telegram text limit")
    return Screen(text, InlineKeyboardMarkup(inline_keyboard=buttons))
