import io

import pytest
from PIL import Image

from core.preprocess import MAX_SIDE, InvalidImageError, image_hash, prepare_image


def _jpeg(width: int, height: int, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (width, height), "white")
    buf = io.BytesIO()
    if orientation is None:
        img.save(buf, format="JPEG")
    else:
        exif = Image.Exif()
        exif[0x0112] = orientation  # Orientation tag
        img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_resizes_long_side_to_max():
    prepared = prepare_image(_jpeg(3000, 1200))
    assert max(prepared.width, prepared.height) == MAX_SIDE
    assert prepared.width == MAX_SIDE


def test_small_image_is_not_upscaled():
    prepared = prepare_image(_jpeg(800, 600))
    assert (prepared.width, prepared.height) == (800, 600)


def test_exif_rotation_makes_sideways_photo_upright():
    # Stored landscape 1000x600 with "rotate 90" EXIF -> displayed portrait.
    prepared = prepare_image(_jpeg(1000, 600, orientation=6))
    assert (prepared.width, prepared.height) == (600, 1000)


def test_hash_is_of_original_bytes_and_stable():
    raw = _jpeg(500, 500)
    assert prepare_image(raw).sha256 == image_hash(raw)
    assert prepare_image(raw).sha256 == prepare_image(raw).sha256


def test_output_is_jpeg():
    png = io.BytesIO()
    Image.new("RGBA", (100, 100)).save(png, format="PNG")
    prepared = prepare_image(png.getvalue())
    assert Image.open(io.BytesIO(prepared.jpeg_bytes)).format == "JPEG"


def test_rejects_non_image():
    with pytest.raises(InvalidImageError):
        prepare_image(b"not an image")
