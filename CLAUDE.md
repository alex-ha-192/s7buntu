# S7-buntu: notes for Claude Code

Read this first. It is the hand-off from the cloud session that built the
project (Nov–Dec 2026). The owner runs Claude Code on an Arch Linux PC with the
tablet plugged in over USB.

## What this is

- An AppImage app (Qt + CLI, `app/s7buntu/`) that flashes desktop Linux
  (Ubuntu 26.04 / Fedora 45 GNOME) onto a Galaxy Tab S7 11" (SM-T870 Wi-Fi =
  `gts7lwifi`, SM-T875 LTE = `gts7l`).
- A mainline Linux 7.3 kernel for the tablet: the Tab S7+ port
  (JeyKul/gts7xl-mainline, bundled in `devices/gts7-mainline/base/`) plus our
  patches `devices/gts7-mainline/patches/9001-9005`.
- An initramfs (`installer/init`, `installer/s7tool.c`) with an installer mode
  (USB network 172.16.42.1, s7tool on TCP 7070, root telnet shell on 23) and a
  boot mode (mount userdata, apply `overlay/`, switch_root).
- `overlay/`: files copied into the installed system on every boot where the
  initramfs version changed (`common/`, `ubuntu/`, `fedora/`).
- User docs: `docs/bring-up.md`, `docs/hardware-status.md`, guide artifact.

## Standing goal: every feature working (owner's requirement)

Every session continues this list until each item is done **and confirmed on the
real tablet** (logs, sysfs, command output; not just compiled). Fedora first, but
anything distro-specific needs both `overlay/fedora` and `overlay/ubuntu`. Fixes
reach the installed system through the kernel-only update, and a fresh install
from the app must get everything without manual steps. Status per item lives in
`docs/hardware-status.md` and at the top of `docs/overnight-log.md`.

1. GNOME login works (no return to the login screen).
2. Wi-Fi: device up, scans, the tablet's own MAC (from efs).
3. Bluetooth: controller up with the tablet's address (from efs), scans.
4. Sound: speakers (4 amps with firmware + calibration) and mic as normal
   PipeWire devices with working volume; left/right correct in landscape.
5. Display/GPU/performance: native display (MDSS + panel driver), brightness
   control (DCS 0-382, never fully black), screen off/on, GNOME on Adreno (not
   llvmpipe), smooth scrolling, idle CPU near 0%.
6. Suspend and shutdown: no shutdown/reboot hang; s2idle suspend/resume with the
   power key and keyboard cover, screen off while suspended, sensible drain.
   Suspend stays disabled until it is reliable.
7. Cameras: rear and front produce frames through camss/libcamera.
8. CPU shown as "Qualcomm Snapdragon 865+" in GNOME Settings -> About.
9. S Pen: position and pressure, mapped to the built-in screen.
10. Auto-rotate and auto-brightness (sensor DSP, gts7xl-sensord).
11. Touch mapped correctly in landscape and after rotation; boot splash upright.
12. Correct clock (RTC), video decode (venus), keyboard cover.
13. The app's default kernel (`kernel-latest` release) is current; docs updated.

## Native display: disabled after it marked the panel (2026-12-02)

