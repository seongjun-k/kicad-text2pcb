# 똑같은 회로 여러 벌(ESC 4개, 스테퍼 4축, ADC 채널) 중 한 벌의 배치와 배선을 나머지 벌에 복제 (닫힌 보드 파일, KiCad 내장 python)
# 사용: "$KPY" replicate.py <board.kicad_pcb> --src REF,REF,... --anchor U11 --to U21[=x,y,각도] [--to U31 ...] [--pair C101=C201 ...] [--dry-run]
#       "$KPY" replicate.py --selftest        (pcbnew 없이 도는 자체 점검)
#   --src     다 만든 벌의 부품 전체 (정규식 하나도 됨: '/^[CRQ]1\d\d$|^U1[12]$/'). --anchor 는 그중 기준 부품
#   --to      다른 벌에서 기준 부품과 같은 구실을 하는 부품. 자리를 안 적으면 지금 자리와 각도를 그대로 씀 [mm, 도]
#   --pair    짝을 직접 지정. 안 적으면 기준 부품에서 넷을 따라가며 찾고, 넷만으로 못 가리는 부품(전원과 GND 만 닿는 커패시터)은
#             이미 찾은 짝의 번호 차이(R101→R201)로 정해 "번호로 정한 짝" 에 출력
#   복제하는 것: 부품 자리와 각도와 면, 그 벌 안에서 끝나는 넷의 선과 비아와 존 전부, 밖으로 나가는 넷(전원, GND, 신호)은 부품 둘레 NEAR 안의 것
#   받는 벌은 같은 기준으로 옛 선과 비아와 존을 먼저 지움. 배치만 된 상태에서도, 다시 고친 뒤 또 실행해도 됨
#   끝에 존을 다시 채우고, 옮긴 부품과 코트야드가 겹치는 다른 부품을 알림. 저장 전 파일은 X.kicad_pcb.bak
# 종료 코드: 0 복제함 / 2 실행 못 함(회로가 서로 다름, 짝을 못 찾음, 사용법 오류). 2 면 보드를 바꾸지 않음
import sys, os, re, math, shutil
import kpaths
from collections import Counter

try:
    import pcbnew
except ImportError:  # --selftest 는 pcbnew 없이 돎
    pcbnew = None

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
NEAR = 1.5  # [mm] 밖으로 나가는 넷의 선과 비아를 그 벌 것으로 보는 부품 코트야드 둘레 거리 (임의 값, 이웃 벌 비아가 섞이면 줄임)


# 1. 순수 계산
def split(ref):
    m = re.match(r"(.*?)(\d+)$", ref)
    return (m.group(1), int(m.group(2))) if m else (ref, 0)


def match(parts, src, anchor, target, pairs=(), used=()):
    # 1-1. src 부품마다 짝을 찾는 함수. parts = {ref: (종류, {패드: 넷})} → ({src: 짝}, {src 넷: 짝 넷}, [번호로 정한 짝]). 못 찾으면 ValueError
    m, nm, guess, taken = {}, {}, [], set(used) | set(src)

    def put(a, c):
        if c not in parts or c in taken:
            raise ValueError("%s 의 짝 %s: 보드에 없거나 이미 다른 부품의 짝" % (a, c))
        if parts[a][0] != parts[c][0] or set(parts[a][1]) != set(parts[c][1]):
            raise ValueError("%s 와 %s 는 풋프린트나 값이 다름" % (a, c))
        for p, n in parts[a][1].items():
            if n and nm.setdefault(n, parts[c][1][p]) != parts[c][1][p]:
                raise ValueError("회로가 다름: %s:%s 는 %s 인데 %s:%s 는 %s (넷 %s 의 짝은 %s)"
                                 % (a, p, n, c, p, parts[c][1][p], n, nm[n]))
        m[a] = c; taken.add(c)

    put(anchor, target)
    for a, c in pairs:
        if a not in m:
            put(a, c)
    fits = lambda a, c: parts[a][0] == parts[c][0] and set(parts[a][1]) == set(parts[c][1]) and \
        all(nm.get(n, parts[c][1][p]) == parts[c][1][p] for p, n in parts[a][1].items() if n)
    while len(m) < len(src):
        todo = sorted((a for a in src if a not in m), key=split)
        cand = {a: [c for c in parts if c not in taken and fits(a, c)] for a in todo}
        none = [a for a in todo if not cand[a]]
        if none:
            raise ValueError("짝을 못 찾은 부품: %s (--pair 로 지정하거나 --src 에서 뺌)" % ", ".join(none))
        known = {a: any(n in nm for n in parts[a][1].values()) for a in todo}
        one = [a for a in todo if known[a] and len(cand[a]) == 1]
        if one:
            put(one[0], cand[one[0]][0])
            continue
        # 넷만으로 하나로 정해지지 않음: 같은 글자 머리의 번호 차이, 없으면 전체에서 가장 흔한 차이를 따름
        diff = Counter(split(c)[1] - split(a)[1] for a, c in m.items() if split(a)[0] == split(c)[0] and a != anchor)
        a = min(todo, key=lambda r: (not known[r], len(cand[r]), split(r)))
        c = max(cand[a], key=lambda r: (split(r)[0] == split(a)[0], diff[split(r)[1] - split(a)[1]], -abs(split(r)[1] - split(a)[1])))
        put(a, c); guess.append("%s=%s" % (a, c))
    return m, nm, guess


