# Making and tidying the schematic

Read at the schematic stage of a new board (step 2 of `new-board.md`) or when redrawing an existing schematic. `P=<project folder>`; `KPY` is the same as at the top of `new-board.md`.

## 1. intent.json → `sch apply` (for net verification)
Format of `kce --json info schema netlist-intent`:
```json
{"version":1,
 "components":[{"ref":"U1","lib_id":"RF_Module:ESP32-C3-WROOM-02","footprint":"RF_Module:ESP32-C3-WROOM-02","value":"ESP32-C3-WROOM-02","fields":{"MPN":"ESP32-C3-WROOM-02-N4","LCSC":"C2934560"},"at":[101.6,76.2]},
               {"ref":"R1","lib_id":"Device:R","footprint":"Resistor_SMD:R_0603_1608Metric","value":"10k","at":[127.0,76.2]}],
 "nets":[{"name":"+3V3","pins":["U1:1","R1:1"]},{"name":"EN","pins":["U1:2","R1:2"]}],
 "no_connect":["U1:18"]}
```
- For every mounted part put `MPN` (manufacturer part number, 2nd column of the `parts.py jlc` result, copied whole: `CSD18543Q3A(ES)` is another maker's copy with 7x the gate charge of the TI part, so either take its own datasheet or the other order number) and `LCSC` in `fields`. Same for resistors and capacitors. The `review.py` ship verdict counts parts with an empty MPN as FAIL.
- Net names have no leading `/` (`JACK`, not `/JACK`): `sch apply` turns it into `/{slash}JACK` on the schematic and the PCB. `schplace.py` and `schstyle.py` stop on such names.
- Pins are `REF:number` (name also works). Include every GND pin of the same net and the exposed pad (EP). Check pin numbers in the symbol: find the lib_id with `parts.py lib`, then `kce --json lib sym show <lib_id>`.
- Fill `at`/`angle` with `python scripts/schplace.py $P/intent.json` first: it groups parts into blocks (power input → regulators → other ICs → MCU → connectors), puts each 2-pin part next to the pin it serves (a decoupling or bulk cap stands upright either outward from its power pin or beside the IC along that edge within two grid steps of the IC body, in one row, whichever keeps the block smaller or lets the flow order fit), keeps that flow order when wrapping blocks onto A4 (stacking short blocks in a column) before breaking the order or falling back to A3, A2, then A1, and prints the paper to use in sch-style. A multi-unit symbol (dual op-amp, logic gates) is placed as one unit only (`unit`, default 1): kce intent cannot place the other units, so `sch apply` stops on their pins; schplace lists them under remaining work. Use a single-unit symbol or wire those pins by hand after apply. Do not recompute every coordinate by hand; after the first `schstyle.py` render, move only the few parts that look wrong with `place` in sch-style.
- Give every part `at` (schematic coordinates in mm, multiples of 2.54). If omitted, auto-placement stacks symbols on top of each other, labels of different nets touch and short them; if not a multiple of 2.54, ERC `endpoint_off_grid` floods. Group by block and space blocks 25mm or more apart.
- Add power flags only with the `--power-flags` option. Also writing `power_flags` in intent adds them twice, giving ERC `pin_to_pin` errors.
- `kce --json -p $P sch apply $P/intent.json --power-flags` → until `match` in the result is true, read `missing_nets`, `extra_nets`, `unconnected_pins`, fix intent and apply again.
- If you change a net's pins and apply again, old labels and power flags remain (`--prune` does not remove labels either). Reset to an empty schematic, then apply: copy an empty `.kicad_sch` made with `kce project new` in a temp folder over it.
- List every unused pin (for a module, all spare GPIOs) in intent `no_connect`. `schstyle.py` redraws from intent, so no-connect flags added later with `kce -p $P sch no-connect --all-unconnected --ref U1` are lost on the next redraw. If some are missing, `schstyle.py` prints them as "no_connect 에 빠진 핀". ERC: `kce --json -p $P check erc` 0 errors (each violation comes with a `fix` command).
- The apply above is for net verification. Redraw the schematic shown to people in section 2 (with apply alone every net is a label and parts are scattered).

## 2. Schematic tidying = sch-style.json + `schstyle.py` (intent.json is the net authority, style only sets appearance)
`python scripts/schstyle.py $P $P/intent.json $P/sch-style.json` → redraws from an empty schematic and runs `sch verify` (full intent); exit code 1 unless match and ERC 0. If anything overlaps it prints the `겹침:` list and stops before drawing, with the schematic unchanged: fix all listed places in one edit and run again (about 10 s instead of 75 s on a 150-part board). Add `--force` only for overlaps you decided to leave. If verify mismatches, it redraws once with kce's per-step net-merge check on, so a `kce run 실패` message names the step that merged nets. Format: first-line comment of the script; example: `scripts/sch-style.example.json` (ESP32-C3 temperature/humidity board).
Write each symbol's coordinates once, as `at` (plus `angle`) in intent.json. `place` in the style is optional: it overrides `at` only for the refs it lists, so use it for the few parts you move while tidying, not as a second full coordinate list.

**Schematic rules** (user-confirmed, 2026-12-05):
- Split an area per block (power input / regulator / MCU / sensor / connector·UI) and add a block title (size 2.0) with `texts`. Signals left→right, higher voltage on top, GND at the bottom.
- Passives next to their pin: decoupling vertical next to the IC power pin, pull-up next to the signal pin, divider next to FB. Same kind: same direction, same row.
- GND and power rails are `power` nets with power symbols (GND below, rail above). Do not join with labels. `schstyle.py` joins adjacent same-net power pins on the same side of a part (pitch up to 5.08 mm, no other pin between) into one symbol by itself; write `power_wires` only for other pairs (then auto joining is off), or set `"auto_power_wires": false`.
- 2~4-pin nets inside one block (SW, FB, CC, EN RC, LED resistor-LED) use solid `wires`. Nets between blocks use labels (apply adds them).
- Keep R, C, L vertical (0°·180°). Laid at 90° the reference and value text overlaps the symbol (seen on L1). If other parts were rotated, check field overlap in the PDF.
- `schstyle.py` lengthens a power stub (or flips the symbol on a side pin) when the symbol would cover a part body, reference/value text, label or another power symbol, moves each `pwr_flags` PWR_FLAG (with its text and wire) to the other side, a wider gap, a flipped flag, or above/below the symbol when it would cover the same things, the sheet border, or another wire or pin (failing that, next to the nearest other power symbol of the same net), and prints what it could not avoid as `겹침:` lines, together with every visible Reference/Value that overlaps another part's text or body, a block title, or a pin line of its own part with three or more pins (`겹침: 글자 ...`, e.g. two mounting holes whose `MountingHole` values run into each other, or an IC value printed across its top power pins), and every power symbol or its wire that crosses a block title. Move the title in `texts` or the part rather than lengthening the stub. For those and other overlaps, move coordinates, set `stubs`, or set the reference/value position with `fields`. Title block via `title` (title, date, revision).
- When done, zoom into each block in the PDF render and check for overlaps by eye.
- Using power symbols renames nets such as `/GND` → `GND`. If a routed PCB already exists, `unrouted` grows in `pcb update --dry-run`, so first rename names like `"/GND"`, `"/+3V3"` in the PCB file to the new names, then sync.
- Korean text in the schematic needs `(font (face "Malgun Gothic"))` to appear in the PDF.

Schematic pitfalls (symbol mirror, field angle, `set-field Footprint`) are in `pitfalls.md`.
