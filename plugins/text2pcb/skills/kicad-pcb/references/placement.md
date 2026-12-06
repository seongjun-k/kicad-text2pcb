# Placement rules

Read at the placement stage (step 4 of a new board, moving parts on an existing board). Do not break them because routing would be easier; if tangled, change the pin assignment.
Numeric thresholds are in `scripts/design-defaults.json`, overridden per top-level key by `design-rules.json` in the board folder. The numbers below are one representative value of the defaults. `layout.py check` attaches a reason sentence to every violation.

- Order: fixed points (outline, mounting holes, connectors, antenna) → divide blocks (power input / regulator / MCU / sensor / output) into rectangles and sketch them in design-spec → center part per block → surrounding parts. Signal flows one way, from input to output.
- Plugged or pressed parts (connectors, pin headers, buttons, switches, battery terminals) go on the board edge. Connector opening flush with the edge (courtyard extending outside the board is normal); keep clear the front where the cable plug enters. Headers parallel to the edge.
- Buttons grouped on one side in a row, leaving room to press and for labels. LEDs where visible (edge, or next to the connector they describe).
- Sensors on the edge far from heat sources (regulator, MCU). Antenna at an edge corner, switching regulator and crystal on the opposite side.
- Decoupling capacitor within 2mm of its power pin, same side, smaller values closest to the pin. A capacitor placed beside the regulator does not decouple the load.
- Lay out small parts in the order of their pins (two pull-ups placed in reverse pin order make the lines cross).
- Crystal within 5mm of the MCU pins, no signals underneath.
- No parts within 3.5mm of a mounting hole center (M3 washer). Non-edge parts stay 3mm inside the edge.
- Parts on one side (top) (JLC low-cost assembly is single-sided). Same kind: same rotation, same row; polarized parts same orientation. Coordinates on a 0.25mm grid.
- If part area exceeds 50% of the board, 2-layer routing channels run short. Enlarge the board (`layout.py check` computes it).
- USB-C and switching regulator placement: `packs/diffpair-usb.md`, `packs/power.md`.
