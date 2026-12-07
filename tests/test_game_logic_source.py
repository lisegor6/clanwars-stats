"""Offline synthetic container/schema bounds; no game CDN requests in tests."""

import hashlib
import json
import lzma

import pytest

from scripts.inspect_game_logic import groups
from scripts.snapshot_game_logic import LIMIT, decompress, table


def packed(raw):
    encoded = lzma.compress(raw, format=lzma.FORMAT_ALONE)
    return encoded[:9] + encoded[13:]


def test_read_only_signed_container_does_not_claim_or_forge_authenticity():
    raw = b'"Name","GlobalID"\n"String","int"\n"Synthetic",1000001\n'
    encoded = packed(raw)
    signed = b"Sig:" + b"\x00" * 64 + encoded
    assert decompress(encoded) == decompress(signed) == raw
    assert signed[:68] == b"Sig:" + b"\x00" * 64


@pytest.mark.parametrize("change", ["truncate", "trailing", "oversize", "unknown", "wrong_size"])
def test_invalid_or_bomb_containers_fail_closed(change):
    raw = packed(b"synthetic data" * 20)
    bad = {
        "truncate": raw[:-3],
        "trailing": raw + b"extra",
        "oversize": raw[:5] + (LIMIT + 1).to_bytes(4, "little") + raw[9:],
        "unknown": b"invalid",
        "wrong_size": raw[:5] + (1).to_bytes(4, "little") + raw[9:],
    }[change]
    with pytest.raises((ValueError, lzma.LZMAError)):
        decompress(bad)


def test_research_preserves_duplicate_columns_but_inspector_rejects_ambiguity(tmp_path):
    raw = b'"Name","Number","Number"\n"String","int","int"\n"Synthetic",1,2\n'
    parsed = table(raw)
    assert parsed["duplicate_columns"] == ["Number"]
    assert parsed["rows"] == [["Synthetic", "1", "2"]]
    (tmp_path / "buildings.csv").write_bytes(raw)
    manifest = {"files": {"buildings": {"csv_sha256": hashlib.sha256(raw).hexdigest()}}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Ambiguous"):
        groups(tmp_path, "buildings")


def test_inherited_identity_does_not_invent_empty_price_or_drop_rows(tmp_path):
    raw = b'"Name","GlobalID","Cost"\n"String","int","int"\n"Synthetic",1000001,10\n,,\n'
    (tmp_path / "buildings.csv").write_bytes(raw)
    manifest = {"files": {"buildings": {"csv_sha256": hashlib.sha256(raw).hexdigest()}}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    item = groups(tmp_path, "buildings")[0]
    assert item["id"] == "1000001" and len(item["rows"]) == 2
    assert item["rows"][1]["Cost"] == ""  # not previous price, not guessed zero
    (tmp_path / "buildings.csv").write_bytes(raw + b"extra")
    with pytest.raises(ValueError, match="checksum"):
        groups(tmp_path, "buildings")
    with pytest.raises(ValueError, match="Unknown"):
        groups(tmp_path, "../../other")


@pytest.mark.parametrize("raw", [b"a\n", b"a,b\nString\n", b"a,b\nString,int\nx\n"])
def test_missing_types_or_ragged_rows_do_not_become_numeric_defaults(raw):
    with pytest.raises(ValueError):
        table(raw)
