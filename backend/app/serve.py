"""Validate deployed configuration before starting Uvicorn's worker supervisor."""

import os
import sys

from app.runtime import Runtime


def main():
    runtime = Runtime.environment(os.environ)
    if runtime.mode not in ("staging", "production"):
        raise SystemExit(
            "The deployment image requires APP_MODE=staging or production."
        )
    try:
        workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
    except ValueError:
        raise SystemExit("WEB_CONCURRENCY must be a positive integer.") from None
    if workers < 1:
        raise SystemExit("WEB_CONCURRENCY must be a positive integer.")
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--workers",
            str(workers),
            "--timeout-graceful-shutdown",
            "30",
            "--no-server-header",
        ],
    )


if __name__ == "__main__":
    main()
