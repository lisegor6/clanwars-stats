"""Pure, source-specific research normalization; NOT a canonical game catalogue."""

from __future__ import annotations

from collections import Counter

SCHEMA_VERSION = "catalogue-research-v2"
CURRENCIES = {
    "Gold": "gold",
    "Elixir": "elixir",
    "Dark Elixir": "dark_elixir",
    "Builder Gold": "builder_gold",
    "Builder Elixir": "builder_elixir",
    "Gems": "gems",
    "Shiny Ore": "shiny_ore",
    "Glowy Ore": "glowy_ore",
    "Starry Ore": "starry_ore",
    "Sparky Stones": "sparky_stones",
}
FEED_CATEGORIES = {
    "buildings",
    "traps",
    "troops",
    "spells",
    "heroes",
    "pets",
    "helpers",
    "guardians",
}
REQUIRED_SCOPE = {
    "home": [
        "defenses",
        "traps",
        "walls",
        "resources",
        "army_support",
        "troops",
        "spells",
        "siege",
        "heroes",
        "pets",
        "helpers",
        "crafted_modules",
        "guardians",
        "special_branches",
    ],
    "builder": [
        "defenses",
        "traps",
        "walls",
        "resources",
        "army_support",
        "troops",
        "heroes",
        "special_branches",
    ],
}
# Names never prove identity. These two IDs refer to an altar/building vs a hero;
# disclose the mismatch and DO NOT compare their costs as equivalent operations.
ALIASES = {
    1000053: ("Battle Machine Altar", "Battle Machine", "building_vs_hero_semantics_unresolved"),
    1000080: ("Battle Copter Altar", "Battle Copter", "building_vs_hero_semantics_unresolved"),
}


class InvalidCatalogue(ValueError):
    pass


def integer(value, *, positive=False):
    if type(value) is not int or not (1 if positive else 0) <= value <= 2**63 - 1:
        raise InvalidCatalogue("Invalid bounded integer")
    return value


def duration(value):
    """Unknown is None. Explicit zero is zero; no empty-object => zero shortcut."""
    if type(value) is int:
        return integer(value)
    if (
        not isinstance(value, dict)
        or not value
        or set(value) - {"days", "hours", "minutes", "seconds"}
    ):
        return None
    total = sum(
        integer(part) * {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1}[key]
        for key, part in value.items()
    )
    return integer(total)


def first(row, keys):
    return next((row[key] for key in keys if key in row), None)


def currency_name(resource, village):
    """Normalize before constructing either mandatory or alternative payments."""
    if village not in ("home", "builder"):
        return None
    currency = CURRENCIES.get(resource) if isinstance(resource, str) else None
    if village == "builder":
        if currency in ("gold", "elixir"):
            currency = "builder_" + currency
        if currency not in ("builder_gold", "builder_elixir", "gems"):
            return None
    elif currency in ("builder_gold", "builder_elixir"):
        return None
    return currency


def cost(value, resource, village):
    if value is None:
        return None
    if type(value) is not int:
        return None
    integer(value)
    # Wall payment alternatives are not two mandatory costs to sum.
    if resource in ("Gold or Elixir", "Gold/Elixir", "Gold, Elixir"):
        currencies = [currency_name(name, village) for name in ("Gold", "Elixir")]
        if None in currencies:
            return None
        return {"mode": "alternative", "amounts": {name: value for name in currencies}}
    currency = currency_name(resource, village)
    return {"mode": "mandatory", "amounts": {currency: value}} if currency else None


def validate_rows(rows):
    if (
        not isinstance(rows, list)
        or len(rows) > 1000
        or any(not isinstance(row, dict) for row in rows)
    ):
        raise InvalidCatalogue("Invalid bounded level list")
    return rows


