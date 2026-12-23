# 검토용 핀 연결표: 회로도의 부품마다 값, 풋프린트, 품번과 핀 번호 [핀 이름] 종류 -> 넷 을 한 파일로 뽑음
# 사용: python pinlist.py <프로젝트 폴더 또는 .kicad_sch> [--out review-pins.md]
#       python pinlist.py --selftest
# 종료 코드: 0 만듦 / 2 실행 못 함 (kicad-cli 없음, 회로도 없음, 내보내기 실패)
import sys, os, re, subprocess, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
import kpaths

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
        out.append("\n## %s %s | %s" % (c.get("ref"), c.findtext("value"), c.findtext("footprint")))
        out.append(" ".join("%s=%s" % (k, f[k]) for k in FIELDS if f.get(k)))
        out += ["- %s [%s] %s -> %s" % p for p in sorted(pins.get(c.get("ref"), []), key=lambda p: key(p[0]))]
    return "\n".join(x for x in out if x) + "\n"


def selftest():
    xml = """<export><components><comp ref="U10"><value>B</value><footprint>L:B</footprint></comp>
      <comp ref="U2"><value>PHY</value><footprint>L:QFN</footprint><fields><field name="MPN">LAN8720A</field><field name="X">y</field></fields></comp></components>
      <nets><net name="/MDIO"><node ref="U2" pin="12" pinfunction="MDIO" pintype="bidirectional"/><node ref="U10" pin="1"/></net>
      <net name="GND"><node ref="U2" pin="2" pinfunction="VSS" pintype="power_in"/></net></nets></export>"""
    t = table(xml)
    assert t.index("## U2 PHY | L:QFN") < t.index("## U10"), t                      # 번호 순서
    assert "MPN=LAN8720A" in t and "X=y" not in t                                   # 정해 둔 필드 외에는 뺌
    assert t.index("- 2 [VSS] power_in -> GND") < t.index("- 12 [MDIO] bidirectional -> /MDIO"), t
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
        t = table(Path(x).read_text(encoding="utf-8"))
    out = Path(a[2]) if a[1:] else p.parent / "review-pins.md"
    out.write_text(t, encoding="utf-8")
    print("%s: 부품 %d개" % (out, t.count("\n## ") + t.startswith("## ")))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
