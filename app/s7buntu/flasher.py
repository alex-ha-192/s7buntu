"""Talking to the tablet in Samsung Download Mode, through Heimdall."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SAMSUNG_VID = 0x04E8
DOWNLOAD_PIDS = {0x685D, 0x6860}
UDEV_RULE = ('# S7-buntu: let the logged-in user talk to Samsung devices in Download Mode\n'
             'SUBSYSTEM=="usb", ATTR{idVendor}=="04e8", MODE="0660", TAG+="uaccess"\n')
UDEV_PATH = "/etc/udev/rules.d/60-s7buntu-samsung.rules"


class FlashError(Exception):
    pass


def heimdall_path() -> str | None:
    appdir = os.environ.get("APPDIR")
    if appdir:
        p = Path(appdir) / "usr/bin/heimdall"
        if p.exists():
            return str(p)
    here = Path(sys.argv[0]).resolve().parent / "heimdall"
    if here.exists():
        return str(here)
    return shutil.which("heimdall")


@dataclass
class UsbDevice:
    vid: int
    pid: int
    path: Path
    product: str

    @property
    def writable(self) -> bool:
        busnum = (self.path / "busnum").read_text().strip()
        devnum = (self.path / "devnum").read_text().strip()
        node = f"/dev/bus/usb/{int(busnum):03d}/{int(devnum):03d}"
        return os.access(node, os.R_OK | os.W_OK)


def usb_devices(sysfs: Path = Path("/sys/bus/usb/devices")) -> list[UsbDevice]:
    out = []
    for d in sysfs.glob("*"):
        try:
            vid = int((d / "idVendor").read_text(), 16)
            pid = int((d / "idProduct").read_text(), 16)
        except (OSError, ValueError):
            continue
        prod = (d / "product").read_text().strip() if (d / "product").exists() else ""
        out.append(UsbDevice(vid, pid, d, prod))
    return out


def find_download_mode() -> UsbDevice | None:
    for d in usb_devices():
        if d.vid == SAMSUNG_VID and d.pid in DOWNLOAD_PIDS:
            return d
    return None


def udev_rule_installed() -> bool:
    return Path(UDEV_PATH).exists()


def install_udev_rule() -> None:
    """Install the USB permission rule with pkexec (asks for the admin password)."""
    script = (f"printf '%s' '{UDEV_RULE}' > {UDEV_PATH} && "
              "udevadm control --reload-rules && udevadm trigger --subsystem-match=usb")
    r = subprocess.run(["pkexec", "sh", "-c", script], capture_output=True, text=True)
    if r.returncode != 0:
        raise FlashError("Could not install the USB permission rule: " + (r.stderr.strip() or "cancelled"))


_PCT = re.compile(r"(\d{1,3})%")


def _run(args: list[str], on_line: Callable[[str], None]) -> int:
    exe = heimdall_path()
    if not exe:
        raise FlashError("Heimdall was not found (it ships inside the S7-buntu AppImage).")
    p = subprocess.Popen([exe, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, bufsize=1)
    assert p.stdout
    buf = ""
    while True:
        ch = p.stdout.read(1)
        if not ch:
            break
        if ch in "\r\n\b":
            if buf.strip():
                on_line(buf.strip())
            buf = ""
        elif ch == "%":
            # Heimdall redraws its percentage in place with backspaces
            on_line(buf.strip() + "%")
            buf = ""
        else:
            buf += ch
    if buf.strip():
        on_line(buf.strip())
    return p.wait()


def read_pit(on_line: Callable[[str], None] = lambda s: None) -> dict[str, int]:
    """Partition name -> size in blocks, from the tablet's PIT; keeps the session open."""
    lines: list[str] = []
    rc = _run(["print-pit", "--no-reboot"], lambda s: (lines.append(s), on_line(s)))
    if rc != 0:
        raise FlashError("Reading the partition table failed:\n" + "\n".join(lines[-8:]))
    parts, name, blocks = {}, None, None
    for line in lines:
        if line.startswith("Partition Name:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Partition Block Count:"):
            blocks = int(line.split(":", 1)[1].strip())
        if name and blocks is not None:
            parts[name] = blocks
            name, blocks = None, None
    return parts


def flash(images: dict[str, Path], progress: Callable[[str, int], None],
          log: Callable[[str], None], resume: bool = True, reboot: bool = True) -> None:
    """Flash {PARTITION: file}. progress(partition, percent)."""
    args = ["flash"]
    if resume:
        args.append("--resume")
    if not reboot:
        args.append("--no-reboot")
    for part, path in images.items():
        args += [f"--{part}", str(path)]
    current = {"part": ""}

    def line(s: str):
        if _PCT.fullmatch(s):
            progress(current["part"], min(100, int(s[:-1])))
            return
        log(s)
        m = re.match(r"Uploading (\S+)", s)
        if m:
            current["part"] = m.group(1)
            progress(current["part"], 0)

    rc = _run(args, line)
    if rc != 0:
        raise FlashError("Heimdall reported an error while flashing (see the log).")
