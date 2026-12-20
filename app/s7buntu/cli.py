"""Command-line interface: the same steps as the app, for scripting and debugging."""
from __future__ import annotations

import argparse
import sys
import tarfile
from pathlib import Path

from . import __version__, catalog, fetch, flasher, pipeline, tablet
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
                         display="framebuffer" if a.framebuffer else "native-display",
                         test_boot=getattr(a, "test_boot", False),
                         kernel_only=getattr(a, "kernel_only", False),
                         gaming=getattr(a, "gaming", False),
                         lomiri=getattr(a, "lomiri", False),
                         **({"workdir": Path(a.workdir)} if a.workdir else {}))


def write_odin_tar(images: dict[str, Path], out: Path) -> None:
    """AP_*.tar for people flashing with Odin on Windows instead (no .md5 trailer)."""
    names = {"BOOT": "boot.img", "DTBO": "dtbo.img", "VBMETA": "vbmeta.img"}
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as t:
        for part, path in images.items():
            t.add(path, arcname=names.get(part, path.name))


MANUAL_DOWNLOAD_MODE = ("Put the tablet in Download Mode: power off, hold Volume Up + Volume Down and "
                        "plug in the cable, then press Volume Up to continue.")


class DownloadMode:
    """Gets the tablet into Download Mode: over USB when it answers there
    (installer or installed system), otherwise by asking for the buttons."""

    def __init__(self, rep: "TextReporter"):
        self.rep = rep
        self.automatic = False     # reached over USB: it can be sent back the same way

    def ensure(self, why: str = "", link_timeout: float = 5) -> None:
        import time
        if why:
            self.rep.stage("flash", why)
        if flasher.find_download_mode():
            return
        if tablet.enter_download_mode(self.rep.log, link_timeout=link_timeout):
            self.automatic = True
            return
        print("\n" + MANUAL_DOWNLOAD_MODE)
        while not flasher.find_download_mode():
            time.sleep(1)

    def reenter(self) -> bool:
        return tablet.enter_download_mode(self.rep.log, link_timeout=300, mode_timeout=120,
                                          leaving_timeout=60)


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
        sp.add_argument("--framebuffer", action="store_true",
                        help="use the firmware framebuffer instead of the native display "
                             "driver (fallback: no brightness control or screen-off)")
        sp.add_argument("--native-display", action="store_true",
                        help="native display driver (the default; kept for older scripts)")
        sp.add_argument("--gaming", action="store_true",
                        help="also set up FEX-Emu (x86 programs) and Steam; the tablet installs "
                             "them itself once it is online (with --kernel-only: add them to "
                             "the installed system)")
        sp.add_argument("--lomiri", action="store_true",
                        help="Ubuntu only: also install the Lomiri desktop (Ubuntu Touch's shell) "
                             "as a second session next to GNOME; the tablet installs it itself "
                             "once it is online. Experimental.")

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
    i.add_argument("--kernel-only", action="store_true",
                   help="update the kernel and its modules, keep the installed system "
                        "(the distribution is read from the tablet)")
    sub.add_parser("reboot-download",
                   help="restart a tablet that answers over USB (installer or installed system) "
                        "into Download Mode")
    rp = sub.add_parser("report", help="read-only report from the installed system over USB")
    rp.add_argument("what", nargs="?", default="report", choices=["report", "journal", "journal-prev"])
    rp.add_argument("-o", "--output", help="write to this file instead of the terminal")
    rp.add_argument("--host", default="172.16.42.1")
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
        link = tablet.probe()
        print("USB link:", f"{link.mode} {link.hello}" if link else "no answer at 172.16.42.1")
        return 0
    if a.cmd == "installer-log":
        print(Installer(a.host).log())
        return 0
    if a.cmd == "reboot-download":
        if flasher.find_download_mode():
            print("The tablet is already in Download Mode.")
            return 0
        if tablet.enter_download_mode(print, link_timeout=10):
            print("The tablet is in Download Mode.")
            return 0
        print("The tablet doesn't answer over USB (installer or S7-buntu system), or didn't reach "
              "Download Mode.\n" + MANUAL_DOWNLOAD_MODE, file=sys.stderr)
        return 1
    if a.cmd == "report":
        link = tablet.SystemLink(a.host)
        try:
            text = {"report": link.report, "journal": link.journal,
                    "journal-prev": lambda: link.journal(previous=True)}[a.what]()
        except OSError as e:
            print(f"The installed system doesn't answer at {a.host}:{tablet.SYSTEM_PORT} ({e}).",
                  file=sys.stderr)
            return 1
        if a.output:
            Path(a.output).write_text(text)
            print(f"{a.output}: {len(text)} bytes")
        else:
            sys.stdout.write(text)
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
        elif a.cmd == "install" and plan.kernel_only:
            pkg = pipeline.get_kernel_package(plan, rep)
            if not a.yes and input("Update the tablet's kernel and modules, keeping the installed "
                                   "system? [y/N] ").lower() != "y":
                return 1
            dm = DownloadMode(rep)
            family = pipeline.kernel_only_update(
                plan, pkg, rep, ensure_download_mode=lambda why: dm.ensure(why, link_timeout=300),
                reenter=dm.reenter, pit_cache=fetch.cache_dir(), automatic=lambda: dm.automatic)
            print(f"\nKernel updated; the installed {family} system is starting.")
        elif a.cmd == "install":
            pkg = pipeline.get_kernel_package(plan, rep)
            images = (pipeline.build_boot_images(plan, pkg, rep) if plan.test_boot
                      else pipeline.installer_boot_images(plan, pkg, rep))
            root = None if plan.test_boot else pipeline.prepare_root(plan, rep)
            dm = DownloadMode(rep)
            dm.ensure()
            question = ("Tablet found. Replace its boot partitions with the test kernel? [y/N] "
                        if plan.test_boot else "Tablet found. Erase it and install? [y/N] ")
            if not a.yes and input(question).lower() != "y":
                return 1
            pipeline.flash_boot(images, rep, reenter=dm.reenter if dm.automatic else None,
                                pit_cache=fetch.cache_dir(), device_id=plan.device.id)
            if plan.test_boot:
                hello = pipeline.test_boot(rep)
                print(f"\nTest boot passed: {hello.get('model')}, kernel {hello.get('kernel')}, "
                      f"userdata {hello.get('userdata', 0) >> 30} GiB. Nothing else was changed.")
                return 0
            pipeline.finish_install(plan, pkg, root, rep,
                                    ensure_download_mode=lambda why: dm.ensure(why, link_timeout=300),
                                    reenter=dm.reenter, pit_cache=fetch.cache_dir(),
                                    automatic=lambda: dm.automatic)
            print(f"\nDone: {plan.distro.name} is starting on the tablet.")
    except (pipeline.PipelineError, flasher.FlashError) as e:
        print(f"\nerror: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
