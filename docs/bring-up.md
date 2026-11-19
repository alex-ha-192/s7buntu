# First boot on real hardware

The Tab S7 11" kernel has never run on a tablet. This is how to test it without risking much, and how to collect what's needed when something fails.

## What can go wrong, and how to get back

- **The bootloader rejects the image** and drops to Download Mode. Nothing else has been written yet. Flash Samsung's firmware (or a LineageOS `boot.img`) to go back.
- **The kernel crashes before the screen or USB comes up.** Hold Power + Volume Down for about 10 s to force a restart, then hold Volume Up + Volume Down with the cable plugged in to reach Download Mode. The previous kernel log is kept in RAM (pstore, `ramoops@9fa00000`). The next S7-buntu boot can read it from `/sys/fs/pstore`.
- **Anything after that** can be fixed by running the app again; Download Mode can't be overwritten from Linux.

## Step 1: boot without touching userdata

Build only the boot images, with a debug shell instead of an install:

```sh
./S7-buntu.AppImage boot-images --kernel-package s7buntu-kernel-mainline.tar.xz \
    --distro fedora-45-workstation --cmdline "s7.shell loglevel=7" -o test/
heimdall flash --VBMETA test/vbmeta.img --DTBO test/dtbo.img --BOOT test/boot.img
```

What to look for:

| Sign | Meaning |
|---|---|
| Kernel messages appear on the screen, rotated to landscape | Kernel, DTB, framebuffer and fbcon all work |
| PC sees a new USB network device (`S7-buntu installer`), and `telnet 172.16.42.1` gives a shell | USB, MAX77705 routing and the initramfs work |
| Samsung logo, then back to Download Mode | The bootloader rejected the image. Note any red text on screen |
| Black screen, no USB | Early crash. Force a restart and collect pstore (below) |

In the shell:

```sh
cat /run/s7buntu/init.log
dmesg | grep -iE "nvt|touch|simple|fb|ufs|error|fail" | head -50
cat /proc/bus/input/devices          # is "nt36523-ts" there?
cat /sys/fs/pstore/* 2>/dev/null     # log of the previous, crashed boot
```

Touch test: `hexdump -C /dev/input/eventN` for the `nt36523-ts` device, then tap the screen. If probing failed, the log line `Unsupported touchscreen parameters: …` shows the bytes the controller returned. Those bytes are what the driver needs.

## Step 2: full install

Run the app normally. The installer log stays available while the tablet is in installer mode:

```sh
./S7-buntu.AppImage installer-log
```

After the switch to the installed system, these persist:

- `/var/lib/s7buntu/init.log`: what the initramfs did on the last boot.
- `/var/lib/s7buntu/firstboot.log`: firmware copied from the tablet, schema compilation.
- `journalctl -b`.

## Reporting

Attach `init.log`, `dmesg`, `/proc/bus/input/devices`, and the tablet's model and bootloader version (shown in Download Mode).
