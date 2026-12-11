"""Launch the Merces local workspace in a Windows WebView2 window."""

import ctypes
import json
import logging
import os
import socket
import sys
import winreg
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import uvicorn
import webview
from app.local_web import create_local_web
from app.runtime import Runtime
from desktop_update import DesktopUpdate
from spiritus import AppConfig, WebViewConfig, run

APP_ROOT = Path(__file__).resolve().parent
APP_MUTEX = "Dekode1859.Merces.Running"
SETUP_MUTEX = "Dekode1859.Merces.Setup"


def claim_app_instance() -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.OpenMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    deadline = monotonic() + 30
    while handle := kernel.OpenMutexW(0x00100000, False, SETUP_MUTEX):
        kernel.CloseHandle(handle)
        if "--after-setup" not in sys.argv or monotonic() >= deadline:
            raise RuntimeError("Merces Setup is still running. Try again after it finishes.")
        sleep(0.1)
    if ctypes.get_last_error() != 2:  # ERROR_FILE_NOT_FOUND
        raise ctypes.WinError(ctypes.get_last_error())

    # Keep the mutex alive until Windows releases it at process exit.
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, APP_MUTEX)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def data_directory() -> Path:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Merces\Desktop"
        ) as key:
            value, _ = winreg.QueryValueEx(key, "DataDirectory")
    except FileNotFoundError:
        return Path(os.environ["LOCALAPPDATA"]) / "Merces" / "Data"
    return Path(value)


def main() -> None:
    if not claim_app_instance():
        ctypes.windll.user32.MessageBoxW(None, "Merces is already open.", "Merces", 0x40)
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Dekode1859.Merces")
    data = data_directory()
    data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=data / "merces.log", level=logging.WARNING)
    runtime = Runtime.environment(
        {
            "APP_MODE": "local",
            "LOCAL_DATABASE_PATH": str(data / "merces.sqlite3"),
        }
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        host, port = listener.getsockname()
        origin = f"http://{host}:{port}"
        update = None
        if getattr(sys, "frozen", False):
            build = json.loads((APP_ROOT / "desktop-build.json").read_text(encoding="utf-8"))
            if build["publisher"]:
                destination = Path(os.environ["LOCALAPPDATA"]) / "Merces" / "Updates"
                update = DesktopUpdate(build["version"], build["publisher"], destination, origin)
        app = create_local_web(
            runtime=runtime,
            allow_container_peers=False,
            desktop_router=update.router() if update else None,
        )
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                loop="asyncio",
                http="h11",
                ws="none",
                proxy_headers=False,
                server_header=False,
                access_log=False,
                log_config=None,
                timeout_graceful_shutdown=10,
            )
        )
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 15
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.05)
            if not server.started:
                raise RuntimeError(
                    f"The local API could not start. See {data / 'merces.log'}."
                )

            webview.settings["ALLOW_DOWNLOADS"] = True
            if update:
                update.start()
            run(
                AppConfig(
                    app_id="merces",
                    app_title="Merces",
                    app_root=APP_ROOT,
                    engine=None,
                    ui_url=origin,
                    webview=WebViewConfig(gui="edgechromium"),
                )
            )
        finally:
            server.should_exit = True
            thread.join(timeout=15)

    if update and update.staged:
        try:
            if thread.is_alive():
                raise RuntimeError("The local API did not shut down in time.")
            update.launch_installer()
        except Exception:
            logging.exception("Could not start the Merces installer")
            ctypes.windll.user32.MessageBoxW(
                None, "Merces could not start the update. Reopen Merces to try again.", "Merces", 0x10
            )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        logging.exception("Merces could not start")
        ctypes.windll.user32.MessageBoxW(
            None, f"Merces could not start.\n\n{error}", "Merces", 0x10
        )
        raise SystemExit(1) from error
