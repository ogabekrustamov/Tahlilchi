"""Fiscal QR decode (F3).

Real receipt photos are hard: thermal paper curls, a hand or phone casts a
shadow across the code, and the QR is small in a 2-4k px photo. Decoding runs
in three stages and stops at the first fiscal (soliq.uz) QR:

1. Whole photo: zxing-cpp, then pyzbar.
2. Locate, then decode a crop: zxing-cpp and OpenCV also report *where* a QR
   is when they can't read it. Each found quadrilateral is
   perspective-corrected into a flat square and also cut out as a plain crop
   with a margin, resized to a few module sizes, shadow-normalised
   (divide by a blurred background) and adaptive-thresholded, then decoded again.
3. The older whole-photo passes: pyzbar on an adaptive threshold and at
   several scales, then OpenCV (single and multi QR) at several scales.
4. Give up within a time budget so a hopeless photo never blocks the bot;
   the pipeline then rebuilds the link from the printed fields
   (`build_soliq_url`).

Decoders are optional: zxing-cpp (pip wheel, no system library), pyzbar (needs
the zbar system library: apt libzbar0, brew zbar) and OpenCV. Whatever is
installed is used.
"""

from __future__ import annotations

import io
import logging
import time
from collections.abc import Callable, Iterator
from datetime import datetime

import numpy as np
from PIL import Image, ImageOps

try:  # iPhone HEIC photos sent as files
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:
    pass

log = logging.getLogger(__name__)

try:
    from pyzbar import pyzbar
    from pyzbar.pyzbar import ZBarSymbol
except ImportError:  # zbar shared library not installed
    pyzbar = None
    ZBarSymbol = None
    log.warning("pyzbar/zbar not available; QR decode uses zxing-cpp / OpenCV")

try:
    import zxingcpp
except ImportError:
    zxingcpp = None
    log.warning("zxing-cpp not available")

try:
    import cv2
except ImportError:
    cv2 = None
    log.warning("opencv not available")


FISCAL_MARKER = "soliq.uz"  # fiscal QR links to ofd.soliq.uz; stores also print promo QRs

MAX_SIDE = 2400
SCALES = (1.0, 0.75, 0.6, 0.5, 0.4, 0.33)
CROP_SIZES = (200, 250, 300, 400, 600)  # crop height in px after resizing
TIME_BUDGET_S = 6.0  # stop trying after this; the link is then rebuilt from printed fields


def has_strong_decoder() -> bool:
    """True if zxing-cpp or zbar is installed (OpenCV alone reads few real receipts)."""
    return zxingcpp is not None or pyzbar is not None


# --- decoders: each takes a PIL image and returns decoded strings -------------


def _zxing(img: Image.Image) -> list[str]:
    if zxingcpp is None:
        return []
    found = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode, try_rotate=True, try_downscale=True)
    return [r.text for r in found if r.text]


def _pyzbar(img: Image.Image) -> list[str]:
    if pyzbar is None:
        return []
    return [
        s.data.decode("utf-8", errors="replace")
        for s in pyzbar.decode(img, symbols=[ZBarSymbol.QRCODE])
        if s.data
    ]


def _opencv(img: Image.Image) -> list[str]:
    if cv2 is None:
        return []
    arr = np.asarray(img.convert("L"))
    detector = cv2.QRCodeDetector()
    ok, texts, _, _ = detector.detectAndDecodeMulti(arr)  # finds the fiscal QR next to a promo QR
    out = [t for t in texts if t] if ok else []
    if not out:
        data, _, _ = detector.detectAndDecode(arr)
        out = [data] if data else []
    return out


def _all_decoders(img: Image.Image) -> list[str]:
    return _zxing(img) + _pyzbar(img) + _opencv(img)


# --- image clean-up -----------------------------------------------------------


def _thresholded(img: Image.Image) -> Image.Image:
    gray = ImageOps.autocontrast(img.convert("L"))
    if cv2 is not None:
        arr = np.asarray(gray)
        binary = cv2.adaptiveThreshold(arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10)
        return Image.fromarray(binary)
    return gray.point(lambda p: 255 if p > 128 else 0)


def _scaled(img: Image.Image, scale: float) -> Image.Image:
    if scale == 1.0:
        return img
    return img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)


def _cleaned(gray: np.ndarray) -> Iterator[np.ndarray]:
    """The crop as is, with the shadow divided out, and adaptive-thresholded."""
    yield gray
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((5, 5), np.uint8)), 31)
    flat = cv2.divide(gray, background, scale=255)  # removes a hand or phone shadow
    yield flat
    for block in (31, 15, 51):
        yield cv2.adaptiveThreshold(flat, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 8)


# --- stage 2: locate the QR, then decode a corrected crop ---------------------


