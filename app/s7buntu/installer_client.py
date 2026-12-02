"""Host side of the S7-buntu USB installer protocol (see installer/s7tool.c)."""
from __future__ import annotations

import json
import socket
import struct
import time
from pathlib import Path
from typing import Callable

from .diskimage import data_ranges

DEVICE_IP = "172.16.42.1"
PORT = 7070
FRAME = struct.Struct(">cQI")
MAX_FRAME = 4 << 20          # data frames
MAX_ZERO = 1 << 30           # zero-range frames
HEAD = 1 << 20               # filesystem superblocks live here: written last


class InstallerError(Exception):
    pass


class Installer:
    def __init__(self, host: str = DEVICE_IP, port: int = PORT, timeout: float = 30):
        self.host, self.port, self.timeout = host, port, timeout

    def _conn(self) -> socket.socket:
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return s

    @staticmethod
    def _reply(s: socket.socket, timeout: float | None = None) -> dict:
        if timeout is not None:
            s.settimeout(timeout)
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(1)
            if not chunk:
                raise InstallerError("the tablet closed the connection")
            buf += chunk
        msg = json.loads(buf)
        if not msg.get("ok"):
            raise InstallerError(msg.get("error", "unknown error on the tablet"))
        return msg

    def hello(self) -> dict:
        with self._conn() as s:
            s.sendall(b"HELLO\n")
            return self._reply(s)

    def wait(self, timeout: float = 300, cancelled: Callable[[], bool] = lambda: False) -> dict:
        """Wait until the installer on the tablet answers."""
        end = time.monotonic() + timeout
        last: Exception | None = None
        while time.monotonic() < end:
            if cancelled():
                raise InterruptedError("cancelled")
            try:
                old, self.timeout = self.timeout, 3
                try:
                    return self.hello()
                finally:
                    self.timeout = old
            except (OSError, InstallerError) as e:
                last = e
                time.sleep(2)
        raise InstallerError(f"the tablet's installer did not answer on {self.host} ({last})")

    def write(self, target: str, image: Path, progress: Callable[[int, int], None] | None = None,
              cancelled: Callable[[], bool] = lambda: False) -> int:
        size = image.stat().st_size
        with self._conn() as s, open(image, "rb") as f:
            s.sendall(f"WRITE {target} {size}\n".encode())
            info = self._reply(s)
            if info.get("capacity", 0) < size:
                raise InstallerError("the image is larger than the partition")
            # Invalidate the old filesystem first; its superblocks go in last,
            # so an interrupted install never looks like a bootable system.
            s.sendall(FRAME.pack(b"Z", 0, min(HEAD, size)))
            done = 0
            deferred: list[tuple[int, int]] = []
            for off, length, is_data in data_ranges(image):
                end = off + length
                if off < HEAD:
                    cut = min(end, HEAD)
                    if is_data:
                        deferred.append((off, cut - off))
                    done += cut - off
                    off = cut
                while off < end:
                    if cancelled():
                        raise InterruptedError("cancelled")
                    if is_data:
                        n = min(MAX_FRAME, end - off)
                        f.seek(off)
                        data = f.read(n)
                        s.sendall(FRAME.pack(b"D", off, n) + data)
                    else:
                        n = min(MAX_ZERO, end - off)
                        s.sendall(FRAME.pack(b"Z", off, n))
                    off += n
                    done += n
                    if progress:
                        progress(done, size)
            for off, n in deferred:
                f.seek(off)
                s.sendall(FRAME.pack(b"D", off, n) + f.read(n))
            s.sendall(FRAME.pack(b"E", 0, 0))
            res = self._reply(s, timeout=600)
            if progress:
                progress(size, size)
            return int(res.get("written", 0))

    def sha256(self, target: str, size: int) -> str:
        with self._conn() as s:
            s.sendall(f"HASH {target} {size}\n".encode())
            return self._reply(s, timeout=1800)["sha256"]

    def put_file(self, name: str, data: bytes) -> None:
        """Hand the installer a file it keeps in RAM (e.g. kernel modules)."""
        with self._conn() as s:
            s.sendall(f"FILE {name} {len(data)}\n".encode() + data)
            self._reply(s, timeout=300)

    def finalize(self) -> None:
        """Let the tablet finish the new system (installs the kernel modules)."""
        with self._conn() as s:
            s.sendall(b"FINALIZE\n")
            self._reply(s, timeout=600)

    def log(self) -> str:
        with self._conn() as s:
            s.sendall(b"LOG\n")
            s.settimeout(10)
            out = b""
            while chunk := s.recv(65536):
                out += chunk
            return out.decode("utf-8", "replace")

    def reboot(self, target: str = "") -> None:
        """Restart the tablet; target "download" restarts into Samsung's Download Mode."""
        if target not in ("", "download"):
            raise ValueError(f"unknown reboot target {target!r}")
        with self._conn() as s:
            s.sendall(f"REBOOT {target}".strip().encode() + b"\n")
            self._reply(s)

    def reboot_download(self) -> None:
        self.reboot("download")
