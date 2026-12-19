"""LLM gateway: Gemini -> Groq -> OpenRouter with automatic fallback.

Every AI call in Safai Agent goes through this module. Callers use it as
``from core import llm_gateway`` then ``llm_gateway.generate_text(...)``.

SDKs (google-genai, openai) are imported lazily inside the call functions, so
this module imports cleanly with no keys set and tests never touch the network.
"""
from __future__ import annotations

import base64
import contextvars
import functools
import hashlib
import json
import logging
import re
import threading
import time
from typing import Any, Optional, Sequence

from core.config import Settings, get_settings
from core.exceptions import AllProvidersFailedError, InvalidImageError, LLMResponseFormatError
from core.schemas import LLMResponse

logger = logging.getLogger(__name__)

PROVIDER_ORDER: tuple[str, ...] = ("gemini", "groq", "openrouter")
JSON_SUFFIX = "\n\nRespond with valid JSON only."
OPENAI_BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
COOLDOWN_SECONDS = {
    "rate_limit": 60,
    "server": 20,
    "timeout": 20,
    "auth": 3600,
    "not_found": 3600,
}
_RETRY_DELAY_S = 1.5  # one quick retry on "server" errors (tests set this to 0)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# Module-level mutable state: cooldown deadlines (monotonic seconds), lock-protected.
_cooldowns: dict[str, float] = {}
_cooldown_lock = threading.Lock()


class _EmptyResponseError(Exception):
    """Provider answered but returned no text (e.g. blocked by a safety filter)."""


# --------------------------------------------------------------------------- helpers
def _api_keys(provider: str, settings: Settings) -> list[str]:
    """Return every API key configured for ``provider``.

    A secret may hold several comma-separated keys ("key1,key2,key3"). Each key is
    tried in turn before moving to the next provider. For Gemini, keys only add
    quota if they come from different Google Cloud projects.
    """
    raw = {
        "gemini": settings.gemini_api_key,
        "groq": settings.groq_api_key,
        "openrouter": settings.openrouter_api_key,
    }[provider]
    return [k.strip() for k in (raw or "").split(",") if k.strip()]


def _api_key(provider: str, settings: Settings) -> Optional[str]:
    """Return the first API key configured for ``provider`` (or None)."""
    keys = _api_keys(provider, settings)
    return keys[0] if keys else None


def _slot_name(provider: str, index: int, total: int) -> str:
    """Cooldown/log name for one key: 'gemini' for a single key, 'gemini#2' otherwise."""
    return provider if total == 1 else f"{provider}#{index + 1}"


def _model_for(provider: str, task: str, settings: Settings) -> str:
    """Pick the model ID for a provider and task ('text' or 'image')."""
    if provider == "gemini":
        return settings.gemini_model
    if provider == "groq":
        return settings.groq_vision_model if task == "image" else settings.groq_text_model
    return settings.openrouter_model


def _seconds_left(provider: str) -> int:
    """Whole seconds of cooldown remaining for ``provider`` (0 if none)."""
    with _cooldown_lock:
        deadline = _cooldowns.get(provider, 0.0)
    return max(0, int(deadline - time.monotonic() + 0.999))


def _start_cooldown(provider: str, seconds: int) -> None:
    """Block ``provider`` for ``seconds`` seconds."""
    with _cooldown_lock:
        _cooldowns[provider] = time.monotonic() + seconds


def reset_cooldowns() -> None:
    """Clear all provider cooldowns (used by tests)."""
    with _cooldown_lock:
        _cooldowns.clear()


# ---------------------------------------------------------------- personal keys (per browser session)
# A visitor may add their own key when the shared keys are exhausted. It lives only in
# that visitor's Streamlit session (server memory), is set for the current script run
# through a ContextVar (so other users' requests never see it), is never logged, never
# written to disk or the database, and is tried only AFTER the app's own keys.
_session_keys: contextvars.ContextVar[dict] = contextvars.ContextVar("safai_session_keys", default={})


def set_session_keys(keys: Optional[dict]) -> None:
    """Set the current visitor's own keys, e.g. {"gemini": "..."}. Call at the start of every run."""
    clean = {p: str(k).strip() for p, k in (keys or {}).items() if p in PROVIDER_ORDER and str(k or "").strip()}
    _session_keys.set(clean)


