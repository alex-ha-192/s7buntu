#!/usr/bin/env python3
"""Collect a bring-up report from a Galaxy Tab S7 running the S7-buntu installer.

Run on the PC while the tablet is connected and answering at 172.16.42.1
(after "Test boot passed"):

    python3 s7-report.py            # writes s7buntu-report.txt

Only reads from the tablet. Uses nothing outside the Python standard library.
"""
import os
import socket
import sys
import time

HOST = sys.argv[1] if len(sys.argv) > 1 else "172.16.42.1"
OUT = "s7buntu-report.txt"
IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
END = "@@S7REPORT-END@@"

SCRIPT = r"""
mount -t debugfs none /sys/kernel/debug 2>/dev/null
s() { echo; echo "===== $*"; }
s uname; uname -a; cat /proc/cmdline
s uptime; cat /proc/uptime
s init.log; cat /run/s7buntu/init.log
s dmesg; dmesg
s pstore; ls -l /sys/fs/pstore; for f in /sys/fs/pstore/*; do [ -f "$f" ] && { echo "--- $f"; cat "$f"; }; done
s input; cat /proc/bus/input/devices
s framebuffer; cat /proc/fb; ls -l /dev/fb* /dev/dri 2>&1; ls /sys/class/graphics /sys/class/backlight 2>&1
s regulators; for r in /sys/class/regulator/regulator.*; do echo "$(cat $r/name 2>/dev/null) state=$(cat $r/state 2>/dev/null) uV=$(cat $r/microvolts 2>/dev/null) users=$(cat $r/num_users 2>/dev/null)"; done
s regulator_summary; cat /sys/kernel/debug/regulator/regulator_summary
s clk_summary; cat /sys/kernel/debug/clk/clk_summary
s pm_genpd_summary; cat /sys/kernel/debug/pm_genpd/pm_genpd_summary
s gpio; cat /sys/kernel/debug/gpio
s pinctrl; cat /sys/kernel/debug/pinctrl/*/pinmux-pins 2>/dev/null | grep -v UNCLAIMED
s devices_deferred; cat /sys/kernel/debug/devices_deferred
s i2c; ls -l /sys/bus/i2c/devices
s drivers; ls /sys/bus/platform/drivers /sys/bus/i2c/drivers
s modules; cat /proc/modules
echo; echo @@S7REPORT-""END@@
"""


def strip_telnet(sock, data: bytes) -> bytes:
    """Remove telnet negotiation, refusing every option the server offers."""
    out, i = bytearray(), 0
    while i < len(data):
        b = data[i]
        if b == IAC and i + 1 < len(data):
            cmd = data[i + 1]
            if cmd in (DO, DONT, WILL, WONT) and i + 2 < len(data):
                opt = data[i + 2]
                if cmd == DO:
                    sock.sendall(bytes([IAC, WONT, opt]))
                elif cmd == WILL:
                    sock.sendall(bytes([IAC, DONT, opt]))
                i += 3
                continue
            if cmd == SB:
                j = data.find(bytes([IAC, SE]), i)
                i = len(data) if j < 0 else j + 2
                continue
            if cmd == IAC:
                out.append(IAC)
            i += 2
            continue
        out.append(b)
        i += 1
    return bytes(out)


def main() -> int:
    print(f"Connecting to {HOST} ...")
    try:
        sock = socket.create_connection((HOST, int(os.environ.get("S7_PORT", 23))), timeout=10)
    except OSError as e:
        print(f"Could not reach the tablet at {HOST}: {e}\n"
              "Is it still connected, and did the app report 'Test boot passed'?")
        return 1
    sock.settimeout(1)
    time.sleep(1)
    try:
        sock.recv(65536)
    except socket.timeout:
        pass
    # Run the script with the shell's echo off, so the output is just the results
    sock.sendall(b"stty -echo 2>/dev/null; PS1=''\n")
    sock.sendall(SCRIPT.encode())
    buf, deadline = b"", time.time() + 120
    while time.time() < deadline:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            continue
        if not chunk:
            break
        buf += strip_telnet(sock, chunk)
        if END.encode() in buf:
            break
        print(f"\r{len(buf) // 1024} KiB received", end="", flush=True)
    sock.close()
    text = buf.decode("utf-8", "replace").replace("\r\n", "\n")
    complete = END in text
    text = text.split(END)[0]
    if "===== uname" in text:
        text = text[text.index("===== uname"):]
    with open(OUT, "w") as f:
        f.write(text)
    print(f"\nSaved {OUT} ({len(text) // 1024} KiB)" +
          ("" if complete else " - incomplete: the tablet stopped answering"))
    return 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main())
