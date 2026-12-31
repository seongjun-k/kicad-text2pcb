# 완성된 보드의 기하 검사 — 외곽 밖 부품, 배선 각도, 차동쌍 경로 길이차 (닫힌 보드 파일, KiCad 내장 python = $KPY)
# 사용: "$KPY" boardcheck.py <board.kicad_pcb>      → 표준출력에 JSON 한 덩어리 (gate.py 가 읽음)
#       python boardcheck.py --selftest              (pcbnew 없이 도는 자체 점검)
#   outside  몸체(Fab)+패드가 보드 외곽 밖으로 나간 부품. 풋프린트의 금지영역·코트야드가 나간 것은 세지 않음
#   angles   45° 배수가 아닌 세그먼트, 45° 넘는 꺾임, 호. 같은 넷 패드 구리 안에 묻힌 꺾임은 제외
#   pairs    차동쌍마다 양 끝 부품의 패드 중심에서 패드 중심까지 최단 경로 길이 [mm] 와 길이차.
#            비아로 내려간 높이는 한도를 좁게 둔 쌍(diffpair_rules 의 skew_mm, USB3/PCIe/HDMI 등)에만 더함
#            넷 전체 길이가 아님: 커넥터 핀 둘을 묶는 가지는 경로에 들지 않고 stub 으로 따로 적음
#            한도는 design-defaults.json 의 diffpair_skew_mm (보드 폴더 design-rules.json 으로 덮어씀)
#            임피던스: P 선을 0.2mm 마다 짚어 그 자리의 선폭·N 선까지 간격으로 Zdiff 를 계산(impedance.py 와 같은 식),
#            목표(diffpair_z_ohm) ± 허용(diffpair_z_tol) 안인 길이 비율 z_frac. 패드에서 2mm 안(팬아웃)은 제외.
#            패드-패드 경로가 Z_SHORT_MM 이하인 쌍은 재지 않고 통과(z_short)
#            외층(F.Cu·B.Cu) 마이크로스트립만 계산하고, 스택업은 보드 파일의 stackup 절에서 읽음
#            쌍마다 다른 목표는 diffpair_rules (이름 정규식 → z_ohm, skew_mm)
#            기준면(4층 이상): 외층 선 바로 안쪽 층에 존 구리가 없는 가장 긴 연속 구간 ref_gap [mm] 과, GND 가 아닌 존 위를 지난 길이 ref_other
#   pad_numbers  풋프린트별 패드 번호 목록 (번호 없는 패드 제외, 핀-패드 번호 검사용)
#   back     뒷면에 놓인 부품 참조 목록 (gate.py 겹침 검사에서 앞뒷면 쌍을 빼는 데 씀)
#   keepout  금지 영역(풋프린트 안의 것 포함) 수와 그 안에 놓인 선, 비아. 붓기를 허용한 보드 영역은 전력 존 보호용(packs/power-stage.md)이라 뺌
#   chains   직렬 커패시터(저항)로 나뉜 차동쌍을 양 끝 부품까지 합쳐 잰 길이와 길이차. 합쳐 잰 쌍은 pairs 에 chained 표시
#   ep       GND 에 붙은 IC 바닥 패드 수(checked)와 그 안의 비아가 모자란 것(few). 4mm2 이상은 EP_VIAS 개, 작은 노출 패드는 1개
#   vias     작은 부품 패드 안에 뚫린 비아(in_pad)와 겹쳐 뚫리는 드릴(overlap), 검사한 비아 수(checked)
#   screws   나사 홀: 도금인데 GND 도 케이스 넷도 아닌 것(bare), 비도금(npth), 케이스 넷에 붙은 것(chassis)
#   gnd_plane  존이 GND 하나뿐인 내층(기준면) 목록과, 그 층에 놓인 다른 넷 트랙의 넷별 길이 [mm]
# 종료 코드: 0 실행함(위반 여부는 JSON 으로 판단) / 2 실행 못 함
import sys, os, re, math, json, heapq, collections

try:
    import pcbnew
except ImportError:  # --selftest 는 pcbnew 없이 돎
    pcbnew = None
import layout, impedance, kpaths
from gate import diff_pair_nets
from place import is_gnd
from route import rule_areas

SNAP = 0.01  # [mm] 이 안에서 만나는 끝점은 같은 점으로 봄


# 1. 꺾임 각 [°]: 한 점에서 뻗어나가는 두 방향각 사이. 직진이면 0
def turn(a1, a2):
    return 180 - abs((a1 - a2 + 180) % 360 - 180)


# 2. 각도 검사. segs = [(net, layer, x1, y1, x2, y2)], pads = [(net, (x0, y0, x1, y1))] → 위반 문장 목록
def angle_bad(segs, pads, arcs=0):
    bad = ["호 %d개" % arcs] if arcs else []
    ends = collections.defaultdict(list)
    for net, layer, x1, y1, x2, y2 in segs:
        a = math.degrees(math.atan2(y2 - y1, x2 - x1))
        if abs(a / 45 - round(a / 45)) > 0.02:
            bad.append("각도 %s @(%.2f,%.2f) %.1f°" % (net, x1, y1, a))
        ends[(net, layer, round(x1, 2), round(y1, 2))].append(a)
        ends[(net, layer, round(x2, 2), round(y2, 2))].append((a + 180) % 360)
    for (net, layer, x, y), a in ends.items():
        if len(a) != 2 or turn(a[0], a[1]) <= 46:
            continue
        if any(n == net and r[0] <= x <= r[2] and r[1] <= y <= r[3] for n, r in pads):
            continue
        bad.append("꺾임 %s @(%.2f,%.2f) %.0f°" % (net, x, y, turn(a[0], a[1])))
    return bad


