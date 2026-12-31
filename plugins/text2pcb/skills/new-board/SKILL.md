---
name: new-board
description: Build a new PCB autonomously, from requirements through KiCad project creation to finished schematic and PCB (ERC/DRC 0). Use for new-board requests such as "/text2pcb:new-board", "~보드 만들어줘", "PCB 설계해줘", "회로 새로 짜줘", "make me a board", "design a PCB for ...". Once requirements are fixed, run to the end without asking.
argument-hint: "[만들 보드 설명, 또는 채운 요구사항 양식]"
---

# new-board — from one sentence to a finished board

The user only says what to build. The agent decides the rest and builds it to the end.
After requirements are fixed, do not ask for confirmation (no "shall I proceed?" mid-design). If the user interrupts, fix it then.
When space runs out, grow the board or add layers; never remove circuit parts (decoupling capacitors, protection diodes and the like) to make room (kicad-pcb `references/placement.md`).
Ask questions and write the final report in the user's language. Progress updates too: every message to the user stays in the language of the request for the whole run, even after long stretches of English skill files and tool output (a test run drifted to English mid-way and reported in English to a Korean request). One-line step notes count as well: to a Korean request write "이제 배선합니다." rather than "Now routing." (five recent showcase runs still had 1 to 15 such English one-liners each). The Korean questions, choices, verdict labels and design-spec headings below are reference wording; translate them for a user writing in another language. Keep the line `상용 교류: 허용` verbatim (`gate.py` matches it). Script output is Korean; summarize it in the user's language.

Scripts: `scripts/` in the `kicad-pcb` skill folder (`parts.py` etc. below; in Claude Code `${CLAUDE_PLUGIN_ROOT}/skills/kicad-pcb/scripts/`). The `kicad-pcb` skill is the authority on design rules and tools; its per-step files are in its `references/` and `packs/`.
Claude Code starts with `/text2pcb:new-board`; Codex etc. start with this skill name or a request like "새 보드 만들어줘".

## 0. First time only: tool check
On the first board on this PC, or when a script ends with "찾지 못함" (not found), run `python doctor.py --install` (kicad-pcb script) first. It installs every missing tool without asking, then re-checks. Proceed after seeing exit code 0; stop and tell the user only if KiCad itself is missing. Never skip a check or review step because a tool is missing.

## 1. Question volume by input
| Input | Action |
|---|---|
| Skill call only (no content) | Ask one line "무엇을 만들까요? (용도, 꼭 들어갈 기능·부품)", take the answer, then use the row below |
| Skill call + short description | Ask **once** (4 questions). The first choice of every question is "AI 결정 (Recommended)" |
| Skill call + mostly filled requirements form | No questions, go to section 2 |
| Natural-language new-board request without the skill call | No questions, go to section 2 (every unknown item is AI-decided) |

Only when the purpose itself is unknown (e.g. "보드 하나 만들어줘") ask one line as the exception.

The 4 questions (for a short description). Use a choice-question tool if available (AskUserQuestion in Claude Code); otherwise ask in one message as a numbered list and write "답이 없으면 AI 결정":
1. 보드 크기: AI 결정 / 작게(~50×50mm) / 중간(~100×80mm) / (Other로 직접 입력)
2. 층수: AI 결정 / 2층 / 4층
3. 전원 입력: AI 결정 / USB-C 5V / 배터리(리튬 1셀) / DC 잭
4. 수동 부품 크기·조립: AI 결정 / 손납땜(0805) / 0603 / JLCPCB 조립(0402~0603, basic 우선)

