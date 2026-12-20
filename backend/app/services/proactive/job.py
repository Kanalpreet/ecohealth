"""The hourly alert job (Phase 4): POST /internal/run-alerts and scripts/run_alerts_once.py.

For each user with a home location, in batches of ALERTS_BATCH_SIZE:
  1. load members, routines, alert settings, push subscriptions and today's hourly alert keys;
  2. one environment snapshot per home grid cell (CachedEnvironmentService: cache first);
  3. rules.evaluate() -> candidates; drop already-stored dedupe keys; daily cap (6);
  4. Very High / Dangerous only: optional AI sentence (max ALERTS_AI_DAILY_LIMIT per UTC day);
  5. store through alerts.create_alert() (ON CONFLICT DO NOTHING), commit per user;
  6. web push when browser_push is on and it is not quiet hours (alerts are stored anyway).
One user's failure is logged (class name only) and counted; the run continues.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal, get_engine
from app.models import Alert, User
from app.services import alerts as alert_service
from app.services import family
from app.services.environment.cache import to_cell
from app.services.environment.models import EnvironmentSnapshot
from app.services.proactive import config as cfg
from app.services.proactive import push
from app.services.proactive.ai_sentence import write_sentence
from app.services.proactive.rules import AlertCandidate, Household, HouseholdMember, evaluate
from app.services.risk import MemberProfile, RoutineInput

logger = logging.getLogger(__name__)


@dataclass
class RunCounts:
    users: int = 0
    cells: int = 0
    alerts_created: int = 0
    alerts_skipped_duplicate: int = 0
    alerts_skipped_cap: int = 0
    ai_sentences: int = 0
    pushes_sent: int = 0
    pushes_failed: int = 0
    pushes_quiet_hours: int = 0
    subscriptions_removed: int = 0
    old_alerts_deleted: int = 0
    errors: int = 0


@dataclass
class UserData:
    id: uuid.UUID
    lat: float
    lon: float
    household: Household
    browser_push: bool
    quiet_start: time
    quiet_end: time
    today_count: int
    subscriptions: list[push.Subscription]


@dataclass
class RunResult:
    counts: RunCounts = field(default_factory=RunCounts)
    alerts: list[dict] = field(default_factory=list)  # what was created (or would be, dry run)


def default_session_factory() -> Session:
    return SessionLocal(bind=get_engine())


def in_quiet_hours(local: time, start: time, end: time) -> bool:
    """Quiet window [start, end) in local time; may cross midnight (22:00-06:00)."""
    if start < end:
        return start <= local < end
    return local >= start or local < end


def _local_midnight_utc(now: datetime, tz: str) -> datetime:
    local = now.astimezone(ZoneInfo(tz))
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def _load_user(db: Session, user: User, now: datetime) -> UserData:
    members = family.list_members(db, user, with_routines=True)
    settings_row = alert_service.settings_read(alert_service.get_settings_row(db, user))
    since = _local_midnight_utc(now, user.timezone)
    keys = set(db.execute(select(Alert.dedupe_key).where(
        Alert.user_id == user.id, Alert.created_at >= since,
        Alert.dedupe_key.like(f"{cfg.DEDUPE_PREFIX}:%"))).scalars())
    household = Household(
        members=[HouseholdMember(id=m.id, name=m.name, profile=MemberProfile.model_validate(m),
                                 routines=[RoutineInput.model_validate(r) for r in m.routines]) for m in members],
        timezone=user.timezone, existing_keys=keys)
    return UserData(
        id=user.id, lat=float(user.home_lat), lon=float(user.home_lon), household=household,
        browser_push=settings_row.browser_push, quiet_start=time.fromisoformat(settings_row.quiet_start),
        quiet_end=time.fromisoformat(settings_row.quiet_end), today_count=len(keys),
        subscriptions=push.user_subscriptions(db, user.id))


def _load_batch(session_factory: Callable[[], Session], after: uuid.UUID | None, size: int, now: datetime,
                only: set[uuid.UUID] | None) -> list[UserData]:
    with session_factory() as db:
        stmt = select(User).where(User.home_lat.is_not(None), User.home_lon.is_not(None)).order_by(User.id).limit(size)
        if after is not None:
            stmt = stmt.where(User.id > after)
        if only is not None:
            stmt = stmt.where(User.id.in_(only))
        return [_load_user(db, u, now) for u in db.execute(stmt).scalars()]


def _ai_used_today(session_factory: Callable[[], Session], now: datetime) -> int:
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with session_factory() as db:
        return db.scalar(select(func.count()).select_from(Alert).where(Alert.ai_written, Alert.created_at >= midnight))


def _store(session_factory: Callable[[], Session], user_id: uuid.UUID, chosen: list[tuple[AlertCandidate, bool]],
           dry_run: bool) -> list[AlertCandidate]:
    created = []
    with session_factory() as db:
        for c, ai in chosen:
            alert = alert_service.create_alert(
                db, user_id, alert_type=c.type, level=c.level, title=c.title[:120], body=c.body[:1000],
                member_ids=c.member_ids, dedupe_key=c.dedupe_key, action_url=c.action_url, ai_written=ai)
            if alert is not None:
                created.append(c)
        if dry_run:
            db.rollback()
        else:
            db.commit()
    return created


class _AiBudget:
    def __init__(self, limit: int, used: int) -> None:
        self.left = max(0, limit - used)

    def take(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        return True


async def _process_user(u: UserData, snapshot: EnvironmentSnapshot, now: datetime, settings: Settings,
                        budget: _AiBudget, result: RunResult, dry_run: bool, use_ai: bool,
                        session_factory: Callable[[], Session]) -> None:
    counts = result.counts
    candidates = evaluate(u.household, snapshot, now)
    fresh = []
    for c in candidates:
        if c.dedupe_key in u.household.existing_keys or any(c.dedupe_key == f.dedupe_key for f in fresh):
            counts.alerts_skipped_duplicate += 1
        else:
            fresh.append(c)
    room = max(0, settings.alerts_max_per_user_day - u.today_count)
    counts.alerts_skipped_cap += max(0, len(fresh) - room)
    fresh = fresh[:room]

    chosen: list[tuple[AlertCandidate, bool]] = []
    for c in fresh:
        ai = False
        if use_ai and c.level in cfg.AI_SENTENCE_LEVELS and budget.take():
            sentence = await write_sentence(c.topic, c.level)
            if sentence and len(c.body) + 1 + len(sentence) <= 1000:
                c.body = f"{c.body} {sentence}"
                ai = True
                counts.ai_sentences += 1
            else:
                budget.left += 1  # a failed attempt does not use the daily budget
        chosen.append((c, ai))

    created = await asyncio.to_thread(_store, session_factory, u.id, chosen, dry_run)
    counts.alerts_created += len(created)
    for c in created:
        result.alerts.append({"user_id": str(u.id), **{k: v for k, v in asdict(c).items() if k != "member_ids"},
                              "member_ids": [str(m) for m in c.member_ids]})

    if dry_run or not created or not u.browser_push or not u.subscriptions or not push.configured(settings):
        return
    local = now.astimezone(ZoneInfo(u.household.timezone)).time()
    if in_quiet_hours(local, u.quiet_start, u.quiet_end):
        counts.pushes_quiet_hours += len(created)
        return
    gone: list[str] = []
    for c in created:
        for sub in u.subscriptions:
            if sub.endpoint in gone:
                continue
            outcome = await asyncio.to_thread(push.send, settings, sub, c.title, c.body, c.action_url)
            if outcome == "sent":
                counts.pushes_sent += 1
            elif outcome == "gone":
                gone.append(sub.endpoint)
            else:
                counts.pushes_failed += 1
    if gone:
        def remove() -> int:
            with session_factory() as db:
                n = push.remove_endpoints(db, gone)
                db.commit()
                return n
        counts.subscriptions_removed += await asyncio.to_thread(remove)


async def run_hourly_alerts(
    environment, *, now: datetime | None = None, settings: Settings | None = None,
    user_ids: set[uuid.UUID] | None = None, dry_run: bool = False, use_ai: bool = True,
    session_factory: Callable[[], Session] | None = None,
) -> RunResult:
    settings = settings or get_settings()
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if session_factory is None:
        session_factory = default_session_factory
    result = RunResult()
    counts = result.counts
    budget = _AiBudget(settings.alerts_ai_daily_limit, await asyncio.to_thread(_ai_used_today, session_factory, now))
    snapshots: dict[tuple, EnvironmentSnapshot | None] = {}
    after: uuid.UUID | None = None
    while True:
        batch = await asyncio.to_thread(_load_batch, session_factory, after, settings.alerts_batch_size, now, user_ids)
        if not batch:
            break
        after = batch[-1].id
        for u in batch:
            counts.users += 1
            try:
                cell = to_cell(u.lat, u.lon, settings.env_cache_grid_degrees)
                key = (cell.lat, cell.lon)
                if key not in snapshots:
                    counts.cells += 1
                    try:
                        snapshots[key] = await environment.get_snapshot(u.lat, u.lon)
                    except Exception as exc:
                        snapshots[key] = None
                        logger.warning("alerts: snapshot failed for a cell (%s)", type(exc).__name__)
                snapshot = snapshots[key]
                if snapshot is None or not u.household.members:
                    continue
                await _process_user(u, snapshot, now, settings, budget, result, dry_run, use_ai, session_factory)
            except Exception as exc:  # never fail the whole run for one user
                counts.errors += 1
                logger.warning("alerts: user failed (%s)", type(exc).__name__)
    if not dry_run and user_ids is None:
        def cleanup() -> int:
            with session_factory() as db:
                n = alert_service.cleanup_old_alerts(db, now)
                db.commit()
                return n
        try:
            counts.old_alerts_deleted = await asyncio.to_thread(cleanup)
        except Exception as exc:
            logger.warning("alerts: cleanup failed (%s)", type(exc).__name__)
    logger.info("hourly alerts: %s", asdict(counts))
    return result