def turn(p, a0, a1, deg):
    # 1-2. 점 p 를 a0 둘레로 deg 도(화면 반시계) 돌리고 a1 로 옮긴 점을 돌려주는 함수 (y 는 아래가 +)
    t = math.radians(deg); x, y = p[0] - a0[0], p[1] - a0[1]
    return (a1[0] + x * math.cos(t) + y * math.sin(t), a1[1] - x * math.sin(t) + y * math.cos(t))


def local_nets(parts, refs):
    # 1-3. 모든 패드가 refs 안에 있는 넷(패드 둘 이상)
    n_all = Counter(n for _, pads in parts.values() for n in set(pads.values()) if n)
    n_in = Counter(n for r in refs for n in set(parts[r][1].values()) if n)
    return {n for n in n_in if n_in[n] == n_all[n]}


def near(p, boxes, d):
    return any(b[0] - d <= p[0] <= b[2] + d and b[1] - d <= p[1] <= b[3] + d for b in boxes)


def selftest():
    kind = lambda r: "IC" if r[0] == "U" else r[0]
    parts = {}
    for k in "123":  # 벌마다 IC, 신호 저항 2개(값 같음), 전원 커패시터 2개. 넷 이름 규칙은 일부러 다르게
        parts.update({"U" + k: ("IC", {"1": "V", "2": "G", "3": "A" + k, "4": "B" + k}), "R%s1" % k: ("R", {"1": "A" + k, "2": "OUT" + k}),
                      "R%s2" % k: ("R", {"1": "B" + k, "2": "OUT" + k}), "C%s1" % k: ("C", {"1": "V", "2": "G"}), "C%s2" % k: ("C", {"1": "V", "2": "G"})})
    parts["J1"] = ("J", {"1": "OUT1", "2": "OUT2", "3": "OUT3", "4": "V", "5": "G"})
    src = ["U1", "R11", "R12", "C11", "C12"]
    m, nm, guess = match(parts, src, "U1", "U2")
    assert m == {"U1": "U2", "R11": "R21", "R12": "R22", "C11": "C21", "C12": "C22"} and nm["OUT1"] == "OUT2" and nm["V"] == "V", m
    assert guess == ["C11=C21", "C12=C22"], guess
    assert match(parts, src, "U1", "U3", used=m.values())[0]["C12"] == "C32"
    assert match(parts, src, "U1", "U2", [("C11", "C22")])[0]["C11"] == "C22"
    assert local_nets(parts, src) == {"A1", "B1"}
    bad = dict(parts, R22=("R", {"1": "G", "2": "OUT2"}))
    for q, t in ((bad, "U2"), (parts, "J1"), (parts, "U9")):
        try:
            match(q, src, "U1", t)
            assert False
        except ValueError:
            pass
    r = lambda p: (round(p[0], 6), round(p[1], 6))
    assert r(turn((11, 10), (10, 10), (50, 50), 90)) == (50, 49) and r(turn((10, 12), (10, 10), (0, 0), 180)) == (0, -2)  # 반시계 90도: 오른쪽 → 위
    assert near((5.5, 0), [(0, -1, 5, 1)], 1) and not near((7, 0), [(0, -1, 5, 1)], 1)
    print("selftest 통과")


# 2. 보드 작업
def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def xy(v):
    return pcbnew.ToMM(v.x), pcbnew.ToMM(v.y)


def belongs(b, parts, refs, F):
    # 2-1. 한 벌에 딸린 선, 비아, 존을 돌려주는 함수: 안에서 끝나는 넷은 전부, 나머지 넷은 양 끝이 부품 둘레 NEAR 안인 것(존은 모든 꼭짓점)
    from layout import court
    boxes, loc = [court(F[r]) for r in refs], local_nets(parts, refs)
    nets = {n for r in refs for n in parts[r][1].values() if n}
    out = []
    for t in b.GetTracks():
        n = t.GetNetname()
        if n in loc or n in nets and near(xy(t.GetStart()), boxes, NEAR) and near(xy(t.GetEnd()), boxes, NEAR):
            out.append(t)
    for z in b.Zones():
        o = z.Outline().COutline(0)
        pts = [xy(o.CPoint(i)) for i in range(o.PointCount())]
        n = z.GetNetname()
        if n in loc or (n in nets or z.GetIsRuleArea()) and all(near(p, boxes, NEAR) for p in pts):
            out.append(z)
    return out


