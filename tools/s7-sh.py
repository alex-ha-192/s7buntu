#!/usr/bin/env python3
"""Run a shell command on a tablet in S7-buntu installer/test-boot mode.

    python3 tools/s7-sh.py 'uname -a; cat /proc/cmdline'
    python3 tools/s7-sh.py --get /path/on/tablet local-file   # copy a file to the PC
    echo 'script' | python3 tools/s7-sh.py -                   # script from stdin

Uses the installer's root telnet shell on 172.16.42.1:23 (S7_HOST overrides).
The exit status is the remote command's. --get streams the file base64-encoded
through the shell, so it needs nothing but busybox on the tablet.
"""
import base64
import importlib.util
import os
import socket
import sys
import time
import uuid
from pathlib import Path

HOST = os.environ.get("S7_HOST", "172.16.42.1")
_spec = importlib.util.spec_from_file_location("s7report", Path(__file__).with_name("s7-report.py"))
_rep = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_rep)


def run(script: str, timeout: float = 600, out=None) -> tuple[int, bytes]:
    tag = uuid.uuid4().hex[:12]
    sock = socket.create_connection((HOST, 23), timeout=10)
    sock.settimeout(1)
    time.sleep(0.5)
    try:
        _rep.strip_telnet(sock, sock.recv(65536))
    except socket.timeout:
        pass
    sock.sendall(b"stty -echo 2>/dev/null; PS1=''; PS2=''\n")
    time.sleep(0.3)
    try:
        _rep.strip_telnet(sock, sock.recv(65536))
    except socket.timeout:
        pass
    begin, end = f"@@B{tag}@@", f"@@E{tag}"
    # The markers are split in the command text so the echo never matches them
    sock.sendall((f"echo @@B\"\"{tag}@@\n{{\n{script}\n}} 2>&1\n"
                  f"echo; echo @@E\"\"{tag} $?@@\n").encode())
    buf, deadline = b"", time.time() + timeout
    while time.time() < deadline:
        try:
            chunk = sock.recv(1 << 20)
        except socket.timeout:
            continue
        if not chunk:
            break
        buf += _rep.strip_telnet(sock, chunk)
        i = buf.find(end.encode())
        if i >= 0 and buf.find(b"@@", i + len(end)) >= 0:
            break
    sock.close()
    buf = buf.replace(b"\r\n", b"\n")
    i, j = buf.find(begin.encode()), buf.find(end.encode())
    if i < 0 or j < 0:
        sys.stderr.write(buf.decode("utf-8", "replace"))
        raise SystemExit("s7-sh: no complete answer from the tablet")
    body = buf[i + len(begin) + 1:j]
    if body.endswith(b"\n"):
        body = body[:-1]
    rc = int(buf[j + len(end):buf.find(b"@@", j + len(end))].strip() or 255)
    return rc, body


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return 2
    if a[0] == "--get":
        src, dst = a[1], a[2]
        rc, body = run(f"base64 '{src}'", timeout=3600)
        if rc:
            sys.stderr.write(body.decode("utf-8", "replace"))
            return rc
        data = base64.b64decode(b"".join(body.split()))
        Path(dst).write_bytes(data)
        print(f"{src} -> {dst} ({len(data)} bytes)")
        return 0
    script = sys.stdin.read() if a[0] == "-" else " ".join(a)
    rc, body = run(script)
    sys.stdout.write(body.decode("utf-8", "replace"))
    if body and not body.endswith(b"\n"):
        sys.stdout.write("\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
