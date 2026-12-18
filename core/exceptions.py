"""Exceptions for Safai Agent. CONTRACT FILE, do not edit."""
from __future__ import annotations

from typing import Optional


class SafaiError(Exception):
    """Base error. `user_message` is safe to show in the UI; `detail` is for logs."""

    code = "SAFAI_ERROR"
    default_message = "Something went wrong. Please try again."

    def __init__(self, detail: str = "", user_message: Optional[str] = None) -> None:
        super().__init__(detail or self.default_message)
        self.detail = detail
        self.user_message = user_message or self.default_message


class ConfigError(SafaiError):
    code = "CONFIG"
    default_message = "The app is not configured correctly. Please contact the team."


class AllProvidersFailedError(SafaiError):
    code = "LLM_UNAVAILABLE"
    default_message = "Our AI services are busy right now. Please try again in a minute."


class LLMResponseFormatError(SafaiError):
    code = "LLM_BAD_FORMAT"
    default_message = "The AI gave an unexpected answer. Please try again."


class InvalidImageError(SafaiError):
    code = "INVALID_IMAGE"
    default_message = "Please upload a clear JPG, PNG or WEBP photo under 10 MB."


class NotWasteError(SafaiError):
    code = "NOT_WASTE"
    default_message = "This photo doesn't seem to show a waste problem. Please take a clearer photo of the spot."


class LocationNotFoundError(SafaiError):
    code = "NO_LOCATION"
    default_message = "We couldn't find the location. Tap 'Use my location' or type a nearby landmark."


class RateLimitedError(SafaiError):
    code = "RATE_LIMITED"
    default_message = "You've reached today's report limit for this number. Please try again tomorrow."


class StorageError(SafaiError):
    code = "STORAGE"
    default_message = "We couldn't save your complaint right now. Please try again."


class ComplaintNotFoundError(SafaiError):
    code = "NOT_FOUND"
    default_message = "No complaint found with that tracking ID."


class InvalidStatusTransitionError(SafaiError):
    code = "BAD_TRANSITION"
    default_message = "That status change isn't allowed."
