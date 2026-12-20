"""Run the Phase 4 hourly alert job once, locally, for ONE account; print the alerts.

Run from the repository root (backend virtual environment and backend/.env):

    backend\\.venv\\Scripts\\python.exe scripts\\run_alerts_once.py --email you@example.com
    backend\\.venv\\Scripts\\python.exe scripts\\run_alerts_once.py --email you@example.com --save

Default: DRY RUN. The same rules, dedupe keys and daily cap as the real job, but the
transaction is rolled back, no push is sent and no AI sentence is written: it prints the
alerts the job WOULD create now. --save stores them, sends web push (if on) and may add the
AI sentence to Very High / Dangerous alerts, exactly like POST /internal/run-alerts.
Prints alert text and counts only (never coordinates, keys or secrets).
"""

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.core.config import ConfigurationError, get_settings  # noqa: E402
from app.models import User  # noqa: E402
from app.services.environment import CachedEnvironmentService  # noqa: E402
from app.services.proactive.job import default_session_factory, run_hourly_alerts  # noqa: E402


async def run(email: str, save: bool) -> int:
    with default_session_factory() as db:
        user = db.execute(select(User).where(User.email == email.strip().lower())).scalar_one_or_none()
        if user is None:
            print("No user with that email.")
            return 1
        if user.home_lat is None:
            print("This user has no home location: the job skips them.")
            return 1
        user_id = user.id
    async with CachedEnvironmentService.create() as environment:
        result = await run_hourly_alerts(environment, user_ids={user_id}, dry_run=not save, use_ai=save)
    print(("SAVED" if save else "DRY RUN (nothing stored, nothing pushed)") + f": {len(result.alerts)} alert(s)")
    for a in result.alerts:
        print(f"\n[{a['type']} | {a['level']}] {a['title']}\n  {a['body']}\n  rule={a['rule']} "
              f"members={len(a['member_ids'])} open={a['action_url']} key={a['dedupe_key']}")
    print("\nCounts:", {k: v for k, v in vars(result.counts).items() if v})
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the hourly alert job once for one account.")
    parser.add_argument("--email", required=True, help="email of an existing EcoHealth user")
    parser.add_argument("--save", action="store_true", help="store the alerts and send push (default: dry run)")
    args = parser.parse_args()
    try:
        get_settings()
    except ConfigurationError as exc:
        print(exc)
        return 1
    return asyncio.run(run(args.email, args.save))


if __name__ == "__main__":
    sys.exit(main())
