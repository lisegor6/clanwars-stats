"""Primary CSV research prices use the SOURCE level; caps use TARGET level.

The bounded conversion intentionally does not approve unlocks or completeness.
Numeric GlobalID and explicit VisualLevel/Level identify rows, never indexes.
Optional time components are zero only when another component is explicit;
an entirely absent duration remains unknown (not an invented instant upgrade).
Format corroboration: Statscell/clash-of-clans-data 7c30a6da56a337aee9d6f2b4e0e6be3a5861b350,
src/parsers/upgradeStats.js formatUpdateTime; not a current-value source.
"""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from app.village.canonical import Catalogue, Requirement
from app.village.catalogue import encode
from scripts.inspect_game_logic import groups
from scripts.primary_buildings import natural_cell


def duration_components(row):
    values = [row.get("UpgradeTimeH", ""), row.get("UpgradeTimeM", "")]
    if not any(values):
        return None
    numbers = [natural_cell(value) if value else 0 for value in values]
    hours, minutes = numbers
    if hours is None or minutes is None:
        return None
    return hours * 3600 + minutes * 60


def research_rows(entity, level_field):
    village = entity["rows"][0].get("VillageType", "")
    if village not in ("", "0", "1"):
        raise ValueError("Unsupported research village")
    side = "builder" if village == "1" else "home"
    currencies = {"Gold": "gold", "Elixir": "elixir", "DarkElixir": "dark_elixir"}
    if side == "builder":
        currencies = {"Gold2": "builder_gold", "Elixir2": "builder_elixir"}
    resource = None
    result = {}
    for row in entity["rows"]:
        level = natural_cell(row.get(level_field))
        if level is None or level == 0 or level in result:
            raise ValueError("Ambiguous explicit research level")
        if row.get("UpgradeResource"):
            resource = row["UpgradeResource"]
        amount = natural_cell(row.get("UpgradeCost"))
        currency = currencies.get(resource) if resource is not None else None
        result[level] = {
            "side": side,
            "resources": ((currency, amount),) if currency and amount is not None else None,
            "seconds": duration_components(row),
            "laboratory": natural_cell(row.get("LaboratoryLevel")),
            "hero_hall": natural_cell(row.get("RequiredHeroTavernLevel")),
        }
    return result


