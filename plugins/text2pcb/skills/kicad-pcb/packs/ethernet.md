# Rule pack: Ethernet (PHY + RJ45), written for 10/100, sections 1 and 2 also for gigabit

When to read: before drawing the netlist of a board with an Ethernet PHY or an RJ45.
Sources: TI SNLA387 (PHY layout checklist), TI DP83822 datasheet 7.4.5.4, LAN8720A datasheet 3.1.4.2 and 3.7. The PHY's own datasheet wins over this file.

## 1. Netlist: fix the pair order before layout
- Get the pad coordinates of the RJ45 and the PHY pin order first, then see whether P and N of each pair reach the connector in the same order when the RJ45 opening faces the board edge. If they are crossed, **swap P and N of that pair at the connector in the netlist** instead of sending one line to the other layer. 100BASE-TX does not depend on polarity inside a pair (MLT-3), and 10BASE-T receivers detect and correct it (check that sentence in the PHY datasheet). Write the swap in design-spec, and do not do it for 1000BASE-T or 100BASE-T1 without the datasheet saying so.
- In a showcase run the pairs were crossed with vias instead: 123 to 136 ohm, skew up to 2.9 mm, and the limits in `design-rules.json` were widened to 40 % to pass. Do not widen `diffpair_z_tol`; change the netlist or the placement.
- Strap pins (address, REGOFF, nINTSEL or clock mode) share pins with LEDs and RXD: read the strap table before giving an LED its polarity. RBIAS takes the 1 % value from the datasheet.
- **A strap pin needs its own resistor** unless the datasheet's pin table names an internal pull on that pin (KSZ9031RNX: none on the PHYAD and LED_MODE pins). An LED with its series resistor does not count as the pull-up: put the resistor the datasheet draws beside it. Strap pins shared with RX_CLK and similar outputs float at reset too, and a wrong PHY address looks like a dead PHY.
- Center taps on the PHY side: see whether the PHY wants them joined or separate, then look at the jack's own schematic. KSZ9031 (gigabit, voltage-mode) requires four separate taps with 0.1 µF each to GND, while many cheap jacks (HR911130A) join the four inside, which no wiring can undo. Choose the jack after the PHY.
- PHY reset: compute when the RC reaches the input-high level and compare it with the minimum in the datasheet (KSZ9031: 10 ms after the supplies are stable; 10 k with 100 nF gives 1 ms).
- RMII needs one 50 MHz clock seen by both MAC and PHY: decide which side makes it (PHY from a 25 MHz crystal, or an oscillator) from the strap table. Not the ESP32 itself (clock out on GPIO16/17) when Wi-Fi or Bluetooth may run together with Ethernet: Espressif erratum CLK-3.22, no fix planned. If you keep that circuit, write "no Wi-Fi/BT while Ethernet is in use" in design-spec and in the report.
- MDIO is open-drain: pull it up to the IO supply with the value from the PHY datasheet (LAN8720A: 1.5 k). Without it the MAC cannot read the PHY, and no rule check sees the missing resistor.
- An external 50 MHz oscillator on ESP32 IO0: IO0 is a boot strap, so keep the oscillator disabled during reset (enable pin with a pull-down, driven by another GPIO), and release the PHY reset after the clock is stable.
- Isolated PoE modules (Ag99xx class) have a minimum load (Ag9900 family: 200 mA at 3.3 V and 5 V, 100 mA at 12 V, 50 mA at 24 V): below it the module makes audible noise and the PSE may cut the port for lack of its maintain-power signature. Compare it with the board's lowest real current, and if a dummy load is needed count its heat next to temperature sensors.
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
- PoE with an isolated module: the 57 V side ends at the module's transformer, so draw a rule area without copper on every layer under the module's primary half and under the barrier. A distance rule between nets does not see this: a vertical module's own bare vias sit about 0.5 mm above the board, and one showcase board had secondary GND right under them although every net-to-net distance was above 2 mm. Pin-compatible Ag9700 asks for 3 mm on each side of the barrier. Keep the 57 V tracks from running under the RJ45 shield on the top layer.
- Never put a signal on the GND plane layer (`gate.py` fails it).
