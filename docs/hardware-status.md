# Galaxy Tab S7 (11") hardware status

Kernel: Linux 7.3 + the Tab S7+ series ([JeyKul/gts7xl-mainline](https://github.com/JeyKul/gts7xl-mainline)) + `devices/gts7-mainline/patches`.

**Booted on an SM-T870 since 2026-12-01** (Ubuntu, then Fedora 45). The last column says what is confirmed on that tablet; the overnight log (`docs/overnight-log.md`) has the details.

| Part | Tab S7+ (mainline today) | Tab S7 11" | Expected |
|---|---|---|---|
| Boot from the stock bootloader (v1 boot image, appended DTB, board-id) | ✅ | Board IDs `<8 2>`…`<8 7>` (Wi-Fi), `<8 0>`…`<8 7>` (LTE) | Likely |
| CPU, RAM, UFS, reserved memory | ✅ | Same SoC, same Samsung memory map (`kona-sec-memory-common`) | Likely |
| USB gadget (installer), USB-C role switch | ✅ | Same MAX77705, same `usbroute` | Likely |
| Display (fallback: `--framebuffer`) | Native S6TUUM3 AMOLED driver | CSOT NT36523 LCD (Samsung PPA957DB1) on dual C-PHY DSI. The default device tree keeps the bootloader's framebuffer (`simple-framebuffer`, 1600×2560, rotated to landscape through the panel-orientation property; dispcc clocks protected, MDSS power domain held, LCD rails always on) | Picture yes. No brightness control, no GPU scanout, no screen-off |
| Display (default since 2026-12-02) | | **Native display is the default.** Confirmed on the owner's SM-T870 (2026-12-02 17:50): clean picture, brightness control (DCS 0x51, 3-382). Needed: C-PHY timings/tuning from the vendor (9021), 60 ms LP-11 (9022), PLL_SYSTEM_MUXES on first PHY enable (9029, LKML fix), stopping the bootloader's INTFs and no sync-dual-dsi (9030), serialized brightness without DCS read-back (9031); the last three from the SteamOS Tab S7 port's notes. Earlier versions showed rows of colour and left temporary marks (image retention). Automatic brightness is off by default (it fought the slider). | `panel-novatek-nt36523` extended with a `samsung,gts7l-csot-nt36523` entry: the vendor on-sequence packet for packet, 1600×2560 at 120 Hz, three C-PHY trios per link, DCS brightness 0–382 sent on both links. `*-native-display` device trees enable MDSS, both DSIs and `phy-type = <PHY_TYPE_CPHY>` on both PHYs (the same layout the Xiaomi Pad 5 Pro uses upstream) | Unknown: the first thing to try after a working framebuffer boot. If the panel doesn't come up the screen goes dark, but USB networking still works, and flashing the default tree again brings the picture back |
| GPU (Adreno 650) | ✅ | Same; zap firmware copied from the tablet at first boot | GPU firmware loads; zap was rejected at boot before the tablet's own copy existed (to recheck). GNOME renders in software until the native display is used |
| Touch | ST FTS (different chip) | NT36523 in-cell, I2C `0x01` on i2c5, IRQ GPIO 15. `novatek-nvt-ts` extended for it (no reset or supply handling, chip ID logged) | Probable; the most important thing to verify |
| S Pen (Wacom W9021) | ✅ | Same bus and IRQ; supply moved to GPIO 26 (GPIO 93 is the LCD buck here). Range read from the digitizer, 237×148 mm and Samsung's axis transform for this tablet (`wacom,invert = <1 0 1>`) in the device tree | Booted: `digitizer not responding` (-ENXIO). The driver now logs whether it sits in firmware-update mode (0x09); needs `i2cdetect -y 17` on the tablet |
| Book Cover Keyboard (pogo) | ✅ | Same bus, GPIOs and protocol; the 11" keyboard has a different top row | Keys work; the F-row may map differently |
| Wi-Fi / Bluetooth (QCA6390) | ✅ | Same GPIOs, same firmware | ✅ Confirmed (Fedora, 2026-12-02): Wi-Fi scans; Bluetooth powered with the tablet's own address |
| Battery, charging (MAX77705) | ✅ | Same; 8000 mAh set | Likely |
| Speakers (4× CS35L41) and microphone | ✅ | Same addresses; calibration from the tablet's EFS | Speakers confirmed loud and clear by the owner (frame sync errata 9027, PipeWire at 16-bit). Microphone picks up sound; gain raised to +24 dB. |
| Cameras | ✅ | Samsung's tree for every 11" revision includes the S7+'s camera file (s5k3m5 rear, s5k5e9 ultrawide, s5k4ha front) | Picture in the Camera app (owner). Rotation turned a quarter for the portrait-scanned panel (9020): upright picture to confirm |
| Sensors (SLPI: accelerometer, light) | ✅ via `gts7xl-sensord` | Same DSP; sensor configs and registry copied read-only from the tablet's vendor and persist | ✅ Sensor DSP up, gyro/magnetometer/compass/light bridges present (Fedora). Auto-rotate service needed `uinput` loaded; fixed, to confirm |
| Suspend | 🟡 | | Switched off for now (systemd, logind, GNOME): the first try never woke up |
| Clock (PM8150 RTC) | ✅ offset service | Same PMIC | RTC counter starts at 1970 and is read-only: an offset is saved once NTP synced and added back at boot (S7+ method); to confirm |
| GNOME login | ✅ | | Login loop fixed (overlay made `/` and `/etc` owned by uid 1000); to confirm |
| Video decode/encode (iris) | ✅ | Same SoC | ✅ Confirmed: H.264 hardware encode + decode round trip through GStreamer's V4L2 elements (2026-12-02) |
| Fingerprint | ❌ (TrustZone) | | No |
| LTE modem (SM-T875) | n/a | SDX55 | No |

## What makes it look and feel right (overlay)

- Landscape by default (panel orientation from the device tree), 200% scale picked by GNOME from the panel's physical size, with 125–175% fractional scaling enabled in Settings.
- Touchscreen and S Pen marked as built-in panel devices. The pogo keyboard is marked built-in, so GNOME hides the on-screen keyboard while the keyboard cover is attached.
- Windows open maximised, battery percentage shown, hot corner off, tap-to-click and natural scrolling on the cover trackpad, sensible idle and suspend times.
- Ubuntu: the Dock is at the bottom, auto-hiding, with 56 px touch targets. On first boot the Raspberry Pi-only packages (Pi kernel, flash-kernel, EEPROM and Pi utilities, Pi settings) are removed offline, after marking the rest of the desktop as manually installed, so the result is plain Ubuntu desktop. Mesa, GNOME and `linux-firmware` in that image are the standard archive packages.
- Fedora: SELinux off (the tablet kernel is built without it) and `dnf` excludes the generic kernel packages.
- First boot: the filesystem grows to fill the tablet, and DSP, video and GPU firmware is taken from the tablet's own NON-HLOS partition, never downloaded.

## Next steps, in order of impact

1. Test boot on hardware ([bring-up.md](bring-up.md)): framebuffer, touch, USB installer.
2. Try the native-display device tree (Settings → Display). If the picture comes up, it brings GPU-accelerated GNOME, brightness and screen-off; then it becomes the default. Things to check if it doesn't: C-PHY timing (the Samsung tree lists `qcom,mdss-dsi-panel-phy-timings` and PHY tuning values that mainline computes itself), and the ISL98608 bias supply on i2c8 (`0x29`, VP/VN 5.5 V), which the bootloader programs and the driver currently leaves alone.
3. Ship the sensor bridge, for auto-rotate and auto-brightness.
4. Check the pen axes and the keyboard F-row against the stock keymap.

## Why not the Samsung/LineageOS 4.19 kernel?

It is the only kernel known to boot userspace on an SM-T870 today. But systemd 258 and later refuse kernels older than 5.4, and systemd 260 needs 5.10. Fedora 45 and Ubuntu 26.04 ship those versions. `devices/samsung-sm8250-vendor/desktop-linux.config` is kept for reference. Merged onto LineageOS `lineage-24.0`, it gives a configuration with everything systemd 255 needs (verified with `olddefconfig`; a full build was not finished), which would suit Ubuntu 24.04.
