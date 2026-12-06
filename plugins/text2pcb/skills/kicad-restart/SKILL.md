---
name: kicad-restart
description: Save, quit and relaunch KiCad to revive the kipy IPC connection. Use for "KiCad 재시작", "KiCad 껐다 켜", "IPC 안 붙음", "restart KiCad", "IPC not connecting", when kipy raises AS_UNHANDLED, GetOpenDocuments or not ready errors, when two KiCads are running, or when the schematic editor must be closed.
---

# kicad-restart — restart KiCad (no user action)

Quit and launch KiCad windows directly with this skill. Do not ask the user.

## Run

`restart.py` is in the same folder as this SKILL.md (in Claude Code: `${CLAUDE_PLUGIN_ROOT}/skills/kicad-restart/`).

```bash
# 호스트, 어디서든
python restart.py <보드.kicad_pcb 절대경로>          # PCB 편집기만
python restart.py <보드> --sch                        # 회로도 편집기도
python restart.py <보드> --no-save                    # 저장 없이 (라이브 편집을 버릴 때만)
```

Script order:
1. If IPC responds, **save** the live board first.
2. Force-kill the `kicad`, `pcbnew`, `eeschema` processes (taskkill on Windows, pkill elsewhere).
3. Delete the `~*.lck` left by the force kill.
4. Open the PCB editor **standalone (pcbnew)**. Standalone pcbnew also opens the IPC API server.
5. Wait for an IPC response via kipy (max 90 s). When done, print one `IPC 연결:` line.

## When to use
- When kipy raises `no handler available ... GetOpenDocuments` (AS_UNHANDLED). Two causes:
  - The PCB editor is not open.
  - Two KiCads are running and the wrong one holds the IPC socket.
- When the schematic editor must be closed before editing schematic files with kce (what happens if edited while open is unverified). Restart without `--sch` to close the schematic editor.
- After editing `.kicad_pro` (net classes etc.) as a file. While open, KiCad does not know those values and overwrites them on save.

## Cautions
- Unsaved changes in the schematic editor are lost. IPC cannot save the schematic.
  - If the user was editing the schematic in the GUI, ask first.
- `--no-save` discards live edits. Use it only when the goal is to revert.
- `kpaths.py` finds the KiCad path (to set environment variables see "When the path is not found" in the `setup` skill). Never run on Linux/Mac.
