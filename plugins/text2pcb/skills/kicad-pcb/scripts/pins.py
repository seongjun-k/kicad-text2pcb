# MCU 핀 맵 — 회로도의 MCU(U 부품 중 핀이 가장 많은 것)가 핀별로 어느 넷에 붙는지 표로 만든다. 펌웨어를 짜는 에이전트에게 그대로 주는 파일
# 사용: python pins.py <프로젝트 폴더 또는 .kicad_pro> [-o pins.md] [--ref U1]   (기본 출력: <프로젝트>/pins.md)
#       python pins.py --selftest
# 데이터는 kce 조회(sch components / sch nets / sch pins)에서만 얻는다. 회로도 파일은 직접 읽지 않는다.
# 종료 코드: 0 통과 / 2 실행 못 함(kce 없음·U 부품 없음·입력 오류)
import sys, os, re, json, shutil, argparse, subprocess

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

POWER_NET = re.compile(r"^[+-]?(\d+(\.\d+)?V\d*|GND\w*|AGND|DGND|PGND|VSS\w*|VDD\w*|VCC\w*|AVDD|AVCC|VBUS|VBAT|VIN|VOUT)$", re.I)
MCU = re.compile(r"ESP32|ESP8266|STM(32|8)|RP2(040|350)|AT(MEGA|TINY|SAM)|SAM[DE]\d|NRF5|GD32|CH32|CH5\d|PIC(16|18|24|32)|DSPIC|MSP(M0|430)|MIMXRT|LPC\d|KINETIS|TMS320|CC(13|26|32)\d|TEENSY|PICO", re.I)  # 이 이름이 있으면 핀이 더 많은 ADC, FPGA 보다 먼저 고름
MAX_OTHERS = 8   # 한 행에 적는 다른 부품 수 상한 (임의 값, 실제 표 가독성 확인 후 조정 필요)


# 1. kce 조회 — 실패하면 (None) 을 돌려주는 함수
def kce(proj, *args):
    r = subprocess.run(["kce", "--json", "-p", proj, *args], capture_output=True, text=True, encoding="utf-8")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return None
    return None if isinstance(d, dict) and "error" in d else d


def natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def is_power(net, ptype):
    return ptype in ("power_in", "power_out") or bool(POWER_NET.match(net.rsplit("/", 1)[-1]))


# 2. 핀 표 작성 — (마크다운, {신호, 전원, 미연결 핀 수}) 를 돌려주는 함수
def build(ref, value, footprint, allpins, nets, values):
    on_net = {}   # 핀 번호 -> (넷 이름, 핀 타입, 핀 이름, 같은 넷의 다른 부품 목록)
    for n in nets:
        for p in n["pins"]:
            if p["ref"] != ref:
                continue
            others = []
            for o in n["pins"]:
                if o["ref"] == ref:
                    continue
                v = values.get(o["ref"], "")
                others.append("%s%s:%s" % (o["ref"], "(%s)" % v if v else "", o["pin"]))
            nc = p.get("no_connect") or n["name"].startswith("unconnected-")
            on_net[p["pin"]] = (None if nc else n["name"], p.get("pin_type", ""), p.get("pin_name", ""), others)
    names = {p["number"]: p["name"] for p in allpins}
    for num in names:
        on_net.setdefault(num, (None, "", "", []))
    sig, power, nc = [], {}, []
    for num in sorted(on_net, key=natural):
        net, ptype, pname, others = on_net[num]
        pname = pname or names.get(num, "")
        if net is None:
            nc.append("%s(%s)" % (num, pname) if pname else num)
        elif is_power(net, ptype):
            power.setdefault(net, []).append(num)
        else:
            shown = ", ".join(others[:MAX_OTHERS]) + (" 외 %d개" % (len(others) - MAX_OTHERS) if len(others) > MAX_OTHERS else "")
            sig.append((num, pname, net, shown or "-"))
    cell = lambda s: s.replace("|", "\\|")
    md = ["# 핀 맵 — %s %s" % (ref, value), "", "풋프린트: %s" % (footprint or "없음"),
          "넷 이름과 핀 이름은 회로도(kce sch nets) 기준이다.", "",
          "| 핀 번호 | 핀 이름 | 넷 | 연결된 다른 부품 |", "|---|---|---|---|"]
    md += ["| %s |" % " | ".join(cell(c) for c in r) for r in sig]
    md += ["", "전원·접지: " + (", ".join("%s(핀 %s)" % (k, ", ".join(v)) for k, v in sorted(power.items())) or "없음"),
           "미연결: " + (", ".join(nc) or "없음")]
    return "\n".join(md) + "\n", (len(sig), sum(len(v) for v in power.values()), len(nc))


