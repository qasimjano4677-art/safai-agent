"""Geocoding with OpenStreetMap Nominatim (free) and Punjab district names.

Nominatim policy: custom User-Agent, max 1 request per second, cache results.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from functools import lru_cache
from typing import Optional

import requests

from core.config import get_settings
from core.schemas import GeoLocation, LocationSource

logger = logging.getLogger(__name__)

NOMINATIM = "https://nominatim.openstreetmap.org"
HTTP_TIMEOUT_S = 10
MIN_INTERVAL_S = 1.0

PUNJAB_DISTRICTS: tuple[str, ...] = (
    "Attock", "Bahawalnagar", "Bahawalpur", "Bhakkar", "Chakwal", "Chiniot",
    "Dera Ghazi Khan", "Faisalabad", "Gujranwala", "Gujrat", "Hafizabad", "Jhang",
    "Jhelum", "Kasur", "Khanewal", "Khushab", "Kot Addu", "Lahore", "Layyah",
    "Lodhran", "Mandi Bahauddin", "Mianwali", "Multan", "Murree", "Muzaffargarh",
    "Nankana Sahib", "Narowal", "Okara", "Pakpattan", "Rahim Yar Khan", "Rajanpur",
    "Rawalpindi", "Sahiwal", "Sargodha", "Sheikhupura", "Sialkot", "Talagang",
    "Taunsa",  # verify
    "Toba Tek Singh", "Vehari", "Wazirabad",
)

_ALIASES = {
    "lyallpur": "Faisalabad", "fsd": "Faisalabad",
    "pindi": "Rawalpindi", "rawalpindi cantt": "Rawalpindi", "rwp": "Rawalpindi",
    "montgomery": "Sahiwal", "campbellpur": "Attock",
    "dg khan": "Dera Ghazi Khan", "d g khan": "Dera Ghazi Khan",
    "ry khan": "Rahim Yar Khan", "r y khan": "Rahim Yar Khan",
    "tt singh": "Toba Tek Singh", "t t singh": "Toba Tek Singh",
    "mb din": "Mandi Bahauddin", "m b din": "Mandi Bahauddin", "mandi bahaudin": "Mandi Bahauddin",
    "nankana": "Nankana Sahib", "sheikhupur": "Sheikhupura", "lhr": "Lahore",
    "gujranwala cantt": "Gujranwala", "lahore cantt": "Lahore",
}
_STRIP_WORDS = re.compile(r"\b(district|tehsil|division|city|cantonment)\b", re.IGNORECASE)
_CANON = {d.lower(): d for d in PUNJAB_DISTRICTS}

_rate_lock = threading.Lock()
_last_call = [0.0]


def normalize_district(name: Optional[str]) -> Optional[str]:
    """Map a free-text district name to its canonical Punjab district, or None."""
    if not name:
        return None
    text = _STRIP_WORDS.sub(" ", name)
    text = re.sub(r"[^a-zA-Z ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    if not text:
        return None
    return _CANON.get(text) or _ALIASES.get(text)


def _throttle() -> None:
    """Block until at least MIN_INTERVAL_S has passed since the last Nominatim call."""
    with _rate_lock:
        wait = MIN_INTERVAL_S - (time.monotonic() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.monotonic()


def _get(path: str, params: dict) -> Optional[object]:
    """GET a Nominatim endpoint as JSON; returns None on any failure."""
    _throttle()
    try:
        resp = requests.get(
            f"{NOMINATIM}/{path}",
            params=params,
            headers={"User-Agent": get_settings().nominatim_user_agent},
            timeout=HTTP_TIMEOUT_S,
        )
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Nominatim %s failed: %s", path, type(exc).__name__)
        return None


def _first(addr: dict, *keys: str) -> Optional[str]:
    """First non-empty address field among keys."""
    for key in keys:
        if addr.get(key):
            return str(addr[key])
    return None


def _build(lat: float, lon: float, source: LocationSource, data: Optional[dict]) -> GeoLocation:
    """Turn a Nominatim result into a GeoLocation (coordinates only if data is empty)."""
    if not data:
        return GeoLocation(lat=lat, lon=lon, source=source)
    addr = data.get("address") or {}
    district = None
    for key in ("county", "state_district", "district", "city", "town", "municipality", "city_district"):
        district = normalize_district(addr.get(key))
        if district:
            break
    if not district:  # last resort: any district name inside the full address text
        text = str(data.get("display_name") or "").lower()
        district = next((d for d in sorted(PUNJAB_DISTRICTS, key=len, reverse=True)
                         if re.search(rf"\b{re.escape(d.lower())}\b", text)), None)
    tehsil = _first(addr, "county", "municipality")
    return GeoLocation(
        lat=lat, lon=lon, source=source,
        address=data.get("display_name"),
        area=_first(addr, "suburb", "neighbourhood", "quarter", "residential", "village", "hamlet"),
        city=_first(addr, "city", "town", "village", "municipality"),
        district=district,
        tehsil=tehsil if tehsil and normalize_district(tehsil) != district else None,
    )


@lru_cache(maxsize=512)
def _reverse_cached(lat5: float, lon5: float) -> Optional[dict]:
    data = _get("reverse", {"format": "jsonv2", "lat": lat5, "lon": lon5, "zoom": 18,
                            "addressdetails": 1, "accept-language": "en"})
    return data if isinstance(data, dict) and "error" not in data else None


def reverse_geocode(lat: float, lon: float, source: LocationSource) -> GeoLocation:
    """Coordinates -> address. Never raises; on failure returns coordinates only."""
    data = _reverse_cached(round(lat, 5), round(lon, 5))
    return _build(lat, lon, source, data)


@lru_cache(maxsize=256)
def _search_cached(query: str) -> Optional[dict]:
    data = _get("search", {"q": query, "format": "jsonv2", "limit": 1, "addressdetails": 1,
                           "countrycodes": "pk", "accept-language": "en"})
    return data[0] if isinstance(data, list) and data else None


def forward_geocode(query: str) -> Optional[GeoLocation]:
    """Typed address/landmark -> GeoLocation (source=MANUAL), or None if not found."""
    q = re.sub(r"\s+", " ", (query or "")).strip()
    if not q:
        return None
    data = _search_cached(q)
    has_place = any(d.lower() in q.lower() for d in PUNJAB_DISTRICTS) or "punjab" in q.lower()
    if data is None and not has_place:
        data = _search_cached(f"{q}, Punjab, Pakistan")
    if data is None:
        return None
    try:
        lat, lon = float(data["lat"]), float(data["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    return _build(lat, lon, LocationSource.MANUAL, data)


def reset_geo_caches() -> None:
    """Clear caches and the rate-limit clock (tests)."""
    _reverse_cached.cache_clear()
    _search_cached.cache_clear()
    _last_call[0] = 0.0
