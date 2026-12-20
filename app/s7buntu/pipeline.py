"""The whole install, as steps the GUI and CLI can drive and report on."""
from __future__ import annotations

import os
import hashlib
import json
import tarfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from . import bootimg, diskimage, fetch, flasher
from .catalog import Device, Distro, Kernel
from .installer_client import Installer, InstallerError


class PipelineError(Exception):
    pass


@dataclass
class Plan:
    device: Device
    kernel: Kernel
    distro: Distro
    kernel_package: Path | None = None   # local device package (.tar.xz)
    github_repo: str = ""                # where kernel packages are published
    workdir: Path = field(default_factory=lambda: fetch.cache_dir() / "work")
    extra_cmdline: str = ""
    display: str = "native-display"      # or "framebuffer" (the firmware's framebuffer, fallback)
    test_boot: bool = False              # flash and boot the kernel, leave userdata alone
    kernel_only: bool = False            # new kernel and modules for the installed system
    distro_family: str = ""              # overrides distro.family (kernel-only: read from the tablet)
    gaming: bool = False                 # FEX-Emu + Steam, set up on the tablet once it has network
    lomiri: bool = False                 # Ubuntu only: Lomiri (Ubuntu Touch's shell) as a second session


def features(plan: Plan) -> list[str]:
    """Optional parts the installed system sets up itself (s7buntu-features.service)."""
    out = ["gaming"] if plan.gaming else []
    if plan.lomiri and (plan.distro_family or plan.distro.family) == "ubuntu":
        out.append("lomiri")
    return out


def send_features(inst: "Installer", feats: list[str], r: "Reporter") -> None:
    """Hand the installer the optional features; /init --finalize adds them to the system."""
    if feats:
        inst.put_file("features", ("\n".join(feats) + "\n").encode())
        r.log("optional features: " + ", ".join(feats) + " (set up on the tablet once it is online)")


class Reporter:
    """Callbacks used by every step; the GUI wires these to widgets."""

    def stage(self, key: str, text: str) -> None: ...
    def progress(self, done: int, total: int) -> None: ...
    def log(self, text: str) -> None: ...
    def cancelled(self) -> bool:
        return False


@dataclass
class KernelPackage:
    path: Path
    manifest: dict

    def read(self, member: str) -> bytes:
        with tarfile.open(self.path) as t:
            f = t.extractfile(member)
            if f is None:
                raise PipelineError(f"{member} missing from the kernel package")
            data = f.read()
        want = self.manifest.get("files", {}).get(member)
        if want and hashlib.sha256(data).hexdigest() != want:
            raise PipelineError(f"{member} in the kernel package is corrupt")
        return data


def open_kernel_package(path: Path) -> KernelPackage:
    try:
        with tarfile.open(path) as t:
            f = t.extractfile("manifest.json")
            manifest = json.load(f) if f else None
    except (tarfile.TarError, OSError, json.JSONDecodeError) as e:
        raise PipelineError(f"{path.name} is not an S7-buntu kernel package ({e})")
    if not manifest or manifest.get("format") != 1:
        raise PipelineError(f"{path.name} is not an S7-buntu kernel package")
    return KernelPackage(path, manifest)


def get_kernel_package(plan: Plan, r: Reporter) -> KernelPackage:
    if plan.kernel_package:
        return open_kernel_package(plan.kernel_package)
    if not plan.github_repo:
        raise PipelineError("No kernel package: choose one in Settings (file or GitHub repository).")
    remote = fetch.github_release_asset(plan.github_repo, plan.kernel.release_tag, plan.kernel.asset)
    r.stage("kernel", "Downloading the tablet kernel")
    path = fetch.download(remote, progress=r.progress, cancelled=r.cancelled)
    return open_kernel_package(path)


