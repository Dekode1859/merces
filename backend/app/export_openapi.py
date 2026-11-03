import json
from pathlib import Path

from app.main import create_app
from app.oidc_config import OidcConfig
from app.runtime import Runtime

if __name__ == "__main__":
    Path("openapi.json").write_text(
        json.dumps(
            create_app(
                runtime=Runtime(
                    "production",
                    auth_mode="oidc",
                    oidc=OidcConfig(
                        "https://auth.dekode.live",
                        "openapi-client",
                        "not-a-secret",
                        "https://merces.dekode.live/api/auth/callback",
                        "https://merces.dekode.live",
                    ),
                )
            ).openapi(),
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
