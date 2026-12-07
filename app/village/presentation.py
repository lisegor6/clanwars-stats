"""Text and offline PNG rendering of the same immutable, authorized view."""

from __future__ import annotations

import io
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from app.village.calculations import display_percent
from app.village.canonical import ObjectView, Projection
from app.village.facade import VillageView
from app.village.preferences import controls

FONT = Path(__file__).with_name("assets") / "NotoSans.ttf"


def date_label(at: datetime | None, timezone: str) -> str:
    if at is None:
        return "неизвестно"
    if at.tzinfo is None:
        raise ValueError("History timestamp must have a timezone")
    return at.astimezone(ZoneInfo(timezone)).strftime("%d.%m.%Y · %H:%M %Z")


def duration_label(seconds: int | None) -> str:
    if seconds is None:
        return "неизвестно"
    if type(seconds) is not int or seconds < 0:
        raise ValueError("Invalid historical duration")
    days, remaining = divmod(seconds, 86400)
    hours, remaining = divmod(remaining, 3600)
    minutes, seconds = divmod(remaining, 60)
    return f"{days} д {hours} ч {minutes} мин {seconds} с"


def text_chunks(text: str, limit: int = 3800) -> tuple[str, ...]:
    """Lossless bounded plain-text transport, including astral Unicode.

    Prefer line boundaries. A single long field is split by code points, never
    by half a UTF-16 surrogate pair. Telegram measures its limit in UTF-16 units.
    """
    if type(limit) is not int or not 2 <= limit <= 4096:
        raise ValueError("Invalid Telegram text limit")
    chunks: list[str] = []
    current = ""
    size = 0
    for line in text.splitlines(keepends=True):
        length = len(line.encode("utf-16-le")) // 2
        if current and size + length > limit:
            chunks.append(current)
            current, size = "", 0
        for char in line:
            width = 2 if ord(char) > 0xFFFF else 1
            if size + width > limit:
                chunks.append(current)
                current, size = "", 0
            current += char
            size += width
    if current or not chunks:
        chunks.append(current)
    return tuple(chunks)


def view_text(view: VillageView) -> str:
    village = "Основная деревня" if view.village == "home" else "Деревня строителя"
    preferences = json.loads(view.settings_json)
    manual = controls(preferences)
    zone = manual["timezone"]
    rows = [
        f"📈 {village}",
        "",
        f"Аккаунт: {view.account.player_tag}",
        f"Ратуша: {display_hall(view)}",
        "",
        "📊 Прогресс",
    ]
    if view.projection is not None:
        p = view.projection.progress
        rows.append(f"Уровни: {p.completed} / {p.total}; осталось {p.remaining}.")
        rows.append(
            "Прогресс деревни: " + display_percent(p.exact_percent)
            if p.exact_percent is not None
            else "Прогресс известной части: "
            + display_percent(p.known_percent)
            + "; это не общий процент и не подтверждение full."
        )
        special = view.projection.seasonal
        if special is not None and special.objects:
            rows.append(
                "Сезонные улучшения отдельно от постоянного full: "
                f"{special.progress.completed}/{special.progress.total} известных уровней. "
                "Смена сезона не уменьшает постоянную прокачку."
            )
        if any(o.branch == "non_upgradeable" for o in view.projection.objects):
            rows.append("Непрокачиваемые сезонные объекты показаны отдельно и не меняют процент.")
    else:
        rows.extend(
            [
                "Пока нет данных для расчёта общего прогресса.",
                "Нажмите «Импорт JSON» → отправьте экспорт из игры → «Сохранить».",
            ]
        )
    rows.extend(["", "🗂 Источники данных"])
    captures = [s.capture_at for s in view.sections if s.capture_at is not None]
    rows.append("Экспорт: " + (date_label(min(captures), zone) if captures else "ещё не сохранён"))
    if view.profile_json is not None:
        profile = json.loads(view.profile_json)
        name = " ".join(profile["name"].split())
        rows.append(f"Профиль API: {name}; проверен {date_label(view.profile_checked_at, zone)}.")
        rows.append(
            "API обновляет поддерживаемые уровни армии. Здания, стены и ловушки — только через свежий JSON."
        )
    if view.profile_error is not None:
        rows.append(
            "Последняя попытка API неуспешна; прежние данные сохранены, свежесть не подтверждена."
        )
    if view.warnings:
        rows.append(f"⚠️ Есть замечания ({len(view.warnings)}). Подробнее — «Качество данных».")
    rows.extend(
        [
            "",
            "ℹ️ Как считается",
            (
                "Текущие уровни / максимумы вашей ратуши. "
                "Начатое улучшение ещё не завершено. Снаряжение и помощники не учитываются."
            ),
        ]
    )
    return "\n".join(rows)