# 3. 최단 경로 길이. edges = [(a, b, 길이)], src·dst 는 노드 집합. 이어지지 않으면 None
def shortest(edges, src, dst):
    adj = collections.defaultdict(list)
    for a, b, w in edges:
        adj[a].append((b, w))
        adj[b].append((a, w))
    dist = {s: 0.0 for s in src}
    pq = [(0.0, i, s) for i, s in enumerate(src)]
    n = len(pq)
    while pq:
        d, _, u = heapq.heappop(pq)
        if d > dist.get(u, 1e18):
            continue
        if u in dst:
            return d
        for v, w in adj[u]:
            if d + w < dist.get(v, 1e18):
                dist[v] = d + w
                n += 1
                heapq.heappush(pq, (d + w, n, v))
    return None


# 4. 한 넷의 그래프: 트랙 끝점이 노드, 비아는 층 사이를 구리 높이 차(depth {층 이름: mm}, 비어 있으면 0)로 잇고, 패드는 그 구리 안의 끝점과 중심까지 거리로 이음
#    shortcut: 다른 세그먼트의 중간에 닿는 T 분기는 잇지 못함(경로 없음으로 나옴). 그런 보드가 나오면 세그먼트를 쪼개 넣을 것
def net_graph(b, name, depth):
    mm = pcbnew.ToMM
    edges, nodes, total = [], set(), 0.0
    cu = list(b.GetEnabledLayers().CuStack())
    for t in b.GetTracks():
        if t.GetNetname() != name:
            continue
        if t.Type() == pcbnew.PCB_VIA_T:
            p = (round(mm(t.GetPosition().x), 2), round(mm(t.GetPosition().y), 2))
            ls = [l for l in cu if t.IsOnLayer(l)]
            edges += [((p, a), (p, c), abs(depth.get(b.GetLayerName(a), 0.0) - depth.get(b.GetLayerName(c), 0.0))) for a, c in zip(ls, ls[1:])]
            nodes |= {(p, l) for l in ls}
            continue
        a = ((round(mm(t.GetStart().x), 2), round(mm(t.GetStart().y), 2)), t.GetLayer())
        c = ((round(mm(t.GetEnd().x), 2), round(mm(t.GetEnd().y), 2)), t.GetLayer())
        edges.append((a, c, mm(t.GetLength())))
        nodes |= {a, c}
        total += mm(t.GetLength())
    return edges, nodes, total


def pad_nodes(fp, name, nodes):  # 부품의 그 넷 패드마다 (패드 노드, [(패드 구리 안의 끝점, 패드 중심까지 직선 거리)])
    out = []
    for p in fp.Pads():
        if p.GetNetname() != name:
            continue
        r = layout.box(p.GetBoundingBox())
        c = layout.mid(r)
        out.append((("pad", fp.GetReference(), p.GetNumber()),
                    [(n, math.dist(n[0], c)) for n in nodes if p.IsOnLayer(n[1]) and r[0] - SNAP <= n[0][0] <= r[2] + SNAP and r[1] - SNAP <= n[0][1] <= r[3] + SNAP]))
    return out


# 4-0. 부품 fa 의 패드 중심에서 fb 의 패드 중심까지 한 넷의 최단 길이. 패드 안의 꺾임은 중심까지 직선으로 침
#      (패드 안 끝점을 길이 0 으로 이으면 패드 끝에서 꺾은 선만 짧게 나와 QFN 패드에서 0.35mm 까지 어긋남)
def pad_path(graph, name, fa, fb):
    edges, nodes, _ = graph
    pa, pb = pad_nodes(fa, name, nodes), pad_nodes(fb, name, nodes)
    return shortest(edges + [(k, n, d) for k, ns in pa + pb for n, d in ns], [k for k, _ in pa], {k for k, _ in pb})


EP_PKG = re.compile(r"[QD]FN|SON|SOP|SOIC|QFP|LFCSP", re.I)  # 바닥 패드로 열을 빼는 IC 패키지 (센서 모듈처럼 납땜을 권하지 않는 바닥 패드는 뺌)
EP_SMALL, EP_RATIO = 1.0, 3  # 작은 노출 패드로 보는 최소 면적 [mm2] 와 그 부품 패드 면적 중앙값의 배수. 비아 1개 이상 (16개 보드의 1~4mm2 패드 8개 중 0개인 것은 ADA4930 2개뿐, 2026-12-31 측정)
IN_PAD_AREA = 1.5  # [mm2] 이보다 작은 땜납 패드(0805 이하) 안의 비아를 잡음. 0.2mm 구멍 부피가 땜납(두께 0.12mm 의 절반)의 반을 넘는 크기
IN_PAD_DEEP = 0.05  # [mm] 비아 구멍이 패드에 이만큼 넘게 들어와야 셈 (보드 16장에서 스치기만 한 것 0.03 이하, 들어온 것 0.4, 2026-12-31 측정)
CHASSIS = re.compile(r"CHASSIS|EARTH|SHIELD|CASE|FRAME|(?:^|/)PE$", re.I)  # 회로 GND 와 나눈 케이스 넷
EP_AREA, EP_VIAS = 4.0, 4  # 검사하는 바닥 패드 최소 면적 [mm2], 최소 비아 수 (임의 값. 과거 보드의 4mm2 이상 패드 112개 중 25개가 못 미침, 2026-12-24 측정)
Z_SHORT_MM = 5.0  # [mm] 패드-패드 경로가 이 길이 이하인 차동쌍은 임피던스 검사 통과로 셈


