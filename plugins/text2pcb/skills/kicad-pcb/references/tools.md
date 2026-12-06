# Tool details (options and formats for the SKILL.md tool split table)

Read when using a tool in the table for the first time or when you need its options. Scripts are in the `scripts/` folder next to SKILL.md. `kp.py` and `pads.py` work on the open board (IPC), `route.py` on both, the rest on saved files. If you edited the open board, save it first. The first comment line has usage. Exit codes follow the common convention (0/1/2) in SKILL.md.

## kce (edits files directly. Do not write to an open board)
- Many placements: `kce pcb batch moves.json` — `[{"action":"move_fp","ref":"R1","x":140,"y":108,"rotation":0},{"action":"move_fp","ref":"R2","dx":1,"dy":1}]`. A single one: `kce pcb move REF --at x,y` or `--by dx,dy`, `--rotation`.
- Schematic → PCB sync: check the plan with `kce pcb --dry-run update --no-replace --no-place` → `kce pcb update --no-replace --no-place` (pitfalls in `pitfalls.md`).
- Add a zone: `kce pcb zone add --net GND --layer F.Cu --clearance 0.6 --pad-connection solid` (also fills).
- Board outline: `kce pcb outline rect --at x,y --size w,h [--radius r]` / `outline polygon "x,y;x,y;..."` (replaces the existing outline, `--keep` keeps it) → `kce pcb zone fill`.
- Silkscreen text/shapes: `kce pcb text "TEXT" --at x,y --layer F.Silkscreen --size 1.0 --thickness 0.15`, `kce pcb graphic rect --start x,y --end x,y --layer F.Silkscreen`. Delete: look up the uuid with `kce pcb drawings --layer F.Silkscreen` → `kce pcb delete-item UUID`.
- Footprint attributes, 3D model recovery: `kce pcb set-attr REF through_hole yes`, `kce pcb model set REF <.step path> --rotation 0,0,0`. To check that 3D model files actually exist, use `kce pcb models --missing` (`grep "(model "` only counts references).
- Schematic fields, values, footprints: `kce sch set-field REF NAME VALUE`, `kce sch set-value REF VALUE`, `kce sch set-footprint REF Lib:FP`.
- BOM, Gerber, manufacturing package, circuit verification (`sch verify`), placement score (`pcb score`): `kicad-cli-extended` skill.
- **kce edits files directly.** If the same board/schematic is open in KiCad, do not use kce edit commands (the `kce` rows above) (what happens when editing while open is unverified). Checks and outputs may be used after saving live edits.

## Scripts
- `route.py plan.json`: many tracks/vias. Inserts them at once after the 45° check. For a closed file (`--board`), before inserting it checks clearance against other nets' pads, tracks and vias (on violation the file is not changed), and after inserting prints `미연결 N` per net. Without `width`, the netclass width is used; per-net widths with `"widths": {"net name or regex": width}` in the plan. An open board (IPC) requires `width` and has no clearance check.
- `kp.py`: kipy. Open-board edits kce lacks (delete vias/zones, edit zone outline/clearance, reference text position/hide, add 3D model, flip). Use kipy directly only when kp.py lacks it too. Subcommands are `flip`, `model`, `ref`, `rm-vias`, `rm-zones`, `zone`; usage is in the file's first comment line. It saves after the work.
- `gate.py`: release verdict. Runs ERC, DRC, unconnected, overlap, outside outline, 3D model, placement, routing angle, diff-pair length difference, impedance and pin-pad numbers in one command → one-screen verdict + `$P/gate.json`. Exit code 1 is violation or unverified. For an open board, save before running. "외곽 밖" counts a part only when its body (Fab) + pads leave the outline; a courtyard or keepout past the edge (a USB-C opening flush with the edge) is not a violation.
- `impedance.py`: impedance calculation. `solve-diff <target Ω> <h> <t> <er>` gives diff-pair width/spacing candidates; `diff`, `single`, `cpwg` compute the value from dimensions. `gate.py` judges with the same formulas.
- `stackup.py board --prepreg <mm> --core <mm> --er <εr>`: writes the stackup into a 4-layer board file (`packs/4layer.md`).
- `boardcheck.py board`: parts outside the outline, routing angles, diff-pair path length difference and impedance as JSON (run with `$KPY`). `gate.py` calls it, so use it only to see the numbers directly.
- `drc.py board`: quick DRC only. One summary line + up to 30 problem lines. Exit code 0 is zero errors/unconnected, 1 is some.
- `layout.py check/silk`: placement/silk check, automatic reference-text placement (closed file, run with `$KPY`). `silk` options are in `silk.md`.
- `review.py <board folder>`: pre-order electrical/manufacturing review (missing pull-ups, voltage ratings, edges, Gerber, release verdict). Runs the kicad-happy analyzer and summarizes, including thermal and EMC analysis. Thermal shows "건너뜀" (skipped) when parts have no MPN. If exit code 2 means kicad-happy is missing, install it with `python doctor.py --install` and rerun (do not skip). If the footprint count is misread (the board file and the analyzer read different part counts), do not trust the analysis and note it in the report. Details are in `review/thermal.json`, `review/emc.json`.
- Trying circuit values (divider, filter, feedback resistors): on `<board folder>/review/sch.json` made by `review.py`, run kicad-happy's `python <kicad-happy>/skills/kicad/scripts/what_if.py review/sch.json R5=4.7k --text`. It shows before/after values of the circuit blocks that change; if no block uses that part, it ends with "No subcircuits reference". To solve backwards from a target value, use `--fix voltage_dividers[0] --target 0.5`.
- `pads.py REF...`: pad coordinates. Never estimate coordinates; always extract and use them.
- `render.py board out.png [--layers ...] [--3d] [--no-save]` → Read. If a board with the same name is open in KiCad, save first; if a different board is open, do not touch it. Schematic view: `kicad-cli sch export pdf` → convert to PNG with pypdfium2 (zoom in on parts if needed).
- `schstyle.py $P intent.json sch-style.json`: schematic cleanup drawing (block placement, power symbols, solid lines). Procedure in `schematic.md`.
- `parts.py`: `lib`, `jlc`, `ds`, `price`, `card`, `find`, `pages`, `text`, `bomdata`. Procedure in `parts-db.md`.
- `doctor.py` (paths, required tools, demo DRC), `kpaths.py` (paths only). If not in the default location, environment variables are in the `setup` skill.
- `order.py $P`: puts only the Gerber zip, BOM csv and CPL csv in `order-jlcpcb/`. Exit code 1 is a DRC error or incomplete.
- Human-readable BOM/quote: `scripts/parts.py bomdata <bom.csv> -o parts.json` → `scripts/bom_xlsx.py <bom.csv> --parts parts.json --qty 5 -o <board>_BOM.xlsx` (works without parts.json too).
- `pins.py $P` → `pins.md` (pin map for firmware). With several MCUs, `--ref U1`.
- When a part's 3D/footprint is not in the library: `pip install easyeda2kicad` → `easyeda2kicad --3d --footprint --lcsc_id=C...`. Put it in `${KIPRJMOD}/3d/` and compute the offset by comparing against the EasyEDA pad array.
