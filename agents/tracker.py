"""Agent 3 — Tracker.

System of record: tracking IDs, duplicates, rate limits, statuses, privacy-safe views,
and (v1.1) the end-to-end loop: automatic email dispatch, overdue escalation, daily
digest and AI-verified cleanup from an "after" photo.
"""
from __future__ import annotations

import logging
import math
import secrets
from datetime import timedelta
from typing import Any, Optional

from core.config import get_settings
from core.exceptions import (ComplaintNotFoundError, InvalidStatusTransitionError,
                             LocationNotFoundError, RateLimitedError, StorageError)
from core.schemas import (ALLOWED_TRANSITIONS, OPEN_STATUSES, CitizenInfo, CleanupCheck, Complaint,
                          ComplaintDraft, ComplaintStatus, StatusEvent, WasteReport, WasteType)
from core.utils import haversine_m, mask_phone, now_utc, to_pk_time
from services import mailer, notify
from services.storage import get_repository
from services.submission import recipient_for

log = logging.getLogger(__name__)

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
DISTRICT_CODES = {
    "Attock": "ATK", "Bahawalnagar": "BWN", "Bahawalpur": "BWP", "Bhakkar": "BKR",
    "Chakwal": "CKW", "Chiniot": "CHT", "Dera Ghazi Khan": "DGK", "Faisalabad": "FSD",
    "Gujranwala": "GRW", "Gujrat": "GJT", "Hafizabad": "HFD", "Jhang": "JHG",
    "Jhelum": "JLM", "Kasur": "KSR", "Khanewal": "KWL", "Khushab": "KHB",
    "Kot Addu": "KTA", "Lahore": "LHR", "Layyah": "LYH", "Lodhran": "LDH",
    "Mandi Bahauddin": "MBD", "Mianwali": "MWL", "Multan": "MUL", "Murree": "MRE",
    "Muzaffargarh": "MZG", "Nankana Sahib": "NKS", "Narowal": "NRW", "Okara": "OKR",
    "Pakpattan": "PKP", "Rahim Yar Khan": "RYK", "Rajanpur": "RJP", "Rawalpindi": "RWP",
    "Sahiwal": "SWL", "Sargodha": "SGD", "Sheikhupura": "SKP", "Sialkot": "SKT",
    "Talagang": "TLG", "Taunsa": "TNS", "Toba Tek Singh": "TTS", "Vehari": "VHR",
    "Wazirabad": "WZD",
}
_GARBAGE_GROUP = {WasteType.HOUSEHOLD_GARBAGE, WasteType.OVERFLOWING_BIN,
                  WasteType.OPEN_PLOT_DUMPING, WasteType.PLASTIC_LITTER}
DUPLICATE_WINDOW_H = 72
STATUS_LABELS = {
    ComplaintStatus.SUBMITTED: "Submitted", ComplaintStatus.FORWARDED: "Sent to department",
    ComplaintStatus.IN_PROGRESS: "In progress", ComplaintStatus.RESOLVED: "Resolved",
    ComplaintStatus.REJECTED: "Rejected",
}


# ------------------------------------------------------------------ helpers
def _box(lat: float, lon: float, radius_m: float) -> tuple[float, float, float, float]:
    lat_d = radius_m / 111_320.0
    lon_d = min(180.0, radius_m / (111_320.0 * max(abs(math.cos(math.radians(lat))), 0.01)))
    return lat - lat_d, lat + lat_d, lon - lon_d, lon + lon_d


def _safe(fn: Any, *args: Any) -> None:
    """Run a best-effort side effect (alert, email); never let it break the main flow."""
    try:
        fn(*args)
    except Exception:  # noqa: BLE001
        log.warning("Side effect %s failed", getattr(fn, "__name__", fn), exc_info=True)


def is_overdue(c: Complaint) -> bool:
    """Open for longer than ESCALATION_HOURS."""
    hours = get_settings().escalation_hours
    return c.status in OPEN_STATUSES and now_utc() - c.created_at > timedelta(hours=hours)


