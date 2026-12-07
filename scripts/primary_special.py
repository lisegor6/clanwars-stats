"""Primary crafted-module values bound by publisher ID and exact Supercell TID.

Module levels are implicit ordered rows in this table; the independently pinned
publisher contract must supply the same contiguous 1..N level sequence. Never
derive an export ID from row position, translated name or a TID suffix.
"""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from app.village.canonical import Catalogue, Requirement
from app.village.catalogue import encode
from scripts.inspect_game_logic import groups
from scripts.primary_buildings import building_operations, natural_cell

TH18_SUPERCHARGE_SOURCE = (
    "https://supercell.com/en/games/clashofclans/blog/release-notes/august-update-3/"
)


def apply_primary_gear_values(catalogue: Catalogue, snapshot: Path):
    """One gear-up operation, explicit parent level and numeric counterpart.

    GearUpLevelRequirement is zero-based in this source schema; the separate
    official Archer Tower announcement corroborates 5 → displayed level 6.
    GearUpTime is minutes. No ordinary parent timer is attributed to this branch.
    """
    expected = {1000008: (1000041, 4, 7), 1000009: (1000048, 6, 10), 1000013: (1000045, 8, 8)}
    pool, names = {}, {}
    for entity in groups(snapshot, "buildings"):
        identifier = natural_cell(entity["id"])
        if identifier is None:
            continue
        if identifier in pool or entity["name"] in names:
            raise ValueError("Ambiguous primary gear-up identity")
        pool[identifier], names[entity["name"]] = entity, identifier
    manifest = json.loads((snapshot / "manifest.json").read_text())
    source = manifest["files"]["buildings"]
    provenance = source["url"] + "#sha256=" + source["csv_sha256"]
    definitions, revised = [], []
    for d in catalogue.definitions:
        if d.branch != "gear_up":
            definitions.append(d)
            continue
        if d.data_id not in expected or d.data_id not in pool or len(d.transitions) != 1:
            raise ValueError("Unsupported primary gear-up contract")
        counterpart, required, parent_level = expected[d.data_id]
        entity, old = pool[d.data_id], d.transitions[0]
        first = entity["rows"][0]
        if (
            names.get(first.get("GearUpBuilding")) != counterpart
            or natural_cell(first.get("GearUpLevelRequirement")) != required - 1
            or first.get("GearUpResource") != "Gold"
            or old.requirements != (Requirement(str(d.data_id), parent_level),)
        ):
            raise ValueError("Primary gear-up prerequisite contract changed")
        rows = [r for r in entity["rows"] if natural_cell(r.get("BuildingLevel")) == parent_level]
        if len(rows) != 1:
            raise ValueError("Ambiguous primary gear-up parent level")
        price, minutes = (
            natural_cell(rows[0].get("GearUpCost")),
            natural_cell(rows[0].get("GearUpTime")),
        )
        definitions.append(
            replace(
                d,
                transitions=(
                    replace(
                        old,
                        resources=None if price is None else (("gold", price),),
                        seconds=None if minutes is None else minutes * 60,
                    ),
                ),
                mechanic="gear_up",
                issues=tuple(
                    i
                    for i in d.issues
                    if i
                    not in {
                        "Master Builder использует отдельную междеревенскую занятость; полный общий граф и привязка таймера ещё не подтверждены.",
                        f"Междеревенское условие: объект {counterpart}, уровень {required}; не подменяется условием основной деревни.",
                    }
                ),
                provenance=d.provenance
                + (
                    provenance,
                    "https://supercell.com/en/games/clashofclans/blog/news/cheer-up-its-an-archer-tower-gear-up/",
                ),
            )
        )
        revised.append(d.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-gear-values-draft")
    draft.validate()
    return replace(
        draft, version="candidate-" + hashlib.sha256(encode(draft)).hexdigest()[:24]
    ), tuple(revised)


def apply_primary_crafting_station(catalogue: Catalogue, snapshot: Path):
    """Seasonal UI container is not a permanent level-one building purchase.

    Generic CSV TH17 is overridden by the explicitly announced August phase
    (TH11). No end date is inferred from its announcement or another season.
    Nested modules retain their separately validated upgrade models.
    """
    matches = [e for e in groups(snapshot, "buildings") if natural_cell(e["id"]) == 1000097]
    if len(matches) != 1:
        raise ValueError("Missing/ambiguous numeric crafting station")
    entity = matches[0]
    operations = building_operations(entity)
    if (
        set(operations) != {1}
        or entity["rows"][0].get("SeasonalDefense") != "TRUE"
        or operations[1]["seconds"] != 0
        or operations[1]["resources"] != (("gold", 0),)
    ):
        raise ValueError("Unknown crafting station acquisition model")
    source = json.loads((snapshot / "manifest.json").read_text())["files"]["buildings"]
    definitions = []
    found = False
    for definition in catalogue.definitions:
        if definition.key == "1000097":
            found = True
            definition = replace(
                definition,
                counts=(),
                transitions=(),
                instances=(),
                issues=(),
                classification="seasonal_non_upgradeable",
                provenance=definition.provenance
                + (
                    source["url"] + "#sha256=" + source["csv_sha256"],
                    "https://supercell.com/en/games/clashofclans/blog/news/the-awesome-quest-is-here/",
                ),
            )
        definitions.append(definition)
    if not found:
        raise ValueError("Crafting station container absent from catalogue")
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-station-draft")
    draft.validate()
    digest = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + digest)


