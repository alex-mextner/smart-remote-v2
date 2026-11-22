# Slim white handset · mechanical revision B

The rigid enclosure is **146 × 50 × 14.5 mm**; four flat TPU feet make the overall height **15.1 mm**. Compared with revision A, the body is 34% thinner, 2 mm narrower and 12 mm longer. A larger **2.06-inch touch AMOLED** occupies the upper bay. The clutch is on the **right**, just below the display, recessed 0.20 mm into a guarded opening. Four front keys carry raised **<, O, )))), ||** symbols; their highest points remain 0.50 mm below the face rim. These are modeled features in the STEP and print meshes.

![White revision B, actual CAD with illustrative screen](drawings/hero-white.png)

![Thickness comparison at equal scale](drawings/comparison.png)

The thin package uses three longitudinal bays: display, controls, then the protected cell. Two removable brass plates, 2 and 3 mm thick, provide mass without a tall block. The cell sits above a rigid insulating tray in its own bay. No battery or brass is stacked beneath the screen/radio module.

![Right thumb button detail](drawings/right-clutch.png)

## Deliverables and rebuild

- [handset.step](handset.step): named solids for both shells, controls, optics, feet, carrier and component envelopes.
- [stl/](stl/): individual print meshes on the bed; also four fit coupons and two optional ballast substitutes.
- [ballast/](ballast/): two millimetre DXF cutting profiles and material/thickness notes.
- [drawings/](drawings/): front/isometric hero, dimensions, comparison, exploded assembly, section and right-clutch detail.
- [enclosure.py](enclosure.py): parametric CadQuery source. Origin at body center in plan and rigid underside; +X right, +Y nose, +Z face.
- [validation.json](validation.json), [verify_exports.py](verify_exports.py): exported geometry, switch travel, optical clearance and carrier registration checks.
- [interface.json](../hardware/interface.json): matching electrical/mechanical contract; [BOM](../hardware/bom.csv) and [budget workbook](../hardware/budget.xlsx).

Use Python with CadQuery 2.7, NumPy, Pillow and DejaVu Sans fonts. From the repository root:

```sh
python mechanical/enclosure.py
python mechanical/verify_exports.py
python mechanical/compass_pod.py
python mechanical/drawings.py
```

## What is known, and what still needs a sample

The selected board is **Waveshare ESP32-C6-Touch-AMOLED-2.06, SKU 32769**, with a 410 × 502 panel. The manufacturer's drawing gives **42 × 50.8 × 13.6 mm for the supplied cased product**. The supplied case must be removed for this design. The official material does not provide a toleranced bare assembly STEP. We derived an approximately 37.2 × 45.25 mm envelope from the schematic placement artwork and the ESP32-C6 QFN pin pitch. This is a graphical estimate, not a measured fit. The rear stack, glass outline and connector registration are explicit provisional parameters. [Manufacturer documentation](https://docs.waveshare.com/ESP32-C6-Touch-AMOLED-2.06) · [Cased drawing](https://files.waveshare.com/wiki/ESP32-C6-Touch-AMOLED-2.06/Esp32-s3-touch-amoled-2_06_dimensions.pdf) · [Reproducible artwork estimate](../hardware/validation/vendor-artwork.json)

The 33.09 × 40.51 mm active-area design value corresponds to the manufacturer's 2.06-inch panel geometry; it provides about **33.7% more active area** than the former 28.70 × 34.94 mm panel. The mechanical glass is a larger rounded rectangle. The usable corners, panel rotation and actual glass offsets must be checked with an illuminated sample. [Manufacturer dimension image](https://docs.waveshare.com/assets/images/ESP32-C6-Touch-AMOLED-2.06-details-size-cbde9f8e81d6ec6f2da1e56499a05b15.webp)

