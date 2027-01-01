# Making and tidying the schematic

Read at the schematic stage of a new board (step 2 of `new-board.md`) or when redrawing an existing schematic. `P=<project folder>`; `KPY` is the same as at the top of `new-board.md`.

## 1. intent.json (nets)
Format of `kce --json info schema netlist-intent`:
```json
{"version":1,
 "components":[{"ref":"U1","lib_id":"RF_Module:ESP32-C3-WROOM-02","footprint":"RF_Module:ESP32-C3-WROOM-02","value":"ESP32-C3-WROOM-02","fields":{"MPN":"ESP32-C3-WROOM-02-N4","LCSC":"C2934560"}},
               {"ref":"R1","lib_id":"Device:R","footprint":"Resistor_SMD:R_0603_1608Metric","value":"10k"}],
 "nets":[{"name":"+3V3","pins":["U1:1","R1:1"]},{"name":"EN","pins":["U1:2","R1:2"]}],
 "no_connect":["U1:18"]}
```
- For every mounted part put `MPN` (manufacturer part number, 2nd column of the `parts.py jlc` result, copied whole: `CSD18543Q3A(ES)` is another maker's copy with 7x the gate charge of the TI part, so either take its own datasheet or the other order number) and `LCSC` in `fields`. Same for resistors and capacitors. The `review.py` ship verdict counts parts with an empty MPN as FAIL.
- Net names have no leading `/` (`JACK`, not `/JACK`): `sch apply` turns it into `/{slash}JACK` on the schematic and the PCB. `schplace.py` and `schstyle.py` stop on such names.
- Pins are `REF:number` (name also works). Include every GND pin of the same net and the exposed pad (EP). Check pin numbers in the symbol: find the lib_id with `parts.py lib`, then `kce --json lib sym show <lib_id>`.
- Do not write coordinates by hand: `python scripts/schplace.py $P/intent.json` (section 2) fills `at`, `angle` and `sheet`.
- On a board of more than about 90 parts, give each IC and connector a `sheet` first (`"sheet":"RF"`; letters, digits, `_`, `-`), one per function and at most about 80 parts each: power, MCU, each signal chain, connectors. Parts without one follow the IC they hang on. With none at all, `schplace.py` proposes a split from the nets; rename the sheets it wrote if the names say nothing, then run it again.
- A multi-unit symbol (dual op-amp, logic gates) is placed as one unit only (`unit`, default 1): kce intent cannot place the other units, so `sch apply` stops on their pins; schplace lists them under remaining work. Use a single-unit symbol.
- List every unused pin (for a module, all spare GPIOs) in intent `no_connect`. `schstyle.py` redraws from intent, so no-connect flags added later with `kce -p $P sch no-connect --all-unconnected --ref U1` are lost on the next redraw. If some are missing, `schstyle.py` prints them as "no_connect 에 빠진 핀". ERC: `kce --json -p $P check erc` 0 errors (each violation comes with a `fix` command).
- No `sch apply` is needed for a new schematic: `schstyle.py` draws from intent.json and compares the result with it. When a net changes, edit intent.json and run `schstyle.py` again; `sch apply` leaves old labels behind.

## 2. Drawing = `schplace.py` → `schstyle.py` → look at every sheet
intent.json is the net authority; sch-style.json only sets appearance.
1. Write `$P/sch-style.json` with `power` (net → power symbol, every rail and GND), `pwr_flags`, `title`, and `titles` (`{"U10":"RF SWITCH / FILTER BANK"}`: what the block does, for the block that holds that part). Keys: first-line comment of `schstyle.py`.
2. `python scripts/schplace.py $P/intent.json` → writes `at`, `angle`, `sheet` into the intent and `paper`, `mirror`, `blocks` into the style.
3. `python scripts/schstyle.py $P $P/intent.json $P/sch-style.json` → draws every sheet, runs `sch verify`, ERC and the reading check. If anything overlaps it prints the `겹침:` list and leaves the schematic unchanged: fix all listed places in one edit and run again. `--force` only for overlaps you decided to leave. Exit code 1 unless match, ERC 0 and the reading limits hold. On a mismatch read the printed `missing_nets`, `extra_nets`, `unconnected_pins` and fix the intent.
4. **Render all sheets and open every picture** (`python scripts/render.py $P/<name>.kicad_sch $P/sch.png` writes `sch-1.png`, `sch-2.png`...). Look for text on text, wires that wander or cross for no reason, a part far from the pin it serves, a chain that breaks into labels. Good numbers do not replace this step. To zoom in, give the sheet file and `--box`.
5. Fix by hand only what looks wrong: `place` (part), `fields` (reference/value text), `stubs` (power stub length), `texts` (extra notes such as a cut-off frequency), or another `sheet`/`titles`, then run step 3 again. Delete old `place`, `texts`, `fields`, `stubs`, `wires` before you run `schplace.py` on a board drawn earlier: they are coordinates of the old layout.

**Schematic rules** (user-confirmed, 2026-12-31). `schplace.py` and `schstyle.py` follow them; keep to them when you move parts by hand.
- Signals left to right, supply up, GND down. A series part (R, C, L, ferrite, small filter, balun) lies horizontal in the line of its pin; a part to GND or to a rail hangs vertical from the node.
- Join near pins of the same net with wires. A label is for a net that goes to another block or sheet, or when a wire would have to wander. A chain stays in one block from the IC pin to its last part.
- Differential pairs run as two parallel rows, like a ladder: series parts lie in each row, a part between P and N stands between the rows. Pairs are found by name (`_P`/`_N`, last letter P/N, `+`/`-`) and by connection, so name both nets that way. The divider stands beside FB, feedback parts above or below the amplifier, the crystal with its two capacitors beside its pins.
- Decoupling capacitors of one rail stand in one row with one power symbol and one GND.
- Each block has a title that says what it does, and a frame when the sheet has three or more blocks.
- One sheet holds one function, up to 100 parts, on A4 or A3. Never go to a larger paper: split instead. The top sheet is a block diagram of the sheets.
- No vertical net labels. Neighbouring texts keep a gap, block frames stay inside the paper border.

Known limits: MOSFET half-bridge blocks (three-phase drivers) come out crowded, with labels between gate resistors, FETs and shunts. Move them with `place`, one phase per row. An IC or connector supply pin that points down, or has no room above it, gets its symbol pointing down.

`python scripts/schread.py $P` measures this. Limits that fail: 95 % of same-net pins within 50.8 mm joined by wire, 85 % of signal 2-pin parts on a wire, 150 parts per sheet, A3. Warnings: 100 parts per sheet, 5 % vertical labels, 50 % of decoupling in rows. A schematic without `blocks` in its style (drawn by the older layout) keeps its look and only gets the report.

**Net names.** A net that crosses sheets keeps its name (`/LOC`), power-symbol nets have no slash (`GND`), and a net that ends inside a sheet gets the sheet name (`/RF/B1_1`). Use these names in net classes, `.kicad_dru`, `widths` and `--net`. If the PCB is already routed when you split or redraw, close it in KiCad and run `python scripts/pcbnets.py $P`: it pairs old and new names by pad, renames them in the board, net classes, rules and `current.json`, and leaves tracks, vias and zones as they are (`--dry-run` to look first). It stops if a net really changed. Then `drc.py`, and DRC with schematic parity must show 0 parity errors.
- Korean text in the schematic needs `(font (face "Malgun Gothic"))` to appear in the PDF.

Schematic pitfalls (symbol mirror, field angle, `set-field Footprint`) are in `pitfalls.md`.