def _user_slot(provider: str, key: str) -> str:
    """Cooldown/log name for a visitor key: never contains the key itself."""
    return f"{provider}:user-{hashlib.sha256(key.encode()).hexdigest()[:8]}"


def _key_slots(provider: str, settings: Settings) -> list[tuple[str, str]]:
    """(slot name, key) pairs to try for a provider: the app's keys first, then the visitor's."""
    keys = _api_keys(provider, settings)
    slots = [(_slot_name(provider, i, len(keys)), k) for i, k in enumerate(keys)]
    own = _session_keys.get().get(provider)
    if own and own not in keys:
        slots.append((_user_slot(provider, own), own))
    return slots


# ---------------------------------------------------------------- usage monitoring (process-wide)
_usage: dict[str, dict] = {}
_usage_lock = threading.Lock()


def _record(provider: str, ok: bool, reason: str = "", personal: bool = False) -> None:
    with _usage_lock:
        u = _usage.setdefault(provider, {"ok": 0, "failed": 0, "rate_limited": 0, "personal_ok": 0,
                                         "last_ok": None, "last_error": None})
        if ok:
            u["ok"] += 1
            u["personal_ok"] += int(personal)
            u["last_ok"] = time.time()
        else:
            u["failed"] += 1
            u["rate_limited"] += int(reason == "rate_limit")
            u["last_error"] = reason


def usage_stats() -> dict[str, dict]:
    """Calls since the server started, per provider: ok, failed, rate_limited, personal_ok, last_error."""
    with _usage_lock:
        return {p: dict(_usage.get(p, {"ok": 0, "failed": 0, "rate_limited": 0, "personal_ok": 0,
                                       "last_ok": None, "last_error": None})) for p in PROVIDER_ORDER}


def reset_usage() -> None:
    """Clear usage counters (tests)."""
    with _usage_lock:
        _usage.clear()


def all_unavailable() -> bool:
    """True when no key at all (app or visitor) is currently usable."""
    settings = get_settings()
    slots = [slot for p in PROVIDER_ORDER for slot, _ in _key_slots(p, settings)]
    return not slots or all(_seconds_left(slot) > 0 for slot in slots)


_TEST_MESSAGES = {
    "auth": "This key was rejected. Copy it again carefully (no spaces).",
    "rate_limit": "This key works but has hit its own free limit. Try again later or use another key.",
    "not_found": "The key works, but the app's model name is not available for it.",
    "timeout": "The provider did not answer in time. Please try again.",
    "server": "The provider is having problems right now. Please try again shortly.",
}


def test_key(provider: str, key: str) -> tuple[bool, str]:
    """Check a visitor's key with one tiny request. Returns (works, message). Never raises."""
    key = (key or "").strip()
    if provider not in PROVIDER_ORDER or len(key) < 10:
        return False, "Please paste a complete API key."
    settings = get_settings()
    args = _build_call_args("Reply with the word OK.", None, None, False, 0.0, 64)
    response, reason = _attempt(provider, _model_for(provider, "text", settings), args, settings, key)
    if response is not None:
        return True, "Key works. Your reports will use it whenever the shared keys are busy."
    return False, _TEST_MESSAGES.get(reason, f"The key did not work ({reason}).")


def _classify_error(exc: BaseException) -> str:
    """Map any exception to a failure reason.

    Returns one of: rate_limit, server, timeout, auth, not_found, bad_request,
    empty, bad_format, unknown. Uses an optional ``status_code`` / ``code``
    attribute first, then the exception class name (so tests can raise simple
    fake exceptions).
    """
    if isinstance(exc, _EmptyResponseError):
        return "empty"
    if isinstance(exc, LLMResponseFormatError):
        return "bad_format"
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(exc, "code", None)
    if isinstance(status, int):
        if status == 429:
            return "rate_limit"
        if status in (401, 403):
            return "auth"
        if status == 404:
            return "not_found"
        if status == 408:
            return "timeout"
        if status == 400:
            # Gemini reports an invalid API key as 400 INVALID_ARGUMENT.
            return "auth" if "api key" in str(exc).lower() else "bad_request"
        if status >= 500:
            return "server"
        if status >= 400:
            return "bad_request"
    name = type(exc).__name__.lower()
    for fragment, reason in (
        ("timeout", "timeout"),
        ("ratelimit", "rate_limit"),
        ("authentication", "auth"),
        ("permissiondenied", "auth"),
        ("notfound", "not_found"),
        ("badrequest", "bad_request"),
        ("internalserver", "server"),
        ("connection", "server"),
        ("servererror", "server"),
    ):
        if fragment in name:
            return reason
    return "unknown"


