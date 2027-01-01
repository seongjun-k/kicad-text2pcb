# 회로도 읽기 검사: .kicad_sch 를 읽어 사람이 읽기 쉬운지 숫자로 재고 기준과 비교함 (KiCad 없이 파일만 읽음)
# 사용: python schread.py <프로젝트 폴더 또는 최상위 .kicad_sch> [--json]
#       python schread.py --selftest
#   선 묶음 = 이름표 없이 선과 접점으로만 이어진 핀 모음, 전원 넷 = 전원 심볼이 붙었거나 이름이 전원/GND 꼴인 넷
#   기준은 사람이 그린 회로도 12개를 같은 방식으로 재서 정함 (2026-12-31 측정). A = 어기면 다시 그림, B = 경고
#   종료 코드: 0 A 기준 통과, 1 A 기준 어김, 2 실행 못 함
import sys, os, re, json, glob
from bisect import bisect_left, bisect_right
from collections import defaultdict

PAPER = {"A5": (210, 148), "A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841),
         "A": (279, 216), "B": (432, 279), "C": (559, 432), "USLetter": (279, 216), "USLedger": (432, 279)}  # [mm]
POWER = re.compile(r"^(GND|AGND|DGND|PGND|VSS|VEE|VDD|VCC|VBUS|VBAT|VIN|VSYS|VAA|[+-]\d|\+?\d+V|P\d+V|\+\w+)", re.I)
NEAR = 50.8        # [mm] 이 안의 같은 넷 짝은 사람이 96~100% 선으로 이음
BANK = 25.4        # [mm] 이 안에 같은 전원의 커패시터가 있으면 묶을 수 있는 것으로 봄 (임의 값)
A3 = 440 * 300     # [mm2] A3(420x297)와 Tabloid(432x279)까지 통과하는 용지 넓이
LIMITS = {"near_wire_pct": 95, "sig_any_pct": 85, "vertical_label_pct": 5, "decap_bank_pct": 50, "parts_warn": 100, "parts_fail": 150}
TOK = re.compile(r'"((?:[^"\\]|\\.)*)"|([()])|([^\s()"]+)')


# 1. 파일 읽기
def sexp(text):
    root = []
    stack = [root]
    for m in TOK.finditer(text):
        if m[2] == "(":
            n = []
            stack[-1].append(n)
            stack.append(n)
        elif m[2] == ")":
            stack.pop()
        else:
            stack[-1].append(m[1] if m[1] is not None else m[3])
    return root[0]


def kids(n, k):
    return [c for c in n if isinstance(c, list) and c and c[0] == k]


def kid(n, k):
    return next((c for c in n if isinstance(c, list) and c and c[0] == k), None)


def turn(x, y, ang, mirror):
    """기호 좌표(y 위가 +)의 점을 화면 이동량(y 아래가 +)으로 바꾸는 함수. 회전 뒤 반전. mirror 는 None, "x"(위아래), "y"(좌우)"""
    y = -y
    for _ in range(round(ang / 90) % 4):
        x, y = y, -x
    return (x, -y) if mirror == "x" else (-x, y) if mirror == "y" else (x, y)


def lib_pins(sym):
    """lib_symbols 의 기호 하나에서 [(유닛, 모양, 번호, 이름, x, y, 각도)] 를 돌려주는 함수"""
    out = []
    for sub in kids(sym, "symbol"):
        u, b = map(int, sub[1].rsplit("_", 2)[1:])
        for p in kids(sub, "pin"):
            a = kid(p, "at")
            out.append((u, b, kid(p, "number")[1], kid(p, "name")[1], float(a[1]), float(a[2]), float(a[3]) if len(a) > 3 else 0.0))
    return out


