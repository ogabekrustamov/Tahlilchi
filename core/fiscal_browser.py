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
import re
import sys
import time
from dataclasses import dataclass
from typing import Any

from core.fiscal import (
    CACHE_MAX, FAILED_FETCH_RETRY_S, _host_allowed, _limiter, parse_total, portal_url,
)
from core.fiscal_compare import PortalReceipt, parse_portal_json

log = logging.getLogger(__name__)

PAGE_TIMEOUT_S = 30.0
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


def _is_receipt_api(response: Any) -> bool:
    return API_MARKER in response.url and response.request.method == "POST"


async def render_page(url: str) -> tuple[str, list[Any]]:
    """Open the page like a browser; return (rendered HTML, JSON the page loaded from the portal).

    We don't wait for the page "load" events: the page pulls a large script bundle and a
    Yandex map, which can take long. We start navigation and wait only for the page's own
    receipt request. Only the Yandex map requests are skipped.
    """
    browser = await _get_browser()
    context = await browser.new_context(locale="uz-UZ")
    await context.route(re.compile(r"yandex\.(ru|net|com)"), lambda route: route.abort())
    page = await context.new_page()
    loaded: list[Any] = []
    started = time.monotonic()
    try:
        waiter = asyncio.ensure_future(page.wait_for_event(
            "response", predicate=_is_receipt_api, timeout=PAGE_TIMEOUT_S * 1000))
        try:
            await page.goto(url, wait_until="commit", timeout=PAGE_TIMEOUT_S * 1000)
        except Exception:
            waiter.cancel()
            raise
        response = await waiter
        log.info("soliq.uz receipt data after %.1f s", time.monotonic() - started)
        try:
            loaded.append(await response.json())
        except Exception:
            log.info("soliq.uz receipt response was not JSON")
        await page.wait_for_timeout(SETTLE_MS)   # let the page render, for the HTML fallback
        return await page.content(), loaded
    finally:
        await context.close()


@dataclass
class PortalCheck:
    portal: PortalReceipt | None   # full receipt from the data the page loaded
    total: int | None              # total read from the rendered page (fallback)
    reason: str | None = None      # why nothing was found


_results: dict[str, tuple[float, PortalCheck]] = {}


async def check_portal(url: str) -> PortalCheck:
    """Open the soliq.uz page and read the registered receipt. Never raises."""
    hit = _results.get(url)
    if hit and (hit[1].reason != "unreachable" or time.monotonic() - hit[0] < FAILED_FETCH_RETRY_S):
        return hit[1]
    if not available():
        return PortalCheck(None, None, "no_browser")
    async with _lock:
        await _limiter.wait()
        try:
            html, loaded = await asyncio.wait_for(render_page(url), PAGE_TIMEOUT_S + 5)
            result = PortalCheck(parse_portal_json(loaded), parse_total(html))
            if result.portal is None and result.total is None:
                result.reason = "not_parsed"
                log.info("soliq.uz page rendered but no receipt found; run python -m core.fiscal_browser <url>")
        except Exception as exc:
            log.warning("fiscal page render failed: %s", type(exc).__name__)
            result = PortalCheck(None, None, "unreachable")
    if len(_results) >= CACHE_MAX:
        _results.pop(next(iter(_results)))
    _results[url] = (time.monotonic(), result)
    return result


async def _debug(raw: str) -> None:
    url = portal_url(raw)
    if url is None:
        sys.exit("not a soliq.uz link")
    from urllib.parse import urlsplit

    assert _host_allowed(urlsplit(url).hostname)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    started = time.monotonic()
    html, loaded = await render_page(url)
    print(f"PAGE DATA RECEIVED IN {time.monotonic() - started:.1f} s")
    from bs4 import BeautifulSoup

    text = BeautifulSoup(html, "html.parser").get_text("\n", strip=True)
    print("TOTAL FOUND:", parse_total(html))
    print("RECEIPT FROM PAGE DATA:", parse_portal_json(loaded))
    print("\n===== PAGE TEXT (first 3000 chars) =====\n" + text[:3000])
    print("\n===== DATA THE PAGE LOADED (first 4000 chars) =====")
    print(json.dumps(loaded, ensure_ascii=False, indent=1)[:4000])
    await close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('usage: python -m core.fiscal_browser "<soliq.uz link>"')
    asyncio.run(_debug(sys.argv[1]))
