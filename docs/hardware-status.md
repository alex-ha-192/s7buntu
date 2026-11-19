# Galaxy Tab S7 (11") hardware status

Kernel: Linux 7.3 + the Tab S7+ series ([JeyKul/gts7xl-mainline](https://github.com/JeyKul/gts7xl-mainline)) + `devices/gts7-mainline/patches`.

**Nothing below has been booted on an 11" Tab S7 yet.** The "Expected" column says how much of it is shared with the Tab S7+, where it works today. The two boards were compared node by node (Samsung's `kona-sec-gts7lwifi-eur-overlay-r07` against `kona-sec-gts7xlwifi-eur-overlay-r06`).

| Part | Tab S7+ (mainline today) | Tab S7 11" | Expected |
|---|---|---|---|
| Boot from the stock bootloader (v1 boot image, appended DTB, board-id) | ✅ | Board IDs `<8 2>`…`<8 7>` (Wi-Fi), `<8 0>`…`<8 7>` (LTE) | Likely |
| CPU, RAM, UFS, reserved memory | ✅ | Same SoC, same Samsung memory map (`kona-sec-memory-common`) | Likely |
| USB gadget (installer), USB-C role switch | ✅ | Same MAX77705, same `usbroute` | Likely |
| Display | Native S6TUUM3 AMOLED driver | NT36523 LCD on dual C-PHY DSI, **no mainline driver**. The bootloader's framebuffer is kept (`simple-framebuffer`, 1600×2560, rotated to landscape through the panel-orientation property) | Picture yes. **No brightness control, no GPU scanout, no screen-off** |
| GPU (Adreno 650) | ✅ | Same; zap firmware copied from the tablet at first boot | GPU works, but GNOME renders in software on the framebuffer until the panel driver exists |
| Touch | ST FTS (different chip) | NT36523 in-cell, I2C `0x01` on i2c5, IRQ GPIO 15. `novatek-nvt-ts` extended for it (no reset or supply handling, chip ID logged) | Probable; the most important thing to verify |
| S Pen (Wacom W9021) | ✅ | Same bus and IRQ; supply moved to GPIO 26 (GPIO 93 is the LCD buck here) | Likely; axes may need flipping (stock inverts X instead of Y) |
| Book Cover Keyboard (pogo) | ✅ | Same bus, GPIOs and protocol; the 11" keyboard has a different top row | Keys work; the F-row may map differently |
| Wi-Fi / Bluetooth (QCA6390) | ✅ | Same GPIOs, same firmware | Likely |
| Battery, charging (MAX77705) | ✅ | Same; 8000 mAh set | Likely |
| Speakers (4× CS35L41) | ✅ | Same addresses; calibration from the tablet's EFS | Likely, needs checking |
| Cameras | ✅ | Same camera GPIOs and buses in the vendor tree | Likely; unverified |
| Sensors (SLPI: accelerometer, light) | ✅ via `gts7xl-sensord` (userspace, not shipped here) | Same DSP | Not wired up in S7-buntu yet: no auto-rotate |
| Suspend | 🟡 | | Expect battery drain |
| Fingerprint | ❌ (TrustZone) | | No |
| LTE modem (SM-T875) | n/a | SDX55 | No |

## What makes it look and feel right (overlay)

- Landscape by default (panel orientation from the device tree), 200% scale picked by GNOME from the panel's physical size, with 125–175% fractional scaling enabled in Settings.
- Touchscreen and S Pen marked as built-in panel devices. The pogo keyboard is marked built-in, so GNOME hides the on-screen keyboard while the keyboard cover is attached.
- Windows open maximised, battery percentage shown, hot corner off, tap-to-click and natural scrolling on the cover trackpad, sensible idle and suspend times.
- Ubuntu: the Dock is at the bottom, auto-hiding, with 56 px touch targets. The Pi kernel tooling is neutralised so updates don't fail.
- Fedora: SELinux off (the tablet kernel is built without it) and `dnf` excludes the generic kernel packages.
- First boot: the filesystem grows to fill the tablet, and DSP, video and GPU firmware is taken from the tablet's own NON-HLOS partition, never downloaded.

## Next steps, in order of impact

1. Boot test on hardware ([bring-up.md](bring-up.md)): framebuffer, touch, USB installer.
2. NT36523 panel driver (`panel-novatek-nt36523` already handles dual-DSI 1600×2560 for Xiaomi tablets; the Tab S7 needs C-PHY and its own init sequence from `kona-sec-gts7l-display-r00.dtsi`). This unlocks GPU-accelerated GNOME, brightness and screen-off.
3. Ship the sensor bridge, for auto-rotate and auto-brightness.
4. Check the pen axes and the keyboard F-row against the stock keymap.

## Why not the Samsung/LineageOS 4.19 kernel?

It is the only kernel known to boot userspace on an SM-T870 today. But systemd 258 and later refuse kernels older than 5.4, and systemd 260 needs 5.10. Fedora 45 and Ubuntu 26.04 ship those versions. `devices/samsung-sm8250-vendor/desktop-linux.config` is kept for reference. Merged onto LineageOS `lineage-24.0`, it gives a configuration with everything systemd 255 needs (verified with `olddefconfig`; a full build was not finished), which would suit Ubuntu 24.04.