def sym_box(sym, unit=1):
    """기호 그림(사각형, 선, 원, 호)을 감싼 상자를 돌려주는 함수(기호 좌표). 그림이 없으면 None. 글자와 핀은 뺌"""
    pts = []
    for sub in kids(sym, "symbol"):
        u, b = map(int, sub[1].rsplit("_", 2)[1:])
        if u not in (0, unit) or b not in (0, 1):
            continue
        for g in sub:
            if isinstance(g, list) and g and g[0] in ("rectangle", "arc", "bezier", "polyline", "circle"):
                q = [(float(p[1]), float(p[2])) for k in ("start", "mid", "end") for p in kids(g, k)] + [(float(p[1]), float(p[2])) for p in kids(kid(g, "pts") or [], "xy")]
                if g[0] == "circle":
                    c, r = kid(g, "center"), float(kid(g, "radius")[1])
                    q = [(float(c[1]) - r, float(c[2]) - r), (float(c[1]) + r, float(c[2]) + r)]
                pts += q
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)) if pts else None


def load(path):
    """시트 파일 하나를 {syms, wires, labels, sheets, junc, paper, size, nc} 로 읽는 함수. syms 의 out = 핀마다 바깥쪽 방향"""
    t = sexp(open(path, encoding="utf-8").read())
    libs = {s[1]: (lib_pins(s), kid(s, "power") is not None, sym_box(s)) for s in kids(kid(t, "lib_symbols") or [], "symbol")}
    pt = lambda n: (round(float(n[1]), 2), round(float(n[2]), 2))
    syms = []
    for s in kids(t, "symbol"):
        name = (kid(s, "lib_name") or [0, kid(s, "lib_id")[1]])[1]
        a, m = kid(s, "at"), kid(s, "mirror")
        unit = int((kid(s, "unit") or [0, 1])[1])
        body = int((kid(s, "body_style") or kid(s, "convert") or [0, 1])[1])
        prop = {p[1]: p[2] for p in kids(s, "property")}
        pins, power, box = libs.get(name, ([], False, None))
        ang, mir = float(a[3]) if len(a) > 3 else 0, m[1] if m else None
        ps, out = {}, {}
        for u, b, n, _, x, y, o in pins:
            if u in (0, unit) and b in (0, body):
                dx, dy = turn(x, y, ang, mir)
                ps[n] = (round(float(a[1]) + dx, 2), round(float(a[2]) + dy, 2))
                q = round(o / 90) % 4  # 핀 각도는 연결점에서 몸체 쪽이라 바깥쪽은 그 반대
                out[n] = turn((-1, 0, 1, 0)[q], (0, -1, 0, 1)[q], ang, mir)
        syms.append(dict(ref=prop.get("Reference", "?"), value=prop.get("Value", ""), pins=ps, out=out, power=power, lib=name,
                         units=len({p[0] for p in pins if p[0]}), at=pt(a), angle=ang, mirror=mir, box=box))
    wires = []
    for w in kids(t, "wire"):
        xy = [pt(p) for p in kids(kid(w, "pts"), "xy")]
        wires += list(zip(xy, xy[1:]))
    labels = [(k, l[1], pt(kid(l, "at")), float((kid(l, "at") + [0])[3])) for k in ("label", "global_label", "hierarchical_label") for l in kids(t, k)]
    sheets = []
    for s in kids(t, "sheet"):
        prop = {p[1]: p[2] for p in kids(s, "property")}
        sheets.append((prop.get("Sheetfile") or prop.get("Sheet file"), [(p[1], pt(kid(p, "at"))) for p in kids(s, "pin")]))
    pp = kid(t, "paper") or [0, "A4"]
    return dict(syms=syms, wires=wires, labels=labels, sheets=sheets, junc=[pt(kid(j, "at")) for j in kids(t, "junction")], paper=pp[1],
                size=(float(pp[2]), float(pp[3])) if pp[1] == "User" else PAPER.get(pp[1], (0, 0)), nc=[pt(kid(n, "at")) for n in kids(t, "no_connect")])


# 2. 선 묶음과 시트 안 넷
class UF(dict):
    def find(self, a):
        self.setdefault(a, a)
        while self[a] != a:
            self[a] = self[self[a]]
            a = self[a]
        return a

    def join(self, a, b):
        self[self.find(a)] = self.find(b)


def on(p, w):
    (x0, y0), (x1, y1) = w
    if not (min(x0, x1) - .01 <= p[0] <= max(x0, x1) + .01 and min(y0, y1) - .01 <= p[1] <= max(y0, y1) + .01):
        return False
    return abs((x1 - x0) * (p[1] - y0) - (y1 - y0) * (p[0] - x0)) < .02 * (abs(x1 - x0) + abs(y1 - y0) + .01)


