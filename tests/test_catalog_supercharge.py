"""Synthetic regression for catalogue research, not a runtime game fixture."""

import hashlib
import json
from types import SimpleNamespace

import httpx
import pytest

from scripts import audit_village_catalog_coverage as research


@pytest.mark.asyncio
async def test_nested_supercharge_metadata_does_not_hide_ordinary_level(monkeypatch):
    path = "data/home/defenses/synthetic.json"
    candidate = {
        "dataId": 1000027,
        "name": "Inferno Tower",
        "levels": [
            {
                "level": 12,
                "buildCost": 100,
                "buildTime": {"seconds": 60},
                "townHallRequired": 18,
            }
        ],
    }
    raw = json.dumps(candidate).encode()
    feed = {
        "buildings": [
            {
                "_id": 1000027,
                "name": "Inferno Tower",
                "levels": [
                    {
                        "level": 12,
                        "build_cost": 100,
                        "build_time": 60,
                        "required_townhall": 18,
                        "supercharge": {
                            "upgrade_resource": "Gold",
                            "levels": [{"level": 1, "build_cost": 10}],
                        },
                    }
                ],
            }
        ]
    }
    inventory = {
        "commit": research.COMMIT,
        "inventory": [{"path": path, "sha256": hashlib.sha256(raw).hexdigest()}],
    }
    original_client = httpx.AsyncClient

    def response(request):
        if str(request.url) == research.STATIC_URL:
            return httpx.Response(200, json=feed)
        return httpx.Response(200, content=raw)

    def client(**kwargs):
        return original_client(**kwargs, transport=httpx.MockTransport(response))

    monkeypatch.setattr(research.httpx, "AsyncClient", client)
    monkeypatch.setattr(
        research, "Path", lambda _: SimpleNamespace(read_text=lambda: json.dumps(inventory))
    )
    monkeypatch.setattr(research, "SCOPE", {"buildings": [1000027]})
    result = await research.audit()
    assert result["comparable_fields"] == {"cost": 1, "time": 1, "hall": 1}
