"""Reaching the tablet over USB networking, and Download Mode without buttons."""
import json
import os
import socket
import stat
import threading
from types import SimpleNamespace

import pytest

from s7buntu import flasher, pipeline, tablet
from test_flasher import FAKE, _fake
from test_installer_protocol import device  # noqa: F401 - fixture


class FakeSystem:
    """Stands in for s7buntu-diag.socket: one request line per connection."""

    def __init__(self):
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        self.requests = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            with c:
                line = c.makefile().readline().strip()
                self.requests.append(line)
                if line == "HELLO":
                    c.sendall(b'{"ok":true,"mode":"system","kernel":"7.3.0-s7buntu","installed":"fedora"}\n')
                elif line == "REBOOT download":
                    c.sendall(b'{"ok":true}\n')
                elif line == "REPORT":
                    c.sendall(b"===== uname\nLinux\n")
                else:
                    c.sendall(b'{"ok":false,"error":"unknown request"}\n')

    def close(self):
        self.srv.close()


@pytest.fixture
def system(monkeypatch):
    s = FakeSystem()
    monkeypatch.setattr(tablet, "SYSTEM_PORT", s.port)
    monkeypatch.setattr(tablet, "INSTALLER_PORT", 1)     # nothing there
    yield s
    s.close()


def test_system_link(system):
    link = tablet.probe("127.0.0.1")
    assert link.mode == "system" and link.hello["installed"] == "fedora"
    assert "uname" in tablet.SystemLink("127.0.0.1", system.port).report()


def test_enter_download_mode_from_system(system, monkeypatch):
    monkeypatch.setattr(tablet.time, "sleep", lambda s: None)
    state = {"dl": False}
    orig = tablet.SystemLink.reboot_download

    def reboot(self):
        orig(self)
        state["dl"] = True
    monkeypatch.setattr(tablet.SystemLink, "reboot_download", reboot)
    assert tablet.enter_download_mode(host="127.0.0.1", find=lambda: state["dl"] or None)
    assert system.requests[-1] == "REBOOT download"


def test_enter_download_mode_from_installer(device, monkeypatch):  # noqa: F811
    inst, _ = device
    monkeypatch.setattr(tablet, "INSTALLER_PORT", inst.port)
    monkeypatch.setattr(tablet.time, "sleep", lambda s: None)
    calls = []
    # Download Mode shows up once the installer stopped (test mode of REBOOT bootloader)
    def find():
        calls.append(1)
        return None if len(calls) < 3 else object()
    assert tablet.enter_download_mode(host="127.0.0.1", find=find)


def test_enter_download_mode_nothing_answers(monkeypatch):
    monkeypatch.setattr(tablet, "INSTALLER_PORT", 1)
    monkeypatch.setattr(tablet, "SYSTEM_PORT", 1)
    assert not tablet.enter_download_mode(host="127.0.0.1", find=lambda: None)


def test_already_in_download_mode():
    assert tablet.enter_download_mode(find=lambda: object())


def test_reentry_waits_until_the_tablet_left_download_mode(system, monkeypatch):
    """Right after the PIT read the tablet is still listed in Download Mode for a
    moment; that must not count as being back (it was on the tablet, 2026-12-02)."""
    monkeypatch.setattr(tablet.time, "sleep", lambda s: None)
    state = {"listed": 3, "back": False}

    def find():
        if state["listed"]:
            state["listed"] -= 1
            return object()
        return object() if state["back"] else None
    orig = tablet.SystemLink.reboot_download

    def reboot(self):
        orig(self)
        state["back"] = True
    monkeypatch.setattr(tablet.SystemLink, "reboot_download", reboot)
    assert tablet.enter_download_mode(host="127.0.0.1", find=find, leaving_timeout=60)
    assert system.requests[-1] == "REBOOT download"


