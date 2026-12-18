"""Fill the database with 12 realistic demo complaints so the map looks alive.

Usage (from the repo root):
    python -m scripts.seed_demo_data            # add demo data
    python -m scripts.seed_demo_data --reset    # SQLite only: wipe the local DB first

No AI calls and no emails are made.
"""
from __future__ import annotations

import argparse
import io
import os
import random
from datetime import timedelta

from PIL import Image, ImageDraw

from agents import tracker
from core.config import get_settings
from core.schemas import (CitizenInfo, ComplaintStatus, GeoLocation, LocationSource, Severity,
                          WasteReport, WasteType)
from core.utils import now_utc
from services import notify
from services.image_utils import sha256_of
from services.routing import category_for, find_department
from services.storage import get_repository
from services.submission import build_handoff

SPOTS = [  # (lat, lon, area, city, district, type, severity, status, hours_ago)
    (31.4180, 73.0790, "Jinnah Colony", "Faisalabad", "Faisalabad", WasteType.HOUSEHOLD_GARBAGE, Severity.HIGH, ComplaintStatus.FORWARDED, 3),
    (31.4307, 73.0866, "Peoples Colony", "Faisalabad", "Faisalabad", WasteType.CLOGGED_DRAIN, Severity.CRITICAL, ComplaintStatus.IN_PROGRESS, 20),
    (31.4045, 73.1105, "Madina Town", "Faisalabad", "Faisalabad", WasteType.OPEN_PLOT_DUMPING, Severity.MEDIUM, ComplaintStatus.FORWARDED, 60),
    (31.4504, 73.1350, "Gulberg", "Faisalabad", "Faisalabad", WasteType.OVERFLOWING_BIN, Severity.MEDIUM, ComplaintStatus.RESOLVED, 30),
    (31.3956, 73.0540, "Samanabad", "Faisalabad", "Faisalabad", WasteType.BURNING_WASTE, Severity.CRITICAL, ComplaintStatus.SUBMITTED, 1),
    (31.5204, 74.3587, "Model Town", "Lahore", "Lahore", WasteType.HOUSEHOLD_GARBAGE, Severity.HIGH, ComplaintStatus.FORWARDED, 52),
    (31.5497, 74.3436, "Gulberg III", "Lahore", "Lahore", WasteType.CONSTRUCTION_DEBRIS, Severity.MEDIUM, ComplaintStatus.IN_PROGRESS, 10),
    (31.4697, 74.2728, "Johar Town", "Lahore", "Lahore", WasteType.PLASTIC_LITTER, Severity.LOW, ComplaintStatus.RESOLVED, 70),
    (31.5820, 74.3294, "Shahdara", "Lahore", "Lahore", WasteType.DEAD_ANIMAL, Severity.HIGH, ComplaintStatus.FORWARDED, 5),
    (33.5973, 73.0479, "Satellite Town", "Rawalpindi", "Rawalpindi", WasteType.HOUSEHOLD_GARBAGE, Severity.MEDIUM, ComplaintStatus.FORWARDED, 49),
    (33.6250, 73.0710, "Raja Bazaar", "Rawalpindi", "Rawalpindi", WasteType.OVERFLOWING_BIN, Severity.HIGH, ComplaintStatus.SUBMITTED, 2),
    (33.5651, 73.0169, "Adiala Road", "Rawalpindi", "Rawalpindi", WasteType.MEDICAL_WASTE, Severity.CRITICAL, ComplaintStatus.IN_PROGRESS, 8),
]
PATH = {
    ComplaintStatus.SUBMITTED: [],
    ComplaintStatus.FORWARDED: [(ComplaintStatus.FORWARDED, "Emailed automatically to the department", "system")],
    ComplaintStatus.IN_PROGRESS: [(ComplaintStatus.FORWARDED, "Emailed automatically to the department", "system"),
                                  (ComplaintStatus.IN_PROGRESS, "Team dispatched", "officer")],
    ComplaintStatus.RESOLVED: [(ComplaintStatus.FORWARDED, "Emailed automatically to the department", "system"),
                               (ComplaintStatus.RESOLVED, "Cleanup verified by AI from an after photo", "ai")],
}


