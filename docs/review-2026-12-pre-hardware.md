# Response to the pre-hardware bring-up review (December 2026)

Each item from *S7-buntu Pre-Hardware Bring-Up Review* is listed with what was checked and what changed.

## 1. NT36523 panel driver

**Review:** `panel-novatek-nt36523.c` has been in mainline since 6.4. Add a `panel_desc` for the Tab S7 instead of writing a driver, and set `phy-type = <PHY_TYPE_CPHY>` on both DSI PHYs.

**Agreed and done** (kernel patches 9003, 9004). The earlier wording "no mainline driver" meant no support for this *panel*. The driver itself was named as the next step in `hardware-status.md`, and the docs now say so precisely.

- New `samsung,gts7l-csot-nt36523` entry. It uses the Samsung kernel's `qcom,mdss-dsi-on-command` for the PPA957DB1 panel, converted packet for packet (359 packets, vendor packet types kept). Then the vendor's post-on 120 Hz select and display-on.
- Mode: 1600×2560 at 120 Hz. These are the per-link vendor timings (800 wide) doubled, the same convention as the Xiaomi entries. Three lanes (C-PHY trios), video burst mode.
- Brightness: DCS `0x51`, two bytes, 0–382 (the vendor's 500 cd/m² maximum), now sent on both DSI links.
- New `*-native-display` device trees enable MDSS, both DSIs (dual, synchronised, DSI1 clocked from DSI0's PHY) and `phy-type = <PHY_TYPE_CPHY>` on **both** PHYs. Checked in the compiled DTB: `phy-type = <0x0b>` on both.
- Built with `W=1`, no warnings.

**One correction:** the Xiaomi Pad 5 Pro (elish) is not D-PHY. Upstream `sm8250-xiaomi-elish-common.dtsi` already sets `PHY_TYPE_CPHY` on both PHYs with three-lane links. That's good news, because the Tab S7 variant follows a layout that already works on this SoC.

**What's held back:** the native display is opt-in (Settings → Display, or `--native-display`). The default stays on the firmware framebuffer until a test boot shows the panel comes up. That way a mistake in an untested panel init can't cost the first boot its only picture.

## 2. First-boot failure points

### simple-framebuffer handover

**Review:** reference the MDSS clocks and power domains from the framebuffer node, or pass `clk_ignore_unused pd_ignore_unused`.

**Already in place, now checked again in the compiled DTB.** The boot command line carries `clk_ignore_unused pd_ignore_unused`. The `dispcc` node lists every display clock in `protected-clocks`, and the framebuffer node holds `power-domains = <&dispcc MDSS_GDSC>`. The DSI PHY and LCD rails (`l5a`, `l9a`, `l14a`, GPIO 135 and GPIO 93 regulators) are `regulator-always-on`.

Clocks were deliberately **not** added to the framebuffer node. The DSI byte and pixel clocks come from the DSI PHY PLLs. Those PHYs are disabled in the framebuffer tree, so simpledrm would try to enable orphan clocks and could fail to probe. That's worse than the problem it solves.

### USB NCM gadget

**Review:** poll for `/sys/class/udc/*` before configuring configfs and starting s7tool, so PID 1 doesn't race.

**Improved.** The initramfs already waited 10 s. It now sets up USB in the background, so PID 1 and `s7tool` never wait on it. It waits up to 120 s for a UDC, re-routes the MAX77705 data switch once the UDC exists, and retries binding if it fails. Progress goes to the kernel log, so it survives in pstore.

### GPIO 93 versus GPIO 26

**Review:** make sure nothing but the LCD buck uses GPIO 93; mark it boot-on and always-on.

**Verified in the compiled DTBs** (`dtc -I dtb -O dts`, matching the `tlmm` phandle):

- GPIO 93: only `lcd-buck-regulator` (`regulator-boot-on`, `regulator-always-on`), in both the default and native trees.
- GPIO 26: only the S Pen supply.
- GPIO 135 (LCD VDD): the regulator, plus a `tert-mi2s-active-state` pin group inherited from `sm8250.dtsi`. No node references that group, so it is never applied.
- GPIO 82 (panel and touch reset): only the panel in the native tree. `pcie1` also lists it as PERST#, but `pcie1` is disabled on this board.

## 3. Distribution image and partitions

### Ubuntu from the Raspberry Pi image

**Review:** the Pi image carries `linux-raspi`, flash-kernel hooks, `raspi-config` and Pi udev/Mesa overrides that can get in the way of freedreno. Build from a generic arm64 base with `ubuntu-desktop-minimal` instead.

**Checked against the image manifest.** The Pi desktop image ships the standard archive `mesa-libgallium`, `libgl1-mesa-dri` and `linux-firmware`, so there is no Pi Mesa. The Pi-specific parts are a short list: `linux-image/modules-*-raspi`, `linux-firmware-raspi`, `flash-kernel(-piboot)`, `rpi-eeprom(-firmware)`, `raspi-utils*`, `u-boot-tools`, `ubuntu-raspi-settings(-desktop)` and the `ubuntu-desktop-raspi` metapackage.

**Changed:** on first boot, Ubuntu now removes those packages offline. It first marks every other package as manually installed, so removing the metapackage, or a later `apt autoremove`, can't take the desktop with it. If removal fails, it falls back to holding them (the old behaviour). The script was dry-run against stub `apt`/`dpkg`.

Building from a generic base would mean running `apt` in an arm64 chroot, as root, on the user's PC or in CI. That gives up the "no root, no emulation" install. It stays an option if the purge turns out not to be enough.

### BOOT partition headroom

**Review:** check BOOT's real size in the PIT; Samsung SM8250 typically allocates 64 MB.

**Changed:** the app now sizes `BOOT` and `DTBO` from the tablet's PIT at flash time (4096-byte blocks on this UFS family). It re-pads to the exact partition size so no stale AVB footer survives. It refuses if the image doesn't fit or if the partition is implausibly small. On the Tab S7+, `BOOT` is 17,408 blocks = 68 MiB. The current `boot.img` uses 19.7 MB of it: `Image.gz` with the initramfs built in, plus the DTB. The modules (13 MB) are installed separately.

## Recommended verification sequence

1. **Backup.** Download Mode can't read partitions, so the practical backup of `BOOT`, `DTBO`, `VBMETA` and `SUPER` is Samsung's firmware for the exact model and region. `bring-up.md` now starts with it. S7-buntu never writes `SUPER`, `apnhlos`, the modem, EFS or the bootloaders, so the firmware blobs stay on the tablet and are copied into Linux at first boot.
2. **Dry run.** Added as **Test boot** (Settings, or `install --test-boot`). It flashes the boot partitions, then waits for the kernel's installer to answer on 172.16.42.1:7070 and prints its log. It never writes `USERDATA` and boots with `s7.install`, so an existing system is ignored too.
