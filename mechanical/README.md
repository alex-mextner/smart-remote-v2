# Handset enclosure · revision A

The rounded handset measures **134 × 52 × 22 mm** across the rigid shells. Four TPU feet raise the underside by 0.8 mm. The clutch projects 0.46 mm from the left side. The 42 mm controls carrier, its mounting clearance and the wired side switch set the 52 mm width. Stacking the cell below the display keeps the length at 134 mm. A continuous glass window sits 0.65 mm below the face. The highest tactile key marks sit 0.45 mm below it.

![Assembled handset front and back](drawings/assembled.png)

![Nominal handset dimensions](drawings/dimensions.png)

![Enclosure and component layers](drawings/exploded.png)

## Files and build

- [handset.step](handset.step) opens as a multi-solid assembly in millimetres. It includes the populated KiCad carrier, side switch, cell limit, metal insert, display stack, beeper and LRA as separately named reference solids.
- [stl/](stl/) contains individual millimetre meshes already placed on the print bed. Print one of each named shell, saddle, control and foot, two translucent column light guides, plus the TPU compass-port plug for the base configuration. The two saddle bridges point toward the ends of the display. Each of the four foot files represents one identical foot. The edge marker, half-weight spacer and fit coupons are optional.
- [enclosure.py](enclosure.py) contains all solid geometry. The origin is the enclosure center in plan at the rigid underside. +Y points to the display, +X to the right when facing it, +Z toward the user. The carrier coordinates and soldered-wire interface are in [interface.json](../hardware/interface.json).
- [verify_exports.py](verify_exports.py) checks exported geometry and carrier registration. [validation.json](validation.json) records results. [drawings.py](drawings.py) renders orthographic views from the source solids.

Rebuild from this directory with Python, CadQuery 2.7, NumPy and Pillow. The drawing script also uses DejaVu Sans fonts.

```sh
python enclosure.py
python verify_exports.py
python compass_pod.py
python drawings.py
```

## Dimensions and fit gates

The manufacturer's published dimension picture depicts the **enclosed** board. Its annotations give 37.60 × 45.20 × 15.00 mm externally and 28.70 × 34.94 mm across the visible display. The hardware package includes the [vector-artwork measurement](../hardware/validation/vendor-artwork.json) and its reproducible scaling method. The product rear photo locates the port, side switches, battery connector, speaker and antenna. Both the official SKU list and V1/V2 identification are in the overview. [Product documentation](https://docs.waveshare.com/ESP32-C6-Touch-AMOLED-1.8) · [Dimension raster](https://docs.waveshare.com/assets/images/ESP32-C6-Touch-AMOLED-1.8-size-567e74ffd49f34e5d3d0e9ef419fcb30.webp) · [Board photograph](https://www.waveshare.com/img/devkit/ESP32-C6-Touch-AMOLED-1.8/ESP32-C6-Touch-AMOLED-1.8-details-intro.jpg)

| Item | Revision A design value | Before final printing |
|---|---|---|
| Bare module envelope | 33.04 × 40.64 mm PCB inferred from schematic artwork at the documented pad pitch, 8.5 mm assumed assembled thickness, board underside Z 17.7 mm | **Untoleranced estimate.** Measure the bare SKU 33305 PCB, glass, rear population and edge lands. Enter measured values and adjust saddles, rear keepout and glass registration. The STEP rear body is simplified. |
| Glass and window | Glass assumption 35.8 × 42.8 mm, corner radius 5.5 mm. Rebate 36.4 × 43.4 mm, visible opening 30.0 × 36.3 mm. | Use a 1:1 active-area image and test all four corners. Check glass corner radius and offsets. Allow gasket clearance. Avoid pressing the flex cable or panel center. |
| USB-C | Right-side opening 13 × 7 mm. Assumed connector center Y 32, Z 16. | Fit with the thickest intended plug and overmold. Check full insertion and end-stop against socket. USB and BOOT/PWR positions all require a sample. |
| Service ports | Two Ø2.1 mm guided access holes in right flank, nominal Y 21.8 and 42.2, Z 16 | Verify with a blunt insulating probe before closing. Use the board's PWR switch to start from PMU-off. The four front keys use the expansion board. |
| Display saddles | Separate removable bridges with 0.30 mm nominal gap to PCB underside. Four enclosure-owned M2 mount points. | Select thin nonconductive compressible pads at bare PCB lands. Watch tall parts, antenna, flex folds and USB; locally relieve bridge or move pads if needed. Keep display unstressed. |
| Carrier | 42 × 42 × 1.6 mm, center (0, −16), underside Z 11.1. Mounts Ø2.2 at X ±17 and Y 0/−32. | Dry-fit the actual PCB. Trim underside leads to ≤1.5 mm and route wires flat. Header pins would exceed the wire-pad design. |
| Front keys | 13.1 × 10.1 mm face inside 13.8 × 10.8 aperture. Stem-to-actuator gap 0.05 mm nominal. Flange rises 0.15 mm before its upper stop. | Print the key coupon and a key. Measure actual switch height, travel, cap freedom and first-layer expansion. File or tune stem length if preloaded. |
| Side clutch | 6 × 6 × 4.3 mm wired switch in separate guide. Approx. 0.055 mm initial actuator clearance. | Load the plunger from inside and hand-cycle with the switch retained. Confirm all solder terminals clear the backstop, rails and carrier. |
| Protected cell | Bay 32.4 × 44.4 mm internally, modeled protected pack limit 31.5 × 43 × 6.5 mm. Connector/lead egress at +Y. | Candidate Adafruit 1578, nominal 29 × 36 × 4.75 mm, 500 mAh. Include PCM, seams and lead exit in the measurement. Pack and plug must have suitable charging specifications and verified MX1.25 polarity. |
| LRA and beeper | Motor Ø10.4 × 4.1 mm design envelope, seat ID 10.6. Beeper Ø9.9 × 5.3 mm envelope, seat ID 10.1. | Use C10-100 LRA and AI-1027-TWT-3V-R indicator or confirm both replacement envelopes. Leave the five downward sound vents open. |
| Brass | 36.4 × 16.0 × 10.0 mm, R1 corners, fully deburred. Pocket 37.0 × 16.6 mm ID. | Use thin nonconductive side shims and two soft top pads, nominal 0.5 mm thick for the 0.4 mm top gap. Bring the seam together by hand and check for rattle. |
| Feet | Four 7 × 17 × 1.45 mm rounded inserts in pockets 0.65 mm deep. | Print one foot and its coupon. Use a thin, uniform adhesive film and verify all four touch a flat plate. |