def step(row, source, village, branch="ordinary", parent=None, inherited_resource=None):
    level = integer(row.get("level"), positive=True)
    if source == "pinned":
        value = first(row, ("buildCost", "researchCost", "upgradeCost"))
        resource = (
            first(row, ("buildCostResource", "researchCostResource", "upgradeCostResource"))
            or inherited_resource
        )
        timer = first(row, ("buildTime", "researchTime", "upgradeTime"))
        hall = first(row, ("townHallRequired", "builderHallRequired"))
        operation = (
            "build" if "buildCost" in row else "research" if "researchCost" in row else "upgrade"
        )
    else:
        value = first(row, ("build_cost", "upgrade_cost"))
        resource = row.get("upgrade_resource", inherited_resource)
        timer = first(row, ("build_time", "upgrade_time"))
        hall = first(row, ("required_townhall", "required_builderhall"))
        operation = "build" if "build_cost" in row else "upgrade"
    if type(value) is int:
        integer(value)
    if hall is not None:
        integer(hall)
    aliases = {
        "townHallRequired": "hall",
        "builderHallRequired": "hall",
        "required_townhall": "hall",
        "required_builderhall": "hall",
    }
    prerequisites = {
        aliases.get(k, k): v for k, v in row.items() if "Required" in k or k.startswith("required_")
    }
    return {
        "level": level,
        "branch": branch,
        "parent_level": parent,
        "scalar_cost": value if type(value) is int else None,
        "resources": cost(value, resource, village),
        "seconds": duration(timer),
        "hall": hall,
        "operation": operation,
        "prerequisites": prerequisites,
        "step_semantics": "source_row_level_target_vs_next_unverified",
    }


def normalized(item, source, category, village, path):
    name = item.get("name")
    if (
        not isinstance(name, str)
        or not name
        or len(name) > 256
        or any(0xD800 <= ord(c) <= 0xDFFF for c in name)
    ):
        raise InvalidCatalogue("Invalid entity name")
    identifier = integer(item.get("dataId" if source == "pinned" else "_id"), positive=True)
    rows = validate_rows(item.get("levels", item.get("upgrades", [])))
    ordinary = [row for row in rows if row.get("supercharge") is not True]
    parent = max((integer(row.get("level"), positive=True) for row in ordinary), default=None)
    steps = []
    resource = item.get("upgrade_resource", item.get("recruitmentCostResource"))
    for row in rows:
        marker = row.get("supercharge")
        if source == "pinned":
            if marker not in (None, False, True) or (
                marker is not None and type(marker) is not bool
            ):
                raise InvalidCatalogue("Pinned boolean supercharge schema expected")
            steps.append(
                step(
                    row,
                    source,
                    village,
                    "supercharge" if marker is True else "ordinary",
                    parent if marker is True else None,
                    resource,
                )
            )
        else:
            if marker is not None and not isinstance(marker, dict):
                raise InvalidCatalogue("Feed attached supercharge object expected")
            # Attached metadata does NOT hide the ordinary parent row.
            steps.append(step(row, source, village, inherited_resource=resource))
            if marker is not None:
                for special in validate_rows(marker.get("levels", [])):
                    steps.append(
                        step(
                            special,
                            source,
                            village,
                            "supercharge",
                            row["level"],
                            marker.get("upgrade_resource"),
                        )
                    )
    keys = [(s["branch"], s["parent_level"], s["level"]) for s in steps]
    if len(keys) != len(set(keys)):
        raise InvalidCatalogue("Duplicate level/branch identity")
    caps = {
        str(hall): max(
            s["level"]
            for s in steps
            if s["branch"] == "ordinary" and s["hall"] is not None and s["hall"] <= hall
        )
        for hall in sorted(
            {s["hall"] for s in steps if s["branch"] == "ordinary" and s["hall"] is not None}
        )
    }
    return {
        "id": identifier,
        "name": item.get("name"),
        "village": village,
        "category": category,
        "source": source,
        "schema_version": SCHEMA_VERSION,
        "path": path,
        "steps": steps,
        "ordinary_cap": parent,
        "explicit_hall_caps": caps,
        "counts": item.get("availablePerTownHall", item.get("availablePerBuilderHall")),
        "entity_prerequisites": {
            k: v for k, v in item.items() if "Required" in k or k.startswith("required_")
        },
        "missing_level_status": "unknown_or_non_upgradeable" if not rows else None,
    }


def add(result, entity):
    if entity["id"] in result:
        raise InvalidCatalogue("Duplicate entity ID")
    result[entity["id"]] = entity


def pinned_entities(files):
    result = {}

    def visit(value, path, village, category):
        if isinstance(value, dict):
            if type(value.get("dataId")) is int:
                add(
                    result,
                    normalized(value, "pinned", value.get("category", category), village, path),
                )
            for key, child in value.items():
                visit(
                    child,
                    path + "/" + key,
                    village,
                    "crafted_modules" if key == "modules" else category,
                )
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, path + "/" + str(index), village, category)

    for path, item in files:
        if not isinstance(item, (dict, list)):
            raise InvalidCatalogue("Invalid entity root")
        village = "builder" if path.startswith("data/builder/") else "home"
        visit(
            item,
            path,
            village,
            item.get("category", "unknown") if isinstance(item, dict) else "unknown",
        )
    return result


