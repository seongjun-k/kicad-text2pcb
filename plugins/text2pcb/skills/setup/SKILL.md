---
name: setup
description: text2pcb install check and installing missing tools. Use for requests like "설치 점검해줘", "환경 확인", "setup", "KiCad 경로 확인", "왜 스크립트가 안 돌아", "check the setup", "why won't the script run". doctor.py reports KiCad path, required/optional tools and the DRC trial result on one screen, and installs everything missing without asking.
---

# setup — install check

The scripts are in `scripts/` of the `kicad-pcb` skill folder (in Claude Code: `${CLAUDE_PLUGIN_ROOT}/skills/kicad-pcb/scripts/`).

## Steps
1. Check and install in one run (host, any folder):
   ```bash
   python doctor.py --install
   ```
   Prints OS, KiCad path and version, required tools (kce, pypdfium2, pillow, openpyxl, kicad-happy), optional tools (kicad-python, easyeda2kicad, Orca), and the demo board DRC result. If any tool is missing, **install all of them without asking**, then check again (pip packages and cloning `~/kicad-happy`). Never continue with something missing.
   - KiCad 10 is an installer and cannot be installed directly. If missing, stop here and tell the user (https://www.kicad.org/download/).
   - Orca is an app and is not installed. Without it only the part-search convenience is lost.
2. If kce was installed this time, run `kce skill install --target claude` (`--target codex` for Codex), and check kce status:
   ```bash
   kce --json info doctor
   ```
3. Summarize to the user what was installed and the final result. Exit code 0 means done. If an install line failed, pass on that line's reason as is.

## When the path is not found
- `doctor.py`, `drc.py`, `render.py` look for KiCad in this order: environment variable → PATH → per-OS default install location, and use the highest installed version folder (10 or above).
- If installed elsewhere, tell them via environment variables: `KICAD10_BIN` (folder containing kicad-cli, pcbnew, eeschema), `KICAD10_PYTHON`, `KICAD10_SHARE` (share/kicad folder), `KICAD10_SYMBOL_DIR`.
- To see only what was found: `python kpaths.py`. Exit code 2 if anything is missing.

## Notes
- If KiCad is older than 10.0.7, `kce pcb update` footprint replacement may fail (seen on 10.0.1). If a warning appears, pass it on as is.
- Linux/Mac paths are candidates and were not verified on those OSes. If not found, set them with the variables above.
