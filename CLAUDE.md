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
python3 -m pytest -q tests                          # 32 tests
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

## Planned next work (not started yet)

1. Kernel-only update in the app: flash BOOT with `s7.install`, wait for the
   installer, `put_file("modules.tar.xz")`, `finalize()`, reboot; no rootfs
   write. The overlay is re-applied on the next boot because the initramfs
   version changes. This is how fixes should reach the installed system.
2. Port the S7+ hardware bring-up into `overlay/common/` (hw service, audio-up
   adapted to PipeWire, firstboot additions, BT address, modules-load/blacklists).
3. A way to get logs out of the installed system: e.g. a USB NCM gadget +
   read-only report on a systemd socket (172.16.42.1), or boot into test-boot
   mode, mount userdata from the telnet shell and copy `/var/log/journal`.
4. Test the native display (test boot with `--native-display` first: if the
   screen goes dark, USB still answers).
5. Disable suspend for now; real suspend later.

## Gotchas learned on hardware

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