# ------------------------------------------------------------------------ JSON parse
def parse_json(text: str) -> dict:
    """Parse an LLM answer into a dict.

    Strips whitespace, <think> blocks and ```json fences, then tries json.loads.
    If that fails, extracts the substring from the first "{" to the last "}".

    Args:
        text: Raw model output.

    Returns:
        The parsed JSON object.

    Raises:
        LLMResponseFormatError: If no JSON object can be parsed (a JSON list also raises).
    """
    cleaned = _THINK_RE.sub("", text or "").strip()
    cleaned = _FENCE_RE.sub("", cleaned).strip()
    detail = cleaned[:200]
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMResponseFormatError(detail) from None
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            raise LLMResponseFormatError(detail) from None
    if not isinstance(data, dict):
        raise LLMResponseFormatError(detail)
    return data


# --------------------------------------------------------------------- SDK call layer
@functools.lru_cache(maxsize=8)
def _gemini_client(api_key: str, timeout_ms: int) -> Any:
    """Create (once per key/timeout) a google-genai client. HttpOptions.timeout is in ms."""
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_ms))


@functools.lru_cache(maxsize=8)
def _openai_client(provider: str, api_key: str, timeout_s: int, referer: str) -> Any:
    """Create (once per provider/key) an OpenAI-compatible client for Groq or OpenRouter."""
    from openai import OpenAI

    headers = None
    if provider == "openrouter":
        headers = {"HTTP-Referer": referer, "X-Title": "Safai Agent"}
    return OpenAI(
        api_key=api_key,
        base_url=OPENAI_BASE_URLS[provider],
        timeout=timeout_s,
        max_retries=0,
        default_headers=headers,
    )


def _call_gemini(
    model: str,
    prompt: str,
    system: Optional[str],
    image: Optional[tuple[bytes, str]],
    json_mode: bool,
    temperature: float,
    max_tokens: int,
    timeout_s: int,
    api_key: Optional[str] = None,
) -> str:
    """Call Gemini once and return the raw text.

    Raises:
        _EmptyResponseError: If Gemini returns no text.
        google.genai.errors.APIError: On API failures (classified by ``.code``).
    """
    from google.genai import types

    settings = get_settings()
    client = _gemini_client(api_key or _api_key("gemini", settings) or "", timeout_s * 1000)
    contents: list[Any] = []
    if image is not None:
        contents.append(types.Part.from_bytes(data=image[0], mime_type=image[1]))
    contents.append(prompt)
    config = types.GenerateContentConfig(
        system_instruction=system,
        temperature=temperature,
        max_output_tokens=max_tokens,
        response_mime_type="application/json" if json_mode else None,
    )
    response = client.models.generate_content(model=model, contents=contents, config=config)
    text = response.text
    if not text or not text.strip():
        raise _EmptyResponseError("Gemini returned no text")
    return text


def _call_openai_compat(
    provider: str,
    model: str,
    prompt: str,
    system: Optional[str],
    image: Optional[tuple[bytes, str]],
    json_mode: bool,
    temperature: float,
    max_tokens: int,
    timeout_s: int,
    api_key: Optional[str] = None,
) -> str:
    """Call Groq or OpenRouter (OpenAI-compatible) once and return the raw text.

    Raises:
        _EmptyResponseError: If the answer is empty.
        openai.APIError subclasses: On API failures.
    """
    settings = get_settings()
    client = _openai_client(
        provider, api_key or _api_key(provider, settings) or "", timeout_s, settings.app_base_url
    )
    messages: list[dict[str, Any]] = []
    if system:
        messages.append({"role": "system", "content": system})
    if image is not None:
        b64 = base64.b64encode(image[0]).decode("ascii")
        content: Any = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{image[1]};base64,{b64}"}},
        ]
    else:
        content = prompt
    messages.append({"role": "user", "content": content})

    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if provider == "groq":
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if model.startswith("openai/gpt-oss"):
            kwargs["reasoning_effort"] = "low"  # keep reasoning from eating max_tokens
    resp = client.chat.completions.create(**kwargs)
    text = resp.choices[0].message.content if resp.choices else None
    text = _THINK_RE.sub("", text or "").strip()
    if not text:
        raise _EmptyResponseError(f"{provider} returned no text")
    return text