The design keeps brass and both magnetic actuators away from the cell. The LRA and beeper sit below the controls carrier. The cell has 4.15 mm nominal vertical clearance to the simplified module rear envelope at the maximum modeled pack height. The actual rear stack, connector height, wire bends and cell manufacturer's expansion allowance determine the allowable pack. The optional 29 × 20 mm BMM150 breakout fits in a separately removable nose pod, with fixed orientation for pointing trials. See [compass pod](compass-pod.md). Verify its actual component heights, RF performance and magnetic field error with the fully assembled remote.

## Key lighting

D1 (green) at (−9, +1) and D2 (amber) at (+9, +1) each feed a dedicated printed guide. The source side begins at Z 14.20, approximately 0.405 mm above the top of the fitted 0805 package. The Ø2.45 mm face tips finish at Z 21.60, recessed 0.40 mm in Ø2.8 mm apertures above the key columns. Each guide also follows the inner edge of both translucent keycaps in its column. The rails finish at Z 18.45, leaving 0.25 mm to the cap flange at the modeled 0.35 mm press. The center stems stay clear. D1 and D2 can be driven independently; current handset firmware switches them together after activity.

Dry-fit the optics before bonding. Check that the rails stay above the carrier and never touch any moving cap. In a dark room, illuminate each channel separately on the bench and inspect both rows and the two face dots. Tune surface frosting and cap pigment using the real LEDs. The geometry establishes an unobstructed route and locator windows; uniform illumination and legend contrast depend on the filament and print and have not been measured. Natural filament and adhesive are drawn from the existing case/adhesive allowances.

## Printing and hardware

| Part | Suggested starting settings |
|---|---|
| Shells, saddles and keycaps | PLA baseline, PETG optional after checking shrinkage. Use translucent natural PLA for keycaps. 0.4 mm nozzle, 0.16–0.20 mm layers, 4 perimeters, 5 top/bottom layers, 25–35% infill. Adjust flow and shrinkage to the fit coupons. Use finer layers or 0.25 mm nozzle for crisp key symbols. |
| Lower shell | Base down. Add removable supports only at foot pockets if the slicer bridges poorly. Check the counterbores after slicing. |
| Upper shell | Face down as exported. Use a smooth, clean plate for the rim. Inspect support preview at USB/service tunnels and hollow bosses, and prevent support from bonding inside the pilot holes. |
| Keycaps and clutch | Caps export stem down, clutch on its broad outer face. Use build-plate supports under cap/flange shoulders. Remove support and burrs from sliding surfaces. |
| Column light guides | Natural clear/translucent PLA, solid infill, 0.12–0.16 mm layers. Print the two supplied guides face-tip down with a brim and removable supports beneath the branching rails. Clean and polish the pickup and face tips. Keep the two key-facing rail surfaces lightly frosted to extract light. |
| TPU feet | 95A TPU, 0.16–0.20 mm layers, 3 perimeters, near-solid fill. Flat adhesive face can be lightly cleaned after printing. |
| Optional marker | Clear TPU or a hand-cut transparent silicone mark. Finished 1.4 × 4 × 0.3 mm. Test adhesion, optics and touch on a scrap before attaching at the window edge. |

