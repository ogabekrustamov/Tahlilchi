"""Fiscal check (F6): compare the receipt with the tax portal page its QR points to.

Statuses:
- no_qr          no QR on the photo (adds a `fiscal` flag, except on card slips)
- verified       the tax portal total equals the printed total (within 1 so'm)
- mismatch       the totals differ (adds a `fiscal` flag with both totals)
- qr_unverified  QR found, but the page is unreachable, needs JavaScript or can't be parsed

The QR on Uzbek fiscal receipts is expected to be a URL like
https://ofd.soliq.uz/check?t=<terminal>&r=<receipt no>&c=<YYYYMMDDhhmmss>&s=<fiscal sign>.
Confirm on real receipts (README, "Fiscal QR format") and adjust TOTAL_LABELS
or the parser if the page differs.

Only soliq.uz hosts are fetched, at most one request per second overall,
and each QR is fetched once per process (cached).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
from bs4 import BeautifulSoup

from core.models import FiscalResult, FiscalStatus, Flag, FlagType, Receipt

log = logging.getLogger(__name__)

FETCH_TIMEOUT_S = 5.0
MIN_INTERVAL_S = 1.0          # max 1 request per second overall
MONEY_TOLERANCE = 1           # so'm
FAILED_FETCH_RETRY_S = 600    # retry an unreachable page after 10 minutes
CACHE_MAX = 2000
DEFAULT_CHECK_URL = "https://ofd.soliq.uz/check"
USER_AGENT = "Mozilla/5.0 (compatible; TahlilchiBot/0.1; receipt check)"
ALLOWED_HOST_SUFFIX = "soliq.uz"
QR_PARAM_KEYS = {"t", "r", "c", "s"}

# Labels printed next to the receipt total on the tax portal page, strongest first.
TOTAL_LABELS = [
    re.compile(r"jami\s+to['ʻ‘’`]?lov|umumiy\s+summa|итого\s+к\s+оплате|жами\s+тўлов", re.IGNORECASE),
    re.compile(r"итого|jami|всего|жами|total", re.IGNORECASE),
]
# Rows about VAT also say "jami"/"итого"; never read the total from them.
VAT_WORDS = re.compile(r"qqs|ққс|ндс|vat", re.IGNORECASE)
_AMOUNT = re.compile(r"\d[\d\s .,]*")


@dataclass(frozen=True)
class FetchResult:
    total: int | None          # None: page unreachable or not parseable
    reason: str | None = None  # why total is None: unreachable | not_parsed | http_<code>
    fetched_at: float = 0.0


# --- QR -> URL ----------------------------------------------------------------

def _host_allowed(host: str | None) -> bool:
    host = (host or "").lower().rstrip(".")
    return host == ALLOWED_HOST_SUFFIX or host.endswith("." + ALLOWED_HOST_SUFFIX)


def portal_url(qr_raw: str | None) -> str | None:
    """Tax portal URL for a QR string, or None if it doesn't point to soliq.uz.

    Accepts a full URL, or a bare parameter string like "t=...&r=...&c=...&s=...".
    """
    if not qr_raw:
        return None
    raw = qr_raw.strip()
    if raw.lower().startswith(("http://", "https://")):
        parts = urlsplit(raw)
        if not _host_allowed(parts.hostname):
            return None
        # Always fetch over HTTPS.
        return raw if parts.scheme == "https" else "https://" + raw.split("://", 1)[1]
    params = dict(parse_qsl(raw.lstrip("?")))
    if QR_PARAM_KEYS <= params.keys():
        return f"{DEFAULT_CHECK_URL}?{urlencode({k: params[k] for k in ('t', 'r', 'c', 's')})}"
    return None


# --- HTML -> total --------------------------------------------------------------

def parse_amount(text: str) -> int | None:
    """'125 000,00' / '125.000' / '125,000.00' / '125000' -> 125000 (integer so'm)."""
    s = text.replace(" ", " ").strip()
    s = re.sub(r"[.,]\d{2}$", "", s.replace(" ", ""))  # drop tiyin decimals
    digits = re.sub(r"[.,]", "", s)
    return int(digits) if digits.isdigit() else None


def _amount_in(text: str) -> int | None:
    for match in _AMOUNT.finditer(text):
        value = parse_amount(match.group())
        if value is not None:
            return value
    return None


def parse_total(html: str) -> int | None:
    """Find the receipt total on the tax portal page, or None if not found."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])] for tr in soup.find_all("tr")]
    lines = soup.get_text("\n", strip=True).splitlines()

    for label in TOTAL_LABELS:
        # 1. Table rows: <tr><td>Jami to'lov</td><td>125 000,00</td></tr>
        for cells in rows:
            for i, cell in enumerate(cells):
                m = label.search(cell)
                if not m or VAT_WORDS.search(cell):
                    continue
                for candidate in (cell[m.end():], *cells[i + 1:]):
                    amount = _amount_in(candidate)
                    if amount is not None:
                        return amount
        # 2. Plain text: "Jami to'lov: 125 000,00" (value on the same or the next line)
        for n, line in enumerate(lines):
            m = label.search(line)
            if not m or VAT_WORDS.search(line):
                continue
            for candidate in (line[m.end():], *lines[n + 1: n + 2]):
                amount = _amount_in(candidate)
                if amount is not None:
                    return amount
    return None


# --- fetching -----------------------------------------------------------------

class _RateLimiter:
    def __init__(self, interval: float) -> None:
        self._interval = interval
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        async with self._lock:
            delay = self._last + self._interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


_limiter = _RateLimiter(MIN_INTERVAL_S)
_cache: dict[str, FetchResult] = {}


def clear_cache() -> None:
    _cache.clear()


def _cached(qr_raw: str) -> FetchResult | None:
    hit = _cache.get(qr_raw)
    if hit is None:
        return None
    if hit.reason in ("unreachable",) or (hit.reason or "").startswith("http_5"):
        if time.monotonic() - hit.fetched_at > FAILED_FETCH_RETRY_S:
            _cache.pop(qr_raw, None)
            return None
    return hit


def _remember(qr_raw: str, result: FetchResult) -> FetchResult:
    if len(_cache) >= CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[qr_raw] = result
    return result


async def fetch_portal_total(
    qr_raw: str, url: str, *, client: httpx.AsyncClient | None = None
) -> FetchResult:
    """Fetch the tax portal page once per QR and parse the total."""
    if (hit := _cached(qr_raw)) is not None:
        return hit

    await _limiter.wait()
    own_client = client is None
    client = client or httpx.AsyncClient(
        timeout=FETCH_TIMEOUT_S, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )
    try:
        resp = await client.get(url)
    except httpx.HTTPError as exc:
        log.warning("fiscal fetch failed: %s", type(exc).__name__)
        return _remember(qr_raw, FetchResult(None, "unreachable", time.monotonic()))
    finally:
        if own_client:
            await client.aclose()

    if resp.status_code != 200:
        log.warning("fiscal fetch HTTP %s", resp.status_code)
        return _remember(qr_raw, FetchResult(None, f"http_{resp.status_code}", time.monotonic()))
    total = parse_total(resp.text)
    if total is None:
        log.info("fiscal page fetched but total not found (JavaScript page or new layout)")
        return _remember(qr_raw, FetchResult(None, "not_parsed", time.monotonic()))
    return _remember(qr_raw, FetchResult(total, None, time.monotonic()))


# --- status -------------------------------------------------------------------

def status_for(receipt_total: int | None, fiscal_total: int | None) -> FiscalStatus:
    if fiscal_total is None or receipt_total is None:
        return FiscalStatus.QR_UNVERIFIED
    if abs(fiscal_total - receipt_total) <= MONEY_TOLERANCE:
        return FiscalStatus.VERIFIED
    return FiscalStatus.MISMATCH


# ofd.soliq.uz shows a receipt only for about 48 hours after the purchase (checked 03.12.2026).
PORTAL_RETENTION = timedelta(hours=48)


def portal_expired(purchased_at: datetime | None, now: datetime | None = None) -> bool:
    """True when the purchase time printed on the receipt is older than the portal keeps receipts."""
    if purchased_at is None:
        return False
    if purchased_at.tzinfo is None:
        purchased_at = purchased_at.replace(tzinfo=timezone(timedelta(hours=5)))
    return (now or datetime.now(timezone.utc)) - purchased_at > PORTAL_RETENTION


def user_fiscal_answer(receipt: Receipt, fiscal: FiscalResult, matches: bool) -> tuple[FiscalResult, list[Flag]]:
    """The user opened the soliq.uz link and said whether its total matches the receipt."""
    if matches:
        return fiscal.model_copy(update={"status": FiscalStatus.VERIFIED, "fiscal_total": receipt.total}), []
    flag = Flag(type=FlagType.FISCAL, detail={"reason": "mismatch", "user_reported": True,
                                              "receipt_total": receipt.total})
    return fiscal.model_copy(update={"status": FiscalStatus.MISMATCH, "fiscal_total": None}), [flag]


def fiscal_flags(receipt: Receipt, fiscal: FiscalResult) -> list[Flag]:
    """Flags for a fiscal result. Card slips are not fiscal receipts: no `no_qr` flag."""
    if fiscal.status is FiscalStatus.NO_QR and receipt.receipt_kind != "card_slip":
        return [Flag(type=FlagType.FISCAL, detail={"reason": "no_qr"})]
    if fiscal.status is FiscalStatus.MISMATCH and fiscal.fiscal_total is None:
        return [Flag(type=FlagType.FISCAL, detail={"reason": "mismatch", "user_reported": True,
                                                  "receipt_total": receipt.total})]
    if fiscal.status is FiscalStatus.MISMATCH:
        return [Flag(type=FlagType.FISCAL, detail={
            "reason": "mismatch",
            "receipt_total": receipt.total,
            "fiscal_total": fiscal.fiscal_total,
            "diff": (receipt.total or 0) - (fiscal.fiscal_total or 0),
        })]
    return []


async def check_fiscal(
    qr_raw: str | None, receipt: Receipt, *, client: httpx.AsyncClient | None = None, fetch: bool = True,
) -> tuple[FiscalResult, list[Flag]]:
    """Run the fiscal check for one receipt. Never raises.

    With fetch=False only the portal link is built; the user confirms the total (user_fiscal_answer).
    """
    if not qr_raw:
        result = FiscalResult(status=FiscalStatus.NO_QR)
        return result, fiscal_flags(receipt, result)

    url = portal_url(qr_raw)
    if url is None:
        # A QR that is not a tax portal link (e.g. a shop loyalty code).
        return FiscalResult(status=FiscalStatus.QR_UNVERIFIED), []

    if not fetch:
        return FiscalResult(status=FiscalStatus.QR_UNVERIFIED, url=url), []

    try:
        fetched = await fetch_portal_total(qr_raw, url, client=client)
    except Exception:  # never let the fiscal check break the receipt
        log.exception("fiscal check crashed")
        fetched = FetchResult(None, "error")

    result = FiscalResult(
        status=status_for(receipt.total, fetched.total),
        fiscal_total=fetched.total,
        url=url,
    )
    return result, fiscal_flags(receipt, result)
