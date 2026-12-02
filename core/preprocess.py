"""Image preprocessing (F2): EXIF rotation, resize, JPEG re-encode, hash."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

try:  # iPhone HEIC photos sent as files
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:
    pass

MAX_SIDE = 1500
JPEG_QUALITY = 85


class InvalidImageError(ValueError):
    """The bytes are not an image Pillow can read."""


@dataclass(frozen=True)
class PreparedImage:
    jpeg_bytes: bytes
    sha256: str  # hash of the ORIGINAL bytes, used for dedup
    width: int
    height: int


def image_hash(original: bytes) -> str:
    return hashlib.sha256(original).hexdigest()


def prepare_image(original: bytes) -> PreparedImage:
    """Return an upright, resized JPEG plus the SHA-256 of the original bytes."""
    try:
        img = Image.open(io.BytesIO(original))
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise InvalidImageError("not a readable image") from exc

    img = ImageOps.exif_transpose(img)  # fixes sideways phone photos
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return PreparedImage(
        jpeg_bytes=out.getvalue(),
        sha256=image_hash(original),
        width=img.width,
        height=img.height,
    )
