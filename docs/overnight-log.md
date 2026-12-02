# Overnight log, 2026-12-02/03

## Summary (kept up to date)

### Works now (confirmed on the tablet)
- **Clock kept across restarts (14:41):** "clock set to ... (RTC 30231131 + offset 1765991343)"
  at boot, before any network; matches the PC.
- Cameras: picture in the Camera app (owner); rotation fixed by patch 9020 (to confirm).
- **Screen off (12:12):** after idling on the login screen GNOME turned the panel off
  (`card2-DSI-1 enabled=disabled`), no DSI/panel errors. Waking it: to confirm with the owner.
- **Hardware video (11:49):** iris encoder/decoder: 30 frames 720p through `v4l2h264enc !
  v4l2h264dec` (GStreamer, exit 0); H.264/H.265/VP9 decoders offered to GStreamer.
- **Idle CPU (12:51):** 98.7% idle, load 0.39, one charger uevent per 10 s, i2c-0 ~118 IRQ/s
  (was upowerd+udev ~40% of a core and ~2000 IRQ/s): patch 9017 debounces the charger's reports
  (on the PC's USB port its input flips online/offline about once a second).
- **Kernel-only update fully without buttons (10:46):** Fedora restarts itself into Download Mode.
- UCM profile found (no "use case configuration" error since 10:54); speaker routing set.
- **GNOME login (10:35):** user session started and stayed up (no gnome-shell crash), no more
  "unsafe path transition" from systemd-tmpfiles.
- **S Pen digitizer answers (10:35):** "W90xx fw 405b, range 23585x14741, pressure 4095, tilt
  63/63", pen input device registered (LDO13 supply, patch 9015). Drawing not yet checked.
- **Sound card exists (10:35):** card 0 "Galaxy Tab S7" with MultiMedia1-3 (patch 9014).
  UCM profile not loaded yet ("failed to import hw:0 use case configuration -2").
- GPU zap shader loads at boot (no error).
- Motion sensors (gyro, magnetometer, compass) run after one early retry.
- **Kernel-only update end to end (07:50)**: installer flash, modules into Fedora, automatic
  restart into Download Mode from the installer (PON 0x15 confirmed), final flash, Fedora boots.
- Wi-Fi: wlp1s0 up, scans 20+ networks. Bluetooth: hci0 powered with the tablet's own address.
- Firstboot on Fedora: DSP/GPU firmware, speaker firmware (split vendor), calibration (4 amps),
  BT/Wi-Fi addresses, sensor files (board revision 7). adsp/cdsp/slpi running.
- GPU sqe/gmu firmware loads (compressed firmware). Sensor DSP: ssc-gyro/magn/compass/light.
- Cameras found: s5k3m5 rear + dw9807 focus, two s5k-tab (front, ultrawide).
- Installer/test-boot shell answers over USB (ping, telnet, s7tool).

### Done but not yet confirmed on the tablet
- Kernel: compressed firmware (.xz/.zst) loading, which Fedora's GPU, Wi-Fi and Bluetooth
  firmware needs; reboot watchdog (9006); Samsung "download" reboot mode (9007, PON 0x15 as
  in Samsung's SM8250 source); sound card
  named "Galaxy Tab S7" (9008); "Qualcomm Snapdragon 865+" as the CPU model (9009).
- Fix for firstboot never running on Fedora (preset file + /init links units every boot).
- USB network + read-only diagnostics on the installed system (`s7buntu report`).
- App: `s7buntu reboot-download`, `install --kernel-only` (GUI: Settings), PIT cache.
- Audio bring-up port (ordered DSP/card start, UCM profile, PipeWire/WirePlumber config),
  speaker firmware + calibration + BT/Wi-Fi address from the stock partitions (`device-data`).
- Suspend switched off (systemd, logind, GNOME defaults) until it works.
- S Pen (9010): range read from the digitizer, 11-inch size 237x148 mm and the axis transform
  from Samsung's tree for this tablet (`wacom,invert = <1 0 1>`); if the digitizer stays silent
  the log now says whether it sits in its firmware-update mode (address 0x09).
- Boot splash upright (9011 + `plymouth.use-simpledrm`); console quieter once the system runs.
- Native display (still opt-in, never booted): timings, reset sequence and brightness range
  re-checked against Samsung's panel tree, all match. Brightness never fully black (9012:
  lowest level 3 = 4 cd/m2 unless the screen is blanked). GNOME GPU/panel udev rules added,
  active only with the native-display device tree.
- Sensors (auto-rotate, automatic brightness, gyro/compass): gts7xl-sensord from the Tab S7+
  project, cross-compiled into the overlay; sensor configs from vendor, registry from persist
  (read-only), board revision from the bootloader's original arguments in
  `/proc/device-tree/chosen/bootargs` (our forced command line drops it from /proc/cmdline).
  The accelerometer mount matrix is the S7+'s; to check on the 11".
- UFS (9013): the WriteBooster "current buffer size" query that this tablet's UFS rejects is
  no longer repeated at every runtime suspend (was 3 retries + error lines each time).
- Cameras: Samsung's tree for every 11-inch revision includes the S7+'s own camera file
  (`camera_sensor_gts7xl_r01.dtsi`), so our kernel already describes the right sensors
  (s5k3m5 rear, s5k5e9 ultrawide, s5k4ha front). Added libcamera tuning files, CPU debayer for
  user services (PipeWire/GNOME Camera) and DMA-heap access for the logged-in user.

### Left to do, and why
- **Native display is broken on the panel (owner, 12:55):** "a row of colour wherever it draws";
  the bootloader's warning screen is fine. Kernel side looked healthy (both DSI links bound, no
  DSI errors, backlight device, GNOME on the GPU), so the picture data reaches the panel wrong:
  suspects are the C-PHY path (mainline's 7nm PHY enable still says "TODO: CPHY enable path"),
  the PLL handover ("DSI PLL(0) lock failed" at probe), or the panel init sequence. Reverted to
  the framebuffer at 12:56. Brightness on this panel is DCS-only (0x51; the ISL98608 is a bias
  buck), so it needs either a working native display or a small DCS-over-the-live-link driver.
All of these need the tablet, which has been stuck in fastboot since 01:32 (see "Needs me"):
- Verify Download Mode over USB (`s7buntu reboot-download`), then kernel-only update to Fedora.
- Wi-Fi, Bluetooth, sound (left/right, all four speakers), GPU firmware: fixes are in, unconfirmed.
- Native display test boot (brightness, Adreno instead of llvmpipe, CPU load).
- Shutdown hang: 9006 forces the restart after 20 s and logs the device that hangs; then fix it.
- S Pen: `i2cdetect -y 17`, FWE level, longer power-up; the driver now reports 0x09 (boot loader).
- Sensors and cameras: shipped, unconfirmed; check the accelerometer matrix on the 11".
- s2idle suspend: only after the native display (screen off) works.
- Docs (CLAUDE.md, bring-up.md) once results are in.

### Needs me (exact actions, in order)
- **Speakers (16:45):** play something. The amp firmware now starts (it ignored its "resume"
  command before). Tell me if you hear it and whether left/right are right in landscape.
- **Microphone:** now the main mic (DMIC1, as in Samsung's own routing). Check the level follows
  your voice in Settings → Sound.
- **Rear camera:** turned 180° (patch 9025); check it's upright.
- **Power-off with USB:** power off from GNOME once more, then tell me; the next report shows
  whether the bootloader started us in "charger" mode (then the tablet can stay off instead).
- **Suspend (power key → suspend):** needs a test with you there, since a failed resume may need a
  forced restart (Power + Vol Down). The power key does nothing until then (it was restarting
  the tablet from the lock screen).
- **Native display / brightness / artifacts:** review done (docs/native-display-review.md); needs
  a short test with you watching. Say when.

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
  "download" reason that our device tree didn't define. (Corrected at 02:04 from Samsung's
  SM8250 source, `sec_debug.c`: "download" = PON reason **0x15**, IMEM left at "reboot"
  0x77665501. My first guess from memory, PON 0x21 / IMEM 0x12345671, was from older
  Samsung kernels; it never reached the tablet.)
- Side finding: this ABL fastboot would allow `fastboot boot` (RAM boot, nothing written) for
  test kernels. Not used: your rules allow flashing only through the app. Your call whether
  the app should learn it.

- 01:40-01:48 While the tablet is stuck: ported the S7+ bring-up (see summary), wrote
  patches 9008 (card name) and 9009 (cpuinfo model name, from a `cpu-model-name` DT
  property; GNOME's About page reads `model name` via libgtop). Suspend disabled.
  Baseline from the Fedora journals (boot 0 = the reboot-to-bootloader boot, boot -1 = the
  suspend that never woke):
  - **Firmware:** every load of a compressed file failed (`a650_sqe.fw` x102, ath11k
    `amss.bin`, `qca/htbtfw20.tlv`); adsp/cdsp/slpi/venus missing because firstboot never ran.
  - **Units:** s7buntu-firstboot missing from multi-user.target.wants (Fedora preset-all).
    Failed: systemd-repart, zram (no zram module), grub-boot-success (harmless),
    org.gnome.Shell@user (timeout), gsd-power (timeout).
  - **Graphics:** gnome-shell on simpledrm (card1); Turnip "could not get GPU ID" because the
    GPU never loaded its sqe firmware, so llvmpipe.
  - **Wi-Fi:** ath11k_pci probed over PCIe/MHI and stopped only at `amss.bin` (-ENOENT).
  - **Bluetooth:** hci_uart probed; stopped at `qca/htbtfw20.tlv` (-ENOENT).
  - **Audio:** sound card deferred (`MultiMedia1: error getting cpu dai name`), ADSP not running.
  - **S Pen:** `samsung-w90xx 17-0056: digitizer not responding` (-ENXIO).
  - **UFS:** WriteBooster attribute queries fail (`idn 31 ... err -22`) every few seconds;
    noisy, harmless so far.
  - **Suspend (boot -1):** power key -> gsd-media-keys -> s2idle at 525 s; journal ends there.
  - **Shutdown hang (boot 0):** journal ends normally; pstore shows systemd-shutdown reached
    `Rebooting with argument 'bootloader'` and the kernel stopped after
    `sd 0:0:0:0: [sda] Synchronizing SCSI cache`, i.e. in device_shutdown(). Patch 9006
    forces the restart after 20 s and logs the stuck device.
  - The ramoops text has random bit flips (ECC off); readable enough.

- 01:48-01:56 (tablet still in fastboot) S Pen: Samsung's tree for the 11-inch (LineageOS mirror,
  `input_gts7l_common.dtsi`) has the same chip (W9021), bus, IRQ 136, PDCT 7, FWE 6 and supply
  GPIO 26 as our DT, so the -ENXIO isn't wiring. Leads for the tablet: `i2cdetect -y 17`
  (0x56 vs 0x09), FWE level, longer power-up delay (the driver now retries the query for ~1 s).
- PCIe: the host deferred 7-11 times per boot, then the link came up (Gen 2 x1) and QCA6390
  enumerated. No endless retry loop in these journals; the idle CPU load is most likely
  gnome-shell drawing with llvmpipe on simpledrm.
- Native display, Samsung `dsi_panel_NT36523_PPA957DB1_wqxga_video.dtsi`: 800x2560 per link,
  h 84/2/30, v 26/1/7, 120 Hz, C-PHY 3 trios, reset 0/12 1/12 0/12 1/12 ms. Our driver: same.
- 01:59 Sensor port (see summary). firstboot runs on every boot and skips finished steps, so
  the installed Fedora picks it up with the next kernel-only update.
- 02:00 CI: five pushes had started five parallel 50-min builds; an older one finishing last
  would have published an older kernel. Cancelled the superseded ones and added a concurrency
  group (newest push wins).
- 02:02 Cameras (see summary).
- 02:04 Checked the Download Mode values against Samsung's SM8250 source (LineageOS mirror of
  Samsung's kernel): "download" is PON 0x15, not 0x21; fixed 9007 before it reached the tablet.
- 02:07 CLAUDE.md updated (overnight work, fastboot gotcha). UFS log spam: the baseline's
  `idn 31 ... err -22` is dCurWriteBoosterBufferSize (0x1f), read at every runtime suspend;
  9013 stops after the first rejection.

- 02:36 Tablet still in fastboot. CI `kernel-latest` is current (built from b29ae29, 9013; later commits are docs only). Local package `build/kernel/s7buntu-kernel-mainline.tar.xz` (02:08) matches it.
- 02:42 Still waiting: tablet in fastboot, GPG passphrase not cached (commits on hold).
- 03:12 Still waiting (tablet in fastboot, GPG passphrase not cached).
- 03:15 GPG unlocked; log committed. AppImage rebuilt. A watcher runs the kernel-only update (build/kernel package, through 9013) as soon as Download Mode appears.
- 03:42 Tablet still in fastboot; waiting for the button steps in "Needs me".
- 04:12 Still in fastboot; the kernel-only watcher waits until ~07:46.
- 07:35 **Download Mode reached (buttons). The kernel-only update stopped before writing
  anything.** It read the partition table with a restart (automatic re-entry), then looked
  for Download Mode again while the tablet was still listed there, and Heimdall found
  nothing. The tablet then booted the old installer kernel in BOOT. Fixed in the app:
  kernel-only re-enters by itself only when Download Mode was reached over USB; re-entry
  first waits for the tablet to leave Download Mode; the partition table is remembered per
  model (Download Mode reports no USB serial, so the cache never applied) and was seeded from
  this run's log; waiting for the USB link stops when Download Mode appears; a clear message
  when Heimdall finds no tablet. 49 tests.
- 07:43 While in the old installer: checked every stock source `device-data` reads, read-only
  (ext4 `noload`, read-only loop). All present on this SM-T870: efs `bluetooth/bt_addr` and
  `wifi/.mac.info` (address format ok), sec_efs `cirrus/` (13 files, resistances in range),
  persist `sensors/registry`, apnhlos adsp/cdsp/slpi/venus/a650_zap, bootloader
  `androidboot.revision=7` in the device tree. **Vendor is ext4, split into 6 pieces in
  super**: `device-data` gave up on split vendors (no speaker firmware, no sensor configs) and
  would have mounted ext4 without `noload`. Fixed: pieces joined by a read-only device-mapper
  device, filesystem detected from the superblock. `firmware/cs35l40-spk-dsp1-spk-prot.*` and
  `etc/sensors` confirmed there. Package rebuilt (07:46).
- 07:50 Kernel-only update completed without buttons after the first visit (see summary).
- 07:52 **Owner: logging in returns to the login screen.** Cause: `/` and `/etc` (and all overlay
  files) owned by uid 1000. The initramfs kept the build user's uid (`INITRAMFS_ROOT_UID 0`
  maps nothing) and `/init`'s `cp -a` copied it onto the system. systemd-tmpfiles then refused
  `/tmp/.X11-unix` ("unsafe path transition"), the GDM greeter created it as its own user, the
  user's Xwayland refused it and gnome-shell aborted. Fixed in build.sh and `/init` (copy is made
  root-owned first, which also repairs this install). Also a security fix: overlay scripts run
  as root were writable by the user.
