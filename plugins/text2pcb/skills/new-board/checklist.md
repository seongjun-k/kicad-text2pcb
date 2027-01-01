# Design defaults and review list

new-board reads only the section needed per step. If the datasheet disagrees, the datasheet wins.

## 1. Circuit defaults
| Item | Default |
|---|---|
| Decoupling | 100nF (X7R) per power pin, one 10µF per rail. Analog supply (VDDA): ferrite bead + 1µF + 10nF |
| USB-C sink (5V) | 5.1k on CC1·CC2 to GND **each** (tied together fails with e-marker cables). Connect both D+ pins and both D- pins. D+/D- ESD array right next to the connector, TVS on VBUS. An ESD array with a VBUS pin (USBLC6-2) gets 100nF from that pin to GND right at the pin (ST layout figure). Shield to GND (direct or 1M ∥ 4.7nF) |
| USB-A host port (5V out) | A current-limited switch per port, at least 120µF on VBUS counted over the ports of one hub (one 100~150µF electrolytic or polymer plus ceramics; a 47µF ceramic alone is short of it), and 10µF or more at the switch input when the 5V bulk is farther than about 15mm |
| LDO | Input 1~10µF; output per the datasheet's minimum capacitance·ESR. Check dropout (1117 types need over 1V, so no lithium 1-cell → 3.3V) |
| Reset·enable | 10k pullup + 0.1~1µF. Never leave an enable pin floating |
| Boot pin | Pullup/pulldown per the MCU strapping table. BOOT·RESET buttons to GND. STM32G0/C0: BOOT0 shares PA14 with SWCLK and ships with option bit nBOOT_SEL=1, so the pin is ignored until firmware or STM32CubeProgrammer clears nBOOT_SEL (a blank chip still starts its bootloader). If you add a BOOT button there, say so in the report |
| I2C | One pullup pair per bus. 100kHz 4.7k, 400kHz 2.2k |
| UART header | Make the crossover clear in silk, like board TX → header RX |
| Crystal | Load capacitor C = 2 × (CL − parasitic ~3pF), C0G. Check in the datasheet whether external Rf/Rs is needed |
| LED | 1k ≈ 1mA at 3.3V is enough. Within GPIO current limit |
| Pins leaving the board | TVS/ESD at the connector, before any series part. Exception, a DC input with a reverse-polarity MOSFET or diode: a one-way TVS (SMBJ15A) goes on the load side of it. In front of it, a reversed supply runs straight through the TVS and blows the fuse or overheats the TVS. A source that cannot blow a fuse (solar panel, current-limited supply) keeps that current flowing: no diode or one-way TVS from ground to such an input in front of the blocking part |
| Test points | One per rail, one on key signals |

## 2. Choosing parts
- Stock at least 10x the build quantity. For JLC assembly: Basic → Preferred → Extended (each Extended type adds assembly fee).
- Consolidate values: one pullup value (10k or 4.7k), one bulk value (10µF). Fewer types means less cost and fewer mistakes.
- Same package can have a different pinout (SOT-23 LDO etc.). Match pins by name, not position.
- Ceramic capacitors lose much capacity at DC bias. For bulk, rated voltage at least 2x the rail, or one size larger package.
- Dielectric: C0G for crystal·filter·timing, X7R for decoupling. No Y5V.
- Resistor power: 0402 1/16W, 0603 1/10W. Calculate for current-sense·LED resistors.
- Connectors: mechanical fit over price. Footprint and 3D model from the same source.
- Never invent part numbers. If search cannot find one, write that it was not found.
- If a part number is not decided, leave the field empty, never "TBD" or similar, so the BOM check fails on it.
- Before accepting an Extended part, search for a Basic part with the same function and package.
- JLC assembly stock and LCSC retail stock are separate. For JLC assembly, judge by the assembly stock and say which one you used.
- Check the footprint against the datasheet's recommended land pattern (pitch, exposed pad, pin 1 mark), not only the package name.
- For an IC with a single manufacturer, write one substitute part (or "none found") in the part card.

