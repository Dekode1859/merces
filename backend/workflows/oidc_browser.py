"""Run the full login browser tests against a loopback test identity provider."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from workflows.frontend import main
from workflows.oidc_provider import CLIENT_ID, CLIENT_SECRET, oidc_provider


def run():
    with tempfile.TemporaryDirectory(prefix="merces-oidc-") as directory:
        with oidc_provider(interactive=True) as provider:
            origin = "http://127.0.0.1:5187"
            redirect = origin + "/api/auth/callback"
            provider.redirects.add(redirect)
            environment = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith("DEV_")
                and k not in ("AUTH_MODE", "DATABASE_BACKEND", "OIDC_REDIRECT_URI")
            }
            environment.update(
                APP_MODE="development",
                DEV_DATABASE_PATH=str(Path(directory) / "workspace.sqlite3"),
                OIDC_ISSUER=provider.url,
                OIDC_CLIENT_ID=CLIENT_ID,
                OIDC_CLIENT_SECRET=CLIENT_SECRET,
                FRONTEND_URL=origin,
            )
            with patch.dict(os.environ, environment, clear=True):
                with patch.object(sys, "argv", ["oidc_browser", "--port", "5187"]):
                    main()


if __name__ == "__main__":
    try:
        run()
    except subprocess.SubprocessError:
        raise SystemExit("Browser test server stopped unexpectedly.") from None
