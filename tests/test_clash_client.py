from __future__ import annotations

import httpx
import pytest

from app.api.clash_client import ClashApiClient
from app.api.exceptions import (
    ClashApiMalformed,
    ClashApiNotFound,
    ClashApiPermanent,
    ClashApiUnauthorized,
    ClashApiUnavailable,
)


async def _no_sleep(_seconds: float) -> None:
    return None


async def test_retry_after_is_honoured_and_retry_succeeds():
    calls = 0
    sleeps: list[float] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, request=request)
        return httpx.Response(200, json={"tag": "#P0LYQ2"}, request=request)

    async def sleeper(seconds: float) -> None:
        sleeps.append(seconds)

    client = ClashApiClient(
        "secret-token",
        "https://example.invalid/v1",
        transport=httpx.MockTransport(handler),
        sleeper=sleeper,
        jitter=lambda _base: 0,
    )
    try:
        assert await client.get_clan("#P0LYQ2") == {"tag": "#P0LYQ2"}
    finally:
        await client.aclose()
    assert calls == 2
    assert sleeps == [7]


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (400, ClashApiPermanent),
        (401, ClashApiUnauthorized),
        (403, ClashApiUnauthorized),
        (404, ClashApiNotFound),
    ],
)
async def test_permanent_http_errors_are_never_retried(status, error_type):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, json={"reason": "redacted"}, request=request)

    client = ClashApiClient(
        "secret-token",
        "https://example.invalid/v1",
        transport=httpx.MockTransport(handler),
        sleeper=_no_sleep,
        jitter=lambda _base: 0,
    )
    try:
        with pytest.raises(error_type):
            await client.get_clan("#P0LYQ2")
    finally:
        await client.aclose()
    assert calls == 1


async def test_transient_server_error_has_a_bounded_retry_budget():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, request=request)

    client = ClashApiClient(
        "secret-token",
        "https://example.invalid/v1",
        transport=httpx.MockTransport(handler),
        sleeper=_no_sleep,
        jitter=lambda _base: 0,
    )
    try:
        with pytest.raises(ClashApiUnavailable):
            await client.get_clan("#P0LYQ2")
    finally:
        await client.aclose()
    assert calls == 4


@pytest.mark.parametrize(
    "response",
    [
        lambda request: httpx.Response(200, text="not-json", request=request),
        lambda request: httpx.Response(200, json=["not", "an", "object"], request=request),
    ],
)
async def test_malformed_success_payload_is_typed_and_not_retried(response):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return response(request)

    client = ClashApiClient(
        "secret-token",
        "https://example.invalid/v1",
        transport=httpx.MockTransport(handler),
        sleeper=_no_sleep,
    )
    try:
        with pytest.raises(ClashApiMalformed):
            await client.get_clan("#P0LYQ2")
    finally:
        await client.aclose()
    assert calls == 1
