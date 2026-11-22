# Carrier A · slim handset revision B

[Host wiring](wiring.pdf) · [Schematic](schematic.pdf) · [Assembly view](assembly-top.svg) · [Populated carrier STEP](carrier-assembled.step) · [BOM](bom.csv) · [Budget workbook](budget.xlsx) · [Mechanical fit checks](../mechanical/README.md)

Revision B uses **Waveshare ESP32-C6-Touch-AMOLED-2.06, SKU 32769**, with a larger 410 × 502 touch AMOLED. The existing 42 × 42 mm carrier PCB is unchanged; its enclosure placement and host harness have changed. The selected board has an ESP32-C6 for Zigbee, AXP2101 PMU, QMI8658 six-axis IMU and FT3168 touch. Board-specific display support is pinned in the firmware. [Manufacturer overview](https://docs.waveshare.com/ESP32-C6-Touch-AMOLED-2.06) · [Hardware description](https://github.com/waveshareteam/ESP32-C6-Touch-AMOLED-2.06/blob/main/docs/hardware.md)

Open `carrier.kicad_pro` in KiCad 9. The self-contained schematic, companion library and routed two-layer PCB use standard KiCad footprints. The populated STEP includes four front keys and the surface-mount parts. J1–J5 are bare 2.54 mm plated-through wire pads; no headers fit the thin design. Four Ø2.2 mm carrier mounting holes are unplated. All components mount on top. `fabrication/positions.csv` uses footprint origins, which differ from actuator centers. The contract in [interface.json](interface.json) uses millimetres and 7-bit I²C addresses.

## Procurement and cost

The base prototype allowance is **11,321 RSD**, including both brass plates and one prototype PCB-lot allowance. The optional BMM150 adds **890 RSD**, giving **12,211 RSD** before delivery and other fulfillment costs. The spreadsheet retains editable prices, an optional-compass selector, delivery/fees and a separate current/runtime calculation.

| Basis | Amount | Evidence |
|---|---:|---|
| Selected 2.06-inch board | 3,990 RSD | Malina314 indexed seller page retrieved 22 November 2026, including VAT; it listed two. This is not a live stock guarantee. |
| Five 6 × 6 × 4.3 mm switches | 90 RSD | MikroPrinc listing, 18 RSD each; no numeric stock. |
| Other base parts and fabrication | 7,241 RSD | Engineering allowances; exact landed prices and Serbian stock unconfirmed. |
| Base total | **11,321 RSD** | Sum of those three rows. |
| Optional BMM150 | 890 RSD | Prior Malina314 listing, three listed; recheck before ordering. |

[Malina314 2.06 board](https://malina314.com/proizvod/esp32-c6-touch-amoled-2-06/) · [MikroPrinc switch](https://www.mikroprinc.com/sr/proizvod/mikro-taster-6x6mm-h43mm) · [Malina314 compass](https://malina314.com/proizvod/bmm150-3-axis/)

Reconfirm all seller prices and stock before purchasing. Shipping, import charges, tools, commercial printing and assembly labor are excluded. The selected compact protected pack, precise LRA and exact IC packages do not yet have verified Serbian stock. A DRV2605 breakout or a thicker local cell is not a drop-in substitute for the PCB footprint or enclosure.

## Updated host harness

The manufacturer schematic identifies these pads on the **2.06-inch board**. Do not use the former 1.8-inch pad map. Carrier J1 is separate from the host battery connector also called J1. [2.06 schematic V1.0](https://raw.githubusercontent.com/waveshareteam/ESP32-C6-Touch-AMOLED-2.06/main/Schematic/ESP32-C6-Touch-AMOLED-2.06-Schematic-V1.0.pdf)

| Carrier | Host pad | Signal |
|---|---|---|
| J1-1 | TP1 | VCC3V3 / DCDC1 |
| J1-2 | TP2 | Ground |
| J1-3 | TP6 | SDA / GPIO8 |
| J1-4 | TP5 | SCL / GPIO7 |
| J1-5 | Leave open | Expander interrupt diagnostic pad |

The host's UART GPIO16/17 also serve QMI interrupt functions. Do not repurpose those pads without checking the populated circuit. GPIO10 is the touch-reset signal. Leave USB data, raw battery, VBUS and unused pads open. The front Power key is a software action; use the board's native PMU power control to restart a fully powered-off unit. The shared-bus approach polls the carrier; no external GPIO wake wire is fitted.

## Electrical assembly and bring-up

1. Inspect the 42 × 42 × 1.6 mm, two-layer, 1 oz FR-4 carrier fabrication preview. `fabrication/gerbers/` contains outline, copper, mask, paste, silk and job metadata; the separate drill files distinguish plated and nonplated holes.
2. Solder TCA9554PWR **non-A** in TSSOP-16 and DRV2605LDGSR in VSSOP-10, then passives, Q1, LEDs, clamp diode and keys. Check pin-1 marks and the switch's common legs. D1/D2 cathodes face ground; D3's cathode faces 3V3. R7 holds Q1 off during reset. Trim underside tails to ≤1.5 mm. Insulate and strain-relieve all wires.
3. With host and actuators disconnected, bring up the carrier on a current-limited 3.3 V supply, with temporary test-master bus pull-ups. Check addresses **0x27** and **0x5A**. Remove temporary power/pull-ups before joining the host. Start the shared bus at 100 kHz with short wires; scope the farthest rise time and check the total parallel pull-up load.
4. On the external expander, write output latch register 1 = 0 before direction register 3 = 0x1F. Polarity register 2 remains 0. Idle inputs read low five bits 11111; Back, Power, Voice, Play and Side clear bits 0–4. P5 drives the beeper; P6/P7 drive the LED channels. Use masked writes and bounded outputs.
5. J2 connects to the normally-open right clutch. J3 connects differentially to the LRA. J4 optionally takes BMM150 at 3.3 V, normally **0x13**, with its additional pull-ups. J5 supplies the active beeper: pin 1 positive, pin 2 switched negative. A beep uses sustained DC through Q1, not an audio waveform.
6. Use the AXP2101 charger already on the host. Fit only a protected 1S pack with 4.20 V termination. The 500 mAh reference Adafruit 1578 has a JST-PH 2.0 mm plug; the host uses a 1.25 mm connector. Verify the exact mating series and adapter continuity. Host battery J1 pin 1 is positive, pin 2 ground. Independently measure pack polarity at the adapter's host end. Configure and verify the initial **100 mA / 4.20 V** charging target before attaching the cell.

### Display power sequencing

Panel VCI/VDDIO are connected to **VCC3V3**. **ALDO2 drives DSI_PWR_EN through R10, 10 kΩ**. Firmware must explicitly enable ALDO2 at 3.3 V and verify register readback before BSP display initialization. Do not depend on the PMU's previous retained state or change unrelated rails. This follows the actual 2.06 schematic and the firmware bring-up work; it is still untested on hardware.

The expected onboard addresses are AXP2101 **0x34**, QMI8658 **0x6B**, PCF85063A **0x51**, ES8311 **0x18**, ES7210 **0x40** and FT3168 **0x38**. The expansion TCA at 0x27 and DRV at 0x5A share that bus. Confirm the exact board revision before applying an incompatible pin or address map. [Board hardware description](https://github.com/waveshareteam/ESP32-C6-Touch-AMOLED-2.06/blob/main/docs/hardware.md)

### Haptic and power characterization

The C10-100 reference LRA is nominally 175 Hz and 2.0 Vrms. Configure TI's LRA mode and rated/overdrive limits for the actual actuator, then calibrate after rigid mounting. Start at reduced drive and measure differentially across its outputs. Do not attach a grounded probe clip to one H-bridge motor terminal. Return the driver to standby between effects. [C10-100 datasheet](https://www.precisionmicrodrives.com/datasheets/C10-100%20-%20datasheet-006.pdf) · [DRV2605L datasheet](https://www.ti.com/lit/ds/symlink/drv2605l.pdf)

| Planning allocation | Current | Meaning |
|---|---:|---|
| Haptic branch | 120 mA | Allowance for motor/driver transients; coil RMS rating is not input-rail current. |
| Beeper branch | 40 mA | Allowance; PUI rates 30 mA maximum at 3.0 V. Measure at the actual rail. |
| Expander, pulls, LEDs, optional module | 10 mA | Preliminary simultaneous allowance. |
| Carrier simultaneous | 170 mA | Engineering budget, not a measurement. |
| Host, screen and radio | 300 mA | Preliminary instrument-range allowance. Characterize peaks and rails separately. |
| Combined equivalent 3.3 V screening envelope | 470 mA | Approximately 0.46 A at 3.7 V or 0.54 A at 3.2 V, assuming 90% conversion. Verify pack/PCM discharge capability. |

Scope carrier 3V3 and host VBAT under simultaneous display, radio, motor and beeper activity. Record peak current, minimum voltage, reset events and charging temperature at low and high state of charge. Include wire resistance and connector drop. The AXP2101 DCDC1 silicon rating is 2 A, but allowable current through the Waveshare pad is not published. A realistic duty cycle, idle polling and Zigbee receive behavior must be measured before estimating runtime. A 500 mAh pack with an assumed 80% usable charge would mathematically yield 4 h at 100 mA average, or 40 h at 10 mA; neither average has been established for this handset. [AXP2101 manufacturer](https://www.x-powers.com/en.php/Info/product_detail/article_id/95) · [PUI indicator](https://puiaudio.com/product/indicators/AI-1027-TWT-3V-R) · [Reference battery](https://www.adafruit.com/product/1578)

The finder needs the radio and polling path powered. A PMU-off remote cannot receive a find request. Verify finder latency, haptic/beeper output and wake behavior at the selected Zigbee poll interval.

## Manufacturing evidence and limits

Carrier A's retained KiCad 9.0.2 ERC report has zero errors/warnings; its DRC with schematic parity has zero violations, unconnected pads or footprint mismatches. The native carrier copper, component placement and Gerbers were retained for revision B. The new host wiring and enclosure were reviewed separately. Logs are in `validation/`; regenerate after any PCB change:

```sh
kicad-cli sch erc --exit-code-violations -o hardware/validation/erc.txt hardware/carrier.kicad_sch
kicad-cli pcb drc --schematic-parity --exit-code-violations -o hardware/validation/drc.txt hardware/carrier.kicad_pcb
```

The bare display-board envelope is an **untoleranced estimate from placement artwork**, not a vendor fit drawing. `validation/measure_vendor_artwork.py` checks the source PDF hash, calibrates ten QFN pads against the ESP32-C6's 0.4 mm pitch and derives an approximately 37.16 × 45.21 mm graphical extent including the USB edge. CAD rounds this to 37.2 × 45.25 mm. Glass, rear stack, connectors and case access must be measured before final printing. See [measurement data](validation/vendor-artwork.json), [ESP32-C6 package drawing](https://www.espressif.com/sites/default/files/documentation/esp32-c6_datasheet_en.pdf) and [mechanical fit matrix](../mechanical/README.md).

Other primary references: [TCA9554](https://www.ti.com/lit/ds/symlink/tca9554.pdf), [BMM150 breakout](https://www.waveshare.com/wiki/BMM150_3-Axis_Magnetometer_Sensor), [KiCad model licensing](https://gitlab.com/kicad/libraries/kicad-packages3D). CAD, ERC and DRC checks do not establish a physically working, thermally validated or locally stocked product.