# ------------------------------------------------------------------ contract API
def new_tracking_id(district: str | None) -> str:
    """Unique ID like SAF-FSD-261218-K7Q2 (Pakistan date); retries collisions 5 times."""
    code = DISTRICT_CODES.get((district or "").strip(), "PUN")
    date = to_pk_time(now_utc()).strftime("%y%m%d")
    repo = get_repository()
    for _ in range(5):
        candidate = f"SAF-{code}-{date}-{''.join(secrets.choice(_ALPHABET) for _ in range(4))}"
        if not repo.exists(candidate):
            return candidate
    raise StorageError("Could not allocate a unique tracking ID after 5 attempts")


def check_rate_limit(phone: str) -> None:
    """Raise RateLimitedError when the phone reached its rolling 24-hour limit."""
    limit = get_settings().max_reports_per_phone_per_day
    if get_repository().count_by_phone_since(phone, now_utc() - timedelta(hours=24)) >= limit:
        raise RateLimitedError(f"daily limit reached for {mask_phone(phone)}")


def find_duplicate(image_sha256: str, lat: float | None, lon: float | None,
                   primary_type: WasteType) -> Complaint | None:
    """Exact same photo, or an open complaint of a compatible type within the duplicate radius (72 h)."""
    repo = get_repository()
    exact = repo.find_by_hash(image_sha256)
    if exact:
        return exact
    if lat is None or lon is None:
        return None
    radius = float(get_settings().duplicate_radius_m)
    cutoff = now_utc() - timedelta(hours=DUPLICATE_WINDOW_H)
    target = WasteType(primary_type)
    best: tuple[float, Complaint] | None = None
    for c in repo.list_in_box(*_box(lat, lon, radius), open_only=True):
        loc = c.report.location
        if not loc or c.created_at < cutoff:
            continue
        other = c.report.primary_type
        if not (other == target or (other in _GARBAGE_GROUP and target in _GARBAGE_GROUP)):
            continue
        dist = haversine_m(lat, lon, loc.lat, loc.lon)
        if dist <= radius and (best is None or dist < best[0]):
            best = (dist, c)
    return best[1] if best else None


def upvote(tracking_id: str, phone: str) -> Complaint:
    """'I see this too': one confirmation per phone; the reporter's own phone doesn't count."""
    c = get_complaint(tracking_id)
    if phone == c.citizen.phone or phone in c.upvoter_phones:
        return c
    c.upvotes += 1
    c.upvoter_phones.append(phone)
    c.updated_at = now_utc()
    get_repository().save(c)
    if c.upvotes in (3, 5, 10):
        loc = c.report.location
        _safe(notify.send_message,
              f"{c.upvotes} neighbours confirmed a report in {(loc.area if loc and loc.area else 'the area')} "
              f"({c.tracking_id}).")
    return c


def create_complaint(tracking_id: str, citizen: CitizenInfo, report: WasteReport,
                     draft: ComplaintDraft, image_bytes: bytes | None) -> Complaint:
    """Save a new complaint and announce it. Alerts never block saving."""
    if report.location is None:
        raise LocationNotFoundError("report has no location")
    now = now_utc()
    thumbnail = None
    if image_bytes:
        try:
            from services.image_utils import make_thumbnail_b64

            thumbnail = make_thumbnail_b64(image_bytes)
        except Exception:  # noqa: BLE001
            log.warning("Thumbnail creation failed", exc_info=True)
    c = Complaint(
        tracking_id=tracking_id, created_at=now, updated_at=now, status=ComplaintStatus.SUBMITTED,
        citizen=citizen, report=report, draft=draft, thumbnail_b64=thumbnail,
        status_history=[StatusEvent(status=ComplaintStatus.SUBMITTED, at=now,
                                    note="Report created", by="system")],
    )
    get_repository().save(c)
    _safe(notify.notify_new_complaint, c)
    return c


def get_complaint(tracking_id: str) -> Complaint:
    """Fetch by tracking ID (spaces/case ignored) or raise ComplaintNotFoundError."""
    normalized = (tracking_id or "").strip().upper()
    c = get_repository().get(normalized) if normalized else None
    if c is None:
        raise ComplaintNotFoundError(normalized)
    return c


