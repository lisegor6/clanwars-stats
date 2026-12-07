"""Independent regressions from the follow-up audit, expectations unchanged."""

import json

import pytest

from app.village.calculations import Milestone, ObjectProgress, progress
from scripts import catalog_sources
from scripts.catalog_adapters import cost


def test_builder_alternative_currency_namespace():
    assert cost(100, "Gold or Elixir", "builder") == {
        "mode": "alternative",
        "amounts": {"builder_gold": 100, "builder_elixir": 100},
    }


def test_snapshot_identity_includes_pinned_files(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog_sources, "SNAPSHOT_ROOT", tmp_path)
    raw_a, raw_b = b'{"a":1}', b'{"b":2}'
    first = catalog_sources.save_snapshot(
        [("data/home/a.json", raw_a, json.loads(raw_a))], b"{}", {}, "2026-10-01"
    )
    second = catalog_sources.save_snapshot(
        [("data/home/b.json", raw_b, json.loads(raw_b))], b"{}", {}, "2026-10-01"
    )
    assert first != second
    files, _, _ = catalog_sources.load_snapshot(second)
    assert [path for path, _, _ in files] == ["data/home/b.json"]


@pytest.mark.parametrize("flag", ["false", "unknown", 1, [], {}])
def test_verification_gate_rejects_non_boolean(flag):
    obj = ObjectProgress("hero", "heroes", (Milestone("s", ()),), frozenset({"s"}))
    with pytest.raises(ValueError):
        progress((obj,), scope_complete=True, catalogue_verified=flag)


def test_state_known_rejects_non_boolean():
    obj = ObjectProgress(
        "hero", "heroes", (Milestone("s", ()),), frozenset({"s"}), state_known="unknown"
    )
    with pytest.raises(ValueError):
        progress((obj,), scope_complete=True, catalogue_verified=True)
