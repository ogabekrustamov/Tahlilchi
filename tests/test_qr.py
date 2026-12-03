import io

import pytest
import qrcode
from PIL import Image, ImageDraw, ImageFilter

from core import qr
from core.qr import decode_qr, has_strong_decoder

# Real thermal-paper photos need zxing-cpp or zbar; OpenCV alone reads few of them.
# Skip (not fail) on a machine that has neither, so `pytest` passes on a clean install.
needs_strong_decoder = pytest.mark.skipif(
    not has_strong_decoder(), reason="needs zxing-cpp (pip) or the zbar system library"
)
needs_zbar = pytest.mark.skipif(qr.pyzbar is None, reason="zbar system library not installed")
needs_zxing = pytest.mark.skipif(qr.zxingcpp is None, reason="zxing-cpp not installed")

URL = "https://ofd.soliq.uz/check?t=UZ191211502853&r=1234&c=20261201182000&s=461742151431"


def _receipt_with_qr(data=URL, scale=1.0, blur=0.0, rotate=0, contrast_low=False) -> bytes:
    page = Image.new("RGB", (900, 1600), "white")
    draw = ImageDraw.Draw(page)
    for y in range(80, 900, 40):
        draw.text((60, y), "Sut 1l      2 x 12 000      24 000", fill="black")
    code = qrcode.make(data, box_size=6, border=2).convert("RGB")
    if scale != 1.0:
        code = code.resize((int(code.width * scale), int(code.height * scale)))
    page.paste(code, (250, 1000))
    if contrast_low:
        page = page.point(lambda p: 110 + p // 4)  # grey on grey, like a faded thermal print
    if blur:
        page = page.filter(ImageFilter.GaussianBlur(blur))
    if rotate:
        page = page.rotate(rotate, expand=True, fillcolor="white")
    buf = io.BytesIO()
    page.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


@pytest.mark.parametrize("kwargs", [
    {},
    {"scale": 0.7},
    {"blur": 1.0},
    {"rotate": 90},
    {"contrast_low": True},
])
def test_decodes_receipt_qr(kwargs):
    assert decode_qr(_receipt_with_qr(**kwargs)) == URL


def test_no_qr_returns_none():
    buf = io.BytesIO()
    Image.new("RGB", (600, 800), "white").save(buf, format="JPEG")
    assert decode_qr(buf.getvalue()) is None


def test_garbage_bytes_return_none():
    assert decode_qr(b"not an image") is None


def test_opencv_fallback_when_pyzbar_missing(monkeypatch):
    monkeypatch.setattr(qr, "pyzbar", None)
    assert decode_qr(_receipt_with_qr()) == URL


FIXTURES = __import__("pathlib").Path(__file__).parent / "fixtures"


@needs_strong_decoder
@pytest.mark.parametrize("fixture,expected_prefix", [
    ("001_autodriver", "https://ofd.soliq.uz/check?t=YZ231006043577"),
    ("002_era", "https://ofd.soliq.uz/check?t=VG544170048028"),
])
def test_real_receipt_qr(fixture, expected_prefix):
    assert decode_qr((FIXTURES / fixture / "image.jpg").read_bytes()).startswith(expected_prefix)


@needs_zxing
@pytest.mark.parametrize("fixture,expected_prefix", [
    # 015: read since zxing-cpp was added; 006: curled and shadowed, read only by
    # locating the QR, cropping it and adaptive-thresholding the crop.
    ("015_era_photo2", "https://ofd.soliq.uz/check?t=VG544170048028&r=3072"),
    ("006_marxamat_levodeks", "https://ofd.soliq.uz/check?t=VG544170043529&r=6253"),
])
def test_hard_real_receipt_qr(fixture, expected_prefix):
    assert decode_qr((FIXTURES / fixture / "image.jpg").read_bytes()).startswith(expected_prefix)


@needs_zbar
def test_zbar_decodes_real_receipt(monkeypatch):
    monkeypatch.setattr(qr, "zxingcpp", None)
    assert decode_qr((FIXTURES / "002_era" / "image.jpg").read_bytes()).startswith(
        "https://ofd.soliq.uz/check?t=VG544170048028"
    )


@needs_zxing
def test_zxing_decodes_without_zbar(monkeypatch):
    monkeypatch.setattr(qr, "pyzbar", None)
    assert decode_qr((FIXTURES / "002_era" / "image.jpg").read_bytes()).startswith(
        "https://ofd.soliq.uz/check?t=VG544170048028"
    )


@needs_zxing
def test_fixture_qr_decode_rate():
    """Regression guard for the whole labeled set: 10 of 15 photos on 03.12.2026 (was 8)."""
    import json

    decoded = 0
    for d in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
        expected = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        if not expected.get("has_qr"):
            continue
        got = decode_qr((d / "image.jpg").read_bytes()) or ""
        decoded += qr.FISCAL_MARKER in got and (expected.get("fiscal_module") or "") in got
    assert decoded >= 10


def test_time_budget_stops_early():
    import time

    start = time.monotonic()
    buf = io.BytesIO()
    Image.new("RGB", (2000, 2600), "white").save(buf, format="JPEG")
    assert decode_qr(buf.getvalue(), time_budget_s=0.0) is None
    assert time.monotonic() - start < 2


def test_shadowed_qr_decodes():
    """A dark shadow over half the code, like a hand over the receipt."""
    page = Image.open(io.BytesIO(_receipt_with_qr())).convert("L")
    shadow = Image.new("L", page.size, 255)
    ImageDraw.Draw(shadow).rectangle((0, 1150, page.width, page.height), fill=120)
    page = Image.composite(page, page.point(lambda p: p * 45 // 100), shadow.point(lambda p: 255 if p > 128 else 0))
    buf = io.BytesIO()
    page.convert("RGB").save(buf, format="JPEG", quality=85)
    assert decode_qr(buf.getvalue()) == URL


def test_fiscal_qr_preferred_over_promo_qr():
    page = Image.new("RGB", (900, 1800), "white")
    page.paste(qrcode.make("https://krzn.uz/goshtchek", box_size=6).convert("RGB"), (100, 80))
    page.paste(qrcode.make(URL, box_size=6, border=2).convert("RGB"), (250, 1100))
    buf = io.BytesIO()
    page.save(buf, format="JPEG", quality=90)
    assert decode_qr(buf.getvalue()) == URL


def test_build_soliq_url_matches_real_qr():
    from datetime import datetime

    from core.qr import build_soliq_url

    # Fixture 001: printed FM, receipt #037504, 27-11-26 9:31:11, FB.
    url = build_soliq_url("YZ231006043577", "#037504", datetime(2026, 11, 27, 9, 31, 11), "510451924966")
    assert url == "https://ofd.soliq.uz/check?t=YZ231006043577&r=37504&c=20261127093111&s=510451924966"
    assert build_soliq_url(None, "1", datetime(2026, 1, 1), "2") is None