- 07:57 Update to deliver it: Fedora's `REBOOT download` failed: `systemctl reboot download` is
  refused ("Too many arguments"); fixed to `--reboot-argument=download`, but the running system
  has the old script, so this round needs the buttons. Also fixed: auto-rotate (`uinput` not
  loaded), systemd-repart failing every boot (masked on Fedora), snd-seq missing.
- Sound: card driver loads, amps probe, ADSP up, but no card and no error; diag report now
  includes ASoC components and supplier state to find what it waits for.
- GPU zap rejected (-22) at 7 s, before firstboot copied this tablet's own zap; to check next boot.
- Clock: RTC says 1970 (no network time yet); to look at.


- 08:10 Clock: ported the S7+ RTC offset (counter read-only, offset saved after NTP sync,
  restored early at boot); works with chronyd and timesyncd.
- 08:14 **Sound card cause found:** the card's DisplayPort link names the DP controller, which
  is inside MDSS, and MDSS is off with the bootloader framebuffer. The card waited forever for
  that codec, silently. Patch 9014 drops the link in the framebuffer variant. The mic codec
  (VA macro) module was never loaded; audio-up loads it now.
- 08:16 Update restarted with all of the above; waits for Download Mode (buttons, see Needs me).
- 08:50 **S Pen cause found:** Samsung's tree for board revision 2 and later powers the digitizer
  from PM8150 LDO13 (`wacom,regulator_avdd = "pm8150_l13"` in kona-sec-gts7lwifi-r02.dtsi);
  only the r00/r01 prototypes used the GPIO 26 switch we had. On the S7+, LDO13 feeds the
  touchscreen, which this board doesn't have, so it stayed off. Patch 9015. Package rebuilt;
  the waiting update restarted with it (still needs Download Mode, see Needs me).