def _locate(gray: np.ndarray) -> list[np.ndarray]:
    """Corners (4x2, TL TR BR BL) of QR codes that were found but not read."""
    quads: list[np.ndarray] = []
    if zxingcpp is not None:
        try:
            found = zxingcpp.read_barcodes(
                gray, formats=zxingcpp.BarcodeFormat.QRCode, try_rotate=True, try_downscale=True, return_errors=True
            )
        except TypeError:  # zxing-cpp < 2.2 has no return_errors
            found = []
        for r in found:
            p = r.position
            quads.append(np.array(
                [[p.top_left.x, p.top_left.y], [p.top_right.x, p.top_right.y],
                 [p.bottom_right.x, p.bottom_right.y], [p.bottom_left.x, p.bottom_left.y]],
                np.float32,
            ))
    if cv2 is not None:
        ok, pts = cv2.QRCodeDetector().detectMulti(gray)
        if ok and pts is not None:
            quads.extend(q.reshape(4, 2).astype(np.float32) for q in pts)
    return quads


def _crops(gray: np.ndarray, quad: np.ndarray) -> Iterator[np.ndarray]:
    """A plain crop with a margin at several sizes, then a perspective-corrected square."""
    lo, hi = quad.min(axis=0), quad.max(axis=0)
    margin = (hi - lo).max() / 4
    x0, y0 = np.maximum(lo - margin, 0).astype(int)
    x1, y1 = np.minimum(hi + margin, [gray.shape[1], gray.shape[0]]).astype(int)
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0 or min(crop.shape) < 20:
        return
    for size in CROP_SIZES:
        f = size / crop.shape[0]
        yield cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
    # Perspective correction: map the four corners to a flat square with a quiet zone.
    side, quiet = 400, 40
    dst = np.array([[quiet, quiet], [side - quiet, quiet], [side - quiet, side - quiet], [quiet, side - quiet]], np.float32)
    matrix = cv2.getPerspectiveTransform(quad, dst)
    yield cv2.warpPerspective(gray, matrix, (side, side), flags=cv2.INTER_CUBIC, borderValue=255)


def _crop_attempts(img: Image.Image) -> Iterator[Callable[[], list[str]]]:
    if cv2 is None:
        return
    gray = np.asarray(img.convert("L"))
    for quad in _locate(gray)[:4]:
        for view in _crops(gray, quad):
            for cleaned in _cleaned(view):
                yield lambda a=cleaned: _all_decoders(Image.fromarray(a))


def decode_qr(image_bytes: bytes, time_budget_s: float = TIME_BUDGET_S) -> str | None:
    """Return the raw QR string from a receipt image, or None.

    Prefers the fiscal (soliq.uz) QR over promo QRs; falls back to the first
    QR found. Pass the original photo bytes when possible: more pixels.
    """
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
    except OSError:
        return None
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)

    def stages() -> Iterator[Callable[[], list[str]]]:
        # Cheapest and strongest first; the many-scale passes are slow on a 2400 px photo.
        yield lambda: _zxing(img)
        yield lambda: _pyzbar(img)
        yield from _crop_attempts(img)
        for scale in SCALES:
            yield lambda s=scale: _pyzbar(_thresholded(_scaled(img, s)))
            if scale != 1.0:
                yield lambda s=scale: _pyzbar(_scaled(img, s))
        for scale in SCALES:
            yield lambda s=scale: _opencv(_scaled(img, s))

    deadline = time.monotonic() + time_budget_s
    first: str | None = None
    for attempt in stages():
        if time.monotonic() > deadline:
            log.info("QR decode gave up after %.1fs", time_budget_s)
            break
        try:
            found = attempt()
        except Exception:  # a decoder crash must never break the pipeline
            log.exception("QR decoder failed")
            found = []
        for data in found:
            data = data.strip()
            if FISCAL_MARKER in data:
                return data
            first = first or data
    return first


def build_soliq_url(
    fiscal_module: str | None,
    receipt_number: str | None,
    purchased_at: datetime | None,
    fiscal_sign: str | None,
) -> str | None:
    """Rebuild the tax-portal link from fields printed on the receipt.

    Fallback for when the QR is torn or too blurry to decode. Real fiscal QRs
    have the form https://ofd.soliq.uz/check?t=<FM>&r=<receipt no>&c=<YYYYMMDDhhmmss>&s=<fiscal sign>.
    """
    if not (fiscal_module and receipt_number and purchased_at and fiscal_sign):
        return None
    fm = "".join(fiscal_module.split()).upper()
    r = str(int("".join(ch for ch in receipt_number if ch.isdigit()) or "0"))
    sign = "".join(ch for ch in fiscal_sign if ch.isdigit())
    if not fm or r == "0" or not sign:
        return None
    c = purchased_at.strftime("%Y%m%d%H%M%S")
    return f"https://ofd.soliq.uz/check?t={fm}&r={r}&c={c}&s={sign}"