| Item | Revision B design value | Physical acceptance step |
|---|---|---|
| Bare module | PCB envelope 37.2 × 45.25 mm, bottom Z 10.3; assumed total assembly height 8.5 mm | Measure board, flex fold, rear parts and antenna keepout. Adjust `MOD_*`, `PCB_BOTTOM`, rear keepout and saddles before full printing. |
| Glass | Assumed 40.0 × 48.8 × 1.2 mm, R10 corners; top Z 13.95 | Measure actual outline and offsets. The 0.55 mm face recess protects it on a flat surface. |
| Bezel | Rebate 40.6 × 49.4 mm; visible opening 37.8 × 46.4 mm | Test illuminated corners and continuous touch travel in the display coupon. Preserve the factory touch cover; no extra full cover is required. |
| USB-C and service holes | Right opening 12.5 × 6.3 mm, center Y 41, Z 9; two Ø2.1 service holes at Y 30.8/51.2 | Positions are assumptions. Check against the bare board and largest intended plug. Confirm BOOT/PWR function with an insulating probe. |
| Display supports | Two removable saddles at Y 20/62, top Z 10.2; 0.10 mm nominal pad allowance below PCB | Only support inspected bare perimeter lands. Rework pads to clear components, antenna and flex. Never preload the panel. |
| Carrier | Existing 42 × 42 × 1.6 mm PCB; center (0, −14), bottom Z 5.9 | Mount holes at X ±17, Y 2/−30. Trim solder tails to ≤1.5 mm, route wires flat, and omit all headers. |
| Front keys | Face 13.1 × 10.1 in 13.8 × 10.8 opening; 0.05 mm initial actuator gap | Print one cap and the key coupon. Check switch height and print expansion. Model checks 0, 0.15 and 0.35 mm movement. |
| Right clutch | Face 10.8 × 5.4 mm; outer X 24.8 versus side X 25; nominal actuator gap 0.05 mm | Press moves in −X. Check the wired 6 × 6 × 4.3 switch, solder clearance, retention and comfortable thumb reach. |
| Cell | Rotated 500 mAh reference pack 29 × 36 × 4.75 mm; allowed envelope 38 × 31.5 × 6.5 mm, bottom Z 5.80 | Include pouch seams, PCM and lead exit. A 0.7 mm insulating tray lies below; the maximum envelope still has 0.60 mm to the roof. Do not squeeze or use the pouch as a structural support. |
| LRA | Ø10.4 × 4.1 envelope centered (0, −15), bottom Z 1.65; Ø10.6 seat | Reference C10-100 is Ø10 × 3.7 mm. Its envelope ends 0.15 mm below the carrier. Verify solder tails and lead routing. |
| Beeper | Ø9.9 × 5.3 envelope at (0, 11.5), Z 7.6 | Roof-mounted PUI AI-1027-TWT-3V-R faces the unobstructed downward sound path. Keep five vents open. |
| Brass plates | Controls: 30 × 28 × 2 mm with Ø14 motor clearance; tail: 34 × 28 × 3 mm; R1 corners | Deburr all edges. Retain with thin nonconductive pads. Keep the motor clearance and the rigid cell barrier intact. |
| Feet | Four 6 × 16 × 1.15 mm pieces; 0.55 mm pockets, 0.60 mm proud | Use a thin uniform adhesive film. All four must touch a flat plate without rocking. |

![Dimensions](drawings/dimensions.png)

![Actual longitudinal cutaway](drawings/section.png)

## Printing and fasteners

White PLA is the baseline for shells and saddles; warm-white translucent PLA can make the keycaps readable under their light guides. Start with a 0.4 mm nozzle, 0.16–0.20 mm layers, four perimeters and five top/bottom layers. Adjust material and shrinkage using the coupons. Fine key symbols benefit from a smaller nozzle or finer layers. The exported upper shell is face down; inspect slicer support around USB tunnels, guide bosses and key apertures. Print the lower shell base down; inspect the shallow underside pockets and screw seats.

The captive caps export stem down and need removable support beneath their flanges. The clutch exports on its broad face. Clear PLA light guides export tip down; use a brim and removable support beneath the branches. Clean the pickup and face tips, and lightly frost the surfaces facing the caps. The four feet and three removable nose plugs use approximately 95A TPU. The optional transparent edge mark is 1.1 × 3.3 × 0.25 mm and sits outside the active area, below the protective face rim. Test touch and adhesive compatibility before fitting it.

