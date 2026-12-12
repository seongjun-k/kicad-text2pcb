# Placement rules

Read at the placement stage (step 4 of a new board, moving parts on an existing board). Do not break them because routing would be easier; if tangled, change the pin assignment.
On a new board, the first placement always comes from `scripts/place.py` (`new-board.md` step 4); use these rules to check and fix its draft, not to place every part by hand.
Numeric thresholds are in `scripts/design-defaults.json`, overridden per top-level key by `design-rules.json` in the board folder. The numbers below are one representative value of the defaults. `layout.py check` attaches a reason sentence to every violation.
What `layout.py check` measures (key names in `design-defaults.json`; no need to read the script):
- Decoupling: a 2-pad `C*` of at most `decap_c_max_f` (1.1µF, so a 10µF bulk is not checked) with one pad on a power net (`power_net` regex) and the other on GND. Distance = from that power pad's center to the nearest edge of the closest `U*` pad on the same net, limit `decap_max_mm`.
- Regulator: a `U*` with at most 6 pads, a GND pad and pads on two or more power nets (input and output). For each of those nets, the nearest 2-pad `C*` of any value on that net and GND must have its pad within `reg_cap_max_mm` (10mm) of the regulator pin. A far input or output capacitor lets an LDO oscillate.
- Edge parts (`edge_parts` regex: J, SW, BT, CN, USB): courtyard to the nearest board edge at most `edge_gap_mm`. All `SW*` on the same edge.
- Mounting holes: hole center to every other part's courtyard at least `hole_keep_mm`. Rotation a multiple of 90°. Body+pad area / board area at most `fill_max`.

- Order: fixed points (outline, mounting holes, connectors, antenna) → divide blocks (power input / regulator / MCU / sensor / output) into rectangles and sketch them in design-spec → center part per block → surrounding parts. Signal flows one way, from input to output.
- Standard form factors (Arduino Uno/Mega/Nano/Micro/Pro Mini, Raspberry Pi HAT/uHAT, BeagleBone cape, Nucleo-64, TI BoosterPack, EuroCard and others): read the outline, mounting holes and header footprints with their coordinates from the KiCad template board `template/<name>/<name>.kicad_pcb` (next to the `demos` folder that `python scripts/kpaths.py` prints) instead of working them out. The Arduino_Uno template has no ICSP header.
- Plugged or pressed parts (connectors, pin headers, buttons, switches, battery terminals) go on the board edge. Connector opening flush with the edge (courtyard extending outside the board is normal); keep clear the front where the cable plug enters. Headers parallel to the edge.
- Buttons grouped on one side in a row, leaving room to press and for labels. LEDs where visible (edge, or next to the connector they describe).
- Sensors on the edge far from heat sources (regulator, MCU). Antenna at an edge corner, switching regulator and crystal on the opposite side.
- Decoupling capacitor within 3mm of its power pin (closer is better; a 0.4mm-pitch QFN with a dozen supply pins cannot fit them all within 2mm), same side, smaller values closest to the pin. A capacitor placed beside the regulator does not decouple the load.
- Lay out small parts in the order of their pins (two pull-ups placed in reverse pin order make the lines cross).
- Crystal within 5mm of the MCU pins, no signals underneath.
- No parts within 3.5mm of a mounting hole center (M3 washer). Non-edge parts stay 3mm inside the edge.
- Parts on one side (top) (JLC low-cost assembly is single-sided). `layout.py check` flags every bottom SMD part; when top space runs out, enlarge the board first. Only when the design truly needs two-sided assembly, set `bottom_smd: true` in `design-rules.json` and report why. Same kind: same rotation, same row; polarized parts same orientation. Coordinates on a 0.25mm grid.
- If part area exceeds 50% of the board, 2-layer routing channels run short. Enlarge the board (`layout.py check` computes it).
- When parts or traces do not fit, enlarge the board or add layers. Never drop a part the circuit needs to make room: a decoupling capacitor per power pin, protection diodes, pull-ups, a header the design called for. If the user fixed the size and it cannot fit, keep the parts, use the smallest size that fits, and state the conflict in the report.
- USB-C and switching regulator placement: `packs/diffpair-usb.md`, `packs/power.md`.
