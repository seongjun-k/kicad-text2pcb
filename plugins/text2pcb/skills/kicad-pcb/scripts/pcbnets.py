# 회로도를 시트로 나눈 뒤 배선된 PCB 의 넷 이름을 새 이름으로 맞춤: 선, 비아, 존은 그대로 두고 이름만 바꿈
# 사용: python pcbnets.py <프로젝트 폴더 또는 .kicad_pcb> [--dry-run]
#       python pcbnets.py --selftest
#   회로도 넷리스트의 핀마다 새 이름을 얻고, 보드에서 같은 부품 같은 패드에 적힌 옛 이름과 짝지음(/B1_1 → /RF/B1_1).
#   풋프린트의 회로도 연결(path, sheetname, sheetfile)도 새 시트로 고치므로 pcb update 가 부품을 새로 놓지 않음.
#   .kicad_pro 넷 클래스, .kicad_dru, current.json, widths.json, design-rules.json 에 적힌 옛 이름도 바꿈
#   옛 넷 하나가 새 넷 둘로 갈라지거나 둘이 하나로 합쳐지면 연결이 달라진 것이라 아무것도 바꾸지 않음. 덮어쓰기 전 .bak 저장
#   종료 코드: 0 바꿈 또는 바꿀 것 없음, 1 연결이 달라 바꾸지 않음, 2 실행 못 함(보드 없음, KiCad 에서 열려 있음, 넷리스트 실패)
import sys, os, re, glob, json, shutil, fnmatch, subprocess, tempfile
from collections import defaultdict
import kpaths, schread

SIDE = ("current.json", "widths.json", "design-rules.json")  # 넷 이름을 적어 두는 프로젝트 파일
NET = re.compile(r'\((net|net_name)( \d+)? "((?:[^"\\]|\\.)*)"\)')


def new_names(text):
    """넷리스트(kicadsexpr) 글에서 {(ref, 핀): 넷} 과 {ref: (path, sheetname, sheetfile)} 를 돌려주는 함수. XML 형식은 이름의 {slash} 를 / 로 풀어 보드 글과 달라짐"""
    t, val = schread.sexp(text), lambda n, k: (schread.kid(n, k) or [0, ""])[1]
    pins, comps = {}, {}
    for n in schread.kids(schread.kid(t, "nets"), "net"):
        for q in schread.kids(n, "node"):
            pins[val(q, "ref"), val(q, "pin")] = val(n, "name")
    for c in schread.kids(schread.kid(t, "components"), "comp"):
        sp, prop = schread.kid(c, "sheetpath"), {val(p, "name"): val(p, "value") for p in schread.kids(c, "property")}
        if sp:
            comps[val(c, "ref")] = (val(sp, "tstamps") + val(c, "tstamps"), val(sp, "names"), prop.get("Sheetfile", ""))
    return pins, comps


def pair(board, pins):
    """보드 글과 새 핀 이름으로 {옛 넷: 새 넷}, 갈라지거나 합쳐진 곳 목록을 돌려주는 함수"""
    old = defaultdict(lambda: defaultdict(list))
    for f in schread.kids(schread.sexp(board), "footprint"):
        ref = next((p[2] for p in schread.kids(f, "property") if p[1] == "Reference"), "")
        for p in schread.kids(f, "pad"):
            net = schread.kid(p, "net")
            if net and (ref, p[1]) in pins:
                old[net[-1]][pins[ref, p[1]]].append("%s.%s" % (ref, p[1]))
    bad = ["%s 가 갈라짐: %s" % (o, ", ".join("%s(%s)" % (n, " ".join(sorted(set(v))[:3])) for n, v in ns.items())) for o, ns in old.items() if len(ns) > 1]
    ren = {o: next(iter(ns)) for o, ns in old.items() if len(ns) == 1}
    back = defaultdict(list)
    for o, n in ren.items():
        back[n].append(o)
    return ren, bad + ["%s 로 합쳐짐: %s" % (n, ", ".join(os_)) for n, os_ in back.items() if len(os_) > 1]


def board_text(s, ren, comps):
    """보드 글의 넷 이름과 풋프린트의 회로도 연결을 바꾼 글을 돌려주는 함수"""
    s = NET.sub(lambda m: '(%s%s "%s")' % (m[1], m[2] or "", ren.get(m[3], m[3])), s)

    def foot(m):
        ref = re.search(r'\(property "Reference" "([^"]*)"', m[0])
        c = comps.get(ref[1]) if ref else None
        if not c:
            return m[0]
        t = m[0]
        for k, v in zip(("path", "sheetname", "sheetfile"), c):
            t = re.sub(r'\n(\t+)\(%s "[^"]*"\)' % k, lambda a: '\n%s(%s "%s")' % (a[1], k, v), t, count=1)
        return t
    return re.sub(r'\n\t\(footprint "(?:.*?)\n\t\)(?=\n)', foot, s, flags=re.S)


def side_text(s, ren):
    """설정 파일 글에서 따옴표, |, : 로 둘러싸인 옛 넷 이름을 바꾼 글을 돌려주는 함수"""
    ch = {o: n for o, n in ren.items() if o != n and o.startswith("/")}
    if not ch:
        return s
    names = "|".join(re.escape(o) for o in sorted(ch, key=len, reverse=True))
    return re.sub(r"""(?<=["'|])(%s)(?=["'|:])""" % names, lambda m: ch[m[1]], s)


def lost_patterns(pro, ren):
    """넷 클래스의 * 패턴 중 이름이 바뀌어 더는 안 맞는 (패턴, 넷 목록) 을 돌려주는 함수"""
    pats = [p["pattern"] for p in json.loads(pro).get("net_settings", {}).get("netclass_patterns") or []]
    out = []
    for p in pats:
        gone = sorted(o for o, n in ren.items() if ("*" in p or "?" in p) and fnmatch.fnmatchcase(o, p) and not any(fnmatch.fnmatchcase(n, q) for q in pats))
        if gone:
            out.append((p, gone))
    return out