def selftest():
    nets = [{"name": "/SDA", "pins": [{"ref": "U1", "pin": "8", "pin_name": "IO8", "pin_type": "bidirectional"},
                                      {"ref": "R1", "pin": "1"}, {"ref": "U2", "pin": "3"}]},
            {"name": "+3V3", "pins": [{"ref": "U1", "pin": "1", "pin_name": "VDD", "pin_type": "power_in"}, {"ref": "C1", "pin": "1"}]},
            {"name": "Net-(U1-IO2)", "pins": [{"ref": "U1", "pin": "2", "pin_name": "IO2", "pin_type": "bidirectional"}] +
                                             [{"ref": "R%d" % i, "pin": "1"} for i in range(2, 13)]},
            {"name": "unconnected-(U1-IO4)", "pins": [{"ref": "U1", "pin": "4", "pin_name": "IO4", "pin_type": "bidirectional"}]}]
    allpins = [{"number": n, "name": m} for n, m in [("1", "VDD"), ("2", "IO2"), ("4", "IO4"), ("8", "IO8"), ("10", "GND"), ("9", "IO9")]]
    md, cnt = build("U1", "MCU", "", allpins, nets, {"R1": "4.7k", "U2": "SHT40"})
    assert cnt == (2, 1, 3)   # 신호 IO8·IO2, 전원 VDD, 미연결 IO4·GND(넷 없음)·IO9(넷 없음)
    assert "| 8 | IO8 | /SDA | R1(4.7k):1, U2(SHT40):3 |" in md
    assert "외 3개" in md and "+3V3(핀 1)" in md and "미연결: 4(IO4), 9(IO9), 10(GND)" in md
    assert natural("10") > natural("9") and natural("A10") > natural("A2")
    print("selftest ok")


# 3. 실행
def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("-o", "--out")
    ap.add_argument("--ref")
    a = ap.parse_args()
    if not shutil.which("kce"):
        print("kce 를 찾지 못함 (PATH 확인)", file=sys.stderr)
        sys.exit(2)
    proj = os.path.abspath(a.project)
    comps = kce(proj, "sch", "components")
    nets = kce(proj, "sch", "nets")
    if comps is None or nets is None:
        print("kce 조회 실패: 프로젝트 경로와 회로도를 확인 (kce --json -p %s sch nets)" % a.project, file=sys.stderr)
        sys.exit(2)
    count = lambda c: sum(len(u["pins"]) for u in c["units"])
    if a.ref:
        cand = [c for c in comps if c["ref"] == a.ref]
    else:
        cand = sorted((c for c in comps if c["ref"].upper().startswith("U")), key=lambda c: (bool(MCU.search(c["value"] + " " + c["part"])), count(c)), reverse=True)
    if not cand:
        print("MCU 후보(U 부품)를 못 찾음%s" % (": " + a.ref if a.ref else ""), file=sys.stderr)
        sys.exit(2)
    c = cand[0]
    # 하위 시트의 부품이면 sch pins 가 실패하므로 심볼 유닛의 핀 번호로 대신한다 (이름은 넷에 붙은 핀만 앎)
    allpins = kce(proj, "sch", "pins", c["ref"]) or [{"number": n, "name": ""} for u in c["units"] for n in u["pins"]]
    md, (ns, npw, nnc) = build(c["ref"], c["value"], c["footprint"], allpins, nets["nets"], {x["ref"]: x["value"] + (" 실장 안 함" if x.get("dnp") else "") for x in comps})
    out = a.out or os.path.join(proj if os.path.isdir(proj) else os.path.dirname(proj), "pins.md")
    open(out, "w", encoding="utf-8", newline="\n").write(md)
    print("%s %s: 핀 %d개 (신호 %d, 전원·접지 %d, 미연결 %d) -> %s" % (c["ref"], c["value"], ns + npw + nnc, ns, npw, nnc, out))
    if not a.ref and len(cand) > 1:
        print("다른 U 부품 %d개 중 이름이 MCU 인 것, 없으면 핀이 가장 많은 것을 골랐음. 바꾸려면 --ref" % (len(cand) - 1))


main()
