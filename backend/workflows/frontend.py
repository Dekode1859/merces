"""Launch the explicitly configured local API and website; data survives restarts."""

import os
import shutil
import subprocess
from pathlib import Path

from app.main import create_app
from app.runtime import Runtime
from workflows.local import running_server


def main():
    runtime = Runtime.environment(os.environ)
    if runtime.mode != "development":
        raise RuntimeError("This launcher requires APP_MODE=development.")
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    node = shutil.which("node")
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite.is_file():
        raise RuntimeError("Install Node.js and run npm ci in frontend/ first.")
    with running_server(create_app(runtime=runtime)) as base_url:
        environment = dict(os.environ)
        environment["MERCES_API_TARGET"] = base_url
        print("merces workspace: http://127.0.0.1:5173", flush=True)
        process = subprocess.Popen(
            [node, str(vite), "--host", "127.0.0.1", "--strictPort"],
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
