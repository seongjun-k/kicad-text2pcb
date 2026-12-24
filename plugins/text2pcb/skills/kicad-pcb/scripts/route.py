# 배선 계획 파일(JSON) → 45° 검사 → 보드에 트랙·비아를 한 번에 생성
# 사용: python route.py plan.json [--check] [--replace-nets]                          (열린 보드, IPC)
#       "$KPY" route.py plan.json --board X.kicad_pcb [--check] [--replace-nets]     (닫힌 파일, pcbnew)
#       python route.py --selftest                                                   (거리 계산·폭 매칭 자체 점검)
#   plan.json = {"routes":[{"net":"VBAT","layer":"F.Cu","width":0.25,"pts":[[x,y],...]}...],
#                "vias":[{"net":"GND","x":..,"y":..,"d":0.6,"drill":0.3}...],
#                "widths":{"VBAT":0.5,"/SDA|/SCL":0.2},   # 선택. 넷 이름 또는 정규식(전체 일치) → 폭 [mm]
#                "pad_vertices":[[x,y],...],   # 패드 구리 안에 묻힌 꼭짓점은 꺾임 검사 제외 (--board 면 패드 안인지 확인)
#                "rip":[{"net":"/GP20","box":[x0,y0,x1,y1],"layer":"B.Cu"}...]}  # 선택, 닫힌 파일만. 생성 전에 그 넷의 트랙(양 끝이 box 안)과 비아(중심이 box 안)를 지움. box, layer 생략 가능, layer 를 주면 그 층 트랙만(비아 유지)
#   폭 우선순위: route 항목 width → widths → 그 넷의 넷클래스 폭 (닫힌 파일). 열린 보드(IPC)는 항목 width 필수
#   --check        검사만 (생성 안 함). 닫힌 파일(--board)과 열린 보드 모두 간격까지 검사 (열린 보드는 먼저 저장함)
#   --replace-nets plan 에 나온 넷의 기존 트랙·비아를 지우고 새로 (재배선)
# 규칙: 세그먼트 각도는 45° 배수, 꺾임은 45° 이하(직각 금지).
#       닫힌 파일은 다른 넷의 패드·트랙·비아와 간격도 본다(같은 층끼리, 비아·관통 패드는 모든 층. 존은 제외).
#       보드 외곽 밖, 외곽선과 간격(보드 설정의 구리-외곽 간격), 트랙/비아 금지 룰 영역도 본다.
#       위반이 하나라도 있으면 생성하지 않는다. 열린 보드(IPC)는 보드를 저장한 뒤 그 파일로 같은 간격 검사를 KiCad 내장 python 으로 돌림
#       (KiCad 내장 python 을 못 찾으면 각도만 보므로 넣은 뒤 DRC 로 확인).
# 닫힌 파일은 생성 뒤 저장 전에 plan 넷마다 "미연결 N"을 출력한다(존 있는 넷은 "존 채움 뒤 확인"으로 따로 적고 위반으로 세지 않음).
#   존 없는 넷의 미연결이 생성 전보다 늘면(rip, --replace-nets 로 지운 연결을 plan 이 다시 잇지 못함) 저장하지 않는다.
#   저장할 때 바로 전 파일을 X.kicad_pcb.bak 으로 남긴다.
# 종료 코드: 0 통과 / 1 위반(각도·간격·미연결) / 2 실행 못 함(인자·plan 오류, 넷·층 없음, 보드·KiCad 못 엶)
import sys, os, json, math, re, shutil, subprocess
import kpaths

CLR_FALLBACK = 0.15  # 보드에 최소 간격이 없을 때 쓰는 값 [mm] (임의 값, 제조사 규격 확인 후 조정 필요)
MAX_SHOW = 20        # 화면에 찍는 위반 줄 수 상한


# 1. 거리 계산 (순수 파이썬, 단위 mm)
def pt_seg(p, a, b):
    # 1-1. 점 p 와 선분 ab 사이 최소 거리를 구하는 함수
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def seg_seg(a, b, c, d):
    # 1-2. 선분 ab 와 cd 사이 최소 거리를 구하는 함수 (교차하면 0)
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if o(a, b, c) * o(a, b, d) < 0 and o(c, d, a) * o(c, d, b) < 0:
        return 0.0
    return min(pt_seg(a, c, d), pt_seg(b, c, d), pt_seg(c, a, b), pt_seg(d, a, b))


