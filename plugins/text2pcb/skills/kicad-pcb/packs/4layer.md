# Rule pack: 4-layer / stackup

When to read: when the layer count in design-spec is not 2 (layer-count criteria: section 2 of the `new-board` skill).

- Add layers and verify the stackup: `kce -p $P pcb set-layers 4` → verify the stackup with `kce --json -p $P pcb stackup` (write thickness and εr in design-spec). `set-layers` only increases the layer count and leaves the stackup as 2-layer (seen on kce 0.2.0). So right after, write the stackup in with `python scripts/stackup.py $P/<name>.kicad_pcb --prepreg <mm> --core <mm> --er <εr>` (with the board closed, 4-layer only). Take the values from the stackup table of the manufacturer you will order from and write the source in design-spec. `--prepreg` is h of `impedance.py`. Without a stackup, `gate.py` cannot measure diff-pair impedance.
- Give `--layer` for every layer on keepouts (including inner layers In1.Cu, In2.Cu). Command example in `packs/rf-module.md`.
- Diff-pair/high-speed impedance: compute width and spacing from the stackup (`packs/diffpair-usb.md`).
