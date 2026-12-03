"""Fiscal check in a headless browser (F6).

ofd.soliq.uz is a JavaScript app: the HTML is an empty shell and the page's own
script loads the receipt. So we open the official page in headless Chromium, the
same way a person's browser does, let the site's script load it, and read the
total from the finished page. We never call the portal's private API ourselves.

Limits: only soliq.uz URLs, one page at a time, at most one page per second,
each URL checked once per process (cached), PAGE_TIMEOUT_S per page.

Debug one receipt (prints the total, the page text and the data the page loaded):
    python -m core.fiscal_browser "https://ofd.soliq.uz/check?t=...&r=...&c=...&s=..."
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from typing import Any

from core.fiscal import (
    FetchResult, _cached, _host_allowed, _limiter, _remember, parse_total, portal_url,
)

log = logging.getLogger(__name__)

PAGE_TIMEOUT_S = 15.0
SETTLE_MS = 1500          # extra wait after the receipt data arrived, for rendering
API_MARKER = "soliq.uz/api"

_lock = asyncio.Lock()     # one page at a time
_playwright: Any = None
_browser: Any = None


def available() -> bool:
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    return True


async def _get_browser() -> Any:
    global _playwright, _browser
    if _browser is None or not _browser.is_connected():
        from playwright.async_api import async_playwright

        _playwright = _playwright or await async_playwright().start()
        _browser = await _playwright.chromium.launch(
            args=["--no-sandbox"], executable_path=os.environ.get("CHROMIUM_PATH") or None)
    return _browser


async def close() -> None:
    global _playwright, _browser
    if _browser is not None:
        await _browser.close()
    if _playwright is not None:
        await _playwright.stop()
    _playwright = _browser = None


async def render_page(url: str) -> tuple[str, list[Any]]:
    """Open the page like a browser; return (rendered HTML, JSON the page loaded from the portal)."""
    browser = await _get_browser()
    context = await browser.new_context(locale="uz-UZ")
    page = await context.new_page()
    loaded: list[Any] = []

    async def on_response(response: Any) -> None:
        if API_MARKER in response.url and response.request.method == "POST":
            try:
                loaded.append(await response.json())
            except Exception:
                pass

    page.on("response", lambda r: asyncio.ensure_future(on_response(r)))
    try:
        await page.goto(url, wait_until="networkidle", timeout=PAGE_TIMEOUT_S * 1000)
        await page.wait_for_timeout(SETTLE_MS)
        return await page.content(), loaded
    finally:
        await context.close()


async def rendered_total(url: str) -> FetchResult:
    """Total from the rendered soliq.uz page. Never raises."""
    key = "browser:" + url
    if (hit := _cached(key)) is not None:
        return hit
    if not available():
        return FetchResult(None, "no_browser", time.monotonic())
    async with _lock:
        await _limiter.wait()
        try:
            html, _ = await asyncio.wait_for(render_page(url), PAGE_TIMEOUT_S + 5)
        except Exception as exc:
            log.warning("fiscal page render failed: %s", type(exc).__name__)
            return _remember(key, FetchResult(None, "unreachable", time.monotonic()))
    total = parse_total(html)
    if total is None:
        log.info("fiscal page rendered but total not found; run python -m core.fiscal_browser <url>")
        return _remember(key, FetchResult(None, "not_parsed", time.monotonic()))
    return _remember(key, FetchResult(total, None, time.monotonic()))


async def _debug(raw: str) -> None:
    url = portal_url(raw)
    if url is None:
        sys.exit("not a soliq.uz link")
    from urllib.parse import urlsplit

    assert _host_allowed(urlsplit(url).hostname)
    html, loaded = await render_page(url)
    from bs4 import BeautifulSoup

    text = BeautifulSoup(html, "html.parser").get_text("\n", strip=True)
    print("TOTAL FOUND:", parse_total(html))
    print("\n===== PAGE TEXT (first 3000 chars) =====\n" + text[:3000])
    print("\n===== DATA THE PAGE LOADED (first 4000 chars) =====")
    print(json.dumps(loaded, ensure_ascii=False, indent=1)[:4000])
    await close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('usage: python -m core.fiscal_browser "<soliq.uz link>"')
    asyncio.run(_debug(sys.argv[1]))