def pick_width(net, widths):
    # 1-3. widths 에서 net 에 맞는 폭을 고르는 함수 (이름 일치 우선, 없으면 | 로 나눈 이름 일치, 정규식 전체 일치, 없으면 None)
    if net in widths:
        return float(widths[net])
    for k, w in widths.items():
        if net in k.split("|"):  # "+5V|VCC" 처럼 정규식으로는 오류인 이름 목록
            return float(w)
        try:
            if re.fullmatch(k, net):
                return float(w)
        except re.error:
            pass
    return None


def plan_gaps(items, clr_of):
    # 1-4. 계획 항목끼리(다른 넷) 간격이 모자란 쌍을 찾는 함수
    #      item = (종류 "seg"|"via", 넷, 층 또는 None, p1, p2, 폭 또는 지름)
    out = []
    for i, A in enumerate(items):
        for B in items[i + 1:]:
            if A[1] == B[1]:
                continue
            if A[0] == "seg" and B[0] == "seg":
                if A[2] != B[2]:
                    continue
                g = seg_seg(A[3], A[4], B[3], B[4]) - A[5] / 2 - B[5] / 2
            elif A[0] == "via" and B[0] == "via":
                g = math.dist(A[3], B[3]) - A[5] / 2 - B[5] / 2
            else:
                s, v = (A, B) if A[0] == "seg" else (B, A)
                g = pt_seg(v[3], s[3], s[4]) - s[5] / 2 - v[5] / 2
            need = max(clr_of(A[1]), clr_of(B[1]))
            if g < need - 1e-4:  # 딱 규칙만큼 떨어진 쌍은 통과 (0.5mm 간격 핀의 폭 0.3 선 둘이 간격 0.2 에서 소수점 오차로 걸림)
                out.append((A, B, need))
    return out


def desc(it):
    if it[0] == "seg":
        return "트랙 %s %s %s→%s" % (it[1], it[2], it[3], it[4])
    return "비아 %s @%s" % (it[1], it[3])


def in_box(box, *pts):
    # 1-5. 점이 모두 상자 [x0,y0,x1,y1] 안(경계 포함)인지 보는 함수 (box 없으면 참)
    if not box:
        return True
    x0, y0, x1, y1 = min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])
    return all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in pts)


def edge_ok(p, q, w, edges, margin):
    # 1-6. 세그먼트가 외곽선 변들과 (폭/2 + margin) 이상 떨어져 있는지 보는 함수 (외곽 안쪽인지는 따로 확인)
    return all(seg_seg(p, q, e1, e2) >= w / 2 + margin for e1, e2 in edges)


def inside(p, poly):
    # 1-7. 점이 다각형(꼭짓점 목록) 안에 있는지 보는 함수 (반직선 교차 수)
    n, c = len(poly), False
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


def board_outline(b, pcbnew):
    # 1-8. 보드 외곽을 (바깥 외곽선 꼭짓점 목록들, 바깥과 구멍 외곽선의 변 목록) [mm] 으로 돌려주는 함수. 외곽을 못 만들면 ([], [])
    to = pcbnew.ToMM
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
    return outlines, edges


def rule_areas(b, pcbnew):
    # 금지 영역 [(존, {영역에 걸친 자기 패드의 넷: [패드 중심(nm)]}, 이름)]. 풋프린트 안의 것(안테나, 카드 접점)은 b.Zones() 에 없어 따로 모음
    #      자기 패드가 영역에 걸친 부품(SHT4x, U.FL)은 그 넷이 나가야 하므로 예외. KiCad 10.0.1 DRC 는 금지 영역 안의 선과 비아를 잡지 않음 (2026-12-24 확인)
    out = [(z, {}, z.GetZoneName() or "이름 없음") for z in b.Zones() if z.GetIsRuleArea()]
    for f in b.GetFootprints():
        for z in f.Zones():
            if z.GetIsRuleArea():
                own = {}
                for p in f.Pads():
                    if any(p.IsOnLayer(l) and z.Outline().Collide(p.GetEffectivePolygon(l, pcbnew.ERROR_INSIDE), 0) for l in z.GetLayerSet().CuStack()):
                        own.setdefault(p.GetNetname(), []).append((p.GetPosition().x, p.GetPosition().y))
                out.append((z, own, "%s 풋프린트" % f.GetReference()))
    return out