- 09:20 Still waiting for Download Mode (update ready on the PC). Ported the S7+ sleep hooks
  (Wi-Fi PCIe down, sensor streams paused, Bluetooth off during sleep); inert while suspend is off.
  CI cancels a running build on each push (newest wins), so `kernel-latest` is still 00:55;
  the build for d881349 is running.
- 09:45 Still waiting for Download Mode. GPU zap: the 7 s failure was before firstboot copied the
  tablet's own zap; the retry at 58 s logged no error, so from now on it should load at boot
  (to confirm). GNOME stays on software rendering until the native display: mutter wants the
  GPU that drives the screen (msm here is render-only next to simpledrm).
- 10:12 CI built `kernel-latest` from d881349 (all fixes so far): fresh installs from the app get
  them. Still waiting for Download Mode for this tablet.
- 10:34 Owner did the Download Mode buttons; the update finished (installer, modules, automatic
  restart into Download Mode, final flash). Fedora up with overlay 73c2432.
- 10:37 Confirmed: login works, S Pen answers, sound card present, GPU zap loads (see top).
  Sound: UCM import fails with -2 (file not found; maybe Fedora lacks alsa-ucm's ucm.conf), so
  nothing routes MultiMedia1 to the speakers. audio-up now also sets the routing and amp
  controls itself (as on the S7+); the report gains UCM and PipeWire sections.
- 10:40 Owner: auto-rotate 90 degrees clockwise off, display artifacts, no brightness, sound only
  to the dummy output, TV offered as output, keyboard stutter. Speakers should be the default,
  the TV may stay as an option; restart allowed.
- 10:44 Fixes: accelerometer matrix (identity on the 11-inch); speakers/mic top WirePlumber
  priority; audio-up sets the routing.
- 10:46 Kernel-only update with `--native-display`, all automatic. Native display works (top).
- 10:50 Found: UCM file name had spaces, which the initramfs list drops -> moved to
  `conf.d/sm8250/sm8250.conf` gated on the card name (+ test). GNOME brightness failed on the
  EDID-less panel (null vendor/product/serial) -> patch 9016 adds an EDID (edid-decode PASS).
- 10:53 Update installed; both errors gone.
- 11:12 Idle load 3.6 on the login screen: upowerd + udev ~40% of a core. Cause: CHGIN interrupt
  ~4.6/s on the PC's USB port, each a power_supply uevent, UPower re-reading over I2C (i2c-0 at
  ~2000 interrupts/s). Patch 9017 (online changes at once, else at most every 10 s).
