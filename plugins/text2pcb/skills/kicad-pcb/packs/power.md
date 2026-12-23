# Rule pack: power

When to read: placement, zone and verification stages of boards with 58 V-class high-voltage nets, switching regulators or high-current paths.

- **High-voltage clearance**: 0.6 mm between 58 V-class nets and other nets (IPC-2221B B2).
  - Apply it in `.kicad_dru` by **net name**, not by net class. KiCad overwrites `.kicad_pro`, so the net class disappears.
  - After adding a rule, verify on a copy without the exception rules that the violation is actually caught.
- Switching regulator placement: minimize the loop area of input capacitor → switch → diode/FET → output capacitor. Inductor right at the SW pin, FB divider next to the FB pin and far from SW.
- Inductor: a datasheet "Isat" is the current at some loss of inductance, often 30%. Compare the peak current (highest input, inductance at its lower tolerance) with the 10 to 20% point, and write the percentage beside the value. A converter IC's inductor must also hold its maximum current limit.
- A hardware shutdown whose threshold is an I2C register (INA226/INA228 ALERT) is off after every power-up and reacts only after a conversion. Say so in design-spec, have the firmware write and read back the threshold before it enables PWM, and use a comparator or the driver's own limit where the fault is faster than that.
- Load switch made of a bare MOSFET: give the gate a slope so that `C_load x V / t_rise` stays below what the rail before it can deliver, and write the calculated dip of that rail in design-spec.
- Power zones: 45° corners; shave the polygon so it does not overlap Kelvin lines.
- **Measure the supply paths** after the last zone fill (`gate.py` requires it for every board with a switching converter; class-D speaker outputs behind an LC filter count too): `"$KPY" scripts/current.py $P.kicad_pcb --path "+5V:L1:U3:0.9" --path "+5V:L1:U4:0.9" --path "+5V:L1:J1:2.5" --path "/VIN_RAW:J2:F1:2" ...`. One path per real load of each converter output with its datasheet maximum current, plus the input from the connector to the converter. Start all paths of one rail at the same part: drops over a shared trace are then added. It fails above 3 % of the rail voltage (`--drop`; read from net names like +5V, +3V3) or 20 °C of heating. A showcase carrier board passed every other check with a 0.6 mm 5 V trunk that lost 0.3 V before the USB ports. Do not type a lower current to pass; widen the copper, add a pour or vias.
- Verification: if a power-path copper check script exists, run it (e.g. the project's `copper_check.py`). If net names or terminal numbers change, fix the script too.
- Width and via-count criteria per current: section 4 of `new-board/checklist.md`.
