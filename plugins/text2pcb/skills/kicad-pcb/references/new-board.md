# New-board procedure (file-based, KiCad closed)

Read when building a new board from scratch. The `new-board` skill sends you here after fixing requirements. This file is authoritative for step order and criteria.
`P=<project folder>`, `KPY`=KiCad's bundled Python (the `python` line of `python kpaths.py` output; with a default Windows install `C:\Program Files\KiCad\10.0\bin\python.exe`). On Linux·Mac use `python3` if there is no `python` command. Each step is one or two commands. Do not hand-write schematic S-expressions or pcbnew scripts.
Files to read per step: step 2 `schematic.md`, step 4 `placement.md`, step 7 `silk.md`. If the design has an area covered by the pack table in SKILL.md, the `packs/` file. When stuck, `pitfalls.md`.

1. **Project**: `kce --json project new $P`. If not 2 layers, `packs/4layer.md`.
   JLC fab rules (minimums with no extra cost, plus margin): `kce -p $P project rules set min_clearance=0.15 min_track_width=0.15 min_via_diameter=0.45 min_through_hole_diameter=0.2 min_via_annular_width=0.125 min_copper_edge_clearance=0.3 min_hole_to_hole=0.25 min_hole_clearance=0.2 min_text_height=1.0 min_text_thickness=0.15 min_silk_clearance=0.15`. Design values: signal 0.2mm, via 0.6/0.3mm.
   The global hole values above fit vias. Component (pad) holes need more (JLC capabilities, 2026-12-06: pad hole-to-hole 0.45, PTH to track 0.28). Add these two custom rules once (`project rules custom-show` first; adding again duplicates them):
   `kce -p $P project rules custom-add "JLC pad hole to hole" -c "hole_to_hole min 0.45mm" --condition "A.Type == 'Pad' || B.Type == 'Pad'"`
   `kce -p $P project rules custom-add "JLC PTH hole to copper" -c "hole_clearance min 0.28mm" --condition "A.Pad_Type == 'Through-hole' || B.Pad_Type == 'Through-hole'"`
   Board edge 0.3 fits routed edges (JLC ≥0.2). If the user orders a V-cut panel, use `min_copper_edge_clearance=0.4`.
2. **Schematic**: `schematic.md` (intent.json → `schplace.py` coordinate draft → `sch apply` → tidy with `schstyle.py`). Until ERC errors are 0 and apply `match` is true.
3. **PCB sync**: `kce --json -p $P pcb update --stable-uuids` (label nets get a `/` like `/SDA`; power-symbol nets don't, like `GND`. In Git Bash, prefix an argument starting with `/` with `MSYS_NO_PATHCONV=1`).
   Right after, `kce --json -p $P pcb models --missing`. Some library footprints point to a STEP that the KiCad library install does not have (USB-C HRO TYPE-C-31-M-12 on KiCad 10.0.x, Windows and Ubuntu), and `gate.py` fails on it at the end. Swap the footprint now, or copy the same-name STEP from KiCad's `share/kicad/demos/**` into `$P/3d/` and assign it with `kce -p $P pcb model set`.
4. **Placement**: run `python scripts/place.py $P --size W,H --holes N` before writing any coordinate yourself (N = total mounting holes, counting H* already in the schematic; add `--edge REF=side` for parts whose edge the requirements fix). Required even when you already have a floorplan in mind: express that floorplan as `--edge` options and the fix-up place.json below. A hand-written script or place.json that sets every part's coordinates instead of running place.py breaks this procedure. It applies a rule-based draft and prints "남은 일". Do not recompute every coordinate by hand; change only what the draft got wrong ("남은 일" items, block grouping you disagree with) with a small place.json in one go (`kce --json -p $P run place.json`, one transaction):
   ```json
   {"version":1,"steps":[{"args":["pcb","outline","rect","--at","100,100","--size","40,30"]},
     {"args":["pcb","move","U1","--at","120,108","--rotation","90"]},
     {"args":["pcb","hole","--at","103.5,103.5","--drill","3.2"]}]}
   ```
   Check: `kce --json -p $P pcb score` (overlap·HPWL); absolute pad coordinates·nets: `kce --json -p $P pcb footprint U1`.
   Placement rules are in `placement.md` (do not break them because routing would be easier; if tangled, change the pin assignment).
   After placement, `"$KPY" layout.py check <board>` with 0 "배치" violations → eyeball one 2D render → routing.
5. **Routing**: first `"$KPY" scripts/routegen.py $P/<name>.kicad_pcb --out $P/plan.json`. It writes 45° paths for every unrouted connection except zone nets and diff pairs, starting from an existing track of the same net when that is closer than the pad, drops through vias (`vias` in plan.json, board via size) when one layer is blocked (`--no-vias` turns that off), keeps off inner layers that carry a copper zone (planes; `--layer` overrides), and lists the ones it could not make. Do not rewrite its paths by hand; route the diff pair (`packs/diffpair-usb.md`) and the listed leftovers yourself and add them to the same plan.json. Widths: `--widths widths.json` (`{"VBAT":0.5,"/SDA|/SCL":0.2}`, same rules as plan `widths`, or a plan.json holding that key) sets per-net widths and is copied into the plan; nets not listed get the netclass width. Then plan.json (format in the first-line comment of `scripts/route.py`; net names as on the board, `/SDA`) → `"$KPY" route.py plan.json --check --board $P/<name>.kicad_pcb` (checks angles·spacing only) → rerun without `--check` to insert. Nets joined only by a zone show as `존 채움 뒤 확인`. Unconnected check: `kce --json -p $P pcb connectivity`. Differential pairs: `packs/diffpair-usb.md`.
6. **Zones**: `kce -p $P pcb zone add --net /GND --layer B.Cu` (whole outline), `kce -p $P pcb zone fill`. Antenna keepout: `packs/rf-module.md`.
7. **Silk**: the silk step of `silk.md` (`layout.py silk`).
8. **Verify**: `python gate.py $P`. Exit code 0 with no FAIL·SKIPPED·NO_COVERAGE → one render. Then write the final report in the language of the user's original request (Korean request → Korean report), not in the language of these files.
   - To inspect a failed item: `"$KPY" layout.py check <board>`, `kce --json -p $P check drc`, `pcb connectivity` (unconnected pad pairs: `pcb ratsnest`), `pcb score` (overlap·outside outline), `pcb models --missing`.
   - Among DRC warnings, remove `silk_edge_clearance` (silk touching the board edge) by moving the part inward.
   - For parts missing a 3D model, fetch with `easyeda2kicad` from `tools.md` and insert.
