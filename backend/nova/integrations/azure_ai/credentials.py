"""Chooses which Azure credentials one service call uses."""

from __future__ import annotations

from nova.settings import settings


def resolve_credentials(credentials: dict | None, *names: str) -> tuple[str, ...]:
    """All values from the caller's credentials, or all from the platform settings.

    The two are never mixed: a blank key beside a user's endpoint must stay blank,
    or the platform key would be sent to an address the user chose.
    """
    creds = credentials or {}
    if any(name in creds for name in names):
        return tuple(str(creds.get(name) or "").strip() for name in names)
    return tuple(str(getattr(settings, name, "") or "").strip() for name in names)