def join_wires(wires, pts):
    """선 묶음 UF 를 돌려주는 함수. 점 pts 와 선 끝이 다른 선 위에 있으면 이어진 것으로 봄 (KiCad 와 같게 두 선이 가운데에서 만나는 것은 접점이 있을 때만)"""
    uf = UF()
    pts = set(pts) | {p for w in wires for p in w}
    row, col = defaultdict(list), defaultdict(list)
    for x, y in pts:
        row[y].append(x)
        col[x].append(y)
    for d in (row, col):
        for v in d.values():
            v.sort()
    for p in pts:
        uf.find(p)
    for a, b in wires:
        if a[1] == b[1]:
            v, lo, hi = row[a[1]], min(a[0], b[0]), max(a[0], b[0])
            hits = [(x, a[1]) for x in v[bisect_left(v, lo):bisect_right(v, hi)]]
        elif a[0] == b[0]:
            v, lo, hi = col[a[0]], min(a[1], b[1]), max(a[1], b[1])
            hits = [(a[0], y) for y in v[bisect_left(v, lo):bisect_right(v, hi)]]
        else:
            hits = [p for p in pts if on(p, (a, b))]
        for p in hits + [b]:
            uf.join(p, a)
    return uf


def groups(s):
    """점마다 선 묶음(이름표 무시)과 넷(같은 시트의 이름표, 전원 심볼까지 합침) UF 를 돌려주는 함수"""
    pts = {p for y in s["syms"] for p in y["pins"].values()} | {l[2] for l in s["labels"]} | {p for _, ps in s["sheets"] for _, p in ps} | set(s["junc"])
    uf = join_wires(s["wires"], pts)
    net = UF()
    for p in list(uf):
        net.join(p, uf.find(p))
    for _, name, p, _ in s["labels"]:
        net.join(p, ("N", name))
    for y in s["syms"]:
        if y["power"]:
            for p in y["pins"].values():
                net.join(p, ("N", y["value"]))
    return uf, net


# 3. 시트 하나 재기
def analyse(s):
    uf, net = groups(s)
    real = [y for y in s["syms"] if not y["power"] and not y["ref"].startswith("#")]
    pw = set()
    for y in s["syms"]:
        if y["power"] and "PWR_FLAG" not in y["value"]:
            pw |= {net.find(p) for p in y["pins"].values()}
    pw |= {net.find(l[2]) for l in s["labels"] if POWER.match(l[1].lstrip("/"))}
    wired, where = defaultdict(set), defaultdict(list)  # 선 묶음 → 부품 번호, 넷 → [(부품 번호, 핀 자리, 선 묶음)]
    for i, y in enumerate(real):
        for p in y["pins"].values():
            wired[uf.find(p)].add(i)
            where[net.find(p)].append((i, p, uf.find(p)))
    r, far = defaultdict(int), []
    cap = lambda i: real[i]["ref"].startswith("C") and len(real[i]["pins"]) == 2
    rails = defaultdict(list)  # 전원 넷 짝 → 디커플링 자리
    decaps = []
    for i, y in enumerate(real):
        ps = list(y["pins"].values())
        if len(ps) != 2 or y["units"] > 1 or ps[0] == ps[1]:
            continue
        hor = abs(ps[0][0] - ps[1][0]) > abs(ps[0][1] - ps[1][1])
        sig = [p for p in ps if net.find(p) not in pw]
        if len(sig) == 2:
            r["series"] += 1
            r["series_h"] += hor
        elif sig:
            r["shunt"] += 1
            r["shunt_v"] += not hor
        for p in sig:
            o = [(abs(q[0] - p[0]) + abs(q[1] - p[1]), g == uf.find(p)) for j, q, g in where[net.find(p)] if j != i]
            if o and min(o)[0] <= NEAR:
                r["near"] += 1
                if any(x[1] for x in o):
                    r["near_wire"] += 1
                else:
                    far.append(y["ref"])
        if sig:
            r["sig"] += 1
            r["sig_any"] += any(len(wired[uf.find(p)]) > 1 for p in sig)
        elif cap(i):
            decaps.append(i)
            rails[frozenset(net.find(p) for p in ps)].append(ps[0])
    for i in decaps:
        ps = list(real[i]["pins"].values())
        if sum(abs(q[0] - ps[0][0]) + abs(q[1] - ps[0][1]) <= BANK for q in rails[frozenset(net.find(p) for p in ps)]) > 1:  # 가까이에 같은 전원의 짝이 있는 것만(IC 마다 하나씩인 것은 뺌)
            r["decap"] += 1
            r["decap_bank"] += any(sum(map(cap, wired[uf.find(p)])) > 1 for p in ps)
    r["parts"] = len({y["ref"] for y in real if y["pins"]})
    r["labels"] = len(s["labels"])
    r["labels_v"] = sum(l[3] % 180 == 90 for l in s["labels"])
    return dict(r), far