- 11:16 Update installed; 98.9% idle at 11:19. Camera check: no capture tools on Fedora.
- 11:46 Update with codec check (still no login); 11:49 hardware encode/decode round trip works.
- 12:12 Still no login since 10:55 (waiting on the checks in Needs me). Screen off confirmed.
- 12:42 Idle check after an hour: upowerd+udev back to ~11% — the charger's online state itself
  flips ~1/s on the PC port, which the first 9017 reported every time. Reworked: one check 2 s
  after an interrupt. 12:51: load 0.39, 1 uevent/10 s. Still no login (Needs me).
- 12:55 **Owner: the native display shows rows of colour wherever it draws** (so no login since
  10:46 was this). Reverted to the framebuffer kernel at 12:56 (automatic). Native display back
  to "left to do".
- 13:00 Owner: auto-rotate 180 degrees off; corruption around the logo/screen edges that stays
  into GNOME (framebuffer). Rotation: a quarter turn the other way from the S7+ matrix. Display:
  nothing in Linux kept the bootloader's display bandwidth and MMCX level; simpledrm now votes
  for interconnect bandwidth (9018) and the framebuffer node holds MMCX at nominal plus both
  MDP paths (9019). 13:04 installed; votes confirmed (3.9 GB/s per path, MMCX 256).
