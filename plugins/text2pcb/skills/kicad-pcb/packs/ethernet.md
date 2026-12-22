# Rule pack: 10/100 Ethernet (PHY + RJ45)

When to read: before drawing the netlist of a board with an Ethernet PHY or an RJ45.
Sources: TI SNLA387 (PHY layout checklist), TI DP83822 datasheet 7.4.5.4, LAN8720A datasheet 3.1.4.2 and 3.7. The PHY's own datasheet wins over this file.

## 1. Netlist: fix the pair order before layout
- Get the pad coordinates of the RJ45 and the PHY pin order first, then see whether P and N of each pair reach the connector in the same order when the RJ45 opening faces the board edge. If they are crossed, **swap P and N of that pair at the connector in the netlist** instead of sending one line to the other layer. 100BASE-TX does not depend on polarity inside a pair (MLT-3), and 10BASE-T receivers detect and correct it (check that sentence in the PHY datasheet). Write the swap in design-spec, and do not do it for 1000BASE-T or 100BASE-T1 without the datasheet saying so.
- In a showcase run the pairs were crossed with vias instead: 123 to 136 ohm, skew up to 2.9 mm, and the limits in `design-rules.json` were widened to 40 % to pass. Do not widen `diffpair_z_tol`; change the netlist or the placement.
- Strap pins (address, REGOFF, nINTSEL or clock mode) share pins with LEDs and RXD: read the strap table before giving an LED its polarity. RBIAS takes the 1 % value from the datasheet.
- RMII needs one 50 MHz clock seen by both MAC and PHY: decide which side makes it (PHY from a 25 MHz crystal, or an oscillator) from the strap table.
- Prefer an RJ45 with integrated magnetics. Confirm its pinout (center taps, LED polarity) in the maker's own datasheet; the file from the parts site can be a different document.

## 2. Placement
- RJ45 opening flush with the board edge. Check it with `render.py --3d` before routing: turning it afterwards means redoing the PHY area.
- PHY 10 to 40 mm from the RJ45 (our starting value) with its pair pins facing it, nothing between them. Pair length below 50 mm (TI: 2 inches).
- At the PHY: decoupling, the 1.2 V core capacitor, RBIAS and the crystal, all before other parts take the space. Leave about 1.5 mm (our starting value) around a QFN PHY free of capacitor rows on the RMII side so that its pins can escape.
- 49.9 ohm terminations (if the PHY needs them) and the center-tap capacitors next to the PHY or the magnetics as its datasheet shows.

## 3. Routing
- Set the limits once in `design-rules.json`: `{"diffpair_z_ohm": 100, "diffpair_skew_mm": 1.27}` (TI: 100 ohm within 10 %, 50 mil for 10/100). Width and gap from `impedance.py solve-diff 100 ...`.
- Route both pairs first, on one outer layer over the unbroken GND plane, without vias. TI: at least 0.76 mm (30 mil) between the pairs, and same-layer pour 3 to 5 trace widths away.
- RMII (TI, MII section): 50 ohm single-ended, below 150 mm, the data lines of one direction within 1.27 mm of each other. Route REF_CLK first, away from the pairs, with a GND via beside each layer change.
- Discrete magnetics: no copper on any layer under them. Under an RJ45 with integrated magnetics the plane may stay.
- Shield pads: to GND or to a chassis area through the parts the reference design shows; write the choice in design-spec.
- Never put a signal on the GND plane layer (`gate.py` fails it).
