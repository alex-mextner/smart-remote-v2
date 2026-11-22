# Removable ballast plates · revision B

These millimetre DXFs are exported from the same top-face wires as the assembly STEP. Each profile is centered at (0, 0). They are nominal finished profiles; machining compensation and tool kerf belong to the fabricator.

| Profile | Material thickness | Finished dimensions | Feature |
|---|---:|---|---|
| `brass_controls.dxf` | 2.0 mm brass | 30 × 28 mm, R1 corners | Ø14 clearance centered at (0, −1) mm |
| `brass_tail.dxf` | 3.0 mm brass | 34 × 28 mm, R1 corners | No hole |

Deburr all edges, clean chips and retain each plate with thin nonconductive pads. The controls plate clears the motor seat; the tail plate remains below the rigid 0.7 mm cell tray. Neither plate may press the battery or bridge conductors. Leave the pockets empty initially, or fit the matching `ballast_controls_spacer.stl` and `ballast_tail_spacer.stl` from `../stl/` when omitting metal. Nominal combined brass mass is 35.90 g using 8.5 g/cm³; alloy and finished dimensions change the actual mass.
