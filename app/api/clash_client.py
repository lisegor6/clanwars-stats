from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.api.exceptions import (
    ClashApiMalformed,
    ClashApiNotFound,
    ClashApiPermanent,
    ClashApiUnauthorized,
    ClashApiUnavailable,
)

logger = logging.getLogger(__name__)
TRANSIENT_STATUSES = {429, 500, 502, 503, 504}


class ClashApiClient:
    """Authenticated client with a testable, bounded retry policy."""

    def __init__(
        self,
        token: str,
        base_url: str,
        timeout_seconds: int = 20,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[float], float] | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout_seconds),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            transport=transport,
        )
        self._semaphore = asyncio.Semaphore(4)
        self._sleeper = sleeper
        self._jitter = jitter or (lambda base: random.uniform(0, min(1.0, base * 0.25)))

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def normalized_tag(tag: str) -> str:
        result = tag.strip().upper()
        if not result.startswith("#"):
            result = f"#{result}"
        allowed = set("0289PYLQGRJCUV")
        if (
            not 2 <= len(result) <= 16
            or result.count("#") != 1
            or any(char not in allowed for char in result[1:])
        ):
            raise ValueError("Invalid Clash of Clans tag")
        return result

    @staticmethod
    def _retry_delay(value: str | None, fallback: float) -> float:
        if not value:
            return fallback
        try:
            return max(0, float(value))
        except ValueError:
            try:
                return max(
                    0,
                    (
                        parsedate_to_datetime(value).astimezone(UTC) - datetime.now(UTC)
                    ).total_seconds(),
                )
            except (TypeError, ValueError):
                return fallback

    @staticmethod
    def _json_object(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ClashApiMalformed("Clash API returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ClashApiMalformed("Clash API returned a non-object JSON payload")
        return payload

    async def _get(self, path: str) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(4):
            base_delay = float(2**attempt)
            delay = base_delay + self._jitter(base_delay)
            try:
                async with self._semaphore:
                    response = await self._client.get(path)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
            else:
                request_id = response.headers.get("x-request-id")
                if response.status_code == 200:
                    return self._json_object(response)
                if response.status_code == 404:
                    raise ClashApiNotFound("Resource not found")
                if response.status_code in {401, 403}:
                    raise ClashApiUnauthorized("Invalid API key or source IP is not allowlisted")
                if response.status_code not in TRANSIENT_STATUSES:
                    raise ClashApiPermanent(
                        f"Clash API returned non-retryable HTTP {response.status_code}"
                    )
                delay = self._retry_delay(response.headers.get("Retry-After"), delay)
                if delay > 30:
                    raise ClashApiUnavailable(
                        "Clash API deferred by server cooldown", retry_after=delay
                    )
                last_error = ClashApiUnavailable(f"Transient Clash API HTTP {response.status_code}")
                logger.warning(
                    "clash_api_retry",
                    extra={
                        "status": response.status_code,
                        "attempt": attempt + 1,
                        "delay": delay,
                        "request_id": request_id,
                    },
                )
            if attempt < 3:
                await self._sleeper(delay)
        raise ClashApiUnavailable("Clash API unavailable after retries") from last_error

    async def get_clan(self, clan_tag: str) -> dict[str, Any]:
        tag = quote(self.normalized_tag(clan_tag), safe="")
        return await self._get(f"/clans/{tag}")

    async def get_members(self, clan_tag: str) -> dict[str, Any]:
        tag = quote(self.normalized_tag(clan_tag), safe="")
        return await self._get(f"/clans/{tag}/members")

    async def get_current_war(self, clan_tag: str) -> dict[str, Any]:
        tag = quote(self.normalized_tag(clan_tag), safe="")
        return await self._get(f"/clans/{tag}/currentwar")

    async def get_war_log(self, clan_tag: str) -> dict[str, Any]:
        tag = quote(self.normalized_tag(clan_tag), safe="")
        return await self._get(f"/clans/{tag}/warlog")

    async def get_league_group(self, clan_tag: str) -> dict[str, Any]:
        tag = quote(self.normalized_tag(clan_tag), safe="")
        return await self._get(f"/clans/{tag}/currentwar/leaguegroup")

    async def get_cwl_war(self, war_tag: str) -> dict[str, Any]:
        tag = quote(self.normalized_tag(war_tag), safe="")
        return await self._get(f"/clanwarleagues/wars/{tag}")
