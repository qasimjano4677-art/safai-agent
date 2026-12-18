"""The report pipeline: photo -> Agent 1 -> Agent 2 -> Agent 3 -> automatic email.

Modules (not functions) are imported so tests can patch them.
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from agents import complaint, reporter, tracker
from core.exceptions import NotWasteError, SafaiError
from core.schemas import CitizenInfo, GeoLocation, PipelineResult

logger = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.5
STEP_PHOTO = "Checking your photo…"
STEP_LOCATION = "Finding the location…"
STEP_DUPLICATES = "Checking for existing reports nearby…"
STEP_WRITE = "Writing your complaint…"
STEP_SAVE = "Saving and alerting neighbours…"
STEP_SEND = "Sending it to the department…"
STEP_DONE = "Done"
UNEXPECTED_MESSAGE = "Something went wrong on our side. Please try again."


def _step(on_step: Optional[Callable[[str], None]], label: str, timings: dict, started: list) -> None:
    """Record timing for the previous stage and announce the next one (never raises)."""
    now = time.perf_counter()
    if started:
        timings[started[-1][0]] = int((now - started[-1][1]) * 1000)
    started.append((label, now))
    if on_step:
        try:
            on_step(label)
        except Exception:  # noqa: BLE001 - a UI callback must not break the pipeline
            logger.warning("on_step callback failed", exc_info=True)


def run_report_pipeline(image_bytes: bytes, filename: str, citizen: CitizenInfo,
                        browser_location: GeoLocation | None = None,
                        manual_address: str | None = None,
                        on_step: Callable[[str], None] | None = None) -> PipelineResult:
    """Run the full report flow. Never raises; errors come back in PipelineResult."""
    t0 = time.perf_counter()
    timings: dict[str, int] = {}
    started: list = []
    report = None
    try:
        _step(on_step, STEP_PHOTO, timings, started)
        report = reporter.analyze_photo(image_bytes, filename, browser_location, manual_address)
        if not report.is_waste or report.confidence < MIN_CONFIDENCE:
            return PipelineResult(ok=False, report=report, error_code=NotWasteError.code,
                                  user_message=report.rejection_reason or NotWasteError.default_message)

        _step(on_step, STEP_LOCATION, timings, started)
        if report.location is None:
            from core.exceptions import LocationNotFoundError

            return PipelineResult(ok=False, report=report, error_code=LocationNotFoundError.code,
                                  user_message=LocationNotFoundError.default_message)

        _step(on_step, STEP_DUPLICATES, timings, started)
        tracker.check_rate_limit(citizen.phone)
        existing = tracker.find_duplicate(report.image_sha256, report.location.lat,
                                          report.location.lon, report.primary_type)
        if existing is not None:
            updated = tracker.upvote(existing.tracking_id, citizen.phone)
            _step(on_step, STEP_DONE, timings, started)
            return PipelineResult(ok=True, complaint=updated, report=report, merged_into_existing=True,
                                  dispatched=updated.dispatch_count > 0, dispatched_to=updated.dispatched_to)

        _step(on_step, STEP_WRITE, timings, started)
        tracking_id = tracker.new_tracking_id(report.location.district)
        draft = complaint.draft_complaint(report, citizen, tracking_id)

        _step(on_step, STEP_SAVE, timings, started)
        saved = tracker.create_complaint(tracking_id, citizen, report, draft, image_bytes)

        _step(on_step, STEP_SEND, timings, started)
        try:
            sent, to = tracker.dispatch_complaint(tracking_id)
            if sent:
                saved = tracker.get_complaint(tracking_id)
        except SafaiError:
            logger.warning("Dispatch failed; complaint is saved anyway", exc_info=True)
            sent, to = False, None

        _step(on_step, STEP_DONE, timings, started)
        return PipelineResult(ok=True, complaint=saved, report=report, dispatched=sent,
                              dispatched_to=to if sent else None)
    except SafaiError as exc:
        logger.info("Pipeline stopped: %s (%s)", exc.code, exc.detail)
        return PipelineResult(ok=False, report=report, error_code=exc.code, user_message=exc.user_message)
    except Exception:  # noqa: BLE001 - never let an exception reach the UI
        logger.exception("Unexpected pipeline error")
        return PipelineResult(ok=False, report=report, error_code="UNEXPECTED", user_message=UNEXPECTED_MESSAGE)
    finally:
        logger.info("Pipeline finished in %d ms; stages=%s",
                    int((time.perf_counter() - t0) * 1000), timings)