Use **5 × M2×14** low pan-head enclosure screws, **4 × M2×6** for the carrier and **4 × M2×4** for the saddles. Screw lengths are measured under the head. Stainless or nonmagnetic brass fasteners are appropriate after thread-fit testing. Use heads ≤4.3 mm diameter on the enclosure. Case head seating plane is Z 1.4 mm (Z 1.75 mm at the two nose screws without the optional pod), the M2×14 tip reaches Z 15.4–15.75, and the upper pilot ends at Z 17.59. The carrier screw tip stops 1.2 mm short of its pilot end. The saddle uses 2.2 mm of thread engagement in its isolated boss. These joints use pilot holes in plastic. The pilot coupon offers 1.6, 1.7 and 1.8 mm left to right; test the intended screw/material before choosing the final pilot. Tighten by hand and stop as soon as the parts seat.

### Weight options

At 8.5 g/cm³ the modeled full brass insert adds **49 g**. A 5 mm insert plus the printed half-height spacer adds roughly 25 g brass and up to 3.7 g plastic. Start with the empty pocket to assess one-hand reach, then add fixed mass as desired. For PLA at 1.24 g/cm³ or optional PETG at 1.27 g/cm³, the modeled rigid material is approximately 53–55 g at full density; slicer walls/infill reduce actual use. At an assumed 0.8–1.0 solid fraction, approximately 0.8 g TPU and 25–40 g total for electronics, pack, hardware and wiring, **roughly 118–144 g assembled with full brass** is plausible. Weigh the assembled handset to replace these assumptions.

## Assembly and bench checks

1. **Fit coupons first.** Print the display, key, foot and optional pilot coupons. Test the actual glass/board and cable in the display coupon with both saddles. Record board/glass XY offsets, stack heights, USB face location, PWR/BOOT centers and antenna keepout. Turn an all-white screen on and touch each extreme before committing to a full shell.
2. **Dry fit.** Remove stringing and support. Dry assemble both empty shells and five screws. Check for seam closure and tongue registration. Verify that screw heads clear the support plane and the cap icons and glass clear a flat plate when face down. Keep the cell out during this check.
3. **Prepare the upper.** Place the optional marker with minimal optically compatible adhesive outside the lit area. Seat the module behind the bezel; use small pads only on confirmed bare perimeter lands. Position the saddles behind the PCB with their connecting bars facing away from the display center. Secure with M2×4. Tighten only enough for secure PCB retention, with no visible panel distortion. Check USB and service access again.
4. **Fit controls.** Insert both light guides from inside. Their upper flange bears against the inner roof and each small mid-span tab contacts the land between key rows. Bond those two stationary contact surfaces using the optically compatible adhesive already budgeted. Keep adhesive off the LED pickup, rail faces, window bore and key travel. Insert caps from inside with Back/Power at Y −8 and Voice/Play-Pause at Y −24. Install the captive side plunger, then the wired side switch against the narrow rear backstop. Secure the switch with polyimide tape bridging the plastic guides, keeping the button face and plungers free. The side cap moves in +X. Check every switch with a continuity meter before power.
5. **Prepare the lower.** Bond the LRA flat at (9, −21) with the manufacturer's adhesive arrangement; strain-relieve leads at the exit. Mount the beeper face down at (−8, −19) with a thin annular pad around its sound aperture. Route and insulate the beeper terminals. Keep bends flat below the carrier. Deburr the ballast and shim it in its tail compartment, or leave it empty. Fit the four feet with a thin compatible adhesive.
6. **Fit electronics and cell.** Attach the carrier to the four posts. Dress soldered wires away from switches and screws. Insulate the module rear and any exposed conductors as needed. Fit the protected 1S pack to its tray with a removable battery-rated pull-tab strip, route its lead through the +Y opening and confirm board/cell polarity independently before plugging in. Fasteners and ballast have separate paths. Use the removable lower shell for battery service.
7. **Close and test.** Orient the upper face down so caps stay captive. Mate the lower assembly and plug harnesses with slack outside the pinch line. Seat the locating tabs and close the seam by hand before inserting screws. Tighten gradually. Check no resting switch closures, all key travel/release, USB-C cable retention, acoustic output, haptic response, stability, touch edges, RF link with the user's hand, and charging temperature against the cell/PMU limits. Compare performance with and without ballast, especially if using a magnetometer.

For service, unplug USB, power down, open the five underside screws and support the two shell halves while disconnecting the cell by its connector. Keep tools outside the pouch envelope. A changed cell, motor, speaker, compass, plug or board revision requires another fit check.

## Verification boundary

The CAD build checks single valid solids, exports STEP and STL, and evaluates pairwise static solid intersections with a 0.001 mm³ threshold. The separate verifier reimports the STEP, checks every oriented STL for paired consistently wound manifold edges and positive signed volume, compares carrier datums with the hardware contract, and exercises each modeled plunger at rest, 0.15 mm and 0.35 mm travel against the shell. PCB solder menisci, flexible cables, optional compass, adhesive behavior, optical performance, actual button forces, fastener strength, RF and thermal behavior require a sample. No physical print or bench measurement has been made.
