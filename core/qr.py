"""Fiscal QR decode (F3).

Order: pyzbar on the image, pyzbar on a grayscale + thresholded version,
then OpenCV QRCodeDetector. pyzbar needs the zbar system library
(apt: libzbar0, macOS: brew install zbar); if it is missing we fall back
to OpenCV only.
"""

from __future__ import annotations

import io
import logging

import numpy as np
from PIL import Image, ImageOps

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


def _pyzbar(img: Image.Image) -> str | None:
    if pyzbar is None:
        return None
    for symbol in pyzbar.decode(img, symbols=[ZBarSymbol.QRCODE]):
        if symbol.data:
            return symbol.data.decode("utf-8", errors="replace")
    return None


def _thresholded(img: Image.Image) -> Image.Image:
    gray = ImageOps.autocontrast(img.convert("L"))
    if cv2 is not None:
        arr = np.asarray(gray)
        binary = cv2.adaptiveThreshold(arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10)
        return Image.fromarray(binary)
    return gray.point(lambda p: 255 if p > 128 else 0)


def _opencv(img: Image.Image) -> str | None:
    if cv2 is None:
        return None
    arr = np.asarray(img.convert("RGB"))[:, :, ::-1]  # RGB -> BGR
    data, _, _ = cv2.QRCodeDetector().detectAndDecode(arr)
    return data or None


def decode_qr(image_bytes: bytes) -> str | None:
    """Return the raw QR string from a receipt image, or None."""
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
    except OSError:
        return None
    img = ImageOps.exif_transpose(img).convert("RGB")

    for attempt in (lambda: _pyzbar(img), lambda: _pyzbar(_thresholded(img)), lambda: _opencv(img)):
        try:
            data = attempt()
        except Exception:  # a decoder crash must never break the pipeline
            log.exception("QR decoder failed")
            data = None
        if data:
            return data.strip()
    return None
