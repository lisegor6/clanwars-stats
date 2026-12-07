"""Same-export proofs of consumed predecessors; never write synthetic game facts.

A completed merger (or a paid, started merger) proves its ingredient levels.
Derived rows are calculation-only and distinguished from physical buildings.
Caller-supplied internal markers are removed before deriving this evidence.
"""

import json
from collections import Counter

from app.village.canonical import Catalogue


def consumed_predecessors(
    catalogue: Catalogue,
    village: str,
    hall: int,
    records: tuple[dict, ...],
    sections: frozenset[str],
    consistent: bool,
) -> tuple[tuple[dict, ...], tuple[str, ...], dict[str, int]]:
    clean = tuple({k: v for k, v in r.items() if k != "_lineage_consumed"} for r in records)
    if not consistent:
        return clean, (), {}
    pool = {d.key: d for d in catalogue.definitions}
    derived: list[dict] = []
    issues: list[str] = []
    counts: Counter[str] = Counter()
    for d in catalogue.definitions:
        if d.village != village or not d.consumes or d.section not in sections:
            continue
        for rule in d.consumes:
            n = 0
            observed_copies = 0
            for r in clean:
                if r["section"] != d.section or r["data_id"] != d.data_id:
                    continue
                level = r["level"]
                observed_copies += r["count"]
                valid_levels = {t.target for t in d.transitions if t.hall <= hall}
                if level is None or level not in valid_levels | {0}:
                    issues.append(
                        f"{d.name}: недостоверный уровень не доказывает поглощение зданий."
                    )
                    continue
                next_target = next(
                    (t.target for t in d.transitions if level is not None and t.target > level),
                    None,
                )
                if level is not None and (
                    level >= rule.target or (r["timer"] is not None and next_target == rule.target)
                ):
                    n += r["count"]
            if observed_copies > dict(d.counts).get(hall, 0):
                issues.append(f"{d.name}: число слияний превышает доступное количество.")
            parent = pool[rule.requirement.definition]
            n *= rule.requirement.copies
            if not n:
                continue
            maximum = dict(parent.counts).get(hall)
            physical = sum(
                r["count"]
                for r in clean
                if r["section"] == parent.section and r["data_id"] == parent.data_id
            )
            if (
                parent.section not in sections
                or maximum is None
                or physical + counts[parent.key] + n > maximum
            ):
                issues.append(
                    f"{d.name}: количество поглощённых и сохранившихся зданий противоречит каталогу."
                )
                continue
            counts[parent.key] += n
            derived.append(
                {
                    "section": parent.section,
                    "data_id": parent.data_id,
                    "level": rule.requirement.target,
                    "count": n,
                    "timer": None,
                    "details_json": json.dumps({"gear_up": int(rule.gear_up)}),
                    "_lineage_consumed": d.key,
                }
            )
    # A contradiction in one recipe must not lend its partial ingredients to
    # another operation or make a whole-history/full claim.
    if issues:
        return clean, tuple(issues), {}
    return clean + tuple(derived), (), dict(counts)
