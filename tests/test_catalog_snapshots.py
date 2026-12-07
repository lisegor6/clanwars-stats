import hashlib
import json

import httpx
import pytest

from scripts import catalog_sources as source


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "SNAPSHOT_ROOT", tmp_path)
    raw = b'{"dataId":1,"name":"Synthetic","levels":[]}'
    root = source.save_snapshot(
        [("data/home/synthetic.json", raw, json.loads(raw))], b'{"buildings":[]}', {}, "fixed"
    )
    return root


def test_immutable_offline_reproduction_and_same_content_no_overwrite(snapshot):
    files, feed, manifest = source.load_snapshot(snapshot)
    assert feed == {"buildings": []} and manifest["obtained_at"] == "fixed"
    assert source.save_snapshot(files, b'{"buildings":[]}', {}, "new-date") == snapshot
    assert source.load_snapshot(snapshot)[2]["obtained_at"] == "fixed"


def test_corrupt_file_fails_checksum(snapshot):
    (snapshot / "feed.json").write_text('{"buildings":[1]}')
    with pytest.raises(ValueError, match="checksum"):
        source.load_snapshot(snapshot)


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": "wrong"},
        {"commit": "wrong"},
        {"files": {}},
        {"files": {"data/home/../escape.json": {"size": 0, "sha256": "bad"}}},
        {"files": {"data/home/synthetic.json": {"size": 45, "sha256": "bad"}}},
    ],
)
def test_bad_manifest(snapshot, changes):
    path = snapshot / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.update(changes)
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        source.load_snapshot(snapshot)


def test_missing_feed_and_outside_root(snapshot, tmp_path):
    path = snapshot / "manifest.json"
    manifest = json.loads(path.read_text())
    del manifest["files"]["feed.json"]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Missing immutable feed"):
        source.load_snapshot(snapshot)
    with pytest.raises(ValueError, match="Only local"):
        source.load_snapshot(tmp_path)


def test_symlink_escape(snapshot, tmp_path):
    data = snapshot / "data/home/synthetic.json"
    data.unlink()
    data.symlink_to(tmp_path / "outside.json")
    with pytest.raises(ValueError, match="escape"):
        source.load_snapshot(snapshot)


@pytest.mark.parametrize(
    "path", [None, "/absolute.json", "data/home/../bad.json", "data/home/ok.txt"]
)
def test_unsafe_candidate_path(path):
    with pytest.raises(ValueError):
        source.safe_path(path)


def test_public_json_size_and_duplicate_keys():
    with pytest.raises(ValueError, match="Oversized"):
        source.decode(b"{}", 1)
    with pytest.raises(ValueError, match="Duplicate JSON"):
        source.decode(b'{"one":1,"one":2}', 100)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "commit", "inventory", "hash"])
async def test_explicit_public_downloader_validates_provenance(monkeypatch, failure):
    raw = b'{"dataId":1,"name":"Synthetic","levels":[]}'
    inventory = {
        "commit": source.COMMIT,
        "inventory": [
            {"path": "data/home/synthetic.json", "sha256": hashlib.sha256(raw).hexdigest()}
        ],
    }
    original = httpx.AsyncClient

    def respond(request):
        return httpx.Response(
            200, content=b'{"buildings":[]}' if str(request.url) == source.STATIC_URL else raw
        )

    monkeypatch.setattr(
        source.httpx,
        "AsyncClient",
        lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)),
    )
    if failure == "commit":
        inventory["commit"] = "wrong"
    if failure == "inventory":
        inventory["inventory"] = {}
    if failure == "hash":
        inventory["inventory"][0]["sha256"] = "wrong"
    if failure:
        with pytest.raises(ValueError):
            await source.download(inventory)
    else:
        files, feed, payload, headers = await source.download(inventory)
        assert files[0][1] == raw and payload == {"buildings": []}
        assert feed == b'{"buildings":[]}' and "content-length" in headers


@pytest.mark.parametrize("source_kind", ["pinned", "feed"])
def test_shape_and_type_limits(source_kind):
    from scripts.catalog_adapters import InvalidCatalogue, feed_entities, pinned_entities

    fixtures = [
        {"name": "Synthetic", "levels": {}},
        {"name": "Synthetic", "levels": [{"level": True}]},
        {"name": "Synthetic", "levels": [{"level": 1}, {"level": 1}]},
        {"name": None, "levels": []},
    ]
    for fixture in fixtures:
        if source_kind == "pinned":
            fixture["dataId"] = 1
            with pytest.raises(InvalidCatalogue):
                pinned_entities([("data/home/synthetic.json", fixture)])
        else:
            fixture["_id"] = 1
            with pytest.raises(InvalidCatalogue):
                feed_entities({"buildings": [fixture]})


def test_other_adapter_shape_failures_and_unknown_resources():
    from scripts.catalog_adapters import InvalidCatalogue, cost, feed_entities, pinned_entities

    for payload in (
        None,
        {"buildings": {}},
        {"buildings": [None]},
        {"buildings": [{"_id": 1, "name": "Synthetic", "village": "wrong", "levels": []}]},
    ):
        with pytest.raises(InvalidCatalogue):
            feed_entities(payload)
    with pytest.raises(InvalidCatalogue):
        pinned_entities([("data/home/synthetic.json", None)])
    assert cost(None, "Gold", "home") is None
    assert cost({"gold": 1}, "Gold", "home") is None
