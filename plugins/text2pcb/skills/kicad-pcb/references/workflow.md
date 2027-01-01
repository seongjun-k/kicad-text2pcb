# Workflow (reference → floorplan → placement → routing → zones → verification)

Read when modifying an existing board or planning the reference and routing of a new board. The command order for building a new board from scratch is in `new-board.md`.
1. **Collect references**: part card (`parts.py find`) → if none, fetch the datasheet with `parts.py card` and read the layout pages (`parts-db.md`). Find evaluation board files by web search on the manufacturer site. For the web use the web fetch tool (WebFetch in Claude Code) or `curl`, and the Orca built-in browser if blocked.
2. **Floorplan**: put the power path on one line, IC in the reference orientation, connectors at the edge. Show an ASCII sketch and proceed immediately.
3. **Placement** (`placement.md`; `place.py` for a first draft when most parts still need places) → confirm real coordinates with `pads.py` → confirm in 2D with `render.py`.
4. **Routing plan** as plan.json.
   - Order: diff pairs/high speed → high current → sensitive signals (audio, clock, analog, microphone power) → the rest. Diff pairs in `packs/diffpair-usb.md`.
   - Resolve crossings by topology first. Minimize B.Cu jumpers; long B.Cu lines that split the GND plane are forbidden.
   - If it gets tangled (jumpers/vias grow or detours get long), review placement and pin assignment instead of insisting on the routing. For changeable pins such as MCU GPIO, change them in intent.json, run `schstyle.py` → `pcb update`, then reroute that net with `route.py --replace-nets`.
   - Keep sensitive signals away from switching nodes and high-speed pairs regardless of DRC passing. If judged too close, widen the spacing and reroute.
   - `route.py --check` → insert with `route.py`.
5. **Zones**: GND on B.Cu full coverage. Power zones in `packs/power.md`.
6. **Verification** (all must pass to finish):
   - `gate.py`: exit code 0 (ERC, DRC errors, unconnected, overlap, outside outline, 3D model, placement, routing angle, diff-pair length difference, impedance, pin-pad numbers). Note any "검사 없음 구간" (unchecked zones) in the report.
   - Power-path copper calculation is in `packs/power.md`.
   - Visual render check (silk overlap, occlusion, model alignment) once after all numeric checks pass. Look again only when silk/3D was changed.
7. **Report** only result numbers and remaining problems, briefly.
