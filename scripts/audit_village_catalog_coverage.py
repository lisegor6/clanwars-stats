"""Read-only nested-ID/cost comparison of public candidates, not runtime approval.

Contains public game IDs only: no player tag, export, level or verification token.
Results describe candidate coverage, never an exact village progress percentage.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from scripts.catalog_adapters import REQUIRED_SCOPE, compare, feed_entities, pinned_entities
from scripts.catalog_sources import COMMIT, STATIC_URL, download, load_snapshot, save_snapshot

__all__ = ["COMMIT", "SCOPE", "STATIC_URL", "Path", "audit", "evaluate", "httpx"]

# Public identifiers observed in the provided export, without private account data.
SCOPE = {
    "helpers": [93000000, 93000001, 93000002, 93000003],
    "buildings": [
        1000001,
        1000008,
        1000013,
        1000009,
        1000097,
        1000000,
        1000002,
        1000003,
        1000004,
        1000005,
        1000006,
        1000007,
        1000010,
        1000011,
        1000012,
        1000014,
        1000015,
        1000019,
        1000020,
        1000021,
        1000023,
        1000024,
        1000026,
        1000027,
        1000028,
        1000029,
        1000031,
        1000032,
        1000059,
        1000064,
        1000067,
        1000070,
        1000071,
        1000093,
    ],
    "crafted_types": [103000011, 103000012, 103000013],
    "crafted_modules": list(range(102000033, 102000042)),
    "traps": [12000000, 12000001, 12000002, 12000005, 12000006, 12000008, 12000016],
    "troops": [
        4000000,
        4000001,
        4000002,
        4000003,
        4000004,
        4000005,
        4000006,
        4000007,
        4000008,
        4000009,
        4000010,
        4000011,
        4000012,
        4000013,
        4000015,
        4000017,
        4000022,
        4000023,
        4000024,
        4000053,
        4000058,
        4000059,
        4000065,
        4000082,
        4000097,
    ],
    "siege": [4000051, 4000052, 4000062, 4000075, 4000087],
    "heroes": [28000000, 28000001, 28000002, 28000004, 28000006],
    "spells": [
        26000000,
        26000001,
        26000002,
        26000003,
        26000005,
        26000009,
        26000010,
        26000011,
        26000016,
        26000017,
        26000028,
        26000035,
        26000053,
        26000070,
    ],
    "buildings2": list(range(1000033, 1000059)) + [1000063, 1000065, 1000078, 1000080, 1000082],
    "traps2": [12000010, 12000011, 12000013, 12000014],
    "troops2": [
        4000031,
        4000032,
        4000033,
        4000034,
        4000035,
        4000036,
        4000037,
        4000038,
        4000041,
        4000042,
        4000070,
    ],
    "heroes2": [28000003, 28000005],
}


def evaluate(files, payload, provenance):
    candidate = pinned_entities([(path, item) for path, _, item in files])
    static = feed_entities(payload)
    result = compare(candidate, static)
    coverage = {}
    for category, identifiers in {**SCOPE, "pets": []}.items():
        coverage[category] = {
            "observed_ids": len(identifiers),
            "observed_status": "known_empty_in_supplied_example"
            if category == "pets"
            else "observed_ids_only",
            "missing_in_pinned_nested": [i for i in identifiers if i not in candidate],
            "missing_in_both": [i for i in identifiers if i not in candidate and i not in static],
        }
    categories = {}
    for source, entities in (("pinned", candidate), ("feed", static)):
        for entity in entities.values():
            key = entity["village"] + ":" + str(entity["category"])
            categories.setdefault(key, {"pinned": 0, "feed": 0})[source] += 1
    return {
        **result,
        **provenance,
        "schema_version": "catalogue-research-v2",
        "files_checked": len(files),
        "excluded_from_this_audit": ["equipment"],
        "scope": "Observed-ID coverage plus required-category inventory; NOT proof of catalogue completeness",
        "coverage": coverage,
        "required_categories": REQUIRED_SCOPE,
        "source_category_inventory": categories,
        "normalization_gaps": {
            "category_mapping": "Source categories preserved; full canonical category mapping remains unresolved",
            "unlock_counts": "Pinned explicit counts retained; feed hall unlock increments not yet canonicalized",
            "seasonal_helpers": "Official Prospector mechanics resolved separately; numeric identity unresolved",
            "source_patch": "Git/Last-Modified dates do not establish effective game patch",
        },
        "production_approved": False,
        "note": "Disagreements identify raw source differences, not verified defects or a canonical dataset.",
    }


async def audit(*, snapshot=None, refresh=False):
    if snapshot is not None:
        files, payload, manifest = load_snapshot(snapshot)
        return evaluate(
            files,
            payload,
            {
                "obtained_at": manifest["obtained_at"],
                "pinned_commit": manifest["commit"],
                "feed": manifest["feed_url"],
                "feed_sha256": manifest["files"]["feed.json"]["sha256"],
                "mode": "offline",
                "snapshot": str(snapshot),
            },
        )
    inventory = json.loads(
        Path("outputs/village-catalog-candidate-inventory-20261001.json").read_text()
    )
    files, raw, payload, headers = await download(inventory)
    obtained_at = datetime.now(UTC).isoformat()
    provenance = {
        "obtained_at": obtained_at,
        "pinned_commit": COMMIT,
        "feed": STATIC_URL,
        "feed_sha256": hashlib.sha256(raw).hexdigest(),
        "mode": "read_only_refresh",
    }
    if refresh:
        provenance["snapshot"] = str(save_snapshot(files, raw, headers, obtained_at))
    return evaluate(files, payload, provenance)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", metavar="SNAPSHOT")
    mode.add_argument(
        "--refresh",
        action="store_true",
        help="Explicit public network refresh; save immutable evidence",
    )
    parser.add_argument("--output", help="New evidence JSON directly under outputs; no overwrite")
    args = parser.parse_args()
    result = asyncio.run(audit(snapshot=args.offline, refresh=args.refresh))
    encoded = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        output = Path(args.output)
        if output.resolve().parent != Path("outputs").resolve():
            raise ValueError("Evidence output must be directly under outputs")
        with output.open("x") as stream:
            stream.write(encoded)
        print(
            json.dumps(
                {
                    key: result.get(key)
                    for key in (
                        "snapshot",
                        "files_checked",
                        "comparable_fields",
                        "disagreements",
                        "production_approved",
                    )
                }
            )
        )
    else:
        print(encoded)