def main(argv):
    opt = lambda k: [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == k]
    if not argv or argv[0].startswith("--") or not (opt("--src") and opt("--anchor") and opt("--to")):
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    if pcbnew is None:
        die("pcbnew 를 불러올 수 없음. KiCad 내장 python 으로 실행(kpaths.py 출력의 python 줄)")
    path = argv[0]
    if not os.path.isfile(path):
        die("보드 파일 없음: %s" % path)
    kpaths.quiet()
    b = pcbnew.LoadBoard(path)
    F = {f.GetReference(): f for f in b.GetFootprints()}
    # 값은 저항, 커패시터, 인덕터만 비교 (커넥터 값은 M1A, M2A 처럼 벌마다 이름이 다름)
    parts = {r: ((f.GetFPIDAsString(), f.GetValue() if split(r)[0] in ("R", "C", "L") else ""),
                 {p.GetNumber(): p.GetNetname() if not p.GetNetname().startswith("unconnected-") else "" for p in f.Pads() if p.GetNumber()}) for r, f in F.items()}
    s, anchor = opt("--src")[0], opt("--anchor")[0]
    src = sorted((r for r in F if re.search(s[1:-1], r)), key=split) if s[0] == "/" and s[-1] == "/" else [r for r in s.split(",") if r]
    miss = [r for r in src + [anchor] if r not in F]
    if miss or anchor not in src:
        die("--src 에 없는 부품: %s" % ", ".join(miss or [anchor]))
    pairs = [tuple(p.split("=", 1)) for p in opt("--pair")]
    if pairs and len(opt("--to")) > 1 or any(len(p) != 2 or p[0] not in src for p in pairs):
        die("--pair 는 --src 부품=짝 형식이고, --to 하나일 때만 씀(벌마다 따로 실행)")
    jobs, used = [], set()
    A = F[anchor]
    try:
        for t in opt("--to"):
            ref, _, pose = t.partition("=")
            m, nm, guess = match(parts, src, anchor, ref, pairs, used)
            used |= set(m.values())
            x, y, ang = map(float, pose.split(",")) if pose else (*xy(F[ref].GetPosition()), F[ref].GetOrientationDegrees())
            rot = (ang - A.GetOrientationDegrees()) % 360
            jobs.append((ref, m, nm, guess, (x, y), rot))
    except ValueError as ex:
        die("실행 못 함(보드 그대로): %s" % ex)

    items = belongs(b, parts, src, F)
    a0 = xy(A.GetPosition())
    for ref, m, nm, guess, a1, rot in jobs:
        print("%s → %s: 부품 %d개, 회전 %g도, 기준 자리 (%g, %g)%s" % (anchor, ref, len(m), rot, a1[0], a1[1], "\n  번호로 정한 짝: " + " ".join(guess) if guess else ""))
    if "--dry-run" in argv:
        return 0
    gone = {i.m_Uuid.AsString(): i for _, m, *_ in jobs for i in belongs(b, parts, list(m.values()), F)}
    keep = {i.m_Uuid.AsString() for i in items}  # 두 벌이 맞닿은 곳의 비아는 원본 쪽 것으로 남김
    for k, i in gone.items():
        if k not in keep:
            b.Delete(i)
    n = 0
    for ref, m, nm, guess, a1, rot in jobs:
        for a, c in m.items():
            f, g = F[a], F[c]
            if f.IsFlipped() != g.IsFlipped():
                g.Flip(g.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
            x, y = turn(xy(f.GetPosition()), a0, a1, rot)
            g.SetOrientationDegrees((f.GetOrientationDegrees() + rot) % 360)
            g.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
        for i in items:
            d = i.Duplicate().Cast()
            d.Rotate(A.GetPosition(), pcbnew.EDA_ANGLE(rot, pcbnew.DEGREES_T))
            d.Move(pcbnew.VECTOR2I(pcbnew.FromMM(a1[0]) - A.GetPosition().x, pcbnew.FromMM(a1[1]) - A.GetPosition().y))
            if i.GetNetname():
                d.SetNet(b.FindNet(nm[i.GetNetname()]))
            b.Add(d); n += 1
    b.BuildConnectivity()
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    from layout import court, hit
    moved = {c for _, m, *_ in jobs for c in m.values()}
    C = {r: court(f) for r, f in F.items()}
    over = sorted({(min(r, q), max(r, q)) for r in moved for q in F if q != r and F[q].IsFlipped() == F[r].IsFlipped() and hit(C[r], C[q])})
    shutil.copy2(path, path + ".bak")
    pcbnew.SaveBoard(path, b)
    print("복제: 원본 선/비아/존 %d개 → %d개, 받는 벌의 옛 것 %d개 지움 (이전 파일: %s.bak)" % (len(items), n, len(set(gone) - keep), os.path.basename(path)))
    if over:
        print("코트야드가 겹치는 쌍 %d개 (다른 부품을 비키거나 --to 자리를 바꿔 다시 실행): %s" % (len(over), " ".join("%s-%s" % p for p in over[:20])))
    print("다음: layout.py check → drc.py. 벌 밖으로 나가는 넷은 routegen.py 로 이음")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    else:
        rc = main(sys.argv[1:])
        sys.stdout.flush()
        os._exit(rc)  # pcbnew 객체 정리 중 충돌로 종료 코드가 바뀌는 것을 막음