def apply_primary_modules(catalogue: Catalogue, snapshot: Path, feed):
    identities: dict[int, str] = {}
    for station in feed.get("buildings", []):
        for defense in station.get("seasonal_defenses", []):
            for module in defense.get("modules", []):
                identifier = module["_id"]
                tid = module.get("TID", {}).get("name")
                if (
                    type(identifier) is not int
                    or type(tid) is not str
                    or not tid
                    or identifier in identities
                ):
                    raise ValueError("Ambiguous publisher module identity")
                identities[identifier] = tid
    sources: dict[str, list[dict]] = {}
    for entity in groups(snapshot, "seasonal_defense_modules"):
        tid = entity["rows"][0].get("TID")
        if type(tid) is str and tid:
            sources.setdefault(tid, []).append(entity)
    manifest = json.loads((snapshot / "manifest.json").read_text())
    source = manifest["files"]["seasonal_defense_modules"]
    definitions = []
    revised = []
    for definition in catalogue.definitions:
        if definition.branch != "module":
            definitions.append(definition)
            continue
        tid = identities.get(definition.data_id)
        matches = sources.get(tid, []) if tid is not None else []
        if tid is None or len(matches) != 1:
            raise ValueError("Missing/ambiguous primary module TID")
        entity = matches[0]
        if [t.target for t in definition.transitions] != list(range(1, len(entity["rows"]) + 1)):
            raise ValueError("Publisher/primary module level sequence mismatch")
        operations = building_operations(
            {
                "rows": [
                    dict(row, BuildingLevel=str(level), VillageType="")
                    for level, row in enumerate(entity["rows"], 1)
                ]
            }
        )
        transitions = []
        issues = list(definition.issues)
        for old in definition.transitions:
            operation = operations[old.target]
            if operation["hall"] != old.hall:
                issues.append(
                    f"Первичный источник: требуется сверка фазы модуля уровня {old.target}."
                )
            transitions.append(
                replace(
                    old,
                    resources=operation["resources"],
                    alternatives=operation["alternatives"],
                    seconds=operation["seconds"],
                    queue=None if operation["seconds"] == 0 else "builders",
                )
            )
        definitions.append(
            replace(
                definition,
                transitions=tuple(transitions),
                issues=tuple(sorted(set(issues))),
                provenance=definition.provenance
                + (
                    source["url"] + "#sha256=" + source["csv_sha256"],
                    "publisher-module-tid:" + tid,
                ),
            )
        )
        revised.append(definition.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-modules-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(revised)


def apply_primary_supercharge(catalogue: Catalogue, snapshot: Path, special: Path):
    buildings = {}
    for item in groups(snapshot, "buildings"):
        identifier = natural_cell(item["id"])
        if identifier is None:
            continue
        if identifier in buildings:
            raise ValueError("Duplicate numeric supercharge parent")
        buildings[identifier] = item
    branches = {}
    for entity in groups(special, "mini_levels"):
        if entity["name"] in branches:
            raise ValueError("Duplicate primary supercharge branch")
        branches[entity["name"]] = entity
    manifest = json.loads((special / "manifest.json").read_text())
    source = manifest["files"]["mini_levels"]
    definitions = []
    revised = []
    for definition in catalogue.definitions:
        if definition.branch != "supercharge":
            definitions.append(definition)
            continue
        parent = buildings.get(definition.data_id)
        if parent is None:
            raise ValueError("Missing numeric supercharge parent")
        names = {row["MiniLevels"] for row in parent["rows"] if row.get("MiniLevels")}
        if len(names) != 1:
            raise ValueError("Missing/ambiguous explicit supercharge reference")
        name = next(iter(names))
        entity = branches.get(name)
        if entity is None or entity["rows"][0].get("TargetBuilding") != parent["name"]:
            raise ValueError("Supercharge reference does not match its primary parent")
        copied = []
        hall = ""
        for row in entity["rows"]:
            if row.get("RequiredTownHallLevel"):
                hall = row["RequiredTownHallLevel"]
            copied.append(
                dict(
                    row,
                    BuildingLevel=row["Level"],
                    TownHallLevel=hall,
                    VillageType=parent["rows"][0].get("VillageType", ""),
                )
            )
        operations = building_operations({"rows": copied})
        issues = list(definition.issues)
        transitions = []
        announcement_gate = definition.data_id in (1000015, 1000077)
        for old in definition.transitions:
            operation = operations.get(old.target)
            if operation is None:
                raise ValueError("Missing explicit primary supercharge target")
            # The dated publisher announcement explicitly overrides this one
            # CSV field for these two numeric identities, not every branch.
            # An unexpected later gate is not overwritten with a lower one.
            resolved_hall = operation["hall"]
            if announcement_gate:
                if old.hall != 18 or resolved_hall not in (17, 18):
                    raise ValueError("Unexpected announced TH18 supercharge gate")
                resolved_hall = 18
            if resolved_hall != old.hall:
                issues.append(
                    f"Первичный источник: требуется сверка ратуши supercharge уровня {old.target}."
                )
            transitions.append(
                replace(
                    old,
                    hall=18 if announcement_gate else old.hall,
                    resources=operation["resources"],
                    alternatives=operation["alternatives"],
                    seconds=operation["seconds"],
                    queue=None if operation["seconds"] == 0 else "builders",
                )
            )
        if {t.target for t in transitions} != set(operations):
            issues.append(
                "Первичный источник: последовательность supercharge отличается от модели."
            )
        ordinary = [
            d
            for d in catalogue.definitions
            if d.data_id == definition.data_id and d.branch == "level"
        ]
        mechanic = definition.mechanic
        if len(ordinary) == 1:
            maximum = ordinary[0].transitions[-1]
            if any(
                t.requirements != (Requirement(ordinary[0].key, maximum.target),)
                or t.hall < maximum.hall
                for t in transitions
            ):
                raise ValueError("Supercharge requires its globally maximum ordinary parent")
            mechanic = "supercharge"
            issues = [
                i
                for i in issues
                if i
                != "Не подтверждены привязка supercharge к экземпляру, сбросы/доступность между ратушами и атрибуция активного таймера."
            ]
        definitions.append(
            replace(
                definition,
                transitions=tuple(transitions),
                issues=tuple(sorted(set(issues))),
                mechanic=mechanic,
                provenance=definition.provenance
                + (source["url"] + "#sha256=" + source["csv_sha256"],)
                + ((TH18_SUPERCHARGE_SOURCE,) if announcement_gate else ())
                + (
                    "https://support.supercell.com/clash-of-clans/en/articles/supercharge-2-2.html",
                ),
            )
        )
        revised.append(definition.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-supercharge-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(revised)


def apply_primary_guardians(catalogue: Catalogue, snapshot: Path, feed):
    """Export ID → publisher TID → primary UpgradeData → explicit source level.

    Combat character levels, translated names and row positions are not IDs.
    Prototype/deprecated guardians are not independent available upgrades.
    UpgradeData level 1 pays guardian 1→2, not its automatic initial unlock.
    """
    identities = {}
    publisher_levels = {}
    for item in feed.get("guardians", []):
        identifier, tid = item.get("_id"), item.get("TID", {}).get("name")
        if (
            type(identifier) is not int
            or type(tid) is not str
            or not tid
            or identifier in identities
        ):
            raise ValueError("Ambiguous publisher guardian identity")
        identities[identifier] = tid
        publisher_levels[identifier] = [r.get("level") for r in item.get("levels", [])]
    sources = {}
    for entity in groups(snapshot, "guardians"):
        first = entity["rows"][0]
        if first.get("Deprecated", "") not in ("", "FALSE", "TRUE"):
            raise ValueError("Unknown guardian eligibility flag")
        if first.get("Deprecated") == "TRUE":
            continue
        tid = first.get("TID")
        if not tid or tid in sources:
            raise ValueError("Ambiguous primary guardian TID")
        sources[tid] = entity
    upgrades = {}
    for entity in groups(snapshot, "upgrade_data"):
        if entity["name"] in upgrades:
            raise ValueError("Ambiguous primary upgrade-data reference")
        upgrades[entity["name"]] = entity
    manifest = json.loads((snapshot / "manifest.json").read_text())
    definitions, revised = [], []
    for definition in catalogue.definitions:
        if definition.category != "guardian":
            definitions.append(definition)
            continue
        entity = sources.get(identities.get(definition.data_id))
        if entity is None:
            raise ValueError("Missing primary guardian identity")
        first = entity["rows"][0]
        levels = publisher_levels[definition.data_id]
        raw_levels = [natural_cell(row.get("Level")) for row in entity["rows"]]
        # Logger leaves later Level cells blank. The independent publisher
        # contract supplies explicit levels; primary combat progression must
        # corroborate each such row. This never supplies a numeric export ID.
        if len(raw_levels) != len(levels) or any(
            type(target) is not int
            or (
                raw != target
                if raw is not None
                else natural_cell(row.get("CharacterLevels")) != target
            )
            for target, raw, row in zip(levels, raw_levels, entity["rows"], strict=True)
        ):
            raise ValueError("Uncorroborated primary guardian level")
        if levels != [t.target for t in definition.transitions] or levels[0] != 1:
            raise ValueError("Primary guardian level sequence mismatch")
        upgrade = upgrades.get(first.get("UpgradeData"))
        if upgrade is None or upgrade["rows"][0].get("UpgradeType") != "Building":
            raise ValueError("Unknown guardian upgrade mechanism")
        copied = []
        for row in upgrade["rows"]:
            source_level = natural_cell(row.get("UpgradeLevel"))
            if source_level is None:
                raise ValueError("Unknown guardian upgrade source level")
            copied.append(
                {
                    "BuildingLevel": str(source_level + 1),
                    "VillageType": "",
                    "TownHallLevel": "18",
                    "BuildResource": row.get("UpgradeResource", ""),
                    "AltBuildResource": row.get("AltUpgradeResource", ""),
                    "BuildCost": row.get("UpgradeCost", ""),
                    **{
                        "BuildTime" + unit: row.get("UpgradeTime" + word, "")
                        for unit, word in (
                            ("D", "Days"),
                            ("H", "Hours"),
                            ("M", "Minutes"),
                            ("S", "Seconds"),
                        )
                    },
                }
            )
        operations = building_operations({"rows": copied})
        if set(operations) != set(levels[1:]):
            raise ValueError("Incomplete primary guardian upgrade-data sequence")
        initial = definition.transitions[0]
        if initial.seconds != 0 or initial.resources not in ((), (("elixir", 0),)):
            raise ValueError("Unconfirmed guardian initial acquisition")
        transitions = [initial]
        for old in definition.transitions[1:]:
            operation = operations[old.target]
            if old.hall != 18:
                raise ValueError("Unconfirmed guardian hall scope")
            transitions.append(
                replace(
                    old,
                    resources=operation["resources"],
                    alternatives=operation["alternatives"],
                    seconds=operation["seconds"],
                    queue=None if operation["seconds"] == 0 else "builders",
                )
            )
        definitions.append(
            replace(
                definition,
                transitions=tuple(transitions),
                provenance=definition.provenance
                + tuple(
                    manifest["files"][name]["url"]
                    + "#sha256="
                    + manifest["files"][name]["csv_sha256"]
                    for name in ("guardians", "upgrade_data")
                )
                + ("publisher-guardian-tid:" + identities[definition.data_id],),
            )
        )
        revised.append(definition.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-guardians-draft")
    draft.validate()
    digest = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + digest), tuple(revised)
