# 존을 채운 뒤 존 넷이 여러 덩어리로 끊겼을 때 떨어진 덩어리(섬)를 본 덩어리에 잇는 비아 계획 생성 (닫힌 보드 파일, KiCad 내장 python)
# 사용: "$KPY" zonestitch.py <board.kicad_pcb> [--out stitch.json] [--nets 정규식]
#   존을 채우고 존이 있는 넷마다 패드 덩어리를 셈. 패드가 가장 많은 덩어리가 본 덩어리, 나머지가 섬
#   섬마다: 섬이 닿은 채움 조각과 본 덩어리가 닿은 다른 층 채움 조각이 겹치는 자리에 비아 하나
#     (두 조각 가장자리에서 비아 반지름 + EDGE_MARGIN 안쪽, 다른 넷 구리와 구멍 간격, 구멍끼리 간격, 비아 금지 영역, 같은 넷 패드 위 금지)
#   비아 하나를 넣을 때마다 메모리에서 다시 채워 덩어리를 다시 셈. 보드 파일은 바꾸지 않음
#   결과(route.py 형식 vias)를 --out 에 저장 → "$KPY" route.py stitch.json --board <board> 로 넣음
#   못 이은 섬은 패드 목록을 출력: 채움 조각에 안 닿은 패드는 팬아웃 비아나 선으로 직접 이음
# 종료 코드: 0 섬 없음 또는 모두 이음 / 1 못 이은 섬 있음 / 2 실행 못 함
import sys, os, json, math, re
import kpaths
from route import die, pt_seg, hole_of, rule_areas, CLR_FALLBACK
from routegen import arg, unmsys

GRID = 0.2           # 비아 후보 격자 간격 [mm] (임의 값, 좁은 섬에서 못 찾으면 줄임)
EDGE_MARGIN = 0.1    # 비아 구리가 채움 조각 가장자리에서 더 들어갈 여유 [mm] (다시 채울 때 조각 모양이 조금 바뀌는 것 대비, 임의 값)
MAX_ROUNDS = 30      # 넷마다 비아를 넣고 다시 채우는 최대 횟수 (실행 시간 상한)


# 1. 덩어리와 채움 조각
def clusters(b, net):
    # 1-1. 넷의 패드를 연결 덩어리로 나눠 큰 것부터 돌려주는 함수 (route.py unrouted 와 같은 방식)
    c = b.GetConnectivity()
    rest = {p.m_Uuid.AsString(): p for p in b.GetPads() if p.GetNetname() == net}
    out = []
    while rest:
        first = rest.pop(next(iter(rest)))
        grp = [first]
        for x in c.GetConnectedItems(first):
            if x.m_Uuid.AsString() in rest:
                grp.append(rest.pop(x.m_Uuid.AsString()))
        out.append(grp)
    return sorted(out, key=len, reverse=True)


def pieces(b, net, pcbnew):
    # 1-2. 넷 존의 채움 조각 목록을 (층, 조각 SHAPE_POLY_SET, 바깥선과 구멍선 목록) 으로 돌려주는 함수
    out = []
    for z in b.Zones():
        if z.GetIsRuleArea() or z.GetNetname() != net:
            continue
        for lid in z.GetLayerSet().CuStack():
            ps = z.GetFilledPolysList(lid)
            for i in range(ps.OutlineCount()):
                one = pcbnew.SHAPE_POLY_SET()
                one.AddOutline(ps.Outline(i))
                for h in range(ps.HoleCount(i)):
                    one.AddHole(ps.Hole(i, h))
                out.append((lid, one, [ps.Outline(i)] + [ps.Hole(i, h) for h in range(ps.HoleCount(i))]))
    return out


def touched(items, pcs):
    # 1-3. 항목(패드, 트랙, 비아)이 닿은 채움 조각 번호 집합을 돌려주는 함수
    hit = set()
    for k, (lid, one, _) in enumerate(pcs):
        if any(e.IsOnLayer(lid) and e.GetEffectiveShape(lid).Collide(one, 0) for e in items):
            hit.add(k)
    return hit


