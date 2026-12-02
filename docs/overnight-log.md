# Overnight log, 2026-12-02/03

## Summary (kept up to date)

### Works now (confirmed on the tablet)
- Installer/test-boot shell answers over USB (ping, telnet, s7tool).

### Done but not yet confirmed on the tablet
- (none yet)

### Left to do, and why
- Everything in the overnight list; in progress.

### Needs me (exact actions, in order)
- **The tablet is stuck in a fastboot screen since 01:32** (USB shows `18d1:d00d Google Android`,
  serial R52R70AZS4T; it doesn't answer fastboot commands). Nothing was written to it.
  To recover: hold **Power + Volume Down** for ~10 s until it restarts. BOOT still holds the
  installer kernel from last night, so it comes back to the S7-buntu installer
  (telnet 172.16.42.1). If I got it back myself overnight, this line is gone.

---

## Timeline

- 01:15 Started. Tools present: aarch64 cross gcc + libc headers, bc, bison, flex,
  openssl, cpio, xz, python3 3.14, PySide6 6.12, cmake, patchelf, rsvg-convert,
  libusb. No `heimdall` on PATH (the AppImage builds and bundles its own), no `nc`.
  Sudo was offered by the owner; not needed so far, not used.
- 01:15 First full kernel build started (`devices/gts7-mainline/build.sh build/kernel`).
- 01:20 Tablet: installer kernel `0e14eb1-dirty` (built 2026-12-02 00:23), cmdline has
  `s7.distro=fedora s7.install`. userdata = /dev/sda35, btrfs, subvolumes root/home/var.
- 01:25 Added `tools/s7-sh.py` (run a command on the installer telnet shell, `--get`
  to copy a file). The PC firewall (ufw) blocks inbound connections, so bulk copies use
  `nc -l` on the tablet and a connect from the PC. Mounted
  userdata `ro,rescue=nologreplay,subvolid=5` and copied `var/log/journal` and
  `root/var/lib/s7buntu` to `build/tablet-logs/`.
- Finding: the initramfs writes its state (`overlay`, `grown`, `init.log`,
  `modules-installed`) into the root subvolume's `/var/lib/s7buntu`, but Fedora mounts
  the `var` subvolume over `/var`, so the running system can't see those files and
  anything the overlay puts under `/var` is hidden. To fix.

- 01:31 **Step 0.3a test: `reboot(RESTART2, "bootloader")` from the installer shell** (static
  helper; same kernel path as s7tool will use: IMEM 0x146bf65c = 0x77665500, PON spare = 0x02).
  Result: **not Download Mode**. The tablet came up as `18d1:d00d "Google Android"`, i.e. the
  Qualcomm ABL **fastboot** mode, `getvar all` answered once (`variant: SM8 UFS`,
  `unlocked: yes`, full partition list). My first `getvar all` was piped into `head`, which
  killed fastboot mid-transfer; after that the bootloader stopped accepting any USB OUT data
  (fastboot getvar/reboot time out; USB reset and a raw usbfs drain didn't help).
  Lesson: on this tablet "bootloader" = fastboot. Samsung's Download Mode is a separate
  "download" reason that our device tree doesn't define. Samsung kernels use PON reason
  0x21 (PON_RESTART_REASON_DOWNLOAD) and IMEM restart reason 0x12345671, from memory of
  Samsung's sources, to be verified on the tablet.
- Side finding: this ABL fastboot would allow `fastboot boot` (RAM boot, nothing written) for
  test kernels. Not used: your rules allow flashing only through the app. Your call whether
  the app should learn it.