def selftest():
    net = ('(export (components (comp (ref "R1") (property (name "Sheetname") (value "RF")) (property (name "Sheetfile") (value "RF.kicad_sch")) (sheetpath (names "/RF/") (tstamps "/aa/")) (tstamps "bb")))'
           '(nets (net (code "1") (name "/RF/B1") (node (ref "R1") (pin "1"))) (net (code "2") (name "GND") (node (ref "R1") (pin "2")))))')
    pins, comps = new_names(net)
    b = ('(kicad_pcb\n\t(footprint "R"\n\t\t(property "Reference" "R1")\n\t\t(path "/bb")\n\t\t(sheetname "/")\n\t\t(sheetfile "x.kicad_sch")\n\t\t(pad "1" smd\n\t\t\t(net "/B1")\n\t\t)\n\t\t(pad "2" smd\n\t\t\t(net "GND")\n\t\t)\n\t)\n'
         '\t(segment\n\t\t(net "/B1")\n\t)\n\t(zone\n\t\t(net 3 "/B1")\n\t\t(net_name "/B1")\n\t)\n)\n')
    ren, bad = pair(b, pins)
    assert ren == {"/B1": "/RF/B1", "GND": "GND"} and not bad
    t = board_text(b, ren, comps)
    assert t.count('"/RF/B1"') == 4 and '(net 3 "/RF/B1")' in t and '(path "/aa/bb")' in t and '(sheetname "/RF/")' in t and '(sheetfile "RF.kicad_sch")' in t, t
    assert board_text(t, pair(t, pins)[0], comps) == t                                  # 다시 돌려도 그대로
    assert "갈라짐" in pair(b.replace('"GND"', '"/B1"'), pins)[1][0]
    assert "합쳐짐" in pair(b, {("R1", "1"): "X", ("R1", "2"): "X"})[1][0]
    assert side_text('{"path": ["/B1:R1:R2:1", "/B12:R1:R2:1"], "w": {"/B1|/C": 1}}', ren) == '{"path": ["/RF/B1:R1:R2:1", "/B12:R1:R2:1"], "w": {"/RF/B1|/C": 1}}'
    assert side_text("A.NetName == '/B1'", ren) == "A.NetName == '/RF/B1'"
    pro = '{"net_settings": {"netclass_patterns": [{"pattern": "/B*", "netclass": "P"}, {"pattern": "GND", "netclass": "P"}]}}'
    assert lost_patterns(pro, ren) == [("/B*", ["/B1"])]
    print("pcbnets selftest 통과")


def main(a):
    die = lambda m: print("실행 못 함: " + m, file=sys.stderr) or 2
    p = a[0] if a and not a[0].startswith("--") else ""
    if os.path.isdir(p):
        p = os.path.splitext((glob.glob(os.path.join(p, "*.kicad_pro")) or ["없음"])[0])[0] + ".kicad_pcb"
    base = os.path.splitext(p)[0]
    here = os.path.dirname(os.path.abspath(p))
    if not os.path.isfile(p) or not os.path.isfile(base + ".kicad_sch"):
        return die("보드나 회로도 없음: %s" % (p or "python pcbnets.py <프로젝트 폴더> [--dry-run]"))
    if os.path.exists(os.path.join(here, "~%s.lck" % os.path.basename(p))):
        return die("보드가 KiCad 에서 열려 있음. 저장하고 닫은 뒤 다시 실행")
    with tempfile.TemporaryDirectory() as d:
        x = os.path.join(d, "n.net")
        r = subprocess.run([kpaths.cli(), "sch", "export", "netlist", "--format", "kicadsexpr", "-o", x, base + ".kicad_sch"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if not os.path.isfile(x):
            return die("넷리스트 내보내기 실패: %s" % (r.stderr or r.stdout).strip()[-200:])
        pins, comps = new_names(open(x, encoding="utf-8").read())
    read = lambda f: open(f, encoding="utf-8", newline="").read()
    s = read(p)
    ren, bad = pair(s, pins)
    if bad:
        print("회로도와 보드의 연결이 달라 바꾸지 않음 (회로도를 먼저 맞출 것):\n  " + "\n  ".join(bad))
        return 1
    out = {p: board_text(s, ren, comps)}
    for f in [base + ".kicad_pro", base + ".kicad_dru"] + [os.path.join(here, n) for n in SIDE]:
        if os.path.isfile(f):
            out[f] = side_text(read(f), ren)
    ch = sorted((o, n) for o, n in ren.items() if o != n)
    print("넷 %d개 중 이름이 바뀌는 것 %d개%s" % (len(ren), len(ch), ": " + ", ".join("%s → %s" % t for t in ch[:6]) + (" ..." if len(ch) > 6 else "") if ch else ""))
    for q, gone in lost_patterns(read(base + ".kicad_pro"), ren) if os.path.isfile(base + ".kicad_pro") else []:
        print("  넷 클래스 패턴 %s 이 더는 안 맞는 넷: %s ('*%s' 처럼 앞에 * 를 붙인 패턴을 더할 것)" % (q, ", ".join(gone[:5]), q))
    for f, t in out.items():
        if t != read(f):
            if "--dry-run" not in a:
                shutil.copy(f, f + ".bak")
                with open(f, "w", encoding="utf-8", newline="") as fh:
                    fh.write(t)
            print("  %s: %s" % ("바꿀 파일" if "--dry-run" in a else "저장", os.path.basename(f)))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