def feed_entities(payload):
    if not isinstance(payload, dict):
        raise InvalidCatalogue("Invalid feed root")
    result = {}
    for category, items in payload.items():
        if category not in FEED_CATEGORIES:
            continue
        if not isinstance(items, list) or len(items) > 1000:
            raise InvalidCatalogue("Invalid entity list")
        for item in items:
            if not isinstance(item, dict):
                raise InvalidCatalogue("Invalid entity")
            if item.get("village") not in (None, "home", "builderBase"):
                raise InvalidCatalogue("Unknown village classification")
            village = "builder" if item.get("village") == "builderBase" else "home"
            add(result, normalized(item, "feed", category, village, category))
    return result


def compare(left, right):
    counters = Counter()
    differences = Counter()
    examples = []
    skipped = []
    level_sets = []
    branch_counts = {"ordinary": Counter(), "supercharge": Counter()}
    for identifier in sorted(set(left) | set(right)):
        a, b = left.get(identifier), right.get(identifier)
        if a is None or b is None:
            skipped.append(
                {
                    "id": identifier,
                    "reason": "entity_missing_in_pinned" if a is None else "entity_missing_in_feed",
                }
            )
            continue
        if a["name"] != b["name"] or a["village"] != b["village"]:
            alias = ALIASES.get(identifier)
            reason = (
                alias[2]
                if alias and (a["name"], b["name"]) == alias[:2]
                else "identity_collision_unresolved"
            )
            skipped.append(
                {"id": identifier, "reason": reason, "pinned": a["name"], "feed": b["name"]}
            )
            continue
        aa = {(s["branch"], s["parent_level"], s["level"]): s for s in a["steps"]}
        bb = {(s["branch"], s["parent_level"], s["level"]): s for s in b["steps"]}
        level_sets.append(
            {
                "id": identifier,
                "pinned_cap": a["ordinary_cap"],
                "feed_cap": b["ordinary_cap"],
                "missing_in_feed": sorted(set(aa) - set(bb)),
                "missing_in_pinned": sorted(set(bb) - set(aa)),
                "pinned_hall_caps": a["explicit_hall_caps"],
                "feed_hall_caps": b["explicit_hall_caps"],
                "pinned_counts": a["counts"],
                "feed_counts": b["counts"],
                "pinned_prerequisites": a["entity_prerequisites"],
                "feed_prerequisites": b["entity_prerequisites"],
            }
        )
        for key in sorted(set(aa) & set(bb)):
            x, y = aa[key], bb[key]
            for field, (av, bv) in {
                "cost": (x["scalar_cost"], y["scalar_cost"]),
                "time": (x["seconds"], y["seconds"]),
                "hall": (x["hall"], y["hall"]),
                "resources": (x["resources"], y["resources"]),
            }.items():
                if av is None or bv is None:
                    skipped.append(
                        {
                            "id": identifier,
                            "step": key,
                            "field": field,
                            "reason": "unknown_field_or_unsupported_shape",
                        }
                    )
                    continue
                counters[field] += 1
                branch_counts[key[0]][field] += 1
                if av != bv:
                    differences[field] += 1
                    examples.append(
                        {
                            "id": identifier,
                            "step": key,
                            "field": field,
                            "pinned": av,
                            "feed": bv,
                            "semantic_status": "unresolved_not_game_defect",
                        }
                    )
            if x["operation"] != y["operation"]:
                skipped.append(
                    {
                        "id": identifier,
                        "step": key,
                        "reason": "operation_semantics_require_resolution",
                        "pinned": x["operation"],
                        "feed": y["operation"],
                    }
                )
    return {
        "comparable_fields": dict(counters),
        "disagreements": dict(differences),
        "examples": examples,
        "skipped_entities_fields": skipped,
        "level_sets_caps_counts": level_sets,
        "counter_semantics": "Raw source values; cost counter alone does not verify currency or operation equivalence.",
        "comparison_by_branch": {key: dict(value) for key, value in branch_counts.items()},
    }
