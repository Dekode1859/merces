import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Invoice Management API", version="0.1.0")

# Local development uses Vite's proxy. Set explicit origins for a separate CDN.
allowed_origins = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET"],
        allow_headers=["Authorization", "Content-Type"],
    )


@app.get("/api/health", tags=["health"])
def health() -> dict[str, str]:
    """Process liveness only; does not check database or authentication."""
    return {"status": "ok"}
