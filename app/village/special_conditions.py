"""Reviewed worker/objective conditions from one dated export, not API guesses.

Completed special objects are direct evidence (including grandfathered B.O.B).
Their history must not depend on reconstructing an old purchase/task order.
Unfinished conditions need contemporaneous evidence from both villages. A
counterpart timer never credits its next level, and unknown worker identity is
not permission to assume the Master Builder is available.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.village.calculations import boolean, natural

if TYPE_CHECKING:
    from app.village.canonical import Definition

GEAR_CONTRACTS = {
    1000008: (1000041, 4, 7),
    1000009: (1000048, 6, 10),
    1000013: (1000045, 8, 8),
}


@dataclass(frozen=True)
class ExportContext:
    records: tuple[dict, ...]
    sections: frozenset[str]
    consistent: bool

    def __post_init__(self):
        boolean(self.consistent)
        if (
            type(self.records) is not tuple
            or type(self.sections) is not frozenset
            or len(self.records) > 10000
            or len(self.sections) > 64
        ):
            raise ValueError("Oversized export condition context")
        for record in self.records:
            if type(record) is not dict or set(record) != {
                "section",
                "data_id",
                "level",
                "timer",
                "count",
                "details_json",
            }:
                raise ValueError("Invalid export condition record")
            natural(record["data_id"])
            natural(record["count"])
            if not 1 <= record["count"] <= 10000 or record["section"] not in self.sections:
                raise ValueError("Invalid condition record count/section")
            for name in ("level", "timer"):
                if record[name] is not None:
                    natural(record[name])
            if (
                type(record["details_json"]) is not str
                or len(record["details_json"]) > 1_048_576
                or type(json.loads(record["details_json"])) is not dict
            ):
                raise ValueError("Invalid export condition details")


def validate_mechanic(d: Definition) -> None:
    if d.mechanic == "bob_hut":
        if (
            d.data_id != 1000064
            or d.village != "home"
            or d.section != "buildings"
            or d.branch != "level"
            or len(d.transitions) != 1
            or d.transitions[0].target != 1
            or d.transitions[0].hall != 10
            or d.transitions[0].seconds != 0
            or d.transitions[0].resources is None
            or any(n for _, n in d.transitions[0].resources)
        ):
            raise ValueError("Invalid reviewed B.O.B Home entitlement")
        return
    if d.mechanic == "supercharge":
        if (
            d.village != "home"
            or d.section != "buildings"
            or d.branch != "supercharge"
            or any(
                t.kind != "supercharge" or len(t.requirements) != 1 or t.requirements[0].copies != 1
                for t in d.transitions
            )
        ):
            raise ValueError("Invalid reviewed supercharge mechanic")
        return
    if d.mechanic == "gear_up":
        if (
            d.data_id not in GEAR_CONTRACTS
            or d.village != "home"
            or d.section != "buildings"
            or d.branch != "gear_up"
            or len(d.transitions) != 1
            or d.transitions[0].target != 1
            or d.transitions[0].kind != "gear_up"
            or d.transitions[0].queue != "master_builder"
            or d.transitions[0].locks != ("master_builder",)
            or len(d.transitions[0].requirements) != 1
        ):
            raise ValueError("Invalid reviewed gear-up mechanic")
        requirement = d.transitions[0].requirements[0]
        if (
            requirement.definition != str(d.data_id)
            or requirement.target != GEAR_CONTRACTS[d.data_id][2]
            or requirement.copies != 1
        ):
            raise ValueError("Changed reviewed gear-up prerequisite")
    elif (
        d.branch != "level"
        or d.village != "builder"
        or d.section != "buildings2"
        or d.data_id != {"boto": 1000047, "bob": 1000065}.get(d.mechanic or "")
        or [t.target for t in d.transitions] != ([1] if d.mechanic == "boto" else [1, 2, 3, 4, 5])
        or d.mechanic == "bob"
        and any(
            t.kind != "objective"
            or t.seconds != 0
            or t.resources is None
            or any(n for _, n in t.resources)
            for t in d.transitions[1:]
        )
    ):
        raise ValueError("Invalid reviewed builder objective mechanic")


def matching(records, section, identifier):
    return [r for r in records if r["section"] == section and r["data_id"] == identifier]


def completed_single(records, section, identifier, target):
    rows = matching(records, section, identifier)
    return (
        len(rows) == 1
        and rows[0]["count"] == 1
        and type(rows[0]["level"]) is int
        and rows[0]["level"] == target
    )


def condition_issues(
    d: Definition,
    records: tuple[dict, ...],
    context: ExportContext | None,
    consistent: bool,
) -> tuple[str, ...]:
    validate_mechanic(d)
    if d.mechanic == "supercharge":
        # Versioned scope + literal counters and same-instance prerequisites are
        # validated by project(). Reset/discount entitlement affects payable
        # cost, not already observed completed levels of this catalogue phase.
        return ()
    parents = matching(records, d.section, d.data_id)
    if d.mechanic == "gear_up":
        geared = [r for r in parents if json.loads(r["details_json"]).get("gear_up", 0) == 1]
        # One actual slot, not a Boolean comparison accepting True/string "1".
        if (
            consistent
            and len(geared) == 1
            and geared[0]["count"] == 1
            and type(json.loads(geared[0]["details_json"]).get("gear_up")) is int
        ):
            return ()
    elif consistent and completed_single(
        records, d.section, d.data_id, 1 if d.mechanic in {"boto", "bob_hut"} else 5
    ):
        return ()
    if context is None or not context.consistent or not consistent:
        return ("Для специального условия нужен согласованный экспорт обеих деревень.",)
    rows, sections = context.records, context.sections
    if parents and sorted(json.dumps(r, sort_keys=True) for r in parents) != sorted(
        json.dumps(r, sort_keys=True) for r in matching(rows, d.section, d.data_id)
    ):
        return ("Специальное условие относится к другому снимку: данные не объединены.",)
    if d.mechanic == "bob_hut":
        if "buildings2" in sections and completed_single(rows, "buildings2", 1000065, 5):
            return ()
        return ("Хижина B.O.B: требуется завершённый B.O.B Control уровня 5 в Builder.",)
    if d.mechanic == "boto":
        huts = matching(rows, "buildings", 1000015)
        if (
            "buildings" in sections
            and sum(r["count"] for r in huts if type(r["level"]) is int and r["level"] >= 1) == 5
        ):
            return ()
        return ("B.O.T.O: требуется подтверждение пяти обычных хижин строителей Home.",)
    if d.mechanic == "gear_up":
        counterpart, level, _ = GEAR_CONTRACTS[d.data_id]
        if "buildings2" not in sections or not any(
            type(r["level"]) is int and r["level"] >= level
            for r in matching(rows, "buildings2", counterpart)
        ):
            return (f"Gear Up: требуется объект Builder {counterpart} уровня {level}.",)
        if not {"buildings", "buildings2", "heroes2"} <= sections:
            return ("Занятость мастер-строителя неизвестна: нужны обе деревни и герои Builder.",)
        if any(
            r["timer"] is not None
            or json.loads(r["details_json"]).get("active_status_unknown") is True
            for r in rows
            if r["section"] in {"buildings2", "heroes2"}
            or r["section"] == "buildings"
            and r["data_id"] in GEAR_CONTRACTS
        ):
            return (
                "Мастер-строитель может быть занят; текущий экспорт не определяет его освобождение.",
            )
        return ()
    # A task threshold is ANY N completed objectives, not an invented fixed order.
    # Confirm all four directly before treating the remaining instant taps as free.
    if not {"buildings", "buildings2", "units2", "heroes2"} <= sections:
        return ("B.O.B: неполные данные четырёх заданий обеих деревень.",)
    gear = (
        sum(
            any(
                type(json.loads(r["details_json"]).get("gear_up")) is int
                and json.loads(r["details_json"]).get("gear_up") == 1
                for r in matching(rows, "buildings", identifier)
            )
            for identifier in GEAR_CONTRACTS
        )
        == 3
    )
    troop = any(
        type(r["level"]) is int and r["level"] >= 18 for r in rows if r["section"] == "units2"
    )
    # Defense classification is a reviewed ID list, never all buildings >=9.
    defense = any(
        type(r["level"]) is int and r["level"] >= 9
        for r in rows
        if r["section"] == "buildings2"
        and r["data_id"]
        in {
            1000041,
            1000043,
            1000044,
            1000045,
            1000048,
            1000050,
            1000051,
            1000052,
            1000054,
            1000055,
            1000056,
            1000057,
            1000063,
            1000078,
            1000081,
        }
    )
    hero_rows = [matching(rows, "heroes2", identifier) for identifier in (28000003, 28000005)]
    heroes = (
        all(
            len(rs) == 1 and rs[0]["count"] == 1 and type(rs[0]["level"]) is int for rs in hero_rows
        )
        and sum(rs[0]["level"] for rs in hero_rows) >= 45
    )
    if gear and troop and defense and heroes:
        return ()
    return ("B.O.B: не все четыре задания подтверждены; порядок выполнения не угадывается.",)