def build_boot_images(plan: Plan, pkg: KernelPackage, r: Reporter) -> dict[str, Path]:
    """BOOT, DTBO and VBMETA images for this device and distro."""
    r.stage("boot", "Building the boot image")
    dtb_member = pkg.manifest["devices"].get(plan.device.id)
    if plan.display != "framebuffer":
        variant = pkg.manifest.get("variants", {}).get(plan.device.id, {}).get(plan.display)
        if variant:
            dtb_member = variant
        elif plan.display == "native-display":
            # Older or custom packages: the firmware framebuffer still works
            r.log("This kernel package has no native display device tree for "
                  f"{plan.device.name}; using the firmware framebuffer (no brightness control).")
        else:
            raise PipelineError(f"This kernel package has no {plan.display} device tree for "
                                f"{plan.device.name}")
    if not dtb_member:
        raise PipelineError(f"The kernel package has no device tree for {plan.device.name}")
    kernel = pkg.read(pkg.manifest["image"])
    dtb = pkg.read(dtb_member)
    b = plan.kernel.boot
    family = plan.distro_family or plan.distro.family
    cmdline = " ".join(x for x in (b.get("cmdline", ""), f"s7.distro={family}",
                                   # test boot: stay in the installer even if a system exists
                                   "s7.install loglevel=7" if plan.test_boot else "",
                                   plan.extra_cmdline) if x)
    img = bootimg.BootImage(
        kernel=kernel + dtb,           # the Samsung bootloader takes an appended DTB
        ramdisk=b"\0",                 # the initramfs is built into the kernel
        cmdline=cmdline,
        header_version=b.get("header_version", 1),
        pagesize=b.get("pagesize", 2048),
        base=b.get("base", 0x10000000),
        kernel_offset=b.get("kernel_offset", 0x8000),
        ramdisk_offset=b.get("ramdisk_offset", 0x01000000),
        tags_offset=b.get("tags_offset", 0x100),
    ).pack()
    out = plan.workdir / plan.device.id
    out.mkdir(parents=True, exist_ok=True)
    sizes = plan.device.partition_sizes
    files = {
        "boot": (out / "boot.img", bootimg.pad_to_partition(img, sizes["boot"])),
        # Stock DTBO overlays would be applied on top of our DTB and fail: blank it
        "dtbo": (out / "dtbo.img", b"\0" * sizes["dtbo"]),
        "vbmeta": (out / "vbmeta.img", bootimg.vbmeta_disabled()),
    }
    result = {}
    for key, (path, data) in files.items():
        path.write_bytes(data)
        result[plan.device.partitions[key]] = path
    r.log(f"boot.img: {len(img)} bytes, device tree {dtb_member}, cmdline: {cmdline}")
    return result


def prepare_root(plan: Plan, r: Reporter) -> diskimage.RootImage:
    d = plan.distro
    r.stage("download", f"Looking up the latest {d.name} image")
    remote = fetch.resolve_distro_image(d)
    r.log(f"{remote.name} sha256 {remote.sha256}")
    r.stage("download", f"Downloading {d.name}")
    image = fetch.download(remote, progress=r.progress, cancelled=r.cancelled)
    out = plan.workdir / f"{d.id}-root.img"
    meta = out.with_suffix(".json")
    if out.exists() and meta.exists():
        m = json.loads(meta.read_text())
        if m.get("source") == remote.sha256:
            return diskimage.RootImage(out, m["size"], m["sha256"], m["fs"], m["label"])
    r.stage("extract", f"Unpacking the {d.name} system")
    plan.workdir.mkdir(parents=True, exist_ok=True)
    root = diskimage.extract_root(image, out, expect_fs=d.root_fs, progress=r.progress,
                                  cancelled=r.cancelled)
    meta.write_text(json.dumps({"source": remote.sha256, "size": root.size, "sha256": root.sha256,
                                "fs": root.fs, "label": root.label}))
    r.log(f"root filesystem: {root.fs} '{root.label}', {root.size} bytes")
    return root


PIT_BLOCK = 4096  # UFS: Heimdall's "Partition Block Count" is in 4 KiB blocks


