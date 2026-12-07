"""Apply explicit target-level primary building prices to a draft catalogue.

This is not scope approval. Counts, special branches and prerequisite graphs
remain separate decisions. Blank operation values are unknown, never zero or
the preceding level's value. Only the entity-wide resource label is carried.
"""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from app.village.canonical import Catalogue, Definition, Requirement, Transition
from app.village.catalogue import encode
from scripts.inspect_game_logic import groups

CAMP_UNLOCK_SOURCE = (
    "https://supercell.com/en/games/clashofclans/blog/news/new-battle-copter-and-troop-abilities/"
)


def natural_cell(value: object) -> int | None:
    if not isinstance(value, str) or len(value) > 19 or not value.isascii() or not value.isdigit():
        return None
    number = int(value)
    return number if number <= 2**63 - 1 else None


def apply_primary_camp_acquisitions(catalogue: Catalogue, snapshot: Path):
    """Named primary NumberArray entries are construction ORDINALS, not levels.

    Independently explicit publisher ordinals and primary hall count increases
    corroborate the array binding. Numeric export identities never come from
    row order. Reinforcement ordinal one is an announced automatic BH6 unlock,
    not the unused shop price/time in the generic array.
    """
    contract = {
        1000042: ("TROOP_HOUSING_V2_COST", "TROOP_HOUSING_V2_BUILD_TIME_SECONDS", "BB Army Camp"),
        1000049: (
            "REINFORCEMENT_CAMP_COST",
            "REINFORCEMENT_CAMP_BUILD_TIME_SECONDS",
            "BB Reinforcement Camp",
        ),
    }
    globals_pool = {}
    required_names = {name for cost, time, _ in contract.values() for name in (cost, time)}
    for entity in groups(snapshot, "globals"):
        if entity["name"] in required_names:
            if entity["name"] in globals_pool:
                raise ValueError("Duplicate primary camp ordinal array")
            globals_pool[entity["name"]] = tuple(
                natural_cell(row.get("NumberArray")) for row in entity["rows"]
            )
    halls = {}
    for entity in groups(snapshot, "townhall_levels"):
        hall = natural_cell(entity["name"])
        if hall is None or not 1 <= hall <= 30 or hall in halls or len(entity["rows"]) != 1:
            raise ValueError("Ambiguous primary camp hall count row")
        halls[hall] = entity["rows"][0]
    manifest = json.loads((snapshot / "manifest.json").read_text())
    provenance = tuple(
        manifest["files"][name]["url"] + "#sha256=" + manifest["files"][name]["csv_sha256"]
        for name in ("globals", "townhall_levels")
    )
    definitions, revised = [], []
    for d in catalogue.definitions:
        if d.data_id not in contract or d.branch != "level":
            definitions.append(d)
            continue
        price_name, time_name, count_name = contract[d.data_id]
        prices, seconds = globals_pool.get(price_name), globals_pool.get(time_name)
        if (
            d.village != "builder"
            or d.section != "buildings2"
            or not d.instances
            or prices is None
            or seconds is None
            or len(prices) != len(d.instances)
            or len(seconds) != len(d.instances)
        ):
            raise ValueError("Missing/mismatched primary camp ordinal contract")
        for ordinal, t in enumerate(d.instances, 1):
            # Require an explicit count at each newly unlocked ordinal's hall.
            # No carry-forward of blank count cells is used as evidence.
            if natural_cell(halls.get(t.hall, {}).get(count_name)) != ordinal:
                raise ValueError("Camp ordinal unlock contradicts explicit primary hall count")
        acquisitions = []
        for ordinal, (old, amount, duration) in enumerate(
            zip(d.instances, prices, seconds, strict=True), 1
        ):
            if d.data_id == 1000049 and ordinal == 1:
                if old.hall != 6:
                    raise ValueError("Unexpected automatic reinforcement unlock")
                amount, duration = 0, 0
            acquisitions.append(
                replace(
                    old,
                    resources=None if amount is None else (("builder_elixir", amount),),
                    seconds=duration,
                    queue=None if duration == 0 else "builders",
                    kind="unlock" if amount == duration == 0 else "construction",
                )
            )
        # This generic level is only a container; actual work always uses the
        # independently validated ordinal acquisition. Do not charge it again.
        first = replace(
            d.transitions[0], hall=d.instances[0].hall, resources=(), seconds=0, queue=None
        )
        definitions.append(
            replace(
                d,
                transitions=(first,),
                instances=tuple(acquisitions),
                issues=tuple(
                    i
                    for i in d.issues
                    if i
                    != "Цены получения отдельных экземпляров ещё не сверены с первичным источником."
                    and i != "Первичный источник: требуется сверка условий уровня 1."
                ),
                provenance=d.provenance
                + provenance
                + ((CAMP_UNLOCK_SOURCE,) if d.data_id == 1000049 else ()),
            )
        )
        revised.append(d.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-camps-draft")
    draft.validate()
    return replace(
        draft, version="candidate-" + hashlib.sha256(encode(draft)).hexdigest()[:24]
    ), tuple(revised)


def apply_primary_availability(catalogue: Catalogue, snapshot: Path):
    """Hall table is a sparse *change* table, unlike operation price/time rows.

    Exact primary internal building/trap names bind numeric identities to count
    columns. Complete explicit hall rows are required. Only count columns carry
    their prior value; prices, level gates and timers never use this rule.
    Before the first count change there are zero slots. Merge consumption and
    cross-village entitlements remain separately unresolved, not free purchases.
    """
    tables = {}
    for entity in groups(snapshot, "townhall_levels"):
        hall = natural_cell(entity["name"])
        if hall is None or hall in tables or len(entity["rows"]) != 1:
            raise ValueError("Ambiguous primary availability hall")
        tables[hall] = entity["rows"][0]
    identities = {}
    for table_name in ("buildings", "traps"):
        for entity in groups(snapshot, table_name):
            identifier = natural_cell(entity["id"])
            if identifier is None:
                continue
            if identifier in identities:
                raise ValueError("Ambiguous primary availability identity")
            identities[identifier] = entity["name"]
    manifest = json.loads((snapshot / "manifest.json").read_text())
    source = manifest["files"]["townhall_levels"]
    provenance = source["url"] + "#sha256=" + source["csv_sha256"]
    definitions, revised = [], []
    for d in catalogue.definitions:
        name = identities.get(d.data_id)
        if d.branch != "level" or d.classification != "permanent" or name is None:
            definitions.append(d)
            continue
        maximum = 10 if d.village == "builder" else 18
        if any(h not in tables for h in range(1, maximum + 1)):
            raise ValueError("Incomplete primary hall change table")
        if name not in tables[1]:
            definitions.append(d)  # special entitlement, not a count column
            continue
        current, counts = 0, []
        for hall in range(1, maximum + 1):
            value = tables[hall].get(name)
            if value != "":
                count = natural_cell(value)
                if count is None or count > 10000:
                    raise ValueError("Invalid primary availability count change")
                current = count
            counts.append((hall, current))
        if d.mechanic == "bob_hut":
            # The count table describes physical slots, not the cross-village
            # entitlement. Mortar gear-up makes TH10 the earliest possible
            # Home unlock; the control condition is independently checked.
            if any(count != 1 for _, count in counts):
                raise ValueError("Unexpected primary B.O.B Home slot count")
            counts = [(h, int(h >= 10)) for h, _ in counts]
        if not any(count for _, count in counts):
            raise ValueError("No primary availability for modelled building")
        if d.instances and any(
            count != sum(t.hall <= h for t in d.instances) for h, count in counts
        ):
            raise ValueError("Primary counts contradict ordinal acquisition gates")
        definitions.append(
            replace(d, counts=tuple(counts), provenance=d.provenance + (provenance,))
        )
        revised.append(d.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-counts-draft")
    draft.validate()
    return replace(
        draft, version="candidate-" + hashlib.sha256(encode(draft)).hexdigest()[:24]
    ), tuple(revised)


def apply_builder_stage_unlocks(catalogue: Catalogue):
    """Official BH6 stage starts with these copies already at level one.

    Never waive later upgrades or every copy's construction. Available count
    increases must explicitly accommodate the announced automatic copies.
    This changes the versioned model, not saved levels or historical expenses.
    """
    automatic = {
        1000033: 10,
        1000035: 1,
        1000036: 1,
        1000037: 1,
        1000038: 1,
        1000048: 1,
        1000078: 1,
    }
    definitions, revised = [], []
    for d in catalogue.definitions:
        free = automatic.get(d.data_id)
        if free is None or d.village != "builder" or d.branch != "level":
            definitions.append(d)
            continue
        counts = dict(d.counts)
        if set(counts) != set(range(1, 11)) or counts[6] - counts[5] < free or d.instances:
            raise ValueError("BH6 automatic copies contradict availability model")
        if max(counts.values()) > 256 or d.transitions[0].target != 1:
            raise ValueError("Unsupported BH6 acquisition model")
        acquisitions, previous = [], 0
        for hall, count in sorted(counts.items()):
            if count < previous:
                raise ValueError("BH6 construction count regressed")
            for offset in range(count - previous):
                first = replace(d.transitions[0], hall=hall, requirements=())
                if hall == 6 and offset < free:
                    first = replace(
                        first, resources=(), alternatives=(), seconds=0, queue=None, kind="unlock"
                    )
                acquisitions.append(first)
            previous = count
        definitions.append(
            replace(
                d, instances=tuple(acquisitions), provenance=d.provenance + (CAMP_UNLOCK_SOURCE,)
            )
        )
        revised.append(d.key)
    draft = replace(
        catalogue, definitions=tuple(definitions), version="primary-stage-unlocks-draft"
    )
    draft.validate()
    return replace(
        draft, version="candidate-" + hashlib.sha256(encode(draft)).hexdigest()[:24]
    ), tuple(revised)


def apply_primary_ordinary_gates(catalogue: Catalogue, snapshot: Path):
    """Resolve ordinary hall gates using selected primary fields AND counts.

    Hall-own upgrades, B.O.B objectives and cross-village builder entitlements
    are excluded: their columns have different semantics. An explicitly zero
    gate means no additional hall restriction; actual slot availability and
    prerequisite facilities still restrict construction. Blank is not zero.
    """
    pool = {}
    for table_name in ("buildings", "traps"):
        for entity in groups(snapshot, table_name):
            identifier = natural_cell(entity["id"])
            if identifier is None:
                continue
            if identifier in pool:
                raise ValueError("Ambiguous primary ordinary gate identity")
            field = "Level" if table_name == "traps" else "BuildingLevel"
            levels = {}
            for row in entity["rows"]:
                level = natural_cell(row.get(field))
                if level is None or level in levels:
                    raise ValueError("Ambiguous primary ordinary gate target")
                levels[level] = natural_cell(row.get("TownHallLevel"))
            pool[identifier] = (table_name, levels)
    definitions, revised = [], []
    facilities = {d.key: d for d in catalogue.definitions}
    for d in catalogue.definitions:
        if (
            d.branch != "level"
            or d.data_id not in pool
            or d.data_id in (1000001, 1000034, 1000064, 1000065, 1000047)
            or d.classification != "permanent"
        ):
            definitions.append(d)
            continue
        unlock = min((h for h, count in d.counts if count), default=None)
        if unlock is None:
            definitions.append(d)
            continue
        table_name, gates = pool[d.data_id]
        rows, issues, previous = [], list(d.issues), 1
        for old in d.transitions:
            raw = gates.get(old.target)
            if raw is None or raw > 30:
                rows.append(old)
                previous = old.hall
                continue
            prerequisites = []
            for r in old.requirements:
                prerequisite = next(
                    t for t in facilities[r.definition].transitions if t.target == r.target
                )
                prerequisites.append(prerequisite.hall)
            hall = max(1, unlock, raw, previous, *prerequisites)
            rows.append(replace(old, hall=hall))
            previous = hall
            warning = (
                f"Первичный источник: требуется сверка ловушки уровня {old.target}."
                if table_name == "traps"
                else f"Первичный источник: требуется сверка условий уровня {old.target}."
            )
            issues = [i for i in issues if i != warning]
        definitions.append(replace(d, transitions=tuple(rows), issues=tuple(issues)))
        revised.append(d.key)
    # A corrected low-level Barracks gate also delays its troop unlock. Keep
    # the whole conjunction consistent, rather than updating the building and
    # leaving dependent first-level units available before their prerequisite.
    for _ in range(len(definitions) + 1):
        facilities = {d.key: d for d in definitions}
        updated, changed = [], False
        for d in definitions:
            rows, previous = [], 1
            for t in d.transitions:
                dependency_halls = [
                    next(
                        s.hall for s in facilities[r.definition].transitions if s.target == r.target
                    )
                    for r in t.requirements
                ]
                hall = max(t.hall, previous, *dependency_halls)
                rows.append(replace(t, hall=hall))
                previous = hall
                changed |= hall != t.hall
            counts = d.counts
            if (
                rows
                and d.branch == "level"
                and d.section
                in {
                    "units",
                    "units2",
                    "siege_machines",
                    "spells",
                    "heroes",
                    "heroes2",
                    "pets",
                    "guardians",
                }
            ):
                counts = tuple((h, 0 if h < rows[0].hall else count) for h, count in counts)
            updated.append(replace(d, transitions=tuple(rows), counts=counts))
        definitions = updated
        if not changed:
            break
    else:
        raise ValueError("Ordinary hall prerequisite propagation did not converge")
    draft = replace(
        catalogue, definitions=tuple(definitions), version="primary-ordinary-gates-draft"
    )
    draft.validate()
    return replace(
        draft, version="candidate-" + hashlib.sha256(encode(draft)).hexdigest()[:24]
    ), tuple(revised)


def building_operations(entity, time_units=("D", "H", "M", "S")):
    result = {}
    resource = None
    village = entity["rows"][0].get("VillageType", "")
    if village not in ("", "0", "1"):
        raise ValueError("Unsupported source village")
    side = "builder" if village == "1" else "home"
    currencies = {
        "Gold": "gold" if side == "home" else None,
        "Elixir": "elixir" if side == "home" else None,
        "Gold2": "builder_gold" if side == "builder" else None,
        "Elixir2": "builder_elixir" if side == "builder" else None,
        "DarkElixir": "dark_elixir" if side == "home" else None,
        "Diamonds": "gems",
    }
    for row in entity["rows"]:
        target = natural_cell(row.get("BuildingLevel"))
        if target is None or target == 0 or target in result:
            raise ValueError("Ambiguous explicit building target")
        if row.get("BuildResource"):
            resource = row["BuildResource"]
        currency = currencies.get(resource) if resource is not None else None
        amount = natural_cell(row.get("BuildCost"))
        resources: tuple[tuple[str, int], ...] | None = (
            ((currency, amount),) if currency and amount is not None else None
        )
        alternatives: tuple[tuple[str, int], ...] = ()
        # Alternative wall payment is per target level, not an entity-wide
        # inherited resource. Never sum both payments as mandatory expenditure.
        alternative_name = row.get("AltBuildResource", "")
        if alternative_name:
            alternative_currency = currencies.get(alternative_name)
            if not currency or not alternative_currency or amount is None:
                resources = None
            elif alternative_currency == currency:
                raise ValueError("Duplicate alternative payment currency")
            else:
                resources = ()
                alternatives = tuple(sorted(((currency, amount), (alternative_currency, amount))))
        factors = {"D": 86400, "H": 3600, "M": 60, "S": 1}
        times = [natural_cell(row.get("BuildTime" + unit)) for unit in time_units]
        seconds = (
            sum(
                value * factors[unit]
                for value, unit in zip(times, time_units, strict=True)
                if value is not None
            )
            if all(value is not None for value in times)
            else None
        )
        hall = natural_cell(row.get("TownHallLevel"))
        result[target] = {
            "side": side,
            "resources": resources,
            "alternatives": alternatives,
            "seconds": seconds,
            "hall": hall if hall and hall <= 30 else None,
            "raw_hall": hall,
            "raw_capital_hall": natural_cell(row.get("CapitalHallLevel")),
        }
    return result


def apply_primary_buildings(catalogue: Catalogue, snapshot: Path):
    entities = groups(snapshot, "buildings")
    manifest = json.loads((snapshot / "manifest.json").read_text())
    source = manifest["files"]["buildings"]
    provenance = source["url"] + "#sha256=" + source["csv_sha256"]
    pool = {}
    for entity in entities:
        identifier = natural_cell(entity["id"])
        if identifier is None:
            continue
        if identifier in pool:
            raise ValueError("Duplicate primary building identity")
        pool[identifier] = entity
    definitions = []
    decisions = []
    for definition in catalogue.definitions:
        if definition.branch != "level" or definition.section not in ("buildings", "buildings2"):
            definitions.append(definition)
            continue
        entity = pool.get(definition.data_id)
        if entity is None:
            definitions.append(definition)
            continue
        operations = building_operations(entity)
        transitions = []
        issues = list(definition.issues)
        if definition.instances:
            issues.append(
                "Цены получения отдельных экземпляров ещё не сверены с первичным источником."
            )
        for old in definition.transitions:
            operation = operations.get(old.target)
            if operation is None or operation["side"] != definition.village:
                raise ValueError("Primary identity/level does not match canonical building")
            if definition.data_id == 1000065 and old.target > 1:
                # These are objective completions, not ordinary construction.
                # Keep the independently pinned zero-cost/instant contract:
                # generic CSV BuildCost contains unused ordinary-upgrade values.
                # Official task semantics corroborate the objective distinction,
                # but the cross-village/OR dependencies remain an explicit gap.
                row = next(
                    r for r in entity["rows"] if natural_cell(r.get("BuildingLevel")) == old.target
                )
                if (
                    natural_cell(row.get("UpgradeTasksRequired")) != old.target - 1
                    or old.seconds != 0
                    or old.resources is None
                    or any(n for _, n in old.resources)
                    or old.alternatives
                ):
                    raise ValueError("Uncorroborated B.O.B objective operation")
                transitions.append(replace(old, kind="objective"))
                continue
            # The hall's own prerequisite is its previous hall. Canonical caps
            # describe the target hall; these are two different semantics.
            own_hall = definition.data_id in (1000001, 1000034)
            # Builder Hall's own previous-hall gate is stored in the shared
            # CapitalHallLevel column; TownHallLevel is intentionally blank.
            # This narrow binding does NOT reinterpret that column for traps
            # or infer a missing gate on another ordinary building.
            own_previous = (
                operation["raw_capital_hall"]
                if definition.data_id == 1000034
                else operation["raw_hall"]
            )
            hall_matches = (
                old.hall == old.target and own_previous == old.target - 1
                if own_hall
                else operation["hall"] == old.hall
            )
            if not hall_matches and definition.data_id == 1000064:
                if (
                    old.target != 1
                    or old.hall != 10
                    or operation["raw_hall"] != 1
                    or operation["seconds"] != 0
                    or operation["resources"] is None
                    or any(n for _, n in operation["resources"])
                ):
                    raise ValueError("Unknown B.O.B Home entitlement model")
                hall_matches = True
            if not hall_matches:
                issues.append(f"Первичный источник: требуется сверка условий уровня {old.target}.")
            transitions.append(
                replace(
                    old,
                    resources=operation["resources"],
                    alternatives=operation["alternatives"],
                    seconds=operation["seconds"],
                    queue=None if operation["seconds"] == 0 else "builders",
                )
            )
        if {t.target for t in transitions} != set(operations):
            issues.append("Первичный источник: последовательность уровней отличается от модели.")
        # Ordinal acquisition prices are NOT generic level-one prices.
        definitions.append(
            replace(
                definition,
                transitions=tuple(transitions),
                provenance=definition.provenance
                + (provenance,)
                + (
                    (
                        "https://supercell.com/en/games/clashofclans/blog/release-notes/full-patch-notes-bb2/",
                    )
                    if definition.data_id == 1000065
                    else ()
                ),
                issues=tuple(sorted(set(issues))),
                mechanic={1000065: "bob", 1000064: "bob_hut"}.get(
                    definition.data_id, definition.mechanic
                ),
            )
        )
        decisions.append(definition.key)
    # The old public JSON has no B.O.T.O transition. The primary source supplies
    # its numeric identity and actual acquisition price, rather than silently
    # dropping this worker building. Cross-village entitlement remains explicit.
    if 1000047 in pool and not any(d.data_id == 1000047 for d in definitions):
        entity = pool[1000047]
        operations = building_operations(entity)
        if set(operations) != {1} or operations[1]["side"] != "builder":
            raise ValueError("Unexpected primary B.O.T.O model")
        operation = operations[1]
        if operation["hall"] != 2:
            raise ValueError("Unexpected primary B.O.T.O hall requirement")
        definitions.append(
            Definition(
                "1000047",
                1000047,
                "builder",
                "buildings2",
                "builder-building",
                "B.O.T.O’s Shack",
                "level",
                tuple((h, int(h >= 2)) for h in range(1, 11)),
                (
                    Transition(
                        1,
                        2,
                        operation["resources"],
                        operation["seconds"],
                        None if operation["seconds"] == 0 else "builders",
                        kind="construction",
                    ),
                ),
                (provenance,),
                (),
                mechanic="boto",
            )
        )
        decisions.append("1000047")
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-buildings-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(decisions)


def apply_primary_traps(catalogue: Catalogue, snapshot: Path):
    """Trap Level is explicit; this table has D/H/M but no seconds column."""
    manifest = json.loads((snapshot / "manifest.json").read_text())
    source = manifest["files"]["traps"]
    pool = {}
    for entity in groups(snapshot, "traps"):
        identifier = natural_cell(entity["id"])
        if identifier is None:
            continue
        if identifier in pool:
            raise ValueError("Duplicate primary trap identity")
        pool[identifier] = entity
    definitions = []
    revised = []
    for definition in catalogue.definitions:
        if (
            definition.branch != "level"
            or definition.category != "trap"
            or definition.data_id not in pool
        ):
            definitions.append(definition)
            continue
        entity = pool[definition.data_id]
        copied = {"rows": [dict(row, BuildingLevel=row["Level"]) for row in entity["rows"]]}
        operations = building_operations(copied, ("D", "H", "M"))
        issues = list(definition.issues)
        transitions = []
        for old in definition.transitions:
            operation = operations.get(old.target)
            if operation is None or operation["side"] != definition.village:
                raise ValueError("Primary trap identity/level mismatch")
            if operation["hall"] != old.hall:
                issues.append(f"Первичный источник: требуется сверка ловушки уровня {old.target}.")
            transitions.append(
                replace(
                    old,
                    resources=operation["resources"],
                    alternatives=operation["alternatives"],
                    seconds=operation["seconds"],
                    queue=None if operation["seconds"] == 0 else "builders",
                )
            )
        if {t.target for t in transitions} != set(operations):
            issues.append("Первичный источник: последовательность ловушки отличается от модели.")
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
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-traps-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(revised)


def apply_primary_worker_acquisitions(catalogue: Catalogue, snapshot: Path):
    """Five ordinary huts have ordinal Gem purchases, not five free huts.

    The primary source version explicitly makes the second purchase zero.
    Older prices are not silently mixed into this version. This does not infer
    unlocked builder capacity from a user's hall or from a missing export row.
    """
    values = {}
    names = {2: "WORKER_COST_2ND", 3: "WORKER_COST_3RD", 4: "WORKER_COST_4TH", 5: "WORKER_COST_5TH"}
    for entity in groups(snapshot, "globals"):
        if entity["name"] not in names.values():
            continue
        if entity["name"] in values or len(entity["rows"]) != 1:
            raise ValueError("Ambiguous primary worker acquisition price")
        values[entity["name"]] = natural_cell(entity["rows"][0].get("NumberValue"))
    manifest = json.loads((snapshot / "manifest.json").read_text())
    source = manifest["files"]["globals"]
    definitions = []
    revised = []
    for definition in catalogue.definitions:
        if definition.key != "1000015" or definition.branch != "level":
            definitions.append(definition)
            continue
        first = next((t for t in definition.transitions if t.target == 1), None)
        if first is None or first.seconds != 0 or first.resources is None or first.alternatives:
            raise ValueError("Unknown primary first builder acquisition")
        if first.resources != (("gems", 0),) or max(n for _, n in definition.counts) != 5:
            raise ValueError("Unexpected primary ordinary hut model")
        acquisitions = [replace(first, kind="unlock")]
        for _, name in sorted(names.items()):
            price = values.get(name)
            acquisitions.append(
                Transition(
                    1,
                    first.hall,
                    (("gems", price),) if price is not None else None,
                    0,
                    None,
                    kind="construction",
                )
            )
        instances = tuple(acquisitions)
        definitions.append(
            replace(
                definition,
                instances=instances,
                provenance=definition.provenance
                + (source["url"] + "#sha256=" + source["csv_sha256"],),
            )
        )
        revised.append(definition.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-workers-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(revised)


def apply_primary_weapons(catalogue: Catalogue, snapshot: Path):
    """Bind weapon rows through the Town Hall's explicit Weapon reference.

    Old TH12–16 five-level weapon models must not create removed upgrades in a
    source version that exposes only the free first weapon level. No inference
    from array position, similar English names or a blank TH18 reference.
    """
    buildings = groups(snapshot, "buildings")
    halls = [item for item in buildings if item["id"] == "1000001"]
    if len(halls) != 1:
        raise ValueError("Missing/ambiguous primary Town Hall identity")
    references = {}
    for row in halls[0]["rows"]:
        hall = natural_cell(row.get("BuildingLevel"))
        if row.get("Weapon"):
            if hall is None or hall in references:
                raise ValueError("Invalid primary weapon phase")
            references[hall] = row["Weapon"]
    weapons = {}
    for item in groups(snapshot, "weapons"):
        if item["name"] in weapons:
            raise ValueError("Duplicate primary weapon name")
        weapons[item["name"]] = item
    manifest = json.loads((snapshot / "manifest.json").read_text())
    provenance = tuple(
        manifest["files"][name]["url"] + "#sha256=" + manifest["files"][name]["csv_sha256"]
        for name in ("buildings", "weapons")
    )
    definitions = []
    revised = []
    for definition in catalogue.definitions:
        if definition.branch != "weapon" or definition.data_id != 1000001:
            definitions.append(definition)
            continue
        phase = definition.phase_hall
        if type(phase) is not int:
            raise ValueError("Weapon requires an explicit phase hall")
        reference = references.get(phase)
        if reference not in weapons:
            raise ValueError("Canonical weapon has no explicit primary phase")
        entity = weapons[reference]
        # Share ONLY the explicit target-level operation conversion, not hall
        # requirements from an unrelated weapon column.
        copied = {
            "rows": [
                dict(row, BuildingLevel=row["Level"], VillageType="") for row in entity["rows"]
            ]
        }
        operations = building_operations(copied)
        transitions = tuple(
            Transition(
                target,
                phase,
                operation["resources"],
                operation["seconds"],
                None if operation["seconds"] == 0 else "builders",
                (Requirement("1000001", phase),),
                kind="unlock" if target == 1 and operation["seconds"] == 0 else "construction",
            )
            for target, operation in sorted(operations.items())
        )
        definitions.append(
            replace(
                definition,
                transitions=transitions,
                # The phase/reference and its whole level sequence are now
                # explicitly bound. Runtime parent timers remain ambiguous and
                # cannot complete or pay a weapon upgrade on their own.
                issues=tuple(
                    i
                    for i in definition.issues
                    if i
                    != "Фазовая модель по версии источника; атрибуция активного таймера не подтверждена."
                ),
                provenance=definition.provenance
                + provenance
                + (
                    "https://supercell.com/en/games/clashofclans/blog/release-notes/get-ready-for-ranked-update/",
                    "https://supercell.com/en/games/clashofclans/blog/release-notes/full-patch-notes-th16/",
                ),
            )
        )
        revised.append(definition.key)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-weapons-draft")
    draft.validate()
    identity = hashlib.sha256(encode(draft)).hexdigest()[:24]
    return replace(draft, version="candidate-" + identity), tuple(revised)
