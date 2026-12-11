"""Windows release discovery and verified installer handoff for Merces."""

import ctypes
import logging
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from threading import Lock, Thread

import webview
from fastapi import APIRouter, HTTPException, Request
from spiritus import (
    GitHubReleaseSource,
    SubprocessInstallerHandoff,
    UpdateClient,
    UpdateConfig,
    UpdateDownloader,
)
from spiritus.updates import StagedUpdate, UpdateCheck, UpdateStatus

UPDATE_URL = "/api/desktop/update"


def verify_publisher(path: Path, subject: str) -> None:
    powershell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    result = subprocess.run(
        [
            str(powershell), "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference = 'Stop'; "
            "$sig = Get-AuthenticodeSignature -LiteralPath $env:MERCES_SETUP_FILE; "
            "if ($sig.Status -ne 'Valid' -or $sig.SignatureType -ne 'Authenticode' "
            "-or $sig.SignerCertificate.Subject -cne $env:MERCES_SETUP_PUBLISHER "
            "-or -not $sig.TimeStamperCertificate) { exit 1 }",
        ],
        env={
            **os.environ,
            "PSMODULEPATH": str(powershell.parent / "Modules"),
            "MERCES_SETUP_FILE": str(path),
            "MERCES_SETUP_PUBLISHER": subject,
        },
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError("The installer does not have a trusted Merces publisher signature.")


class DesktopUpdate:
    def __init__(self, version: str, publisher: str, destination: Path, origin: str):
        self.client = UpdateClient(
            UpdateConfig(
                app_id="merces",
                current_version=version,
                source=GitHubReleaseSource("Dekode1859/merces"),
                asset_patterns={"windows_x86_64": "Merces-{version}-windows-x64-setup.exe"},
            ),
            platform="windows",
            architecture="x86_64",
        )
        self.publisher = publisher
        self.destination = destination
        self.origin = origin
        self.result: UpdateCheck | None = None
        self.staged: StagedUpdate | None = None
        self.install_lock = Lock()

    def check(self) -> None:
        try:
            self.result = self.client.check()
        except Exception:
            logging.exception("Merces update check failed")
            self.result = UpdateCheck(UpdateStatus.ERROR, self.client.config.current_version)
        if self.result.error:
            logging.warning("Merces update check failed: %s", self.result.error)

    def start(self) -> None:
        Thread(target=self.check, name="merces-update-check", daemon=True).start()

    def router(self) -> APIRouter:
        router = APIRouter(include_in_schema=False)
        router.add_api_route(UPDATE_URL, self.status, methods=["GET"])
        router.add_api_route(UPDATE_URL, self.prepare, methods=["POST"])
        return router

    def status(self) -> dict[str, str]:
        result = self.result
        if result is None:
            return {"status": "checking"}
        if result.available and result.candidate and result.artifact and result.artifact.sha256:
            return {"status": "available", "version": result.candidate.version}
        return {"status": "unavailable"}

    def prepare(self, request: Request) -> None:
        if request.headers.get("origin") != self.origin:
            raise HTTPException(403, "Open Merces to install an update.")
        result = self.result
        if result is None or self.status()["status"] != "available":
            raise HTTPException(409, "There is no update ready to download.")
        if not self.install_lock.acquire(blocking=False):
            raise HTTPException(409, "Merces is already preparing an update.")
        try:
            if self.staged is not None or not webview.windows:
                raise HTTPException(409, "Merces is closing.")
            window = webview.windows[0]
            staged = self.client.stage_update(
                result, self.destination, downloader=UpdateDownloader(timeout=30)
            )
            verify_publisher(staged.path, self.publisher)
            if window not in webview.windows:
                return
            self.staged = staged
            window.destroy()
            if window in webview.windows:
                raise RuntimeError("Merces could not close its window for the update.")
        except HTTPException:
            raise
        except Exception as error:
            self.staged = None
            logging.exception("Could not prepare a Merces update")
            raise HTTPException(502, "Merces could not download or verify the update.") from error
        finally:
            self.install_lock.release()

    def launch_installer(self) -> None:
        staged = self.staged
        if staged is None:
            return
        # External Windows programs should use their own DLL search path.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.SetDllDirectoryW(None)
        kernel.CreateFileW.argtypes = (
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        )
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        # Allow readers while preventing replacement between verification and launch.
        generic_read, share_read, open_existing = 0x80000000, 1, 3
        handle = kernel.CreateFileW(
            str(staged.path), generic_read, share_read, None, open_existing, 0, None
        )
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            verify_publisher(staged.path, self.publisher)
            install_dir = Path(sys.executable).resolve().parent
            os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            SubprocessInstallerHandoff().launch(
                staged,
                args=(
                    "/SILENT", "/SP-", "/NORESTART", "/NOCLOSEAPPLICATIONS",
                    "/NORESTARTAPPLICATIONS", f"/DIR={install_dir}",
                    f"/MERCESUPDATEPID={os.getpid()}",
                ),
                cwd=Path(os.environ["SystemRoot"]) / "System32",
            )
        finally:
            kernel.CloseHandle(handle)