def screw_gap(pcb):
    # 1-8-1. 보드 옆 .kicad_dru 의 "Screw head" 규칙(new-board.md 1단계)이 장착 구멍 H* 둘레에 요구하는 구리 간격 [mm]. 없으면 0
    dru = os.path.splitext(pcb)[0] + ".kicad_dru"
    text = open(dru, encoding="utf-8").read() if os.path.exists(dru) else ""
    return max([float(v) for r in re.split(r'\(rule "', text) if r.startswith('Screw head"') for v in re.findall(r"hole_clearance\s*\(min\s+([\d.]+)\s*mm", r)] or [0])


def is_screw(e, pcbnew):
    return e.Type() == pcbnew.PCB_PAD_T and e.GetDrillSize().x > 0 and re.match(r"H\d", e.GetParentFootprint().GetReference()) is not None


def hole_of(e, pcbnew):
    # 1-9. 패드/비아의 구멍을 (끝1, 끝2, 반지름) [mm] 으로 돌려주는 함수 (긴 구멍은 두 끝 사이 선분, 구멍 없으면 None)
    to = pcbnew.ToMM
    if e.Type() == pcbnew.PCB_VIA_T:
        c = (to(e.GetPosition().x), to(e.GetPosition().y))
        return c, c, to(e.Cast().GetDrillValue()) / 2
    if e.Type() == pcbnew.PCB_PAD_T and e.GetDrillSize().x > 0:
        h = e.GetEffectiveHoleShape()
        s = h.GetSeg()
        return (to(s.A.x), to(s.A.y)), (to(s.B.x), to(s.B.y)), to(h.GetWidth()) / 2
    return None


# 2. 각도·꺾임 검사
def angle_check(plan):
    # 2-1. 세그먼트 각도(45° 배수)와 꺾임(45° 이하)을 검사해 위반 문장 목록을 돌려주는 함수
    padv = {tuple(map(float, p)) for p in plan.get("pad_vertices", [])}
    bad = []
    for r in plan["routes"]:
        pts = [tuple(map(float, p)) for p in r["pts"]]
        pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]  # 같은 점 연속(길이 0 세그먼트)은 방향이 없어 뺌
        angs = []
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            a = math.degrees(math.atan2(y2 - y1, x2 - x1))
            if abs(a / 45 - round(a / 45)) > 0.02:
                bad.append("각도 %s %s→%s %.1f°" % (r["net"], (x1, y1), (x2, y2), a))
            angs.append(a)
        for i, (a1, a2) in enumerate(zip(angs, angs[1:])):
            t = abs((a2 - a1 + 180) % 360 - 180)
            if t > 46 and pts[i + 1] not in padv:
                bad.append("꺾임 %s @%s %.0f°" % (r["net"], pts[i + 1], t))
    return bad


def die(msg):
    # 실행 못 함 종료 (코드 2)
    print(msg, file=sys.stderr)
    sys.exit(2)


def show(lines):
    for s in lines[:MAX_SHOW]:
        print("  ", s)
    if len(lines) > MAX_SHOW:
        print("   ... 외 %d건" % (len(lines) - MAX_SHOW))