# 4. 보드 전체와 판정
def board(root):
    root = os.path.abspath(root)
    cache, pages = {}, []

    def walk(p):
        if p in pages:  # 여러 번 쓴 시트는 한 번만
            return
        pages.append(p)
        s = load(p)
        cache[p] = (s,) + analyse(s)
        for f, _ in s["sheets"]:
            walk(os.path.normpath(os.path.join(os.path.dirname(p), f)))
    walk(root)
    t = defaultdict(int)
    for _, r, _ in cache.values():
        for k, v in r.items():
            t[k] += v
    q = lambda a, b: round(100 * t[a] / t[b]) if t[b] else None
    return dict(parts=t["parts"], sheets={os.path.basename(p): dict(parts=c[1]["parts"], paper=c[0]["paper"], area=c[0]["size"][0] * c[0]["size"][1]) for p, c in cache.items()},
                near_wire_pct=q("near_wire", "near"), sig_any_pct=q("sig_any", "sig"), series_h_pct=q("series_h", "series"), shunt_v_pct=q("shunt_v", "shunt"),
                vertical_label_pct=q("labels_v", "labels"), decap_bank_pct=q("decap_bank", "decap"), labels=t["labels"],
                far=sorted({x for *_, f in cache.values() for x in f}))


def judge(d):
    """기준을 어긴 항목 [(등급, 글)] 을 돌려주는 함수"""
    out, L = [], LIMITS
    low = lambda k: d[k] is not None and d[k] < L[k]
    if low("near_wire_pct"):
        out.append(("A", "가까운(50.8mm 안) 같은 넷 짝을 선으로 이은 비율 %d%% (기준 %d%% 이상): %s" % (d["near_wire_pct"], L["near_wire_pct"], " ".join(d["far"][:15]))))
    if low("sig_any_pct"):
        out.append(("A", "선으로 이어진 신호 2핀 부품 %d%% (기준 %d%% 이상)" % (d["sig_any_pct"], L["sig_any_pct"])))
    for n, s in d["sheets"].items():
        if s["area"] > A3 and s["parts"]:
            out.append(("A", "%s: 용지 %s (A3 까지. 시트로 나눌 것)" % (n, s["paper"])))
        if s["parts"] > L["parts_warn"]:
            out.append(("A" if s["parts"] > L["parts_fail"] else "B", "%s: 부품 %d개 (%d개까지, %d개 넘으면 실패)" % (n, s["parts"], L["parts_warn"], L["parts_fail"])))
    if d["vertical_label_pct"] is not None and d["vertical_label_pct"] > L["vertical_label_pct"]:
        out.append(("B", "세로 이름표 %d%% (기준 %d%% 이하)" % (d["vertical_label_pct"], L["vertical_label_pct"])))
    if low("decap_bank_pct"):
        out.append(("B", "같은 전원끼리 한 줄로 묶은 디커플링 %d%% (기준 %d%% 이상)" % (d["decap_bank_pct"], L["decap_bank_pct"])))
    return out


