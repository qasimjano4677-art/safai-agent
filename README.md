# ♻️ Safai Agent

**Report garbage in 1 minute. AI does the rest, end to end.**

A citizen uploads one photo. Three AI agents verify it, write a formal complaint in English and Urdu, **email it to the responsible department automatically**, track it on a public map, **send a reminder if it isn't cleaned in 48 hours**, email each department a **daily priority digest**, and **close it only when an "after" photo proves the spot is clean.**

> Safai Agent is an independent student project, not affiliated with the Government of Punjab or Suthra Punjab. For urgent issues call 1139.

## The end-to-end loop

```mermaid
flowchart LR
    A[📸 Citizen uploads photo] --> B[Agent 1 Reporter<br/>is it waste? type, severity, location]
    B -- not waste --> X[Rejected with reason]
    B --> C{Duplicate within 50 m?}
    C -- yes --> D[👍 Added as confirmation]
    C -- no --> E[Agent 2 Complaint writer<br/>English + Urdu, department]
    E --> F[Agent 3 Tracker<br/>tracking ID, map pin, alert]
    F --> G[📨 Auto-email to department<br/>status: Sent to department]
    G --> H{Cleaned within 48 h?}
    H -- no --> I[⚠️ Reminder email + black 'overdue' pin]
    H -- after photo --> J[AI compares before/after]
    J -- clean & same place --> K[✅ Resolved + citizen emailed]
```

Every morning a GitHub Action also emails each department **one prioritised digest** of its open complaints.

## Project structure

| Folder / file | What it does |
| --- | --- |
| `app.py` | Report page (home) |
| `pages/1_Track_Complaint.py` | Track by ID or phone, upload the "after" photo, add the government's complaint number |
| `pages/2_Area_Map.py` | Public map, stats, "Near me" feed, 👍 "I see this too" |
| `pages/3_Officer_Panel.py` | Demo department view (PIN): change status, run reminders/digest on demand |
| `core/llm_gateway.py` | Gemini → Groq → OpenRouter fallback, several keys per provider (M2) |
| `core/config.py` | All settings from Streamlit secrets / env vars (M2) |
| `core/pipeline.py` | Runs Agent 1 → 2 → 3 → email |
| `agents/reporter.py` | Agent 1: photo check, classification, location, after-photo check |
| `agents/complaint.py` | Agent 2: English + Urdu complaint, AI with a template fallback |
| `agents/tracker.py` | Agent 3: storage, IDs, duplicates, status, dispatch, escalation, digest (M5) |
| `services/` | Images, geocoding, routing, email (SMTP), Telegram, maps, database |
| `data/departments.json` | One department per Punjab district (fill verified emails here) |
| `scripts/seed_demo_data.py` | 12 demo complaints for the map |
| `scripts/run_daily_jobs.py` + `.github/workflows/daily_jobs.yml` | Daily reminders + digests |
| `tests/` | 86 tests, no internet or keys needed |

## Run it on your laptop

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Mac/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml   # Mac/Linux: cp ...
# edit .streamlit/secrets.toml: at least one AI key; Gmail settings for auto-email
pytest                                  # 86 passed
python -m core.llm_gateway              # checks each AI key for real
python -m scripts.seed_demo_data --reset
streamlit run app.py
```

## Automatic email (Gmail, free)

1. Create a new Gmail account for the project (e.g. `safai.agent.demo@gmail.com`).
2. Google Account → Security → turn on **2-Step Verification**.
3. Google Account → search **"App passwords"** → create one named "Safai Agent" → copy the 16 letters.
4. In secrets: `SMTP_USER` = that Gmail, `SMTP_PASSWORD` = the 16 letters, `DEMO_DEPARTMENT_EMAIL` = the inbox that plays "the department" in the demo.

`DEMO_MODE = true` sends **every** department email to the demo inbox, so real officials are never spammed. For real use, add official emails to `data/departments.json` (checked on the department's official website, with `"verified": true`) and set `DEMO_MODE = false`.

## Deploy (Streamlit Community Cloud + Supabase, free)

1. **Supabase:** create a free project → SQL Editor → paste `sql/supabase_schema.sql` → Run. Copy the Project URL and the `service_role` key (Project Settings → API).
2. **GitHub:** push this repo (public). Check `.streamlit/secrets.toml` is **not** pushed.
3. **Streamlit Cloud:** share.streamlit.io → Create app → your repo → branch `main` → file `app.py` → Advanced settings → Python 3.11 → paste your secrets with `STORAGE_BACKEND = "supabase"` → Deploy.
4. Put the app's URL in `APP_BASE_URL` (secrets) so email links work.
5. **Daily jobs:** GitHub repo → Settings → Secrets and variables → Actions → add `SUPABASE_URL`, `SUPABASE_KEY`, `SMTP_USER`, `SMTP_PASSWORD`, `DEMO_DEPARTMENT_EMAIL`, `APP_BASE_URL`. Test it with Actions → Daily jobs → Run workflow.

Free-tier reminders: Streamlit apps sleep when idle (open it 10 minutes before judging). Supabase pauses after about a week without activity (open the dashboard the day before).

## Known limitations

- There is no public government API, so departments receive **email**. Whether they act is outside our control. Safai Agent supplies delivery, reminders, public accountability (overdue pins) and proof of cleanup.
- Department emails in `data/departments.json` are empty until someone verifies them on official websites.
- Nominatim geocoding is limited to 1 request per second (fine for a demo).
- Free AI tiers have daily limits; add more keys (comma-separated) if needed.

## Team

| Role | Owner |
| --- | --- |
| M1 PRD + complaint agent + testing | Haleema Sadia |
| M2 ALLM gateway + config | Kashaf ul Eman |
| M3 Agent 1 reporting agent | Ahmad Shayan |
| M4 Didn't participated | Eman |
| M5 Lead: UI + pipeline + integration + tracking agent + v1.1 end-to-end loop | Muhammad Qasim Ali |
