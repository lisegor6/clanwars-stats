"""Explicit public refresh and checksum-verified offline research snapshots."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import httpx

COMMIT = "c6967314d7281bb87c362993e2635e58cd77b351"
REPOSITORY = "chiefpansancolt/clash-of-clans-data"
STATIC_URL = "https://assets.clashk.ing/static_data.json"
SNAPSHOT_ROOT = Path("outputs/catalogue-snapshots")


def safe_path(path):
    if (
        not isinstance(path, str)
        or not path.startswith(("data/home/", "data/builder/"))
        or ".." in path.split("/")
        or not path.endswith(".json")
    ):
        raise ValueError("Unsafe public candidate path")
    return path


def decode(raw, limit):
    if len(raw) > limit:
        raise ValueError("Oversized public JSON")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=pairs)


async def download(inventory):
    if inventory.get("commit") != COMMIT:
        raise ValueError("Unexpected pinned commit")
    records = inventory["inventory"]
    if not isinstance(records, list) or len(records) > 1000:
        raise ValueError("Invalid inventory")
    slots = asyncio.Semaphore(4)
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        feed = await client.get(STATIC_URL)
        feed.raise_for_status()
        payload = decode(feed.content, 5_000_000)

        async def fetch(record):
            path = safe_path(record["path"])
            async with slots:
                response = await client.get(
                    f"https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{path}"
                )
                response.raise_for_status()
                raw = response.content
                item = decode(raw, 2_000_000)
                if hashlib.sha256(raw).hexdigest() != record["sha256"]:
                    raise ValueError("Pinned checksum mismatch")
                return path, raw, item

        files = await asyncio.gather(
            *(fetch(record) for record in records if "/hero-equipment/" not in record["path"])
        )
    return files, feed.content, payload, dict(feed.headers)


def content_identity(commit, records):
    canonical = json.dumps(
        {"commit": commit, "feed_url": STATIC_URL, "files": records},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode()
    return hashlib.sha256(canonical).hexdigest()


def save_snapshot(files, feed, headers, obtained_at, *, revision=COMMIT):
    """Only generated public evidence. Content-addressed; never overwrite evidence."""
    if len(files) > 999:
        raise ValueError("Oversized snapshot file set")
    if len({path for path, _, _ in files}) != len(files):
        raise ValueError("Duplicate snapshot path")
    for path, raw, _ in files:
        safe_path(path)
        decode(raw, 2_000_000)
    decode(feed, 5_000_000)
    if (
        not isinstance(revision, str)
        or len(revision) != 40
        or any(c not in "0123456789abcdef" for c in revision)
    ):
        raise ValueError("Invalid source revision")
    digest = hashlib.sha256(feed).hexdigest()
    records = {
        path: {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
        for path, raw, _ in files
    }
    records["feed.json"] = {"sha256": digest, "size": len(feed)}
    identity = content_identity(revision, records)
    root = SNAPSHOT_ROOT / identity
    manifest = {
        "schema_version": "public-source-snapshot-v2",
        "commit": revision,
        "content_sha256": identity,
        "feed_url": STATIC_URL,
        "obtained_at": obtained_at,
        "feed_headers": {key: headers.get(key) for key in ("last-modified", "etag")},
        "files": records,
        "usage": "Research only; source code license is not blanket permission for game assets.",
    }

    def existing():
        _, _, saved = load_snapshot(root)
        if (
            saved["files"] != records
            or saved["commit"] != revision
            or saved.get("content_sha256") != identity
        ):
            raise ValueError("Snapshot content identity collision")

    if root.exists():
        existing()
        return root
    SNAPSHOT_ROOT.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".snapshot-", dir=SNAPSHOT_ROOT))
    try:
        for path, raw, _ in list(files) + [("feed.json", feed, None)]:
            destination = stage / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        with (stage / "manifest.json").open("x") as stream:
            json.dump(manifest, stream, sort_keys=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        _load_snapshot(stage, expected_identity=identity)
        try:
            stage.rename(root)
        except OSError:
            if not root.exists():
                raise
            existing()
    finally:
        # Only this invocation's own mkdtemp directory, never historical evidence.
        if stage.exists():
            shutil.rmtree(stage)
    return root


def load_snapshot(root):
    root = Path(root)
    if root.resolve().parent != SNAPSHOT_ROOT.resolve():
        raise ValueError("Only local research snapshot folders allowed")
    return _load_snapshot(root)


def _load_snapshot(root, *, expected_identity=None):
    manifest = decode((root / "manifest.json").read_bytes(), 1_000_000)
    version = manifest.get("schema_version")
    revision = manifest.get("commit")
    if (
        version not in ("public-source-snapshot-v1", "public-source-snapshot-v2")
        or (version == "public-source-snapshot-v1" and revision != COMMIT)
        or not isinstance(revision, str)
        or len(revision) != 40
        or any(c not in "0123456789abcdef" for c in revision)
    ):
        raise ValueError("Unknown snapshot provenance")
    records = manifest["files"]
    if not isinstance(records, dict) or not 1 <= len(records) <= 1000:
        raise ValueError("Invalid snapshot manifest")
    files = []
    feed = None
    for path, record in sorted(records.items()):
        if path != "feed.json":
            safe_path(path)
        destination = root / path
        if destination.resolve().is_relative_to(root.resolve()) is False:
            raise ValueError("Snapshot path escape")
        raw = destination.read_bytes()
        if len(raw) != record["size"] or hashlib.sha256(raw).hexdigest() != record["sha256"]:
            raise ValueError("Snapshot checksum/size mismatch")
        item = decode(raw, 5_000_000 if path == "feed.json" else 2_000_000)
        if path == "feed.json":
            feed = item
        else:
            files.append((path, raw, item))
    if feed is None:
        raise ValueError("Missing immutable feed")
    if version == "public-source-snapshot-v2":
        identity = content_identity(revision, records)
        if manifest.get("feed_url") != STATIC_URL or manifest.get("content_sha256") != identity:
            raise ValueError("Snapshot content identity mismatch")
        if (expected_identity or root.name) != identity:
            raise ValueError("Snapshot folder identity mismatch")
    return files, feed, manifest
