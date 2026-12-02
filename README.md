# S7-buntu

Desktop Linux for the Samsung Galaxy Tab S7 (SM-T870 Wi-Fi, SM-T875 LTE).

S7-buntu has two parts:

1. **The app**, an AppImage for any x86-64 Linux PC. You pick your tablet and a system (**Fedora Workstation 45** or **Ubuntu 26.04 LTS**). The app downloads the official image, flashes the tablet and installs the system.
2. **The tablet port**: a mainline Linux 7.3 kernel for the 11" Tab S7, an initramfs that installs and boots the system, and an overlay that sets GNOME up for a tablet.

> **Status: running on a real SM-T870 (Fedora 45).** Working: GNOME on the native display with brightness, Wi-Fi, Bluetooth, speakers and microphone, suspend on the power key, auto-rotate, cameras, video decode, the keyboard cover. Details per item in [docs/hardware-status.md](docs/hardware-status.md).
>
> **How to build and flash from a checkout: [docs/user-guide.html](docs/user-guide.html)** (open it in a browser). Short version, after `git pull`:
>
> ```sh
> packaging/build-appimage.sh && devices/gts7-mainline/build.sh build/kernel
> ./build/S7-buntu-0.1.0-x86_64.AppImage install --kernel-only --device gts7lwifi --kernel-package build/kernel/s7buntu-kernel-mainline.tar.xz
> ```

## How an install works

```
PC (S7-buntu app)                                  Tablet
──────────────────                                 ──────
download official image (SHA-256 checked)
pull out its root partition (no root needed)
build boot.img: kernel + Tab S7 DTB               
                 + s7.distro=<family>
                        ── Heimdall, Download Mode ──▶  VBMETA (verification off)
                                                        DTBO   (blanked)
                                                        BOOT   (S7-buntu kernel)
                                                     reboots → initramfs finds no system
                                                     → USB network 172.16.42.1, s7tool
stream root filesystem ─────── TCP over USB ───────▶  written to userdata
ask for SHA-256 of what was written ◀──────────────   read back and hashed
send kernel modules ───────────────────────────────▶  unpacked into the new system
                                                     reboot → initramfs mounts userdata,
                                                     grows it, applies the overlay
                                                     → systemd → GNOME first-run setup
```

`BOOT` and `DTBO` are padded to the sizes in the tablet's own partition table (PIT), read just before flashing. Nothing on the PC runs as root, except a one-time udev rule that lets your user reach the tablet in Download Mode (the app asks first). The root filesystem is written with its superblock last, so an interrupted install never looks bootable. Plug the tablet in again and the installer comes back.

## Using the app

```sh
chmod +x S7-buntu-0.1.0-x86_64.AppImage
./S7-buntu-0.1.0-x86_64.AppImage            # the app
./S7-buntu-0.1.0-x86_64.AppImage list       # command-line interface
./S7-buntu-0.1.0-x86_64.AppImage install --test-boot --kernel-package s7buntu-kernel-mainline.tar.xz   # no data touched
./S7-buntu-0.1.0-x86_64.AppImage install --distro ubuntu-26.04 --kernel-package s7buntu-kernel-mainline.tar.xz
./S7-buntu-0.1.0-x86_64.AppImage install --framebuffer ...             # fallback: firmware framebuffer, no brightness control
./S7-buntu-0.1.0-x86_64.AppImage install --gaming ...                  # also FEX-Emu + Steam, set up by the tablet once online
./S7-buntu-0.1.0-x86_64.AppImage boot-images -o out/   # boot/dtbo/vbmeta + an Odin AP tar for Windows users
```

The tablet kernel is a separate download, a "device package", so the app doesn't need rebuilding when the port improves. By default the app fetches the `kernel-latest` release of this repository, which the `kernel.yml` workflow publishes. In **Settings** you can point it at another repository or choose a local `s7buntu-kernel-mainline.tar.xz`.

The tablet's bootloader must be unlocked first (OEM unlocking, then Volume Up + Volume Down with the cable plugged in). This trips Knox permanently. The app walks through it.

## Repository

| Path | What |
|---|---|
| `app/s7buntu/` | The app: catalog, downloads, image extraction, boot image writer, Heimdall wrapper, installer client, Qt UI, CLI |
| `app/s7buntu/data/` | Devices, kernels and distributions (TOML). Adding a distribution means adding a file here |
| `installer/` | Tablet side: `init` (initramfs), `s7tool.c` (receiver, growfs, fsprobe), `usbroute.c` |
| `overlay/` | Files placed into the installed system: tablet GNOME defaults, firmware setup, distribution fixes |
| `devices/gts7-mainline/` | Kernel patches for the Tab S7 11", config fragment, `build.sh` (makes the device package: `Image.gz` with the initramfs built in, DTBs, `modules.tar.xz`) |
| `devices/samsung-sm8250-vendor/` | Research: config fragment for the LineageOS 4.19 kernel (only usable with systemd ≤ 257, see docs) |
| `packaging/` | AppImage build |
| `tests/` | `pytest`: boot images byte-identical to AOSP `mkbootimg`, image extraction from MBR/GPT ext4/btrfs disks, the installer protocol against the real `s7tool` (native and aarch64 under qemu), and the full pipeline |

```sh
python3 -m pytest -q tests                 # 76 tests (7 skipped without qemu)
devices/gts7-mainline/build.sh build/kernel   # device package (cross-compiles, ~1 h on 2 cores)
packaging/build-appimage.sh                # build/S7-buntu-<version>-x86_64.AppImage
```

## Credits

- [JeyKul/gts7xl-mainline](https://github.com/JeyKul/gts7xl-mainline) (MIT): the Tab S7+ mainline port this kernel is built on (92 patches on Linux 7.3), and `usbroute.c`.
- [Iamtianyuyang/steamos-tabs7](https://github.com/Iamtianyuyang/steamos-tabs7): SM-T870 findings (board IDs, boot chain on the stock bootloader) that shaped this port.
- Samsung's GPL kernel source, via [LineageOS android_kernel_samsung_sm8250](https://github.com/LineageOS/android_kernel_samsung_sm8250): the device trees the Tab S7 description was derived from.
- [Heimdall](https://github.com/Benjamin-Dobell/Heimdall) (MIT), bundled in the AppImage. [BusyBox](https://busybox.net) (GPL-2.0) in the initramfs.

S7-buntu is licensed under the GPL-3.0 (see LICENSE). The kernel patches under `devices/gts7-mainline/patches/` are GPL-2.0-only, like the kernel they modify, and `installer/usbroute.c` is MIT (JeyKul). Ubuntu and Fedora are trademarks of their owners; S7-buntu only downloads their official images.
