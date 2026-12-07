"""Official profile facts: compound identity, no export fabrication or cap inference.

Contract: user-provided developer-portal GET /players/{playerTag} response,
2026-10-01. API item maxLevel is preserved as API metadata, not a current-hall cap.
No buildings, active jobs, builder count, exact capture time or pets field inferred.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from app.api.clash_client import ClashApiClient
from app.api.exceptions import (
    ClashApiMalformed,
    ClashApiNotFound,
    ClashApiPermanent,
    ClashApiUnauthorized,
    ClashApiUnavailable,
)
from app.village.export import InvalidVillageExport, _bounded, _pairs, _parse_int, _valid_text


@dataclass(frozen=True)
class OfficialProfile:
    content_hash: str
    payload_json: str


def parse_profile(raw: bytes, selected_tag: str) -> OfficialProfile:
    try:
        if len(raw) > 262144:
            raise ValueError("Profile too large")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_int=_parse_int)
        if not isinstance(data, dict):
            raise TypeError("Invalid profile object")
        _bounded(data)
        if not isinstance(data.get("tag"), str):
            raise TypeError("Invalid profile tag")
        tag = ClashApiClient.normalized_tag(data["tag"])
        if tag != ClashApiClient.normalized_tag(selected_tag):
            raise ValueError("Unexpected player identity")
        name = data["name"]
        if not isinstance(name, str) or not _valid_text(name, 128):
            raise ValueError("Invalid player name")
        payload: dict = {"tag": tag, "name": name, "schema": "official-profile-20261001-v1"}
        for field in ("townHallLevel", "townHallWeaponLevel", "builderHallLevel"):
            if field in data:
                value = data[field]
                if type(value) is not int or not 0 <= value <= 1000:
                    raise ValueError("Invalid hall metadata")
                payload[field] = value
        for collection in ("troops", "heroes", "spells", "heroEquipment"):
            if collection not in data:
                continue  # Absent and a present empty list are different facts.
            rows = data[collection]
            if not isinstance(rows, list) or len(rows) > 500:
                raise ValueError("Invalid item collection")
            seen = set()
            items = []
            for row in rows:
                if not isinstance(row, dict):
                    raise TypeError("Invalid item object")
                item_name, village, level = row["name"], row["village"], row["level"]
                if (
                    not isinstance(item_name, str)
                    or not item_name
                    or not _valid_text(item_name, 128)
                    or village not in {"home", "builderBase"}
                    or type(level) is not int
                    or not 0 <= level <= 1000
                ):
                    raise ValueError("Invalid item identity/level")
                identity = (village, collection, item_name)
                if identity in seen:
                    raise ValueError("Duplicate compound item identity")
                seen.add(identity)
                item = {"name": item_name, "village": village, "level": level}
                if "maxLevel" in row:
                    maximum = row["maxLevel"]
                    if type(maximum) is not int or not level <= maximum <= 1000:
                        raise ValueError("Invalid API maxLevel metadata")
                    item["maxLevel"] = maximum
                items.append(item)
            payload[collection] = sorted(items, key=lambda item: (item["village"], item["name"]))
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode()) > 262144:
            raise ValueError("Normalized profile too large")
        return OfficialProfile(hashlib.sha256(encoded.encode()).hexdigest(), encoded)
    except (ValueError, UnicodeError, RecursionError, KeyError, TypeError, InvalidVillageExport):
        raise ClashApiMalformed("Invalid bounded official player profile") from None


class PlayerProfileClient:
    """One request, no sleeps/retries in HTTP; the durable personal queue retries.

    Dedicated connection budget never consumes the four war-client semaphore
    slots. Server quota is unpublished/shared; 429 applies a durable cooldown.
    """

    def __init__(self, token: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self._client = httpx.AsyncClient(
            base_url="https://api.clashofclans.com/v1",
            timeout=httpx.Timeout(8),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get_profile(self, tag: str) -> OfficialProfile:
        tag = ClashApiClient.normalized_tag(tag)
        try:
            async with self._client.stream("GET", f"/players/{quote(tag, safe='')}") as response:
                if response.status_code in {401, 403}:
                    raise ClashApiUnauthorized("Player API configuration unavailable")
                if response.status_code == 404:
                    raise ClashApiNotFound("Player not available")
                if response.status_code == 429 or response.status_code >= 500:
                    delay = ClashApiClient._retry_delay(response.headers.get("Retry-After"), 60)
                    raise ClashApiUnavailable(
                        "Player API temporarily unavailable", retry_after=delay
                    )
                if response.status_code != 200:
                    raise ClashApiPermanent("Player API non-retryable error")
                raw = bytearray()
                async for part in response.aiter_bytes():
                    if len(raw) + len(part) > 262144:
                        raise ClashApiMalformed("Official player profile too large")
                    raw.extend(part)
                return parse_profile(bytes(raw), tag)
        except (httpx.TransportError, httpx.TimeoutException):
            raise ClashApiUnavailable("Player API transport unavailable") from None
