# Rule pack: 4-layer / stackup

When to read: when the layer count in design-spec is not 2 (layer-count criteria: section 2 of the `new-board` skill).

- Add layers and verify the stackup: `kce -p $P pcb set-layers 4` → verify the stackup with `kce --json -p $P pcb stackup` (write thickness and εr in design-spec). `set-layers` only increases the layer count and leaves the stackup as 2-layer (seen on kce 0.2.0). So right after, write the stackup in with `python scripts/stackup.py $P/<name>.kicad_pcb --prepreg <mm> --core <mm> --er <εr>` (with the board closed, 4-layer only). Take the values from the stackup table of the manufacturer you will order from and write the source in design-spec. `--prepreg` is h of `impedance.py`. Without a stackup, `gate.py` cannot measure diff-pair impedance.
- Inner layers: decide before routing and keep it. Default In1.Cu = GND plane, In2.Cu = main supply plane (`+3V3`), signals on F.Cu and B.Cu. routegen keeps off plane layers and fans zone-net pads down to them through vias. When it leaves connections around a fine-pitch QFN, route those by hand (`area.py` to see the spot, a plan `rip` to move a blocking track) instead of turning In2 into a signal layer: in test runs, switching In2 between plane and signal layer mid-routing meant redoing the whole routing up to three times and the run took 15 to more than 30 minutes longer than the runs that kept both planes.
- No signal track on the GND plane layer, not even a short one: it cuts the return path of every line above it, and `gate.py` fails it ("GND 내층 신호선").
- Give `--layer` for every layer on keepouts (including inner layers In1.Cu, In2.Cu). Command example in `packs/rf-module.md`.
- Diff-pair/high-speed impedance: compute width and spacing from the stackup (`packs/diffpair-usb.md`).
