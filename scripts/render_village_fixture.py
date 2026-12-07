"""Offline visual verification: synthetic state, no database or player data."""

import argparse
import json
from pathlib import Path

from app.village.canonical import Catalogue, Definition, Transition, project
from app.village.facade import VillageView
from app.village.presentation import render_card
from app.village.security import OwnedAccount


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--seasonal", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Refusing to overwrite a visual artifact")
    definitions = tuple(
        Definition(
            key,
            identifier,
            "home",
            section,
            category,
            label,
            "level",
            ((13, copies),),
            tuple(
                Transition(n, 13, ((currency, 1000000),), 86400, queue)
                for n in range(1, maximum + 1)
            ),
            ("synthetic-visual-fixture",),
        )
        for key, identifier, section, category, label, copies, maximum, currency, queue in (
            (
                "tower",
                1000008,
                "buildings",
                "defenses",
                "Synthetic tower",
                3,
                4,
                "gold",
                "builders",
            ),
            (
                "hero",
                28000000,
                "heroes",
                "heroes",
                "Synthetic hero",
                1,
                5,
                "dark_elixir",
                "builders",
            ),
            ("unit", 4000000, "units", "troop", "Synthetic unit", 1, 3, "elixir", "lab"),
        )
    )
    levels = (2, 4, 2)
    if args.seasonal:
        definitions += (
            Definition(
                "seasonal",
                1000097,
                "home",
                "buildings",
                "crafted",
                "Synthetic crafted module",
                "level",
                ((13, 1),),
                (
                    Transition(1, 13, (), 0, None),
                    Transition(2, 13, (("gold", 123456),), 3600, "builders"),
                ),
                ("synthetic-visual-fixture",),
                classification="seasonal_upgradeable",
            ),
        )
        levels += (1,)
    c = Catalogue("synthetic-visual-v2", definitions, (("home", 13, False),))
    records = tuple(
        {
            "section": d.section,
            "data_id": d.data_id,
            "count": 1,
            "level": level,
            "timer": 1800 if d.key == "seasonal" else None,
            "details_json": "{}",
        }
        for d, level in zip(definitions, levels, strict=True)
    )
    p = project(
        c,
        "home",
        13,
        records,
        frozenset(r["section"] for r in records),
        observation_consistent=True,
    )
    view = VillageView(
        OwnedAccount(1, 1, "#P0LYQ2", "a" * 32),
        "home",
        13,
        (),
        (),
        p.issues,
        json.dumps(
            {
                "progress_controls": {
                    "version": 1,
                    "home_builders": 6,
                    "builder_builders": 3,
                    "timezone": "Europe/Minsk",
                }
            }
        ),
        catalogue_version=c.version,
        projection=p,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(render_card(view))
    print("Synthetic offline card rendered; not a production catalogue.")


if __name__ == "__main__":
    main()