# ---------------------------------------------------------------------- fallback chain
def _dispatch(
    provider: str, model: str, call_args: dict, timeout_s: int, api_key: Optional[str] = None
) -> str:
    """Call the right private function (looked up at call time so tests can patch them)."""
    common = dict(
        model=model,
        prompt=call_args["prompt"],
        system=call_args["system"],
        image=call_args["image"],
        json_mode=call_args["json_mode"],
        temperature=call_args["temperature"],
        max_tokens=call_args["max_tokens"],
        timeout_s=timeout_s,
        api_key=api_key,
    )
    if provider == "gemini":
        return _call_gemini(**common)
    return _call_openai_compat(provider=provider, **common)


def _attempt(
    provider: str,
    model: str,
    call_args: dict,
    settings: Settings,
    api_key: Optional[str] = None,
) -> tuple[Optional[LLMResponse], str]:
    """Try one provider key (with one quick retry on server errors).

    Returns:
        (response, "") on success, or (None, failure_reason).
    """
    reason = "unknown"
    for attempt in range(2):
        started = time.perf_counter()
        try:
            text = _dispatch(provider, model, call_args, settings.llm_timeout_seconds, api_key)
            if not text or not text.strip():
                raise _EmptyResponseError(f"{provider} returned no text")
            if call_args["json_mode"]:
                parse_json(text)
            latency_ms = int((time.perf_counter() - started) * 1000)
            return LLMResponse(text=text, provider=provider, model=model, latency_ms=latency_ms), ""
        except Exception as exc:  # noqa: BLE001 - every SDK error is classified
            reason = _classify_error(exc)
            logger.debug("%s attempt %d failed: %s: %s", provider, attempt + 1, type(exc).__name__, reason)
            if reason == "server" and attempt == 0:
                time.sleep(_RETRY_DELAY_S)
                continue
            break
    return None, reason


def _handle_failure(provider: str, model: str, reason: str, remaining: Sequence[str]) -> None:
    """Apply the cooldown for ``reason`` and log the provider switch."""
    seconds = COOLDOWN_SECONDS.get(reason)
    if seconds:
        _start_cooldown(provider, seconds)
    if reason in ("auth", "not_found"):
        fix = "check the API key" if reason == "auth" else f"check the model ID '{model}'"
        logger.error("%s failed (%s): developer must %s in secrets.", provider, reason, fix)
    target = f"falling back to {remaining[0]}" if remaining else "no providers left"
    logger.info("%s failed (%s), %s", provider, reason, target)


def _run_chain(task: str, call_args: dict, *, only: Optional[str] = None) -> LLMResponse:
    """Run the provider chain for a 'text' or 'image' task.

    Args:
        task: "text" or "image" (decides which model each provider uses).
        call_args: prompt, system, image, json_mode, temperature, max_tokens.
        only: Force a single provider (used by the smoke test).

    Returns:
        The first successful LLMResponse.

    Raises:
        AllProvidersFailedError: If every provider is unconfigured, cooling down or failed.
    """
    settings = get_settings()
    providers = (only,) if only else PROVIDER_ORDER
    failures: list[str] = []
    for index, provider in enumerate(providers):
        slots = _key_slots(provider, settings)
        if not slots:
            failures.append(f"{provider}: not_configured")
            continue
        model = _model_for(provider, task, settings)
        for key_index, (slot, key) in enumerate(slots):
            personal = ":user-" in slot
            left = _seconds_left(slot)
            if left > 0:
                failures.append(f"{slot}: cooling_down ({left}s left)")
                continue
            response, reason = _attempt(provider, model, call_args, settings, key)
            _record(provider, response is not None, reason, personal)
            if response is not None:
                return response
            failures.append(f"{slot}: {reason}")
            later = [name for name, _ in slots[key_index + 1:]] + list(providers[index + 1:])
            _handle_failure(slot, model, reason, later)
            if reason in ("not_found", "bad_request") and not personal:
                break  # model problem, not a key problem: other app keys would fail the same way
    raise AllProvidersFailedError("; ".join(failures))


