---
name: kicad-pcb
description: Procedures, rules and tools for KiCad 10 PCB and schematic design. Load first for any request that touches KiCad files: placement, routing, zones, silkscreen, 3D models, DRC, schematic cleanup, finding parts and datasheets. Covers kce + kipy (kp.py) + kicad-cli usage, the 45° routing check script, the parts DB (parts.py) and the verification checklist.
---

# kicad-pcb — KiCad design standard

Rules and tools live here so the user does not have to explain them every time. This skill is the reference for rules and tools; this file is the core that is always read. Read the per-step files in the section 3 table only at that step (paths are relative to this SKILL.md folder).
Talk to the user (progress updates, questions, the final report) in the language of their request for the whole session; these files being English does not change it.
Do KiCad restart and IPC recovery yourself with the `kicad-restart` skill. Do not ask the user to operate windows.
Shared by Claude Code and Codex. If a tool name differs, use the tool that does the same job (reading PDF pages → `parts.py text`, web pages → the web fetch tool or `curl`).

## 0. Start check (once)
1. Check the IPC connection only when working on an open board: `python -c "from kipy import KiCad; print(KiCad().get_board().name)"`
   - If it fails, run kicad-restart.
   - For file work, check that `kce --json info doctor` reports `"ok": true`. kce command details are in the `kicad-cli-extended` skill.
2. If `.kicad_dru` exists, read it.

## 1. Design rules (user-confirmed — do not break)
- **Reference layout first.** Around an IC, look for the datasheet layout figure, then the evaluation board (Gerber, BOM, layer PDF), in that order, and follow that placement. If none is found, say "no reference" and use the standard (IPC-2221B etc.).
- **No right-angle traces, 45° bends only.** T branches are 45° too. The only exception is a vertex buried at a pad center.
- **Full revision = clean-sheet redesign.** Do not patch with partial moves or compression. A good-looking artwork is also a requirement.
- **Silkscreen is English/ASCII only** (no Korean, no `−` `×`). Other silkscreen rules are in `references/silk.md`.
- **Common to all checks**: script exit codes are 0 pass / 1 violation / 2 could not run. 2 means the check did not run, so do not record it as a pass. Fix as the reason sentences in the violation list say, then rerun.
- Reference values for placement and silkscreen are in `scripts/design-defaults.json`, overridden by `design-rules.json` in the board folder.

