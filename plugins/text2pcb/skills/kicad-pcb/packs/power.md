# Rule pack: power

When to read: placement, zone and verification stages of boards with 58 V-class high-voltage nets, switching regulators or high-current paths.

- **High-voltage clearance**: 0.6 mm between 58 V-class nets and other nets (IPC-2221B B2).
  - Apply it in `.kicad_dru` by **net name**, not by net class. KiCad overwrites `.kicad_pro`, so the net class disappears.
  - After adding a rule, verify on a copy without the exception rules that the violation is actually caught.
- Switching regulator placement: minimize the loop area of input capacitor → switch → diode/FET → output capacitor. Inductor right at the SW pin, FB divider next to the FB pin and far from SW.
- Power zones: 45° corners; shave the polygon so it does not overlap Kelvin lines.
- Verification: if a power-path copper check script exists, run it (e.g. the project's `copper_check.py`). If net names or terminal numbers change, fix the script too.
- Width and via-count criteria per current: section 4 of `new-board/checklist.md`.
