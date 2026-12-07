"""Immutable packaged canonical data. Never downloads or accepts user JSON.

The release artifact records all field decisions. Its approval is coverage, not
the truthiness of a payload flag; research rows cannot be loaded as definitions.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from app.village.canonical import Catalogue, Consumption, Definition, Requirement, Transition


def encode(catalogue: Catalogue) -> bytes:
    catalogue.validate()
    data = {"schema": "canonical-village-v5", "catalogue": asdict(catalogue)}
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def decode(raw: bytes) -> Catalogue:
    if len(raw) > 4_000_000:
        raise ValueError("Oversized canonical catalogue")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate canonical field")
            result[key] = value
        return result

    def integer(literal):
        if len(literal.removeprefix("-")) > 19:
            raise ValueError("Oversized catalogue integer")
        return int(literal)

    try:
        data = json.loads(raw, object_pairs_hook=pairs, parse_int=integer)
        if set(data) != {"schema", "catalogue"} or data["schema"] not in {
            "canonical-village-v1",
            "canonical-village-v2",
            "canonical-village-v3",
            "canonical-village-v4",
            "canonical-village-v5",
        }:
            raise ValueError("Not a canonical catalogue")
        c = data["catalogue"]
        if set(c) != {"version", "definitions", "coverage", "issues", "effective_from"}:
            raise ValueError("Unknown catalogue fields")
        definitions = []
        for item in c["definitions"]:
            value = dict(item)
            if data["schema"] == "canonical-village-v1":
                if "phase_hall" in value:
                    raise ValueError("Phase metadata requires v2 schema")
                value["phase_hall"] = None
                item["phase_hall"] = None
            if data["schema"] in {"canonical-village-v1", "canonical-village-v2"}:
                if "hall_issues" in value:
                    raise ValueError("Hall-scoped review metadata requires v3 schema")
                value["hall_issues"] = []
                item["hall_issues"] = []
            if data["schema"] not in {"canonical-village-v4", "canonical-village-v5"}:
                if "mechanic" in value:
                    raise ValueError("Reviewed mechanics require v4 schema")
                value["mechanic"] = None
                item["mechanic"] = None
            if data["schema"] != "canonical-village-v5":
                if "consumes" in value:
                    raise ValueError("Consumption recipes require v5 schema")
                value["consumes"] = []
                item["consumes"] = []
            value["consumes"] = tuple(
                Consumption(row["target"], Requirement(**row["requirement"]), row["gear_up"])
                for row in value["consumes"]
            )
            value["hall_issues"] = tuple(tuple(x) for x in value["hall_issues"])
            value["counts"] = tuple(tuple(x) for x in value["counts"])
            value["provenance"] = tuple(value["provenance"])
            value["issues"] = tuple(value["issues"])
            transitions = []

            def transition(row):
                t = dict(row)
                t["resources"] = (
                    None if t["resources"] is None else tuple(tuple(x) for x in t["resources"])
                )
                t["alternatives"] = tuple(tuple(x) for x in t["alternatives"])
                t["requirements"] = tuple(Requirement(**r) for r in t["requirements"])
                t["locks"] = tuple(t["locks"])
                return Transition(**t)

            for row in value["transitions"]:
                transitions.append(transition(row))
            value["transitions"] = tuple(transitions)
            value["instances"] = tuple(transition(row) for row in value["instances"])
            definitions.append(Definition(**value))
        result = Catalogue(
            c["version"],
            tuple(definitions),
            tuple(tuple(x) for x in c["coverage"]),
            tuple(c["issues"]),
            c["effective_from"],
        )
        result.validate()
        # Reject strings with invalid Unicode, floats and noncanonical field types
        # even in unused metadata. Canonical roundtrip must be lossless.
        data["schema"] = "canonical-village-v5"
        if json.loads(encode(result)) != data:
            raise ValueError("Noncanonical catalogue payload")
        return result
    except (TypeError, KeyError, UnicodeError, RecursionError, json.JSONDecodeError) as error:
        raise ValueError("Invalid canonical catalogue") from error


def load_packaged() -> Catalogue | None:
    path = Path(__file__).with_name("data") / "catalogue.json"
    if not path.exists():
        return None
    expected = path.with_suffix(".sha256").read_text(encoding="ascii").strip()
    if len(expected) != 64:
        raise ValueError("Invalid catalogue checksum")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Catalogue checksum mismatch")
    result = decode(raw)
    if any(accepted for _, _, accepted in result.coverage) and result.effective_from is None:
        raise ValueError("Approved runtime catalogue needs an effective game-patch timestamp")
    return result
