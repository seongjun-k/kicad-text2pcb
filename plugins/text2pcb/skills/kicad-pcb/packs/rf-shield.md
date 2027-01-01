# Rule pack: RF and mixed-signal shielding

When to read: before choosing layers and outline on boards with an RF receiver or transmitter circuit, a fast ADC (about 10 MSPS up), or other low-level analog next to digital logic. A finished module with a built-in antenna needs only `packs/rf-module.md`.
Numbers marked (starting value) come from one receiver board, not from a standard: adjust them to the frequency and the cover you use.

- **Floor plan in signal order**: antenna connector, filters, amplifiers, mixer, baseband, ADC, digital, data connector, in one direction without doubling back. Output and input of a gain chain never sit side by side. Local oscillator and clocks beside the mixer and ADC they feed, not beside the antenna.
- Switching converters go to the far end from the RF input, beside the power connector. Feed the RF and ADC supplies through LDOs placed at the border of their own compartment.
- **Compartments**: divide RF, baseband/ADC, clocks, digital and power with strips of bare GND copper on the top layer, about 2.5 mm wide (starting value), and a ring of the same along the board edge.
  - Copper: `kce -p $P pcb zone add --net GND --layer F.Cu --rect x,y,w,h --clearance 0.25 --pad-connection solid --name SHIELD1`. Mask opening over it: `kce -p $P pcb graphic rect --start x0,y0 --end x1,y1 --layer F.Mask --filled --width 0`.
  - Via fence in the strip, about 1.5 mm pitch (starting value; keep it below 1/20 of the wavelength in the board at the highest frequency that matters): `kce -p $P pcb stitch --net GND --rect x,y,w,h --pitch 1.5 --diameter 0.45 --drill 0.2` after the GND pours of the other layers exist.
  - Signals cross a strip on an inner layer, never on the top layer. A line that has to stay on top (RF, differential IF) gets a gap in the strip just wide enough for it.
  - Reserve the strips in the floor plan: no part, reference text, connector body or screw head on them, and enough height below a cover. Join the strip to the pads of grounded mounting holes.
  - **Strips and vias do not stop noise that travels through the air.** They only guide ground current and give a cover something to sit on. For isolation between compartments order a shield can or milled cover that touches the strips, and say so in the report. Without a cover, do not call the board shielded.
- **RF lines**: outer layer only, no via, over an unbroken GND plane on the next layer. Take the width from the real stackup with `impedance.py single` (or `cpwg` when GND copper runs beside the line within about twice the dielectric height). Short, no stubs, 45° bends.
  - GND vias along both sides, 1 to 2 mm apart: `kce -p $P pcb fence --net <RF net> --pitch 1.5` (it skips spots without room; look at the result). `gate.py` does not check single-ended RF lines: go along each one in a render and look for stretches of more than 2 mm without a GND via and for cuts in the plane below.
- **GND of RF parts**: a via right beside every GND pin of switches, filters, amplifiers and mixers (0.1 mm from the pad edge, not inside a small pad). Exposed pads get vias inside, also the small ones of amplifiers (4 in a 1.3 mm pad); `gate.py` "바닥 패드 열 비아" fails an exposed GND pad of 1 mm² or more without any.
- Read the layout section of every RF and amplifier datasheet for pins with their own rule:
  - "connect to the ground plane, **not directly to the paddle**" (synthesizers such as MAX2871): the pin goes to its own via outside the package, no track to the exposed pad.
  - Fast amplifiers (ADA4930 and similar) often ask for the plane to be **removed under the input and feedback pins**. Do it only when the datasheet asks, on the layer directly below: `kce -p $P pcb zone keepout --layer In1.Cu --rect x,y,w,h --allow-tracks --allow-vias`, small enough to leave a return path beside it.
  - One bypass capacitor per supply pin of synthesizer and ADC, reached on the top layer without a via between pin and capacitor.
- Differential IF, baseband and ADC input pairs: same rules as `packs/diffpair-usb.md`, both lines with the same parts in mirror image.
- **Order notes** (put a list beside the order files):
  - ENIG: bare strips and hole pads touch the cover and screws, and HASL is not flat enough.
  - Vias in exposed pads: many 0.3 mm holes can take more solder than the paste holds. Order filled and capped vias, or use 0.2 mm holes and only as many as the datasheet figure shows.
  - The stackup used for the line widths, and impedance control.