def apply_primary_research(catalogue: Catalogue, snapshot: Path):
    manifest = json.loads((snapshot / "manifest.json").read_text())
    pool = {}
    for name, level_field in (("characters", "VisualLevel"), ("spells", "Level")):
        for entity in groups(snapshot, name):
            identifier = natural_cell(entity["id"])
            if identifier is None:
                continue
            if identifier in pool:
                raise ValueError("Duplicate primary research identity")
            pool[identifier] = (name, entity, level_field)
    revised = []
    definitions = []
    for definition in catalogue.definitions:
        if definition.branch != "level" or definition.category not in (
            "troop",
            "spell",
            "siege",
            "siege-machine",
        ):
            definitions.append(definition)
            continue
        match = pool.get(definition.data_id)
        if match is None:
            definitions.append(definition)
            continue
        name, entity, level_field = match
        rows = research_rows(entity, level_field)
        issues = list(definition.issues)
        transitions = []
        initial = min(rows)
        for old in definition.transitions:
            current = rows.get(old.target)
            if current is None or current["side"] != definition.village:
                raise ValueError("Primary research identity/level mismatch")
            if old.target == initial:
                # The first unlocked level is not bought at its NEXT-level cost.
                transitions.append(old)
                continue
            previous = rows.get(old.target - 1)
            if previous is None:
                raise ValueError("Missing explicit source research level")
            lab_id = "1000046" if definition.village == "builder" else "1000007"
            old_lab = [r.target for r in old.requirements if r.definition == lab_id]
            if current["laboratory"] is None or old_lab != [current["laboratory"]]:
                issues.append(
                    f"Первичный источник: требуется сверка лаборатории уровня {old.target}."
                )
            transitions.append(
                replace(
                    old,
                    resources=previous["resources"],
                    alternatives=(),
                    seconds=previous["seconds"],
                    queue=None if previous["seconds"] == 0 else "lab",
                )
            )
        if {t.target for t in transitions} != set(rows):
            issues.append(
                "Первичный источник: исследовательская последовательность отличается от модели."
            )
        source = manifest["files"][name]
        definitions.append(
            replace(
                definition,
                transitions=tuple(transitions),
                issues=tuple(sorted(set(issues))),
                provenance=definition.provenance
                + (source["url"] + "#sha256=" + source["csv_sha256"],),
            )
        )
        revised.append(definition.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-research-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(revised)


def apply_primary_companions(catalogue: Catalogue, snapshot: Path, feed):
    """Hero/pet export IDs come from pinned publisher TIDs, not CSV indexes.

    Deprecated prototypes and secondary combat forms (e.g. Phoenix Egg) do not
    become independent permanent pets. An ambiguous remaining TID fails closed.
    """
    identities: dict[int, tuple[str, str]] = {}
    sources: dict[tuple[str, str], list[dict]] = {}
    for name in ("heroes", "pets"):
        for item in feed.get(name, []):
            identifier = item["_id"]
            tid = item.get("TID", {}).get("name")
            if (
                type(identifier) is not int
                or type(tid) is not str
                or not tid
                or identifier in identities
            ):
                raise ValueError("Ambiguous publisher companion identity")
            identities[identifier] = (name, tid)
        for entity in groups(snapshot, name):
            first = entity["rows"][0]
            for flag in ("Deprecated", "IsSecondaryTroop"):
                if first.get(flag, "") not in ("", "TRUE", "FALSE"):
                    raise ValueError("Unknown companion eligibility flag")
            if any(first.get(flag) == "TRUE" for flag in ("Deprecated", "IsSecondaryTroop")):
                continue
            tid = first.get("TID")
            if type(tid) is str and tid:
                sources.setdefault((name, tid), []).append(entity)
    manifest = json.loads((snapshot / "manifest.json").read_text())
    altars = []
    for building in groups(snapshot, "buildings"):
        first = building["rows"][0]
        if first.get("IsHeroBarrack") == "TRUE" and first.get("VillageType") == "1":
            altars.append(building)
    altar_gates = {}
    definitions = []
    revised = []
    for definition in catalogue.definitions:
        if definition.branch != "level" or definition.category not in ("hero", "pet"):
            definitions.append(definition)
            continue
        identity = identities.get(definition.data_id)
        matches = sources.get(identity, []) if identity is not None else []
        if identity is None or len(matches) != 1:
            raise ValueError("Missing/ambiguous primary companion TID")
        name, tid = identity
        entity = matches[0]
        rows = research_rows(entity, "VisualLevel" if name == "heroes" else "TroopLevel")
        initial = min(rows)
        transitions = []
        issues = list(definition.issues)
        for old in definition.transitions:
            current = rows.get(old.target)
            if current is None or current["side"] != definition.village:
                raise ValueError("Primary companion identity/level mismatch")
            if old.target == initial:
                if definition.village == "builder" and name == "heroes":
                    matches = [a for a in altars if a["rows"][0].get("HeroType") == entity["name"]]
                    if len(matches) != 1:
                        raise ValueError("Missing/ambiguous explicit Builder hero altar")
                    altar = matches[0]
                    altar_id = natural_cell(altar["id"])
                    hero_gate = natural_cell(entity["rows"][0].get("RequiredTownHallLevel"))
                    building_gate = natural_cell(altar["rows"][0].get("TownHallLevel"))
                    if altar_id is None or hero_gate is None or building_gate is None:
                        raise ValueError("Unknown Builder hero acquisition gate")
                    altar_key = str(altar_id)
                    if not any(d.key == altar_key for d in catalogue.definitions):
                        raise ValueError("Unmodelled explicit Builder hero altar")
                    altar_gates[altar_key] = max(hero_gate, building_gate)
                    # Buying/restoring the altar already pays the acquisition.
                    # The automatic starting hero level is ONE free unlock,
                    # not a second purchase or levels 1..14 for the Copter.
                    requirements = tuple(
                        sorted(
                            set(old.requirements + (Requirement(altar_key, 1),)),
                            key=lambda r: (r.definition, r.target),
                        )
                    )
                    transitions.append(
                        replace(
                            old,
                            resources=(),
                            alternatives=(),
                            seconds=0,
                            queue=None,
                            kind="unlock",
                            requirements=requirements,
                        )
                    )
                else:
                    transitions.append(old)
                continue
            previous = rows.get(old.target - 1)
            if previous is None:
                raise ValueError("Missing explicit companion source level")
            facility = (
                "1000071"
                if name == "heroes" and definition.village == "home"
                else "1000068"
                if name == "pets"
                else None
            )
            requirement = current["hero_hall"] if name == "heroes" else current["laboratory"]
            if facility and [r.target for r in old.requirements if r.definition == facility] != [
                requirement
            ]:
                issues.append(
                    f"Первичный источник: требуется сверка доступа спутника уровня {old.target}."
                )
            queue = "pets" if name == "pets" else "builders"
            transitions.append(
                replace(
                    old,
                    resources=previous["resources"],
                    alternatives=(),
                    seconds=previous["seconds"],
                    queue=None if previous["seconds"] == 0 else queue,
                )
            )
        if {t.target for t in transitions} != set(rows):
            issues.append("Первичный источник: последовательность спутника отличается от модели.")
        source = manifest["files"][name]
        definitions.append(
            replace(
                definition,
                transitions=tuple(transitions),
                issues=tuple(sorted(set(issues))),
                provenance=definition.provenance
                + (
                    source["url"] + "#sha256=" + source["csv_sha256"],
                    "publisher-companion-tid:" + tid,
                ),
            )
        )
        revised.append(definition.key)
    for index, definition in enumerate(definitions):
        gate = altar_gates.get(definition.key)
        if gate is None:
            continue
        first = definition.transitions[0]
        if first.hall != gate:
            raise ValueError(
                "Builder altar canonical gate differs from both explicit acquisition conditions"
            )
        definitions[index] = replace(
            definition,
            issues=tuple(
                issue
                for issue in definition.issues
                if issue != f"Первичный источник: требуется сверка условий уровня {first.target}."
            ),
            provenance=definition.provenance
            + ("primary-hero-acquisition:altar-and-hero-hall-gates",),
        )
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-companions-draft")
    draft.validate()
    digest = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + digest), tuple(revised)