def depth(p, one, chains):
    # 1-4. 점이 조각 안이면 가장자리(바깥선, 구멍선)까지 거리, 밖이면 -1 을 돌려주는 함수 [내부 단위]
    if not one.Contains(p):
        return -1
    return min(math.sqrt(ch.SquaredDistance(p, True)) for ch in chains)


# 2. 비아 자리 찾기
def run(argv):
    path = argv[1]
    out = arg(argv, "--out") or os.path.join(os.path.dirname(os.path.abspath(path)), "stitch.json")
    try:
        only = re.compile(unmsys(arg(argv, "--nets"))) if "--nets" in argv else None
    except re.error as e:
        die("인자 오류: %s" % e)
    try:
        import pcbnew
    except ImportError:
        die("pcbnew 를 불러오지 못함 (KiCad 내장 python 으로 실행: kpaths.py 의 python 줄)")
    try:
        kpaths.quiet()
        b = pcbnew.LoadBoard(path)
    except Exception as e:
        die("보드를 열지 못함: %s (%s)" % (path, e))
    if b is None:
        die("보드를 열지 못함: %s" % path)
    to, nm = pcbnew.ToMM, pcbnew.FromMM
    mm = lambda x, y: pcbnew.VECTOR2I(nm(x), nm(y))
    xy = lambda p: (to(p.x), to(p.y))
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    cu = list(b.GetEnabledLayers().CuStack())
    h2h, hole_clr = to(ds.m_HoleToHoleMin), to(ds.m_HoleClearance)
    vlist = list(ds.m_ViasDimensionsList)
    via_keep = [z for z, _, _ in rule_areas(b, pcbnew) if z.GetDoNotAllowVias()]

    def clr_of(n):  # 넷 간격 [mm] (route.py 와 같은 계산)
        c = max(to(ds.m_MinClearance), to(ns.GetEffectiveNetClass(n).GetClearance()))
        return c if c > 0 else CLR_FALLBACK

    def via_size(n):  # 비아 (지름, 드릴) [mm]: 사용자 비아 크기 첫 항목, 없으면 넷클래스. 보드 최소값 이상 (routegen 과 같음)
        if vlist:
            d, dr = to(vlist[0].m_Diameter), to(vlist[0].m_Drill)
        else:
            nc = ns.GetEffectiveNetClass(n)
            d, dr = to(nc.GetViaDiameter()), to(nc.GetViaDrill())
        return round(max(d, to(ds.m_ViasMinSize)), 4), round(max(dr, to(ds.m_MinThroughDrill)), 4)

    def via_ok(net, v, d, drill):  # 비아 자리 검사: 다른 넷 구리(모든 구리 층, 존 제외)와 구멍 간격, 구멍끼리 간격, 비아 금지 영역, 같은 넷 패드
        c = pcbnew.SHAPE_CIRCLE(mm(*v), nm(d / 2))
        if any(z.Outline().Collide(mm(*v), nm(d / 2)) for z in via_keep):
            return False
        for e in list(b.GetPads()) + list(b.GetTracks()):
            h = hole_of(e, pcbnew)
            if h and pt_seg(v, h[0], h[1]) < drill / 2 + h[2] + h2h:
                return False
            if e.GetNetname() == net:
                if e.Type() == pcbnew.PCB_PAD_T and any(e.IsOnLayer(l) and e.GetEffectiveShape(l).Collide(c, 0) for l in cu):
                    return False  # 패드 위 비아는 납이 구멍으로 빠짐
                continue
            need = max(clr_of(net), clr_of(e.GetNetname()))
            if any(e.IsOnLayer(l) and e.GetEffectiveShape(l).Collide(c, nm(need)) for l in cu):
                return False
            if h and pt_seg(v, h[0], h[1]) < d / 2 + h[2] + hole_clr:
                return False
        return True

    def spot(net, isl, main, pcs, d, drill):
        # 2-1. 섬 조각과 다른 층 본 조각이 겹치는 곳에서 두 조각 모두 깊은 자리부터 검사해 첫 통과 자리를 돌려주는 함수
        need = nm(d / 2 + EDGE_MARGIN)
        cands = []
        for i in isl:
            for k in main:
                (li, pi, ci), (lk, pk, ck) = pcs[i], pcs[k]
                if li == lk:
                    continue
                bi, bk = pi.BBox(), pk.BBox()
                x0, x1 = max(bi.GetLeft(), bk.GetLeft()), min(bi.GetRight(), bk.GetRight())
                y0, y1 = max(bi.GetTop(), bk.GetTop()), min(bi.GetBottom(), bk.GetBottom())
                g = nm(GRID)
                for gx in range(int(x0 // g) + 1, int(x1 // g) + 1):
                    for gy in range(int(y0 // g) + 1, int(y1 // g) + 1):
                        p = pcbnew.VECTOR2I(gx * g, gy * g)
                        s = min(depth(p, pi, ci), depth(p, pk, ck))
                        if s >= need:
                            cands.append((s, xy(p)))
        for _, v in sorted(cands, reverse=True):
            if via_ok(net, v, d, drill):
                return v
        return None

    nets = sorted({z.GetNetname() for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetname()})
    nets = [n for n in nets if not only or only.fullmatch(n)]
    if not nets:
        die("존 있는 넷 없음" + (" (--nets 와 맞는 넷 없음)" if only else ""))
    filler = pcbnew.ZONE_FILLER(b)
    filler.Fill(b.Zones())
    b.BuildConnectivity()
    vias, left = [], []
    for net in nets:
        start = len(clusters(b, net))
        d, drill = via_size(net)
        added, stuck = 0, []
        for _ in range(MAX_ROUNDS):
            cl = clusters(b, net)
            todo = [g for g in cl[1:] if not any(p.m_Uuid.AsString() in stuck for p in g)]
            if not todo:
                break
            pcs = pieces(b, net, pcbnew)
            c = b.GetConnectivity()
            items = lambda grp: list(grp) + [x for x in c.GetConnectedItems(grp[0]) if x.Type() != pcbnew.PCB_ZONE_T]
            main, g = touched(items(cl[0]), pcs), todo[0]
            isl = touched(items(g), pcs)
            v = spot(net, isl, main, pcs, d, drill)
            if v is None:
                stuck += [p.m_Uuid.AsString() for p in g]
                left.append((net, g, bool(isl)))
                continue
            o = pcbnew.PCB_VIA(b)
            o.SetPosition(mm(*v)); o.SetViaType(pcbnew.VIATYPE_THROUGH); o.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            o.SetWidth(nm(d)); o.SetDrill(nm(drill)); o.SetNet(b.FindNet(net))
            b.Add(o)
            filler.Fill(b.Zones())
            b.BuildConnectivity()
            vias.append({"net": net, "x": round(v[0], 3), "y": round(v[1], 3), "d": d, "drill": drill})
            added += 1
        if start > 1:
            print("%s: 덩어리 %d → %d (비아 %d개)" % (net, start, len(clusters(b, net)), added))
        else:
            print("%s: 끊긴 곳 없음" % net)
    for net, g, reached in left:
        names = ", ".join("%s.%s" % (p.GetParentAsString(), p.GetNumber()) for p in g)
        why = "다른 층 본 덩어리 조각과 겹치는 비아 자리 없음, 선으로 직접" if reached else "채움 조각에 안 닿음, 팬아웃 비아나 선으로 직접"
        print("   못 이은 섬 %s: %s (%s)" % (net, names, why))
    if vias:
        json.dump({"routes": [], "vias": vias}, open(out, "w", encoding="utf-8"), indent=1)
        print("저장 → %s" % out)
        print("다음: \"$KPY\" route.py %s --board %s 로 넣고 존 채움" % (os.path.basename(out), os.path.basename(path)))
    return 1 if left else 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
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
