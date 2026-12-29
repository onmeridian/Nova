"""Owner-scoped Dashboard API endpoint providing live metrics and activity."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from nova.auth.dependencies import get_current_user
from nova.dashboard.service import (
    DEFAULT_HUNG_RUN_THRESHOLD_SECONDS,
    get_dashboard_summary,
)

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/summary")
async def dashboard_summary(
    activity_limit: int = Query(default=10, ge=1, le=50),
    hung_threshold_seconds: int = Query(
        default=DEFAULT_HUNG_RUN_THRESHOLD_SECONDS, ge=30, le=86400
    ),
    current_user: dict = Depends(get_current_user),
):
    """Return live dashboard data strictly scoped to the authenticated user."""
    return await get_dashboard_summary(
        str(current_user["_id"]),
        activity_limit=activity_limit,
        hung_threshold_seconds=hung_threshold_seconds,
    )
