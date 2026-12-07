"""Read-only audit of a pinned public candidate. Not a runtime game catalogue.

No player data, keys, assets, package installation or production DB access.
Output is provenance/inventory evidence, not an assertion of complete game coverage.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import PurePosixPath

import httpx

REPOSITORY = "chiefpansancolt/clash-of-clans-data"
COMMIT = "c6967314d7281bb87c362993e2635e58cd77b351"


async def audit() -> dict:
    slots = asyncio.Semaphore(4)
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        tree = await client.get(
            f"https://api.github.com/repos/{REPOSITORY}/git/trees/{COMMIT}?recursive=1"
        )
        tree.raise_for_status()
        payload = tree.json()
        if payload.get("truncated") or len(tree.content) > 5_000_000:
            raise ValueError("Incomplete or oversized candidate inventory")
        paths = [
            r["path"]
            for r in payload["tree"]
            if r["type"] == "blob"
            and r["path"].startswith(("data/home/", "data/builder/"))
            and r["path"].endswith(".json")
        ]
        if not 1 <= len(paths) <= 1000:
            raise ValueError("Unexpected candidate size")
        for path in paths:
            if ".." in PurePosixPath(path).parts or not path.isascii():
                raise ValueError("Unsafe candidate path")

        async def inspect(path: str) -> dict:
            async with slots:
                response = await client.get(
                    f"https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{path}"
                )
                response.raise_for_status()
                if len(response.content) > 2_000_000:
                    raise ValueError("Oversized candidate file")
                item = response.json()
                if not isinstance(item, dict):
                    return {
                        "path": path,
                        "shape": "non-object",
                        "sha256": hashlib.sha256(response.content).hexdigest(),
                    }
                return {
                    "path": path,
                    "sha256": hashlib.sha256(response.content).hexdigest(),
                    "dataId": item.get("dataId"),
                    "id": item.get("id"),
                    "base": item.get("base"),
                    "category": item.get("category"),
                    "level_count": len(item.get("levels", [])),
                    "fields": sorted(item),
                }

        inventory = await asyncio.gather(*(inspect(path) for path in sorted(paths)))
    return {
        "repository": REPOSITORY,
        "commit": COMMIT,
        "obtained_at": datetime.now(UTC).isoformat(),
        "file_count": len(inventory),
        "accepted_production_catalog": False,
        "pending": [
            "official current patch comparison",
            "complete permanent scope",
            "prerequisite/cost/time validation",
            "underlying game-data usage terms",
            "export ID/variant mappings",
        ],
        "inventory": inventory,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(audit()), ensure_ascii=False, sort_keys=True, indent=2))