def test_reentry_gives_up_if_the_tablet_never_leaves(monkeypatch):
    t = {"now": 0.0}
    monkeypatch.setattr(tablet.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr(tablet.time, "sleep", lambda s: t.__setitem__("now", t["now"] + s))
    assert not tablet.enter_download_mode(find=lambda: object(), leaving_timeout=5)


LOGGING = FAKE.replace('case "$1" in', 'echo "$@" >> "$FAKE_ARGS.all"\ncase "$1" in', 1)


def _imgs(tmp_path):
    imgs = {}
    for p in ("BOOT", "DTBO", "VBMETA"):
        imgs[p] = tmp_path / f"{p}.img"
        imgs[p].write_bytes(b"x" + b"\0" * 4095)
    return imgs


def _setup(tmp_path, monkeypatch, serial="R52R70AZS4T"):
    _fake(tmp_path, monkeypatch)
    (tmp_path / "heimdall").write_text(LOGGING)
    monkeypatch.setattr(flasher, "find_download_mode", lambda: SimpleNamespace(serial=serial))


def test_flash_boot_reenters_instead_of_asking(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    reentered = []
    cache = tmp_path / "cache"
    pipeline.flash_boot(_imgs(tmp_path), pipeline.Reporter(),
                        reenter=lambda: reentered.append(1) or True, pit_cache=cache)
    calls = (tmp_path / "args.all").read_text().splitlines()
    # The PIT read ends its session with a restart; the flash is a new session
    assert calls[0] == "print-pit" and calls[1].startswith("flash ") and "--resume" not in calls[1]
    assert reentered == [1]
    assert json.loads((cache / "pit-R52R70AZS4T.json").read_text())["BOOT"] == 17408


def test_flash_boot_uses_remembered_pit(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "pit-R52R70AZS4T.json").write_text(json.dumps(
        {"BOOT": 17408, "DTBO": 2560, "VBMETA": 16, "USERDATA": 28000000}))
    pipeline.flash_boot(_imgs(tmp_path), pipeline.Reporter(),
                        reenter=lambda: pytest.fail("no re-entry needed"), pit_cache=cache)
    calls = (tmp_path / "args.all").read_text().splitlines()
    assert len(calls) == 1 and calls[0].startswith("flash ") and "--resume" not in calls[0]


def test_pit_remembered_per_model_without_a_serial(tmp_path, monkeypatch):
    """Samsung's Download Mode reports no USB serial."""
    _setup(tmp_path, monkeypatch, serial="")
    cache = tmp_path / "cache"
    pipeline.flash_boot(_imgs(tmp_path), pipeline.Reporter(), reenter=lambda: True,
                        pit_cache=cache, device_id="gts7lwifi")
    assert json.loads((cache / "pit-gts7lwifi.json").read_text())["BOOT"] == 17408
    (tmp_path / "args.all").unlink()
    pipeline.flash_boot(_imgs(tmp_path), pipeline.Reporter(),
                        reenter=lambda: pytest.fail("no re-entry needed"), pit_cache=cache,
                        device_id="gts7lwifi")
    calls = (tmp_path / "args.all").read_text().splitlines()
    assert len(calls) == 1 and calls[0].startswith("flash ")


def test_flash_boot_reentry_failure_is_reported(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, serial="")
    with pytest.raises(pipeline.PipelineError, match="Download Mode with the buttons"):
        pipeline.flash_boot(_imgs(tmp_path), pipeline.Reporter(), reenter=lambda: False,
                            pit_cache=tmp_path / "cache")
    assert not (tmp_path / "cache").exists()      # no serial: nothing remembered


@pytest.fixture
def installer_with_fedora(tmp_path):
    import subprocess
    from test_installer_protocol import _build, _free_port
    from s7buntu.installer_client import Installer
    cmd = _build(tmp_path, "host")
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "userdata").write_bytes(b"\0" * (1 << 20))
    (tmp_path / "installed").write_text("fedora\n")
    port = _free_port()
    env = dict(os.environ, S7TOOL_TARGET_DIR=str(parts), S7TOOL_INSTALLED=str(tmp_path / "installed"),
               S7TOOL_FINALIZE=f'test -s {parts}/files/modules.tar.xz && touch {parts}/finalized')
    proc = subprocess.Popen(cmd + ["serve", str(port)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    inst = Installer("127.0.0.1", port, timeout=20)
    inst.wait(timeout=20)
    yield inst, parts
    proc.kill()
    proc.wait()


def test_kernel_only_update(tmp_path, monkeypatch, installer_with_fedora):
    from s7buntu import catalog
    from test_pipeline import _kernel_package
    inst, parts = installer_with_fedora
    _setup(tmp_path, monkeypatch)
    cat = catalog.load()
    pkg_path, _, _ = _kernel_package(tmp_path)
    pkg = pipeline.open_kernel_package(pkg_path)
    # The app has Ubuntu selected, the tablet runs Fedora: Fedora must win
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], cat.distros["ubuntu-26.04"],
                         kernel_package=pkg_path, workdir=tmp_path / "work", kernel_only=True)
    monkeypatch.setattr(tablet, "INSTALLER_PORT", inst.port)
    asked = []
    logs = []

    class R(pipeline.Reporter):
        def log(self, t):
            logs.append(t)

    family = pipeline.kernel_only_update(plan, pkg, R(), ensure_download_mode=asked.append,
                                         pit_cache=tmp_path / "cache", inst=inst)
    assert family == "fedora"
    assert (parts / "finalized").exists()
    # Installer kernel first (no matching version running), then the normal kernel
    assert len(asked) == 2
    cmdlines = [l for l in logs if l.startswith("boot.img")]
    assert "s7.install" in cmdlines[0] and "s7.distro=fedora" in cmdlines[1]
    assert "s7.install" not in cmdlines[1]


def test_kernel_only_update_needs_an_installed_system(tmp_path, monkeypatch, installer_with_fedora):
    from s7buntu import catalog
    from test_pipeline import _kernel_package
    inst, parts = installer_with_fedora
    (tmp_path / "installed").write_text("")
    _setup(tmp_path, monkeypatch)
    cat = catalog.load()
    pkg_path, _, _ = _kernel_package(tmp_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], cat.distros["fedora-45-workstation"],
                         kernel_package=pkg_path, workdir=tmp_path / "work", kernel_only=True)
    monkeypatch.setattr(tablet, "INSTALLER_PORT", inst.port)
    with pytest.raises(pipeline.PipelineError, match="No installed Fedora or Ubuntu"):
        pipeline.kernel_only_update(plan, pipeline.open_kernel_package(pkg_path), pipeline.Reporter(),
                                    ensure_download_mode=lambda w: None, inst=inst)
    assert not (parts / "finalized").exists()


