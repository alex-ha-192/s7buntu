# Native display: review against Samsung's driver (2026-12-02)

The native display (MDSS + dual C-PHY DSI + `panel-novatek-nt36523`,
`samsung,gts7l-csot-nt36523`) ran on the owner's SM-T870 from 10:46 to 12:56.
It showed rows of colour wherever the desktop drew. Marks were then visible on
the bootloader's warning screen and faded later (image retention). The app
refused `--native-display` until a short test watched by the owner was agreed.

**Update 2026-12-02 17:50:** with 9029-9031 (below, from the SteamOS port's
notes) the picture is clean and brightness works; the native display is now
the app's default and `--framebuffer` the fallback.

This is the offline comparison with Samsung's kernel
(github.com/miraclestars/android_kernel_samsung_sm8250: the panel
`techpack/display/msm/samsung/NT36523_PPA957DB1` dtsi, and the
`techpack/display/msm/dsi/dsi_phy_hw_v4_0.c` and `pll/dsi_pll_7nm.c` drivers).

## Same as Samsung's

| What | Result |
|---|---|
| Panel on-sequence | 359 commands, identical packet for packet, including the 120 ms after sleep-out (0x11). Ours adds Samsung's 120 Hz rate select (page 0x2A reg 0x23 = 0x0D) and display-on afterwards, as the vendor driver does. |
| Off-sequence | Brightness 0, display off (0x28), sleep in (0x10). |
| Mode | Per DSI 800x2560: HFP 84, HSW 2, HBP 30, VFP 26, VSW 1, VBP 7, 120 Hz. Ours is the same, doubled for the full 1600-pixel width. No DSC (topology 2 LM, 0 DSC, 2 interfaces). |
| Link rate | Ours: 997.97 MHz symbol clock per trio, 3 trios, RGB888. Samsung: `panel-clockrate` 998 MHz. |
| PHY global settings | VREG_CTRL_0/1 0x51/0x55, HSTX_STR 0x88, PEMPH 0x11/0x01, LPTX 0x55, LANE_CTRL0 0x17, GLBL_CTRL bit 6. |
| Lane config | CFG0/1/2 `00 00 0a`, clock lane `8a`, as in `kona-sde.dtsi`; no P/N swap. The S7+-only swap for DSI1 lane 1 doesn't apply to the 11-inch. |
| Reset | GPIO 82, active low: low, high, low, high, 12 ms each (Samsung `<0 12> <1 12> <0 12> <1 12>`). |
| PLL | Byte clock = bit clock / 7, pixel clock source divider 3 (DSICLK_SEL 3), SSC off (Samsung: `pll_ssc_disabled`). |

## Different, now fixed in patch 9021 (native-display tree only)

1. **C-PHY timings.** Mainline calculates them; Samsung ships fixed values for
   this panel. At 998 MHz:

   | Register | Mainline | Samsung |
   |---|---|---|
   | TIMING_CTRL_4 (hs_exit) | 0x27 | 0x11 |
   | TIMING_CTRL_5 (clk_pre) | 0x2B | 0x3E |
   | TIMING_CTRL_6 (clk_prepare) | 0x0A | 0x0D |
   | TIMING_CTRL_7 (clk_post) | 0x1A | 0x1E |
   | TIMING_CTRL_8 (hs_rqst) | 0x0B | 0x0A |

   The panel runs in video burst mode with low-power blanking, so the link
   switches between low-power and high-speed on every line. Wrong transition
   timings fit "rows of colour".
2. **PHY drive tuning** (Samsung's `samsung,phy_*` panel properties, applied on
   every PHY enable): VREG_CTRL_0 0x50 (ours 0x51), CTRL_2 0x64 (not written),
   RESCODE_OFFSET_TOP/BOT/MID 0x1F (ours 0x00/0x3C/not written),
   STR_SWI_CAL_SEL 0x04 (ours 0x00).

3. **60 ms in LP-11 before the first command** (`samsung,lp11_sleep_ms_time`);
   ours sent commands 12 ms after reset. Patch 9022.

Patch 9021 reads `qcom,cphy-timings` and `qcom,cphy-tuning` from the PHY node
and writes them at the same point of the enable sequence as Samsung's driver.

## Still open

- "DSI PLL(0) lock failed" during PHY probe. After it, MDSS bound both DSI
  links and ran with no underrun messages, so it doesn't seem to be the cause.
- Mainline's 7nm C-PHY path has TODOs (second-PHY settings on v7.2 hardware,
  lane-swap calculation); neither applies to SM8250 with the default lane map.

## Test plan (only with the owner's go-ahead)

1. The owner watches the screen; the test is short (a few minutes, never left
   running).
2. Kernel-only update with `--native-display` (the app's refusal is lifted for
   this one run only).
3. If anything looks wrong, the owner says so and the framebuffer kernel goes
   back at once (one kernel-only update, about 2 minutes).
4. Collect the report (dsi/dpu messages, PHY registers) and go back to the
   framebuffer unless the picture is perfect.

## Result of the watched test (2026-12-02 16:25)

Kernel-only update with 9021 and 9022 at 16:25. The owner saw colour lines
again within about a minute; the framebuffer kernel was flashed back at 16:26
and was running at 16:28. The fixes above were not the cause. The app refuses
`--native-display` again with no override.

## The SteamOS port's findings (2026-12-02)

github.com/Iamtianyuyang/steamos-tabs7 (SteamOS on the same SM-T870, mainline
6.18; notes in Chinese, no licence file, so nothing copied) got a full colour
test pattern and Steam on this panel after these fixes, compared with ours:

| Their fix | Here |
|---|---|
| Reset GPIO 82 polarity (panel held in reset) | Already right (active-low, logical 1-0-1-0) |
| Init/on/off/brightness sent to both DSI links (DSI1 stayed asleep: half screen) | Already right (dual writes) |
| Brightness high byte first (`_large` helper) | Already right |
| PHY tuning values from the vendor | Same as our 9021 |
| `PLL_SYSTEM_MUXES` never written on the first PHY enable (read 0, vendor 0xc0): the half-screen fix | **Missing: patch 9029** (the LKML fix by Xu Qianhui) |
| Stop INTF1/2 left running by the bootloader before the first modeset (FIFO overflows, lost init commands, SMMU fault storm) | **Missing: patch 9030** |
| `qcom,sync-dual-dsi` left off | Ours had it on; removed in 9030 |
| ESD interrupt (GPIO 66) self-triggering loop | We don't use the ESD line |

Our earlier logs had "DSI PLL(0) lock failed" during PHY probe, which fits a PLL
mux left unprogrammed.
