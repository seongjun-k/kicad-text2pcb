# 배치가 끝난 닫힌 보드에서 안 이어진 연결마다 45° 경로 후보를 만들어 plan.json(route.py 형식) 초안으로 저장
# 사용: "$KPY" routegen.py <board.kicad_pcb> [--out plan.json] [--nets 정규식] [--skip 정규식] [--layer F.Cu] [--width 0.2]
#       python routegen.py --selftest                                       (후보 생성·충돌 판정·차동쌍 판별 자체 점검, pcbnew 불필요)
#   --out    저장할 plan 경로 (기본: 보드 폴더의 plan.json)
#   --nets   이 정규식(전체 일치)에 맞는 넷만. 주면 기본 제외(존 넷·차동쌍)를 적용하지 않음
#   --skip   이 정규식(전체 일치)에 맞는 넷은 제외
#   --layer  이 층에만 그림. 없으면 두 패드에 공통인 구리 층을 F.Cu → B.Cu → 나머지 순으로 시도
#   --width  모든 경로 폭 [mm]. 없으면 그 넷의 넷클래스 폭
# 기본 제외: 구리 존이 있는 넷(존으로 이어짐), 차동쌍(이름 끝이 +/-, _P/_N, DP/DN 로 짝지어진 넷. 길이 맞춰 따로 그림)
# 연결: 넷마다 이미 이어진 패드 덩어리를 묶고, 덩어리 사이를 최소 신장 트리로 잇는다(패드 중심 → 패드 중심). 짧은 연결부터 그림
# 후보(앞에서부터 시도): 직선 → 한 번 꺾임(대각선 먼저, 직선 먼저) → 두 번 꺾임(직선-대각선-직선 등) → 직선 우회(옆으로 비켜 감)
#   → 그래도 막히면 양 끝에 탈출 직선(8방향 1·2mm)을 붙인 조합을 길이 짧은 순으로
#   모든 세그먼트는 45° 배수, 꺾임은 45° 이하(route.py 검사와 같은 규칙)
# 충돌: 다른 넷의 패드·트랙·비아와 이번에 만든 경로(같은 층끼리, 관통 패드·비아는 모든 층), 트랙 금지 룰 영역, 보드 외곽 간격
#   간격 = 보드 최소 간격과 넷클래스 간격 중 큰 값 (route.py 와 같음). 통과하는 첫 후보를 채택
# 보드 파일은 고치지 않는다(삽입은 route.py). 못 만든 연결은 손으로 그리거나 다른 층·비아로 처리
# 종료 코드: 0 모두 생성 / 1 일부 못 만듦 / 2 실행 못 함
import sys, os, json, math, re
from route import seg_seg, plan_gaps, angle_check, die, show

SPLITS = (0.5, 0.25, 0.75)   # 두 번 꺾임 경로에서 첫 직선이 차지하는 비율 후보
DETOURS = (0.5, 1.0, 2.0)    # 직선 우회 때 옆으로 비키는 거리 [mm] (임의 값, 보드 밀도 보고 조정 필요)
ESCAPES = (1.0, 2.0)         # 끝점 탈출 직선 길이 [mm] (임의 값, 패드 크기 보고 조정 필요)
DIRS8 = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
EPS = 1e-6                   # 길이 0 판정 [mm]
DIFF_SUFFIX = (("+", "-"), ("_P", "_N"), ("DP", "DN"))