def find_by_phone(phone: str) -> list[Complaint]:
    """A citizen's complaints, newest first."""
    return get_repository().list_by_phone(phone)


def update_status(tracking_id: str, new_status: ComplaintStatus,
                  note: str | None = None, by: str = "officer") -> Complaint:
    """Validated status change + history event + alerts (Telegram, citizen email)."""
    c = get_complaint(tracking_id)
    new_status = ComplaintStatus(new_status)
    if new_status == c.status:
        return c
    if new_status not in ALLOWED_TRANSITIONS[c.status]:
        raise InvalidStatusTransitionError(f"{c.status.value} -> {new_status.value}")
    now = now_utc()
    c.status, c.updated_at = new_status, now
    c.status_history.append(StatusEvent(status=new_status, at=now, note=note, by=by))
    get_repository().save(c)
    _safe(notify.notify_status_change, c)
    if new_status in (ComplaintStatus.IN_PROGRESS, ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED):
        _safe(mailer.email_citizen_update, c)
    return c


def list_nearby(lat: float, lon: float, radius_m: int | None = None,
                open_only: bool = True) -> list[Complaint]:
    """Complaints within radius, nearest first."""
    radius = radius_m if radius_m is not None else get_settings().nearby_radius_m
    found = []
    for c in get_repository().list_in_box(*_box(lat, lon, radius), open_only=open_only):
        loc = c.report.location
        if loc:
            d = haversine_m(lat, lon, loc.lat, loc.lon)
            if d <= radius:
                found.append((d, c))
    return [c for _, c in sorted(found, key=lambda x: x[0])]


def list_all(limit: int = 500, open_only: bool = False) -> list[Complaint]:
    """Newest first."""
    return get_repository().list(limit=limit, open_only=open_only)


def stats() -> dict:
    """Totals by status and district, resolved rate and overdue count."""
    complaints = list_all(limit=100_000)
    by_status = {s.value: 0 for s in ComplaintStatus}
    by_district: dict[str, int] = {}
    overdue = 0
    for c in complaints:
        by_status[c.status.value] += 1
        loc = c.report.location
        name = loc.district if loc and loc.district else "Unknown"
        by_district[name] = by_district.get(name, 0) + 1
        overdue += is_overdue(c)
    total = len(complaints)
    resolved = by_status[ComplaintStatus.RESOLVED.value]
    return {"total": total, "by_status": by_status, "by_district": by_district,
            "resolved_rate": round(resolved / total, 2) if total else 0.0, "overdue": overdue}


def public_view(c: Complaint) -> dict:
    """Allow-listed public fields only: never name, phone, email or upvoter phones."""
    loc = c.report.location
    return {
        "tracking_id": c.tracking_id, "status": c.status.value,
        "status_label": STATUS_LABELS[c.status], "category": c.draft.category,
        "primary_type": c.report.primary_type.value, "severity": c.report.severity.value,
        "area": loc.area if loc else None, "city": loc.city if loc else None,
        "district": loc.district if loc else None,
        "lat": loc.lat if loc else None, "lon": loc.lon if loc else None,
        "created_at": to_pk_time(c.created_at).strftime("%d %b %Y, %I:%M %p"),
        "upvotes": c.upvotes, "thumbnail_b64": c.thumbnail_b64,
        "after_thumbnail_b64": c.after_thumbnail_b64, "description": c.report.description,
        "is_overdue": is_overdue(c), "official_reference": c.official_reference,
        "department": c.draft.department.name,
    }


# ------------------------------------------------------------------ v1.1: end-to-end loop
def dispatch_complaint(tracking_id: str, reminder: bool = False) -> tuple[bool, Optional[str]]:
    """Email the complaint (or a reminder) to the department automatically.

    Recipient: DEMO_DEPARTMENT_EMAIL in demo mode, else the department's verified email.
    On the first successful send a SUBMITTED complaint becomes FORWARDED.

    Returns:
        (sent, recipient). (False, None) when email isn't configured or there's no recipient.
    """
    c = get_complaint(tracking_id)
    to = recipient_for(c.draft.department)
    if not to or not mailer.is_configured():
        return False, None
    if not mailer.email_complaint(c, to, reminder=reminder):
        return False, to
    now = now_utc()
    c.dispatch_count += 1
    c.dispatched_to, c.last_dispatched_at, c.updated_at = to, now, now
    if c.status == ComplaintStatus.SUBMITTED:
        c.status = ComplaintStatus.FORWARDED
        c.status_history.append(StatusEvent(status=ComplaintStatus.FORWARDED, at=now,
                                            note=f"Emailed automatically to {c.draft.department.name}",
                                            by="system"))
    get_repository().save(c)
    return True, to


