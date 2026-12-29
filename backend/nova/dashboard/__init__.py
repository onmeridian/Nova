"""Dashboard telemetry service for Nova."""

from nova.dashboard.service import (
    DEFAULT_HUNG_RUN_THRESHOLD_SECONDS,
    get_dashboard_summary,
)

__all__ = [
    "DEFAULT_HUNG_RUN_THRESHOLD_SECONDS",
    "get_dashboard_summary",
]
