"""Dev helper: create a few realistic SAMPLE alerts for one user (UI testing).

Run from the repository root (uses the backend virtual environment and backend/.env):

    backend\\.venv\\Scripts\\python.exe scripts\\seed_alerts.py --email you@example.com

- Refuses to run when APP_ENV is "production".
- Goes through create_alert() with fixed dedupe keys ("seed:1" ...), so running it again
  does not create duplicates.
- Sample alerts are labelled "(sample)" in their body. Prints counts only.
"""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.config import ConfigurationError, get_settings  # noqa: E402
from app.core.database import SessionLocal, get_engine  # noqa: E402
from app.models import FamilyMember, Trip, User  # noqa: E402
from app.services.alerts import create_alert  # noqa: E402

SAMPLES = [
    ("family", "High", "Daily brief: High risk today", "Poor air near home this morning. Plan outdoor time for the afternoon. (sample)"),
    ("air", "Very High", "Air quality worsening tonight", "PM2.5 is forecast to stay high until morning. Keep windows closed. (sample)"),
    ("weather", "Moderate", "Temperature to drop by 7 °C", "Cooler tomorrow morning: wear warm layers. (sample)"),
    ("air", "High", "Poor air in the morning", "Air is worst before 9 AM; the afternoon looks better. (sample)"),
    ("travel", "High", "Trip reminder: altitude", "Rest 48 hours in Leh before going higher. See the Trip Health Plan. (sample)"),
    ("weather", "Low", "Pleasant weekend", "Low risk for the whole family on Saturday afternoon. (sample)"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Create sample alerts for one user (development only).")
    parser.add_argument("--email", required=True, help="email of an existing EcoHealth user")
    args = parser.parse_args()

    try:
        settings = get_settings()
    except ConfigurationError:
        print("backend/.env is not configured (see backend/.env.example).")
        return 2
    if settings.app_env == "production":
        print("Refusing to seed sample alerts: APP_ENV is production.")
        return 1

    with SessionLocal(bind=get_engine()) as db:
        user = db.execute(select(User).where(User.email == args.email.strip().lower())).scalar_one_or_none()
        if user is None:
            print("No user with that email.")
            return 1
        members = list(db.execute(
            select(FamilyMember.id).where(FamilyMember.user_id == user.id).order_by(FamilyMember.created_at).limit(2)
        ).scalars())
        trip_id = db.execute(
            select(Trip.id).where(Trip.user_id == user.id).order_by(Trip.created_at.desc()).limit(1)
        ).scalar_one_or_none()

        created = 0
        for number, (alert_type, level, title, body) in enumerate(SAMPLES, start=1):
            alert = create_alert(
                db, user.id, alert_type=alert_type, level=level, title=title, body=body,
                member_ids=members if alert_type in ("family", "travel") else [],
                trip_id=trip_id if alert_type == "travel" else None,
                dedupe_key=f"seed:{number}",
            )
            created += alert is not None
        db.commit()
    print(f"Created {created} sample alert(s); {len(SAMPLES) - created} already existed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
