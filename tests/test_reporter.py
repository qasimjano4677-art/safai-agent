"""Agent 1 (Reporter), image_utils and geo. No network, no keys."""
from __future__ import annotations

import base64
import io
from fractions import Fraction

import piexif
import pytest
from PIL import Image

from agents import reporter
from core import llm_gateway
from core.exceptions import InvalidImageError, LLMResponseFormatError
from core.schemas import GeoLocation, LocationSource, Severity, WasteType
from services import geo, image_utils
from tests.conftest import llm, make_image

WASTE = {"is_waste": True, "confidence": 0.92, "waste_types": ["household_garbage", "plastic_litter"],
         "primary_type": "household_garbage", "severity": "high",
         "estimated_volume": "about one loader rickshaw", "hazards": ["on the road"],
         "description": "Garbage heap by a wall.", "rejection_reason": None}
SELFIE = {"is_waste": False, "confidence": 0.97, "waste_types": [], "primary_type": "other",
          "severity": "low", "estimated_volume": "a few items", "hazards": [],
          "description": "A person.", "rejection_reason": "The photo shows a person."}
NOMINATIM_REVERSE = {"display_name": "Jinnah Colony, Faisalabad, Punjab, Pakistan",
                     "address": {"suburb": "Jinnah Colony", "city": "Faisalabad",
                                 "state_district": "Faisalabad District", "state": "Punjab"}}


class FakeResp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(str(self.status_code))


def _gps_exif(lat: float, lon: float) -> bytes:
    def dms(v):
        v = abs(v)
        d = int(v)
        m = int((v - d) * 60)
        s = Fraction((v - d - m / 60) * 3600).limit_denominator(1000)
        return ((d, 1), (m, 1), (s.numerator, s.denominator))

    gps = {piexif.GPSIFD.GPSLatitudeRef: b"N" if lat >= 0 else b"S",
           piexif.GPSIFD.GPSLatitude: dms(lat),
           piexif.GPSIFD.GPSLongitudeRef: b"E" if lon >= 0 else b"W",
           piexif.GPSIFD.GPSLongitude: dms(lon)}
    return piexif.dump({"0th": {}, "Exif": {}, "GPS": gps, "1st": {}, "thumbnail": None})


@pytest.fixture
def fake_ai(monkeypatch):
    holder = {"payload": WASTE, "calls": 0}

    def fake(image_bytes, mime_type, prompt, system=None, **kw):
        holder["calls"] += 1
        return llm(holder["payload"])

    monkeypatch.setattr(llm_gateway, "analyze_image", fake)
    return holder


@pytest.fixture
def fake_nominatim(monkeypatch):
    calls = []
    monkeypatch.setattr(geo, "_throttle", lambda: None)

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(url)
        if url.endswith("/reverse"):
            return FakeResp(NOMINATIM_REVERSE)
        return FakeResp([{"lat": "31.4200", "lon": "73.0800", **NOMINATIM_REVERSE}])

    monkeypatch.setattr(geo.requests, "get", fake_get)
    return calls


def test_valid_waste_report(fake_ai, fake_nominatim):
    loc = GeoLocation(lat=31.418, lon=73.079, source=LocationSource.BROWSER)
    r = reporter.analyze_photo(make_image(), "a.jpg", browser_location=loc)
    assert r.is_waste and r.primary_type == WasteType.HOUSEHOLD_GARBAGE
    assert r.waste_types[0] == WasteType.HOUSEHOLD_GARBAGE and r.severity == Severity.HIGH
    assert r.llm_provider == "gemini" and len(r.image_sha256) == 64
    assert r.location.district == "Faisalabad" and r.location.area == "Jinnah Colony"


def test_selfie_rejected_without_geocoding(fake_ai, fake_nominatim):
    fake_ai["payload"] = SELFIE
    r = reporter.analyze_photo(make_image(), "s.jpg", manual_address="Lahore")
    assert not r.is_waste and r.waste_types == [] and r.rejection_reason
    assert r.location is None and fake_nominatim == []


def test_synonyms_unknown_and_duplicates():
    data = {**WASTE, "waste_types": ["Kachra", "trash", "unicorn", "nala"], "primary_type": "drain"}
    r = reporter._to_report(data, "x", "groq")
    assert r.primary_type == WasteType.CLOGGED_DRAIN and r.waste_types[0] == WasteType.CLOGGED_DRAIN
    assert r.waste_types.count(WasteType.HOUSEHOLD_GARBAGE) == 1 and WasteType.OTHER in r.waste_types


def test_severity_floor_and_volume():
    r = reporter._to_report({**WASTE, "primary_type": "medical_waste", "severity": "low",
                             "estimated_volume": "a small truck load"}, "x", "g")
    assert r.severity == Severity.HIGH and r.estimated_volume == "about one small truck"


def test_confidence_clamp_and_bad_json(fake_ai):
    assert reporter._to_report({**WASTE, "confidence": 7}, "x", "g").confidence == 1.0
    assert reporter._to_report({**WASTE, "confidence": "??"}, "x", "g").confidence == 0.5
    fake_ai["payload"] = "not json at all"
    with pytest.raises(LLMResponseFormatError):
        reporter.analyze_photo(make_image(), "a.jpg")
    with pytest.raises(LLMResponseFormatError):
        reporter._to_report({"foo": 1}, "x", "g")