## 3. Schematic review (after `schstyle.py` matches, before the PCB)
- Rail list: source, regulator, max load, loss P = (Vin − Vout) × I. SOT-23 LDO up to about 0.3W, SOT-223 about 1W. For a Wi-Fi/BLE module the max load is the supply current its datasheet asks for, not the average (ESP32-S3-MINI-1: at least 0.5A, Table 6-2), so 5V to 3.3V loses about 0.85W: pick a SOT-223 LDO or a buck already at part selection (two ESP32 showcase runs picked a SOT-23-5 LDO; one failed the thermal review and had to swap it after routing).
- Junction temperature of every part that dissipates over about 0.5 W (motor and stepper drivers, regulators, amplifiers, and every FET or diode in series with the main current: reverse-battery, ideal diode, load switch): 50 °C ambient + datasheet loss at the **continuous** current x RthJA must stay under the operating limit, with several such parts on one board counted together. The maximum current on the front page is often a short-time value: a stepper board recommended 1.4 A RMS per axis for a TMC2209 (2.8 W x 30 K/W, 134 °C, limit 125 °C). For a FET take R_DS(on) at the hot end of its curve (about 1.8x the 25 °C value at 150 °C). Otherwise write a lower continuous current, or a heatsink with airflow, into design-spec and the report, naming each part it holds: a 20 A charger listed a heatsink for three TO-220 parts and left out the fourth, the reverse-battery FET, which has no stable temperature below 175 °C without one.
- For a regulator set by a divider, compute Vout = Vref × (1 + R1/R2) with the datasheet Vref and match it to the rail name. For a load several amps away across the board (M.2 socket, module), take the lowest Vref and resistor tolerance, subtract the copper drop from the sense point to the load, and compare with the load's lower limit: 3.278V nominal ended at 3.11V at an M.2 socket that needs 3.135V. Raise the divider a little or sense at the load.
- Corner margins, written into design-spec with their inputs: LDO headroom, converter maximum against its output limit and overvoltage threshold, enable delays. Formulas: kicad-pcb `references/design-review.md`, Pass A item 5.
- Places that differ from the section 1 defaults, floating CMOS inputs, 5V signals going to 3.3V-only inputs.
- Whether the programming path (USB/UART/SWD) is actually connected.

## 4. PCB review (after `gate.py` passes, before fab files)
- Decoupling within distance of its pin (reference value `design-defaults.json`), GND vias short (placement item of `gate.py`).
- Crystal per the placement rules (kicad-pcb `references/placement.md`), GND around it.
- USB D+/D-: 90Ω differential, length difference within about 1mm, no stubs, continuous GND underneath.
- Switching regulator: per `packs/power.md` placement rules (loop area), FB trace away from inductor·SW.
- Current trace width (1oz outer layer, about 10°C rise): 0.3mm ≈ 1A, 0.5mm ≈ 1.5A, 0.8mm ≈ 2A; above about 5A see the table in kicad-pcb `packs/power-stage.md` and run its `current.py` check. Layer changes above 0.7A (0.3mm hole) or 0.5A (0.2mm hole) use 2 or more vias.
- Via array on thermal pads, no via in the pads of small parts. No isolated islands in GND fill.
- Silk: rules in kicad-pcb `references/silk.md`. No text over pads, pin 1·polarity marks visible.
- `silk_edge_clearance` on connector·antenna silk is intended (report it with the reason). For `lib_footprint_mismatch`, compare that part against the datasheet.

## 5. Report format
- Verdict: one of "주문 가능", "조건부(사람이 확인할 것 N개)", "아직(막는 문제 N개)".
  - "주문 가능" only when blocking issues are 0, every pin of the main IC·regulator·connector was checked against the datasheet (card page number), and all checks below were run.
  - If any part's pins were not checked or a check was skipped, use "조건부" and list them.
- Applied rule packs (the "적용 규칙 팩" line of `gate.py`; write the power and rf-shield packs yourself if you read them) and the "검사 없음" zones
- Check record: `gate.py` items (ERC, DRC 오류, 미연결, 연결(kce), 몸체 겹침, 외곽 밖 부품, 3D 모델, 배치, 배선 각도, 차동쌍 길이차·임피던스, 핀-패드 번호), `review.py`, and each pin check: ran/skipped/failed with the reason. Copy NO_COVERAGE·SKIPPED from `gate.json` and the "검사 없음" zones as they are. Never pass over a missed check silently.
- Use "확인됨" (confirmed) only with datasheet or check-result evidence.
- Split into 막는 문제 (blocking) / 고치면 좋은 것 (nice to fix) / 참고 (notes), with location (reference·net·coordinates) and the fix command.
- Placement table: for each block, where it is and why.