def display_hall(view: VillageView) -> str:
    if view.hall_level is not None:
        return str(view.hall_level)
    if view.profile_json is not None:
        profile = json.loads(view.profile_json)
        key = "townHallLevel" if view.village == "home" else "builderHallLevel"
        if type(profile.get(key)) is int:
            return f"{profile[key]} (из API; экспорт ещё нужен)"
    return "ещё неизвестна"


def quality_details(view: VillageView) -> list[str]:
    """Full provenance moved to its own paginated screen, never discarded."""
    zone = controls(json.loads(view.settings_json))["timezone"]
    details = [
        f"Каталог: {view.catalogue_version or 'расчёт ещё не построен'}\nЧасовой пояс: {zone}"
    ]
    for section in view.sections:
        count = sum(r["count"] for r in json.loads(section.records_json))
        row = f"{CATEGORY_NAMES.get(section.section, section.section)} · объектов: {count}\n"
        row += f"Дата игрового снимка: {date_label(section.capture_at, zone)}"
        if section.source == "official_api":
            row += f"\nAPI проверен: {date_label(section.received_at, zone)}"
        for source, capture, checked, copies in section.provenance:
            row += f"\n• {copies} объектов: " + (
                f"API проверен {date_label(checked, zone)}; дата игрового состояния неизвестна"
                if source == "official_api"
                else f"экспорт {date_label(capture, zone)}; получен {date_label(checked, zone)}"
            )
        details.append(row)
    details.extend(view.warnings)
    return details


CATEGORY_NAMES = {
    "defense": "Защита",
    "defenses": "Защита",
    "trap": "Ловушки",
    "traps": "Ловушки",
    "wall": "Стены",
    "walls": "Стены",
    "resource-building": "Ресурсы",
    "army-building": "Армейские здания",
    "troop": "Войска",
    "units": "Войска",
    "spell": "Заклинания",
    "spells": "Заклинания",
    "siege-machine": "Осадные машины",
    "hero": "Герои",
    "heroes": "Герои",
    "pet": "Питомцы",
    "pets": "Питомцы",
    "crafted": "Crafted-модули",
    "guardian": "Стражи",
    "hall": "Ратуша",
    "other": "Служебные здания",
}


def object_text(item: ObjectView, projection: Projection) -> str:
    """Detail of one level/count aggregate; never charge sibling groups again."""
    header = (
        f"{item.name} · {item.branch}: {item.current if item.current is not None else '?'}"
        f" / {item.maximum if item.maximum is not None else 'не прокачивается'} · ×{item.copies}"
    )
    if item.active_target is not None:
        header += f" · улучшается до {item.active_target}"
    if item.consumed:
        header += " · поглощено при слиянии (исторический прогресс)"
    if (
        item.current is not None
        and item.maximum
        and f"{item.definition}:{item.maximum}" in projection.known_keys
    ):
        rows = [
            header,
            "Прогресс объекта: " + display_percent(Decimal(item.current) * 100 / item.maximum),
        ]
        if item.active_target is not None:
            rows.append("Начатый уровень не засчитывается до завершения.")
        return "\n".join(rows)
    return header + "\nСостояние объекта не подтверждено; процент не рассчитан."


def card_categories(view: VillageView):
    categories = view.projection.categories if view.projection is not None else ()
    if view.projection is not None and view.projection.seasonal is not None:
        categories += tuple(
            ("Сезонные · " + CATEGORY_NAMES.get(category, category), p)
            for category, p in view.projection.seasonal.categories
        )
    return categories