def fit_to_pit(images: dict[str, Path], pit: dict[str, int], by_upper: dict[str, str],
               r: Reporter) -> dict[str, Path]:
    """Re-pad BOOT and DTBO to the partition sizes the tablet itself reports.

    Padding must reach the end of the partition: stale data there (an old AVB
    footer) makes the bootloader reject the image. Images are zero-padded, so
    stripping and re-adding trailing zeros never changes their content.
    """
    out = dict(images)
    for part in ("BOOT", "DTBO", "VBMETA"):
        if part not in images:
            continue
        size = pit[by_upper[part]] * PIT_BLOCK
        path = images[part]
        if part == "VBMETA":
            if path.stat().st_size > size:
                raise PipelineError(f"VBMETA image does not fit the {size}-byte partition")
            continue
        data = path.read_bytes().rstrip(b"\0")
        if len(data) > size:
            raise PipelineError(f"The {part} image needs {len(data)} bytes but the tablet's {part} "
                                f"partition is only {size} bytes.")
        if size < 4 << 20:
            raise PipelineError(f"The tablet reports a {part} partition of only {size} bytes; "
                                "refusing to flash an unexpected layout.")
        if path.stat().st_size != size:
            r.log(f"{part}: tablet partition is {size} bytes (image was padded to "
                  f"{path.stat().st_size}); padding to the tablet's size")
            path = path.with_name(path.stem + ".pit" + path.suffix)
            path.write_bytes(data + b"\0" * (size - len(data)))
        r.log(f"{part}: {len(data)} bytes used of {size}")
        out[part] = path
    return out


def _pit_cache_path(cache_dir: Path | None, serial: str) -> Path | None:
    if not cache_dir or not serial or not serial.replace("-", "").isalnum():
        return None
    return cache_dir / f"pit-{serial}.json"


def flash_boot(images: dict[str, Path], r: Reporter,
               reenter: Callable[[], bool] | None = None,
               pit_cache: Path | None = None, device_id: str = "") -> None:
    """Flash BOOT/DTBO/VBMETA in Download Mode.

    reenter: sends the tablet back to Download Mode by itself (over its USB
    network link) and returns True once it is there. This bootloader accepts
    one Heimdall session per visit; reading the partition table uses one, so
    with reenter the table is read in its own visit instead of asking the
    owner for the button combination.
    pit_cache: directory where the partition table is remembered per tablet
    (by USB serial), so later updates need only one session. Samsung's
    Download Mode reports no serial, so it is then remembered per model
    (device_id): BOOT and DTBO sizes come from the model's stock PIT.
    """
    r.stage("flash", "Checking the tablet's partition table")
    dev = flasher.find_download_mode()
    cache = _pit_cache_path(pit_cache, (getattr(dev, "serial", "") if dev else "") or device_id)
    pit: dict[str, int] | None = None
    fresh_session = False
    if cache and cache.exists():
        try:
            pit = {str(k): int(v) for k, v in json.loads(cache.read_text()).items()}
            r.log(f"partition table of this tablet remembered from an earlier run ({cache.name})")
            fresh_session = True
        except (ValueError, OSError, AttributeError):
            pit = None
    if pit is None:
        pit = flasher.read_pit(r.log, reboot=reenter is not None)
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(pit))
        if reenter is not None:
            r.stage("flash", "Sending the tablet back to Download Mode")
            if not reenter():
                raise PipelineError("The tablet did not come back to Download Mode by itself. Put it in "
                                    "Download Mode with the buttons and try again (the partition table "
                                    "is remembered now, so one visit is enough).")
            fresh_session = True
    # Use the PIT's own spelling: Heimdall matches partition names exactly
    by_upper = {name.upper(): name for name in pit}
    missing = [p for p in [*images, "USERDATA"] if p.upper() not in by_upper]
    if missing:
        raise PipelineError("This tablet has no " + ", ".join(missing) +
                            " partition. Is it a Galaxy Tab S7 (SM-T870/T875)?")
    images = fit_to_pit(images, pit, by_upper, r)
    r.stage("flash", "Writing the boot partitions")
    order = ["VBMETA", "DTBO", "BOOT"]
    ordered = {by_upper[k.upper()]: images[k] for k in order if k in images}
    names = list(ordered)

    def prog(part: str, pct: int):
        idx = names.index(part) if part in names else 0
        r.progress(idx * 100 + pct, len(names) * 100)

    try:
        flasher.flash(ordered, prog, r.log, resume=not fresh_session, reboot=True)
    except flasher.SessionRefused:
        if fresh_session:
            raise
        # Some bootloaders accept only one session per Download Mode visit.
        # Nothing was written: restart Download Mode and flash in a new session.
        r.stage("flash", "Restart Download Mode: hold Power + Volume Down until the screen goes "
                         "black, then at once hold Volume Up + Volume Down (cable plugged in) "
                         "and press Volume Up at the warning")
        r.log("The tablet accepts one session per Download Mode visit. Nothing has been written. "
              "Waiting for it to restart into Download Mode...")
        flasher.wait_for_reentry(r.cancelled)
        r.stage("flash", "Writing the boot partitions")
        flasher.flash(ordered, prog, r.log, resume=False, reboot=True)


