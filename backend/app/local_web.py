"""Serve the local workspace and its built frontend from one origin."""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.main import create_app
from app.runtime import Runtime


def create_local_web(
    *, runtime: Runtime | None = None, allow_container_peers: bool = True
) -> FastAPI:
    runtime = runtime if runtime is not None else Runtime.environment(os.environ)
    if runtime.mode != "local":
        raise RuntimeError("The local web application requires APP_MODE=local.")

    application = create_app(
        runtime=runtime, allow_container_peers=allow_container_peers
    )
    web_root = Path(__file__).resolve().parents[1] / "web"
    application.mount("/", StaticFiles(directory=web_root, html=True), name="web")
    return application