def card_page_count(view: VillageView) -> int:
    count = max(1, (len(card_categories(view)) + 7) // 8)
    if count > 8:
        raise ValueError("Too many graphical category pages")
    return count


def card_text(view: VillageView) -> str:
    """Compact mobile summary; full assumptions/source ledger remain in text UI."""
    side = "Основная" if view.village == "home" else "Деревня строителя"
    rows = [f"{view.account.player_tag} · {side}", f"Ратуша: {display_hall(view)}"]
    if view.profile_json is not None:
        rows.append(" ".join(json.loads(view.profile_json)["name"].split())[:96])
    if view.projection is not None:
        p = view.projection.progress
        rows.append(f"Уровни: {p.completed}/{p.total}; осталось {p.remaining}.")
        rows.append(
            "Общий прогресс: " + display_percent(p.exact_percent)
            if p.exact_percent is not None
            else "Известная часть: "
            + display_percent(p.known_percent)
            + "; общий full не подтверждён."
        )
        rows.append("Снаряжение и помощники исключены; сезонные уровни отдельно.")
    else:
        rows.append("Для общего прогресса нужен импорт JSON из игры.")
        rows.append("В боте: «Импорт JSON» → отправить → «Сохранить».")
    manual = controls(json.loads(view.settings_json))
    captures = [s.capture_at for s in view.sections if s.capture_at is not None]
    rows.append("Экспорт: " + date_label(min(captures) if captures else None, manual["timezone"]))
    if view.profile_checked_at is not None:
        rows.append("API проверен: " + date_label(view.profile_checked_at, manual["timezone"]))
    if view.profile_error or view.missing_sections or view.warnings:
        rows.append("Неполные/устаревшие данные; подробности в «Качество данных».")
    rows.append("Уровни, история и качество данных — в кнопочном меню.")
    return "\n".join(rows)


def render_card(view: VillageView, *, page: int = 0) -> bytes:
    # No HTTP, external images, random fonts, cache or writes to game state.
    font = ImageFont.truetype(str(FONT), 24)
    title_font = ImageFont.truetype(str(FONT), 32)
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines: list[str] = []
    pages = card_page_count(view)
    if type(page) is not int or not 0 <= page < pages:
        raise ValueError("Invalid graphical page")
    for paragraph in card_text(view).splitlines():
        line = ""
        # Prefer word boundaries, but also split unbroken tags/long labels.
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if draw.textlength(candidate, font=font) <= 984:
                line = candidate
                continue
            if line:
                lines.append(line)
                line = ""
            for char in word:
                if draw.textlength(line + char, font=font) > 984:
                    lines.append(line)
                    line = ""
                line += char
        lines.append(line)
    bar_height = 58 if view.projection is not None else 0
    categories = card_categories(view)[page * 8 : (page + 1) * 8]
    category_height = len(categories) * 90
    header_height = 140 if categories else 100
    height = max(360, header_height + category_height + len(lines) * 38 + 36 + bar_height)
    if height > 4096:
        raise ValueError("Card content exceeds safe canvas")
    canvas = Image.new("RGB", (1080, height), "#111827")
    draw = ImageDraw.Draw(canvas)
    draw.text(
        (48, 36),
        f"Прокачка · сохранённые данные · {page + 1}/{pages}",
        font=title_font,
        fill="#93c5fd",
    )
    if categories:
        draw.text(
            (48, 84),
            "Категории · "
            + (
                "подтверждённый scope"
                if view.exact_percent is not None
                else "только известная часть, не общий full"
            ),
            font=font,
            fill="#93c5fd" if view.exact_percent is not None else "#fbbf24",
        )
    y = header_height
    for category, p in categories:
        label = CATEGORY_NAMES.get(category, category)
        text = f"{label} · {p.completed}/{p.total} уровней · {display_percent(p.known_percent)}"
        # Catalogue category labels are bounded, but may still be wider than the
        # canvas. Use a smaller offline font rather than clipping the label.
        size = 24
        category_font = font
        while draw.textlength(text, font=category_font) > 984 and size > 12:
            size -= 1
            category_font = ImageFont.truetype(str(FONT), size)
        draw.text((48, y), text, font=category_font, fill="#e5e7eb")
        draw.rounded_rectangle((48, y + 38, 1032, y + 56), radius=7, fill="#334155")
        if p.known_percent is not None and p.known_percent > 0:
            end = 48 + int(984 * p.known_percent / 100)
            draw.rounded_rectangle(
                (48, y + 38, max(49, end), y + 56),
                radius=7,
                fill="#38bdf8" if p.exact_percent is not None else "#f59e0b",
            )
        y += 90
    for line in lines:
        draw.text((48, y), line, font=font, fill="#e5e7eb")
        y += 38
    if view.projection is not None:
        percentage = view.projection.progress.known_percent
        draw.rounded_rectangle((48, y + 10, 1032, y + 32), radius=8, fill="#334155")
        if percentage is not None and percentage > 0:
            end = 48 + int(984 * percentage / 100)
            draw.rounded_rectangle(
                (48, y + 10, max(49, end), y + 32),
                radius=8,
                fill="#38bdf8" if view.exact_percent is not None else "#f59e0b",
            )
    output = io.BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue()
