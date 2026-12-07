"""Bounded parser for observed in-game export fields, not an invented schema.

It describes what was supplied, NOT catalogue completeness or ownership. Unknown
game ids/fields remain visible for the catalogue adapter; no game history writes.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.api.clash_client import ClashApiClient

MAX_BYTES = 1_048_576
MAX_NODES = 12_000
MAX_DEPTH = 16
MAX_OBJECTS = 10_000
SECTIONS = (
    "helpers",
    "guardians",
    "buildings",
    "traps",
    "units",
    "siege_machines",
    "heroes",
    "spells",
    "pets",
    "equipment",
    "buildings2",
    "traps2",
    "units2",
    "heroes2",
)
SECRET_KEY = re.compile(r"token|password|secret|authorization|api.?key", re.IGNORECASE)


class InvalidVillageExport(ValueError):
    pass


@dataclass(frozen=True, order=True)
class ExportRecord:
    section: str
    data_id: int
    level: int | None
    timer: int | None
    count: int
    # Includes weapon/gear_up/modules/helper state/unknown fields, immutably.
    details_json: str


@dataclass(frozen=True)
class VillageExport:
    player_tag: str | None
    source_at: datetime | None
    received_at: datetime
    present_sections: tuple[str, ...]
    records: tuple[ExportRecord, ...]
    extra_json: str
    content_hash: str
    identity_confirmed: bool
    schema_version: str = "observed-export-20261001-v1"


def _integer(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise InvalidVillageExport("Число вне допустимого диапазона.")
    return value


def _parse_int(literal: str) -> int:
    # Bound BEFORE int(): CPython's global digit limit must remain enabled.
    if len(literal.removeprefix("-")) > 19:
        raise InvalidVillageExport("Число вне допустимого диапазона.")
    return _integer(int(literal), -(2**63), 2**63 - 1)


def _valid_text(value: str, max_length: int) -> bool:
    return len(value) <= max_length and not any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def _json(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidVillageExport("Повторяющиеся JSON поля запрещены.")
        result[key] = value
    return result


def _bounded(value: object) -> None:
    nodes = 0
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            raise InvalidVillageExport("Слишком сложный JSON.")
        if isinstance(item, dict):
            for key, child in item.items():
                if not _valid_text(key, 128) or SECRET_KEY.search(key):
                    raise InvalidVillageExport(
                        "Недопустимое поле. Пришлите только экспорт деревни."
                    )
                stack.append((child, depth + 1))
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
        elif isinstance(item, str):
            if not _valid_text(item, 2048):
                raise InvalidVillageExport("Недопустимая строка JSON.")
        elif item is not None and type(item) is not bool:
            _integer(item, -(2**63), 2**63 - 1)


def parse_export(data: bytes | str, *, received_at: datetime, selected_tag: str) -> VillageExport:
    if received_at.tzinfo is None or received_at.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware")
    received_at = received_at.astimezone(UTC)
    selected_tag = ClashApiClient.normalized_tag(selected_tag)
    try:
        raw = data.encode("utf-8") if isinstance(data, str) else data
        if len(raw) > MAX_BYTES:
            raise InvalidVillageExport("Экспорт превышает 1 MiB.")
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_int=_parse_int)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise InvalidVillageExport("Нужен текст JSON в UTF-8 из настроек игры.") from None
    if not isinstance(payload, dict):
        raise InvalidVillageExport("Экспорт должен быть JSON объектом.")
    _bounded(payload)
    tag = None
    if "tag" in payload:
        try:
            if not isinstance(payload["tag"], str):
                raise TypeError
            tag = ClashApiClient.normalized_tag(payload["tag"])
        except (ValueError, TypeError):
            raise InvalidVillageExport("Некорректный тег в экспорте.") from None
        if tag != selected_tag:
            raise InvalidVillageExport("Экспорт относится к другому аккаунту.")
    source_at = None
    if "timestamp" in payload:
        timestamp = _integer(payload["timestamp"], 0, 253402300799)
        try:
            source_at = datetime.fromtimestamp(timestamp, UTC)
        except (OverflowError, ValueError, OSError):
            raise InvalidVillageExport("Некорректное время экспорта.") from None
        if source_at - received_at > timedelta(minutes=5):
            raise InvalidVillageExport("Время экспорта находится в будущем.")
    counts: Counter[tuple[str, int, int | None, int | None, str]] = Counter()
    present = []
    objects = 0
    for section in SECTIONS:
        if section not in payload:
            continue
        records = payload[section]
        if not isinstance(records, list):
            raise InvalidVillageExport("Раздел экспорта должен быть списком.")
        present.append(section)
        for record in records:
            if not isinstance(record, dict) or "data" not in record:
                raise InvalidVillageExport("Отсутствует data id объекта.")
            data_id = _integer(record["data"], 0, 2**31 - 1)
            level = _integer(record["lvl"], 0, 1000) if "lvl" in record else None
            timer = _integer(record["timer"], 0, 10 * 365 * 86400) if "timer" in record else None
            count = _integer(record.get("cnt", 1), 1, MAX_OBJECTS)
            if timer is not None and count != 1:
                raise InvalidVillageExport("Неоднозначный таймер для группы объектов.")
            objects += count
            if objects > MAX_OBJECTS:
                raise InvalidVillageExport("Слишком много объектов.")
            details = {
                key: value
                for key, value in record.items()
                if key not in {"data", "lvl", "cnt", "timer"}
            }
            # No array position used as a persistent instance identifier.
            counts[(section, data_id, level, timer, _json(details))] += count
    if not present:
        raise InvalidVillageExport("В JSON нет поддерживаемых разделов деревни.")
    normalized = tuple(
        sorted(
            (ExportRecord(*key[:4], count, key[4]) for key, count in counts.items()),
            key=lambda item: (
                item.section,
                item.data_id,
                -1 if item.level is None else item.level,
                -1 if item.timer is None else item.timer,
                item.details_json,
            ),
        )
    )
    # Cosmetics never participate in progression or future dedup events.
    cosmetic = {
        "decos",
        "obstacles",
        "house_parts",
        "skins",
        "sceneries",
        "decos2",
        "obstacles2",
        "skins2",
        "sceneries2",
    }
    extras = {
        key: value
        for key, value in payload.items()
        if key not in set(SECTIONS) | cosmetic | {"tag", "timestamp"}
    }
    canonical = {
        "tag": tag,
        "sections": present,
        "records": [
            [r.section, r.data_id, r.level, r.timer, r.count, r.details_json] for r in normalized
        ],
        "extra": extras,
    }
    digest = hashlib.sha256(_json(canonical).encode()).hexdigest()
    return VillageExport(
        tag,
        source_at,
        received_at,
        tuple(present),
        normalized,
        _json(extras),
        digest,
        tag is not None,
    )
