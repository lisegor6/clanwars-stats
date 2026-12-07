from __future__ import annotations

import asyncio
from urllib.parse import quote

import httpx

from app.api.clash_client import ClashApiClient


class VerificationUnavailable(Exception):
    """Safe diagnostic, never includes request/response bodies or HTTP exceptions."""


class PlayerTokenVerifier:
    """Candidate official-endpoint adapter; NOT enabled in the running bot yet.

    No retry/cache: code is ephemeral. The in-game code is used only in this call.
    Source and live-verification limitation: village-progress-data-contract.md.
    """

    def __init__(self, api_key: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            base_url="https://api.clashofclans.com/v1",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=httpx.Timeout(20),
            transport=transport,
            follow_redirects=False,
        )
        self._slots = asyncio.Semaphore(2)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def verify(self, player_tag: str, token: str) -> bool:
        tag = ClashApiClient.normalized_tag(player_tag)
        if (
            not isinstance(token, str)
            or not 1 <= len(token) <= 256
            or not token.isascii()
            or any(c.isspace() for c in token)
        ):
            raise VerificationUnavailable("Некорректный формат проверочного кода.")
        # Never call raise_for_status(): it carries the original request and body.
        try:
            async with self._slots:
                response = await self._client.post(
                    f"/players/{quote(tag, safe='')}/verifytoken", json={"token": token}
                )
        except httpx.HTTPError:
            raise VerificationUnavailable("Сервис проверки временно недоступен.") from None
        if response.status_code != 200:
            raise VerificationUnavailable("Проверка не выполнена; доступ не предоставлен.")
        try:
            payload = response.json()
        except ValueError:
            raise VerificationUnavailable("Неизвестный ответ сервиса проверки.") from None
        if not isinstance(payload, dict) or payload.get("status") not in ("ok", "invalid"):
            raise VerificationUnavailable("Неизвестный ответ сервиса проверки.")
        return payload["status"] == "ok"
