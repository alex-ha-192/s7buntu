"""Finding the tablet over its USB network link, and sending it to Download Mode.

Two things can answer at 172.16.42.1:
  * the S7-buntu installer (s7tool, port 7070): test boots and installs
  * an installed system (s7buntu-diag.socket, port 7072): read-only reports,
    and a restart into Download Mode

Either can restart the tablet into Download Mode ("download" reboot reason;
"bootloader" would start the Qualcomm fastboot mode instead),
which saves the owner the button combination.
"""
from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass
from typing import Callable

from . import flasher
from .installer_client import DEVICE_IP, Installer, InstallerError

SYSTEM_PORT = 7072


class SystemLink:
    """Client for the installed system's diagnostics socket."""

    def __init__(self, host: str = DEVICE_IP, port: int = SYSTEM_PORT, timeout: float = 10):
        self.host, self.port, self.timeout = host, port, timeout

    def _request(self, line: str, timeout: float | None = None) -> bytes:
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            s.sendall(line.encode() + b"\n")
            s.settimeout(timeout or self.timeout)
            out = b""
            while chunk := s.recv(1 << 16):
                out += chunk
            return out

    def _json(self, line: str) -> dict:
        raw = self._request(line).decode("utf-8", "replace").strip()
        try:
            msg = json.loads(raw.splitlines()[0] if raw else "{}")
        except json.JSONDecodeError as e:
            raise InstallerError(f"unexpected answer from the tablet: {raw[:80]!r}") from e
        if not msg.get("ok"):
            raise InstallerError(msg.get("error", "the tablet refused the request"))
        return msg

    def hello(self) -> dict:
        return self._json("HELLO")

    def report(self) -> str:
        return self._request("REPORT", timeout=120).decode("utf-8", "replace")

    def journal(self, previous: bool = False) -> str:
        return self._request("JOURNAL-PREV" if previous else "JOURNAL",
                             timeout=300).decode("utf-8", "replace")

    def reboot_download(self) -> None:
        self._json("REBOOT download")


@dataclass
class Link:
    mode: str          # "installer" or "system"
    hello: dict


INSTALLER_PORT = 7070


def probe(host: str = DEVICE_IP, timeout: float = 2) -> Link | None:
    """What answers on the USB link right now, if anything."""
    try:
        return Link("installer", Installer(host, INSTALLER_PORT, timeout=timeout).hello())
    except (OSError, InstallerError, ValueError):
        pass
    try:
        return Link("system", SystemLink(host, SYSTEM_PORT, timeout=timeout).hello())
    except (OSError, InstallerError, ValueError):
        return None


def request_download_mode(link: Link, host: str = DEVICE_IP) -> None:
    if link.mode == "installer":
        Installer(host, INSTALLER_PORT, timeout=10).reboot_download()
    else:
        SystemLink(host, SYSTEM_PORT).reboot_download()


def enter_download_mode(log: Callable[[str], None] = lambda s: None,
                        cancelled: Callable[[], bool] = lambda: False,
                        link_timeout: float = 0, mode_timeout: float = 120,
                        host: str = DEVICE_IP,
                        find: Callable[[], object] | None = None,
                        leaving_timeout: float = 0) -> bool:
    """Restart the tablet into Download Mode over USB, without the buttons.

    Waits up to link_timeout for the tablet to answer on the USB link (it may
    still be booting), asks it to restart into Download Mode and waits up to
    mode_timeout for Download Mode. Returns False if the tablet can't be asked
    (nothing answers) or didn't arrive; the caller then falls back to the
    owner's buttons. leaving_timeout: the tablet was just told to restart
    from Download Mode; first wait up to this long for it to leave.
    """
    find = find or flasher.find_download_mode
    if leaving_timeout > 0:
        # Just told to restart (after a partition table read): it is still
        # listed in Download Mode for a moment, and that must not count
        end = time.monotonic() + leaving_timeout
        while find():
            if cancelled():
                raise InterruptedError("cancelled")
            if time.monotonic() >= end:
                log("the tablet did not leave Download Mode")
                return False
            time.sleep(0.5)
    elif find():
        return True
    link = probe(host)
    end = time.monotonic() + link_timeout
    while not link and time.monotonic() < end:
        # Still booting, or already on its way to Download Mode by itself
        # (the installer was just told to restart there)
        if cancelled():
            raise InterruptedError("cancelled")
        if find():
            time.sleep(2)  # let the bootloader finish setting up USB
            return True
        time.sleep(2)
        link = probe(host)
    if not link:
        return False
    log(f"tablet answers in {link.mode} mode ({link.hello.get('kernel', '?')}); "
        "restarting it into Download Mode")
    try:
        request_download_mode(link, host)
    except (OSError, InstallerError) as e:
        log(f"restart into Download Mode failed: {e}")
        return False
    end = time.monotonic() + mode_timeout
    while time.monotonic() < end:
        if cancelled():
            raise InterruptedError("cancelled")
        if find():
            time.sleep(2)  # let the bootloader finish setting up USB
            return True
        time.sleep(0.5)
    log("the tablet did not show up in Download Mode")
    return False
