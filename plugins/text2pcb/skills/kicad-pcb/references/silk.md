# Silk rules and silk step

Read when adding or tidying silk text/logos (including step 7 of a new board). Numeric thresholds are in `scripts/design-defaults.json` (overridden by `design-rules.json` in the board folder); the numbers below are one representative value.

## 1. Rules (user-confirmed)
- Silk uses English/ASCII only. The default stroke font has no Korean. Do not use the symbols `−` `×` either; use ASCII `-` `x`.
  - Unify text to 0° (reference designators) and 90° (vertical phrases, read from the right).
  - On connectors write "role + reference number" (e.g. `BAT IN J1`, `LEG1 J4`). Avoid abbreviations easily confused with symbols (L1 etc.).
  - Everything a person wires, presses or watches says what it is: a name beside each pin of terminal blocks, pin headers and JST connectors (from 1.9 mm pitch; polarity on every power input), a role on each LED and button (`PWR D3`, `RESET SW1`). Once the board has silk text, `layout.py check` fails on missing ones; either side counts for pins. If there is really no room, list the part in `"silk_unnamed_ok"` of `design-rules.json` and say so in the report.
  - Put the board name and revision on the top silk near an edge, e.g. `RP2040 MINI v1.0` (review.py warns when no revision is marked).
  - Do not place text where it is hidden under a body. Check with a 3D render.
  - Text height 1.0mm and line width 0.15mm or more, 0.15mm or more from pads (JLCPCB capability table). No 180°·270° text. Do not cover pin 1 or polarity marks.
  - Put school/affiliation/name text only when the user requests it, and confirm the spelling with the user.
  - Importing a logo: PNG → rectangle runs → kipy `BoardPolygon`, one per piece (putting several polygons into one shape keeps only the first piece on save).

## 2. Silk step
Header pin names first: `"$KPY" layout.py pins <board> J2 J3` puts each pin's net name (`/GP0` as `GP0`, `+3V3` as `3V3`) next to the pin, toward the board centre for a single row and outward for each row of a dual row, outside the header body when on the header's side. `--back` puts them on the back silk when the front is full, `--name J3.20=EN` replaces a long or unnamed net. Re-running replaces its own labels. Pins with no room are listed (`못 놓은 핀:`); shorten those with `--name`, move to `--back`, or report them. This replaces computing label coordinates by hand (showcase runs spent about 9 calls on it).

`"$KPY" layout.py silk <board> --role SW1=RESET --role J2=UART ...` (for plugged/pressed parts `--role` shows "role REF"; do not add role text separately). If a hidden list is printed (`자리 없어 숨김:` line), clear the space around those parts or leave as is and report. Hidden reference text stays hidden on re-run, so to restore it: `kce pcb set-field REF Reference REF --visible`. The `자리 없어 숨김:` line lists only what this run hid; the last line (`참조 문자가 안 보이는 부품 전체`) lists every part whose reference is hidden now, earlier runs included. Put that list in the report (a showcase run reported 1 hidden part while 3 were hidden).
- Reference text given with `--keep REF,REF` is not moved or hidden and is only used as an obstacle for other text. `silk` exits 1 if silk violations remain after tidying.
- `kce` commands for adding and deleting silk text/shapes by hand are in `tools.md`. After tidying, check that silk violations in `layout.py check` are 0.