The `--native-display` device tree (MDSS + `panel-novatek-nt36523`
`samsung,gts7l-csot-nt36523`, patches 9003/9004/9016) ran on the owner's
SM-T870 from 10:46 to 12:56. The panel showed rows of colour wherever the
desktop drew, and afterwards marks stayed visible even on the bootloader's own
warning screen (likely LCD image retention). The app now refuses the option.
Do not drive this panel from Linux again without the owner's explicit go-ahead,
a reviewed init/timing comparison against the vendor driver
(`NT36523_PPA957DB1` in Samsung's techpack), and a short test with the screen
watched, never a long unattended run. Brightness depends on this.

## Rules

- Ask the owner before every flash and before anything that writes to the
  tablet. Only BOOT, DTBO, VBMETA and USERDATA may ever be written. Never
  modem, EFS, sec_efs, persist, bootloaders, super, recovery.
- Physical steps (Download Mode: power off, hold Vol Up + Vol Down, plug the
  cable, press Vol Up; forced restart: Power + Vol Down ~10 s) need the owner.
- This bootloader accepts ONE Heimdall session per Download Mode visit; the
  app handles it by asking for a Download Mode restart.
- Commit with the owner's agreement; push to `main` is the established flow.

## Build and test

```sh
python3 -m pytest -q tests                          # 63 tests (7 skipped without qemu)
devices/gts7-mainline/build.sh build/kernel          # kernel package; incremental after the first build
packaging/build-appimage.sh                          # build/S7-buntu-0.1.0-x86_64.AppImage
./build/S7-buntu-0.1.0-x86_64.AppImage install --test-boot --kernel-package build/kernel/s7buntu-kernel-mainline.tar.xz
python3 tools/s7-report.py                           # report from a tablet in installer/test-boot mode
```

The first kernel build cross-compiles everything (needs gcc-aarch64-linux-gnu,
aarch64 libc headers, bc, bison, flex, openssl, cpio, xz, python3).
CI (`.github/workflows/kernel.yml`) publishes the `kernel-latest` release the
app downloads by default; a cold CI build takes ~2.5 h.

## Hardware status on the owner's SM-T870 (2026-12-02)

Full Ubuntu install boots. Works: display via the bootloader framebuffer
(simpledrm), touch (nvt-ts NT36523, ~120 Hz events), battery level and
charging, keyboard cover, UFS, SD card, USB in installer mode.

Not working, in the owner's words, with what we know:

| Problem | Cause / lead |
|---|---|
| No brightness, GNOME in software rendering, laggy scrolling, 35-50% CPU on all cores | simpledrm only. Fix = native display: `--native-display` / Settings → Display (MDSS + dual C-PHY DSI + `panel-novatek-nt36523` entry `samsung,gts7l-csot-nt36523`, patches 9003/9004). Never tried on hardware. With it, add the S7+ udev rules `61-mutter-primary-gpu.rules` and `62-...-panel-card.rules` (see below). Also check CPU load isn't the PCIe host retry loop (`qcom-pcie 1c00000.pcie: cannot initialize host`, re-probing every few seconds). |
| No Wi-Fi / Bluetooth | QCA6390. S7+ loads `pwrseq-qcom-wcn`, `pci-pwrctrl-pwrseq`, `qrtr-mhi`, `ath11k_pci` from a script after the GPU, and `hci_uart` from modules-load.d; sets the BT address with btmgmt from `efs:/bluetooth/bt_addr` and the Wi-Fi MAC from `efs:/wifi/.mac.info`. We do none of this. All are modules in our kernel. |
| No sound | S7+ blacklists `qcom_q6v5_pas qcom_glink_smem snd_soc_cs35l41_i2c snd_soc_sm8250 apr` and loads them in order from `audio-up` (12 s pause before `snd-soc-sm8250`), sets amp mixer controls, keeps amps awake, then loads PulseAudio sinks. Needs amp firmware from `super`→vendor (`firmware/cs35l40-spk-dsp1-spk-prot.{wmfw,bin}` → `/usr/lib/firmware/cirrus/cs35l41-dsp1-spk-prot.*`) and calibration from `sec_efs:/cirrus/*_cal*` → `cirrus/cs35l41-cal-11-00{40..43}.bin`. Ubuntu uses PipeWire: check pipewire-pulse accepts the `pactl load-module` calls or use a WirePlumber/UCM approach. |
| No camera | S7+ has libcamera simple-pipeline tuning files and a webcam service; sensors on the 11" may differ. Needs logs. |
| CPU not shown in GNOME Settings | arm64 /proc/cpuinfo has no "model name". Idea: small kernel patch printing `model name : Qualcomm Snapdragon 865+` (from DT). |
| Can't wake from suspend (screen stays on, power key dead) | Owner wants suspend to work eventually. Stop-gap: disable suspend (logind + sleep.conf + GNOME defaults). Real fix needs the native display (screen off) and the S7+ suspend work (`gts7xl-sleep`, RPMh votes, patches 0075-0078 already in base). |
| S Pen | `samsung-w90xx 17-0056: digitizer not responding` (-ENXIO) even after enabling vdd_spen (GPIO 26) + 200 ms. Probe with i2cdetect on bus 17; check the supply GPIO; driver has S7+ panel size 273x167 mm (11" is 148x236). |

Reference for all of the above: the S7+ project's `rootfs/overlay/` (clone
https://github.com/JeyKul/gts7xl-mainline; MIT). Key files:
`usr/local/sbin/gts7xl-hw`, `usr/local/sbin/audio-up`,
`usr/local/sbin/gts7xl-firstboot` (Python; copies adsp/cdsp/venus/zap from
apnhlos, amp firmware from super's vendor LP partition, calibration, BT/Wi-Fi
addresses), `etc/modprobe.d/adsp.conf`, `etc/modules-load.d/bluetooth.conf`,
`etc/udev/rules.d/6*.rules`, `etc/systemd/system/gts7xl-hw.service`,
`gts7xl-bt-addr.service`, `usr/lib/systemd/system-sleep/*`.
Our firstboot (`overlay/common/usr/libexec/s7buntu/firstboot`) only copies
adsp/cdsp/slpi/venus/zap.

## Done on 2026-12-02 overnight (see docs/overnight-log.md for what is confirmed)

- App/CLI: `s7buntu reboot-download` (installer s7tool `REBOOT download`, or the
  installed system's diagnostics socket), `install --kernel-only` (GUI: Settings),
  `report`, PIT cache per serial. Download Mode is entered over USB when possible.
- Installed system: USB NCM link at 172.16.42.1 with a read-only diagnostics
  socket on 7072 (`overlay/common/usr/libexec/s7buntu/diag`; HELLO, REPORT,
  JOURNAL, JOURNAL-PREV, `REBOOT download`). No shell on purpose.
- Fedora: `systemctl preset-all` disabled our units; fixed with a preset file,
  and /init links overlay units by WantedBy= on every boot. /var is a separate
  btrfs subvolume; /init mounts it.
- Kernel patches 9006 (reboot watchdog, logs the hung device), 9007 (download
  reboot mode), 9008 (sound card name), 9009 (cpuinfo model name), 9010 (S Pen
  range/geometry), 9011 (plymouth.* through CMDLINE_FORCE), 9012 (lowest
  brightness never black); config: compressed firmware loading (Fedora's .xz).
- S7+ bring-up ported: `device-data` (amp firmware, calibration, BT/Wi-Fi
  addresses, sensor files; all read-only from stock partitions), audio-up + UCM
  + WirePlumber, BT address service, sensord (auto-rotate, auto-brightness),
  camera tuning, GPU udev rules (native display only), suspend disabled.
- Still to do: everything above needs confirming on hardware; native display
  test; shutdown hang culprit (9006 logs it); S Pen -ENXIO; s2idle.

## Gotchas learned on hardware

- `reboot bootloader` starts **Qualcomm fastboot** (USB 18d1:d00d), not Download
  Mode. Download Mode is the `download` reason: PON 0x15 (Samsung sec_debug.c).
  Don't pipe `fastboot getvar all` into `head`: killing it mid-transfer left the
  bootloader deaf until a forced restart. s7tool refuses `REBOOT bootloader`.
- The PC firewall (ufw) blocks inbound connections: for bulk copies run `nc -l`
  on the tablet and connect from the PC. `tools/s7-sh.py` runs commands on the
  installer shell.

- Base defconfig has `CONFIG_CMDLINE_FORCE=y`. Patch 9005 lets only these
  boot-image options through: `androidboot.serialno=`, `s7.*`, `loglevel=`,
  `fbcon=`, `quiet`, `splash`, `clk_ignore_unused`, `pd_ignore_unused`.
  Anything else must go in `CONFIG_CMDLINE` or the 9005 allowlist.
- Without `clk_ignore_unused` the framebuffer goes black ~1 s after boot
  (gcc_disp_hf_axi_clk switched off).
- "OEM unlocking" in Developer options only allows unlocking; the unlock is a
  long press of Vol Up in Download Mode. Locked: "Custom Binary(vbmeta)
  Blocked by OEM Lock", and Heimdall still says "upload successful".
- Power-off: Power + Vol Down always restarts; `poweroff -f` restarts while
  USB power is connected. Delay the poweroff and unplug.
- `build.sh` needs an absolute work dir (fixed); a relative one rebuilt
  everything.
