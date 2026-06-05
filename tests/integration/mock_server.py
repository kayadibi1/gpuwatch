"""aiohttp-based mock vendor server that serves saved fixture HTML.

Lifecycle: use as `async with mock_vendor_server({"/site/x.p": Path(...)})`
and it yields the URL to GET against.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web


@asynccontextmanager
async def mock_vendor_server(
    routes: dict[str, Path],
) -> AsyncIterator[str]:
    async def handler(req: web.Request) -> web.Response:
        path = req.match_info.get("tail", "")
        key = "/" + path
        fixture = routes.get(key)
        if fixture is None:
            return web.Response(status=404, text=f"no fixture for {key}")
        return web.Response(
            body=fixture.read_bytes(),
            content_type="text/html",
            charset="utf-8",
        )

    app = web.Application()
    app.router.add_get("/{tail:.*}", handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    host, port = site._server.sockets[0].getsockname()[:2]  # type: ignore[union-attr]
    try:
        yield f"http://{host}:{port}"
    finally:
        await runner.cleanup()
