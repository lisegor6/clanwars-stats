"""Bounded offline stress probe using synthetic states, never a personal export."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from app.village.canonical import project
from app.village.catalogue import decode


def probe(catalogue):
    result = []
    for village, hall in (("home", 18), ("builder", 10)):
        records = tuple(
            {
                "section": d.section,
                "data_id": d.data_id,
                "count": count,
                "level": 0,
                "timer": None,
                "details_json": "{}",
            }
            for d in catalogue.definitions
            if d.village == village
            and d.branch in {"level", "module"}
            and (count := dict(d.counts).get(hall, 0)) > 0
        )
        start = perf_counter()
        p = project(
            catalogue,
            village,
            hall,
            records,
            frozenset(r["section"] for r in records),
            observation_consistent=True,
            level_progress=True,
        )
        result.append(
            {
                "village": village,
                "hall": hall,
                "work_steps": len(p.work),
                "objects": len(p.objects),
                "projection_seconds": perf_counter() - start,
                "quality_issues": len(p.issues),
                "exact_percent": p.progress.exact_percent is not None,
            }
        )
    return {
        "synthetic_states_only": True,
        "catalogue": catalogue.version,
        "villages": result,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("catalogue", type=Path)
    args = parser.parse_args()
    raw = args.catalogue.read_bytes()
    expected = args.catalogue.with_suffix(".sha256").read_text().strip()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Catalogue checksum mismatch")
    print(json.dumps(probe(decode(raw)), indent=2))


if __name__ == "__main__":
    main()
