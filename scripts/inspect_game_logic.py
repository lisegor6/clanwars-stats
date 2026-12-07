"""Inspect checksum-pinned raw numeric columns without guessing CSV inheritance."""

import argparse
import hashlib
import json
from pathlib import Path

from scripts.snapshot_game_logic import FILES, table


def groups(snapshot: Path, name: str):
    if name not in FILES:
        raise ValueError("Unknown source table")
    manifest = json.loads((snapshot / "manifest.json").read_text())
    raw = (snapshot / f"{name}.csv").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["files"][name]["csv_sha256"]:
        raise ValueError("Research checksum mismatch")
    parsed = table(raw)
    headers = parsed["columns"]
    if "Name" not in headers or len(set(headers)) != len(headers):
        raise ValueError("Ambiguous research table; never silently merge columns")
    result = []
    current = None
    for cells in parsed["rows"]:
        row = dict(zip(headers, cells, strict=True))
        if row["Name"]:
            current = {"name": row["Name"], "id": row.get("GlobalID"), "rows": []}
            result.append(current)
        if current is None:
            raise ValueError("Row without an initial entity identity")
        current["rows"].append(row)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("table", choices=FILES)
    parser.add_argument("--id")
    parser.add_argument("--name")
    parser.add_argument(
        "--columns",
        nargs="+",
        default=[
            "Name",
            "GlobalID",
            "BuildingLevel",
            "BuildCost",
            "BuildResource",
            "BuildTimeD",
            "BuildTimeH",
            "TownHallLevel",
            "VillageType",
        ],
    )
    args = parser.parse_args()
    selected = groups(args.snapshot, args.table)
    if args.id or args.name:
        selected = [
            item
            for item in selected
            if (args.id and item["id"] == args.id)
            or (args.name and args.name.lower() in item["name"].lower())
        ]
    print(
        json.dumps(
            [
                {
                    **item,
                    "rows": [
                        {name: row[name] for name in args.columns if name in row}
                        for row in item["rows"]
                    ],
                }
                for item in selected
            ],
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
