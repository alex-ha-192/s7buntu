# First boot on real hardware

The Tab S7 11" kernel has never run on a tablet. This is how to test it without risking much, and how to collect what's needed when something fails.

## Step 0: what to keep before you start

- **Samsung firmware for your exact model and region** (for example SM-T870 with a UK `BTU` CSC), from a firmware downloader such as Bifrost or SamFirm. It holds the stock `BOOT`, `DTBO`, `VBMETA`, `SUPER` and NON-HLOS images, and it is how you go back to Android. Download Mode can only write, not read, so this is also the only practical "backup" of the stock partitions.
- **Your data.** A full install erases `USERDATA`. Nothing else is erased.
- **What S7-buntu writes:** `VBMETA` (verification off), `DTBO` (blanked), `BOOT` (the S7-buntu kernel) and, for a full install only, `USERDATA`. It never writes `SUPER`, `RECOVERY`, NON-HLOS (`apnhlos`), the modem, EFS or the bootloaders. The DSP, GPU and Wi-Fi firmware stays on the tablet and is copied into Linux at first boot from `apnhlos`.

## What can go wrong, and how to get back

- **The bootloader rejects the image** and drops to Download Mode. Flash Samsung's firmware (or a LineageOS `boot.img`) to go back.
- **The kernel crashes before the screen or USB comes up.** Hold Power + Volume Down for about 10 s to force a restart, then hold Volume Up + Volume Down with the cable plugged in to reach Download Mode. The previous kernel log is kept in RAM (pstore, `ramoops@9fa00000`). The next S7-buntu boot can read it from `/sys/fs/pstore`.
- **Anything after that** can be fixed by running the app again; Download Mode can't be overwritten from Linux.

## Step 1: test boot (no data touched)

In the app, tick **Settings → Test boot only**, or use the command line:

```sh
./S7-buntu.AppImage install --test-boot --kernel-package s7buntu-kernel-mainline.tar.xz
```

This flashes `VBMETA`, `DTBO` and `BOOT` (sized from the tablet's own partition table), then waits for the kernel's installer to answer at 172.16.42.1:7070 and prints its log. `USERDATA` is not written: the test kernel stays in installer mode (`s7.install`) even if a system is already there. Some bootloaders accept only one Heimdall session per Download Mode visit: reading the partition table uses it up, and the flash is refused with *Failed to begin session*. Nothing has been written at that point. The app then asks you to restart Download Mode (Power + Volume Down until the screen goes black, then straight away Volume Up + Volume Down), notices the tablet coming back and flashes in a fresh session.

A pass proves several things at once: the bootloader accepted the image, the DTB and board ID matched, and USB works (PHY, Type-C routing, gadget).

What to look for:

| Sign | Meaning |
|---|---|
| Kernel messages on the screen, rotated to landscape | Kernel, DTB, framebuffer and fbcon all work |
| The app reports *Test boot passed*; `telnet 172.16.42.1` gives a shell | USB, MAX77705 routing and the initramfs work |
| Picture for a few seconds, then black, but USB answers | Display clocks or rails were switched off. Check `dmesg` for clk/GDSC/regulator messages |
| Samsung logo, then back to Download Mode | The bootloader rejected the image. Note any red text on screen |
| Black screen, no USB after 2 minutes | Early crash. Force a restart and collect pstore (below) |

The USB gadget is started in the background and retried for up to two minutes, so a slow USB/Type-C probe delays the network but can't stall boot.

To collect everything below in one go, run `python3 tools/s7-report.py` on the PC; it saves `s7buntu-report.txt` (kernel log, regulators, clocks, power domains, GPIOs, input devices, pstore). Or, in the telnet shell:

```sh
cat /run/s7buntu/init.log
dmesg | grep -iE "nvt|touch|simple|fb|ufs|udc|dwc3|error|fail" | head -50
cat /proc/bus/input/devices          # is "nt36523-ts" there?
cat /sys/fs/pstore/* 2>/dev/null     # log of the previous, crashed boot
```

Touch test: `hexdump -C /dev/input/eventN` for the `nt36523-ts` device, then tap the screen. If probing failed, the log line `Unsupported touchscreen parameters: …` shows the bytes the controller returned. Those bytes are what the driver needs.

## Step 2: the display

The app drives the screen with the native NT36523 panel driver by default (MDSS
on two C-PHY DSI links): brightness control, screen-off and GPU-composited
desktop. Signs of success: `dmesg` shows `msm_dpu ... bound ae94000.dsi` and
`ae96000.dsi`, there's a brief blank while MDSS takes over from the firmware
framebuffer, then the picture returns and `/sys/class/backlight/ae94000.dsi.0`
exists. If the picture shows lines or colour rows, or stays dark, run the
kernel-only update again with **Settings → Display: use the firmware
framebuffer** (CLI: `--framebuffer`), which keeps the bootloader's picture
(no brightness control).

## Step 3: full install

Untick *Test boot only* and run the app normally. While the tablet is in installer mode, the installer log is available:

```sh
./S7-buntu.AppImage installer-log
```

After the switch to the installed system, these persist:

- `/var/lib/s7buntu/init.log`: what the initramfs did on the last boot.
- `/var/lib/s7buntu/firstboot.log`: firmware copied from the tablet, Pi package removal (Ubuntu), schema compilation.
- `journalctl -b`.

## Reporting

Attach `init.log`, `dmesg`, `/proc/bus/input/devices`, the output of `heimdall print-pit` (partition sizes) and the tablet's model and bootloader version (shown in Download Mode).