def report(root):
    """잰 값과 판정을 출력하고 A 기준을 통과했는지 돌려주는 함수"""
    d = board(root)
    pct = lambda k: "해당 없음" if d[k] is None else "%d%%" % d[k]
    own = [s for s in d["sheets"].values() if s["parts"]]
    print("읽기 검사: 부품 %d개, 시트 %d장(가장 많은 시트 %d개, 용지 %s), 가까운 짝 선 연결 %s, 신호 2핀 부품 선 연결 %s, 세로 이름표 %s, 묶은 디커플링 %s, 직렬 가로 %s, 접지 가지 세로 %s"
          % (d["parts"], len(d["sheets"]), max([s["parts"] for s in own] or [0]), "/".join(sorted({s["paper"] for s in own})), pct("near_wire_pct"), pct("sig_any_pct"),
             pct("vertical_label_pct"), pct("decap_bank_pct"), pct("series_h_pct"), pct("shunt_v_pct")))
    bad = judge(d)
    for g, t in bad:
        print("  읽기 %s: %s" % ("실패" if g == "A" else "경고", t))
    return not any(g == "A" for g, _ in bad)


def selftest():
    assert turn(0, 3.81, 0, None) == (0, -3.81) and turn(0, 3.81, 90, None) == (-3.81, 0) and turn(1, 2, 0, "y") == (-1, -2)
    R = lambda ref, x, y=0: dict(ref=ref, value="", pins={"1": (x, y), "2": (x + 10, y)}, power=False, lib="R", units=1)
    s = dict(syms=[R("R1", 0), R("R2", 20), R("R3", 40)], wires=[((10, 0), (20, 0))], labels=[("label", "A", (30, 0), 90.), ("label", "A", (40, 0), 0.)], sheets=[], junc=[], nc=[])
    r, far = analyse(s)  # R1-R2 는 선, R2-R3 는 이름표로 이어짐
    assert (r["near"], r["near_wire"], r["sig"], r["sig_any"], r["series_h"], r["labels_v"]) == (4, 2, 3, 2, 3, 1) and far == ["R2", "R3"], (r, far)
    # 가운데에서 가로지르는 선은 접점이 있을 때만 이어짐, 끝이 닿으면 이어짐
    cross = [((0, 0), (10, 0)), ((5, -5), (5, 5))]
    f = lambda w, p=(): (lambda u: u.find((0, 0)) == u.find((5, 5)))(join_wires(w, p))
    assert not f(cross) and f(cross, [(5, 0)]) and f([((0, 0), (10, 0)), ((5, 0), (5, 5))])
    # 디커플링: 같은 전원 둘은 묶음 판정 대상, 혼자인 전원은 뺌
    P = lambda v, x, y: dict(ref="#PWR1", value=v, pins={"1": (x, y)}, power=True, lib=v, units=1)
    s = dict(syms=[R("C1", 0), R("C2", 0, 20), R("C3", 0, 40), P("+3V3", 0, 0), P("GND", 10, 0), P("+3V3", 0, 20), P("GND", 10, 20), P("+5V", 0, 40), P("GND", 10, 40)],
             wires=[((0, 0), (0, 20))], labels=[], sheets=[], junc=[], nc=[])
    r, _ = analyse(s)
    assert (r["decap"], r["decap_bank"]) == (2, 2) and "sig" not in r, r
    ok = dict(near_wire_pct=99, sig_any_pct=90, vertical_label_pct=0, decap_bank_pct=None, far=[], sheets={"a": dict(parts=90, paper="A3", area=420 * 297)})
    assert judge(ok) == []
    assert [g for g, _ in judge(dict(ok, near_wire_pct=10, vertical_label_pct=40, sheets={"a": dict(parts=160, paper="A0", area=1189 * 841)}))] == ["A", "A", "A", "B"]
    print("schread selftest 통과")


def main(a):
    p = a[0] if a and not a[0].startswith("--") else ""
    if os.path.isdir(p):
        p = os.path.splitext((glob.glob(os.path.join(p, "*.kicad_pro")) or [""])[0])[0] + ".kicad_sch"
    if not os.path.isfile(p):
        print("실행 못 함: 회로도 없음 %s\n사용: python schread.py <프로젝트 폴더 또는 .kicad_sch> [--json]" % p, file=sys.stderr)
        return 2
    if "--json" in a:
        d = board(p)
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return int(any(g == "A" for g, _ in judge(d)))
    return 0 if report(p) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
