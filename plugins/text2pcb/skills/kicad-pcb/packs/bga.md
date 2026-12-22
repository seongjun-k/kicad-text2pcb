# Rule pack: BGA

When to read: before part selection and the netlist on any board with a BGA (FPGA, SoC, DDR).
Sources: Microchip SmartFusion2/IGLOO2 board guide, sections 2.2.1 and 2.6.1 (capacitors), Microchip land pattern table 7-1, showcase board ECP5 caBGA381 (0.8 mm pitch, 6 layers). The device's own hardware checklist wins over this file.

- Layers: start at 6 for a few hundred balls at 0.8 mm pitch (`packs/4layer.md`; the showcase board used 6). Pads are non-solder-mask-defined; for 0.8 mm pitch about 0.4 mm pad and 0.5 mm mask opening, for 1.0 mm 0.5 and 0.6.
- Escape at 0.8 mm pitch: vias 0.4/0.2 mm in the middle of four balls, tracks and gaps 0.1 mm inside the ball field only (a `.kicad_dru` area rule or the board minimum, and say in the report that this is a finer, dearer fab class). The outer two rows leave on F.Cu without a via.
- Choose FPGA pins by position, not by number: give each bus the balls on the side that faces its chip and in the same order as the chip's pins, before the schematic. The showcase board swapped six balls in the middle of routing and had to redraw the SDRAM bus.
- **Decoupling capacitors sit on the back, under the ball field**, not in a ring around it: 0402 or smaller, between the ball vias, each pad on or right beside the power via and the GND via of its own balls, no GND via shared by two capacitors. Bulk capacitors (10 µF and up) go to the edge of the package. Set `bottom_smd: true` in `design-rules.json`, and keep `decap_max_mm` at its default.
  - The ring looks easier and is wrong: the showcase board put them there, 6 to 10 mm from the balls, and widened `decap_max_mm` to 10 to pass. Its back side had room within 3 mm of the right ball for 65 capacitors of the 1.1 V rail, 18 of 3.3 V and 11 of 2.5 V even with every signal routed.
- Order: 1) a via for every power and GND ball, 2) the capacitors on those vias, `layout.py check` at 0, 3) differential pairs and clocks, 4) routegen for the rest. Capacitors placed after the signals find their vias walled in.
- Check stock before choosing (`parts.py`): the FPGA of the showcase board had 3 pieces left at JLC. Capacitors on the back mean two-sided assembly; say so in the report.
