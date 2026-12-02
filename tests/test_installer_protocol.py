"""Run the real on-device helper (s7tool) against the host client, with a file
standing in for the userdata partition."""
import hashlib
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from s7buntu.installer_client import Installer

SRC = Path(__file__).resolve().parents[1] / "installer" / "s7tool.c"
MiB = 1 << 20


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _build(tmp_path, arch):
    if arch == "host":
        cc, runner = shutil.which("gcc"), []
    else:
        cc, runner = shutil.which("aarch64-linux-gnu-gcc"), [shutil.which("qemu-aarch64-static")]
        if not runner[0]:
            pytest.skip("qemu-aarch64-static not installed")
    if not cc:
        pytest.skip(f"no compiler for {arch}")
    exe = tmp_path / f"s7tool-{arch}"
    subprocess.run([cc, "-static", "-O2", "-Wall", "-Werror", "-o", exe, SRC], check=True)
    return runner + [str(exe)]


@pytest.fixture(params=["host", "aarch64"])
def device(request, tmp_path, monkeypatch):
    cmd = _build(tmp_path, request.param)
    parts = tmp_path / "parts"
    parts.mkdir()
    userdata = parts / "userdata"
    userdata.write_bytes(os.urandom(48 * MiB))   # old Android data
    port = _free_port()
    env = dict(os.environ, S7TOOL_TARGET_DIR=str(parts),
               S7TOOL_FINALIZE=f'test -s {parts}/files/modules.tar.xz && touch {parts}/finalized')
    proc = subprocess.Popen(cmd + ["serve", str(port)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    inst = Installer("127.0.0.1", port, timeout=20)
    try:
        inst.wait(timeout=20)
        yield inst, userdata
    finally:
        proc.kill()
        proc.wait()


def _sparse_image(path, size):
    with open(path, "wb") as f:
        f.truncate(size)
        for off in (0, 1024, 5 * MiB, 9 * MiB + 4096, size - 8192):
            f.seek(off)
            f.write(os.urandom(4096))
        f.seek(12 * MiB)
        f.write(os.urandom(6 * MiB))  # larger than one frame


def test_write_verify(device, tmp_path):
    inst, userdata = device
    img = tmp_path / "root.img"
    _sparse_image(img, 32 * MiB)
    hello = inst.hello()
    assert hello["proto"] == 1 and hello["userdata"] == 48 * MiB
    progress = []
    inst.write("userdata", img, progress=lambda d, t: progress.append((d, t)))
    assert progress[-1] == (32 * MiB, 32 * MiB)
    want = hashlib.sha256(img.read_bytes()).hexdigest()
    assert inst.sha256("userdata", 32 * MiB) == want
    # Holes in the image were zeroed on the device, not left as old data
    assert userdata.read_bytes()[:32 * MiB] == img.read_bytes()


def test_rejects_oversized_image(device, tmp_path):
    inst, _ = device
    img = tmp_path / "big.img"
    with open(img, "wb") as f:
        f.truncate(64 * MiB)
    with pytest.raises(Exception, match="larger than partition"):
        inst.write("userdata", img)


def test_rejects_bad_target(device, tmp_path):
    inst, _ = device
    img = tmp_path / "x.img"
    img.write_bytes(b"\0" * 4096)
    with pytest.raises(Exception):
        inst.write("../etc", img)


def test_file_and_finalize(device, tmp_path):
    inst, userdata = device
    parts = userdata.parent
    with pytest.raises(Exception, match="finalize failed"):
        inst.finalize()                      # nothing received yet
    payload = os.urandom(5 * MiB + 17)
    inst.put_file("modules.tar.xz", payload)
    assert (parts / "files" / "modules.tar.xz").read_bytes() == payload
    inst.finalize()
    assert (parts / "finalized").exists()
    with pytest.raises(Exception):
        inst.put_file("../escape", b"x")


def test_reboot_refuses_unknown_target(device):
    inst, _ = device
    with inst._conn() as s:
        s.sendall(b"REBOOT bootloader\n")
        with pytest.raises(Exception, match="unknown reboot target"):
            inst._reply(s)
    assert inst.hello()["ok"]            # still serving


def test_reboot_download(device):
    inst, _ = device
    inst.reboot_download()
    # In test mode s7tool stops instead of restarting the machine
    with pytest.raises(Exception):
        Installer(inst.host, inst.port, timeout=2).wait(timeout=3)
