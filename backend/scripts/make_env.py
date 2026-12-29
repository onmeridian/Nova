"""Create backend/.env from .env.example with fresh random secrets.

    python scripts/make_env.py

An existing .env is never changed.
"""

import base64
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def make_env(root: Path = ROOT) -> bool:
    """Write root/.env and return True, or return False when it already exists."""
    values = {
        "JWT_SECRET": secrets.token_urlsafe(48),
        "JWT_REFRESH_SECRET": secrets.token_urlsafe(48),
        "CREDENTIAL_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
    }
    lines = (root / ".env.example").read_text(encoding="utf-8").splitlines()
    lines = [f"{name}={values[name]}" if (name := line.split("=", 1)[0]) in values else line for line in lines]
    try:
        with (root / ".env").open("x", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except FileExistsError:
        return False
    return True


if __name__ == "__main__":
    print("Created .env with new secrets." if make_env() else ".env already exists; left unchanged.")
    sys.exit(0)
