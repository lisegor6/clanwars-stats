"""Bind explicit Supercell consumption recipes, never infer mergers from names."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from app.village.canonical import Catalogue, Consumption, Requirement
from app.village.catalogue import encode
from scripts.inspect_game_logic import groups
from scripts.primary_buildings import natural_cell

# Numeric export IDs are independently bound by the pinned publisher catalogue.
# Exact recipes additionally corroborate the official TH16/TH17/TH18 releases.
RECIPES = {
    1000001: (17, ((1000031, 7, 1, False),)),
    1000084: (1, ((1000009, 21, 2, False),)),
    1000085: (1, ((1000008, 21, 2, False),)),
    1000079: (1, ((1000009, 21, 1, True), (1000008, 21, 1, True))),
    1000102: (1, ((1000011, 17, 2, False),)),
}
RELEASES = (
    "https://supercell.com/en/games/clashofclans/blog/release-notes/full-patch-notes-th16/",
    "https://supercell.com/en/games/clashofclans/blog/news/get-geared-up-for-the-latest-update--3/",
    "https://supercell.com/en/games/clashofclans/blog/release-notes/town-hall-18-crash-lands-update/",
)


def apply_primary_consumption(catalogue: Catalogue, snapshot: Path):
    entities = groups(snapshot, "buildings")
    by_id, by_name = {}, {}
    for entity in entities:
        identifier = natural_cell(entity["id"])
        if identifier is None:
            continue
        if identifier in by_id or entity["name"] in by_name:
            raise ValueError("Ambiguous consumption source identity")
        by_id[identifier] = entity
        by_name[entity["name"]] = identifier
    ordinary = {d.data_id: d for d in catalogue.definitions if d.branch == "level"}
    source = json.loads((snapshot / "manifest.json").read_text())["files"]["buildings"]
    provenance = source["url"] + "#sha256=" + source["csv_sha256"]
    revised, definitions = [], []
    for d in catalogue.definitions:
        if d.branch != "level":
            definitions.append(d)
            continue
        recipes = []
        for row in by_id.get(d.data_id, {}).get("rows", []):
            raw = row.get("MergeRequirement", "")
            if not raw:
                continue
            target = natural_cell(row.get("BuildingLevel"))
            ingredients = {}
            for token in raw.split(";"):
                parts = token.split(":")
                if len(parts) != 3 or parts[0] not in by_name or parts[2] not in {"0", "1"}:
                    raise ValueError("Unrecognized primary consumption recipe")
                identifier = by_name[parts[0]]
                level = natural_cell(parts[1])
                if level is None or level < 1:
                    raise ValueError("Invalid consumed ingredient level")
                key = (identifier, level, parts[2] == "1")
                ingredients[key] = ingredients.get(key, 0) + 1
            observed = tuple(
                (i, level, count, gear) for (i, level, gear), count in ingredients.items()
            )
            expected = RECIPES.get(d.data_id)
            if expected is None or target != expected[0] or set(observed) != set(expected[1]):
                raise ValueError("Primary consumption contract changed")
            if any(i not in ordinary for i, _, _, _ in observed):
                raise ValueError("Missing consumed ingredient model")
            recipes.extend(
                Consumption(target, Requirement(ordinary[i].key, level, count), gear)
                for i, level, count, gear in observed
            )
        if d.data_id in RECIPES and not recipes:
            raise ValueError("Required primary consumption recipe missing")
        if recipes:
            revised.append(d.key)
            d = replace(
                d, consumes=tuple(recipes), provenance=d.provenance + (provenance,) + RELEASES
            )
        definitions.append(d)
    draft = replace(catalogue, definitions=tuple(definitions), version="primary-consumption-draft")
    draft.validate()
    return replace(
        draft, version="candidate-" + hashlib.sha256(encode(draft)).hexdigest()[:24]
    ), tuple(revised)
