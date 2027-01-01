# kicad-text2pcb

[![lang 한국어](https://img.shields.io/badge/lang-%ED%95%9C%EA%B5%AD%EC%96%B4-blue)](README.md) [![lang English](https://img.shields.io/badge/lang-English-red)](README.en.md)

[![License MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE) ![KiCad 10](https://img.shields.io/badge/KiCad-10-314CB0?logo=kicad&logoColor=white) ![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white) ![Claude Code plugin](https://img.shields.io/badge/Claude_Code-plugin-D97757?logo=claude&logoColor=white) ![tested on Windows](https://img.shields.io/badge/tested_on-Windows-0078D6)

A plugin for AI agents (Claude Code, Codex) that design PCBs with KiCad 10.
From one request such as "make an ESP32-C3 temperature/humidity logger", the agent goes all the way: requirements → part selection → schematic → placement and routing → checks → fab files.

**Language**: Korean and English. The agent asks and reports in the language you write in. Skill docs are in English; script output is in Korean (the agent reads it and summarizes it in your language).

## Why

I had been building software well with AI agents, but circuits and PCBs (EDA) were a different story: a lot to learn, and nearly out of reach without experience. This plugin is my attempt to lower that wall.
The goal is that someone new to EDA, or used to vibe coding, can describe the board they want and let the agent take it the rest of the way. There are already several KiCad tools for agents, but each covers a different part, and stitching them together was left to the user. I wanted to try them out and combine them into one tool that runs from start to finish on a single request. Getting the same result with fewer tokens is part of the work too.

## Status

- **Not verified on real hardware**: no board made with this harness has been fabricated and tested yet. Before ordering, a person should review the schematic and the "to check" items in the final report.
- **Claude Code**: tested end to end on an ESP32 board (ERC/DRC 0, fab files generated). About 20 to 90 minutes and about $5 to $9 of usage per board, depending on its size.
- **Codex**: another user built an ESP32-C3 board once with the standalone Codex CLI on Windows (about 21 minutes, 0 DRC errors). The final release check (`gate.py`) did not pass because of placement violations. The author has no near-term plan to test it. If you try it, a short note in an issue would help a lot.
- **Tested on Windows only**: there is per-OS code for KiCad path lookup and process control on Linux and Mac, but it has not been run yet, and the author has no near-term plan to test it. If something breaks, please open an issue and it will be fixed.

## What it does

```
One-line request
 └ Requirements (design-spec.md; the AI decides unknown items and writes the reason)
 └ Part selection: KiCad library → JLCPCB stock and Basic status → datasheet → part card (DB)
 └ Schematic: intent.json → kce sch apply → redraw block by block → ERC 0
 └ Placement: connectors and buttons on edges, decoupling within 3mm, mounting hole clearance → layout.py check
 └ Routing: draft paths (routegen.py) → hand-route the leftovers → 45° and clearance check, then batch insert (route.py) → GND zone
 └ Silkscreen: automatic reference placement, button and connector labels
 └ Checks: DRC 0, unconnected 0, 3D models, pre-order electrical and fab review (review.py)
 └ Fab files (JLCPCB Gerber, BOM, CPL), Excel BOM and quote, pin map (pins.md) and report (verdict: ready to order / conditional / not yet)
```

## Quick start

### 1. Requirements

Required:
1. KiCad 10 (if not in the default location, set `KICAD10_BIN` to the folder with the executables)
2. Python 3.10+, `pip install pypdfium2 pillow openpyxl` (on Linux and Mac, read `python` in the docs as `python3` if there is no `python` command)
3. git
4. kce: `pip install git+https://github.com/Hybirdss/kicad-cli-extended` → `kce skill install --target claude` (`--target codex` for Codex). The kce skill is installed for your whole user account (`~/.claude/skills`), not per project. Check: `kce --json info doctor`
5. kicad-happy for the pre-order review: `git clone https://github.com/aklofas/kicad-happy ~/kicad-happy` (set `KICAD_HAPPY_DIR` for another location)

You do not have to do 2, 4 and 5 yourself. After installing the plugin, tell the agent "check the setup" ("설치 점검해줘"). It checks the KiCad path, required tools and a demo board DRC, and installs everything missing (`doctor.py --install`). The same check also runs first when you make your first board. In a non-interactive run such as `claude -p` no approval prompt appears, so nothing gets installed. In that case run the check in an interactive session, or run `skills/kicad-pcb/scripts/doctor.py --install` from the plugin folder yourself.

Optional:
- Running inside an [Orca](https://github.com/stablyai/orca) terminal adds DigiKey and Octopart web search. It works without Orca, using the KiCad library search and the public JLC parts list ([jlcparts](https://github.com/yaqwsx/jlcparts)).
- To let the agent edit a board that is open in a KiCad window (not needed for making a new board): this needs KiCad's IPC API server and `kicad-python`. The setup check (`doctor.py --install`) turns on the server and installs the package when KiCad is closed. If KiCad is running, turn it on in `Preferences > Plugins` yourself.

### 2-A. Install in Claude Code

Make a folder (workspace) for board work and install only there.

```bash
mkdir my-boards && cd my-boards && git init
claude plugin marketplace add seongjun-k/kicad-text2pcb --scope project
claude plugin install text2pcb@kicad-text2pcb --scope project
```

The settings go into `.claude/settings.json`, so anyone who gets this folder through git uses the same plugin.

### 2-B. Install in Codex (tested once)

```bash
codex plugin marketplace add seongjun-k/kicad-text2pcb
codex plugin add text2pcb@kicad-text2pcb
```

Codex plugins are installed for the whole user (`~/.codex`).
On Windows, the CLI bundled with the Codex app may fail to start shell commands (`app runtime provisioning service is unavailable`). Run the standalone Codex CLI from a normal PowerShell instead.

### 3. Make a board

Open the agent in the workspace and run:

```
/text2pcb:new-board ESP32-C3 temperature/humidity logger, USB-C power
```

In Codex, ask like `make an ESP32-C3 temperature/humidity logger with the new-board skill`.

- With a short description, it asks once about size, layers, power and part size ("AI decides" is the default for all).
- If you write what you know as below, it starts without asking. The AI decides missing items.

```
/text2pcb:new-board
Purpose: measure room temperature/humidity every minute and send it over Wi-Fi
Main IC: ESP32-C3 module, sensor SHT40
Power: USB-C 5V, no battery
Extras: reset and boot buttons, status LED, UART debug header
Board: 50x40mm or smaller, 2 layers, two M3 holes
Placement: USB-C on the bottom edge, buttons on the left edge, sensor away from the module's heat
Manufacturing: JLCPCB assembly, 0603, Basic parts first
```

- When it starts, it shows a requirements summary once and continues without waiting. If something is wrong, interrupt and say so.
- Result: under the workspace, `<board name>/` holds the KiCad project, `design-spec.md` (requirements and the reasons for AI decisions), `fab/` (fab files) and `review/` (review results).

## Contents

| Skill | What it does |
|---|---|
| `new-board` | Goes from a one-line request to a finished board on its own. Includes circuit defaults, part selection and the review checklist (`checklist.md`) |
| `kicad-pcb` | KiCad work rules, tool split, new-board procedure, pitfalls. The scripts below |
| `kicad-restart` | Save, quit and restart KiCad to restore the IPC connection |
| `setup` | Setup check. Checks the KiCad path, required tools and a demo DRC, and installs everything missing |

| Script (`kicad-pcb/scripts/`) | What it does |
|---|---|
| `parts.py` | KiCad library search, JLCPCB stock and price (keyless lookup, reference values), datasheet download, page finding and text extraction, part card DB, BOM lookup |
| `schplace.py`, `schstyle.py` | Lay out the schematic from intent.json (signal chains, blocks, sheets) and draw it (wires, block titles) |
| `schread.py`, `pcbnets.py` | Measure how readable a schematic is; rename the nets of a routed PCB after splitting the schematic into sheets |
| `place.py` | Draft placement: outline, mounting holes, edge parts, antenna module and decoupling positions set by rule and applied |
| `layout.py` | Placement and silkscreen rule check, automatic reference placement |
| `routegen.py` | Draft 45° paths for every unrouted connection (plan.json): pattern candidates, vias, grid maze search (A*), rip-up and redraw of blocking connections, zone-net fanout, GND stitching vias next to signal vias. Lists the connections it could not make with the nets that block them |
| `route.py` | Check a routing plan (JSON) for 45° and clearance, batch insert tracks and vias, then check unconnected items per net (open board or file) |
| `zonestitch.py` | After a zone fill, plan vias (stitch.json) that join cut-off pieces (islands) of a zone net to the main pour on another layer where they overlap, and list the pads it could not join |
| `current.py` | For a high-current path (net:from:to:amps): resistance, where the current crowds, current per via, estimated heating. Fails when it gets too hot or is not connected |
| `review.py` | Pre-order electrical and fab review with the kicad-happy analyzers, release verdict summary |
| `gate.py` | Release verdict in one command: ERC, DRC, unconnected, body overlap, outside outline, 3D models, placement, routing angle, diff-pair length difference, impedance, pin-pad numbers, signals that cut an inner GND plane. Areas it could not check are marked "검사 없음" (not checked) |
| `impedance.py`, `boardcheck.py` | Diff-pair width and gap calculation; routing angle, diff-pair length difference and impedance measured on the finished board |
| `stackup.py` | Write the stackup (thickness, permittivity) into a 4-layer board file |
| `order.py`, `bom_xlsx.py`, `pins.py` | JLCPCB order folder (Gerber zip, BOM, CPL), Excel BOM and quote, pin map for firmware |
| `doctor.py`, `kpaths.py` | Setup check, KiCad path lookup |
| `drc.py`, `pads.py`, `area.py`, `render.py`, `kp.py` | DRC summary, pad coordinates, copper in a box, 2D/3D render, open-board editing helpers |

### Parts DB

Part cards (key specs, pins, layout recommendations, datasheet page numbers, field notes) build up in `kicad-parts/` in the workspace. From the next design on, the agent reads the card instead of the datasheet and saves time and tokens. Commit it to the workspace repository to share it with colleagues. Keep the datasheet PDFs (`kicad-parts/datasheets/`) out of git so they are not redistributed.

### Use in an existing KiCad project

Add one line to that project's CLAUDE.md (or AGENTS.md):

```
Load the `kicad-pcb` skill before KiCad work; use the `kicad-restart` skill to restart KiCad.
```

## Update

- Claude Code: `claude plugin marketplace update kicad-text2pcb`, then restart the session
- Codex: `codex plugin marketplace upgrade kicad-text2pcb`

## Contributing

Issues and PRs are very welcome. Bug reports and notes from real use help a lot. See [CONTRIBUTING.md](CONTRIBUTING.md) for details (written in Korean; issues in English are fine).

## License

MIT ([LICENSE](LICENSE)).

### Boards you make

The schematics, PCBs and fab files you make with this plugin are yours. The author claims no rights in them; use, sell or publish them freely, for personal or commercial use. No credit is required.

- Symbols, footprints and 3D models on the board follow their own library licenses. The KiCad libraries carry an exception so that designs and generated files using them need not follow the library license or credit it ([KiCad library license](https://www.kicad.org/libraries/license/)). For parts fetched with easyeda2kicad, check the terms of their source.
- Results come with no warranty (same as the MIT license). Have a person review them before ordering or building.

## Acknowledgements

The tools below are **installed and run separately**. None of their code is in this repository, and each follows its own license.

| Tool | Used for | License |
|---|---|---|
| [KiCad](https://www.kicad.org/) | Schematic and PCB, `kicad-cli`, pcbnew python | GPL-3.0 |
| [kicad-cli-extended (kce)](https://github.com/Hybirdss/kicad-cli-extended) | File-based schematic and PCB generation, ERC/DRC, fab files | GPL-3.0 |
| [kicad-happy](https://github.com/aklofas/kicad-happy) | Pre-order analyzers in `review.py` | MIT |
| [kicad-python (kipy)](https://pypi.org/project/kicad-python/) | Editing an open board over IPC (optional) | MIT |
| [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) | Footprints and 3D models for parts not in the library (when needed) | AGPL-3.0 |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | Datasheet page finding and text extraction, PDF→PNG | Apache-2.0 / BSD-3-Clause |
| [Pillow](https://python-pillow.org/) | Cropping render images | MIT-CMU |

Fab values were checked against the JLCPCB capabilities page (jlcpcb.com).
