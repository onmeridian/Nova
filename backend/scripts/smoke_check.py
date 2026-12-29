"""Smoke test: boot the real FastAPI app and call it, without Mongo or any LLM.

    python scripts/smoke_check.py

Fails if the app cannot be imported, a route is registered twice, the
OpenAPI schema cannot be built (a broken request or response model), or the
health endpoints AKS probes do not answer. Startup work that needs Mongo
(the lifespan) is not run, so this works on any machine and in CI.
"""

from __future__ import annotations

import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The routes AKS and the frontend rely on. Each must answer 200 with JSON.
MUST_ANSWER = ("/", "/health", "/api/health")
# Fewer routes than this means routers silently failed to register.
MIN_ROUTES = 50


def main() -> int:
    os.environ.setdefault("APP_ENV", "test")
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    problems: list[str] = []

    started = time.time()
    try:
        from fastapi.testclient import TestClient

        from main import app
    except Exception as exc:  # any import-time crash is the finding
        import traceback

        traceback.print_exc()
        print(f"The app does not import: {type(exc).__name__}: {exc}")
        return 1
    print(f"App imported in {time.time() - started:.1f}s")

    # Not used as a context manager, so the lifespan (Mongo, warmups) is skipped.
    client = TestClient(app, raise_server_exceptions=False)

    for path in MUST_ANSWER:
        response = client.get(path)
        if response.status_code != 200:
            problems.append(f"GET {path} answered {response.status_code}: {response.text[:200]}")
        elif "application/json" not in response.headers.get("content-type", ""):
            problems.append(f"GET {path} did not answer JSON")
    health = client.get("/health")
    if health.status_code == 200 and health.json().get("status") != "healthy":
        problems.append(f"/health reports {health.json().get('status')!r}, not 'healthy'")

    schema = client.get("/openapi.json")
    if schema.status_code != 200:
        problems.append(f"The OpenAPI schema does not build ({schema.status_code}): {schema.text[:300]}")
    else:
        operations = sum(len(methods) for methods in schema.json().get("paths", {}).values())
        print(f"OpenAPI schema: {operations} operations")
        if operations < MIN_ROUTES:
            problems.append(f"Only {operations} API operations registered (expected at least {MIN_ROUTES})")

    seen = Counter(
        (method, route.path)
        for route in app.routes
        for method in (getattr(route, "methods", None) or ())
        if method != "HEAD"
    )
    duplicates = sorted(f"{method} {path}" for (method, path), count in seen.items() if count > 1)
    if duplicates:
        problems.append("Routes registered twice (the second one never runs): " + ", ".join(duplicates))

    for problem in problems:
        print("FAIL:", problem)
    if problems:
        return 1
    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
