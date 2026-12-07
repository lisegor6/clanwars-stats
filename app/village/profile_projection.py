"""Approved compound-name mapping for fields actually supplied by player API.

No guessed numeric IDs, global maxLevel caps, buildings or absent-list clears.
API has no upgrade timers: pending first steps keep unknown payment/occupation.
"""

import json
from collections import defaultdict
from dataclasses import dataclass

from app.village.canonical import Catalogue

COLLECTIONS = {
    "units": "troops",
    "siege_machines": "troops",
    "pets": "troops",
    "heroes": "heroes",
    "spells": "spells",
    "units2": "troops",
    "heroes2": "heroes",
}


@dataclass(frozen=True)
class ProfileSection:
    section: str
    records: tuple[dict, ...]


def profile_sections(
    catalogue: Catalogue, village: str, profile: dict
) -> tuple[ProfileSection, ...]:
    """Exact publisher names only; ambiguous mappings remain unresolved.

    Absence in an API list is NOT used to prove unowned/unbuilt entities. Retain
    exports for those records in the facade; a collection absent from the response
    never replaces a section. Super-troop variants require their own classification.
    """
    names: dict[tuple[str, str], list] = defaultdict(list)
    target = "home" if village == "home" else "builderBase"
    for d in catalogue.definitions:
        if d.village == village and d.branch == "level" and d.section in COLLECTIONS:
            names[(COLLECTIONS[d.section], d.name)].append(d)
    result: dict[str, list[dict]] = defaultdict(list)
    for collection in ("troops", "heroes", "spells"):
        for item in profile.get(collection, []):
            if item["village"] != target:
                continue
            candidates = names.get((collection, item["name"]), [])
            if len(candidates) != 1:
                continue
            d = candidates[0]
            result[d.section].append(
                {
                    "section": d.section,
                    "data_id": d.data_id,
                    "level": item["level"],
                    "count": 1,
                    "timer": None,
                    "details_json": json.dumps({"active_status_unknown": True}),
                }
            )
    return tuple(ProfileSection(section, tuple(rows)) for section, rows in sorted(result.items()))
