# Smart Remote carrier A

[Wiring diagram](wiring.pdf) · [Electrical schematic](schematic.pdf) · [Assembly top view](assembly-top.svg) · [Populated STEP](carrier-assembled.step) · [Bill of materials](bom.csv) · [Enclosure and fit checks](../mechanical/README.md)

Open `carrier.kicad_pro` with KiCad 9. The self-contained schematic, companion symbol library and routed two-layer PCB use standard KiCad footprints. The STEP contains the four fitted keys and all surface-mount parts. J1–J5 are bare plated-through wire pads with 2.54 mm spacing. Omit commercial pin headers. The four Ø2.2 mm carrier mounting holes are unplated. All components mount on the top. `fabrication/positions.csv` uses KiCad footprint origins, which differ from switch actuator centers. The case/harness interface uses millimetres and 7-bit I²C addresses in [interface.json](interface.json).

## Procurement and cost

One prototype with the full brass weight and a PCB lot allowance totals **11,221 RSD**. The board seller listed one at 3,890 RSD including VAT. MikroPrinc listed the 6×6×4.3 mm switch as available at 18 RSD each, giving **3,980 RSD** in confirmed listed base prices. The remaining **7,241 RSD** consists of unquoted allowances. The optional Waveshare BMM150 adds 890 RSD, giving **12,111 RSD**. Its seller showed three on hand. Availability was read on 22 November 2026. Freight, import charges, optional tooling, commercial printing and assembly labor depend on fulfillment. The selected LRA, protected compact pack and exact ICs lack verified Serbian stock. The earlier 1,850 RSD breakout and 1,790 RSD 603450 cell are different physical parts. [Malina314 board](https://malina314.com/proizvod/esp32-c6-touch-amoled-1-8/) · [MikroPrinc 439](https://www.mikroprinc.com/sr/proizvod/mikro-taster-6x6mm-h43mm) · [Malina314 compass](https://malina314.com/proizvod/bmm150-3-axis/)

## Electrical interface and assembly

1. Order or inspect the carrier as 42×42 mm, 1.6 mm FR-4, 2-layer, 1 oz copper. The two drill files are PTH and NPTH respectively. Use the outline file to define the finished board. Check the plotting preview before fabrication. `fabrication/gerbers/` contains the bare-board files, masks, paste, silk and job metadata.
2. Solder the TI TCA9554PWR (TSSOP-16) and DRV2605LDGSR (VSSOP-10) first. Use the top assembly plot and pin-1 package marks. Solder the passives, Q1, D1–D3 and tactile switches. D1/D2 cathodes go to ground; D3 cathode stripe goes to 3V3. R7 holds Q1's gate low through reset. D3 provides the inductive clamp for the magnetic beeper. Test key common-leg pairs before soldering. Trim tails to 1.5 mm or less below the PCB. Insulate and strain-relieve flexible wires clear of solder joints and plungers.
3. Disconnect battery and USB during wiring. The carrier needs four host wires from the 1.5 mm-pitch **solder pad row**. J1 on the carrier is distinct from the battery connector named J1 on the host. Connect the four nets shown in the wiring diagram. Leave J1-5 open for the oscilloscope. UART GPIO16/17 also carry QMI interrupts through populated zero-ohm resistors R4/R5. Leave those pads, USB data, 5V/VBUS, raw BAT, RTC backup and board speaker pads open. Do not add another charger.
4. J2 goes to the normally-open side switch. J3 drives both LRA leads differentially. J4 optionally takes the Waveshare BMM150 in default I²C mode, powered at 3.3 V. J5 drives the active PUI beeper with positive lead to pin 1. Its drive signal is sustained DC during a beep. The compass breakout defaults to 0x13 and adds bus pull-ups. Keep it away from the LRA, magnetic beeper, screws and current loops, then calibrate in the assembled handset. Use an external prototype harness until an internal mounting location passes fit and magnetic checks.
5. Fit only a protected 4.2 V-termination 1S pack. The reference 500 mAh Adafruit 1578 has a JST-PH 2.0 mm plug. The Waveshare uses a 1.25 mm two-contact battery connector. Verify the exact mating housing with the board or supplied harness. The raw schematic shows host battery J1 pin 1 positive, pin 2 ground. Verify unplugged adapter pin continuity to host ground and separately measure pack output polarity at the host end of the adapter. Never infer polarity from wire colors. Verify PMU charge current and end voltage on USB before attaching the pack. Initial charge target 100 mA at 4.20 V, within the selected pack's 500 mA maximum. Unverified firmware defaults can exceed a smaller pack's limit.

## Bring-up, current and wake behavior

| Stage | Procedure and expected result |
|---|---|
| Isolated carrier | Inspect bridge-prone U2 pins and supply-to-ground resistance. With host and actuators disconnected, use a current-limited 3.3 V bench supply at J1 and external 2.2–4.7 kΩ SDA/SCL pulls for a test master. Probe 0x27 and 0x5A. Remove bench power and temporary pulls before joining the host. |
| Host bus | The host's R29/R30 already pull SDA/SCL to DCDC1 3.3 V through 2.2 kΩ. Start at 100 kHz with short wires. Scope rise time at the farthest device with optional compass attached. Onboard TCA9554 is 0x20, PMU 0x34, QMI 0x6B, RTC 0x51 and ES8311 0x18. Touch uses 0x38 on V1 or 0x15 on V2. |
| Controls | On external 0x27 write output latch reg 1 = 0 before direction reg 3 = 0x1F. Keep input polarity reg 2 = 0. Idle low five input bits are 11111. Pressing Back, Power, Voice, Play or Side clears bits 0–4 respectively. P5 toggles buzzer, P6/P7 toggle diagnostic LEDs. Use masked writes, debounce and bounded output timers. |
| LRA | C10-100 nominal 175 Hz, 2.0 Vrms, 90 mA rated-current maximum. Use the TI LRA mode, set rated/overdrive registers for the exact motor, clamp conservatively, then calibrate after rigid mounting. Begin at reduced drive; scope *differentially* across both outputs. A grounded probe clip on a motor terminal can short the H bridge. Return the driver to standby between effects. |
| Sleep and finder | Poll keys or use timer wake in light sleep. No GPIO deep-sleep wake from the carrier is routed. Front Power is an action key; the native PWR button restarts from PMU-off. A powered-off radio cannot receive finder requests. Measure receive latency at the chosen Zigbee poll interval. |
| Combined load | Scope J1-1 at the carrier and VBAT at host under display + Zigbee TX + haptics + beeper. Record minimum voltage, peak battery/rail current, charging temperature and resets at low and full battery. Test no backfeeding when USB is removed. Check acoustics and motor behavior inside the case. |

| 3.3 V rail planning item | Allocation | Derivation |
|---|---:|---|
| Haptic branch | 120 mA | Bench allowance for motor/driver transients; actuator rating is coil RMS, not rail input current. |
| Beeper branch | 40 mA | PUI rates 30 mA maximum at 3.0 V; capture actual at 3.3 V. |
| Expander, key pulls, LEDs and optional module | 10 mA | Two 1 kΩ series resistors; five 47 kΩ external key pulls, TCA internal pulls, bus and module allowance. |
| Carrier simultaneous | 170 mA | Engineering allocation, not a measured consumption. |
| Host incl. display and radio | 300 mA | Provisional instrument range for active operation; characterize radio peaks and every active PMU rail separately. |
| System screening envelope | 470 mA at equivalent 3.3 V | About 0.46 A at 3.7 V assuming 90% conversion, or 0.54 A at 3.2 V. Actual branches use different rails. Verify pack/PCM discharge rating before exercising the worst case. |

The AXP2101 DCDC1 silicon rating is 2 A; permissible current at the Waveshare pad has no published guarantee. Keep the host and carrier on the same switched rail. Include radio/display peaks and wiring drop in validation. For a nominal 500 mAh pack, 80% usable capacity gives 4 h at a measured average 100 mA or 40 h at 10 mA. These illustrate the arithmetic only. Measure a realistic cycle, including idle polling, to estimate handset runtime.

## Evidence and mechanical limits

KiCad 9.0.2 ERC reports zero errors/warnings. PCB DRC including schematic parity reports zero violations, unconnected pads or footprint mismatches. Logs are in `validation/`. CAD checks do not establish fit, RF performance, local inventory, charging safety or haptic tuning on a physical unit. Regenerate reports with the commands below.

```sh
kicad-cli sch erc --exit-code-violations -o validation/erc.txt carrier.kicad_sch
kicad-cli pcb drc --schematic-parity --exit-code-violations -o validation/drc.txt carrier.kicad_pcb
```

The manufacturer's overview dimension raster depicts the enclosed variant. Calibrating p. 2 of the raw schematic placement artwork against eleven expansion pads on a 1.5 mm pitch gives approximately 33.04×40.64 mm bare PCB and 24.02×36.02 mm hole-center spacing. These values exclude protruding components, glass and connector clearance. The dimensions lack manufacturing tolerances. Reproduce the estimate with `validation/measure_vendor_artwork.py` and the exact PDF hash in `validation/vendor-artwork.json`. Measure a bare sample, panel, USB, switch locations and stack height before final printing. [Vendor schematic](https://files.waveshare.com/wiki/ESP32-C6-Touch-AMOLED-1.8/ESP32-C6-Touch-AMOLED-1.8-Schematic.pdf) · [Board overview and pad pitch](https://docs.waveshare.com/ESP32-C6-Touch-AMOLED-1.8) · [Cased-board drawing](https://docs.waveshare.com/assets/images/ESP32-C6-Touch-AMOLED-1.8-size-567e74ffd49f34e5d3d0e9ef419fcb30.webp)

Sources for electrical limits and component configuration: [AXP2101](https://www.x-powers.com/en.php/Info/product_detail/article_id/95), [TCA9554](https://www.ti.com/lit/ds/symlink/tca9554.pdf), [DRV2605L](https://www.ti.com/lit/ds/symlink/drv2605l.pdf), [C10-100](https://www.precisionmicrodrives.com/datasheets/C10-100%20-%20datasheet-006.pdf), [PUI active indicator](https://puiaudio.com/product/indicators/AI-1027-TWT-3V-R), [protected battery](https://www.adafruit.com/product/1578), [BMM150 module](https://www.waveshare.com/wiki/BMM150_3-Axis_Magnetometer_Sensor). The assembled STEP incorporates standard KiCad package models. [KiCad models and licensing](https://gitlab.com/kicad/libraries/kicad-packages3D)