def test_kernel_only_update_after_the_buttons_does_not_reenter(tmp_path, monkeypatch, installer_with_fedora):
    """Download Mode reached with the buttons: the PIT is read in the same visit
    (no restart), and no automatic re-entry is tried."""
    from s7buntu import catalog
    from test_pipeline import _kernel_package
    inst, parts = installer_with_fedora
    _setup(tmp_path, monkeypatch, serial="")
    cat = catalog.load()
    pkg_path, _, _ = _kernel_package(tmp_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], cat.distros["fedora-45-workstation"],
                         kernel_package=pkg_path, workdir=tmp_path / "work", kernel_only=True)
    monkeypatch.setattr(tablet, "INSTALLER_PORT", inst.port)
    pipeline.kernel_only_update(plan, pipeline.open_kernel_package(pkg_path), pipeline.Reporter(),
                                ensure_download_mode=lambda w: None, pit_cache=tmp_path / "cache",
                                inst=inst, reenter=lambda: pytest.fail("no automatic re-entry"),
                                automatic=lambda: False)
    calls = (tmp_path / "args.all").read_text().splitlines()
    assert calls[0] == "print-pit --no-reboot"
    assert (tmp_path / "cache" / "pit-gts7lwifi.json").exists()
    assert (parts / "finalized").exists()


def test_waiting_for_the_link_stops_when_download_mode_appears(monkeypatch):
    """After the installer was told to restart into Download Mode, ensure()
    must not wait out the link timeout once the tablet is there."""
    monkeypatch.setattr(tablet, "INSTALLER_PORT", 1)
    monkeypatch.setattr(tablet, "SYSTEM_PORT", 1)
    t = {"now": 0.0}
    monkeypatch.setattr(tablet.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr(tablet.time, "sleep", lambda s: t.__setitem__("now", t["now"] + s))
    assert tablet.enter_download_mode(host="127.0.0.1", link_timeout=300,
                                      find=lambda: object() if t["now"] >= 10 else None)
    assert t["now"] < 20


def test_kernel_only_update_adds_gaming(tmp_path, monkeypatch, installer_with_fedora):
    from s7buntu import catalog
    from test_pipeline import _kernel_package
    inst, parts = installer_with_fedora
    _setup(tmp_path, monkeypatch)
    cat = catalog.load()
    pkg_path, _, _ = _kernel_package(tmp_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], cat.distros["fedora-45-workstation"],
                         kernel_package=pkg_path, workdir=tmp_path / "work", kernel_only=True, gaming=True)
    monkeypatch.setattr(tablet, "INSTALLER_PORT", inst.port)
    pipeline.kernel_only_update(plan, pipeline.open_kernel_package(pkg_path), pipeline.Reporter(),
                                ensure_download_mode=lambda why: None, pit_cache=tmp_path / "cache", inst=inst)
    # Handed over before FINALIZE, which merges it into /var/lib/s7buntu/features
    assert (parts / "files" / "features").read_text() == "gaming\n"


def test_no_features_without_the_option(tmp_path, monkeypatch, installer_with_fedora):
    from s7buntu import catalog
    from test_pipeline import _kernel_package
    inst, parts = installer_with_fedora
    _setup(tmp_path, monkeypatch)
    cat = catalog.load()
    pkg_path, _, _ = _kernel_package(tmp_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], cat.distros["fedora-45-workstation"],
                         kernel_package=pkg_path, workdir=tmp_path / "work", kernel_only=True)
    monkeypatch.setattr(tablet, "INSTALLER_PORT", inst.port)
    pipeline.kernel_only_update(plan, pipeline.open_kernel_package(pkg_path), pipeline.Reporter(),
                                ensure_download_mode=lambda why: None, pit_cache=tmp_path / "cache", inst=inst)
    assert not (parts / "files" / "features").exists()
