"""Publish the reviewed LEVEL/COUNT scope, not the retired price/time scope.

Offline only. The pinned source date/asset hash are explicit; this does not claim
that an immutable snapshot will remain the latest game data forever. New export
IDs and inconsistent/missing observations still prevent a false whole-village full.
"""

import argparse
import hashlib
import json
from dataclasses import replace
from pathlib import Path

from app.village.catalogue import decode, encode
from scripts.audit_level_inventory import inventory
from scripts.catalog_sources import load_snapshot
from scripts.primary_consumption import RECIPES

ASSET_HASH = "edaa611bbb095ac871fc3a692ae1a3251b5f2843"
PATCH_AT = "2026-09-08T17:02:49+00:00"
LINEAGE_PLACEHOLDER = "Обязательная lineage объединённых зданий ещё не нормализована."


def publish(candidate: Path, snapshot: Path, publisher: Path, destination: Path):
    catalogue = decode(candidate.read_bytes())
    _, feed, manifest = load_snapshot(publisher)
    rows = inventory(catalogue, snapshot, feed)
    source_manifest = json.loads((snapshot / "manifest.json").read_text())
    if len(rows) != 505 or ASSET_HASH not in source_manifest["files"]["buildings"]["url"]:
        raise ValueError("Source inventory/version differs from the reviewed snapshot")
    recipes = {d.data_id for d in catalogue.definitions if d.consumes}
    if recipes != set(RECIPES):
        raise ValueError("Incomplete consumption normalization")
    definitions = []
    for d in catalogue.definitions:
        if d.category in {"helpers", "equipment"} or d.section in {"helpers", "equipment"}:
            continue
        if d.classification != "seasonal_non_upgradeable":
            maximum = 18 if d.village == "home" else 10
            if set(dict(d.counts)) != set(range(1, maximum + 1)):
                raise ValueError("Incomplete per-hall availability")
        definitions.append(
            replace(
                d,
                hall_issues=tuple(
                    (h, issue) for h, issue in d.hall_issues if issue != LINEAGE_PLACEHOLDER
                ),
            )
        )
    # Only this exact compiler-owned draft label is superseded by this review.
    # Other unknown/global issues must not be stripped by publishing.
    issues = tuple(
        i
        for i in catalogue.issues
        if i
        != "Предварительный открытый каталог: цифры по версии источника, не подтверждённый полный scope."
    )
    if issues or any(
        d.issues or d.hall_issues for d in definitions if d.classification == "permanent"
    ):
        raise ValueError("Unresolved permanent level/count issues")
    approved = replace(
        catalogue,
        version="level-only-reviewed-20261002",
        definitions=tuple(definitions),
        issues=issues,
        coverage=tuple(
            (v, h, True) for v, top in (("home", 18), ("builder", 10)) for h in range(1, top + 1)
        ),
        effective_from=PATCH_AT,
    )
    approved.validate()
    approved = replace(
        approved, version="levels-20261002-" + hashlib.sha256(encode(approved)).hexdigest()[:24]
    )
    raw = encode(approved)
    receipt = {
        "schema": "reviewed-level-only-catalogue-v1",
        "reviewed_at": "2026-10-02",
        "scope": "home-builder-levels-without-equipment-helpers-v2",
        "catalogue_version": approved.version,
        "catalogue_sha256": hashlib.sha256(raw).hexdigest(),
        "effective_source_timestamp": PATCH_AT,
        "asset_hash": ASSET_HASH,
        "publisher_manifest": manifest,
        "inventory": rows,
        "limits": [
            "No cost/ETA approval or calculations",
            "Pinned source, not an everlasting latest-patch claim",
            "Seasonal phase uncertainty remains separate from permanent full",
            "Unknown IDs or missing/conflicting data are not full",
        ],
    }
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("catalogue.json", "catalogue.sha256", "level-review.json"):
        if (destination / name).exists():
            raise ValueError("Refusing to overwrite an installed catalogue")
    (destination / "catalogue.json").write_bytes(raw)
    (destination / "catalogue.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n")
    (destination / "level-review.json").write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    )
    return approved


def main():
    parser = argparse.ArgumentParser()
    for name in ("candidate", "primary", "publisher", "destination"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    result = publish(args.candidate, args.primary, args.publisher, args.destination)
    print(json.dumps({"version": result.version, "definitions": len(result.definitions)}))


if __name__ == "__main__":
    main()