# 3. 자체 점검
def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        pcb = os.path.join(d, "b.kicad_pcb")
        assert screw_gap(pcb) == 0
        with open(os.path.join(d, "b.kicad_dru"), "w", encoding="utf-8") as f:
            f.write('(rule "Screw head"\n\t(constraint hole_clearance\n\t\t(min 1.5mm)))\n(rule "JLC"\n\t(constraint hole_clearance (min 2mm)))')
        assert screw_gap(pcb) == 1.5
    assert abs(seg_seg((0, 0), (10, 0), (0, 2), (10, 2)) - 2) < 1e-9          # 평행
    assert seg_seg((0, 0), (10, 10), (0, 10), (10, 0)) == 0                    # 교차
    assert abs(seg_seg((0, 0), (1, 0), (4, 4), (4, 8)) - 5) < 1e-9             # 끝점끼리
    assert abs(seg_seg((0, 0), (0, 0), (3, 4), (6, 8)) - 5) < 1e-9             # 길이 0 선분
    assert abs(pt_seg((5, 3), (0, 0), (10, 0)) - 3) < 1e-9
    w = {"VBAT": 0.5, "/SDA|/SCL": 0.2, "Net-(U1A-K)": 0.3}
    assert pick_width("VBAT", w) == 0.5 and pick_width("/SCL", w) == 0.2
    assert pick_width("Net-(U1A-K)", w) == 0.3 and pick_width("GND", w) is None
    assert pick_width("/SDAX", w) is None                                      # 전체 일치만
    assert pick_width("+5V", {"VCC|+5V": 0.6}) == 0.6 and pick_width("+5", {"VCC|+5V": 0.6}) is None  # 정규식 오류 키도 이름 목록으로
    assert in_box([2, 2, 0, 0], (0, 0), (1, 2)) and not in_box([0, 0, 2, 2], (1, 1), (3, 1))  # 경계 포함, 한 끝이라도 밖이면 제외
    assert in_box(None, (99, 99))                                              # box 없으면 넷 전체
    clr = lambda n: 0.2
    s = lambda net, y, w=0.25: ("seg", net, "F.Cu", (0, y), (10, y), w)
    assert len(plan_gaps([s("A", 0), s("B", 0.4)], clr)) == 1                  # 간격 0.15 < 0.2
    assert plan_gaps([s("A", 0), s("B", 0.5)], clr) == []                      # 간격 0.25
    assert plan_gaps([s("A", 0), s("A", 0.1)], clr) == []                      # 같은 넷
    assert plan_gaps([s("A", 0), ("seg", "B", "B.Cu", (0, 0.1), (10, 0.1), 0.25)], clr) == []  # 다른 층
    v = ("via", "B", None, (5, 0.5), None, 0.6)
    assert len(plan_gaps([s("A", 0), v], clr)) == 1                            # 0.5-0.125-0.3=0.075
    assert len(plan_gaps([("via", "A", None, (0, 0), None, 0.6), ("via", "B", None, (0.7, 0), None, 0.6)], clr)) == 1  # 비아끼리 0.1
    assert angle_check({"routes": [{"net": "N", "pts": [[0, 0], [5, 5], [10, 5]]}]}) == []
    assert len(angle_check({"routes": [{"net": "N", "pts": [[0, 0], [5, 3]]}]})) == 1
    assert len(angle_check({"routes": [{"net": "N", "pts": [[0, 0], [5, 0], [5, 5]]}]})) == 1
    assert angle_check({"routes": [{"net": "N", "pts": [[0, 0], [0, 5], [0, 5], [5, 10]]}]}) == []        # 같은 점 연속, 실제 꺾임 45°
    assert len(angle_check({"routes": [{"net": "N", "pts": [[0, 0], [5, 0], [5, 0], [5, 5]]}]})) == 1     # 같은 점 연속, 실제 꺾임 90°
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert inside((5, 5), sq) and not inside((11, 5), sq)
    edges = list(zip(sq, sq[1:] + sq[:1]))
    assert edge_ok((2, 5), (8, 5), 0.2, edges, 0.3) and not edge_ok((0.2, 5), (8, 5), 0.2, edges, 0.3)
    print("selftest 통과")


