import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.main import create_app
from app.oidc_config import OidcConfig
from app.runtime import Runtime


def export(filename, runtime):
    Path(filename).write_text(
        json.dumps(create_app(runtime=runtime).openapi(), indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    export(
        "openapi.json",
        Runtime(
            "production",
            auth_mode="oidc",
            oidc=OidcConfig(
                "https://auth.example.com",
                "openapi-client",
                "not-a-secret",
                "https://billing.example.com/api/auth/callback",
                "https://billing.example.com",
            ),
        ),
    )
    with TemporaryDirectory() as workspace:
        export(
            "openapi.local.json",
            Runtime.environment(
                {
                    "APP_MODE": "local",
                    "LOCAL_DATABASE_PATH": str(Path(workspace) / "workspace.sqlite3"),
                }
            ),
        )
