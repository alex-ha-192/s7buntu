"""Static checks of the overlay that the installed system runs as root."""
import os
import re
import subprocess
from pathlib import Path

import pytest

OVERLAY = Path(__file__).resolve().parent.parent / "overlay"
# Built by devices/gts7-mainline/build.sh into the initramfs's overlay
BUILT = {"/usr/libexec/s7buntu/gts7xl-sensord"}


def test_download_restart_uses_reboot_argument():
    # 'systemctl reboot download' is refused ("Too many arguments"): on the
    # tablet the request was logged and nothing happened.
    diag = (OVERLAY / "common/usr/libexec/s7buntu/diag").read_text()
    assert "reboot --reboot-argument=download" in diag
    assert not re.search(r"systemctl[^\n]*reboot download", diag)


def shell_scripts():
    for p in OVERLAY.rglob("*"):
        if p.is_file() and not p.is_symlink() and p.read_bytes()[:2] == b"#!":
            first = p.read_text(errors="replace").splitlines()[0]
            if first.endswith(("/sh", "/bash")):
                yield p, first.rsplit("/", 1)[1]


@pytest.mark.parametrize("path,shell", list(shell_scripts()), ids=lambda v: str(v)[-40:])
def test_scripts_parse_and_are_executable(path, shell):
    assert os.access(path, os.X_OK), f"{path} is not executable"
    subprocess.run([shell, "-n", str(path)], check=True)


def test_units_installed_by_wantedby_exist():
    # /init links overlay units by WantedBy=; the preset enables s7buntu-*
    for unit in OVERLAY.glob("*/etc/systemd/system/*.service"):
        if unit.is_symlink():
            assert os.readlink(unit) == "/dev/null"
            continue
        text = unit.read_text()
        for exe in re.findall(r"^Exec\w*=[-@!+]*(\S+)", text, re.M):
            if exe.startswith("/usr/libexec/s7buntu/") and exe not in BUILT:
                assert any((OVERLAY / d / exe.lstrip("/")).exists() for d in ("common", "fedora", "ubuntu")), \
                    f"{unit.name}: {exe} not in the overlay"


def test_no_spaces_in_overlay_paths():
    # The kernel's initramfs list splits at spaces: such files never reach the
    # tablet (the UCM profile "Galaxy Tab S7.conf" went missing this way)
    assert [str(p) for p in OVERLAY.rglob("* *")] == []
