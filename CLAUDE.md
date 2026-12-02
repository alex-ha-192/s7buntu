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
python3 -m pytest -q tests                          # 65 tests (7 skipped without qemu)
devices/gts7-mainline/build.sh build/kernel          # kernel package; incremental after the first build
packaging/build-appimage.sh                          # build/S7-buntu-0.1.0-x86_64.AppImage
./build/S7-buntu-0.1.0-x86_64.AppImage install --test-boot --kernel-package build/kernel/s7buntu-kernel-mainline.tar.xz
python3 tools/s7-report.py                           # report from a tablet in installer/test-boot mode
```

The first kernel build cross-compiles everything (needs gcc-aarch64-linux-gnu,
aarch64 libc headers, bc, bison, flex, openssl, cpio, xz, python3).
CI (`.github/workflows/kernel.yml`) publishes the `kernel-latest` release the
app downloads by default; a cold CI build takes ~2.5 h.

## Status on the owner's SM-T870 (Fedora 45), updated 2026-12-02 17:50

Keep this table current: update it whenever an item changes, so the next
session starts from the truth. Details and timeline: `docs/overnight-log.md`.

| # | Item | State | Next step |
|---|---|---|---|
| 1 | GNOME login | ✅ confirmed (fix: overlay made / and /etc root-owned) | - |
| 2 | Wi-Fi | ✅ scans, own MAC from efs | - |
| 3 | Bluetooth | ✅ hci0 up with efs address | scan test |
| 4 | Sound | Owner (17:30): speakers and mic still silent. Amps: power up, PLL locked, firmware running during playback (9024/9026), no error flags; FE→BE started. 9027 adds Samsung's fsync errata (ASP_CONTROL4), installed 17:50. Mic now DMIC1 (stock main mic). Samsung names the amps FL@43 FR@42 RL@41 RR@40 (S7+ port: FL@40 RL@41 FR@42 RR@43). | Owner: test speakers after 9027. If still silent: compare amp ASP slot/width registers with Samsung's, and SoC TDM pins (GPIO 69 amp reset unused in our DT). Mic: find out what 'doesn't work' means; consider the TX macro (Samsung's path). |
| 5 | Display / GPU / brightness | Framebuffer (simpledrm) only. Native display **disabled** (see above). Owner wants native display. Review against Samsung done (`docs/native-display-review.md`): panel commands, mode, rate, reset, PLL match; C-PHY timings + drive tuning differed (fixed 9021), 60 ms LP-11 wait added (9022). simpledrm votes interconnect + MMCX (9018/9019). Idle CPU fixed (9017). | **Owner's go-ahead** for a short watched native test (plan in the review doc); the app's refusal is lifted only for that run. Brightness follows. |
| 6 | Suspend / shutdown | Suspend disabled. Owner: power key restarted the tablet (GNOME 'interactive' powers off at once on the lock/login screen; with USB power that's a restart). Power key now does nothing. GNOME power-off works but restarts on USB power. | Owner wants power key → suspend: needs a watched s2idle test. Check whether the bootloader passes androidboot.mode=charger after power-off on USB (report: boot-mode) and stay off in that case. |
| 7 | Cameras | Pictures; front upright; rear 0° (9025). Owner: red shows as blue. Sensor Bayer orders are self-consistent (s5k-tab checked against references on the S7+, s5k3m5 crop starts even), so suspect the software ISP / RGB format naming to the app. | Ask owner: all cameras or rear only, which app. |
| 8 | CPU name | ✅ shown in Settings → About (owner) | - |
| 9 | S Pen | Digitizer answers (LDO13 supply, 9015) | Owner doesn't have the pen now |
| 10 | Auto-rotate / brightness | ✅ auto-rotate works (owner); light sensor bridge up | Auto-brightness needs brightness (item 5) |
| 11 | Touch / splash | Touch works | Check rotation mapping |
| 12 | Clock / video / cover | ✅ RTC offset restore (offline), ✅ iris H.264 enc/dec round trip, ✅ cover keyboard/touchpad | - |
| 13 | kernel-latest / docs | CI current (newest push wins, ~6 min incremental) | Keep docs in step |

Kernel-only updates run fully over USB now (Fedora restarts itself into
Download Mode): `install --kernel-only --device gts7lwifi --kernel-package
build/kernel/s7buntu-kernel-mainline.tar.xz --yes`. Tell the owner before each
restart. The diagnostics report (`s7buntu report`) covers UCM/ACP probe,
PipeWire per user, interconnect/genpd votes, uevents, camera, video codec.

Reference for the bring-up: the S7+ project's `rootfs/overlay/` (clone
https://github.com/JeyKul/gts7xl-mainline; MIT) and Samsung's tree mirrored at
github.com/miraclestars/android_kernel_samsung_sm8250
(`arch/arm64/boot/dts/samsung/gts7l/`, `techpack/display/msm/samsung/NT36523_PPA957DB1/`).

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
- The kernel's initramfs list splits file names at spaces: overlay paths must
  have none (tested). The UCM profile therefore lives in
  `conf.d/sm8250/sm8250.conf`, gated on the card name.
- One failing device in a UCM verb makes PipeWire drop the whole profile.
  `spa-acp-tool -c 0 -vv info` (in the report) shows which PCM fails.
- The 11-inch panel scans in portrait (S7+: landscape), so sensor and camera
  rotations from the S7+ need a quarter turn.
- On the PC's USB port the charger input flaps online/offline about once a
  second; never report every CHGIN interrupt (9017).
- The lpass VA macro's mixer switch changed its channel count on every write,
  even with no change; it went negative and broke capture (9023). The TX, RX
  and WSA macros have the same pattern, but nothing here uses them.
- Samsung's CS35L41 speaker firmware (2020) only reads its CSPL mailbox with
  the driver-to-DSP interrupt (IRQ2_MASK2 bit 20) unmasked (9024), and answers
  RESUME after more than 15 ms.
- The stock audio routing is in vendor's /etc/mixer_paths.xml (copied by
  device-data to /var/lib/s7buntu/vendor-audio, shown in the report): main mic
  DMIC1, sub mic DMIC3, speakers on PRI_TDM_RX_0.
- GNOME's power-button-action 'interactive' powers off immediately on the lock
  and login screens.

