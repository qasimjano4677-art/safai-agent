# LLM Gateway (core/llm_gateway.py)

Every AI call in Safai Agent goes through this module. It tries **Gemini → Groq → OpenRouter** and moves to the next provider automatically when one fails.

## How to call it

Always import the module, never the functions (so tests can mock it):

```python
from core import llm_gateway

# Text
reply = llm_gateway.generate_text("Write a 2-line summary", system="You are concise.")
print(reply.text, reply.provider, reply.model, reply.latency_ms)

# Image (bytes from services.image_utils.prepare_for_llm, under 4 MB)
reply = llm_gateway.analyze_image(jpeg_bytes, "image/jpeg", PROMPT, system=SYSTEM_PROMPT)
data = llm_gateway.parse_json(reply.text)   # dict, or raises LLMResponseFormatError
```

- `analyze_image` defaults to `json_mode=True`; the gateway already checks that the answer parses, so `parse_json` will normally succeed.
- Failures raise `AllProvidersFailedError` (`e.user_message` is safe to show; `e.detail` lists each provider's reason).
- `llm_gateway.provider_status()` feeds the sidebar: `[{"provider", "configured", "cooling_down", "seconds_left", "model"}, ...]`.

## Mocking it in tests

```python
from core import llm_gateway
from core.schemas import LLMResponse

def fake(*args, **kwargs):
    return LLMResponse(text='{"is_waste": true}', provider="gemini", model="fake", latency_ms=1)

monkeypatch.setattr(llm_gateway, "analyze_image", fake)
monkeypatch.setattr(llm_gateway, "generate_text", fake)
```

To test the gateway itself, patch the private calls instead:
`monkeypatch.setattr(llm_gateway, "_call_gemini", fake_str)` and `monkeypatch.setattr(llm_gateway, "_call_openai_compat", fake_str)` (they return plain strings and receive keyword arguments).

## How fallback works

1. A provider is skipped if it has no key or is cooling down.
2. Otherwise it is called once. In `json_mode` the answer must parse as a JSON object, or it counts as `bad_format`.
3. On failure the reason is classified and a cooldown starts:

| Reason | Cooldown | Notes |
| --- | --- | --- |
| rate_limit (429) | 60 s | |
| server (5xx, connection) | 20 s | one quick retry after 1.5 s first |
| timeout | 20 s | |
| auth (401/403, invalid key) | 1 hour | logs an ERROR |
| not_found (404) | 1 hour | wrong or retired model ID; logs an ERROR |
| bad_request, empty, bad_format, unknown | none | |

4. If every provider fails, `AllProvidersFailedError` is raised.

## Changing models or keys

Set them in `.streamlit/secrets.toml` (local) or Streamlit Cloud → App settings → Secrets: `GEMINI_MODEL`, `GROQ_VISION_MODEL`, `GROQ_TEXT_MODEL`, `OPENROUTER_MODEL`. No code change or redeploy is needed beyond a restart. Run `python -m core.llm_gateway` (with keys in environment variables) to check each provider on its own.

Defaults (checked 2026-12-18): `gemini-3.8-flash`, `qwen/qwen3.8-27b` (Groq vision), `openai/gpt-oss-120b` (Groq text), `google/gemma-4-31b-it:free` (OpenRouter).

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Log: `gemini failed (auth)` | Wrong, expired or restricted key (Gemini reports a bad key as 400) | Create a new key; update secrets |
| Log: `groq failed (not_found)` | Model ID retired or misspelled | Check console.groq.com/docs/models; set the secret |
| `failed (rate_limit)` | Free-tier limit hit | Wait 60 s; the next provider is used meanwhile |
| `failed (empty)` | Safety filter, or reasoning used up `max_tokens` | Rephrase, or raise `max_tokens` |
| `failed (bad_format)` | Model ignored the JSON instruction | Usually self-heals via fallback; shorten the prompt |
| `AllProvidersFailedError`, detail says `not_configured` | No keys in secrets/env | Add at least one key |
| `AllProvidersFailedError`, detail says `cooling_down` | All providers recently failed | Wait; check `provider_status()` |

## Several keys per provider (added by the lead in v1.1)

Any key secret can hold a comma-separated list:

```toml
GEMINI_API_KEY = "key-from-account-1,key-from-account-2"
GROQ_API_KEY = "groq-key-1,groq-key-2"
```

Order of attempts: gemini#1 → gemini#2 → groq#1 → groq#2 → openrouter. Each key gets its own cooldown, so a rate-limited key is skipped for 60 s while the others keep working. Gemini quota is per Google Cloud **project**, so extra Gemini keys only help if they come from different accounts/projects. `provider_status()` now also returns `"keys"` (how many are configured).