def _demo_photo(seed: int, label: str) -> bytes:
    """A simple generated 'photo' (brown heap on grey street) so thumbnails exist."""
    rnd = random.Random(seed)
    img = Image.new("RGB", (640, 480), (150, 150, 145))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 330, 640, 480], fill=(110, 105, 100))
    for _ in range(70):
        x, y, r = rnd.randint(150, 490), rnd.randint(250, 420), rnd.randint(10, 40)
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=rnd.choice([(92, 64, 51), (60, 120, 70), (200, 200, 210), (40, 40, 40), (180, 60, 60)]))
    d.text((12, 12), f"DEMO: {label}", fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _draft(report: WasteReport, citizen: CitizenInfo, tid: str):
    from agents.complaint import _build_facts, _template_draft
    from core.schemas import ComplaintDraft

    dept = find_department(report.location.district)
    cat = category_for(report.primary_type)
    subject, en, ur = _template_draft(_build_facts(report, citizen, tid, dept.name, cat), report.severity)
    return ComplaintDraft(tracking_id=tid, category=cat, subject=subject, body_en=en, body_ur=ur,
                          department=dept, handoff=build_handoff(subject, en, ur, dept, tid),
                          llm_provider="template")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="SQLite only: delete the local DB first")
    args = parser.parse_args()
    settings = get_settings()
    if args.reset:
        if settings.storage_backend != "sqlite":
            raise SystemExit("--reset only works with SQLite. Delete rows in the Supabase dashboard instead.")
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(settings.sqlite_path + suffix):
                os.remove(settings.sqlite_path + suffix)
    notify.send_message = lambda *a, **k: False  # no Telegram spam while seeding
    repo = get_repository()
    for i, (lat, lon, area, city, district, wtype, sev, status, hours) in enumerate(SPOTS):
        photo = _demo_photo(i, category_for(wtype))
        loc = GeoLocation(lat=lat, lon=lon, source=LocationSource.BROWSER, area=area, city=city,
                          district=district, address=f"{area}, {city}, Punjab, Pakistan")
        report = WasteReport(is_waste=True, confidence=0.9, waste_types=[wtype], primary_type=wtype,
                             severity=sev, estimated_volume="about one handcart",
                             hazards=["on the road"] if i % 2 else [],
                             description=f"Demo report: {category_for(wtype).lower()} in {area}.",
                             image_sha256=sha256_of(photo), location=loc, llm_provider="demo")
        citizen = CitizenInfo(name=f"Demo Citizen {i + 1}", phone=f"0300{1000000 + i:07d}")
        tid = tracker.new_tracking_id(district)
        c = tracker.create_complaint(tid, citizen, report, _draft(report, citizen, tid), photo)
        start = now_utc() - timedelta(hours=hours)
        c.created_at = c.updated_at = start
        c.status_history[0].at = start
        for step, (st, note, by) in enumerate(PATH[status], 1):
            from core.schemas import StatusEvent

            at = start + timedelta(minutes=5 * step)
            c.status_history.append(StatusEvent(status=st, at=at, note=note, by=by))
            c.status, c.updated_at = st, at
        if status != ComplaintStatus.SUBMITTED:
            c.dispatch_count, c.dispatched_to, c.last_dispatched_at = 1, "demo", start
        if status == ComplaintStatus.RESOLVED:
            from services.image_utils import make_thumbnail_b64

            c.after_thumbnail_b64 = make_thumbnail_b64(_demo_photo(100 + i, "cleaned"))
        c.upvotes = i % 4
        repo.save(c)
        print(f"{c.tracking_id}  {status.value:<11} {area}, {city}")
    print(f"\nSeeded {len(SPOTS)} demo complaints into {settings.storage_backend}.")


if __name__ == "__main__":
    main()
