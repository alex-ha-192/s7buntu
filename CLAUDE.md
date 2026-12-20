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

## Native display: the default since 2026-12-02 (owner's choice)

The `--native-display` device tree (MDSS + `panel-novatek-nt36523`
`samsung,gts7l-csot-nt36523`) is what the app installs by default;
`--framebuffer` (GUI: Settings → Display) is the fallback. History: the first
versions showed rows of colour on the owner's SM-T870 (10:46-12:56 and a
watched test at 16:25) and left marks that faded (image retention). Fixed with
9029 (PLL_SYSTEM_MUXES on the first PHY enable), 9030 (stop the bootloader's
INTFs, no sync-dual-dsi) and 9031 (brightness); watched test at 17:50: clean
picture, brightness works, and the owner chose it as the default. Still careful:
any change to the panel/DSI/PHY path needs a short test the owner watches.
Open: brightness sometimes stops above the minimum (report section
`backlight`), "DSI PLL(0) lock failed" during PHY probe (harmless so far).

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
python3 -m pytest -q tests                          # 76 tests (7 skipped without qemu)
devices/gts7-mainline/build.sh build/kernel          # kernel package; incremental after the first build
packaging/build-appimage.sh                          # build/S7-buntu-0.1.0-x86_64.AppImage
./build/S7-buntu-0.1.0-x86_64.AppImage install --test-boot --kernel-package build/kernel/s7buntu-kernel-mainline.tar.xz
python3 tools/s7-report.py                           # report from a tablet in installer/test-boot mode
```

The first kernel build cross-compiles everything (needs gcc-aarch64-linux-gnu,
aarch64 libc headers, bc, bison, flex, openssl, cpio, xz, python3).
CI (`.github/workflows/kernel.yml`) publishes the `kernel-latest` release the
app downloads by default; a cold CI build takes ~2.5 h.

## Status on the owner's SM-T870 (Fedora 45), updated 2026-12-02 17:35

Keep this table current: update it whenever an item changes, so the next
session starts from the truth. Details and timeline: `docs/overnight-log.md`.

| # | Item | State | Next step |
|---|---|---|---|
| 1 | GNOME login | ✅ confirmed (fix: overlay made / and /etc root-owned) | - |
| 2 | Wi-Fi | ✅ scans, own MAC from efs | - |
| 3 | Bluetooth | ✅ hci0 up with efs address | scan test |
| 4 | Sound | ✅ Speakers as loud as expected (owner): fsync errata 9027 + PipeWire 16-bit (S24_LE was 48 dB low). Mic responds but quiet: VA_DEC0 gain raised from +16 to +24 dB (108). | Owner: check mic level; if still quiet, raise further or use the TX macro (Samsung's path). Check L/R in landscape (Samsung: FL@43 FR@42 RL@41 RR@40; S7+ port: FL@40). |
| 5 | Display / GPU / brightness | ✅ **Native display, the app's default** (owner, 2026-12-02 17:50+): clean picture, brightness slider works (DCS 3-382). Flicker while scrubbing was automatic brightness fighting the slider: off by default now. | Brightness sometimes stops above minimum (check report `backlight`); GNOME on Adreno, screen off/on, smooth scrolling, idle CPU still to confirm on the native display. |
| 6 | Suspend / shutdown | **Parked by the owner (2026-12-02 17:35), off again** (power key does nothing). Found: (1) s2idle restarted the SoC in the noirq phase when genpd powered off simpledrm's domains -> 9028 keeps them on; (2) SLPI sensor_process crashes ~10-20 s into suspend (frpc_dsp) and its crash IRQ wakes the tablet -> sleep hook stops the SLPI around suspend; (3) with both, it dimmed and went straight back to the login screen (not yet analysed: journal of that boot). Deep CPU idle is off during suspend (hook) as in the SteamOS port. Debug logging (loglevel 8 to pstore, kept in /var/lib/s7buntu/pstore) stays in the hook. GNOME power-off restarts on USB power. | Later: compare with the SteamOS port, which has s2idle working on the same SM-T870 (3/0 in suspend_stats, wake by power key and Vol Up; cpuidle.off=1 on its cmdline; Steam/logind polkit for suspend; docs/steamos/power-keys-6.18.md). Read the 17:31 boot's journal (login screen after suspend), re-enable deep idle once stable, screen off needs native display. |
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
- The installed system has no shell: only the read-only diagnostics socket
  (REPORT, JOURNAL, JOURNAL-PREV, REBOOT download). Experiments ship as builds.
- pstore console logs only reach the console level; `quiet` hides info messages.
  systemd-pstore replaces console-ramoops-0 every boot; a drop-in keeps copies
  in /var/lib/s7buntu/pstore (shown in the report).
- Optional "gaming" (`--gaming`, GUI checkbox on the system page): the app hands the installer a
  `features` file, `/init --finalize` merges it into `/var/lib/s7buntu/features`, and
  `s7buntu-features.timer` sets up FEX-Emu, an x86-64 RootFS and Steam once online
  (`feature-gaming` + `feature-gaming-distro` per distro, `fex-fetch`). Not yet tested on hardware.
- Optional "lomiri" (`--lomiri`, GUI checkbox on the system page, Ubuntu only): same
  `features` mechanism as gaming. `feature-lomiri` (ubuntu overlay) apt-installs `lomiri`,
  `lomiri-desktop-session`, `lomiri-greeter`, `lomiri-keyboard` and
  `mir-platform-graphics-gbm-kms` from the 26.04 archive (checked on packages.ubuntu.com:
  lomiri 0.5.0-10 for arm64; there is no `lomiri-session` package) and fails unless a Lomiri
  session entry appears, so GDM only offers what exists. GNOME stays the default; Lomiri is
  picked from the gear menu on the login screen. Fedora skips it (no script, marked done).
  **Not tested on hardware.** It is Lomiri from the Ubuntu archive on our mainline kernel
  (Mir on GBM/KMS + Freedreno), not UBports' Halium Ubuntu Touch, which needs the Android
  vendor kernel. Unknowns to check on the tablet: Mir starts on the native display and on
  Adreno, UI scale on the 2560x1600 panel (GRID_UNIT_PX), touch rotation, on-screen keyboard.
- The SteamOS port for the same SM-T870 (github.com/Iamtianyuyang/steamos-tabs7,
  docs in Chinese, **no licence file**: reimplement from its notes, credit it,
  don't copy code) has native display, brightness and s2idle working.

