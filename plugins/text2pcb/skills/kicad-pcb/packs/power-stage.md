# Rule pack: motor driver / high-current power stage

When to read: before part selection on any board with external MOSFETs, a motor output, or a path above about 5 A. Read `packs/power.md` too.
Sources: TI SLVA959B (motor driver layout: gate traces, vias, capacitors, shunt, loop), IPC-2221 outer-layer formula. The gate driver's own datasheet layout section wins over this file.

## 1. Before choosing parts
- Turn the requested current into three numbers and write them in design-spec: peak (A), how long, and continuous RMS. "50 A peak" of a sine phase current is 35 A RMS while it lasts. If the user gave only a peak, assume a continuous value, mark it `[AI: ...]`, and say it in the report.
- MOSFET: V_DS at least 1.5x the full battery voltage (6S = 25.2 V, so 40 V or more). Loss per FET at the continuous current: conduction I_RMS² x R_DS(on) at 100 °C (about 1.5x the 25 °C value) plus switching loss; check the junction temperature with the board's thermal resistance, not with the "I_D at case 25 °C" headline.
- Shunt: value so that peak current x R stays inside the amplifier's input range, power at least 2x of I_RMS² x R, 2512 or larger or a 4-terminal part. 50 A through 1 mΩ is 50 mV and 2.5 W; 0.5 mΩ halves both.
- Gate driver: supply range above the full battery voltage plus ringing, gate current from Q_gd / wanted rise time. Input TVS above the full battery voltage and below the absolute maximum of driver and FETs (regeneration raises the bus).
- Bus capacitors: electrolytic or polymer bulk for ripple current, plus ceramics (each below 10 µF, rated at least 2x) at every half bridge. A three-phase inverter puts up to 0.65 x the phase current (RMS) of ripple into them (worst case, modulation near 0.6): 13 A for 20 A RMS. Add up the ripple ratings of the bulk parts at the PWM frequency (datasheet factor, often about 0.7 between 10 and 100 kHz) and write both sums in design-spec; the ceramics take only a small share at 20 kHz. If the bulk cannot reach it, state a lower continuous current. A showcase board for 20 A RMS had four parts rated 2.1 A, each carrying about 3 A.
- Stackup: 4 layers with 2 oz outer copper from about 20 A RMS. 2 oz raises the fab minimums (JLC multilayer: 0.15/0.15 mm track and gap, 0.254 mm ring on plated holes), so give component holes that ring and avoid 0.4 mm-pitch parts if possible.
- **0.45/0.2 mm vias in every net class, gate, phase and battery nets included, with the via rules of new-board.md step 1.** The thin branches to a 0.5 mm-pitch gate driver carry little current and get the class via; the vias of the main current path are placed by hand with their own `"d":0.6,"drill":0.3` in plan.json. On the same placement and one routegen run, 0.6 mm vias left 9 connections open in DRC, 0.45 mm left 5. JLC lists via limits (0.15 mm hole, 0.25 mm diameter) apart from the ring row, with no copper-weight condition, but does not say whether that row covers vias: write it in the report as a point to confirm with the fab. Enlarging every via to 0.8 mm for the ring cost a showcase board its routing: on the same placement 7 connections were left instead of 4, and no GND via fitted beside a signal via.
- CAN, RS-485 and encoder lines leave the board beside the battery wires: compare the transceiver's absolute maximum bus voltage with the full battery voltage, and the TVS on that bus with the same number. A 24 V CAN TVS (breakdown 26 V) does nothing for a transceiver rated 16 V.
- Connectors and wire pads carry the same current, on the negative side too (solid zone connection for the GND pad, not thermal spokes): give the rating from their datasheet, or use bare solder pads with a via field.

## 2. Copper for the current
Outer-layer width in mm (IPC-2221, one layer, still air). Parallel layers add up; inner 0.5 oz layers count for little.

| RMS current | 1 oz, +10 °C | 1 oz, +20 °C | 2 oz, +10 °C | 2 oz, +20 °C |
|---|---|---|---|---|
| 5 A | 2.8 | 1.8 | 1.4 | 0.9 |
| 10 A | 7.2 | 4.7 | 3.6 | 2.4 |
| 20 A | 18.7 | 12.3 | 9.4 | 6.1 |
| 30 A | 32.7 | 21.5 | 16.4 | 10.7 |

- Use the RMS current for width and the peak only for voltage drop and short bursts. Where the width does not fit, pour the same net on F.Cu and B.Cu, shorten the path, or accept a higher rise and report it.
- Vias: about 0.8 A per 0.3 mm via (TI table, +10 °C), 0.5 A per 0.2 mm via. 30 A through a layer change is a field of about 40 vias, so keep the main current on one layer and spread vias right where the current enters and leaves the pad.
- Draw these paths as zones, never as routed tracks: `kce -p $P pcb zone add --net VMOT --layer F.Cu --points '...' --clearance 0.25 --priority 2 --pad-connection solid`. Power pads and thermal vias connect solid, no thermal relief.