def exposed_pad(f):  # IC 의 노출 패드(가장 큰 패드)와 그 안에 있어야 할 비아 수, 없으면 (None, 0). routegen 의 열 비아도 같은 기준을 씀
    ps = [p for p in f.Pads() if p.GetNumber() and p.GetLayerSet().CuStack()] if re.match(r"(U|IC|PS)\d", f.GetReference()) and EP_PKG.search(str(f.GetFPID().GetLibItemName())) else []
    ar = sorted((pcbnew.ToMM(p.GetSize().x) * pcbnew.ToMM(p.GetSize().y), i) for i, p in enumerate(ps))
    if len(ps) < 5 or ar[-1][0] < EP_AREA and ar[-1][0] < max(EP_SMALL, EP_RATIO * ar[len(ar) // 2][0]):
        return None, 0
    return ps[ar[-1][1]], EP_VIAS if ar[-1][0] >= EP_AREA else 1


STACK2_DEFAULT = (1.51, 0.035, 4.5)  # stackup 절 없는 2층 보드의 (h, t [mm], er): JLC 1.6mm FR4 1oz 기본 (90Ω 차동 ≈ 폭 0.37 간격 0.11)


def stack_layers(text):  # 보드 파일의 stackup 절 → [(이름, 종류, 두께 [mm], er)]
    m = re.search(r"\(stackup(.*?)\n\t\t\)", text, re.S)
    num = lambda blk, key: (lambda g: float(g.group(1)) if g else None)(re.search(r"\(%s ([\d.]+)\)" % key, blk))
    return [(n, t, num(blk, "thickness"), num(blk, "epsilon_r"))
            for n, t, blk in re.findall(r'\(layer "([^"]+)"\s*\(type "([^"]+)"\)(.*?)(?=\(layer "|\Z)', m.group(1), re.S)] if m else []


def cu_depth(text):  # {구리 층 이름: 윗면부터 깊이 [mm]}, stackup 절이 없으면 {}
    out, z = {}, 0.0
    for name, kind, t, _ in stack_layers(text):
        if kind == "copper":
            out[name] = round(z, 4)
        z += t or 0.0
    return out


# 5-0. {외층 이름: (h, t, er)} [mm]. 외층 바로 안쪽 유전체 한 장을 기준면까지 거리로 봄
def outer_stack(text):
    ls = stack_layers(text)
    cu = [i for i, l in enumerate(ls) if l[1] == "copper"]
    out = {}
    for i, j in ((cu[0], cu[0] + 1), (cu[-1], cu[-1] - 1)) if len(cu) >= 2 else ():
        d = ls[j]
        if d[1] in ("prepreg", "core") and d[2] and d[3] and ls[i][2]:
            out[ls[i][0]] = (d[2], ls[i][2], d[3])
    return out


def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L))
    return math.hypot(px - x1 - t * dx, py - y1 - t * dy)


# 5-1. 임피던스 표본. segP·segN = [(layer 이름, x1, y1, x2, y2, 폭)], pads = 두 넷 패드 중심, stack = outer_stack 결과
#      → (목표 안 길이 비율, Z 최소, Z 최대) 또는 None(잴 표본 없음). 외층이 아니거나 짝 선이 1.5mm 밖이면 목표 밖으로 셈
#      표본이 전부 패드 clear 안(짝 선 전체가 짧음)이면 (1.0, None, None): 몇 mm 짜리 구간의 임피던스 불연속은 신호에 영향이 없어 통과로 셈
def z_profile(segP, segN, pads, stack, target, tol, step=0.2, clear=2.0):
    good = tot = near_pad = 0
    zs = []
    for layer, x1, y1, x2, y2, w in segP:
        n = max(1, int(math.hypot(x2 - x1, y2 - y1) / step))
        for i in range(n):
            x, y = x1 + (x2 - x1) * (i + 0.5) / n, y1 + (y2 - y1) * (i + 0.5) / n
            if any(math.hypot(x - px, y - py) < clear for px, py in pads):
                near_pad += 1
                continue
            tot += 1
            near = min(((seg_dist(x, y, a, b, c, d), wn) for l, a, b, c, d, wn in segN if l == layer), default=None)
            if layer not in stack:
                continue
            h, t, er = stack[layer]
            if near is None or near[0] - (w + near[1]) / 2 > 1.5:  # 짝 선이 같은 층에 없거나 1.5mm 넘게 떨어진 곳은 결합 없는 두 선, Zdiff = 2 x 단일 선 Z0
                z = 2 * impedance.microstrip(w, h, t, er)[0]
            else:
                wa = (w + near[1]) / 2
                gap = near[0] - wa
                if gap < 0.01:
                    continue
                z = impedance.diff_microstrip(wa, gap, h, t, er)
            zs.append(z)
            good += abs(z - target) <= tol * target
    if not tot and near_pad:
        return (1.0, None, None)
    return (good / tot, min(zs), max(zs)) if tot and zs else None


# 4-1. 쌍 이름에 맞는 (목표 임피던스, 길이차 한도). diffpair_rules 의 첫 일치 항목, 없는 값은 공통값
def pair_rule(base, K):
    r = next((v for k, v in K["diffpair_rules"].items() if re.search(k, base.upper())), {})
    return r.get("z_ohm", K["diffpair_z_ohm"]), r.get("skew_mm", K["diffpair_skew_mm"])


# 4-2. 기준면 표본. segs = [(층, x1, y1, x2, y2)], under(층, x, y) → 바로 안쪽 층의 존 넷 이름, 구리가 없으면 None, 외층이 아니면 ""
#      → (구리 없는 최장 연속 길이, 그 끝 좌표, {GND 아닌 넷: 길이}). shortcut: 세그먼트를 넘어 이어지는 빈 구간은 따로 셈, 꺾인 곳에서 놓치면 합칠 것
def ref_profile(segs, under, step=0.1):
    gap, at, other = 0.0, None, collections.defaultdict(float)
    for layer, x1, y1, x2, y2 in segs:
        n = max(1, int(math.hypot(x2 - x1, y2 - y1) / step))
        d = math.hypot(x2 - x1, y2 - y1) / n
        run = 0.0
        for i in range(n):
            x, y = x1 + (x2 - x1) * (i + 0.5) / n, y1 + (y2 - y1) * (i + 0.5) / n
            net = under(layer, x, y)
            run = run + d if net is None else 0.0
            if run > gap:
                gap, at = run, (round(x, 2), round(y, 2))
            if net and not is_gnd(net):
                other[net] += d
    return round(gap, 2), at, {k: round(v, 1) for k, v in other.items()}


