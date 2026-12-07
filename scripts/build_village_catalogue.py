"""Compile checksum-pinned public target-level data; no runtime HTTP.

This candidate deliberately retains unresolved scope decisions. Compilation does
not constitute production approval. No game images, personal exports or tokens.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from app.village.canonical import Catalogue, Definition, Requirement, Transition
from app.village.catalogue import encode
from scripts.catalog_adapters import cost, duration
from scripts.catalog_sources import load_snapshot

FACILITIES = {
    "laboratoryRequired": 1000007,
    "heroHallLevelRequired": 1000071,
    "petHouseLevelRequired": 1000068,
    "petHouseRequired": 1000068,
    "starLabRequired": 1000046,
    "barrackLevelRequired": 1000006,
    "darkBarrackLevelRequired": 1000026,
    "spellFactoryLevelRequired": 1000020,
    "darkSpellFactoryLevelRequired": 1000029,
    "workshopLevelRequired": 1000059,
    "builderBarracksRequired": 1000040,
}
HALL_KEYS = ("townHallRequired", "builderHallRequired", "builderHallLevelRequired")
SECTIONS = {
    "troop": "units",
    "siege": "siege_machines",
    "siege-machine": "siege_machines",
    "spell": "spells",
    "hero": "heroes",
    "pet": "pets",
    "trap": "traps",
    "guardian": "guardians",
}


def compile_candidate(files, manifest, feed=None):
    raw = {}
    for path, _, item in files:
        if not isinstance(item, dict) or type(item.get("dataId")) is not int:
            continue
        if item["dataId"] in raw:
            raise ValueError("Duplicate public entity")
        raw[item["dataId"]] = (path, item)
    decisions = []
    definitions = []

    def prerequisites(item):
        result = []
        for key, identifier in FACILITIES.items():
            if key in item and item[key] != 0:
                result.append(Requirement(str(identifier), item[key]))
        return result

    def hall_for(identifier, target, visited=frozenset()):
        if identifier in visited or identifier not in raw:
            return None
        _, item = raw[identifier]
        row = next(
            (
                r
                for r in item.get("levels", [])
                if r.get("level") == target and r.get("supercharge") is not True
            ),
            None,
        )
        if row is None:
            return None
        if identifier in (1000001, 1000034):
            return target
        if identifier == 1000071 and target == 1:
            return 4  # explicit official-support decision, cost corroborated by owner
        if target == 1 and item.get("instances"):
            return min(r["builderHallRequired"] for r in item["instances"])
        explicit = next((row[k] for k in HALL_KEYS if k in row), None)
        gates = [
            hall_for(int(r.definition), r.target, visited | {identifier})
            for r in prerequisites(row) + prerequisites(item)
        ]
        if None in gates:
            return None
        if explicit is None and not gates:
            return None
        return max([explicit or 1, *gates])

    for identifier, (path, item) in sorted(raw.items()):
        village = "builder" if path.startswith("data/builder/") else "home"
        category = item.get("category", "unknown")
        section = "helpers" if "/helpers/" in path else SECTIONS.get(category, "buildings")
        if village == "builder":
            section += "2"
        issues = []
        rows = [r for r in item.get("levels", []) if r.get("supercharge") is not True]
        if not rows:
            decisions.append(f"{identifier}: отсутствует модель переходов")
            continue
        if section == "helpers":
            category = "helpers"
            if feed is not None:
                continue  # The pinned helper ID conflict is resolved by the versioned export publisher contract.
        if identifier == 93000002:
            decisions.append("93000002: конфликт числовой идентичности помощника")
            continue
        if category in {"equipment", "league", "crafted-defense"}:
            continue
        transitions = []
        for row in rows:
            level = row["level"]
            hall = hall_for(identifier, level)
            if hall is None:
                issues.append(f"Не определено требование ратуши уровня {level}.")
                continue
            resource = next(
                (
                    row[k]
                    for k in ("buildCostResource", "researchCostResource", "upgradeCostResource")
                    if k in row
                ),
                item.get("recruitmentCostResource"),
            )
            amount = next(
                (row[k] for k in ("buildCost", "researchCost", "upgradeCost") if k in row), None
            )
            vector = cost(amount, resource, village)
            mandatory = (
                None
                if vector is None
                else (
                    tuple(sorted(vector["amounts"].items()))
                    if vector["mode"] == "mandatory"
                    else ()
                )
            )
            alternatives = (
                tuple(sorted(vector["amounts"].items()))
                if vector and vector["mode"] == "alternative"
                else ()
            )
            seconds = duration(
                next(
                    (row[k] for k in ("buildTime", "researchTime", "upgradeTime") if k in row), None
                )
            )
            kind = (
                "research"
                if category in {"troop", "spell", "siege", "siege-machine"}
                else "hero"
                if category == "hero"
                else "pet"
                if category == "pet"
                else "construction"
            )
            queue = "lab" if kind == "research" else "pets" if category == "pet" else "builders"
            if seconds == 0:
                queue = None
            combined = prerequisites(row) + prerequisites(item)
            # Entity unlock and target-level access constrain the SAME
            # monotonically levelled facility. Level>=1 AND level>=5 is one
            # strongest gate, not two independent facilities or a mismatch.
            strongest = {}
            for requirement in combined:
                strongest[requirement.definition] = max(
                    strongest.get(requirement.definition, 0), requirement.target
                )
            requirements = [Requirement(key, target) for key, target in strongest.items()]
            # Preserve unknown prerequisite fields rather than silently omitting
            # them from a supposedly complete scheduling graph.
            unknown = [
                k
                for k in {*row, *item}
                if "Required" in k and k not in FACILITIES and k not in HALL_KEYS
            ]
            if unknown:
                issues.append("Не нормализованы условия: " + ", ".join(sorted(unknown)))
            if (
                level == rows[0]["level"]
                and seconds == 0
                and mandatory
                and all(v == 0 for _, v in mandatory)
            ):
                kind = "unlock"
            transitions.append(
                Transition(
                    level,
                    hall,
                    mandatory,
                    seconds,
                    queue,
                    tuple(sorted(set(requirements), key=lambda r: (r.definition, r.target))),
                    alternatives,
                    kind,
                )
            )
        if not transitions:
            decisions.append(f"{identifier}: все требования ратуши неизвестны")
            continue
        # Incomplete sequences cannot assert levels beyond the known transitions.
        if len(transitions) != len(rows):
            issues.append("Неполная последовательность переходов.")
        maximum_hall = 10 if village == "builder" else 18
        hall_issues = []
        availability = item.get(
            "availablePerBuilderHall" if village == "builder" else "availablePerTownHall"
        )
        if availability is not None:
            field = "builderHallLevel" if village == "builder" else "townHallLevel"
            counts = {r[field]: r["count"] for r in availability}
            # The explicit unlock requirement proves locked halls. An omitted
            # interior or later availability remains unknown, never carried.
            # Do not derive a zero from a missing row alone.
            unlock = transitions[0].hall
            for h in range(1, unlock):
                if h not in counts:
                    counts[h] = 0
            merge_halls = [r[field] for r in availability if "countAfterMerges" in r]
            if merge_halls:
                hall_issues.append(
                    (
                        min(merge_halls),
                        "Обязательная lineage объединённых зданий ещё не нормализована.",
                    )
                )
        else:
            # A singleton unit exists only once its explicitly derived unlock is
            # available, not once it happens to appear in a user's export.
            counts = {h: int(h >= transitions[0].hall) for h in range(1, maximum_hall + 1)}
        if identifier in (1000001, 1000034):
            counts = {h: 1 for h in range(1, maximum_hall + 1)}
        if identifier == 1000071:
            counts.update({4: 1, 5: 1, 6: 1})
        instances = []
        for ordinal, instance in enumerate(item.get("instances", []), 1):
            if instance["instance"] != ordinal:
                raise ValueError("Non-contiguous source construction ordinals")
            vector = cost(instance.get("buildCost"), instance.get("buildCostResource"), village)
            seconds = duration(instance.get("buildTime"))
            instances.append(
                Transition(
                    1,
                    instance["builderHallRequired"],
                    None if vector is None else tuple(sorted(vector["amounts"].items())),
                    seconds,
                    None if seconds == 0 else "builders",
                    kind="construction",
                )
            )
        definitions.append(
            Definition(
                str(identifier),
                identifier,
                village,
                section,
                category,
                item["name"],
                "level",
                tuple(sorted(counts.items())),
                tuple(transitions),
                (
                    f"https://github.com/chiefpansancolt/clash-of-clans-data/blob/{manifest['commit']}/{path}",
                ),
                tuple(sorted(set(issues))),
                tuple(instances),
                hall_issues=tuple(hall_issues),
            )
        )
        if identifier == 1000001:
            source_provenance = definitions[-1].provenance
            for row in rows:
                weapon = row.get("weapon")
                if weapon:
                    definitions.append(compile_weapon(identifier, row, weapon, source_provenance))
        if item.get("gearUp"):
            gear = item["gearUp"]
            unlock = hall_for(identifier, gear["requiresLevel"])
            counterpart = [
                key
                for key, (p, value) in raw.items()
                if p.startswith("data/builder/")
                and value["name"] == gear["requiresBuilderBuilding"]
            ]
            if unlock is None or len(counterpart) != 1:
                decisions.append(f"{identifier}: не определено условие gear-up")
            else:
                definitions.append(
                    compile_gear_up(
                        identifier,
                        item,
                        counts,
                        gear,
                        unlock,
                        counterpart[0],
                        definitions[-1].provenance,
                    )
                )
        special = []
        for row in item.get("levels", []):
            if row.get("supercharge") is not True:
                continue
            vector = cost(row.get("buildCost"), row.get("buildCostResource"), village)
            seconds = duration(row.get("buildTime"))
            special_hall = next((row[k] for k in HALL_KEYS if k in row), None)
            if special_hall is None:
                decisions.append(f"{identifier}: не определена ратуша ветви supercharge")
                continue
            ordinary = max((t.target for t in transitions if t.hall <= special_hall), default=0)
            if not ordinary:
                raise ValueError("Supercharge has no ordinary parent transition")
            special.append(
                Transition(
                    row["level"],
                    special_hall,
                    tuple(sorted(vector["amounts"].items()))
                    if vector and vector["mode"] == "mandatory"
                    else None,
                    seconds,
                    None if seconds == 0 else "builders",
                    (Requirement(str(identifier), ordinary),),
                    kind="supercharge",
                )
            )
        if special:
            unlock = min(t.hall for t in special)
            definitions.append(
                Definition(
                    f"{identifier}:sc",
                    identifier,
                    village,
                    section,
                    category,
                    item["name"] + " · Supercharge",
                    "supercharge",
                    tuple((h, n if h >= unlock else 0) for h, n in sorted(counts.items())),
                    tuple(special),
                    definitions[-1].provenance,
                    (
                        "Не подтверждены привязка supercharge к экземпляру, сбросы/доступность между ратушами и атрибуция активного таймера.",
                    ),
                )
            )
    # Strip impossible prerequisite references only with an explicit uncertainty;
    # unknown facilities are not free/time-zero requirements.
    targets = {d.key: {t.target for t in d.transitions} for d in definitions}
    from dataclasses import replace

    fixed = []
    for d in definitions:
        gaps = []
        rows = []
        for t in d.transitions:
            valid = tuple(r for r in t.requirements if r.target in targets.get(r.definition, set()))
            if len(valid) != len(t.requirements):
                gaps.append(f"Неизвестное условие уровня {t.target}.")
            rows.append(replace(t, requirements=valid))
        fixed.append(replace(d, transitions=tuple(rows), issues=d.issues + tuple(gaps)))
    if feed is not None:
        fixed.extend(compile_modules(feed, manifest))
        fixed.extend(compile_helpers(feed, manifest))
    catalogue = Catalogue(
        "candidate-pending-content-identity",
        tuple(fixed),
        tuple(
            (v, h, False) for v, cap in (("home", 18), ("builder", 10)) for h in range(1, cap + 1)
        ),
        (
            "Предварительный открытый каталог: цифры по версии источника, не подтверждённый полный scope.",
        ),
    )
    catalogue.validate()
    # A source revision alone is not a calculation version: adapter corrections
    # and field decisions can change outputs while input checksums stay equal.
    identity = hashlib.sha256(
        json.dumps(manifest, sort_keys=True).encode() + encode(catalogue)
    ).hexdigest()[:24]
    catalogue = replace(catalogue, version="candidate-" + identity)
    return catalogue, tuple(sorted(decisions))


def compile_weapon(identifier, hall_row, weapon, provenance):
    """Current-hall phases keep reset counters out of ordinary hall levels."""
    hall = hall_row["level"]
    transitions = []
    for row in weapon["levels"]:
        vector = cost(row.get("buildCost"), row.get("buildCostResource"), "home")
        seconds = duration(row.get("buildTime"))
        transitions.append(
            Transition(
                row["level"],
                hall,
                tuple(sorted(vector["amounts"].items()))
                if vector and vector["mode"] == "mandatory"
                else None,
                seconds,
                None if seconds == 0 else "builders",
                (Requirement(str(identifier), hall),),
                kind="unlock" if row["level"] == 1 and seconds == 0 else "construction",
            )
        )
    return Definition(
        f"{identifier}:weapon:{hall}",
        identifier,
        "home",
        "buildings",
        "weapon",
        weapon["name"] + f" · TH{hall}",
        "weapon",
        tuple((h, int(h == hall)) for h in range(1, 19)),
        tuple(transitions),
        provenance,
        ("Фазовая модель по версии источника; атрибуция активного таймера не подтверждена.",),
        phase_hall=hall,
    )


def compile_gear_up(identifier, item, counts, gear, unlock, counterpart, provenance):
    vector = cost(gear.get("cost"), gear.get("costResource"), "home")
    seconds = duration(gear.get("time"))
    return Definition(
        f"{identifier}:gear",
        identifier,
        "home",
        "buildings",
        "gear_up",
        item["name"] + " · Gear Up",
        "gear_up",
        tuple((h, int(n > 0 and h >= unlock)) for h, n in sorted(counts.items())),
        (
            Transition(
                1,
                unlock,
                tuple(sorted(vector["amounts"].items()))
                if vector and vector["mode"] == "mandatory"
                else None,
                seconds,
                "master_builder",
                (Requirement(str(identifier), gear["requiresLevel"]),),
                kind="gear_up",
                locks=("master_builder",),
            ),
        ),
        provenance,
        (
            "Master Builder использует отдельную междеревенскую занятость; полный общий граф и привязка таймера ещё не подтверждены.",
            f"Междеревенское условие: объект {counterpart}, уровень {gear['requiresBuilderBuildingLevel']}; не подменяется условием основной деревни.",
        ),
    )


def compile_helpers(feed, manifest):
    source = (
        "https://assets.clashk.ing/static_data.json#sha256="
        + manifest["files"]["feed.json"]["sha256"]
    )
    official = (
        "https://supercell.com/en/games/clashofclans/blog/news/big-changes-are-coming-to-gold-pass/"
    )
    identities = {
        93000000: "Builder's Apprentice",
        93000001: "Lab Assistant",
        93000002: "Alchemist",
        93000003: "Prospector",
    }
    result = []
    for item in feed.get("helpers", []):
        identifier = item["_id"]
        if identities.get(identifier) != item["name"]:
            raise ValueError("Unknown or changed public helper identity; update source decision")
        if identifier == 93000003:
            # Official mechanics override the erroneous feed's seven paid levels.
            result.append(
                Definition(
                    str(identifier),
                    identifier,
                    "home",
                    "helpers",
                    "helpers",
                    item["name"],
                    "level",
                    (),
                    (),
                    (source, official),
                    classification="seasonal_non_upgradeable",
                )
            )
            continue
        transitions = tuple(
            Transition(
                row["level"],
                row["required_townhall"],
                (("gems", row["upgrade_cost"]),),
                0,
                None,
                kind="helper",
            )
            for row in item["levels"]
        )
        result.append(
            Definition(
                str(identifier),
                identifier,
                "home",
                "helpers",
                "helpers",
                item["name"],
                "level",
                tuple((h, int(h >= transitions[0].hall)) for h in range(1, 19)),
                transitions,
                (
                    source,
                    "owner-confirmed-20261001:helper-upgrade-instant;not-work-time-or-cooldown",
                ),
            )
        )
    return result


def compile_modules(feed, manifest):
    """Target-level module branches; phase identity is never silently permanent.

    A phase must still be approved separately. Independent module upgrades use a
    builder AND the exclusive crafted-defense slot; different defenses can run
    concurrently. Sparky Stone conversion rewards are not purchase currencies.
    """
    result = []
    source = (
        "https://assets.clashk.ing/static_data.json#sha256="
        + manifest["files"]["feed.json"]["sha256"]
    )
    for station in feed.get("buildings", []):
        for defense in station.get("seasonal_defenses", []):
            for module in defense.get("modules", []):
                transitions = []
                for row in module.get("levels", []):
                    vector = cost(row.get("build_cost"), module.get("upgrade_resource"), "home")
                    if vector is None or vector["mode"] != "mandatory":
                        resources = None
                    else:
                        resources = tuple(sorted(vector["amounts"].items()))
                    seconds = duration(row.get("build_time"))
                    transitions.append(
                        Transition(
                            row["level"],
                            row["required_townhall"],
                            resources,
                            seconds,
                            None if seconds == 0 else "builders",
                            kind="crafted_module",
                            locks=(f"crafted:{defense['_id']}",),
                        )
                    )
                if not transitions:
                    continue
                result.append(
                    Definition(
                        str(module["_id"]),
                        module["_id"],
                        "home",
                        "buildings",
                        "crafted",
                        defense["name"] + " · " + module["name"],
                        "module",
                        tuple((h, int(h >= transitions[0].hall)) for h in range(1, 19)),
                        tuple(transitions),
                        (source,),
                        (
                            "Сезонная ветвь: границы фазы и получение станции ещё требуют подтверждения.",
                        ),
                        classification="seasonal_upgradeable",
                    )
                )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--primary-buildings", type=Path)
    parser.add_argument("--primary-special", type=Path)
    args = parser.parse_args()
    files, feed, manifest = load_snapshot(args.snapshot)
    catalogue, gaps = compile_candidate(files, manifest, feed)
    if args.primary_buildings is not None:
        from scripts.primary_buildings import (
            apply_builder_stage_unlocks,
            apply_primary_availability,
            apply_primary_buildings,
            apply_primary_camp_acquisitions,
            apply_primary_ordinary_gates,
            apply_primary_traps,
            apply_primary_weapons,
            apply_primary_worker_acquisitions,
        )
        from scripts.primary_research import apply_primary_companions, apply_primary_research
        from scripts.primary_special import (
            apply_primary_crafting_station,
            apply_primary_gear_values,
            apply_primary_guardians,
            apply_primary_modules,
            apply_primary_supercharge,
        )

        catalogue, revised = apply_primary_buildings(catalogue, args.primary_buildings)
        print(json.dumps({"primary_buildings_revised": len(revised)}))
        catalogue, revised = apply_primary_weapons(catalogue, args.primary_buildings)
        print(json.dumps({"primary_weapon_phases_revised": len(revised)}))
        catalogue, revised = apply_primary_research(catalogue, args.primary_buildings)
        print(json.dumps({"primary_research_revised": len(revised)}))
        catalogue, revised = apply_primary_traps(catalogue, args.primary_buildings)
        print(json.dumps({"primary_traps_revised": len(revised)}))
        catalogue, revised = apply_primary_worker_acquisitions(catalogue, args.primary_buildings)
        print(json.dumps({"primary_worker_acquisitions_revised": len(revised)}))
        catalogue, revised = apply_primary_camp_acquisitions(catalogue, args.primary_buildings)
        print(json.dumps({"primary_camp_acquisitions_revised": len(revised)}))
        catalogue, revised = apply_primary_modules(catalogue, args.primary_buildings, feed)
        print(json.dumps({"primary_modules_revised": len(revised)}))
        catalogue, revised = apply_primary_gear_values(catalogue, args.primary_buildings)
        print(json.dumps({"primary_gear_values_revised": len(revised)}))
        catalogue = apply_primary_crafting_station(catalogue, args.primary_buildings)
        catalogue, revised = apply_primary_guardians(catalogue, args.primary_buildings, feed)
        print(json.dumps({"primary_guardians_revised": len(revised)}))
        catalogue, revised = apply_primary_companions(catalogue, args.primary_buildings, feed)
        print(json.dumps({"primary_companions_revised": len(revised)}))
        if args.primary_special is not None:
            catalogue, revised = apply_primary_supercharge(
                catalogue, args.primary_buildings, args.primary_special
            )
            print(json.dumps({"primary_supercharge_revised": len(revised)}))
        catalogue, revised = apply_primary_availability(catalogue, args.primary_buildings)
        print(json.dumps({"primary_availability_revised": len(revised)}))
        catalogue, revised = apply_primary_ordinary_gates(catalogue, args.primary_buildings)
        print(json.dumps({"primary_ordinary_gates_revised": len(revised)}))
        catalogue, revised = apply_builder_stage_unlocks(catalogue)
        print(json.dumps({"primary_builder_stage_unlocks_revised": len(revised)}))
        from scripts.primary_consumption import apply_primary_consumption

        catalogue, revised = apply_primary_consumption(catalogue, args.primary_buildings)
        print(json.dumps({"primary_consumption_revised": len(revised)}))
    elif args.primary_special is not None:
        raise ValueError("Primary special branches require the primary building identity snapshot")
    raw = encode(catalogue)
    if args.output.exists():
        raise ValueError("Refusing to overwrite a catalogue artifact")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(raw)
    args.output.with_suffix(".sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n")
    print(
        json.dumps(
            {
                "version": catalogue.version,
                "definitions": len(catalogue.definitions),
                "unresolved": gaps,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
