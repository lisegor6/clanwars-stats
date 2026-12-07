import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from app.village.calculations import (
    Milestone,
    ObjectProgress,
    progress,
)
from app.village.security import PersonalAccessDenied, PrivateActor
from scripts import catalog_sources as source
from scripts.catalog_adapters import cost


@pytest.mark.parametrize("flag", [None, 0, 1, 1.0, "false", "true", [], {}])
@pytest.mark.parametrize("field", ["scope_complete", "catalogue_verified", "state_known"])
def test_all_trust_flags_are_literal_booleans(flag, field):
    obj = ObjectProgress("x", "heroes", (Milestone("1", ()),), frozenset())
    if field == "state_known":
        with pytest.raises(ValueError, match="boolean"):
            progress(
                (replace(obj, state_known=flag),), scope_complete=True, catalogue_verified=True
            )
    else:
        flags = {"scope_complete": True, "catalogue_verified": True, field: flag}
        with pytest.raises(ValueError, match="boolean"):
            progress((obj,), **flags)


@pytest.mark.parametrize("encoding", ["Gold or Elixir", "Gold/Elixir", "Gold, Elixir"])
@pytest.mark.parametrize("village,prefix", [("home", ""), ("builder", "builder_")])
def test_alternatives_normalize_before_vector(encoding, village, prefix):
    assert cost(0, encoding, village) == {
        "mode": "alternative",
        "amounts": {prefix + "gold": 0, prefix + "elixir": 0},
    }


@pytest.mark.parametrize(
    "resource,village",
    [
        ("Dark Elixir", "builder"),
        ("Builder Gold", "home"),
        ("Shiny Ore", "builder"),
        ("Gold", "unknown"),
        ("Gold/Elixir", "unknown"),
    ],
)
def test_incompatible_currency_never_becomes_free(resource, village):
    assert cost(100, resource, village) is None


def test_all_snapshot_inputs_affect_identity_and_concurrency(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "SNAPSHOT_ROOT", tmp_path)

    def save(raw=b"{}", path="data/home/a.json", revision=source.COMMIT):
        return source.save_snapshot(
            [(path, raw, json.loads(raw))], b"{}", {}, "date", revision=revision
        )

    first = save()
    assert (
        len({first, save(b'{"a":1}'), save(path="data/home/b.json"), save(revision="a" * 40)}) == 4
    )
    with ThreadPoolExecutor(max_workers=8) as executor:
        roots = list(executor.map(lambda _: save(), range(16)))
    assert set(roots) == {first}
    assert not list(tmp_path.glob(".snapshot-*"))
    files, _, manifest = source.load_snapshot(first)
    assert manifest["content_sha256"] == first.name and files[0][0] == "data/home/a.json"


def test_interrupted_snapshot_is_not_published(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "SNAPSHOT_ROOT", tmp_path)

    def fail(*args, **kwargs):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(source.os, "fsync", fail)
    with pytest.raises(OSError):
        source.save_snapshot([], b"{}", {}, "date")
    assert list(tmp_path.iterdir()) == []


def test_legacy_snapshot_reads_without_rewriting(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "SNAPSHOT_ROOT", tmp_path)
    root = source.save_snapshot([], b"{}", {}, "date")
    path = root / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["schema_version"] = "public-source-snapshot-v1"
    del manifest["content_sha256"]
    path.write_text(json.dumps(manifest))
    before = path.read_bytes()
    assert source.load_snapshot(root)[1] == {}
    assert path.read_bytes() == before


def test_snapshot_collision_rejected_and_evidence_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "SNAPSHOT_ROOT", tmp_path)
    monkeypatch.setattr(source, "content_identity", lambda *args: "a" * 64)
    root = source.save_snapshot([], b"{}", {}, "date")
    before = (root / "manifest.json").read_bytes()
    with pytest.raises(ValueError, match="collision"):
        source.save_snapshot([("data/home/a.json", b"{}", {})], b"{}", {}, "new-date")
    assert (root / "manifest.json").read_bytes() == before


def test_snapshot_size_duplicates_revision_and_partial_target(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "SNAPSHOT_ROOT", tmp_path)
    file = ("data/home/a.json", b"{}", {})
    for files, revision in [
        ([file] * 1000, source.COMMIT),
        ([file, file], source.COMMIT),
        ([file], "bad"),
    ]:
        with pytest.raises(ValueError):
            source.save_snapshot(files, b"{}", {}, "date", revision=revision)
    digest = source.content_identity(
        source.COMMIT,
        {
            "feed.json": {"sha256": source.hashlib.sha256(b"{}").hexdigest(), "size": 2},
        },
    )
    (tmp_path / digest).mkdir()
    with pytest.raises(FileNotFoundError):
        source.save_snapshot([], b"{}", {}, "date")
    assert list((tmp_path / digest).iterdir()) == []


@pytest.mark.parametrize("field", ["private", "bot", "forwarded"])
@pytest.mark.parametrize("flag", [1, 0, "false", None])
def test_private_actor_flags_are_literal_booleans(field, flag):
    with pytest.raises(PersonalAccessDenied):
        replace(PrivateActor(801, 801, True), **{field: flag}).require()