Use **5 × M2×8 case screws, 4 × M2×4 carrier screws and 4 × M2×3 saddle screws**. These lengths are under-head measurements. Case heads must fit Ø4.3 mm seats and be no taller than 1.6 mm. The three ordinary seats are at Z 1.15; two nose seats are at Z 1.75. Screw tips therefore reach Z 9.15/9.75, below the upper blind-pilot end Z 11.29. The lowest head remains above the −0.60 mm TPU support plane. These are plastic pilot joints; the coupon offers 1.6, 1.7 and 1.8 mm pilots. Test the actual material/screw and tighten only until seated.

## Mass and feel

The two modeled plates add **35.90 g of brass** at an assumed 8.5 g/cm³. Either can be removed and replaced by the supplied matching print spacer. A preliminary assembled range is **90–115 g**, based on modeled plastic volume, an assumed print fill fraction and 25–40 g for electronics, cell, screws and wiring. This is a planning range, not a weighed prototype. Start without ballast, assess reach and balance, then add the plates. Increasing mass must not reduce cell clearance or introduce metal into the antenna region.

## Lighting and continuous touch

Carrier LEDs are at (−9, 3) and (9, 3). Each light guide begins at Z 9.0, approximately 0.405 mm above its LED. Its face tip ends at Z 14.0. A branch runs below both caps in that column and remains 0.35 mm clear at the modeled full 0.35 mm press. The firmware can control the two channels. Printed optical efficiency and cap pigmentation still need a dark-room test; geometry alone does not establish uniform illumination.

The display retains its continuous capacitive surface for circles, swipes and tap zones. An optional small edge marker provides a tactile reference. Large raised overlays or engraved replacement covers require separate optical/touch testing; the baseline uses the factory touch stack.

## Assembly sequence

1. Print the display, key, foot and pilot coupons. Measure the actual bare module after careful removal of its supplied case. Record glass, rear-stack, USB, service-button and antenna positions. Light the screen and test its perimeter in the coupon before printing full shells.
2. Dry-fit both shells and all five screws with the cell absent. Check seam closure, captive key travel, guide movement, screw heads and flat feet. The top rim must protect both glass and icons against a flat surface.
3. Fit the module and perimeter pads to the upper shell. Fasten the two saddles with M2×3. Place their crossbars away from the screen center. Keep the FPC and glass unstressed. Recheck USB access and service holes.
4. Insert the two light guides from inside. Bond only stationary locator surfaces, away from cap travel and optical pickup. Install Back/Power at Y −6 and Voice/Play-Pause at Y −22. Fit the right plunger, then retain its wired switch in the guides with nonconductive tape, clear of the moving actuator. Check all switches with a continuity meter.
5. Install the controls plate and LRA into the lower shell; the plate's motor clearance must stay clear. Fit the tail plate beneath the rigid cell tray. Add nonconductive retention pads. Mount the beeper to its upper-shell seat facing the free sound path. Keep wires away from posts, optics and moving caps.
6. Attach the populated carrier with M2×4 and wire the updated host harness. Trim and insulate protrusions. Verify the pack adapter polarity independently at both ends. Set and verify the charger limits, then fit the protected cell with a removable battery-rated strip. Lead exit is toward +Y; its slack must not cross the shell seam.
7. Close by hand without using screws to compress parts. Tighten gradually, then check every resting/released switch, touch edges, USB fit, radio with a hand around the case, finder sound, haptic effects and charging temperature. Compare with and without ballast. Record actual mass and current before claiming runtime.

![Assembly layers](drawings/exploded.png)

The optional [rigid compass pod](compass-pod.md) is a removable calibration fixture. It makes the overall length 175.8 mm and is excluded from the compact product renders. Magnetic correction is optional; heading accuracy must be demonstrated in the assembled environment.

## Verification boundary

The scripts check single valid solids, STEP reimport, closed consistently wound STL meshes, carrier datums, all static solid intersections above 0.001 mm³, key/clutch travel and light-guide clearance. Flexible leads, solder menisci, adhesive compression, manufacturing tolerances, switch force, RF, acoustic performance and charging temperature remain physical tests. **No sample has been printed, assembled, charged or measured for this revision.**