def ref_under(b):  # 보드 → ref_profile 의 under. 4층 미만이거나 안쪽 층에 존이 없으면 None
    cu = list(b.GetEnabledLayers().CuStack())
    if len(cu) < 4:
        return None
    fills = {name: [(z.GetNetname(), pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(l))) for z in b.Zones() if not z.GetIsRuleArea() and z.IsOnLayer(l)]
             for name, l in ((b.GetLayerName(cu[0]), cu[1]), (b.GetLayerName(cu[-1]), cu[-2]))}
    if not all(fills.values()):
        return None

    def under(layer, x, y):
        if layer not in fills:
            return ""
        q = pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
        return next((n for n, ps in fills[layer] if ps.Contains(q)), None)
    return under


# 5. 차동쌍 하나를 재는 함수. 양 끝은 두 넷에 모두 패드가 있는 부품 중 P 경로가 가장 긴 두 개
def measure_pair(b, base, np_, nn, limit, stack, zt, ztol, depth):
    nets = [(f, {p.GetNetname() for p in f.Pads()}) for f in b.GetFootprints()]  # FOOTPRINT 는 해시 안 됨
    fps = [f for f, ns in nets if {np_, nn} <= ns]
    out = dict(pair=base, p=np_, n=nn, limit=limit, measured=False)
    # 직렬 부품(저항 2개 등)에서 끝나는 쌍: 두 넷에 모두 걸린 부품이 1개면 반대쪽 끝은 P 넷, N 넷에 하나씩 걸린 부품
    sides = [[f for f, ns in nets if n in ns and not {np_, nn} <= ns] for n in (np_, nn)] if len(fps) == 1 else None
    series = bool(sides) and len(sides[0]) == 1 and len(sides[1]) == 1
    if len(fps) < 2 and not series:
        return dict(out, reason="두 넷에 모두 걸린 부품이 2개 미만")
    g = {}
    for name in (np_, nn):
        edges, nodes, total = net_graph(b, name, depth)
        g[name] = (edges, nodes, total)

    def length(name, fa, fb):
        return pad_path(g[name], name, fa, fb)
    best = None
    for i, fa in enumerate(fps):
        for fb in fps[i + 1:]:
            lp = length(np_, fa, fb)
            if lp is not None and (best is None or lp > best[0]):
                best = (lp, fa, fb)
    if series:
        lp = length(np_, fps[0], sides[0][0])
        best = None if lp is None else (lp, fps[0], sides[0][0])
    if best is None:
        return dict(out, reason="P 넷 경로 없음(미배선이거나 세그먼트 중간 분기)")
    lp, fa, fb = best
    ln = length(nn, fa, sides[1][0] if series else fb)
    if ln is None:
        return dict(out, reason="N 넷 경로 없음(미배선이거나 세그먼트 중간 분기)")
    mm = pcbnew.ToMM
    seg = lambda name: [(b.GetLayerName(t.GetLayer()), mm(t.GetStart().x), mm(t.GetStart().y), mm(t.GetEnd().x), mm(t.GetEnd().y), mm(t.GetWidth()))
                        for t in b.GetTracks() if t.GetNetname() == name and t.Type() != pcbnew.PCB_VIA_T]
    pc = [(mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in b.GetPads() if p.GetNetname() in (np_, nn)]
    # Z_SHORT_MM 이하 구간은 임피던스가 어긋나도 반사가 무시할 수준이라 통과로 셈 (USB HS 상승 500ps 기준 임계 길이 약 12mm)
    z = (1.0, None, None) if max(lp, ln) <= Z_SHORT_MM else z_profile(seg(np_), seg(nn), pc, stack, zt, ztol)
    zinfo = dict(z_measured=False, z_reason="외층 스택업 없음" if not stack else "잴 구간 없음") if z is None else dict(
        z_measured=True, z_frac=round(z[0], 3), z_min=None, z_max=None, z_short=True) if z[1] is None else dict(
        z_measured=True, z_frac=round(z[0], 3), z_min=round(z[1], 1), z_max=round(z[2], 1))
    fb_ref = fb.GetReference() + ("/" + sides[1][0].GetReference() if series else "")
    return dict(out, measured=True, ends=[fa.GetReference(), fb_ref], lenP=round(lp, 3), lenN=round(ln, 3),
                skew=round(abs(lp - ln), 3), stubP=round(g[np_][2] - lp, 3), stubN=round(g[nn][2] - ln, 3),
                z_target=zt, z_tol=ztol, **zinfo)


# 5-1-1. 직렬 부품으로 나뉜 쌍 찾기. dps = diff_pair_nets 결과, two = [(참조, {넷 둘})]
#        → [(앞 쌍, 뒤 쌍, (P 선 부품, 앞 넷, 뒤 넷), (N 선 부품, 앞 넷, 뒤 넷))]. 뒤 쌍은 P/N 이 바뀌어 있어도 부품을 따라 이음
def series_links(dps, two):
    of = {n: (i, k) for i, d in enumerate(dps) for k, n in enumerate(d[1:])}
    got = {}
    for ref, nets in sorted(two):
        a, c = sorted((n for n in nets if n in of), key=lambda n: of[n]) if len(nets & set(of)) == 2 else (None, None)
        if a and of[a][0] != of[c][0]:
            got.setdefault((of[a][0], of[c][0]), {}).setdefault(of[a][1], (ref, a, c))
    return [(dps[i], dps[j], v[0], v[1]) for (i, j), v in sorted(got.items()) if len(v) == 2 and v[0][2] != v[1][2]]


# 5-1-2. 직렬 부품 양쪽을 합쳐 재는 함수. 양 끝은 그 쌍의 두 넷에 모두 걸린 부품 중 직렬 부품에서 가장 먼 것. 재지 못하면 None
def measure_chain(b, link, limit, depth):
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    tot, ends = [0.0, 0.0], []
    for side in (0, 1):
        legs = [(q[1 + side], fps[q[0]]) for q in link[2:]]
        g = {n: net_graph(b, n, depth) for n, _ in legs}
        best = None
        for f in fps.values():
            if {n for n, _ in legs} <= {p.GetNetname() for p in f.Pads()}:
                ls = [pad_path(g[n], n, c, f) for n, c in legs]
                if None not in ls and (best is None or ls[0] > best[0][0]):
                    best = (ls, f.GetReference())
        if best is None:
            return None
        tot = [t + v for t, v in zip(tot, best[0])]
        ends.append(best[1])
    return dict(pair="%s+%s" % (link[0][0], link[1][0]), measured=True, ends=ends, via=[q[0] for q in link[2:]], limit=limit,
                lenP=round(tot[0], 3), lenN=round(tot[1], 3), skew=round(abs(tot[0] - tot[1]), 3), stubP=0.0, stubN=0.0)


# 5-1-3. 겹쳐 뚫리는 드릴 쌍. holes = [(x, y, 반지름, 넷, 주인)]. 같은 부품 안의 구멍끼리는 풋프린트가 정한 모양이라 뺌
def drill_overlaps(holes):
    hs, out = sorted(holes), []
    for i, a in enumerate(hs):
        for c in hs[i + 1:]:
            if c[0] - a[0] > a[2] + 5:  # 반지름 5mm 넘는 구멍은 없다고 봄
                break
            if (a[4] != c[4] or not a[4]) and math.dist(a[:2], c[:2]) < a[2] + c[2] - 0.001:
                out.append("%s @(%.2f,%.2f) 와 @(%.2f,%.2f)" % (a[3] or "넷 없음", a[0], a[1], c[0], c[1]))
    return out


# 5-2. 버스 길이. lens = {넷: 길이 또는 None}, groups = length_groups → [{name, nets, ref, lo, hi, bad, lost}]. 기준이 없으면 모두 lost
def bus_check(lens, groups):
    out = []
    for name, g in groups.items():
        ref = [v for n, v in lens.items() if re.search(g["ref"], n)]
        ref = None if not ref or None in ref else sum(ref) / len(ref)
        mine = {n: v for n, v in sorted(lens.items()) if re.search(g["nets"], n)}
        diff = {n: round(v - ref, 2) for n, v in mine.items() if v is not None and ref is not None}
        out.append(dict(name=name, nets=len(mine), ref=ref and round(ref, 2), lo=g["min_mm"], hi=g["max_mm"], lost=sorted(set(mine) - set(diff)),
                        bad={n: d for n, d in diff.items() if not g["min_mm"] - 1e-6 <= d <= g["max_mm"] + 1e-6}))
    return out


def net_length(b, name, depth):  # 그 넷이 걸린 두 IC 사이 패드-패드 경로 길이(비아 높이 포함) 중 가장 긴 것 [mm], 이어지지 않으면 None
    fps = [f for f in b.GetFootprints() if re.match(r"(U|IC|J)\d", f.GetReference()) and any(p.GetNetname() == name for p in f.Pads())]
    edges, nodes, _ = net_graph(b, name, depth)
    pn = [pad_nodes(f, name, nodes) for f in fps]
    extra = [(k, n, d) for ps in pn for k, ns in ps for n, d in ns]
    ls = [shortest(edges + extra, [k for k, _ in a], {k for k, _ in c}) for i, a in enumerate(pn) for c in pn[i + 1:]]
    return None if not ls or None in ls else max(ls)


# 6. 보드 전체 검사 → JSON 으로 낼 dict
def run(path):
    kpaths.quiet()
    b = pcbnew.LoadBoard(path)
    mm = pcbnew.ToMM
    K = layout.load_cfg(os.path.dirname(os.path.abspath(path)))
    # 6-1. 외곽 밖: 몸체+패드 사각형의 네 꼭짓점이 보드 외곽 다각형 안에 있는지
    #      가장자리 부품(edge_parts: 커넥터, 버튼)은 몸체가 가장자리 밖으로 나오는 것이 정상이라 패드만 봄
    poly = pcbnew.SHAPE_POLY_SET()
    outside = []
    edge = re.compile(K["edge_parts"])
    if b.GetBoardPolygonOutlines(poly, False):
        pt = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
        for f in b.GetFootprints():
            ps = [layout.box(p.GetBoundingBox()) for p in f.Pads()]
            r = ((min(q[0] for q in ps), min(q[1] for q in ps), max(q[2] for q in ps), max(q[3] for q in ps))
                 if ps and (edge.match(f.GetReference()) or any(z.GetIsRuleArea() for z in f.Zones())) else layout.outline(f))  # 금지 영역이 든 안테나 모듈은 안테나를 기판 밖으로 내는 것이 정상
            if not all(poly.Contains(pt(x, y), -1, pcbnew.FromMM(SNAP)) for x in (r[0], r[2]) for y in (r[1], r[3])):
                outside.append(f.GetReference())
    # 6-2. 각도
    tr = [t for t in b.GetTracks() if t.Type() != pcbnew.PCB_VIA_T]
    segs = [(t.GetNetname(), t.GetLayer(), mm(t.GetStart().x), mm(t.GetStart().y), mm(t.GetEnd().x), mm(t.GetEnd().y))
            for t in tr if t.Type() != pcbnew.PCB_ARC_T and t.GetLength() > 0]
    pads = [(i.GetNetname(), layout.box(i.GetBoundingBox())) for i in list(b.GetPads()) + [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]]  # 비아 안의 꺾임은 구리에 덮임
    bad = angle_bad(segs, pads, sum(1 for t in tr if t.Type() == pcbnew.PCB_ARC_T))
    # 6-3. 차동쌍
    names = [n for n in b.GetNetsByName().keys()]
    names = [str(n) for n in names if str(n)]
    text = open(path, encoding="utf-8", errors="replace").read()
    stack, depth = outer_stack(text), cu_depth(text)
    assumed = not stack and b.GetCopperLayerCount() == 2
    if assumed:  # 2층은 보드 파일에 stackup 절이 없는 경우가 많아 JLC 기본 2층으로 보고 잼
        stack = {"F.Cu": STACK2_DEFAULT, "B.Cu": STACK2_DEFAULT}
    pairs, under = [], ref_under(b)
    for base, pn, nn in diff_pair_nets(names):
        zt, skew = pair_rule(base, K)
        ref = {}
        if under:
            r = [ref_profile([(b.GetLayerName(t.GetLayer()), mm(t.GetStart().x), mm(t.GetStart().y), mm(t.GetEnd().x), mm(t.GetEnd().y))
                              for t in tr if t.GetNetname() == n], under) for n in (pn, nn)]
            w = max(r, key=lambda v: v[0])
            ref = dict(ref_gap=w[0], ref_at=w[1], ref_limit=K["diffpair_ref_gap_mm"], ref_other={k: max(v[2].get(k, 0) for v in r) for v0 in r for k in v0[2]})
        pairs.append(dict(measure_pair(b, base, pn, nn, skew, stack, zt, K["diffpair_z_tol"], depth if skew < K["diffpair_skew_mm"] else {}), z_stack_assumed=assumed, **ref))
    # 직렬 커패시터 양쪽을 합친 길이차. 한도는 두 쌍 중 좁은 쪽
    chains = []
    two = [(f.GetReference(), {p.GetNetname() for p in f.Pads()}) for f in b.GetFootprints() if re.match(r"[CR]\d", f.GetReference()) and len(f.Pads()) == 2]
    for ln in series_links(diff_pair_nets(names), two):
        skew = min(pair_rule(q[0], K)[1] for q in ln[:2])
        c = measure_chain(b, ln, skew, depth if skew < K["diffpair_skew_mm"] else {})
        if c:
            chains.append(c)
            for p in pairs:
                p["chained"] = p.get("chained", False) or p["pair"] in (ln[0][0], ln[1][0])
    # 버스 길이: 규칙에 걸리는 넷만 잼. dqs 는 두 IC 사이를 잇는 DDR 스트로브 넷(규칙이 꼭 있어야 하는 보드인지 봄)
    ends = collections.defaultdict(set)
    for f in b.GetFootprints():
        for p in f.Pads():
            if re.match(r"(U|IC|J)\d", f.GetReference()):
                ends[p.GetNetname()].add(f.GetReference())
    lg = K["length_groups"]
    bus = dict(dqs=sorted(n for n in names if re.search(r"DQS", n.upper()) and len(ends[n]) > 1),
               groups=bus_check({n: net_length(b, n, depth) for n in names if len(ends[n]) > 1 and any(re.search(g[k], n) for g in lg.values() for k in ("nets", "ref"))}, lg))
    # 실장 부품(SMD·스루홀 속성)인데 3D 모델 항목이 아예 없는 풋프린트. 장착 구멍처럼 속성 없는 것은 제외
    nomodel = sorted(f.GetReference() for f in b.GetFootprints()
                     if f.GetAttributes() & (pcbnew.FP_SMD | pcbnew.FP_THROUGH_HOLE) and len(f.Models()) == 0)
    # 풋프린트별 패드 번호 (번호 없는 기구·NPTH 패드는 뺌). gate.py 의 핀-패드 번호 검사가 씀
    pads_by_ref = {f.GetReference(): sorted({p.GetNumber() for p in f.Pads() if p.GetNumber()}) for f in b.GetFootprints()}
    # GND 기준면 내층: 존 넷이 GND 하나뿐인 내층. 그 층의 다른 넷 트랙은 기준면을 끊음
    znets = collections.defaultdict(set)
    for z in b.Zones():
        for l in z.GetLayerSet().CuStack() if not z.GetIsRuleArea() else ():
            znets[l].add(z.GetNetname())
    planes = [l for l, n in znets.items() if l not in (pcbnew.F_Cu, pcbnew.B_Cu) and all(map(is_gnd, n))]
    cut = collections.defaultdict(float)
    for t in tr:
        if t.GetLayer() in planes and not is_gnd(t.GetNetname()):
            cut[(b.GetLayerName(t.GetLayer()), t.GetNetname())] += mm(t.GetLength())
    gnd_plane = dict(layers=[b.GetLayerName(l) for l in planes], cross=["%s %s %.1fmm" % (*k, v) for k, v in sorted(cut.items())])
    # 금지 영역 안의 선과 비아
    areas = [a for a in rule_areas(b, pcbnew) if a[2].endswith("풋프린트") or a[0].GetDoNotAllowZoneFills()]
    inside = []
    for z, own, name in areas:
        for t in b.GetTracks():
            via = t.Type() == pcbnew.PCB_VIA_T
            if t.GetNetname() in own or not (z.GetDoNotAllowVias() if via else z.GetDoNotAllowTracks() and z.IsOnLayer(t.GetLayer())):
                continue
            if z.Outline().Collide(t.GetPosition() if via else pcbnew.SEG(t.GetStart(), t.GetEnd()), t.GetWidth(pcbnew.F_Cu) // 2 if via else t.GetWidth() // 2):
                p = t.GetPosition()
                inside.append("%s 안: %s %s @(%.2f,%.2f)" % (name, "비아" if via else "선", t.GetNetname(), mm(p.x), mm(p.y)))
    # GND 에 붙은 IC 바닥 패드(노출 패드) 안의 열 비아
    ep = dict(checked=0, few=[])
    gl = {l for l, n in znets.items() if any(map(is_gnd, n))}
    gv = [t.GetPosition() for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and is_gnd(t.GetNetname())]
    for f in b.GetFootprints():
        big, need = exposed_pad(f)
        if big is None or not is_gnd(big.GetNetname()) or not gl - set(big.GetLayerSet().CuStack()):
            continue
        bb = big.GetBoundingBox()
        n = sum(bb.Contains(v) for v in gv) + sum(p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and bb.Contains(p.GetPosition()) for p in f.Pads())
        ep["checked"] += 1
        if n < need:
            ep["few"].append("%s(%s): 바닥 패드 %.1fx%.1fmm 안 비아 %d개" % (f.GetReference(), f.GetValue(), mm(big.GetSize().x), mm(big.GetSize().y), n))
    # 작은 땜납 패드 안의 비아(구멍으로 납이 빠짐)와 겹쳐 뚫리는 드릴
    vs = [t.Cast() for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]
    vias = dict(checked=len(vs), in_pad=[], overlap=drill_overlaps(
        [(mm(v.GetPosition().x), mm(v.GetPosition().y), mm(v.GetDrillValue()) / 2, v.GetNetname(), "") for v in vs]
        + [(mm(p.GetPosition().x), mm(p.GetPosition().y), mm(min(p.GetDrillSize().x, p.GetDrillSize().y)) / 2, p.GetNetname(), p.GetParentFootprint().GetReference()) for p in b.GetPads() if p.GetDrillSize().x > 0]))
    for p in b.GetPads() if not K["via_in_pad_ok"] else ():
        l = pcbnew.B_Cu if p.IsOnLayer(pcbnew.B_Cu) else pcbnew.F_Cu
        if not p.GetNumber() or p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or not p.IsOnLayer(pcbnew.B_Paste if l == pcbnew.B_Cu else pcbnew.F_Paste):  # 시험점처럼 납을 안 바르는 패드는 뺌
            continue
        poly = p.GetEffectivePolygon(l, pcbnew.ERROR_INSIDE)
        sib = sorted(q.GetSize().x * q.GetSize().y for q in p.GetParentFootprint().Pads() if q.GetNumber())
        if poly.Area() / 1e12 >= IN_PAD_AREA or (len(sib) >= 5 and p.GetSize().x * p.GetSize().y >= EP_RATIO * sib[len(sib) // 2]):  # 노출 패드는 열 비아 자리
            continue
        for v in vs:
            r = v.GetDrillValue() // 2 - pcbnew.FromMM(IN_PAD_DEEP)
            if v.IsOnLayer(l) and p.GetBoundingBox().GetInflated(max(r, 0)).Contains(v.GetPosition()) and poly.Collide(v.GetPosition(), max(r, 0)):
                vias["in_pad"].append("%s.%s(%s) 안 비아 @(%.2f,%.2f)" % (p.GetParentFootprint().GetReference(), p.GetNumber(), p.GetNetname(), mm(v.GetPosition().x), mm(v.GetPosition().y)))
    # 나사 홀 접지
    screws = dict(checked=0, bare=[], npth=[], chassis=[])
    for f in b.GetFootprints():
        ps = [p for p in f.Pads() if mm(p.GetDrillSize().x) >= 2] if layout.is_hole(f) else []
        if ps:
            net = ps[0].GetNetname()
            screws["checked"] += 1
            kind = "npth" if ps[0].GetAttribute() == pcbnew.PAD_ATTRIB_NPTH else None if is_gnd(net) else "chassis" if CHASSIS.search(net) else "bare"
            if kind:
                screws[kind].append(f.GetReference() + (" " + (net or "넷 없음") if kind != "npth" else ""))
    return dict(chains=chains, vias=vias, screws={k: v if k == "checked" else sorted(v) for k, v in screws.items()}, gnd_plane=gnd_plane, ep=ep, bus=bus, keepout=dict(areas=len(areas), inside=sorted(inside)), outside=sorted(outside), parts=len(list(b.GetFootprints())), segments=len(segs), angle_bad=bad, pairs=pairs, nomodel=nomodel,
                pad_numbers=pads_by_ref, back=sorted(f.GetReference() for f in b.GetFootprints() if f.IsFlipped()))


def selftest():
    r = bus_check({"/DQ0": 10.0, "/DQ1": 12.5, "/DQ2": None, "/DQS0_P": 10.0, "/DQS0_N": 10.4}, {"b0": {"nets": r"DQ\d$", "ref": r"DQS0", "min_mm": -1, "max_mm": 1}, "x": {"nets": r"DQ0$", "ref": "CLK", "min_mm": 0, "max_mm": 1}})
    assert r[0]["bad"] == {"/DQ1": 2.3} and r[0]["lost"] == ["/DQ2"] and r[0]["nets"] == 3 and r[1]["lost"] == ["/DQ0"], r
    dps = [("TXM_", "/TXM_P", "/TXM_N"), ("TX_", "/TX_P", "/TX_N"), ("D", "D+", "D-")]
    two = [("C1", {"/TXM_P", "/TX_N"}), ("C2", {"/TXM_N", "/TX_P"}), ("R1", {"/TX_P", "/TX_N"}), ("C3", {"D+", "GND"})]  # C1, C2 는 P/N 을 바꿔 이음, R1 은 종단, C3 은 접지 커패시터
    assert series_links(dps, two) == [(dps[0], dps[1], ("C1", "/TXM_P", "/TX_N"), ("C2", "/TXM_N", "/TX_P"))] and series_links(dps, two[1:]) == []
    v = lambda x, own="": (x, 0.0, 0.1, "GND", own)
    assert len(drill_overlaps([v(0), v(0.15), v(1)])) == 1 and drill_overlaps([v(0), v(0.25)]) == [] and len(drill_overlaps([v(0), v(0)])) == 1
    assert drill_overlaps([v(0, "J1"), v(0.1, "J1")]) == [] and len(drill_overlaps([v(0, "J1"), v(0.1)])) == 1
    assert CHASSIS.search("/PE") and CHASSIS.search("CHASSIS") and not CHASSIS.search("/PERST") and not CHASSIS.search("+5V")
    assert turn(0, 180) == 0 and turn(0, 90) == 90 and turn(0, 135) == 45
    s = lambda *p: ("N", 0) + p
    assert angle_bad([s(0, 0, 5, 0), s(5, 0, 8, 3)], []) == []                      # 45° 꺾임
    assert len(angle_bad([s(0, 0, 5, 0), s(5, 0, 5, 4)], [])) == 1                  # 직각
    assert angle_bad([s(0, 0, 5, 0), s(5, 0, 5, 4)], [("N", (4, -1, 6, 1))]) == []  # 같은 넷 패드 안
    assert len(angle_bad([s(0, 0, 5, 0), s(5, 0, 5, 4)], [("M", (4, -1, 6, 1))])) == 1
    assert len(angle_bad([s(0, 0, 5, 1)], [])) == 1 and angle_bad([], [], arcs=2) == ["호 2개"]
    e = [("a", "b", 2.0), ("b", "c", 3.0), ("a", "c", 9.0), ("x", "y", 1.0)]
    assert shortest(e, ["a"], {"c"}) == 5.0 and shortest(e, ["a"], {"y"}) is None
    assert shortest(e + [("p", "a", 0.0), ("p", "b", 0.0)], ["p"], {"c"}) == 3.0    # 패드에서 가까운 끝점 쪽
    txt = '(setup\n\t\t(stackup\n\t\t\t(layer "F.Mask"\n(type "Top Solder Mask")\n(thickness 0.01)\n)(layer "F.Cu"\n(type "copper")\n(thickness 0.035)\n)' \
          '(layer "dielectric 1"\n(type "prepreg")\n(thickness 0.1)\n(epsilon_r 4.4)\n)(layer "B.Cu"\n(type "copper")\n(thickness 0.035)\n)\n\t\t)\n'
    st = outer_stack(txt)
    assert st == {"F.Cu": (0.1, 0.035, 4.4), "B.Cu": (0.1, 0.035, 4.4)} and outer_stack("(kicad_pcb)") == {}, st
    assert cu_depth(txt) == {"F.Cu": 0.01, "B.Cu": 0.145} and cu_depth("(kicad_pcb)") == {}, cu_depth(txt)
    P, N = [("F.Cu", 0, 0, 20, 0, 0.17)], [("F.Cu", 0, 0.34, 20, 0.34, 0.17)]           # 간격 0.17 → 약 90Ω
    f, lo, hi = z_profile(P, N, [(0, 0), (20, 0)], st, 90, 0.10)
    assert f == 1.0 and 85 < lo <= hi < 95, (f, lo, hi)
    f2 = z_profile(P, [("F.Cu", 0, 0.34, 10, 0.34, 0.17), ("F.Cu", 10, 0.34, 20, 8, 0.17)], [(0, 0), (20, 0)], st, 90, 0.10)[0]
    assert f2 == 1.0, f2                                                                  # 뒤 절반은 짝 선과 멀어지지만 h 0.1 에서는 결합 없는 두 선도 약 99Ω
    s2 = {"F.Cu": (1.51, 0.035, 4.5)}
    f4 = z_profile([("F.Cu", 0, 0, 20, 0, 0.37)], [("F.Cu", 0, 3, 20, 3, 0.37)], [], s2, 90, 0.10)[0]
    assert f4 == 0.0, f4                                                                  # 2층 1.6mm 에서 3mm 떨어진 두 선은 약 220Ω 로 목표 밖
    assert z_profile([("F.Cu", 0, 0, 3, 0, 0.17)], N, [(0, 0), (3, 0)], {}, 90, 0.10) == (1.0, None, None)  # 전부 패드 근처
    assert z_profile(P, N, [], {}, 90, 0.10) is None
    f3, lo3, hi3 = z_profile(P, [("B.Cu", 0, 0.34, 20, 0.34, 0.17)], [], st, 90, 0.10)                  # 짝 선이 다른 층: 결합 없는 두 선
    assert abs(lo3 - 2 * impedance.microstrip(0.17, 0.1, 0.035, 4.4)[0]) < 1e-6 and lo3 == hi3, (f3, lo3)
    K0 = json.load(open(layout.DEFAULTS, encoding="utf-8"))
    want = {"USB_D": (90, 1.0), "USBA_SSRX": (90, 0.13), "PCIE_CLK_": (90, 0.13), "PERP0": (90, 0.13), "HDMI_D0_": (100, 0.15), "TMDS_CK_": (100, 0.15),
            "ETH_TX": (100, 1.0), "ETH0_": (100, 1.0), "TRD0_": (100, 1.0)}
    assert {k: pair_rule(k, K0) for k in want} == want, {k: pair_rule(k, K0) for k in want}
    assert pair_rule("USB3_1_D_", K0) == (90, 1.0) and pair_rule("USB3_1_SSTX_", K0) == pair_rule("USB3_TX1_", K0) == (90, 0.13)  # USB3 포트의 D+/D- 는 USB 2.0
    K1 = layout.merge(K0, {"diffpair_z_ohm": 85, "diffpair_rules": {"HDMI_CK": {"skew_mm": 0.3}}})
    assert pair_rule("HDMI_CK_", K1) == (85, 0.3) and pair_rule("HDMI_D0_", K1) == (100, 0.15) and pair_rule("USB_D", K1) == (85, 1.0)
    und = lambda l, x, y: "" if l != "F.Cu" else None if 4 < x < 6 else "GND" if x < 10 else "+5V"  # 4~6 은 끊김, 10 부터 전원 면
    g, at, oth = ref_profile([("F.Cu", 0, 0, 15, 0), ("In2.Cu", 0, 0, 9, 0)], und)
    assert abs(g - 2.0) < 0.11 and 5.8 < at[0] < 6 and abs(oth["+5V"] - 5) < 0.11 and list(oth) == ["+5V"], (g, at, oth)
    assert ref_profile([("F.Cu", 0, 0, 3, 0)], und) == (0.0, None, {})
    print("boardcheck selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(sys.argv) != 2 or pcbnew is None or not os.path.isfile(sys.argv[1]):
        print("사용: \"$KPY\" boardcheck.py <board.kicad_pcb>  (KiCad 내장 python 필요)", file=sys.stderr)
        sys.exit(2)
    try:
        print(json.dumps(run(sys.argv[1]), ensure_ascii=False))
    except Exception as ex:
        print("실행 못 함: %s" % ex, file=sys.stderr)
        sys.exit(2)