def test_boot(r: Reporter, inst: Installer | None = None) -> dict:
    """After flashing: wait for the kernel's installer to answer, change nothing.

    Proves the bootloader accepted the image, the device tree and board ID
    matched, and USB (PHY, Type-C routing, gadget) works.
    """
    inst = inst or Installer()
    r.stage("connect", "Waiting for the new kernel to answer over USB")
    hello = inst.wait(timeout=600, cancelled=r.cancelled)
    r.log(f"tablet answered: {hello}")
    try:
        r.log(inst.log())
    except Exception as e:  # noqa: BLE001 - diagnostics only
        r.log(f"(installer log unavailable: {e})")
    return hello


def installer_boot_images(plan: Plan, pkg: KernelPackage, r: Reporter) -> dict[str, Path]:
    """Boot images that always start the installer (s7.install).

    A full install must not depend on userdata being empty: over an installed
    Fedora or Ubuntu, the normal kernel boots that system and the installer
    never answers (owner, 2026-12-02). The normal kernel follows in
    finish_install().
    """
    return build_boot_images(replace(plan, test_boot=True, distro_family=""), pkg, r)


def finish_install(plan: Plan, pkg: KernelPackage, root: diskimage.RootImage, r: Reporter,
                   ensure_download_mode: Callable[[str], None],
                   reenter: Callable[[], bool] | None = None,
                   pit_cache: Path | None = None,
                   inst: Installer | None = None,
                   automatic: Callable[[], bool] = lambda: True) -> None:
    """After the installer kernel was flashed: write the system, then flash the normal kernel."""
    inst = inst or Installer()
    install_root(root, pkg, r, inst=inst, feats=features(plan), reboot=False)
    images = build_boot_images(plan, pkg, r)
    r.stage("reboot", "Restarting into Download Mode for the final kernel")
    try:
        inst.reboot_download()
    except (OSError, InstallerError) as e:
        r.log(f"restart into Download Mode failed ({e})")
    ensure_download_mode("Flashing the kernel for normal boot")
    flash_boot(images, r, reenter=reenter if automatic() else None, pit_cache=pit_cache,
               device_id=plan.device.id)