# 4. 닫힌 파일(pcbnew)
def run_board(plan, path, check_only, replace):
    try:
        import pcbnew
    except ImportError:
        die("pcbnew 를 불러오지 못함 (KiCad 내장 python 으로 실행: kpaths.py 의 python 줄)")
    try:
        kpaths.quiet()
        b = pcbnew.LoadBoard(path)
    except Exception as e:
        die("보드를 열지 못함: %s (%s)" % (path, e))
    if b is None:  # 파일이 없거나 읽을 수 없으면 예외 대신 None 이 옴
        die("보드를 열지 못함: %s" % path)
    mm = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
    nm = pcbnew.FromMM
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    widths = plan.get("widths", {})

    # 4-1. 넷·층 확인
    def net(n):
        o = b.FindNet(n)
        if o is None:
            die("넷 없음: %s (보드의 넷 이름은 /SDA 처럼 / 가 붙을 수 있음)" % n)
        return o

    def layer(n):
        i = b.GetLayerID(n)
        if i < 0 or not pcbnew.IsCopperLayer(i):
            die("구리 층 아님: %s" % n)
        return i
    names = {r["net"] for r in plan["routes"]} | {v["net"] for v in plan.get("vias", [])}
    for n in names:
        net(n)

    def unrouted(name):  # 넷의 패드가 몇 덩어리인지 세어 (덩어리 수 - 1) 을 미연결로 봄
        c = b.GetConnectivity()
        rest = {p.m_Uuid.AsString(): p for p in b.GetPads() if p.GetNetname() == name}
        clusters = 0
        while rest:
            clusters += 1
            first = rest.pop(next(iter(rest)))
            for x in c.GetConnectedItems(first):
                rest.pop(x.m_Uuid.AsString(), None)
        return max(clusters - 1, 0)
    watch = names | {r["net"] for r in plan.get("rip", [])}
    b.BuildConnectivity()
    before = {n: unrouted(n) for n in watch}  # 지우기 전 미연결. 저장 전에 이보다 늘어난 넷이 있으면 저장 안 함

    # 4-2. 재배선: 지울 항목은 메모리에서만 지우고 저장 전까지 파일은 그대로
    if replace:
        old = [t for t in b.GetTracks() if t.GetNetname() in names]
        for t in old:
            b.Remove(t)
        print("기존 제거", len(old))
    kill = {}  # plan "rip": 넷마다 트랙(양 끝이 box 안, layer 주면 그 층만)과 비아(중심이 box 안, layer 없을 때만)를 지움. box 없으면 넷 전체
    xy = lambda p: (pcbnew.ToMM(p.x), pcbnew.ToMM(p.y))
    for r in plan.get("rip", []):
        net(r["net"])
        lid = layer(r["layer"]) if r.get("layer") else None
        for t in b.GetTracks():
            if t.GetNetname() != r["net"]:
                continue
            if t.Type() == pcbnew.PCB_VIA_T:  # layer 를 주면 다른 층을 잇는 비아는 남김
                hit = lid is None and in_box(r.get("box"), xy(t.GetPosition()))
            else:
                hit = lid in (None, t.GetLayer()) and in_box(r.get("box"), xy(t.GetStart()), xy(t.GetEnd()))
            if hit:
                kill[t.m_Uuid.AsString()] = t
    for t in kill.values():
        b.Remove(t)
    if plan.get("rip"):
        print("부분 제거", len(kill))

    # 4-3. 폭 결정과 계획 항목 목록
    def clr_of(n):  # 넷 간격 [mm] (보드 최소 간격과 넷클래스 간격 중 큰 값)
        c = max(pcbnew.ToMM(ds.m_MinClearance), pcbnew.ToMM(ns.GetEffectiveNetClass(n).GetClearance()))
        return c if c > 0 else CLR_FALLBACK
    items, segs = [], []  # items: plan_gaps 용, segs: 보드 대조용 (item, pcbnew 형상)
    for r in plan["routes"]:
        w = r.get("width")
        if w is None:
            w = pick_width(r["net"], widths)
        if w is None:
            w = pcbnew.ToMM(ns.GetEffectiveNetClass(r["net"]).GetTrackWidth())
        r["width"] = float(w)
        lid = layer(r["layer"])
        for p1, p2 in zip(r["pts"], r["pts"][1:]):
            it = ("seg", r["net"], r["layer"], tuple(map(float, p1)), tuple(map(float, p2)), r["width"])
            items.append(it)
            segs.append((it, [lid], pcbnew.SHAPE_SEGMENT(mm(*p1), mm(*p2), nm(r["width"]))))
    for v in plan.get("vias", []):
        d = v.get("d", 0.6)
        it = ("via", v["net"], None, (float(v["x"]), float(v["y"])), None, d)
        items.append(it)
        segs.append((it, list(b.GetEnabledLayers().CuStack()), pcbnew.SHAPE_CIRCLE(mm(v["x"], v["y"]), nm(d / 2))))

    # 4-4. 간격 검사: 계획끼리, 계획과 기존 패드·트랙·비아 (존 제외)
    bad = ["간격 %s ↔ %s < %.2fmm" % (desc(a), desc(c), n) for a, c, n in plan_gaps(items, clr_of)]
    bad += ["pad_vertices (%s, %s) 는 패드 구리 안이 아님: 꺾임 검사를 건너뛸 수 없음" % (x, y)
            for x, y in plan.get("pad_vertices", []) if not any(p.HitTest(mm(x, y)) for p in b.GetPads())]
    obst = [("패드 %s.%s" % (p.GetParentFootprint().GetReference(), p.GetNumber()), p)
            for p in b.GetPads()] + [("비아" if t.Type() == pcbnew.PCB_VIA_T else "트랙", t) for t in b.GetTracks()]
    hole_clr = pcbnew.ToMM(ds.m_HoleClearance)  # 다른 넷 구멍(NPTH 포함)과 구리 사이 [mm]
    holes = {id(e): hole_of(e, pcbnew) for _, e in obst}
    screw = screw_gap(path)
    heads = {id(e) for _, e in obst if screw and is_screw(e, pcbnew)}
    for it, lids, shp in segs:
        x0, y0 = it[3]
        x1, y1 = it[4] or it[3]
        for label, e in obst:
            if e.GetNetname() == it[1]:
                continue
            need = max(clr_of(it[1]), clr_of(e.GetNetname()))
            h, gap = holes[id(e)], max(hole_clr, screw) if id(e) in heads and it[1] != "GND" else hole_clr
            if h and seg_seg(it[3], it[4] or it[3], h[0], h[1]) < it[5] / 2 + h[2] + gap - 1e-6:
                bad.append("구멍 간격 %s ↔ %s 구멍 < %.2fmm" % (desc(it), label, gap))
                continue
            pad = it[5] / 2 + need
            box = (min(x0, x1) - pad, min(y0, y1) - pad, max(x0, x1) + pad, max(y0, y1) + pad)
            bb = e.GetBoundingBox()
            if (pcbnew.ToMM(bb.GetRight()) < box[0] or pcbnew.ToMM(bb.GetLeft()) > box[2]
                    or pcbnew.ToMM(bb.GetBottom()) < box[1] or pcbnew.ToMM(bb.GetTop()) > box[3]):
                continue
            for lid in lids:
                if e.IsOnLayer(lid) and e.GetEffectiveShape(lid).Collide(shp, nm(need)):
                    nn = e.GetNetname() or "(넷 없음)"
                    pos = "" if label.startswith("패드") else " @(%.2f,%.2f)" % (
                        pcbnew.ToMM(e.GetPosition().x), pcbnew.ToMM(e.GetPosition().y))
                    bad.append("간격 %s ↔ %s %s%s < %.2fmm" % (desc(it), label, nn, pos, need))
                    break
    # 4-4-1. 보드 외곽 밖, 외곽선과 간격, 트랙/비아 금지 룰 영역 (routegen 과 같은 기준)
    outlines, edges = board_outline(b, pcbnew)
    edge_clr = pcbnew.ToMM(ds.m_CopperEdgeClearance)
    keep = rule_areas(b, pcbnew)
    for it, lids, shp in segs:
        p, q = it[3], it[4] or it[3]
        if outlines and not all(any(inside(x, o) for o in outlines) for x in (p, q)):
            bad.append("외곽 밖 %s" % desc(it))
        elif not edge_ok(p, q, it[5], edges, edge_clr):
            bad.append("외곽 간격 %s < %.2fmm" % (desc(it), edge_clr))
        for z, own, name in keep:
            if it[1] in own:
                continue
            if it[0] == "via":
                hit = z.GetDoNotAllowVias() and z.Outline().Collide(mm(*p), nm(it[5] / 2))
            else:
                hit = z.GetDoNotAllowTracks() and z.IsOnLayer(lids[0]) and z.Outline().Collide(pcbnew.SEG(mm(*p), mm(*q)), nm(it[5] / 2))
            if hit:
                bad.append("금지 영역 %s (%s)" % (desc(it), name))
                break
    # 4-5. 보고. 배선 중에 부품을 옮기고 배치 검사를 잊으면 끝에 가서야 드러나므로 여기서 알림 (판정에는 넣지 않음)
    import layout
    layout.K.update(layout.load_cfg(os.path.dirname(os.path.abspath(path))))
    moved = [x for x in layout.check(b) if x[0].startswith("배치")]
    if moved:
        print("\n".join(layout.report(moved, "배선 전에 고칠 배치 위반")))
    print("간격 검사: 계획 %d개 · 위반 %d" % (len(items), len(bad)))
    show(bad)
    if bad:
        print("→ 간격 위반으로 생성 안 함 (보드 파일 그대로)")
        return len(bad)
    if check_only:
        return 0

    # 4-6. 생성
    n = 0
    for r in plan["routes"]:
        for (x1, y1), (x2, y2) in zip(r["pts"], r["pts"][1:]):
            if (x1, y1) == (x2, y2):
                continue
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(mm(x1, y1)); t.SetEnd(mm(x2, y2)); t.SetWidth(nm(r["width"]))
            t.SetLayer(layer(r["layer"])); t.SetNet(net(r["net"]))
            b.Add(t); n += 1
    for v in plan.get("vias", []):
        o = pcbnew.PCB_VIA(b)
        o.SetPosition(mm(v["x"], v["y"])); o.SetViaType(pcbnew.VIATYPE_THROUGH); o.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        o.SetWidth(nm(v.get("d", 0.6))); o.SetDrill(nm(v.get("drill", 0.3))); o.SetNet(net(v["net"]))
        b.Add(o); n += 1
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())

    # 4-7. 연결 확인. 존 없는 넷의 미연결이 생성 전보다 늘면(rip, --replace-nets 로 지운 연결을 plan 이 다시 잇지 못함) 저장 안 함
    b.BuildConnectivity()
    zone_nets = {z.GetNetname() for z in b.Zones()}
    unconn, worse = 0, []
    for name in sorted(watch):
        k = unrouted(name)
        if name in zone_nets:
            print("%s: 미연결 %d (존 채움 뒤 확인)" % (name, k)
                  + ("  → 존을 다 넣고 채운 뒤에도 남으면 zonestitch.py 로 섬 잇는 비아 계획" if k else ""))
        else:
            print("%s: 미연결 %d" % (name, k))
            unconn += k
            if k > before[name]:
                worse.append("%s %d→%d" % (name, before[name], k))
    if worse:
        print("→ 미연결이 생성 전보다 늘어 저장 안 함 (보드 파일 그대로): %s" % ", ".join(worse))
        print("  지운 연결을 다시 잇는 경로를 같은 plan 에 넣고 다시 실행")
        return unconn
    # 4-8. 저장. 바로 전 파일을 .bak 으로 남김 (되돌리기: .bak 을 원래 이름으로 복사)
    shutil.copy2(path, path + ".bak")
    pcbnew.SaveBoard(path, b)
    print("생성", n, "→", path, "(이전 파일: %s.bak)" % os.path.basename(path))
    return unconn


