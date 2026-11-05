"""Secret-free Docker smoke checks shared by local verification and PR builds."""

import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def wait_for(check, description):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.5)
    raise AssertionError(description)


def worker_pids(container):
    code = (
        "from pathlib import Path; import json; "
        "children=Path('/proc/1/task/1/children').read_text().split(); "
        "print(json.dumps([int(pid) for pid in children "
        "if b'from multiprocessing.spawn' in "
        "Path('/proc',pid,'cmdline').read_bytes()]))"
    )
    return set(json.loads(docker("exec", container, "python", "-c", code)))


def check_image(image, mode):
    # Deliberately fake external credentials: smoke checks never touch a database
    # or identity provider. Hosted integration is exercised after staging deploys.
    env = {
        "APP_MODE": mode,
        "SUPABASE_URL": "https://build-check.supabase.co",
        "SUPABASE_SECRET_KEY": "sb_secret_build_check",
        "SUPABASE_SCHEMA": "merces",
        "OIDC_ISSUER": "https://auth.example.com",
        "OIDC_CLIENT_ID": "build-check",
        "OIDC_CLIENT_SECRET": "build-check",
        "FRONTEND_URL": "https://staging.example.com",
    }
    args = ["run", "--detach", "--publish", "127.0.0.1::8000"]
    for key, value in env.items():
        args.extend(["--env", f"{key}={value}"])
    container = docker(*args, image)
    try:
        ports = json.loads(docker("inspect", container))[0]["NetworkSettings"]["Ports"]
        base = "http://127.0.0.1:" + ports["8000/tcp"][0]["HostPort"]

        def healthy():
            try:
                with urlopen(base + "/api/health", timeout=2) as response:
                    return response.status == 200
            except (URLError, TimeoutError, ConnectionError):
                return False

        wait_for(healthy, f"{mode} API failed to start")
        with urlopen(base + "/api/auth/session", timeout=5) as response:
            assert json.load(response) == {"authenticated": False}
        try:
            urlopen(base + "/api/v1/me", timeout=5)
        except HTTPError as error:
            assert error.code == 401
        else:
            raise AssertionError("Protected API allowed an unauthenticated request")
        assert docker("exec", container, "id", "-u") == "10001"
        wait_for(
            lambda: len(worker_pids(container)) == 2, "Expected two Uvicorn workers"
        )
        original = worker_pids(container)
        victim = min(original)
        docker("exec", container, "python", "-c", f"import os; os.kill({victim}, 15)")
        wait_for(
            lambda: len(pids := worker_pids(container)) == 2 and victim not in pids,
            "Uvicorn failed to replace a stopped worker",
        )
        wait_for(healthy, "API unavailable after worker replacement")
        print(f"PASS: {mode} image, authentication guard, non-root, 2 workers, restart")
    except Exception:
        print(docker("logs", container), file=sys.stderr)
        raise
    finally:
        docker("rm", "--force", container)

    invalid = subprocess.run(
        ["docker", "run", "--rm", "--env", f"APP_MODE={mode}", image],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert invalid.returncode != 0, "Image started without database configuration"
    assert "DATABASE_URL" in invalid.stderr
    print(f"PASS: {mode} image exits immediately without database configuration")


if __name__ == "__main__":
    image = sys.argv[1] if len(sys.argv) > 1 else "merces-api:check"
    packaged = json.loads(
        docker(
            "run",
            "--rm",
            image,
            "python",
            "-c",
            "from pathlib import Path; import app.migrate, json; "
            "root=Path('/app/supabase'); "
            "print(json.dumps(sorted(p.relative_to(root).as_posix() for p in "
            "root.rglob('*.sql'))))",
        )
    )
    expected = sorted(
        path.relative_to(Path(__file__).resolve().parents[1] / "supabase").as_posix()
        for path in (Path(__file__).resolve().parents[1] / "supabase").rglob("*.sql")
    )
    assert expected and packaged == expected, "Image migration files differ from source"
    print(f"PASS: migration command and all {len(expected)} SQL files are packaged")
    for mode in ("staging", "production"):
        check_image(image, mode)
