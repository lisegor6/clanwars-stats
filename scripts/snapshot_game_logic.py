"""Bounded research-only snapshot of public Supercell numeric CSV logic.

No images, account API, tokens or game-client modifications. A SHA identifies
bytes, not verified game authenticity/currentness. Runtime never calls this.
The signed container is read only; its signature is preserved, not forged.
Format reference: jeanbmar/sc-compression 28cf462a59daa8a0d5624cb80b900311d2f918c8
(MIT), lib/sc-compression.mjs. Implementation uses Python's standard LZMA reader.
"""

import argparse
import csv
import hashlib
import io
import json
import lzma
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx

LIMIT = 8 * 1024 * 1024
FILES = (
    "buildings",
    "characters",
    "spells",
    "heroes",
    "pets",
    "traps",
    "guardians",
    "villager_apprentices",
    "townhall_levels",
    "weapons",
    "upgrade_tasks",
    "upgrade_data",
    "seasonal_defense",
    "seasonal_defense_modules",
    "globals",
    "village_objects",
    "resources",
    "mini_levels",
    "seasonal_defense_archetypes",
    "pass_tasks",
)


def decompress(raw: bytes) -> bytes:
    if len(raw) > LIMIT:
        raise ValueError("Oversized source")
    compressed = raw[68:] if raw.startswith(b"Sig:") else raw
    if len(compressed) < 9 or compressed[:3] != b"\x5d\x00\x00":
        raise ValueError("Unknown public source compression")
    size = int.from_bytes(compressed[5:9], "little")
    unknown_size = size == 0xFFFFFFFF
    if not unknown_size and not 0 < size <= LIMIT:
        raise ValueError("Invalid declared source length")
    # Supercell's ALONE header stores a 32-bit length where ALONE expects 64.
    padded = compressed[:9] + (b"\xff" if unknown_size else b"\x00") * 4 + compressed[9:]
    reader = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 * 1024 * 1024)
    result = reader.decompress(padded, max_length=LIMIT + 1)
    if (
        len(result) > LIMIT
        or (not unknown_size and len(result) != size)
        or not reader.eof
        or reader.unused_data
    ):
        raise ValueError("Incomplete/oversized/trailing source")
    return result


def table(raw: bytes) -> dict:
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    if len(rows) < 2 or len(rows) > 20000 or len(rows[0]) > 1000:
        raise ValueError("Invalid source table bounds")
    headers, types, *values = rows
    if len(types) != len(headers):
        raise ValueError("Invalid source schema")
    # Preserve blank cells/rows: they carry inheritance and stable numeric IDs.
    if any(len(row) != len(headers) for row in values):
        raise ValueError("Ragged source rows")
    return {
        "columns": headers,
        "types": types,
        "rows": values,
        "duplicate_columns": sorted({name for name in headers if headers.count(name) > 1}),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("asset_hash")
    parser.add_argument("output", type=Path)
    parser.add_argument("--tables", nargs="+", choices=FILES, default=FILES)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{40}", args.asset_hash) or args.output.exists():
        raise ValueError("Expected published asset hash and a new research directory")
    args.output.mkdir(parents=True)
    manifest = {
        "public_asset_hash": args.asset_hash,
        "received_at": datetime.now(UTC).isoformat(),
        "signature_verified": False,
        "game_version_verified": False,
        "current_game_patch_verified": False,
        "files": {},
    }
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        for name in dict.fromkeys(args.tables):
            url = f"https://game-assets.clashofclans.com/{args.asset_hash}/logic/{name}.csv"
            with client.stream("GET", url) as response:
                response.raise_for_status()
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > LIMIT:
                        raise ValueError("Oversized HTTP source")
                    chunks.append(chunk)
                packed = b"".join(chunks)
                plain = decompress(packed)
                parsed = table(plain)
                (args.output / f"{name}.packed").write_bytes(packed)
                (args.output / f"{name}.csv").write_bytes(plain)
                manifest["files"][name] = {
                    "url": url,
                    "sha256": hashlib.sha256(packed).hexdigest(),
                    "csv_sha256": hashlib.sha256(plain).hexdigest(),
                    "last_modified": response.headers.get("last-modified"),
                    "columns": len(parsed["columns"]),
                    "duplicate_columns": parsed["duplicate_columns"],
                    "rows": len(parsed["rows"]),
                }
                (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
                print(f"{name}: {len(parsed['rows'])} rows / {len(parsed['columns'])} columns")


if __name__ == "__main__":
    main()