def test_exif_location_wins(fake_ai, fake_nominatim):
    img = make_image(exif=_gps_exif(31.5, 74.3))
    browser = GeoLocation(lat=1, lon=1, source=LocationSource.BROWSER)
    r = reporter.analyze_photo(img, "a.jpg", browser_location=browser, manual_address="x")
    assert r.location.source == LocationSource.EXIF and abs(r.location.lat - 31.5) < 1e-3


def test_manual_address_and_not_found(fake_ai, monkeypatch, fake_nominatim):
    r = reporter.analyze_photo(make_image(), "a.jpg", manual_address="Jinnah Park Faisalabad")
    assert r.location.source == LocationSource.MANUAL and r.location.city == "Faisalabad"
    monkeypatch.setattr(geo.requests, "get", lambda *a, **k: FakeResp([]))
    geo.reset_geo_caches()
    r2 = reporter.analyze_photo(make_image(color=(1, 2, 3)), "b.jpg", manual_address="nowhere-xyz")
    assert r2.location is None


def test_no_location_at_all(fake_ai):
    assert reporter.analyze_photo(make_image(), "a.jpg").location is None


def test_nominatim_error_returns_coordinates(monkeypatch):
    import requests

    monkeypatch.setattr(geo, "_throttle", lambda: None)
    monkeypatch.setattr(geo.requests, "get", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError()))
    loc = geo.reverse_geocode(31.4, 73.0, LocationSource.BROWSER)
    assert loc.lat == 31.4 and loc.address is None


@pytest.mark.parametrize("data", [b"", b"x" * (image_utils.MAX_UPLOAD_BYTES + 1), b"hello text"])
def test_validate_image_rejects(data):
    with pytest.raises(InvalidImageError):
        image_utils.validate_image(data)


def test_validate_image_small_and_png():
    with pytest.raises(InvalidImageError):
        image_utils.validate_image(make_image(100, 100))
    assert image_utils.validate_image(make_image(fmt="PNG")) == "image/png"


def test_exif_gps_conversion():
    lat, lon = image_utils.extract_exif_gps(make_image(exif=_gps_exif(-33.8688, -151.2093)))
    assert abs(lat + 33.8688) < 1e-3 and abs(lon + 151.2093) < 1e-3
    assert image_utils.extract_exif_gps(make_image()) is None


def test_prepare_for_llm_strips_exif_and_resizes():
    data, mime = image_utils.prepare_for_llm(make_image(3000, 2000, exif=_gps_exif(31.5, 74.3)))
    img = Image.open(io.BytesIO(data))
    assert mime == "image/jpeg" and img.format == "JPEG" and max(img.size) <= 1280
    assert image_utils.extract_exif_gps(data) is None


def test_normalize_district():
    assert geo.normalize_district("Lyallpur") == "Faisalabad"
    assert geo.normalize_district("faisalabad district") == "Faisalabad"
    assert geo.normalize_district("D.G. Khan") == "Dera Ghazi Khan"
    assert geo.normalize_district("Atlantis") is None and len(geo.PUNJAB_DISTRICTS) == 41


def test_rate_limiter_waits(monkeypatch):
    sleeps = []
    clock = iter([100.0, 100.0, 100.2, 100.2])
    monkeypatch.setattr(geo.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(geo.time, "sleep", lambda s: sleeps.append(s))
    geo._last_call[0] = 0.0
    geo._throttle()
    geo._throttle()
    assert len(sleeps) == 1 and 0.7 < sleeps[0] <= 0.8


def test_verify_cleanup(monkeypatch):
    seen = {}

    def fake(image_bytes, mime_type, prompt, system=None, **kw):
        seen["size"] = Image.open(io.BytesIO(image_bytes)).size
        return llm({"same_place": True, "is_clean": "true", "confidence": 0.8, "reason": "Heap removed."})

    monkeypatch.setattr(llm_gateway, "analyze_image", fake)
    before = base64.b64encode(image_utils.prepare_for_llm(make_image())[0]).decode()
    check = reporter.verify_cleanup(before, make_image(color=(200, 200, 200)))
    assert check.same_place and check.is_clean and check.confidence == 0.8
    assert seen["size"][0] > seen["size"][1]  # side-by-side image
    with pytest.raises(InvalidImageError):
        reporter.verify_cleanup("", make_image())


def test_district_from_display_name_when_fields_unclear():
    data = {"display_name": "Susan Road, Madina Town, Faisalabad, Punjab, 38000, Pakistan",
            "address": {"suburb": "Madina Town", "county": "Faisalabad Sadar Tehsil", "state": "Punjab"}}
    loc = geo._build(31.41, 73.11, LocationSource.MANUAL, data)
    assert loc.district == "Faisalabad"
    division = {"address": {"state_district": "Lahore Division"}, "display_name": "x"}
    assert geo._build(31.5, 74.3, LocationSource.MANUAL, division).district == "Lahore"
