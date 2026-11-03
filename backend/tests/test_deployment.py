import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.runtime import Runtime


def deployed_environment(mode):
    return {
        "APP_MODE": mode,
        "SUPABASE_URL": "https://staging.supabase.co",
        "SUPABASE_SECRET_KEY": "sb_secret_build_check",
        "OIDC_ISSUER": "https://auth.example.com",
        "OIDC_CLIENT_ID": "staging-client",
        "OIDC_CLIENT_SECRET": "build-check-secret",
        "FRONTEND_URL": "https://staging.example.com",
    }


@pytest.mark.parametrize("mode", ["staging", "production"])
def test_deployed_api_requires_real_authentication(mode):
    runtime = Runtime.environment(deployed_environment(mode))
    assert runtime.local_path is None
    assert runtime.auth_mode == "oidc"
    assert runtime.database_backend == "supabase-rest"
    assert runtime.oidc.secure
    with TestClient(create_app(runtime=runtime)) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/auth/session").json() == {"authenticated": False}
        assert client.get("/api/v1/me").status_code == 401
        assert client.post("/internal/development/session").status_code == 404


@pytest.mark.parametrize("mode", ["staging", "production"])
@pytest.mark.parametrize(
    "changes",
    [
        {"SUPABASE_URL": "", "SUPABASE_SECRET_KEY": ""},
        {"SUPABASE_SECRET_KEY": ""},
        {"DATABASE_BACKEND": "sqlite"},
        {"AUTH_MODE": "development"},
        {"DEV_DATABASE_PATH": "/tmp/workspace.sqlite3"},
        {"DEV_ACCOUNT_ID": "11111111-1111-4111-8111-111111111111"},
        {"DEV_AUTH_SIGNING_KEY": "x" * 48},
        {"OIDC_CLIENT_SECRET": ""},
        {"OIDC_ISSUER": "http://127.0.0.1:9000"},
        {"FRONTEND_URL": "http://127.0.0.1:5173"},
        {"SUPABASE_URL": "", "DATABASE_URL": "sqlite:///tmp/workspace.sqlite3"},
    ],
)
def test_deployed_api_rejects_missing_services_and_local_configuration(mode, changes):
    with pytest.raises(RuntimeError):
        Runtime.environment({**deployed_environment(mode), **changes})


@pytest.mark.parametrize("workers", ["0", "-1", "invalid"])
def test_invalid_worker_configuration_exits_before_starting_supervisor(workers):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("DEV_")
        and key not in ("AUTH_MODE", "DATABASE_BACKEND", "OIDC_REDIRECT_URI")
    }
    result = subprocess.run(
        [sys.executable, "-m", "app.serve"],
        env={**env, **deployed_environment("staging"), "WEB_CONCURRENCY": workers},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "WEB_CONCURRENCY must be a positive integer" in result.stderr
