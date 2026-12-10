"""Launch the Merces local workspace in a Windows WebView2 window."""

import ctypes
import logging
import os
import socket
import winreg
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import uvicorn
import webview
from app.local_web import create_local_web
from app.runtime import Runtime
from spiritus import AppConfig, WebViewConfig, run

APP_ROOT = Path(__file__).resolve().parent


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
    app = create_local_web(runtime=runtime, allow_container_peers=False)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        host, port = listener.getsockname()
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
            run(
                AppConfig(
                    app_id="merces",
                    app_title="Merces",
                    app_root=APP_ROOT,
                    engine=None,
                    ui_url=f"http://{host}:{port}",
                    webview=WebViewConfig(gui="edgechromium"),
                )
            )
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        logging.exception("Merces could not start")
        ctypes.windll.user32.MessageBoxW(
            None, f"Merces could not start.\n\n{error}", "Merces", 0x10
        )
        raise SystemExit(1) from error
