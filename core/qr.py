"""Fiscal QR decode (F3).

Order: pyzbar on the image, pyzbar on a grayscale + thresholded version,
then OpenCV QRCodeDetector, each at a few scales (thermal-print QR codes
on real phone photos often decode at only one size). pyzbar needs the zbar system library
(apt: libzbar0, macOS: brew install zbar); if it is missing we fall back
to OpenCV only.
"""

from __future__ import annotations

import io
import logging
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
    log.warning("pyzbar/zbar not available; QR decode uses OpenCV only")

try:
    import cv2
except ImportError:
    cv2 = None
    log.warning("opencv not available")


FISCAL_MARKER = "soliq.uz"  # fiscal QR links to ofd.soliq.uz; stores also print promo QRs


def _pyzbar(img: Image.Image) -> list[str]:
    if pyzbar is None:
        return []
    return [
        s.data.decode("utf-8", errors="replace")
        for s in pyzbar.decode(img, symbols=[ZBarSymbol.QRCODE])
        if s.data
    ]


def _thresholded(img: Image.Image) -> Image.Image:
    gray = ImageOps.autocontrast(img.convert("L"))
    if cv2 is not None:
        arr = np.asarray(gray)
        binary = cv2.adaptiveThreshold(arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10)
        return Image.fromarray(binary)
    return gray.point(lambda p: 255 if p > 128 else 0)


def _opencv(img: Image.Image) -> list[str]:
    if cv2 is None:
        return []
    arr = np.asarray(img.convert("RGB"))[:, :, ::-1]  # RGB -> BGR
    data, _, _ = cv2.QRCodeDetector().detectAndDecode(arr)
    return [data] if data else []


MAX_SIDE = 2400
SCALES = (1.0, 0.75, 0.6, 0.5, 0.4, 0.33)


def _scaled(img: Image.Image, scale: float) -> Image.Image:
    if scale == 1.0:
        return img
    return img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)


def decode_qr(image_bytes: bytes) -> str | None:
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

    attempts = []
    for scale in SCALES:
        attempts.append(lambda s=scale: _pyzbar(_scaled(img, s)))
        attempts.append(lambda s=scale: _pyzbar(_thresholded(_scaled(img, s))))
    for scale in SCALES:
        attempts.append(lambda s=scale: _opencv(_scaled(img, s)))

    first: str | None = None
    for attempt in attempts:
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
