import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.mark.parametrize("database_url", ["empty"], indirect=True)
def test_clean_database_can_be_migrated_and_second_run_is_a_noop(
    database_url, identity_provider
):
    environment = {**os.environ, "DATABASE_URL": database_url}
    command = [sys.executable, "-m", "app.migrate"]
    first = subprocess.run(
        command, env=environment, capture_output=True, text=True, timeout=20
    )
    assert first.returncode == 0, first.stderr
    assert "Applied 5 migration(s)" in first.stdout
    second = subprocess.run(
        command, env=environment, capture_output=True, text=True, timeout=20
    )
    assert second.returncode == 0, second.stderr
    assert "Applied 0 migration(s)" in second.stdout
    url, token = identity_provider
    with TestClient(create_app(database_url=database_url, supabase_url=url)) as client:
        headers = {"Authorization": f"Bearer {token()}"}
        assert client.get("/api/v1/me", headers=headers).status_code == 200
        assert (
            client.post("/api/v1/drafts", json={}, headers=headers).status_code == 201
        )