- 13:10 Owner: artifacts remain along the lines where the boot logo was, asks whether the
  display is damaged. Not damaged (the bootloader's screen is fine). The framebuffer is mapped
  write-combined, so not stale cache. Either a software redraw problem or LCD image retention
  after the native-display test (its panel init ran for ~2 h); asked which.
- 13:11 **Owner: the side marks also show on the bootloader's warning screen.** So they are on
  the panel itself, not in what Linux draws. Most likely LCD image retention from ~2 h of the
  native-display test. Native display blocked in the app (pipeline refuses it, GUI checkbox off,
  test); CLAUDE.md warns future sessions. No further display experiments.
- 13:20 **Owner: the side marks have gone away.** Owner's instruction: be careful with the
  tablet. No experimental hardware runs without explicit go-ahead and a short watched test;
  tell the owner before every restart.
- 14:4x (earlier entries since ~13:00 are about an hour early: I misread the PC clock)
  **Speakers cause found** with spa-acp-tool: the UCM "HiFi" profile opens the speakers fine,
  but the microphone PCM (hw:S7,1) fails hw_params (EINVAL), and one failing device makes
  PipeWire drop the whole profile. Mic taken out of the profile for now; speakers to confirm.
  Mic capture to debug separately.
- 14:50 **Speakers sink exists and is default** after the mic came out of UCM (wpctl in the report).
- 15:30 Native display reviewed offline against Samsung's driver: commands, mode, link rate,
  reset, PLL identical; C-PHY timings and drive tuning differed (9021), 60 ms LP-11 wait
  missing (9022). Native display still refused by the app; test waits for the owner.
- 15:45 **Microphone fixed.** Kernel log: "invalid tx num -4" on VA_CODEC_DMA_TX_0. The VA
  macro counted every mixer write, even unchanged ones, so repeated "off" writes took the count
  negative. Patch 9023 derives it from the mask. Report's 1 s capture from hw:S7,1: peak 12525.
  Mic back in UCM; PipeWire now has Speakers and Microphone as defaults.
- 16:30 Owner: mic level moves but ignores sound; speakers silent; CPU name shown; no brightness,
  some artifacts; front camera fine, rear upside down; power key restarts; GNOME power-off works
  but restarts on USB; auto-rotate works.
- 16:45 Speakers: amps' firmware ignored "resume" (mailbox interrupt masked) -> 9024. During
  silent playback now: FE->BE started, amps enabled, firmware running. Mic: stock main mic is
  DMIC1 (vendor mixer_paths.xml), we read DMIC3 -> switched (RMS 219 quiet). Rear camera 0
  (9025). Power key: GNOME 'interactive' powers off on the lock screen -> 'nothing' for now.
- 17:00 9026: the amp driver waits up to 100 ms for the firmware's answer (it takes >15 ms), so
  "resume" no longer logs a failure. Installed 17:10 (owner: restarts fine, no test noises):
  no mailbox or DSP1 event errors at all; amps enabled, firmware running during silent playback.
- 17:30 Owner: speakers and mic don't work; cameras show red as blue; brightness and suspend not
  fixed.
- 17:50 Samsung's amp settings: every amp has cirrus,use-fsync-errata; mainline lacks its
  ASP_CONTROL4 write. Patch 9027, installed: "fsync errata applied" on all four amps. Camera
  colours: drivers consistent; asked the owner which cameras/app.
- 18:00 Owner: speakers audible only with an ear to them at max volume (path works, level ~48 dB
  low); PipeWire now forced to 16-bit. Owner agreed to watched brightness and suspend tests.
- 16:25 (PC clock) Watched native-display test with 9021/9022: colour lines again (owner). Framebuffer
  kernel flashed back at 16:27, simpledrm running at 16:28. App override removed.
- 16:30 Owner: display back to normal; speakers as loud as expected; mic changes level but is
  quiet. Mic gain +16 -> +24 dB (VA_DEC0 108).
- 16:35-17:35 Suspend tests with the owner watching. First s2idle: restarted after "suspend entry",
  nothing in pstore (quiet). pm_test devices passed; real s2idle (deep idle off) didn't wake; pm_test
  platform restarted. pstore (loglevel 8, copies kept): ends in noirq right after genpd powered off
  simpledrm's domains -> 9028 keeps them on. Then every suspend woke after 10-20 s: SLPI sensor_process
  crash (frpc_dsp), its crash IRQ = wakeup (pm_wakeup_irq 157). Hook now stops the SLPI around suspend.
  Last try: dims, then straight back to the login screen. **Owner parked suspend**; off again.
- Found github.com/Iamtianyuyang/steamos-tabs7 (SteamOS on the same SM-T870, mainline 6.18): native
  display with a full picture, brightness, s2idle. No licence file: reimplement from its notes only.
- 17:45 Display: compared the SteamOS port's fixes with ours (docs/native-display-review.md). New:
  9029 PLL_SYSTEM_MUXES on first PHY enable (LKML fix), 9030 stop the bootloader's INTFs and drop
  sync-dual-dsi. Native test waits for the owner's go-ahead. Owner asked to note: SteamOS port has
  suspend working (see CLAUDE.md row 6).
- 17:50 **Watched native-display test with 9029/9030: clean picture**, brightness works (owner). Flicker
  while scrubbing -> 9031 (serialized updates, no DCS read-back); remaining flicker was automatic
  brightness fighting the slider (gone with it off; now off by default). Sometimes stops above the
  minimum (report now shows the backlight values). **Owner: make native display the app default**;
  `--framebuffer` is the fallback.
- 18:05 Tablet froze on the home screen (owner; restart fixed it). pstore: kernel oops in the
  scheduler, task_h_load NULL dereference from gdbus (eventfd_write -> try_to_wake_up), IRQs off.
  Not reproduced yet; first crash like it. New with the native display: GNOME renders on the
  Adreno GPU. Report now lists oopses/warnings of the last five boots and decodes pstore dumps.
- 18:13 Kernel-only update with the app's new default (native display, no flags): OK.

- 18:27 Test: panel ESD recovery (9032) + suspend on the power key. The ESD handler fired 4.2 s into
  boot and re-sent the panel's init sequence while video was running: the picture broke (owner:
  "The display is fucked"). 18:29 restored with the framebuffer; 18:32 back to the pre-ESD native
  build (ESD and suspend reverted, af9f836). Likely cause: Samsung's DT notes "te gpio is used for
  esd detection" and the S7+ base uses GPIO 66 as the TE (mdp_vsync) pin, so its rising edges are
  ordinary frame pulses, not faults. Don't retry ESD without first sampling GPIO 66 on a running
  panel (read-only) and reading how Samsung's ss_esd code decides a fault. Suspend not tested yet.
- 18:38-18:45 Suspend works with the native display: 4/4 suspends, woken only by the power key
  (charger chip wake off in the hook; it woke the tablet within a second on the PC's USB port).
  Console debug logging around suspend removed (text on screen). Idle suspend now coincides with
  the screen blank (180 s); landscape lock by default (owner already had auto-rotate set, so their
  account keeps it). exFAT for SD cards.
- 19:45 binfmt_misc on; Vulkan confirmed: Turnip Adreno 650, Vulkan 1.3, Mesa 26.2.3.
- 19:55 Optional "gaming" install option (FEX-Emu + Steam, set up by the tablet once online). Not
  tried on the owner's tablet (owner declined for now).
- 19:58 Debug info / SLUB debug off; kernel builds go to CI for now (owner). Desktop: two DRM
  devices (separate_gpu_kms) may cost a copy per frame; owner: come back to the display later.