## 3. Placement
- Current flows in one direction: battery input → bulk capacitors → three identical half bridges side by side → shunts → motor pads on the opposite edge. Place one half bridge with its zones and vias, then copy it to the other two with `replicate.py` (`--src` = its FETs, capacitor, shunt and motor pad, `--anchor` = its high-side FET) so the phases match. Several complete motor channels on one board: "Identical channels" in `references/placement.md`.
- One half bridge: high-side FET, low-side FET and its ceramic capacitor closed into the smallest loop (VMOT → high → low → shunt → GND → capacitor). The capacitor sits at the FETs, on the same layer, with no via between it and the FETs.
- Switch node: short and wide, no larger than the current needs, no signals under or beside it.
- Gate driver at the middle of the three bridges, turned so that its gate and sense pins face them; `layout.py check` fails when one IC drives six MOSFETs from off-center. A showcase run put it beside the MCU, 10 mm past the last bridge: the phase bundles crossed, and nine connections were still open after 90 minutes of rerouting. Place it before the MCU and run the check before drawing any zone. Its charge pump, bootstrap and regulator capacitors before anything else, directly at the pins.
- Before routing, compare the order of the driver's input pins with the MCU timer pins facing them. If they run in opposite directions, assign the phases to the timer channels in reverse (phase A on CH3, C on CH1) or turn the MCU, and write the mapping in design-spec. A showcase run found this after 100 minutes of routing.
- MCU, encoder, CAN and crystal on the far side of the driver, away from switch nodes. Temperature sensor (NTC) next to the hottest FET.
- `place.py` does not know current paths: use it for the outline, connectors and logic part, then set the power stage with a place.json.

## 4. Routing order
1. Power zones (VMOT, phases, GND) and the vias of the main current path first. Then **one** `routegen.py` run for everything, thin branches of the power nets included (phase and shunt sense, driver supply, bus-voltage divider): `--nets '.+' --widths w.json` with `{"\\+BATT|/PH_[ABC]|/LS_[ABC]|\\+3V3|GND":0.25}` in w.json (your net names; without `--nets`, nets that have a zone are left out). Do not route the branches in a run of their own beforehand: their vias then sit in front of the driver pins and wall off the gate and charge-pump pins. Same placement, unconnected items in DRC: branches first 15, signals first and branches after 8, all in one run 5.
2. routegen treats outer-layer zones as pours that give way, so a signal could cut the current path. Lay a rule area over the core of each power zone (`kce -p $P pcb zone keepout --allow-fills --layer F.Cu --points '...'`: tracks and vias forbidden, the pour still fills) before running it, and leave it in place.
3. Gate traces short, 0.5 mm (20 mil) or wider where there is room; the net class gets 0.25 to 0.3 mm, because a wider one cannot leave a 0.5 mm-pitch pin and routegen then fails on every gate net. Run each high-side gate next to its switch-node sense trace, each low-side gate next to its source return.
4. Shunt sense: two parallel traces from the inner edges of the shunt pads straight to the amplifier, nothing else on them, no via to the GND plane on the way. Filter parts at the amplifier. If both ends share a net name with power copper, use a net tie (`NetTie:NetTie-2_SMD_Pad0.5mm`) so that the sense line cannot merge into the pour.
5. Moving a capacitor or resistor of the driver to free a path: `route.py` prints the placement violations of the board on every call. Fix them before drawing on, since the spot is taken once the traces are in (a showcase run moved the 100 nF of VM to 4.7 mm this way and failed the release verdict on that alone).
6. **Measure the paths** twice, once right after step 2 (widening a pour is free while no signal is routed) and again after the last zone fill: `"$KPY" scripts/current.py $P.kicad_pcb --path "PH_A:Q1,Q2:J3:35" --path "+BATT:J1:Q1:24" ...`, one `--path net:from:to:A(RMS)` for every phase (both FETs → motor pad), battery → each high-side FET, low-side FET → shunt, shunt → battery return. For a sine peak I the phase carries 0.71 x I RMS and each FET, its battery feed and its return at most about 0.48 x I. Add `--oz 2,0.5,0.5,2` when the order uses 2 oz. It prints the resistance, where the current crowds, the worst via, and fails when all paths together heat the copper above `--rise` (20 °C).
   - The arguments of the last run are kept in `current.json`. gate.py runs the same paths again on every call and fails when a power MOSFET is in none of them, so the last run must hold the full list, not one path under test.
   - DRC and zonestitch.py accept any connection: in a showcase run one signal trace separated a high-side FET's drain copper from its via field, a single via was left to carry 24 A, and every check passed.
   - Compare the three phases with each other: the same path should have a similar resistance in all three. A phase several times higher has a cut pour; open the printed spot with `render.py --box` and move the trace that cuts it. Then run it again.
- Ground: one unbroken inner GND plane. Separate power and logic by placement, not by a cut; shunt returns meet the plane at one area.
- Exposed pads: 0.2 mm holes in 0.5 mm vias under the pad, solid to the GND plane and the back pour. Do the same under each MOSFET drain pad whose net also has copper on another layer (at least 9 per FET), together with the vias of step 1: once sense and gate traces run below the pad they no longer fit (one showcase board ended with none, another with 6 of 9 under one FET).

## 5. Report
Give a table from `current.py`: path, RMS and peak current, resistance, loss, worst via, calculated rise. State what was assumed for continuous current and cooling, and that thermal and switching behaviour were not measured on hardware.