# ------------------------------------------------------------------------- public API
def _build_call_args(
    prompt: str,
    system: Optional[str],
    image: Optional[tuple[bytes, str]],
    json_mode: bool,
    temperature: float,
    max_tokens: int,
) -> dict:
    """Assemble the shared argument dict (adds the JSON instruction when needed)."""
    return {
        "prompt": prompt + JSON_SUFFIX if json_mode else prompt,
        "system": system,
        "image": image,
        "json_mode": json_mode,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }


def generate_text(
    prompt: str,
    system: Optional[str] = None,
    *,
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 1024,
) -> LLMResponse:
    """Generate text with automatic provider fallback.

    Args:
        prompt: The user prompt.
        system: Optional system instruction.
        json_mode: Ask for (and verify) a JSON object answer.
        temperature: Sampling temperature.
        max_tokens: Maximum output tokens.

    Returns:
        LLMResponse with text, provider, model and latency.

    Raises:
        AllProvidersFailedError: If no provider could answer.
    """
    args = _build_call_args(prompt, system, None, json_mode, temperature, max_tokens)
    return _run_chain("text", args)


def analyze_image(
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    system: Optional[str] = None,
    *,
    json_mode: bool = True,
    temperature: float = 0.1,
    max_tokens: int = 1024,
) -> LLMResponse:
    """Analyse an image with automatic provider fallback.

    Args:
        image_bytes: Image data (already resized by prepare_for_llm, under 4 MB).
        mime_type: e.g. "image/jpeg".
        prompt: What to ask about the image.
        system: Optional system instruction.
        json_mode: Ask for (and verify) a JSON object answer.
        temperature: Sampling temperature.
        max_tokens: Maximum output tokens.

    Returns:
        LLMResponse with text, provider, model and latency.

    Raises:
        InvalidImageError: If ``image_bytes`` is empty.
        AllProvidersFailedError: If no provider could answer.
    """
    if not image_bytes:
        raise InvalidImageError("analyze_image called with empty image bytes")
    args = _build_call_args(prompt, system, (image_bytes, mime_type), json_mode, temperature, max_tokens)
    return _run_chain("image", args)


def provider_status() -> list[dict]:
    """Report each provider's state for the sidebar, in chain order.

    Returns:
        [{"provider", "configured", "keys", "cooling_down", "seconds_left", "model"}, ...]
        A provider is "cooling_down" only when every one of its keys is cooling down.
    """
    settings = get_settings()
    status = []
    for provider in PROVIDER_ORDER:
        slots = _key_slots(provider, settings)
        lefts = [_seconds_left(slot) for slot, _ in slots]
        left = min(lefts) if lefts else 0
        status.append(
            {
                "provider": provider,
                "configured": bool(slots),
                "keys": len(slots),
                "personal_key": any(":user-" in slot for slot, _ in slots),
                "cooling_down": left > 0,
                "seconds_left": left,
                "model": _model_for(provider, "text", settings),
            }
        )
    return status


def _smoke_test() -> None:
    """Call each configured provider on its own and print the result."""
    logging.basicConfig(level=logging.INFO)
    reset_cooldowns()
    settings = get_settings()
    for provider in PROVIDER_ORDER:
        if not _api_key(provider, settings):
            print(f"{provider:<11} SKIPPED (no key)")
            continue
        args = _build_call_args("Say OK", None, None, False, 0.0, 32)
        try:
            result = _run_chain("text", args, only=provider)
            print(f"{provider:<11} OK   {result.latency_ms} ms  model={result.model}  reply={result.text[:40]!r}")
        except AllProvidersFailedError as exc:
            print(f"{provider:<11} FAIL {exc.detail}")


if __name__ == "__main__":
    _smoke_test()
