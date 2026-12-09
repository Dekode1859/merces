"""Launch the explicitly configured local API and website; data survives restarts."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from app.main import create_app
from app.runtime import Runtime
from workflows.local import running_server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--account", choices=("primary", "secondary"), default="primary"
    )
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument(
        "--local",
        action="store_true",
        help="Open a SQLite workspace without signing in.",
    )
    args = parser.parse_args()
    environment = dict(os.environ)
    if args.local:
        environment["APP_MODE"] = "local"
    if environment.get("APP_MODE") == "local" and args.account == "secondary":
        parser.error("Local mode has one workspace per database.")
    if args.account == "secondary":
        if not environment.get("DEV_SECOND_ACCOUNT_ID"):
            raise RuntimeError("Secondary login requires DEV_SECOND_ACCOUNT_ID.")
        if environment["DEV_SECOND_ACCOUNT_ID"] == environment.get("DEV_ACCOUNT_ID"):
            raise RuntimeError("Development accounts must have different UUIDs.")
        environment["DEV_ACCOUNT_ID"] = environment["DEV_SECOND_ACCOUNT_ID"]
    runtime = Runtime.environment(environment)
    if runtime.mode not in ("local", "development"):
        raise RuntimeError("This launcher requires APP_MODE=local or development.")
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    node = shutil.which("node")
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite.is_file():
        raise RuntimeError("Install Node.js and run npm ci in frontend/ first.")
    with running_server(create_app(runtime=runtime)) as base_url:
        environment["MERCES_API_TARGET"] = base_url
        workspace = "local" if runtime.mode == "local" else args.account
        print(f"merces {workspace} workspace: http://127.0.0.1:{args.port}", flush=True)
        process = subprocess.Popen(
            [
                node,
                str(vite),
                "--host",
                "127.0.0.1",
                "--port",
                str(args.port),
                "--strictPort",
            ],
            cwd=frontend,
            env=environment,
        )
        try:
            exit_code = process.wait()
            if exit_code:
                raise SystemExit(exit_code)
        except KeyboardInterrupt:
            pass
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