# 5. 열린 보드(IPC)
def run_ipc(plan, plan_path, replace, check_only):
    try:
        from kipy import KiCad
        from kipy.board_types import Track, Via
        from kipy.geometry import Vector2
        from kipy.proto.board.board_types_pb2 import BoardLayer
        b = KiCad().get_board()
    except Exception as e:
        die("열린 KiCad 보드에 연결하지 못함: %s" % e)
    nets = {n.name: n for n in b.get_nets()}
    LAYER = {"F.Cu": BoardLayer.BL_F_Cu, "B.Cu": BoardLayer.BL_B_Cu}
    for r in plan["routes"]:
        if r.get("width") is None:
            die("width 없음: %s (열린 보드 방식은 항목마다 width 필수)" % r["net"])
        if r["layer"] not in LAYER:
            die("열린 보드 방식은 F.Cu/B.Cu 만 지원: %s" % r["layer"])
    names = {r["net"] for r in plan["routes"]} | {v["net"] for v in plan.get("vias", [])}
    for n in names:
        if n not in nets:
            die("넷 없음: %s (보드의 넷 이름은 /SDA 처럼 / 가 붙을 수 있음)" % n)
    if plan.get("rip"):
        die("rip 은 닫힌 파일(--board)만 지원")
    # 5-1. 간격 검사: 열린 보드를 저장하고 그 파일로 닫힌 파일 검사(--check --board)를 KiCad 내장 python 으로 돌림. 위반이면 넣지 않음
    b.save()
    path = os.path.join(b.get_project().path, b.name)
    kpy, _ = kpaths.locate("python")
    if not kpy or not os.path.isfile(path):
        print("간격 검사 건너뜀(KiCad 내장 python 이나 보드 파일 %s 를 못 찾음). 넣은 뒤 DRC 로 확인" % path)
    else:
        r = subprocess.run([str(kpy), os.path.abspath(__file__), plan_path, "--check", "--board", path] + (["--replace-nets"] if replace else []),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        for ln in [ln for ln in r.stdout.splitlines() if ln.strip() and "swig/python" not in ln and "보드 파일 그대로" not in ln][1:]:  # 첫 줄(각도 검사)은 위에서 이미 출력
            print(ln)
        if r.returncode:
            print("→ 간격 위반으로 생성 안 함 (열린 보드 그대로)" if r.returncode == 1 else "→ 간격 검사 실행 못 함: %s" % r.stderr.strip()[-300:])
            sys.exit(r.returncode)
    if check_only:
        return
    if replace:
        old = [t for t in b.get_tracks() if t.net.name in names] + [v for v in b.get_vias() if v.net.name in names]
        b.remove_items(old)
        print("기존 제거", len(old))
    items = []
    for r in plan["routes"]:
        pts = r["pts"]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            t = Track()
            t.start = Vector2.from_xy_mm(x1, y1); t.end = Vector2.from_xy_mm(x2, y2)
            t.width = int(r["width"] * 1e6); t.layer = LAYER[r["layer"]]; t.net = nets[r["net"]]
            items.append(t)
    for v in plan.get("vias", []):
        o = Via()
        o.position = Vector2.from_xy_mm(v["x"], v["y"])
        o.diameter = int(v.get("d", 0.6) * 1e6); o.drill_diameter = int(v.get("drill", 0.3) * 1e6)
        o.net = nets[v["net"]]
        items.append(o)
    b.create_items(items)
    b.refill_zones()
    b.save()
    print("생성", len(items))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in argv:
        return selftest()
    if len(argv) < 2 or argv[1].startswith("--"):
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    board = None
    if "--board" in argv:
        i = argv.index("--board")
        if i + 1 >= len(argv):
            die("--board 뒤에 보드 파일 경로가 필요함")
        board = argv[i + 1]
    try:
        plan = json.load(open(argv[1], encoding="utf-8"))
        plan["routes"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        die("plan 을 읽지 못함: %s (%s)" % (argv[1], e))
    check, replace = "--check" in argv, "--replace-nets" in argv
    bad = angle_check(plan)
    nseg = sum(len(r["pts"]) - 1 for r in plan["routes"])
    print("세그먼트 %d · 비아 %d · 각도 위반 %d" % (nseg, len(plan.get("vias", [])), len(bad)))
    show(bad)
    if bad:
        sys.exit(1)
    if board is not None:
        sys.exit(1 if run_board(plan, board, check, replace) else 0)
    run_ipc(plan, argv[1], replace, check)


if __name__ == "__main__":
    try:
        main(sys.argv)
    except SystemExit:
        raise
    except Exception as e:  # 예상 밖 오류는 트레이스백 대신 한 줄로 알리고 2로 종료
        die("실행 못 함: %s: %s" % (type(e).__name__, e))
