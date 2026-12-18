"""Small shared helpers. CONTRACT FILE, do not edit."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

PK_TZ = ZoneInfo("Asia/Karachi")
_PHONE_RE = re.compile(r"^03\d{9}$")


def now_utc() -> datetime:
    """Current time, timezone-aware UTC."""
    return datetime.now(timezone.utc)


def to_pk_time(dt: datetime) -> datetime:
    """Convert an aware datetime to Pakistan time for display."""
    return dt.astimezone(PK_TZ)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance in metres between two lat/lon points."""
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def normalize_pk_phone(raw: str) -> str:
    """Turn '+92 300-1234567', '923001234567' or '3001234567' into '03001234567'.

    Raises ValueError with a user-friendly message if it is not a Pakistani mobile number.
    """
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0092"):
        digits = "0" + digits[4:]
    elif digits.startswith("92"):
        digits = "0" + digits[2:]
    elif digits.startswith("3") and len(digits) == 10:
        digits = "0" + digits
    if not _PHONE_RE.match(digits):
        raise ValueError("Enter a Pakistani mobile number like 03001234567.")
    return digits


def mask_phone(phone: str) -> str:
    """'03001234567' -> '0300*****67' for logs and officer views."""
    return phone[:4] + "*****" + phone[-2:] if len(phone) >= 6 else "***"