## 2. Tool split
Scripts are in `scripts/` (in Claude Code, `${CLAUDE_PLUGIN_ROOT}/skills/kicad-pcb/scripts/`). Options and formats are in `references/tools.md`.
kce edits files directly. If the same board is open in KiCad, do not use kce edit commands.
| Job | Tool |
|---|---|
| New board from scratch | Close KiCad and follow `references/new-board.md` with kce. Do not write a new generator script |
| Part placement | `kce pcb batch moves.json`, a single one with `kce pcb move` |
| Schematic → PCB sync | `kce pcb update --no-replace --no-place` (`--dry-run` first) |
| Zones, board outline | `kce pcb zone add/keepout/fill`, `kce pcb outline rect/polygon` |
| Silkscreen text, shapes | `kce pcb text`, `kce pcb graphic`, delete with `drawings` → `delete-item` |
| Footprint attributes, 3D models | `kce pcb set-attr`, `kce pcb model set`, check with `kce pcb models --missing` |
| Schematic fields, values, footprints | `kce sch set-field/set-value/set-footprint` |
| Draft placement (outline, holes, edge parts, decoupling) | `python scripts/place.py $P --size W,H` |
| Draft 45° paths for unrouted connections (closed board) | `scripts/routegen.py board --out plan.json` (`$KPY`) |
| Many tracks/vias | `scripts/route.py plan.json` (45° check) |
| Copper check of every converter output and high-current path: voltage drop, crowding, via current, heating (closed board, zones filled) | `scripts/current.py board --path NET:FROM:TO:A` (`$KPY`), `packs/power.md`, motor drivers `packs/power-stage.md` section 4 |
| Join zone-net islands left after a pour fill (closed board) | `scripts/zonestitch.py board --out stitch.json` (`$KPY`) |
| Copy one finished channel (placement, tracks, vias, zones) to its identical siblings (closed board) | `scripts/replicate.py board --src ... --anchor U11 --to U21` (`$KPY`) |
| Open-board edits (delete vias/zones, reference text, flip) | `scripts/kp.py` |
| BOM, Gerber, `sch verify`, `pcb score` | kce (`kicad-cli-extended` skill) |
| **Release verdict** | `python scripts/gate.py $P` → `$P/gate.json` |
| DRC only | `scripts/drc.py board` |
| Placement/silk check, auto reference-text placement | `scripts/layout.py check/silk` (`$KPY`) |
| Electrical/manufacturing review | `scripts/review.py <board folder>` |
| Pad coordinates | board open in KiCad: `scripts/pads.py REF...` (plain `python`, IPC); board file (new-board flow): `"$KPY" scripts/area.py board REF...` (one line per pad) or `kce --json -p $P pcb footprint REF` (never estimate) |
| Copper in a box (closed board) | `"$KPY" scripts/area.py board x0,y0,x1,y1` |
| Viewing | `scripts/render.py board out.png [--box x0,y0,x1,y1]` (plain `python`, not `$KPY`: it needs pypdfium2; `--box` zooms into an area), schematic the same way with the `.kicad_sch` |
| Schematic layout (fills intent `at`/`angle`/`sheet`) | `scripts/schplace.py intent.json` |
| Schematic drawing, reading check | `scripts/schstyle.py $P intent.json sch-style.json`, `scripts/schread.py $P` |
| Net names of a routed PCB after splitting the schematic | `scripts/pcbnets.py $P` |
| Parts, datasheets, stock, cards | `scripts/parts.py` |
| Install check, KiCad paths | `scripts/doctor.py`, `scripts/kpaths.py` (`setup` skill) |
| JLCPCB order folder | `scripts/order.py $P` |
| Excel BOM, quote | `parts.py bomdata` → `scripts/bom_xlsx.py` |
| Pin map for firmware | `scripts/pins.py $P` |
| Every part with pins, nets and order code for the design review | `scripts/pinlist.py $P` |
| 3D/footprint missing from the library | `easyeda2kicad` |

## 3. Read this file at this step
| Step / situation | File |
|---|---|
| New board procedure (project → verification order) | `references/new-board.md` |
| Making/cleaning up the schematic | `references/schematic.md` |
| Part placement | `references/placement.md` |
| Silkscreen text, logo, reference-text cleanup | `references/silk.md` |
| Independent review against datasheets: after the schematic, and before the release verdict | `references/design-review.md` |
| Part selection, datasheets, part cards | `references/parts-db.md` |
| Modifying an existing board, routing plan | `references/workflow.md` |
| Tool options, command formats | `references/tools.md` |
| Before using kce writes, when stuck | `references/pitfalls.md` |

If the design touches one of the areas below, read only that pack (a pack adds rules to the step files above).
| If it applies | Pack |
|---|---|
| RF module with built-in antenna | `packs/rf-module.md` |
| RF receiver or transmitter circuit, fast ADC (about 10 MSPS up), other low-level analog next to digital (read before choosing layers and outline) | `packs/rf-shield.md` |
| Differential pairs: USB, USB3, PCIe, HDMI (read before choosing layers) | `packs/diffpair-usb.md` |
| 58 V-class high voltage, switching regulator, high current | `packs/power.md` |
| Motor driver, external MOSFETs, any path above about 5 A (read before choosing parts) | `packs/power-stage.md` |
| Ethernet PHY or RJ45 (read before the netlist) | `packs/ethernet.md` |
| 4 or more layers | `packs/4layer.md` |
| BGA part (read before the netlist) | `packs/bga.md` |