def install_root(root: diskimage.RootImage, pkg: KernelPackage, r: Reporter,
                 inst: Installer | None = None, feats: list[str] | None = None,
                 reboot: bool = True) -> None:
    inst = inst or Installer()
    r.stage("connect", "Waiting for the tablet's installer over USB")
    hello = inst.wait(timeout=600, cancelled=r.cancelled)
    r.log(f"tablet: {hello.get('model')} kernel {hello.get('kernel')}, "
          f"userdata {hello.get('userdata')} bytes")
    if hello.get("userdata", 0) < root.size:
        raise PipelineError("The system image does not fit in the tablet's userdata partition")
    r.stage("install", "Copying the system to the tablet")
    inst.write("userdata", root.path, progress=r.progress, cancelled=r.cancelled)
    r.stage("verify", "Checking what was written")
    got = inst.sha256("userdata", root.size)
    if got != root.sha256:
        raise PipelineError(f"Verification failed: the tablet read back {got[:16]}…, "
                            f"expected {root.sha256[:16]}…. Nothing was booted; run the install again.")
    r.log("verified: " + got)
    member = pkg.manifest.get("modules")
    if member:
        r.stage("verify", "Adding the tablet's kernel modules")
        inst.put_file("modules.tar.xz", pkg.read(member))
        send_features(inst, feats or [], r)
        inst.finalize()
        r.log(f"kernel modules for {pkg.manifest.get('kernel_release')} installed")
    if reboot:
        r.stage("reboot", "Starting the new system")
        inst.reboot()


KNOWN_FAMILIES = ("fedora", "ubuntu")


def kernel_only_update(plan: Plan, pkg: KernelPackage, r: Reporter,
                       ensure_download_mode: Callable[[str], None],
                       reenter: Callable[[], bool] | None = None,
                       pit_cache: Path | None = None,
                       inst: Installer | None = None,
                       automatic: Callable[[], bool] = lambda: True) -> str:
    """Put a new kernel and its modules on the tablet, keeping the installed system.

    1. Boot this package's kernel in installer mode (skipped when it is already
       running there), 2. install the modules into the system on userdata,
    3. restart into Download Mode and flash the same kernel for normal boot,
    with the distribution the tablet reports (not the app's selection). The
    initramfs re-applies its overlay on that boot, since its version changed.

    ensure_download_mode(text): returns once the tablet is in Download Mode
    (automatically over USB, or by asking the owner). automatic(): whether
    it got there over USB, so reenter can send it back the same way.
    Returns the distribution.
    """
    from . import tablet
    inst = inst or Installer()
    version = pkg.manifest.get("s7buntu_version", "")
    link = tablet.probe(inst.host)
    if link and link.mode == "installer" and version and link.hello.get("version") == version:
        r.log(f"the tablet already runs this kernel's installer ({version})")
    else:
        if link and link.mode == "system":
            r.log(f"installed system answers: {link.hello}")
        images = build_boot_images(replace(plan, test_boot=True, distro_family=""), pkg, r)
        ensure_download_mode("Starting the installer kernel")
        flash_boot(images, r, reenter=reenter if automatic() else None, pit_cache=pit_cache,
                   device_id=plan.device.id)
    r.stage("connect", "Waiting for the installer over USB")
    hello = inst.wait(timeout=600, cancelled=r.cancelled)
    r.log(f"installer: {hello}")
    family = hello.get("installed", "")
    if family not in KNOWN_FAMILIES:
        raise PipelineError("No installed Fedora or Ubuntu was found on the tablet "
                            f"(it reports {family or 'nothing'!r}); a kernel-only update needs one. "
                            "Nothing on userdata was changed.")
    member = pkg.manifest.get("modules")
    if not member:
        raise PipelineError("The kernel package has no modules")
    r.stage("install", f"Adding the kernel modules to the installed {family} system")
    inst.put_file("modules.tar.xz", pkg.read(member))
    send_features(inst, features(plan), r)
    inst.finalize()
    r.log(f"kernel modules for {pkg.manifest.get('kernel_release')} installed")
    images = build_boot_images(replace(plan, test_boot=False, distro_family=family), pkg, r)
    r.stage("reboot", "Restarting into Download Mode for the final kernel")
    try:
        inst.reboot_download()
    except (OSError, InstallerError) as e:
        r.log(f"restart into Download Mode failed ({e})")
    ensure_download_mode("Flashing the kernel for normal boot")
    flash_boot(images, r, reenter=reenter if automatic() else None, pit_cache=pit_cache,
               device_id=plan.device.id)
    return family