# 1. 후보 경로 생성 (순수 파이썬, 단위 mm)
def clean(pts):
    # 1-1. 길이 0 세그먼트와 일직선 위 중간점을 지우고 좌표를 0.1um 로 반올림하는 함수
    out = []
    for p in pts:
        p = (round(p[0], 4), round(p[1], 4))
        if out and math.dist(out[-1], p) < EPS:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if abs((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) < EPS and (bx - ax) * (p[0] - bx) + (by - ay) * (p[1] - by) > 0:
                out[-1] = p
                continue
        out.append(p)
    return out


def walk(a, moves):
    # 1-2. 시작점 a 에서 (방향 단위벡터, 축 방향 길이) 이동을 차례로 밟아 꼭짓점 목록을 만드는 함수
    pts = [a]
    for (ux, uy), n in moves:
        x, y = pts[-1]
        pts.append((x + ux * n, y + uy * n))
    return pts


def candidates(a, b):
    # 1-3. a → b 45° 경로 후보를 단순한 것부터 돌려주는 함수 (끝점은 정확히 b)
    dx, dy = b[0] - a[0], b[1] - a[1]
    ex, ey = abs(dx), abs(dy)
    sx, sy = math.copysign(1, dx), math.copysign(1, dy)
    H, V, D = (sx, 0), (0, sy), (sx, sy)
    m, r = min(ex, ey), abs(ex - ey)
    L, S = (H, V) if ex >= ey else (V, H)   # L: 남는 길이를 가는 축, S: 짧은 축
    out = []
    if m < EPS or r < EPS:
        out.append([a, b])
        if m < EPS:                        # 수평·수직 직선은 양옆으로 비켜 가는 우회
            u = H if ex >= ey else V
            for side in (1, -1):
                n = (-u[1] * side, u[0] * side)          # u 의 수직 방향
                for o in DETOURS:
                    if 2 * o < r:
                        d1, d2 = (u[0] + n[0], u[1] + n[1]), (u[0] - n[0], u[1] - n[1])
                        out.append(walk(a, [(d1, o), (u, r - 2 * o), (d2, o)]))
        else:                               # 순수 대각선은 직선-대각선-직선으로 비켜 가는 우회
            for o in DETOURS:
                if o < m:
                    out.append(walk(a, [(H, o), (D, m - o), (V, o)]))
                    out.append(walk(a, [(V, o), (D, m - o), (H, o)]))
    else:
        out.append(walk(a, [(D, m), (L, r)]))
        out.append(walk(a, [(L, r), (D, m)]))
        for f in SPLITS:
            out.append(walk(a, [(L, r * f), (D, m), (L, r * (1 - f))]))
        for f in SPLITS:
            out.append(walk(a, [(S, m * f), (D, m * (1 - f)), (L, r + m * f)]))
            out.append(walk(a, [(L, r + m * f), (D, m * (1 - f)), (S, m * f)]))
        out.append(walk(a, [(D, m / 2), (L, r), (D, m / 2)]))
    res, seen = [], set()
    for c in out:
        c = clean(c)
        c[-1] = (round(b[0], 4), round(b[1], 4))
        k = tuple(c)
        if k not in seen:
            seen.add(k)
            res.append(c)
    return res


def escaped(a, b):
    # 1-4. 끝점에 짧은 탈출 직선(8방향)을 붙인 뒤 candidates 로 이은 경로를 길이 짧은 순으로 돌려주는 함수
    #      패드 열 사이에 있는 패드에서 바깥으로 먼저 빠져나오는 경로. 꺾임 규칙에 안 맞는 조합은 버림
    def ends(p):
        out = [p]
        for ux, uy in DIRS8:
            k = 1 / math.hypot(ux, uy)
            out += [(p[0] + ux * e * k, p[1] + uy * e * k) for e in ESCAPES]
        return out
    res, seen = [], set()
    for sa in ends(a):
        for sb in ends(b):
            if sa == a and sb == b:
                continue
            for c in candidates(sa, sb):
                full = clean([a] + c + [b])
                full[0], full[-1] = (round(a[0], 4), round(a[1], 4)), (round(b[0], 4), round(b[1], 4))
                k = tuple(full)
                if len(full) >= 2 and k not in seen and angle_check({"routes": [{"net": "", "pts": full}]}) == []:
                    seen.add(k)
                    res.append(full)
    res.sort(key=lambda c: sum(math.dist(p, q) for p, q in zip(c, c[1:])))
    return res


def first_free(a, b, blocked):
    # 1-5. 후보(단순 → 탈출 직선 조합) 중 모든 세그먼트가 blocked(p1, p2) 를 통과하는 첫 경로를 돌려주는 함수 (없으면 None)
    memo = {}

    def hit(p, q):
        if (p, q) not in memo:
            memo[(p, q)] = blocked(p, q)
        return memo[(p, q)]
    for group in (candidates, escaped):
        for c in group(a, b):
            if not any(hit(p, q) for p, q in zip(c, c[1:])):
                return c
    return None


# 2. 넷 고르기·연결 순서 (순수 파이썬)
def diff_nets(names):
    # 2-1. 이름 끝이 +/-, _P/_N, DP/DN 로 짝지어지는 차동쌍 넷 집합을 돌려주는 함수 (대소문자 무시)
    up = {n.upper(): n for n in names}
    out = set()
    for u, n in up.items():
        for p, q in DIFF_SUFFIX:
            if u.endswith(p) and u[:-len(p)] + q in up:
                out |= {n, up[u[:-len(p)] + q]}
    return out


def mst(groups):
    # 2-2. 패드 덩어리 목록(덩어리 = [(패드 이름, (x, y), 층 집합)...])을 최소 신장 트리로 잇는 패드 쌍 목록을 돌려주는 함수
    #      두 덩어리 사이 거리는 가장 가까운 패드 쌍의 중심 거리
    if len(groups) < 2:
        return []
    done, rest, edges = [groups[0]], list(groups[1:]), []
    while rest:
        best = None
        for g in rest:
            for p in (x for d in done for x in d):
                for q in g:
                    d = math.dist(p[1], q[1])
                    if best is None or d < best[0]:
                        best = (d, p, q, g)
        edges.append(best[1:3])
        done.append(best[3])
        rest.remove(best[3])
    return edges


def layer_order(la, lb, force):
    # 2-3. 두 패드에 공통인 구리 층을 시도 순서(F.Cu, B.Cu, 나머지)로 돌려주는 함수. force 가 있으면 그 층만
    common = la & lb
    if force:
        return [force] if force in common else []
    return sorted(common, key=lambda n: (n != "F.Cu", n != "B.Cu", n))


def route_all(conns, blocked_board, clr_of, force=None):
    # 2-4. 연결들을 짧은 것부터 그려 (routes, 실패 목록)을 돌려주는 함수
    #      conns = [(넷, 폭, 패드A, 패드B)], 패드 = (이름, (x, y), 층 집합)
    #      blocked_board(net, layer, w, p1, p2) 는 보드 기존 항목·금지영역과 충돌하면 True, force 는 --layer 값
    routes, placed, fails = [], [], []
    for net, w, pa, pb in sorted(conns, key=lambda c: math.dist(c[2][1], c[3][1])):
        layers = layer_order(pa[2], pb[2], force)
        path = None
        for lay in layers:
            def blocked(p, q, lay=lay):
                it = ("seg", net, lay, p, q, w)
                return blocked_board(net, lay, w, p, q) or any(plan_gaps([it, o], clr_of) for o in placed)
            path = first_free(pa[1], pb[1], blocked)
            if path:
                break
        if path is None:
            fails.append((net, pa[0], pb[0], "공통 구리 층 없음" if not layers else "후보 모두 충돌"))
            continue
        routes.append({"net": net, "layer": lay, "width": w, "pts": [list(p) for p in path]})
        placed += [("seg", net, lay, p, q, w) for p, q in zip(path, path[1:])]
    return routes, fails


def edge_ok(p, q, w, edges, margin):
    # 2-5. 세그먼트가 외곽선 변들과 (폭/2 + margin) 이상 떨어져 있는지 보는 함수 (외곽 안쪽인지는 따로 확인)
    return all(seg_seg(p, q, e1, e2) >= w / 2 + margin for e1, e2 in edges)


def inside(p, poly):
    # 2-6. 점이 다각형(꼭짓점 목록) 안에 있는지 보는 함수 (반직선 교차 수)
    n, c = len(poly), False
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


# 3. 자체 점검
def selftest():
    def ok45(c):
        return angle_check({"routes": [{"net": "N", "pts": [list(p) for p in c]}]}) == []
    pairs = [((0, 0), (10, 3)), ((0, 0), (-3, 10)), ((5, 5), (5, -2)), ((0, 0), (4, 4)), ((1, 1), (-6, 1)), ((0, 0), (2.5, -7.25))]
    for a, b in pairs:
        cs = candidates(a, b)
        assert cs, (a, b)
        for c in cs:
            assert c[0] == a and c[-1] == b, c
            assert ok45(c), c                                                  # 45° 배수, 꺾임 ≤45°
            assert all(math.dist(p, q) > EPS for p, q in zip(c, c[1:])), c     # 길이 0 세그먼트 없음
    assert candidates((0, 0), (10, 0))[0] == [(0, 0), (10, 0)]                # 직선이 맞으면 직선 먼저
    assert len(candidates((0, 0), (10, 4))[0]) == 3                           # 한 번 꺾임
    # 장애물: (5, 0) 에 반지름 1 원 → 직선 대신 우회 후보를 고름
    blk = lambda p, q: seg_seg(p, q, (5, 0), (5, 0)) < 1
    c = first_free((0, 0), (10, 0), blk)
    assert c and len(c) == 4 and ok45(c) and not any(blk(p, q) for p, q in zip(c, c[1:])), c
    assert first_free((0, 0), (10, 0), lambda p, q: True) is None
    # 패드 열 사이: 끝점 양옆(x=±1)이 막혀 있으면 위나 아래로 먼저 빠져나오는 탈출 조합을 고름
    wall = [((-1, -0.6), (-1, 0.6)), ((1, -0.6), (1, 0.6)), ((9, -0.6), (9, 0.6)), ((11, -0.6), (11, 0.6))]
    blk = lambda p, q: any(seg_seg(p, q, w1, w2) < 0.3 for w1, w2 in wall)
    c = first_free((0, 0), (10, 0), blk)
    assert c and ok45(c) and not any(blk(p, q) for p, q in zip(c, c[1:])) and abs(c[1][0]) < EPS, c
    assert all(ok45(c) and c[0] == (0, 0) and c[-1] == (3, 7) for c in escaped((0, 0), (3, 7)))
    # 계획끼리 간격: 먼저 그린 짧은 A 넷 직선을 가로지르는 B 넷은 비켜 감
    pad = lambda n, x, y: (n, (x, y), {"F.Cu"})
    conns = [("A", 0.2, pad("U1.1", 0, 0), pad("U2.1", 1, 0)), ("B", 0.2, pad("U1.2", 0.5, -3), pad("U2.2", 0.5, 3))]
    rs, fl = route_all(conns, lambda *a: False, lambda n: 0.15)
    assert not fl and len(rs) == 2 and rs[0]["pts"] == [[0, 0], [1, 0]] and len(rs[1]["pts"]) > 2, (rs, fl)
    assert ok45(rs[1]["pts"])
    rs, fl = route_all([("A", 0.2, pad("U1.1", 0, 0), ("J1.1", (3, 0), {"B.Cu"}))], lambda *a: False, lambda n: 0.15)
    assert not rs and fl[0][3] == "공통 구리 층 없음"
    # 차동쌍 이름
    d = diff_nets(["/USB_D+", "/USB_D-", "+5V", "/ETH_TX_P", "/ETH_TX_N", "USB_DP", "USB_DN", "/LED", "/RX+"])
    assert d == {"/USB_D+", "/USB_D-", "/ETH_TX_P", "/ETH_TX_N", "USB_DP", "USB_DN"}, d
    # 최소 신장 트리: 세 덩어리 → 연결 2개, 가까운 쌍끼리
    g = [[pad("A", 0, 0)], [pad("B", 10, 0)], [pad("C", 1, 0), pad("D", 9, 0)]]
    e = mst(g)
    assert len(e) == 2 and {(p[0], q[0]) for p, q in e} == {("A", "C"), ("D", "B")}, e
    assert layer_order({"F.Cu", "B.Cu"}, {"F.Cu", "B.Cu", "In1.Cu"}, None) == ["F.Cu", "B.Cu"]
    assert layer_order({"F.Cu"}, {"F.Cu"}, "B.Cu") == []
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert inside((5, 5), sq) and not inside((11, 5), sq)
    edges = list(zip(sq, sq[1:] + sq[:1]))
    assert edge_ok((2, 5), (8, 5), 0.2, edges, 0.3) and not edge_ok((0.2, 5), (8, 5), 0.2, edges, 0.3)
    print("selftest 통과")


# 4. 닫힌 보드(pcbnew)에서 연결 목록과 장애물 만들기
def arg(argv, name, default=None):
    if name not in argv:
        return default
    i = argv.index(name)
    if i + 1 >= len(argv):
        die("%s 뒤에 값이 필요함" % name)
    return argv[i + 1]


def run(argv):
    path = argv[1]
    out = arg(argv, "--out") or os.path.join(os.path.dirname(os.path.abspath(path)), "plan.json")
    try:
        only = re.compile(arg(argv, "--nets")) if "--nets" in argv else None
        skip = re.compile(arg(argv, "--skip")) if "--skip" in argv else None
        width = float(arg(argv, "--width")) if "--width" in argv else None
    except (re.error, ValueError) as e:
        die("인자 오류: %s" % e)
    force = arg(argv, "--layer")
    try:
        import pcbnew
    except ImportError:
        die("pcbnew 를 불러오지 못함 (KiCad 내장 python 으로 실행: kpaths.py 의 python 줄)")
    try:
        b = pcbnew.LoadBoard(path)
    except Exception as e:
        die("보드를 열지 못함: %s (%s)" % (path, e))
    if b is None:
        die("보드를 열지 못함: %s" % path)
    if force and b.GetLayerID(force) < 0:
        die("층 없음: %s" % force)
    mm = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
    to = pcbnew.ToMM
    nm = pcbnew.FromMM
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    cu = list(b.GetEnabledLayers().CuStack())

    def clr_of(n):  # 넷 간격 [mm] (보드 최소 간격과 넷클래스 간격 중 큰 값, route.py 와 같은 계산)
        c = max(to(ds.m_MinClearance), to(ns.GetEffectiveNetClass(n).GetClearance()))
        return c if c > 0 else 0.15

    # 4-1. 대상 넷: 패드 2개 이상, 기본 제외(존 넷·차동쌍) 또는 --nets, 그리고 --skip
    pads = {}
    for p in b.GetPads():
        if p.GetNetname():
            pads.setdefault(p.GetNetname(), []).append(p)
    zone_nets = {z.GetNetname() for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetname()}
    diffs = diff_nets(pads)
    nets, skipped = [], []
    for n in sorted(pads):
        if len(pads[n]) < 2 or (skip and skip.fullmatch(n)):
            continue
        if only:
            if only.fullmatch(n):
                nets.append(n)
        elif n in zone_nets:
            skipped.append("%s(존)" % n)
        elif n in diffs:
            skipped.append("%s(차동쌍)" % n)
        else:
            nets.append(n)

    # 4-2. 연결: 이미 이어진 패드는 한 덩어리, 덩어리 사이 최소 신장 트리
    b.BuildConnectivity()
    conn = b.GetConnectivity()
    name = lambda p: "%s.%s" % (p.GetParentFootprint().GetReference(), p.GetNumber())
    info = lambda p: (name(p), (round(to(p.GetPosition().x), 4), round(to(p.GetPosition().y), 4)),
                      {b.GetLayerName(l) for l in p.GetLayerSet().CuStack()})
    conns = []
    for n in nets:
        rest = {p.m_Uuid.AsString(): p for p in pads[n]}
        groups = []
        while rest:
            first = rest.pop(next(iter(rest)))
            g = [first] + [rest.pop(x.m_Uuid.AsString()) for x in conn.GetConnectedItems(first) if x.m_Uuid.AsString() in rest]
            groups.append([info(p) for p in g])
        w = width if width is not None else to(ns.GetEffectiveNetClass(n).GetTrackWidth())
        conns += [(n, round(w, 4), pa, pb) for pa, pb in mst(groups)]

    # 4-3. 장애물: 패드·트랙·비아(넷별), 트랙 금지 룰 영역, 보드 외곽선
    obst = []   # (넷, 좌, 위, 우, 아래 [mm], 항목)
    for e in list(b.GetPads()) + list(b.GetTracks()):
        bb = e.GetBoundingBox()
        obst.append((e.GetNetname(), to(bb.GetLeft()), to(bb.GetTop()), to(bb.GetRight()), to(bb.GetBottom()), e))
    keepouts = [z for z in b.Zones() if z.GetIsRuleArea() and z.GetDoNotAllowTracks()]
    poly = pcbnew.SHAPE_POLY_SET()
    outlines, edges = [], []
    if b.GetBoardPolygonOutlines(poly, True):
        for i in range(poly.OutlineCount()):
            chains = [poly.Outline(i)] + [poly.Hole(i, j) for j in range(poly.HoleCount(i))]
            for k, ch in enumerate(chains):
                pts = [(to(ch.CPoint(j).x), to(ch.CPoint(j).y)) for j in range(ch.PointCount())]
                edges += list(zip(pts, pts[1:] + pts[:1]))
                if k == 0:
                    outlines.append(pts)
    edge_clr = to(ds.m_CopperEdgeClearance)
    shapes = {}

    def shape(e, lid):  # 항목의 층별 구리 형상 (재사용)
        k = (id(e), lid)
        if k not in shapes:
            shapes[k] = e.GetEffectiveShape(lid)
        return shapes[k]

    def blocked_board(net, lay, w, p, q):
        if outlines and not (any(inside(p, o) for o in outlines) and any(inside(q, o) for o in outlines)):
            return True
        if not edge_ok(p, q, w, edges, edge_clr):
            return True
        lid = b.GetLayerID(lay)
        seg = pcbnew.SHAPE_SEGMENT(mm(*p), mm(*q), nm(w))
        for z in keepouts:
            if z.IsOnLayer(lid) and z.Outline().Collide(pcbnew.SEG(mm(*p), mm(*q)), nm(w / 2)):
                return True
        for n2, l, t, r, bt, e in obst:
            if n2 == net:
                continue
            need = max(clr_of(net), clr_of(n2))
            m = w / 2 + need
            if r < min(p[0], q[0]) - m or l > max(p[0], q[0]) + m or bt < min(p[1], q[1]) - m or t > max(p[1], q[1]) + m:
                continue
            if e.IsOnLayer(lid) and shape(e, lid).Collide(seg, nm(need)):
                return True
        return False

    # 4-4. 경로 생성·저장·보고
    routes, fails = route_all(conns, blocked_board, clr_of, force)
    plan = {"routes": routes}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    if skipped:
        print("제외한 넷 %d개: %s" % (len(skipped), ", ".join(skipped)))
    print("연결 %d개 → 생성 %d개 / 못 만든 연결 %d개" % (len(conns), len(routes), len(fails)))
    show(["%s %s ↔ %s (%s)" % f for f in fails])
    print("저장 →", out)
    print("다음: route.py %s --check --board %s 로 검사 뒤 --check 없이 삽입" % (out, path))
    return 1 if fails else 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in argv:
        return selftest()
    if len(argv) < 2 or argv[1].startswith("--"):
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    sys.exit(run(argv))


if __name__ == "__main__":
    try:
        main(sys.argv)
    except SystemExit:
        raise
    except Exception as e:  # 예상 밖 오류는 트레이스백 대신 한 줄로 알리고 2로 종료
        die("실행 못 함: %s: %s" % (type(e).__name__, e))
