"""Department routing and official-style complaint categories.

Contact details live in data/departments.json. Only fill an email/WhatsApp there after
checking it on the department's official website, and then set "verified": true.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

from core.schemas import Department, WasteType

logger = logging.getLogger(__name__)

DEPARTMENTS_FILE = Path(__file__).resolve().parent.parent / "data" / "departments.json"
DEFAULT_ID = "suthra-punjab-1139"
_DEFAULT = Department(
    id=DEFAULT_ID,
    name="Suthra Punjab Helpline (Local Government & Community Development Department)",
    district="Punjab", helpline="1139", website="https://punjab.gov.pk/node/6409", verified=True,
)

CATEGORIES: dict[WasteType, str] = {
    WasteType.HOUSEHOLD_GARBAGE: "Heaps of Garbage",
    WasteType.OVERFLOWING_BIN: "Overflowing Container / Bin",
    WasteType.CONSTRUCTION_DEBRIS: "Construction Debris (Malba)",
    WasteType.CLOGGED_DRAIN: "Choked Drain / Nullah",
    WasteType.OPEN_PLOT_DUMPING: "Waste in Open Plot",
    WasteType.BURNING_WASTE: "Burning of Waste",
    WasteType.DEAD_ANIMAL: "Dead Animal",
    WasteType.MEDICAL_WASTE: "Medical / Hazardous Waste",
    WasteType.PLASTIC_LITTER: "Littering",
    WasteType.OTHER: "Other Sanitation Issue",
}


@lru_cache(maxsize=1)
def load_departments() -> list[Department]:
    """Load and validate data/departments.json (cached). Never raises."""
    try:
        raw = json.loads(DEPARTMENTS_FILE.read_text(encoding="utf-8"))
        departments = [Department.model_validate(item) for item in raw]
    except Exception as exc:  # noqa: BLE001 - a broken file must not crash the app
        logger.error("Could not load %s (%s); using the 1139 default only.", DEPARTMENTS_FILE, exc)
        return [_DEFAULT]
    if not any(d.id == DEFAULT_ID for d in departments):
        departments.insert(0, _DEFAULT)
    return departments


def find_department(district: Optional[str]) -> Department:
    """Department for a district (case-insensitive), else the Suthra Punjab 1139 default."""
    departments = load_departments()
    if district:
        wanted = district.strip().lower()
        for dept in departments:
            if dept.district.lower() == wanted:
                return dept
    return next((d for d in departments if d.id == DEFAULT_ID), _DEFAULT)


def category_for(waste_type: WasteType) -> str:
    """Official-style category label for a waste type."""
    return CATEGORIES.get(WasteType(waste_type), CATEGORIES[WasteType.OTHER])
