"""Shared data models for Safai Agent.

CONTRACT FILE v1.1, owned by the lead. Every module imports its data types from here.

v1.1 adds the end-to-end loop: automatic email dispatch, escalation of overdue
complaints, AI-verified cleanup from an "after" photo, an optional citizen email
for updates, and the government's own complaint number (official_reference).
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class WasteType(str, Enum):
    HOUSEHOLD_GARBAGE = "household_garbage"
    OVERFLOWING_BIN = "overflowing_bin"
    CONSTRUCTION_DEBRIS = "construction_debris"
    CLOGGED_DRAIN = "clogged_drain"
    OPEN_PLOT_DUMPING = "open_plot_dumping"
    BURNING_WASTE = "burning_waste"
    DEAD_ANIMAL = "dead_animal"
    MEDICAL_WASTE = "medical_waste"
    PLASTIC_LITTER = "plastic_litter"
    OTHER = "other"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ComplaintStatus(str, Enum):
    SUBMITTED = "submitted"      # saved in Safai Agent
    FORWARDED = "forwarded"      # emailed (or handed) to the department
    IN_PROGRESS = "in_progress"  # department working on it
    RESOLVED = "resolved"        # area cleaned (AI-verified photo or officer)
    REJECTED = "rejected"        # invalid or spam


OPEN_STATUSES: frozenset[ComplaintStatus] = frozenset(
    {ComplaintStatus.SUBMITTED, ComplaintStatus.FORWARDED, ComplaintStatus.IN_PROGRESS}
)

ALLOWED_TRANSITIONS: dict[ComplaintStatus, frozenset[ComplaintStatus]] = {
    ComplaintStatus.SUBMITTED: frozenset({ComplaintStatus.FORWARDED, ComplaintStatus.IN_PROGRESS,
                                          ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED}),
    ComplaintStatus.FORWARDED: frozenset({ComplaintStatus.IN_PROGRESS, ComplaintStatus.RESOLVED,
                                          ComplaintStatus.REJECTED}),
    ComplaintStatus.IN_PROGRESS: frozenset({ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED}),
    ComplaintStatus.RESOLVED: frozenset({ComplaintStatus.IN_PROGRESS}),  # reopen
    ComplaintStatus.REJECTED: frozenset(),
}


class LocationSource(str, Enum):
    EXIF = "exif"        # GPS inside the photo
    BROWSER = "browser"  # phone/browser GPS
    MANUAL = "manual"    # typed address, geocoded


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GeoLocation(_Model):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    source: LocationSource
    address: Optional[str] = None   # full display address
    area: Optional[str] = None      # neighbourhood / mohalla / colony
    city: Optional[str] = None
    district: Optional[str] = None  # canonical Punjab district name, e.g. "Faisalabad"
    tehsil: Optional[str] = None


class CitizenInfo(_Model):
    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(pattern=r"^03\d{9}$")  # always normalised with normalize_pk_phone()
    landmark: Optional[str] = Field(default=None, max_length=200)
    email: Optional[str] = Field(default=None, max_length=120,
                                 pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")  # optional, for updates


class LLMResponse(_Model):
    text: str
    provider: str       # "gemini" | "groq" | "openrouter"
    model: str
    latency_ms: int


class WasteReport(_Model):
    """Output of Agent 1 (Reporter)."""
    is_waste: bool
    confidence: float = Field(ge=0.0, le=1.0)
    waste_types: list[WasteType] = Field(default_factory=list)
    primary_type: WasteType = WasteType.OTHER
    severity: Severity = Severity.LOW
    estimated_volume: str = ""
    hazards: list[str] = Field(default_factory=list)
    description: str = ""
    rejection_reason: Optional[str] = None
    image_sha256: str
    location: Optional[GeoLocation] = None
    llm_provider: str


class CleanupCheck(_Model):
    """Output of Agent 1's after-photo check (v1.1)."""
    same_place: bool
    is_clean: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = ""
    llm_provider: str


class Department(_Model):
    id: str
    name: str
    district: str                    # canonical district name, or "Punjab" for the default
    helpline: str = "1139"
    email: Optional[str] = None
    whatsapp: Optional[str] = None   # international format digits, e.g. "923001234567"
    website: Optional[str] = None
    verified: bool = False           # True only if contact details were checked on an official source


class HandoffLinks(_Model):
    call_uri: str
    whatsapp_url: str
    mailto_url: Optional[str] = None
    copy_text: str


class ComplaintDraft(_Model):
    """Output of Agent 2 (Complaint writer)."""
    tracking_id: str
    category: str
    subject: str
    body_en: str
    body_ur: str
    department: Department
    handoff: HandoffLinks
    llm_provider: str


class StatusEvent(_Model):
    status: ComplaintStatus
    at: datetime
    note: Optional[str] = None
    by: str = "system"               # "system" | "officer" | "citizen" | "ai"


class Complaint(_Model):
    """Stored record, owned by Agent 3 (Tracker)."""
    tracking_id: str
    created_at: datetime
    updated_at: datetime
    status: ComplaintStatus = ComplaintStatus.SUBMITTED
    citizen: CitizenInfo
    report: WasteReport
    draft: ComplaintDraft
    thumbnail_b64: Optional[str] = None
    upvotes: int = 0
    upvoter_phones: list[str] = Field(default_factory=list)  # private, never displayed
    status_history: list[StatusEvent] = Field(default_factory=list)
    # v1.1: end-to-end loop
    official_reference: Optional[str] = Field(default=None, max_length=60)
    dispatch_count: int = 0                       # emails sent to the department
    dispatched_to: Optional[str] = None
    last_dispatched_at: Optional[datetime] = None
    escalated_at: Optional[datetime] = None       # set when the overdue reminder is sent
    after_thumbnail_b64: Optional[str] = None     # the AI-verified "after" photo


class PipelineResult(_Model):
    ok: bool
    complaint: Optional[Complaint] = None
    report: Optional[WasteReport] = None
    merged_into_existing: bool = False
    dispatched: bool = False                      # v1.1: emailed to the department
    dispatched_to: Optional[str] = None
    error_code: Optional[str] = None
    user_message: Optional[str] = None
