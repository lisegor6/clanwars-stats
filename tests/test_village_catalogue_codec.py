import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from test_village_canonical import tower

from app.village.canonical import Catalogue
from app.village.catalogue import decode, encode


def test_lossless_source_version_and_evidence():
    c = Catalogue("synthetic-v1", (tower(),), (("home", 2, False),))
    assert decode(encode(c)) == c
    assert encode(decode(encode(c))) == encode(c)


@pytest.mark.parametrize(
    "raw",
    [
        b"[]",
        b"null",
        b"{}",
        b'{"schema":"research"}',
        b'{"schema":"a","schema":"b"}',
        b'{"n":' + b"9" * 5000 + b"}",
    ],
)
def test_research_and_malformed_payload_are_not_canonical(raw):
    with pytest.raises(ValueError):
        decode(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"version": True},
        {"issues": (1,)},
        {"issues": ("\ud800",)},
        {"coverage": (("home", 2, "false"),)},
    ],
)
def test_schema_fields_are_not_truthiness_flags(change):
    c = replace(Catalogue("v", (tower(),), (("home", 2, False),)), **change)
    with pytest.raises(ValueError):
        encode(c)


def test_nested_unknown_fields_rejected():
    value = json.loads(encode(Catalogue("v", (tower(),), (("home", 2, False),))))
    value["catalogue"]["definitions"][0]["approved"] = True
    with pytest.raises(ValueError):
        decode(json.dumps(value).encode())


def test_previous_unreleased_v1_candidates_remain_readable_without_phase_inference():
    c = Catalogue("synthetic-v1", (tower(),), ())
    value = json.loads(encode(c))
    value["schema"] = "canonical-village-v1"
    for definition in value["catalogue"]["definitions"]:
        definition.pop("phase_hall")
        definition.pop("hall_issues")
        definition.pop("mechanic")
        definition.pop("consumes")
    assert decode(json.dumps(value).encode()) == c
    value["catalogue"]["definitions"][0]["phase_hall"] = None
    with pytest.raises(ValueError, match="v2"):
        decode(json.dumps(value).encode())


def test_v2_catalogues_remain_lossless_without_invented_review_metadata():
    c = Catalogue("synthetic-v2", (tower(),), ())
    value = json.loads(encode(c))
    value["schema"] = "canonical-village-v2"
    value["catalogue"]["definitions"][0].pop("hall_issues")
    value["catalogue"]["definitions"][0].pop("mechanic")
    value["catalogue"]["definitions"][0].pop("consumes")
    assert decode(json.dumps(value).encode()) == c
    value["catalogue"]["definitions"][0]["hall_issues"] = []
    with pytest.raises(ValueError, match="v3"):
        decode(json.dumps(value).encode())


@pytest.mark.parametrize("minimum", [True, 0, 31, "2"])
def test_hall_review_gate_is_a_bounded_literal_integer(minimum):
    with pytest.raises(ValueError):
        encode(Catalogue("v", (tower(hall_issues=((minimum, "review"),)),), ()))


def test_hall_review_metadata_roundtrips_without_rewriting_old_issue_text():
    c = Catalogue("v", (tower(issues=("always",), hall_issues=((2, "later"),)),), ())
    assert decode(encode(c)) == c
    assert c.definitions[0].issues_at(1) == ("always",)
    assert c.definitions[0].issues_at(2) == ("always", "later")


@pytest.mark.parametrize("phase", [True, 0, "2", 31, 2])
def test_phase_cannot_relabel_an_ordinary_definition(phase):
    with pytest.raises(ValueError, match="phase"):
        Catalogue("v", (tower(phase_hall=phase),), ()).validate()


@pytest.mark.parametrize("value", [True, "not a date", "2026-10-01", "2026-10-01T00:00:00+03:00"])
def test_effective_patch_must_be_an_explicit_utc_boundary(value):
    with pytest.raises(ValueError):
        encode(Catalogue("v", (tower(),), (), effective_from=value))


def test_patch_cutoff_is_lossless_and_does_not_approve_older_snapshots():
    c = Catalogue("v", (tower(),), (), effective_from="2026-10-01T00:00:00Z")
    assert decode(encode(c)) == c
    assert not c.applies(None)
    assert not c.applies(datetime(2026, 10, 1, tzinfo=UTC).replace(tzinfo=None))
    assert not c.applies(datetime(2026, 9, 30, tzinfo=UTC))
    assert c.applies(datetime(2026, 10, 1, tzinfo=UTC))


def test_runtime_packaged_approval_requires_patch_date_and_checksum(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path

    import app.village.catalogue as module

    monkeypatch.setattr(module, "__file__", str(tmp_path / "catalogue.py"))
    assert module.load_packaged() is None
    target = Path(tmp_path / "data" / "catalogue.json")
    target.parent.mkdir()
    c = Catalogue("synthetic-runtime", (tower(),), (("home", 2, True),))

    def write(value):
        raw = encode(value)
        target.write_bytes(raw)
        target.with_suffix(".sha256").write_text(hashlib.sha256(raw).hexdigest())

    write(c)
    with pytest.raises(ValueError, match="game-patch"):
        module.load_packaged()
    c = replace(c, effective_from="2026-10-01T00:00:00Z")
    write(c)
    assert module.load_packaged() == c
    target.with_suffix(".sha256").write_text("f" * 64)
    with pytest.raises(ValueError, match="checksum"):
        module.load_packaged()
    target.with_suffix(".sha256").write_text("bad")
    with pytest.raises(ValueError, match="checksum"):
        module.load_packaged()
