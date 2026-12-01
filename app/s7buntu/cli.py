"""Command-line interface: the same steps as the app, for scripting and debugging."""
from __future__ import annotations

import argparse
import sys
import tarfile
from pathlib import Path

from . import __version__, catalog, flasher, pipeline
from .installer_client import Installer


class TextReporter(pipeline.Reporter):
    def __init__(self):
        self._last = -1

    def stage(self, key, text):
        print(f"\n==> {text}", flush=True)
        self._last = -1

    def progress(self, done, total):
        if not total:
            return
        pct = int(done * 100 / total)
        if pct != self._last:
            self._last = pct
            print(f"\r    {pct:3d}%  {done >> 20} / {total >> 20} MiB", end="", flush=True)
            if pct == 100:
                print()

    def log(self, text):
        print(f"    {text}", flush=True)


def _plan(cat, a) -> pipeline.Plan:
    dev = cat.devices.get(a.device) or sys.exit(f"unknown device {a.device}; see `s7buntu list`")
    distro = cat.distros.get(a.distro) or sys.exit(f"unknown distro {a.distro}; see `s7buntu list`")
    kernels = cat.kernels_for(dev)
    if not kernels:
        sys.exit(f"no kernel for {dev.name}")
    kernel = kernels[0]
    why = distro.incompatibility(kernel)
    if why:
        sys.exit(why)
    return pipeline.Plan(dev, kernel, distro,
                         kernel_package=Path(a.kernel_package) if a.kernel_package else None,
                         github_repo=a.github_repo or "", extra_cmdline=a.cmdline or "",
                         display="native-display" if a.native_display else "framebuffer",
                         test_boot=getattr(a, "test_boot", False),
                         **({"workdir": Path(a.workdir)} if a.workdir else {}))


def write_odin_tar(images: dict[str, Path], out: Path) -> None:
    """AP_*.tar for people flashing with Odin on Windows instead (no .md5 trailer)."""
    names = {"BOOT": "boot.img", "DTBO": "dtbo.img", "VBMETA": "vbmeta.img"}
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as t:
        for part, path in images.items():
            t.add(path, arcname=names.get(part, path.name))


def main(argv=None):
    p = argparse.ArgumentParser(prog="s7buntu", description="Install desktop Linux on the Galaxy Tab S7.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="devices, kernels and systems")
    sub.add_parser("detect", help="is a tablet connected in Download Mode or the installer?")

    def common(sp):
        sp.add_argument("--device", default="gts7lwifi")
        sp.add_argument("--distro", default="fedora-45-workstation")
        sp.add_argument("--kernel-package", help="local s7buntu-kernel-*.tar.xz")
        sp.add_argument("--github-repo", default="alex-ha-192/s7buntu",
                        help="owner/repo publishing kernel packages (default: %(default)s)")
        sp.add_argument("--cmdline", help="extra kernel command line options")
        sp.add_argument("--workdir")
        sp.add_argument("--native-display", action="store_true",
                        help="experimental: drive the panel with the kernel's NT36523 driver")

    b = sub.add_parser("boot-images", help="build boot, dtbo and vbmeta images (and an Odin AP tar)")
    common(b)
    b.add_argument("-o", "--output", default=".")
    r = sub.add_parser("prepare-root", help="download and unpack the system image")
    common(r)
    i = sub.add_parser("install", help="the whole installation")
    common(i)
    i.add_argument("--yes", action="store_true", help="do not ask before flashing")
    i.add_argument("--test-boot", action="store_true",
                   help="flash the boot partitions and check the kernel answers over USB; "
                        "do not touch userdata")
    l = sub.add_parser("installer-log", help="print the on-tablet installer log")
    l.add_argument("--host", default="172.16.42.1")
    a = p.parse_args(argv)
    cat = catalog.load()
    rep = TextReporter()

    if a.cmd == "list":
        for d in cat.devices.values():
            print(f"device  {d.id:24} {d.name} ({', '.join(d.models)})")
        for k in cat.kernels.values():
            print(f"kernel  {k.id:24} {k.name} [{k.status}]")
        for d in cat.distros.values():
            print(f"distro  {d.id:24} {d.name}, {d.desktop}")
        return 0
    if a.cmd == "detect":
        dev = flasher.find_download_mode()
        print("Download Mode:", f"yes ({dev.product or 'Samsung'}{'' if dev.writable else ', no permission'})"
              if dev else "no")
        try:
            print("Installer:", Installer(timeout=2).hello())
        except Exception:
            print("Installer: no")
        return 0
    if a.cmd == "installer-log":
        print(Installer(a.host).log())
        return 0

    plan = _plan(cat, a)
    try:
        if a.cmd == "boot-images":
            pkg = pipeline.get_kernel_package(plan, rep)
            images = pipeline.build_boot_images(plan, pkg, rep)
            out = Path(a.output)
            out.mkdir(parents=True, exist_ok=True)
            for part, path in images.items():
                dest = out / path.name
                dest.write_bytes(path.read_bytes())
                print(f"{part:8} {dest}")
            tar = out / f"AP_s7buntu_{plan.device.id}_{plan.distro.id}.tar"
            write_odin_tar(images, tar)
            print(f"Odin AP  {tar}")
        elif a.cmd == "prepare-root":
            root = pipeline.prepare_root(plan, rep)
            print(f"{root.path} ({root.fs}, {root.size >> 20} MiB, sha256 {root.sha256})")
        elif a.cmd == "install":
            pkg = pipeline.get_kernel_package(plan, rep)
            images = pipeline.build_boot_images(plan, pkg, rep)
            root = None if plan.test_boot else pipeline.prepare_root(plan, rep)
            print("\nPut the tablet in Download Mode: power off, hold Volume Up + Volume Down and plug in "
                  "the cable, then press Volume Up to continue.")
            import time
            while not flasher.find_download_mode():
                time.sleep(1)
            question = ("Tablet found. Replace its boot partitions with the test kernel? [y/N] "
                        if plan.test_boot else "Tablet found. Erase it and install? [y/N] ")
            if not a.yes and input(question).lower() != "y":
                return 1
            pipeline.flash_boot(images, rep)
            if plan.test_boot:
                hello = pipeline.test_boot(rep)
                print(f"\nTest boot passed: {hello.get('model')}, kernel {hello.get('kernel')}, "
                      f"userdata {hello.get('userdata', 0) >> 30} GiB. Nothing else was changed.")
                return 0
            pipeline.install_root(root, pkg, rep)
            print(f"\nDone: {plan.distro.name} is starting on the tablet.")
    except (pipeline.PipelineError, flasher.FlashError) as e:
        print(f"\nerror: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
