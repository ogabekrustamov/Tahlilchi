import io

import pytest
import qrcode
from PIL import Image, ImageDraw, ImageFilter

from core import qr
from core.qr import decode_qr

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


@pytest.mark.parametrize("fixture,expected_prefix", [
    ("001_autodriver", "https://ofd.soliq.uz/check?t=YZ231006043577"),
    ("002_era", "https://ofd.soliq.uz/check?t=VG544170048028"),
])
def test_real_receipt_qr(fixture, expected_prefix):
    assert decode_qr((FIXTURES / fixture / "image.jpg").read_bytes()).startswith(expected_prefix)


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
