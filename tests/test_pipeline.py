"""The install pipeline end to end, with a local HTTP mirror standing in for the
distribution site and s7tool (on a file) standing in for the tablet."""
import functools
import hashlib
import http.server
import io
import json
import lzma
import os
import subprocess
import tarfile
import threading

import pytest

from s7buntu import bootimg, catalog, pipeline
from s7buntu.installer_client import Installer

from test_diskimage import _disk, _fs, need
from test_installer_protocol import _build, _free_port

MiB = 1 << 20


def _modules_tar():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as t:
        data = b"\x7fELF fake module"
        ti = tarfile.TarInfo("modules/7.3.0-s7buntu/kernel/drivers/fake.ko")
        ti.size = len(data)
        t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _kernel_package(tmp_path):
    kernel, dtb = os.urandom(200000), b"\xd0\x0d\xfe\xed" + os.urandom(5000)
    native = b"\xd0\x0d\xfe\xed" + b"native" + os.urandom(100)
    files = {"Image.gz": kernel, "dtbs/gts7lwifi.dtb": dtb, "modules.tar.xz": _modules_tar(),
             "dtbs/gts7lwifi-native-display.dtb": native}
    manifest = {"format": 1, "kernel": "mainline", "kernel_release": "7.3.0-s7buntu",
                "devices": {"gts7lwifi": "dtbs/gts7lwifi.dtb"}, "image": "Image.gz",
                "modules": "modules.tar.xz",
                "variants": {"gts7lwifi": {"native-display": "dtbs/gts7lwifi-native-display.dtb"}},
                "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    p = tmp_path / "kpkg.tar.xz"
    with tarfile.open(p, "w:xz") as t:
        for name, data in [("manifest.json", json.dumps(manifest).encode()), *files.items()]:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return p, kernel, dtb


class R(pipeline.Reporter):
    def __init__(self):
        self.stages, self.logs = [], []

    def stage(self, k, t):
        self.stages.append(k)

    def log(self, t):
        self.logs.append(t)


@pytest.fixture
def mirror(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield root, f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def test_boot_images(tmp_path):
    cat = catalog.load()
    pkg_path, kernel, dtb = _kernel_package(tmp_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"],
                         cat.distros["fedora-45-workstation"], kernel_package=pkg_path,
                         workdir=tmp_path / "work", display="framebuffer")
    imgs = pipeline.build_boot_images(plan, pipeline.open_kernel_package(pkg_path), R())
    assert set(imgs) == {"BOOT", "DTBO", "VBMETA"}
    boot = imgs["BOOT"].read_bytes()
    assert len(boot) == cat.devices["gts7lwifi"].partition_sizes["boot"]
    b = bootimg.BootImage.unpack(boot)
    assert b.kernel == kernel + dtb and b.header_version == 1 and b.pagesize == 2048
    assert "s7.distro=fedora" in b.cmdline and "fbcon=rotate:1" in b.cmdline
    assert imgs["DTBO"].read_bytes().count(0) == imgs["DTBO"].stat().st_size


def test_native_display_is_the_default_framebuffer_is_the_fallback(tmp_path):
    # Native display confirmed on a real SM-T870 (2026-12-02, owner's choice as default)
    cat = catalog.load()
    pkg_path, kernel, _ = _kernel_package(tmp_path)
    pkg = pipeline.open_kernel_package(pkg_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"],
                         cat.distros["ubuntu-26.04"], kernel_package=pkg_path,
                         workdir=tmp_path / "work", test_boot=True)
    assert plan.display == "native-display"
    b = bootimg.BootImage.unpack(pipeline.build_boot_images(plan, pkg, R())["BOOT"].read_bytes())
    assert b.kernel == kernel + pkg.read("dtbs/gts7lwifi-native-display.dtb")
    assert "s7.install" in b.cmdline.split()
    plan.display = "framebuffer"
    b = bootimg.BootImage.unpack(pipeline.build_boot_images(plan, pkg, R())["BOOT"].read_bytes())
    assert b.kernel == kernel + pkg.read("dtbs/gts7lwifi.dtb")


def test_package_without_native_variant_falls_back_to_framebuffer(tmp_path):
    cat = catalog.load()
    pkg_path, kernel, _ = _kernel_package(tmp_path)
    pkg = pipeline.open_kernel_package(pkg_path)
    pkg.manifest.pop("variants", None)
    logs = []

    class L(R):
        def log(self, text):
            logs.append(text)

    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"],
                         cat.distros["ubuntu-26.04"], kernel_package=pkg_path,
                         workdir=tmp_path / "work", test_boot=True)
    b = bootimg.BootImage.unpack(pipeline.build_boot_images(plan, pkg, L())["BOOT"].read_bytes())
    assert b.kernel == kernel + pkg.read("dtbs/gts7lwifi.dtb")
    assert any("framebuffer" in x for x in logs)


def test_corrupt_kernel_package_is_refused(tmp_path):
    p, _, _ = _kernel_package(tmp_path)
    data = bytearray(lzma.decompress(p.read_bytes()))
    i = data.find(b"\xd0\x0d\xfe\xed")
    data[i + 100] ^= 0xFF
    p.write_bytes(lzma.compress(bytes(data), format=lzma.FORMAT_XZ))
    pkg = pipeline.open_kernel_package(p)
    with pytest.raises(pipeline.PipelineError, match="corrupt"):
        pkg.read("dtbs/gts7lwifi.dtb")


@need
def test_download_extract_install(tmp_path, mirror, monkeypatch):
    www, url = mirror
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    # A small "Ubuntu" image published with a SHA256SUMS file, as on cdimage
    boot = _fs(tmp_path, "vfat", "", 32 * MiB)
    root = _fs(tmp_path, "ext4", "writable", 40 * MiB)
    disk = _disk(tmp_path, "dos", [("c", boot), ("83", root)])
    name = "ubuntu-26.04.1-preinstalled-desktop-arm64+raspi.img.xz"
    with lzma.open(www / name, "wb", preset=0) as o:
        o.write(disk.read_bytes())
    sha = hashlib.sha256((www / name).read_bytes()).hexdigest()
    (www / "SHA256SUMS").write_text(f"{sha} *{name}\n")
    (www / "index.html").write_text(f'<a href="{name}">{name}</a> <a href="SHA256SUMS">sums</a>')

    cat = catalog.load()
    distro = cat.distros["ubuntu-26.04"]
    distro.index_url = url
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], distro,
                         workdir=tmp_path / "work")
    rep = R()
    rimg = pipeline.prepare_root(plan, rep)
    assert rimg.fs == "ext4" and rimg.label == "writable"
    assert rimg.path.read_bytes() == root.read_bytes()

    # Tablet stand-in
    cmd = _build(tmp_path, "host")
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "userdata").write_bytes(os.urandom(64 * MiB))
    port = _free_port()
    # FINALIZE stand-in: what /init --finalize does with the modules archive
    fin = f"mkdir -p {parts}/sysroot/usr/lib && tar -xJf {parts}/files/modules.tar.xz -C {parts}/sysroot/usr/lib"
    env = dict(os.environ, S7TOOL_TARGET_DIR=str(parts), S7TOOL_FINALIZE=fin)
    proc = subprocess.Popen(cmd + ["serve", str(port)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pkg_path, _, _ = _kernel_package(tmp_path)
    try:
        pipeline.install_root(rimg, pipeline.open_kernel_package(pkg_path), rep, Installer("127.0.0.1", port))
        proc.wait(timeout=10)  # REBOOT in test mode makes s7tool exit
    finally:
        proc.kill()
    assert (parts / "userdata").read_bytes()[:40 * MiB] == root.read_bytes()
    assert (parts / "sysroot/usr/lib/modules/7.3.0-s7buntu/kernel/drivers/fake.ko").exists()
    seen = [s for i, s in enumerate(rep.stages) if s not in rep.stages[:i]]
    assert seen[-4:] == ["connect", "install", "verify", "reboot"]
    # The written filesystem is a valid ext4 that fsck accepts
    img = tmp_path / "check.img"
    img.write_bytes((parts / "userdata").read_bytes()[:40 * MiB])
    subprocess.run(["e2fsck", "-fn", str(img)], check=True, capture_output=True)


def test_full_install_starts_the_installer_even_over_an_installed_system(tmp_path, monkeypatch):
    # Over an installed Fedora the normal kernel boots Fedora, and the installer
    # never answers: a full install flashes s7.install first, the normal kernel last.
    cat = catalog.load()
    pkg_path, _, _ = _kernel_package(tmp_path)
    pkg = pipeline.open_kernel_package(pkg_path)
    plan = pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"],
                         cat.distros["fedora-45-workstation"], kernel_package=pkg_path,
                         workdir=tmp_path / "work", gaming=True)
    first = bootimg.BootImage.unpack(pipeline.installer_boot_images(plan, pkg, R())["BOOT"].read_bytes())
    assert "s7.install" in first.cmdline.split()

    calls = []

    class FakeInst:
        def reboot_download(self):
            calls.append("reboot_download")

    monkeypatch.setattr(pipeline, "install_root",
                        lambda root, pkg, r, inst=None, feats=None, reboot=True:
                        calls.append(("install_root", tuple(feats), reboot)))
    monkeypatch.setattr(pipeline, "flash_boot",
                        lambda images, r, **kw: calls.append(
                            ("flash", bootimg.BootImage.unpack(images["BOOT"].read_bytes()).cmdline)))
    pipeline.finish_install(plan, pkg, object(), R(), ensure_download_mode=lambda why: calls.append("download"),
                            inst=FakeInst())
    assert calls[0] == ("install_root", ("gaming",), False)
    assert calls[1:3] == ["reboot_download", "download"]
    kind, cmdline = calls[3]
    assert kind == "flash" and "s7.install" not in cmdline.split() and "s7.distro=fedora" in cmdline


def test_lomiri_feature_only_on_ubuntu(tmp_path):
    cat = catalog.load()
    def plan(distro, **kw):
        return pipeline.Plan(cat.devices["gts7lwifi"], cat.kernels["mainline"], cat.distros[distro],
                             workdir=tmp_path / "work", **kw)
    assert pipeline.features(plan("ubuntu-26.04", lomiri=True)) == ["lomiri"]
    assert pipeline.features(plan("ubuntu-26.04", lomiri=True, gaming=True)) == ["gaming", "lomiri"]
    assert pipeline.features(plan("fedora-45-workstation", lomiri=True)) == []
    # kernel-only: the family read from the tablet decides
    assert pipeline.features(plan("fedora-45-workstation", lomiri=True, distro_family="ubuntu")) == ["lomiri"]
    assert pipeline.features(plan("ubuntu-26.04")) == []