## 2. Fix requirements → `design-spec.md`
Defaults for AI-decided items (user's words win). Circuit defaults: `checklist.md` section 1:
- **Main IC**: a previously used part from the parts DB (`parts.py find <function>`) first. Otherwise pick from `parts.py lib` (in the KiCad library) ∩ `parts.py jlc` (in stock). Compare 2-3 candidates, pick one, write the reason.
- **Layers**: 2. 4 (GND inner layer) for USB high-speed impedance, RF module, RF or fast ADC circuit (often 6, `packs/rf-shield.md`), many QFN with pitch ≤ 0.5mm, or a small BGA (6 for a large one, `packs/bga.md`). Also 4 from the start when one QFN with pitch ≤ 0.4mm has about 30 or more signal pins routed out (e.g. every RP2040 GPIO to headers): a 2-layer try left 20+ connections unrouted and had to be redone as 4 layers. 6 for an MCU with about 144 or more pins that drives a parallel memory plus an RGB display (`packs/4layer.md`).
- **Size**: start from about 3x the sum of part areas, round up to 5mm steps.
- **Placement**: follow kicad-pcb `references/placement.md`.
- **Power**: USB-C 5V (CC 5.1k pulldown) → LDO for needed rails; buck if current > 500mA or the step-down ratio is large.
- **Voltage limit**: put at most 48V DC on board copper. Never put mains AC (220V) on the board, as power input or relay contacts. If the request has mains AC, swap to the alternative in the table below and write the reason in design-spec. Open it only when the user, after hearing the alternative, says they will do it themselves (the agent never opens it on its own). If opened, put the line `- 상용 교류: 허용 [사용자]` in the design-spec circuit section, use a certified isolated AC-DC module, and write "고전압 구간은 검사하지 않았음" in the final report (`gate.py` reads this line and lists it under "검사 없음").

  | Need | Replace power with |
  |---|---|
  | 5V, up to a few W | USB-C |
  | 9~20V, tens of W | USB-C PD trigger, or DC jack + certified adapter |
  | Motors, LED strips, anything larger | External SMPS (finished product) + DC input terminal |
  | Portable | Lithium cell with built-in protection + charger IC |
  | Switching a household appliance | Low-voltage control signal on the board; certified external relay module or smart plug on the 220V side |
- **Protection**: with a USB connector, put an ESD protection IC (e.g. USBLC6-2SC6) on D+/D-·VBUS right next to the connector.
- **Passives**: 0603, JLC basic values first. Decoupling values: `checklist.md` section 1.
- **Mounting holes**: 4x M3 if a side ≥ 50mm, 2 if smaller, none if under 30mm. Plated, with bare pads on GND; non-plated for isolated, high-voltage or mains boards and where the case must stay off circuit GND (kicad-pcb `references/new-board.md` step 2). Write in design-spec which kind, and that a metal case then becomes GND.
- **Data connector**: USB-C, also for USB 3 (it needs a mux, `packs/diffpair-usb.md`). Any other type only when the user asks or after telling them why.
- **Other**: with an MCU add reset·boot buttons, a status LED, a UART (or SWD) header. Headers at the edge, pin names in silk. Replace the header with the chip's built-in USB only when the user's requirements have no debug header, and write the reason in design-spec.

`design-spec.md` form (mark every value `[사용자]` or `[AI: 근거]`):
```
# <보드 이름> 요구사항
## 용도
## 회로
- 주 IC: <품번> (심볼 <lib:sym>, 풋프린트 <lib:fp>, LCSC C..., 데이터시트 kicad-parts/datasheets/...)
- 전원: <입력> → <레귤레이터> → <레일>, 커패시터 조건
- 주변 회로: <버튼/LED/커넥터 등, 연결 핀>
## 보드
- 외곽 <가로 x 세로 mm>, 장착 구멍(GND 패드 홀이면 "금속 케이스는 GND 가 됨", 비도금이면 이유), <N>층(적층: 두께·εr), 면(예: In1.Cu GND)
- 배치 스케치(ASCII): 구역(전원 입력 / MCU / 센서 / 안테나)과 꽂거나 누르는 부품이 놓일 변. place.json보다 먼저 쓴다
## 고속·RF (해당 시)
- <신호> 차동 <Ω> ±<%>, skew ≤ <mm> / 안테나 방향·키프아웃
## 실크 (영어/ASCII)
## 제조
- 수동 부품 크기, 조립 방식(JLC 등)
```
**References first** when the main function is not a plain MCU board (motor drive, power conversion, battery, Ethernet, RF, audio, isolated IO and the like): before fixing the main IC, search the web for 2 or 3 designs that already do this job, in this order: the chip maker's evaluation board or reference design (schematic, BOM and layout PDF), the application note for that function, then open hardware. Take block structure, part classes and numbers (capacitor values, copper weight, shunt value, creepage), and check each against the datasheet. Do not copy schematic or board files; note the license, and use AGPL or unlicensed projects for ideas only. If a page does not open, say so instead of guessing what it holds. Write them in `design-spec.md`:
```
## 레퍼런스
- <이름, 주소, 라이선스>: 가져온 것 <구조/수치>, 다르게 한 것 <이유>
```
Show the user a summary (at most 5 lines of key decisions) once, then go straight to section 3 **without waiting**.

## 3. Create the KiCad project
- Name: lowercase English and hyphens (e.g. `esp32-th-logger`). Location: `<name>/` under the current working folder. If it exists, append `-2`.
- `kce --json project new <name>` → save `design-spec.md` in that folder.
- Layer count and stackup commands: kicad-pcb `references/new-board.md` step 1 (if not 2 layers, `packs/4layer.md`).
- No git commit (only when the user asks).

## 4. Fix parts (parts DB)
For each part that needs a datasheet: main IC, regulator, charger IC, connector (not generic parts like resistors, capacitors, LEDs):
1. Get the card by the kicad-pcb `references/parts-db.md` procedure (`parts.py find` → if missing fill via `card`·`pages`, including the order for when the datasheet cannot be downloaded). Web search query: "<part number> datasheet pdf".
2. For JLC assembly, check stock and basic status with `parts.py jlc <part number>`; if stock is 0 pick a substitute. For several parts (including the generic ones) use one call, `parts.py jlc --each "<query 1>" "<query 2>" ...`: it runs the queries at the same time instead of a shell loop.
3. Selection criteria: `checklist.md` section 2 (10x stock, consolidate values, pins by name, DC bias).
4. If the right footprint is not exactly in the library, do not substitute a similar one; stop and report.

## 5. Design
Load the `kicad-pcb` skill and follow its `references/new-board.md` procedure to the end. If the design has an area covered by the pack table in SKILL.md, read that pack too. Do not write new schematic S-expressions or pcbnew generation scripts.
- Once the schematic matches, review and fix it with `checklist.md` section 3 before the PCB.
- Draw the schematic block by block with `references/schematic.md` section 2 (sch-style.json + `schstyle.py`). Do not leave an apply-only schematic as the deliverable.
- No autorouting (Freerouting). Hand routing + `route.py`.
- When stuck, choose another method yourself. Do not hand the choice to the user.

## 6. Finish
- Release verdict: `python gate.py <name>` (kicad-pcb script; pass criteria in `references/new-board.md` step 8). Fix FAIL: a limit missed by a little with room left on the board is moved into place, not explained in the report. Missing connections, or a `fatal` or `major` review finding that you accept as real, are not "remaining problems" for the report: go back to placement or routing (move the part that walls off the pins, turn a reversed part, 6 layers per `packs/4layer.md`) and finish the board. Stop with an unfinished board only when two such reworks did not reduce the count, and say so in the first line of the report. Report SKIPPED·NO_COVERAGE with reasons, and write the "검사 없음" zones shown on screen into the report as they are.
- Check judgment: separate DRC warnings into real problems and intended ones (e.g. GND-to-GND connection, silk edge warnings on connectors·antennas). Fix real problems; for ones left, write the reason in the report.
- PCB review: `checklist.md` section 4. Put the result in the report in the section 5 format (verdict, blocking issues / nice to fix / notes, placement table).
- Fab files: `kce --json -p <name> fab package --preset jlcpcb -o <name>/fab` (`--require-lcsc` for JLC assembly; it fails on test points until each is out of the BOM: `kce -p <name> sch set-attr TP1 in_bom no`, then `pcb update`). It refuses to replace an existing package: after a later edit, export to a new folder and name it in the report. Check `complete` is true and `failed_steps` is empty.
- Electrical·fab review: `"$KPY" review.py <name>` (kicad-pcb script). Fix errors, or if intended (e.g. PM-002 on edge connectors·buttons) write the reason. FD-001 (no fiducials) needs no fiducials for a JLCPCB order: JLCPCB adds fiducial marks itself for SMT assembly (its PCB Assembly FAQ), so write that as the reason. Judge each warning too and put it in the `checklist.md` section 5 categories. After fixing, regenerate the fab files and rerun. Includes thermal·EMC analysis; thermal comes out as "건너뜀" when a part's MPN is empty. If exit code 2 means kicad-happy is missing, install with `python doctor.py --install` and rerun (do not skip). If the footprint count is misread (the board file and the analyzer read different part counts), do not trust the analysis and report it as "건너뜀". Details in `review/thermal.json`, `review/emc.json`.
- Order prep (JLC assembly): `python order.py <name>` → gerber zip, BOM csv, CPL csv in `order-jlcpcb/`. Upload order: gerber zip (quote page) → BOM → CPL (assembly step). Upload, quote check, and payment are done by the user.
- Human-readable BOM·quote: commands in the BOM·quote entry of kicad-pcb `references/tools.md` (csv at `<name>/order-jlcpcb/<board>-bom.csv`, output `<name>/<board>_BOM.xlsx`). Stock·price are reference values and the board price is a cell the user fills in.
- Pin map: `python pins.py <name>` → `pins.md`. Hand this file as is when writing firmware.
- Report: generated files (fab folder, order folder, BOM xlsx, pins.md included), the gate.py verdict and numbers, warnings left and their reasons, key AI-decided items, key parts (LCSC numbers), remaining problems. Short. Write it in the language of the user's request (a Korean request gets a Korean report), even though these skill files are in English.
- Update the part card's "실사용 메모" (date·project·what was learned) and "사용 프로젝트", and fill the `INDEX.md` description if empty.
