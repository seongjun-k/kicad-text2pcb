# Pitfalls (encountered)

Read before using kce write commands and when stuck.

## kce
- kce `pcb update` fails with a `SetUuid` error if there is even one footprint replacement (file unchanged, kce 0.2.0, KiCad 10.0.1). Always use `--no-replace`. `pcb update-footprints` (including `--force`) gives the same error, so do not use it.
  - To change a footprint type: `sch set-footprint REF Lib:FP` → `pcb delete-footprint REF` → `pcb update --no-replace --no-place` → `pcb move REF --at x,y` (new parts land at 0,0).
  - New parts added with `--no-replace` get `(attr)` and a 3D model. If missing, find with `pcb models --missing` and recover with `model set`/`set-attr`.
  - Auto-placement of a new part may land on the ground plane and cause DRC violations. Add with `--no-place` and place by hand.
- kce `pcb batch` action names (`move_fp` etc.) are not in `--help` (follow the example in `tools.md`). Tracks do not follow moved parts, so recheck DRC and `pcb connectivity`.
- When a part is moved onto old tracks, the next kce write (`pcb zone fill`, `pcb update`) silently gives those tracks and vias the net of the pad they now touch, so a leftover GND track becomes a +5V track: DRC shows no short, and a `rip` by the old net name misses it. Delete the tracks at the old and the new place **before** moving the part, or list what is there afterwards with `area.py`.
- After changing the outline with kce `pcb outline`, zones are not refilled. Call `pcb zone fill`.
- kce silk deletion needs a uuid. It cannot delete by text content.
- kce `sch set-field REF Footprint name` does no library check. Use `sch set-footprint` for footprints. On first save the whole schematic file is re-sorted, so the diff is large.
- Most kce write commands save without DRC (only `place`, `legalize` and `update` exit with code 3 without saving if a new DRC error appears). After writing, recheck with `check drc`.
- If the folder has two or more `.kicad_pro`, kce requires `-p`.
- kce `project rules custom-add -c` shorthand keeps only `min`/`max`/`opt` values: `-c "min_resolved_spokes 1"` writes `(constraint min_resolved_spokes)` with the number dropped. For a constraint that takes a bare number, pass the full form `-c "(constraint min_resolved_spokes 1)"` (kce 0.2.0, checked on a demo copy).
- Autorouting: kce `pcb autoroute` completed the connections on the demo board but not at exact 45° (24 of 31 segments). The default is hand routing + route.py. kce `pcb route` and `pcb diffpair route` report success without avoiding obstacles, so DRC right after is mandatory.
- In Git Bash, a net name starting with `/` (`/VPACK`) passed as an argument is converted to a path. Prefix with `MSYS_NO_PATHCONV=1`.

## kipy·pcbnew
- Custom pads such as TOLL cannot be added over IPC. After adding with GUI F8, check that the sync dry-run is a noop (F8 once attached a stale net).
- Adding a 3D model with kipy sets opacity to 0. Set it to 1.
- kipy units: lengths are integer nm (`Zone.clearance`), text angle (`TextAttributes.angle`) is a float in degrees.
- Changing only the footprint `layer` with kipy gives a broken state, not a flip. Open board: `kp.py flip`; closed file: `kce pcb flip`.
- In a pcbnew script, calling `b.Remove()` on an item obtained from `GetDrawings()` frees that Python object, and later `Pads()` etc. return `SwigPyObject` and break. Do not delete; reuse, or keep deleted items in a list until the process ends. For newly created items, set `thisown = 0` after `b.Add()`.

## DRC·naming
- KiCad DRC does not flag a via of the same net placed inside a pad. Keep vias out of SMD pads; nothing reports it.
- Through-hole GND pads under GND zones on both layers give DRC `starved_thermal` when traces leave room for only 1 of the 2 thermal spokes a zone needs (both ATmega328P showcase runs, 6 to 29 hits). Move the trace off the pad, or add a GND via within about 2 mm (try spots with `route.py --check` first). If that is not possible, allow 1 spoke for GND with `kce -p $P project rules custom-add gnd-1-spoke -c "(constraint min_resolved_spokes 1)" --condition "A.NetName == 'GND'"` and say so in the report.
- KiCad's diff-pair router needs names ending in P/N or +/- with a matching mate. `gate.py`, `boardcheck.py` and `routegen.py` also need D, TX, RX, CLK or `_` right before that last letter (`USB_DP`/`USB_DN` or `USB_DM`, `D+`/`D-`, `ETH_TXP`/`ETH_TXN`, `CLK_P`/`CLK_N`), so supply and analog pairs such as `BAT+`/`BAT-`, `VIN+`/`VIN-`, `IN+`/`IN-` are not treated as diff pairs. Name pair nets this way in intent.json, or length/impedance checks skip them.
- `render.py` 2D pictures (KiCad PDF export) draw text that contains spaces longer than the Gerber does: `STM32G0 USB v1.0` at 1.0mm came out 0.45mm longer, while one-word text matched the Gerber (KiCad 10.0.1, measured 2026-12-13). Two texts that touch in the picture were 0.22mm apart in the Gerber. Judge silk gaps with `layout.py check` and DRC, which measure the same text geometry as the Gerber; use the picture for layout only.

## Schematic
- A schematic symbol mirror is not resolved by rotation. If needed, remove the `(mirror ...)` line from the file directly (`kce sch mirror REF none` was not tested on a mirrored symbol).
- Schematic field angles are displayed combined with the symbol rotation. Check the result in PDF.

## Parts·manufacturing
- EasyEDA/LCSC component lookups (easyeda2kicad and similar) start refusing after about 25 requests in a row. Look up only the parts you need, reuse part cards, and do not retry in a loop.
- Do not trust pad numbers and courtyard (it only wraps the body) of footprints from easyeda2kicad. Compare with datasheet pin numbers, and if possible use the KiCad default footprint (take only the 3D model).
- The `.wrl` and `.step` that easyeda2kicad writes for one part do not share an origin (PJ-102AH jack: body x -6.7..6.7 mm in the step, -2.4..6.9 mm in the wrl), and the offset in its footprint is for the `.wrl`. If you point a footprint at the `.step`, or put the model on a KiCad stock footprint, check it with `render.py --3d` against the pads before moving on: a showcase run had to measure the STEP files and realign two connectors this way.
- If an IC is rotated 90°/180° in the JLC assembly preview, JLC's footprint reference differs. Write `cpl-rotation.json` in the project folder (`{"U1": 270, "J7": 180}`, reference or footprint glob to angle offset); `order.py` applies it to the CPL only (same file for `kce fab package --rotation-fix`).

## Shell·Python
- Script outputs (`gate.json`, `place.json`, kce `--json`) are UTF-8 with Korean text. On Korean Windows Python's default encoding is cp949, so `open()` without `encoding="utf-8"` fails with `UnicodeDecodeError`. Pass the encoding or run `python -X utf8`.
