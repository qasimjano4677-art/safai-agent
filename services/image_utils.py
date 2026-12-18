"""Image helpers: validation, EXIF GPS, resizing for the LLM, thumbnails, hashing."""
from __future__ import annotations

import base64
import hashlib
import io
import logging
from typing import Optional

from PIL import Image, ImageOps, UnidentifiedImageError

from core.exceptions import InvalidImageError

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MIN_SIDE_PX = 200
MAX_LLM_BYTES = int(3.5 * 1024 * 1024)
_GPS_IFD = 0x8825
_MIMES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
          "HEIF": "image/heic", "HEIC": "image/heic", "MPO": "image/jpeg"}

try:  # Optional: iPhone HEIC photos.
    from pillow_heif import register_heif_opener

    register_heif_opener()
    _HEIC_OK = True
except Exception:  # noqa: BLE001 - optional dependency
    _HEIC_OK = False


def _open(image_bytes: bytes) -> Image.Image:
    """Open image bytes with Pillow (raises Pillow errors)."""
    return Image.open(io.BytesIO(image_bytes))


def validate_image(image_bytes: bytes) -> str:
    """Check the upload is a usable photo.

    Args:
        image_bytes: Raw uploaded bytes.

    Returns:
        The MIME type, e.g. "image/jpeg".

    Raises:
        InvalidImageError: Empty, too large, not an image, unsupported or too small.
    """
    if not image_bytes:
        raise InvalidImageError("empty upload")
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise InvalidImageError(f"upload is {len(image_bytes)} bytes")
    try:
        _open(image_bytes).verify()
        img = _open(image_bytes)  # verify() invalidates the object; reopen
        fmt = (img.format or "").upper()
        width, height = img.size
    except Image.DecompressionBombError as exc:
        raise InvalidImageError("decompression bomb") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise InvalidImageError(f"not an image: {exc}") from exc
    mime = _MIMES.get(fmt)
    if mime is None or (mime == "image/heic" and not _HEIC_OK):
        raise InvalidImageError(f"unsupported format {fmt}")
    if min(width, height) < MIN_SIDE_PX:
        raise InvalidImageError(
            f"image {width}x{height} too small",
            user_message="Photo is too small. Please upload a clearer photo.",
        )
    return mime


def _to_degrees(values: object) -> float:
    """Convert EXIF (degrees, minutes, seconds) rationals to decimal degrees."""
    d, m, s = (float(v) for v in values)  # type: ignore[union-attr]
    return d + m / 60.0 + s / 3600.0


def extract_exif_gps(image_bytes: bytes) -> Optional[tuple[float, float]]:
    """Read GPS coordinates from the photo's EXIF data.

    Returns:
        (lat, lon) in decimal degrees, or None when missing or malformed. Never raises.
    """
    try:
        gps = _open(image_bytes).getexif().get_ifd(_GPS_IFD)
        if not gps or not all(tag in gps for tag in (1, 2, 3, 4)):
            return None
        lat = _to_degrees(gps[2])
        lon = _to_degrees(gps[4])
        if str(gps[1]).upper().startswith("S"):
            lat = -lat
        if str(gps[3]).upper().startswith("W"):
            lon = -lon
    except Exception:  # noqa: BLE001 - any malformed EXIF means "no GPS"
        return None
    if (lat == 0 and lon == 0) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if not (23.5 <= lat <= 37.5 and 60.5 <= lon <= 77.5):
        logger.warning("EXIF GPS is outside Pakistan; keeping it.")
    return round(lat, 6), round(lon, 6)


def _clean_rgb(image_bytes: bytes, max_side: int) -> Image.Image:
    """Rotate per EXIF, convert to RGB and shrink so the longest side <= max_side."""
    img = ImageOps.exif_transpose(_open(image_bytes))
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side), Image.LANCZOS)
    return img


def _jpeg(img: Image.Image, quality: int) -> bytes:
    """Encode as JPEG with no EXIF (strips GPS and phone model)."""
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def prepare_for_llm(image_bytes: bytes, max_side: int = 1280, quality: int = 85) -> tuple[bytes, str]:
    """Resize and re-encode a photo for the vision model.

    Returns:
        (jpeg_bytes, "image/jpeg"), under ~3.5 MB, without EXIF.

    Raises:
        InvalidImageError: If the bytes cannot be decoded.
    """
    try:
        img = _clean_rgb(image_bytes, max_side)
    except Exception as exc:  # noqa: BLE001
        raise InvalidImageError(f"cannot decode image: {exc}") from exc
    data = _jpeg(img, quality)
    while len(data) > MAX_LLM_BYTES and quality > 45:
        quality -= 10
        data = _jpeg(img, quality)
    return data, "image/jpeg"


def make_thumbnail_b64(image_bytes: bytes, max_side: int = 480) -> str:
    """Small privacy-clean JPEG thumbnail as a base64 string (no data: prefix)."""
    img = _clean_rgb(image_bytes, max_side)
    return base64.b64encode(_jpeg(img, 70)).decode("ascii")


def sha256_of(image_bytes: bytes) -> str:
    """Hex SHA-256 of the original bytes (used for exact-duplicate detection)."""
    return hashlib.sha256(image_bytes).hexdigest()
