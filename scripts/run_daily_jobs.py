"""Daily automation: overdue reminders + one digest email per department.

Runs every morning from GitHub Actions (.github/workflows/daily_jobs.yml), or by hand:
    python -m scripts.run_daily_jobs
Needs the same settings as the app (as environment variables): Supabase + SMTP.
"""
from __future__ import annotations

import logging

from agents import tracker
from core.config import get_settings
from services import mailer


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    print(f"Storage: {settings.storage_backend} | Email configured: {mailer.is_configured()} "
          f"| Demo mode: {settings.demo_mode}")
    escalated = tracker.escalate_overdue()
    print(f"Overdue reminders: {len(escalated)} {escalated}")
    digests = tracker.send_daily_digest()
    print(f"Digests sent: {digests or 'none'}")


if __name__ == "__main__":
    main()
