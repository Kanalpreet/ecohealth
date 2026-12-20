"""POST /internal/run-alerts: the hourly alert job, called by GitHub Actions (Phase 4).

Protected by the shared secret header X-Cron-Secret (ALERTS_CRON_SECRET, compared in
constant time), checked BEFORE anything else runs. Unset secret -> 503 (the endpoint is
off); wrong or missing header -> 401. Returns counts only (no user data).
"""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.api.deps import SettingsDep
from app.api.risk import get_environment
from app.services.proactive.job import RunCounts, run_hourly_alerts

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


def require_cron_secret(
    settings: SettingsDep, x_cron_secret: Annotated[str | None, Header(max_length=200)] = None
) -> None:
    expected = settings.alerts_cron_secret
    if expected is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Alert job is not configured")
    if not x_cron_secret or not secrets.compare_digest(x_cron_secret.encode(), expected.get_secret_value().encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")


@router.post("/run-alerts", response_model=RunCounts, dependencies=[Depends(require_cron_secret)])
async def run_alerts(request_settings: SettingsDep, environment=Depends(get_environment)) -> RunCounts:
    result = await run_hourly_alerts(environment, settings=request_settings)
    return result.counts
