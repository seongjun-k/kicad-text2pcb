# 검토용 핀 연결표: 회로도의 부품마다 값, 풋프린트, 품번과 핀 번호 [핀 이름] 종류 -> 넷 을 한 파일로 뽑음
# 전원 보호 소자(SMxJ, SMF 계열 TVS)가 있으면 그 뒤에 걸린 부품과 제한 전압을 끝에 붙이고 화면에도 냄
# 사용: python pinlist.py <프로젝트 폴더 또는 .kicad_sch> [--out review-pins.md]
#       python pinlist.py --selftest
# 종료 코드: 0 만듦 / 2 실행 못 함 (kicad-cli 없음, 회로도 없음, 내보내기 실패)
import sys, os, re, subprocess, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
import kpaths, parts

FIELDS = ("LCSC", "MPN", "Manufacturer", "Description")


def table(xml):  # 넷리스트 XML 글 → 핀 연결표 글
    root, pins = ET.fromstring(xml), {}
    for net in root.iter("net"):
        for n in net.iter("node"):
            pins.setdefault(n.get("ref"), []).append((n.get("pin"), n.get("pinfunction") or "", n.get("pintype") or "", net.get("name")))
    key = lambda s: [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|\D+", s)]
    out = []
    for c in sorted(root.iter("comp"), key=lambda c: key(c.get("ref"))):
        f = {x.get("name"): (x.text or "").strip() for x in c.iter("field")}
        dnp = any(p.get("name") == "dnp" for p in c.iter("property"))
        out.append("\n## %s %s%s | %s" % (c.get("ref"), c.findtext("value"), " (실장 안 함)" if dnp else "", c.findtext("footprint")))
        out.append(" ".join("%s=%s" % (k, f[k]) for k in FIELDS if f.get(k)))
        out += ["- %s [%s] %s -> %s" % p for p in sorted(pins.get(c.get("ref"), []), key=lambda p: key(p[0]))]
    return "\n".join(x for x in out if x) + "\n"


# 품번(MPN)이 값이나 심벌 이름으로 시작하지 않는 U, Q 부품. 심벌 이름의 x 는 아무 글자. 표기 차이도 섞이므로 판정 대신 확인 목록
def names(xml):
    clean, out = lambda s: re.sub(r"[^A-Za-z0-9]", "", s), []
    fits = lambda a, m: a and any(re.match(re.sub("x", ".", p), q, re.S) for p, q in ((clean(a).upper().replace("X", "x"), clean(m).upper()), (clean(m).upper(), clean(a).upper())))
    for c in ET.fromstring(xml).iter("comp"):
        mpn = next((x.text or "" for x in c.iter("field") if x.get("name") == "MPN"), "")
        if "SM712" in mpn.upper():  # RS485 용 비대칭 TVS. JLC 검색 맨 위의 C7420375 는 방향이 반대로 적혀 있음 (보드 2장에서 나옴)
            num = next((x.text or "" for x in c.iter("field") if x.get("name") == "LCSC"), "")
            out.append("- %s: " % c.get("ref") + ("SM712(C7420375) 는 데이터시트상 방향이 반대로 확인된 부품(버스 핀이 +7V 에서 켜짐): C12067(Semtech SM712.TCT) 등으로 바꿈" if num == "C7420375" else
                       "SM712(%s) 는 제조사에 따라 7V 쪽과 12V 쪽이 반대임. 그 번호의 데이터시트에서 버스 핀이 +12V 까지, -7V 까지 켜지지 않는지 확인" % (num or "번호 없음")))
        lib = c.find("libsource")
        sym = "" if lib is None else lib.get("part") or ""
        if not mpn or not re.match(r"[UQ]\d", c.get("ref")):
            continue
        if not fits(c.findtext("value"), mpn):
            out.append("- %s: 값 %s, 주문 품번 %s: 같은 부품인지 데이터시트의 주문 표로 확인" % (c.get("ref"), c.findtext("value"), mpn))
        elif sym and not fits(sym, mpn):
            out.append("- %s: 다른 부품의 심벌 %s 을 씀, 주문 품번 %s: 핀 번호를 모두 대조" % (c.get("ref"), sym, mpn))
    return "\n".join(["\n# 품번 확인 목록"] + out) + "\n" if out else ""


# 주문 번호(LCSC)가 가리키는 품번이 회로도의 MPN 과 다른 부품. 뒤에 (ES), (UMW) 가 붙은 것은 다른 회사의 복제품이라 특성이 다름
#       (CSD18543Q3A 는 게이트 전하 11nC, (ES) 는 77nC). 과거 보드 99장의 958조합 중 12개가 달랐음 (2026-12-23 측정)
def orders(xml, look):
    clean = lambda s: re.sub(r"[^A-Z0-9()]", "", re.sub(r"\((LF|SN|RANGE[^)]*)\)", "", s.upper()))
    by = {}
    for c in ET.fromstring(xml).iter("comp"):
        f = {x.get("name"): (x.text or "").strip() for x in c.iter("field")}
        if f.get("LCSC") and f.get("MPN"):
            by.setdefault((f["LCSC"].upper(), f["MPN"]), []).append(c.get("ref"))
    rows = look({k[0] for k in by}) if by else {}
    if rows is None:
        return "\n# 주문 번호 확인 목록\n- 조회 못 함: 부품 목록을 받지 못해 LCSC 번호와 품번을 비교하지 않음\n"
    out = []
    for (num, mpn), refs in sorted(by.items()):
        r = rows.get(num)
        a, b = clean(r["mfr"] if r else mpn), clean(mpn)
        if a != b and (not a.startswith(b) or "(" in a[len(b):]):  # 뒤에 포장 표기만 더 붙은 것은 같은 부품
            out.append("- %s: %s 는 %s(%s), 회로도의 MPN 은 %s: 그 번호 부품의 데이터시트로 값을 다시 계산하거나 번호를 바꿈"
                       % (", ".join(refs), num, r["mfr"], r["maker"] or "제조사 표시 없음", mpn))
    return "\n".join(["\n# 주문 번호 확인 목록"] + out) + "\n" if out else ""


# TVS 뒤에 걸린 부품 목록: 켜지는 전압 = 정격 / 0.9, 제한 전압 = 정격 x 1.62 (5V 급은 1.84), Vishay SMBJ 표와 1% 안
# 퓨즈, 비드, 순방향 다이오드, MOSFET 의 D-S 를 지나감. 인덕터는 앞 넷에 U 나 Q 가 없을 때(입력 필터)만 지나감
TVS = re.compile(r"\b(?:SM[ABCD]J|SMF|P4SMAJ?|P6SMBJ?|1\.5SMCJ?)(\d+(?:\.\d+)?)C?A")


def guards(xml):
    root, nets, parts, at = ET.fromstring(xml), {}, {}, {}
    for net in root.iter("net"):
        for n in net.iter("node"):
            nets.setdefault(net.get("name"), set()).add(n.get("ref"))
            at.setdefault(n.get("ref"), []).append((n.get("pin"), (n.get("pinfunction") or "").upper().split("_")[0], net.get("name")))
    for c in root.iter("comp"):
        parts[c.get("ref")] = " ".join([c.findtext("value") or ""] + [x.text or "" for x in c.iter("field") if x.get("name") in ("MPN", "Description")])
    gnd = lambda n: re.search(r"GND|VSS|BATN|_VN$|-$", n.upper())
    out = []
    for ref in sorted(parts):
        m = TVS.search(parts[ref])
        todo = [n for _, _, n in at.get(ref, []) if not gnd(n)]
        if not m or len(todo) != 1 or len(at[ref]) != 2:
            continue
        v, seen, rows = float(m[1]), set(), {}
        on, clamp = v / 0.9, v * (1.62 if v >= 12 else 1.84)
        out.append("\n## %s %s: %s, 켜짐 %.1f V, 제한 약 %.1f V" % (ref, m[0], todo[0], on, clamp))
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            active = any(re.match(r"[UQ]\d", r) for r in nets[n])
            for r in sorted(nets[n] - {ref}):
                kind, mine = re.match(r"[A-Z]*", r)[0], [p for p in at[r] if p[2] == n]
                far = [p for p in at[r] if p[2] != n and not gnd(p[2])]
                if kind in ("F", "FB") or kind == "L" and not active:
                    todo += [p[2] for p in far]
                elif kind == "D" and mine[0][1] == "A" or kind == "Q" and mine[0][1] in ("D", "S"):
                    todo += [p[2] for p in far if p[1] in ("K", "D", "S") and (kind == "D" or not any(re.match(r"Q\d", q) for q in nets[p[2]] - {r}))]  # 하프브리지 중간점은 지나가지 않음
                if kind in ("R", "J", "F", "FB", "L", "TP", "H", "SW", "JP", "NT") or kind == "C" and not any(gnd(p[2]) for p in at[r]) or kind == "D" and mine[0][1] == "A":
                    continue
                rated = re.search(r"\b(\d+(?:\.\d+)?) ?V\b", parts[r]) if kind == "C" else None
                note = "데이터시트의 절대 최대 정격과 비교" if not rated else "%s V 정격, %s" % (rated[1], "부족: 보호 소자가 켜지기 전에 넘음" if float(rated[1]) < on else "경계: 제한 전압보다 낮음" if float(rated[1]) < clamp else "충분")
                rows.setdefault((n, parts[r].split(" ")[0], ",".join(p[0] for p in mine), note), []).append(r)
        out += ["- %s: %s 핀 %s (%s): %s" % (", ".join(rs), part, pin, n, note) for (n, part, pin, note), rs in sorted(rows.items())]
    return "\n".join(["\n# 보호 소자 뒤에 걸린 부품"] + out) + "\n" if out else ""


# IC 하나의 전원 핀과 커패시터(시험점)만 있는 넷 목록. 내부 레귤레이터 출력이면 맞지만 밖에서 주는 전원 핀이면 공급이 빠진 것이고, 핀 종류가 passive 인 심벌은 ERC 가 못 잡음
SUPPLY = re.compile(r"(A|D|P|IO|OV|T|CP)?(VCC|VDD|VIN|VBAT|VSUP|VS)[A-Z0-9/.+-]*")


def capfed(xml):
    out = []
    for net in ET.fromstring(xml).iter("net"):
        ic = [n for n in net.iter("node") if re.match(r"(U|IC)\d", n.get("ref"))]
        rest = {n.get("ref") for n in net.iter("node")} - {n.get("ref") for n in ic}
        if len({n.get("ref") for n in ic}) != 1 or not rest or not all(re.match(r"(C|TP)\d", r) for r in rest):
            continue
        out += ["- %s 핀 %s [%s] (%s): 커패시터에만 이어짐. 데이터시트에서 내부 레귤레이터 출력인지 확인하고, 밖에서 주는 전원이면 그 전원에 이을 것" % (n.get("ref"), n.get("pin"), n.get("pinfunction"), net.get("name"))
                for n in ic if n.get("pintype") != "power_out" and SUPPLY.fullmatch((n.get("pinfunction") or "").upper().split("_")[0])]
    return "\n".join(["\n# 공급원이 없는 전원 핀 확인 목록"] + sorted(out)) + "\n" if out else ""


def selftest():
    f = capfed('<e><net name="/V"><node ref="U1" pin="K9" pinfunction="VDDF_K9" pintype="passive"/><node ref="C1" pin="1"/></net><net name="+3V3"><node ref="U1" pin="E6" pinfunction="VCC_E6"/><node ref="U2" pin="5" pinfunction="VOUT"/>'
               '<node ref="C2" pin="1"/></net><net name="/F"><node ref="U1" pin="2" pinfunction="FB_2"/><node ref="C3" pin="1"/></net></e>')
    assert "U1 핀 K9" in f and f.count("\n- ") == 1 and capfed("<e/>") == "", f
    xml = """<export><components><comp ref="U10"><value>B</value><footprint>L:B</footprint><property name="dnp"/></comp>
      <comp ref="U2"><value>PHY</value><footprint>L:QFN</footprint><fields><field name="MPN">LAN8720A</field><field name="X">y</field></fields></comp></components>
      <nets><net name="/MDIO"><node ref="U2" pin="12" pinfunction="MDIO" pintype="bidirectional"/><node ref="U10" pin="1"/></net>
      <net name="GND"><node ref="U2" pin="2" pinfunction="VSS" pintype="power_in"/></net></nets></export>"""
    t = table(xml)
    assert t.index("## U2 PHY | L:QFN") < t.index("## U10 B (실장 안 함) |"), t                      # 번호 순서
    assert "MPN=LAN8720A" in t and "X=y" not in t                                   # 정해 둔 필드 외에는 뺌
    assert t.index("- 2 [VSS] power_in -> GND") < t.index("- 12 [MDIO] bidirectional -> /MDIO"), t
    comp = lambda r, v: '<comp ref="%s"><value>%s</value></comp>' % (r, v)
    net = lambda n, *ps: '<net name="%s">%s</net>' % (n, "".join('<node ref="%s" pin="%s" pinfunction="%s"/>' % p for p in ps))
    g = guards("<e>" + comp("D1", "SMBJ24A") + comp("F1", "2A") + comp("D2", "SS34") + comp("U1", "BUCK") + comp("C1", "10uF 25V") + comp("C2", "10uF 35V") + comp("C3", "1uF 50V") + comp("L1", "10uH") + comp("U2", "MCU")
               + net("/VIN", ("D1", "1", "A1"), ("F1", "1", "")) + net("/VF", ("F1", "2", ""), ("D2", "2", "A_2"), ("C1", "1", ""))
               + net("+24V", ("D2", "1", "K"), ("U1", "4", "VIN"), ("C2", "1", ""), ("C3", "1", "")) + net("/SW", ("U1", "3", "SW"), ("L1", "1", "")) + net("+5V", ("L1", "2", ""), ("U2", "1", "VDD"))
               + net("GND", ("D1", "2", "A2"), ("C1", "2", ""), ("C2", "2", ""), ("C3", "2", "")) + "</e>")
    assert "켜짐 26.7 V, 제한 약 38.9 V" in g and "U1: BUCK 핀 4 (+24V)" in g and "U2" not in g, g   # 벅 인덕터 뒤 5V 부품은 뺌
    assert "C1: 10uF 핀 1 (/VF): 25 V 정격, 부족" in g and "35 V 정격, 경계" in g and "50 V 정격, 충분" in g, g
    assert guards(xml) == ""
    c = lambda r, v, m, s: '<comp ref="%s"><value>%s</value><libsource part="%s"/><fields><field name="MPN">%s</field></fields></comp>' % (r, v, s, m)
    got = names("<e>" + c("U1", "BG95-M1", "BG951AGLAA-N06", "BG95-M1") + c("U2", "STM32G030F6P6", "STM32G030F6P6TR", "STM32G030F6Px") + c("Q1", "AOD4185", "AOD4185", "QM6015D") + c("R1", "10k", "RC0603", "R") + "</e>")
    assert "D7: SM712" in names("<e>" + c("D7", "SM712", "SM712", "SM712_SOT23") + "</e>")
    assert "U1: 값 BG95-M1" in got and "U2" not in got and "Q1: 다른 부품의 심벌 QM6015D" in got and "R1" not in got, got
    c = lambda r, n, m: '<comp ref="%s"><fields><field name="LCSC">%s</field><field name="MPN">%s</field></fields></comp>' % (r, n, m)
    got = orders("<e>" + c("Q1", "C1", "CSD18543Q3A") + c("Q2", "C1", "CSD18543Q3A") + c("D1", "C2", "SMBJ30A") + c("J1", "C3", "SM06B-GHS-TB") + c("R1", "C4", "RC0402JR-07220RL") + c("U1", "C9", "X") + "</e>",
                 lambda ns: {"C%d" % i: {"mfr": m, "maker": ""} for i, m in ((1, "CSD18543Q3A(ES)"), (2, "SMBJ30A/TR13"), (3, "SM06B-GHS-TB(LF)(SN)"), (4, "CR-02JL6--220R"))})
    assert "Q1, Q2: C1 는 CSD18543Q3A(ES)" in got and "R1: C4" in got and not re.search(r"\b(D1|J1|U1)\b", got), got
    assert "조회 못 함" in orders("<e>" + c("Q1", "C1", "A") + "</e>", lambda ns: None) and orders("<e/>", None) == ""
    print("pinlist selftest 통과")


def die(msg):
    print("실행 못 함: " + msg, file=sys.stderr)
    sys.exit(2)


def main(a):
    if not a or a[0].startswith("--") or (a[1:] and (len(a) != 3 or a[1] != "--out")):
        die("pinlist.py <프로젝트 폴더 또는 .kicad_sch> [--out 파일]")
    p = Path(a[0])
    if p.is_dir():
        pro = sorted(p.glob("*.kicad_pro"))
        p = pro[0].with_suffix(".kicad_sch") if pro else p / "없음.kicad_sch"
    if not p.is_file():
        die("회로도 없음: %s" % p)
    cli, _ = kpaths.locate("cli")
    if not cli:
        die("kicad-cli 를 찾지 못함 (python kpaths.py)")
    with tempfile.TemporaryDirectory() as d:
        x = os.path.join(d, "n.xml")
        r = subprocess.run([str(cli), "sch", "export", "netlist", "--format", "kicadxml", "-o", x, str(p)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if not os.path.isfile(x):
            die("넷리스트 내보내기 실패: %s" % (r.stderr or r.stdout).strip()[-200:])
        x = Path(x).read_text(encoding="utf-8")
        t, g = table(x), names(x) + orders(x, parts.lcsc_rows) + guards(x) + capfed(x)
    out = Path(a[2]) if a[1:] else p.parent / "review-pins.md"
    out.write_text(t + g, encoding="utf-8")
    print("%s: 부품 %d개" % (out, t.count("\n## ") + t.startswith("## ")) + g)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
