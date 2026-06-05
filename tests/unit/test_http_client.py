from __future__ import annotations

import httpx
import pytest
import respx

from gpuwatch.net.http import CircuitBreakerOpen, GpuwatchHttpClient


async def test_get_happy_path() -> None:
    async with respx.mock(base_url="https://example.com") as rx:
        rx.get("/x").respond(200, text="ok")
        client = GpuwatchHttpClient()
        r = await client.get("https://example.com/x")
        assert r.status_code == 200
        assert r.text == "ok"
        await client.aclose()


async def test_retries_on_503() -> None:
    async with respx.mock(base_url="https://example.com") as rx:
        route = rx.get("/x").mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(503),
                httpx.Response(200, text="ok"),
            ]
        )
        client = GpuwatchHttpClient(max_retries=3, base_backoff=0.01)
        r = await client.get("https://example.com/x")
        assert r.status_code == 200
        assert route.call_count == 3
        await client.aclose()


async def test_honors_retry_after() -> None:
    async with respx.mock(base_url="https://example.com") as rx:
        rx.get("/x").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "1"}),
                httpx.Response(200, text="ok"),
            ]
        )
        client = GpuwatchHttpClient(max_retries=2, base_backoff=0.01)
        r = await client.get("https://example.com/x")
        assert r.status_code == 200
        await client.aclose()


async def test_circuit_breaker_opens_after_threshold() -> None:
    async with respx.mock(base_url="https://example.com") as rx:
        rx.get("/x").respond(500)
        client = GpuwatchHttpClient(
            max_retries=0,
            base_backoff=0.01,
            cb_threshold=3,
            cb_reset_seconds=10,
        )
        # First 3 raise due to 500
        for _ in range(3):
            with pytest.raises(httpx.HTTPStatusError):
                await client.get("https://example.com/x")
        # Next call: circuit open
        with pytest.raises(CircuitBreakerOpen):
            await client.get("https://example.com/x")
        await client.aclose()


async def test_timeout_configurable() -> None:
    client = GpuwatchHttpClient(timeout=1.5)
    assert client._client.timeout.connect == pytest.approx(1.5)
    await client.aclose()