def set_official_reference(tracking_id: str, reference: str) -> Complaint:
    """Store the government's own complaint number (from 1139 or the Shehri app)."""
    c = get_complaint(tracking_id)
    ref = (reference or "").strip()[:60]
    c.official_reference = ref or None
    c.updated_at = now_utc()
    get_repository().save(c)
    return c


def escalate_overdue() -> list[str]:
    """Send ONE reminder for each open complaint older than ESCALATION_HOURS.

    Returns:
        Tracking IDs that were escalated in this run.
    """
    hours = get_settings().escalation_hours
    escalated = []
    for c in list_all(limit=100_000, open_only=True):
        if c.escalated_at is not None or not is_overdue(c):
            continue
        sent, to = dispatch_complaint(c.tracking_id, reminder=True)
        c = get_complaint(c.tracking_id)  # reload after dispatch
        now = now_utc()
        c.escalated_at, c.updated_at = now, now
        where = f"reminder emailed to {c.draft.department.name}" if sent else "marked overdue (email not sent)"
        c.status_history.append(StatusEvent(status=c.status, at=now,
                                            note=f"Overdue after {hours} hours: {where}", by="system"))
        get_repository().save(c)
        _safe(notify.notify_overdue, c, hours)
        escalated.append(c.tracking_id)
    return escalated


def send_daily_digest() -> dict[str, int]:
    """Email each department one prioritised list of its open complaints.

    Returns:
        {department_name: number_of_complaints_sent} for each digest actually sent.
    """
    groups: dict[str, list[Complaint]] = {}
    for c in list_all(limit=100_000, open_only=True):
        groups.setdefault(c.draft.department.id, []).append(c)
    sent: dict[str, int] = {}
    for items in groups.values():
        dept = items[0].draft.department
        to = recipient_for(dept)
        if to and mailer.email_digest(to, dept.name, items):
            sent[dept.name] = len(items)
    return sent


def resolve_with_photo(tracking_id: str, image_bytes: bytes,
                       phone: Optional[str] = None) -> tuple[Complaint, CleanupCheck]:
    """Close the loop: any citizen uploads an "after" photo, the AI confirms cleanup.

    The complaint becomes RESOLVED only if the AI says it is the same place, it is clean,
    and confidence >= CLEANUP_MIN_CONFIDENCE. Otherwise nothing changes.

    Raises:
        ComplaintNotFoundError, InvalidStatusTransitionError (already closed),
        InvalidImageError, AllProvidersFailedError, LLMResponseFormatError.
    """
    from agents.reporter import verify_cleanup  # local import: agents stay loosely coupled

    c = get_complaint(tracking_id)
    if c.status not in OPEN_STATUSES:
        raise InvalidStatusTransitionError(
            f"{c.tracking_id} is {c.status.value}",
            user_message="This complaint is already closed.",
        )
    check = verify_cleanup(c.thumbnail_b64 or "", image_bytes)
    threshold = get_settings().cleanup_min_confidence
    if not (check.same_place and check.is_clean and check.confidence >= threshold):
        return c, check
    try:
        from services.image_utils import make_thumbnail_b64

        c.after_thumbnail_b64 = make_thumbnail_b64(image_bytes)
        get_repository().save(c)
    except Exception:  # noqa: BLE001
        log.warning("After-thumbnail failed", exc_info=True)
    who = f" (photo by {mask_phone(phone)})" if phone else ""
    c = update_status(tracking_id, ComplaintStatus.RESOLVED,
                      note=f"Cleanup verified by AI from an after photo{who}: {check.reason}", by="ai")
    return c, check
