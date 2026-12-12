# 배치·실크 검사와 참조 문자 자동 배치 (닫힌 보드 파일, KiCad 내장 python. 경로는 kpaths.py 출력의 python 줄 = $KPY)
# 사용: "$KPY" layout.py check <board.kicad_pcb>
#       "$KPY" layout.py silk  <board.kicad_pcb> [--size 1.0] [--role SW1=RESET --role J2=UART ...] [--keep U1,J2]
#       "$KPY" layout.py --selftest        (pcbnew 없이 도는 자체 점검)
#   check  배치(꽂거나 누르는 부품은 가장자리, 버튼은 한 변, 디커플링 거리, 장착 구멍 여유, 회전, 면적 사용률)와
#          실크(패드 덮음, 부품 밑, 겹침, 보드 밖, 다른 부품과 헷갈림, 글자 규격, 180° 글자) 위반 목록.
#          위반마다 이유 문장이 붙고, 같은 종류는 개수 한 줄 + 처음 10개만 보임
#          종료 코드 0 위반 없음 / 1 위반 / 2 실행 못 함(사용법 오류, 보드 못 엶)
#   silk   참조 문자를 부품 바로 옆 빈자리에 놓고 크기를 통일. 자리가 없으면 숨기고 목록 출력
#          숨긴 참조 문자는 다시 실행해도 다시 놓지 않으므로, 마지막 줄에 지금 안 보이는 부품 전체를 출력
#          --role REF=역할 은 참조 문자 대신 "역할 REF" 글자 하나로 표시(다시 실행해도 중복 안 됨)
#          --keep REF,REF 는 그 참조 문자를 옮기지도 숨기지도 않음(다른 글자에는 장애물로 작용)
#          정리 뒤에도 실크 위반이 있으면 종료 코드 1, 없으면 0, 실행 못 하면 2
# 설계값은 design-defaults.json 에 있고, 보드 파일과 같은 폴더의 design-rules.json 이 있으면 최상위 키 단위로 덮어씀
import sys, os, re, math, json

try:
    import pcbnew
except ImportError:  # --selftest 는 pcbnew 없이 돎
    pcbnew = None

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
DEFAULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "design-defaults.json")
RULES = "design-rules.json"
SHOW = 10  # 종류별로 화면에 보이는 위반 수
K = {}  # 설계값, main 이 load_cfg 로 채움
mm = pcbnew.ToMM if pcbnew else (lambda v: v / 1e6)  # [nm] → [mm]
SILK = (pcbnew.F_SilkS, pcbnew.B_SilkS) if pcbnew else ()


# 1. 설계값
def merge(base, over):  # 최상위 키 덮어쓰기만, "_" 로 시작하는 키(설명)는 무시
    return {**base, **{k: v for k, v in over.items() if not k.startswith("_")}}


def load_cfg(board_dir):  # 기본값 + 프로젝트 폴더의 design-rules.json. 읽지 못하면 ValueError
    try:
        with open(DEFAULTS, encoding="utf-8") as fh:
            cfg = json.load(fh)
        p = os.path.join(board_dir, RULES)
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                over = json.load(fh)
            if not isinstance(over, dict):
                raise ValueError("최상위가 객체여야 함")
            cfg = merge(cfg, over)
        return cfg
    except (OSError, ValueError) as ex:
        raise ValueError("설계값 파일 읽기 실패(%s): %s" % (RULES, ex))


# 2. 사각형 계산 (x0, y0, x1, y1) [mm]
def box(bb):
    return (mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom()))


def grow(r, d):
    return (r[0] - d, r[1] - d, r[2] + d, r[3] + d)


def hit(a, c):  # 닿기만 해도 겹침
    return a[0] <= c[2] and c[0] <= a[2] and a[1] <= c[3] and c[1] <= a[3]


def inside(a, c):
    return c[0] <= a[0] and c[1] <= a[1] and a[2] <= c[2] and a[3] <= c[3]


def dist(r, x, y):
    return math.hypot(max(r[0] - x, 0, x - r[2]), max(r[1] - y, 0, y - r[3]))


def mid(r):
    return (r[0] + r[2]) / 2, (r[1] + r[3]) / 2


def court(fp):
    if any(z.GetIsRuleArea() for z in fp.Zones()):  # 금지영역을 가진 풋프린트(안테나 모듈)는 코트야드가 금지영역까지 덮으므로 몸체+패드로 봄
        return outline(fp)
    c = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
    return box(c.BBox()) if c.OutlineCount() else box(fp.GetBoundingBox(False))


def body(fp):  # 부품 몸체: Fab 층 외곽, 없으면 패드 범위
    lay = pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab
    rs = [box(g.GetBoundingBox()) for g in fp.GraphicalItems() if g.GetLayer() == lay and g.GetClass() == "PCB_SHAPE"]
    rs = rs or [box(p.GetBoundingBox()) for p in fp.Pads()]
    return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs)) if rs else court(fp)


def outline(fp):  # 몸체 + 패드 범위
    rs = [body(fp)] + [box(p.GetBoundingBox()) for p in fp.Pads()]
    return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))


def farad(v):
    m = re.match(r"([\d.]+)\s*([pnuµm]?)", v.replace(",", "."))
    return float(m[1]) * {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1}[m[2]] if m else None


def is_hole(f):
    return re.match(r"^H\d", f.GetReference()) or "MountingHole" in str(f.GetFPID().GetLibItemName())


def silk_art(fps):  # 부품에 그려진 실크 선·1번 핀 표시 (글자 제외)
    return [(f.GetReference(), box(g.GetBoundingBox())) for f in fps for g in f.GraphicalItems() if g.GetLayer() in SILK and g.GetClass() == "PCB_SHAPE"]


def board_poly(b):  # 보드 외곽 다각형(SHAPE_POLY_SET), 못 만들면 None
    ps = pcbnew.SHAPE_POLY_SET()
    return ps if b.GetBoardPolygonOutlines(ps, False) else None


def on_board(ps, R, m):
    """사각형 R [mm] 을 m 만큼 키운 네 꼭짓점이 모두 외곽 다각형 ps 안인지 보는 함수.
    외곽 사각형(bbox)만 보면 우노처럼 모서리가 비스듬한 보드에서 잘리는 글자를 놓침. ps 가 None 이면 참"""
    if ps is None:
        return True
    g = grow(R, m)
    tol = pcbnew.FromMM(0.1)  # 외곽선 폭 절반까지 안으로 침(bbox 는 선 폭을 포함해 사각형 보드에서 예전 검사와 같게)
    return all(ps.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)), -1, tol) for x in (g[0], g[2]) for y in (g[1], g[3]))


def silk_texts(b):
    return [d for d in b.GetDrawings() if d.GetClass() == "PCB_TEXT" and d.GetLayer() in SILK]


# 3. 검사. 위반은 (종류, 문장) 쌍이고 문장은 "대상: 사실, 기준값, 이유" 순서
def check(b):
    bad = []
    e = box(b.GetBoardEdgesBoundingBox())
    fps = list(b.GetFootprints())
    C = {f.GetReference(): court(f) for f in fps}
    edge_parts, power = re.compile(K["edge_parts"]), re.compile(K["power_net"])
    side = {}
    for f in fps:
        ref, c = f.GetReference(), C[f.GetReference()]
        if edge_parts.match(ref):
            gaps = {"왼쪽": c[0] - e[0], "위": c[1] - e[1], "오른쪽": e[2] - c[2], "아래": e[3] - c[3]}
            s = min(gaps, key=gaps.get)
            side[ref] = s
            if gaps[s] > K["edge_gap_mm"]:
                bad.append(("배치 가장자리", "%s: 가장자리에서 %.1fmm(가까운 변 %s), %.1fmm 안이어야 꽂거나 누를 수 있음" % (ref, gaps[s], s, K["edge_gap_mm"])))
        if f.IsFlipped() and f.GetAttributes() & pcbnew.FP_SMD and not K["bottom_smd"]:
            bad.append(("배치 뒷면", "%s: 뒷면 SMD, 윗면이어야 JLC 단면 조립으로 주문됨(양면 조립이 꼭 필요하면 design-rules.json 에 bottom_smd: true 와 이유)" % ref))
        if f.GetOrientationDegrees() % 90:
            bad.append(("배치 회전", "%s: 회전 %.1f°, 90° 배수여야 부품 정렬과 배선이 단순함" % (ref, f.GetOrientationDegrees())))
    ratio = sum((o[2] - o[0]) * (o[3] - o[1]) for o in (outline(f) for f in fps if not is_hole(f))) / ((e[2] - e[0]) * (e[3] - e[1]))
    if ratio > K["fill_max"]:
        bad.append(("배치 면적", "보드: 부품 면적 사용률 %.0f%%, %.0f%% 이하여야 2층 배선 통로가 남음(보드를 키우거나 부품을 줄임)" % (100 * ratio, 100 * K["fill_max"])))
    sw = {s for r, s in side.items() if r.startswith("SW")}
    if len(sw) > 1:
        bad.append(("배치 버튼", "버튼: 여러 변에 흩어짐(%s), 한 변에 나란히 있어야 조작 위치가 일정함" % ", ".join("%s=%s" % kv for kv in sorted(side.items()) if kv[0].startswith("SW"))))
    ics = [p for f in fps if re.match(r"^U\d", f.GetReference()) for p in f.Pads()]
    for f in fps:
        v = farad(f.GetValue()) if f.GetReference().startswith("C") and len(f.Pads()) == 2 else None
        if v is None or v > K["decap_c_max_f"]:
            continue
        pw = [p for p in f.Pads() if power.match(p.GetNetname().lstrip("/").upper())]
        if len(pw) != 1 or not any("GND" in p.GetNetname().upper() for p in f.Pads()):
            continue
        pins = [p for p in ics if p.GetNetname() == pw[0].GetNetname()]
        if pins:
            x, y = mm(pw[0].GetPosition().x), mm(pw[0].GetPosition().y)
            p = min(pins, key=lambda p: dist(box(p.GetBoundingBox()), x, y))
            d = dist(box(p.GetBoundingBox()), x, y)
            if d > K["decap_max_mm"]:
                bad.append(("배치 디커플링", "%s(%s): %s 전원 핀(%s)에서 %.1fmm, %.1fmm 안이어야 전원 잡음을 막음" % (f.GetReference(), f.GetValue(), p.GetParentFootprint().GetReference(), p.GetNumber(), d, K["decap_max_mm"])))
    # 레귤레이터: 패드 6개 이하 U 중 GND 와 전원 넷 둘 이상에 걸린 것, 전원 넷마다 값과 상관없이 가장 가까운 커패시터
    caps = [(c, q) for c in fps if c.GetReference().startswith("C") and len(c.Pads()) == 2 and any("GND" in q.GetNetname().upper() for q in c.Pads()) for q in c.Pads()]
    for f in fps:
        if not re.match(r"^U\d", f.GetReference()) or len({p.GetNumber() for p in f.Pads()}) > 6:
            continue
        nets = {p.GetNetname() for p in f.Pads()}
        if not any("GND" in n.upper() for n in nets):
            continue
        pnets = sorted(n for n in nets if power.match(n.lstrip("/").upper()))
        for n in pnets if len(pnets) > 1 else ():
            pins = [box(p.GetBoundingBox()) for p in f.Pads() if p.GetNetname() == n]
            near = [(min(dist(r, mm(q.GetPosition().x), mm(q.GetPosition().y)) for r in pins), c.GetReference()) for c, q in caps if q.GetNetname() == n]
            if near and min(near)[0] > K["reg_cap_max_mm"]:
                bad.append(("배치 레귤레이터", "%s(%s): %s 핀에서 가장 가까운 커패시터 %s 가 %.1fmm, %.1fmm 안이어야 레귤레이터가 발진하지 않고 전압이 흔들리지 않음" % (f.GetReference(), f.GetValue(), n.lstrip("/"), min(near)[1], min(near)[0], K["reg_cap_max_mm"])))
    for h in [f for f in fps if is_hole(f)]:
        hx, hy = mm(h.GetPosition().x), mm(h.GetPosition().y)
        for f in fps:
            if not is_hole(f) and dist(C[f.GetReference()], hx, hy) < K["hole_keep_mm"]:
                bad.append(("배치 장착 구멍", "%s: 장착 구멍 %s 중심에서 %.1fmm, %.1fmm 밖이어야 나사머리가 닿지 않음" % (f.GetReference(), h.GetReference(), dist(C[f.GetReference()], hx, hy), K["hole_keep_mm"])))

    # 실크: 참조 문자 + "역할 REF" 글자는 부품 이름표, 나머지 글자는 장애물
    labels, others = [], []
    texts = [(f.GetReference(), f.Reference()) for f in fps if f.Reference().IsVisible() and f.Reference().GetLayer() in SILK]
    for name, t in texts + [(t.GetText(), t) for t in silk_texts(b)]:
        if mm(t.GetTextHeight()) < K["silk_h_mm"] - 1e-3 or mm(t.GetTextThickness()) < K["silk_w_mm"] - 1e-3:
            bad.append(("실크 글자 규격", "'%s': 글자 %.2f/%.2fmm(높이/선폭), %.2f/%.2fmm 이상이어야 제조사가 또렷이 인쇄함" % (name, mm(t.GetTextHeight()), mm(t.GetTextThickness()), K["silk_h_mm"], K["silk_w_mm"])))
        if round(t.GetTextAngleDegrees()) % 360 in (180, 270):
            bad.append(("실크 글자 방향", "'%s': %d° 글자, 0° 또는 90°여야 한 방향으로 읽힘" % (name, round(t.GetTextAngleDegrees()) % 360)))
    # 글자마다 면(True = 뒷면)을 붙이고, 패드, 몸체, 실크 선, 다른 글자와는 같은 면끼리만 비교함
    back = {f.GetReference() for f in fps if f.IsFlipped()}
    for f in fps:
        r = f.Reference()
        if r.IsVisible() and r.GetLayer() in SILK:
            labels.append((f.GetReference(), box(r.GetBoundingBox()), r.GetLayer() == pcbnew.B_SilkS))
    for t in silk_texts(b):
        last = t.GetText().split()[-1] if t.GetText().split() else ""
        it = (last if last in C else t.GetText(), box(t.GetBoundingBox()), t.GetLayer() == pcbnew.B_SilkS)
        (labels if last in C else others).append(it)
    pads = [(f.GetReference(), box(p.GetBoundingBox()), p.IsOnLayer(pcbnew.F_Cu), p.IsOnLayer(pcbnew.B_Cu)) for f in fps for p in f.Pads()]
    B = {f.GetReference(): body(f) for f in fps if not is_hole(f)}
    O = {f.GetReference(): outline(f) for f in fps if not is_hole(f)}
    art = silk_art(fps)
    on_side = lambda fcu, bcu, s: bcu if s else fcu
    ps, m = board_poly(b), K["board_margin_mm"]
    for i, (o, L, s) in enumerate(labels):
        x, y = mid(L)
        if not inside(L, grow(e, -K["board_margin_mm"])) or not on_board(ps, L, m):
            bad.append(("실크 보드 밖", "%s: 보드 가장자리 %.1fmm 안쪽이어야 인쇄가 잘리지 않음" % (o, K["board_margin_mm"])))
        for r, p, fcu, bcu in pads:
            if on_side(fcu, bcu, s) and hit(L, p):
                bad.append(("실크 패드 덮음", "%s: %s 패드와 닿거나 겹침, 패드 밖이어야 납땜을 방해하지 않음" % (o, r))); break
        for r, c in B.items():
            if (r in back) == s and hit(L, c):
                bad.append(("실크 몸체 밑", "%s: %s 몸체 밑, 몸체 밖이어야 부품에 가려지지 않음" % (o, r))); break
        for name, R, s2 in [it for j, it in enumerate(labels) if j != i] + others:
            if s2 == s and hit(L, R):
                bad.append(("실크 글자 겹침", "%s: '%s' 글자와 닿거나 겹침, 떨어져 있어야 읽을 수 있음" % (o, name))); break
        for r, A in art:
            if (r in back) == s and hit(L, grow(A, K["silk_art_gap_mm"])):
                bad.append(("실크 선 근접", "%s: %s 의 실크 선, 표시와 %.2fmm 안, %.2fmm 밖이어야 글자와 선이 섞이지 않음" % (o, r, K["silk_art_gap_mm"], K["silk_art_gap_mm"]))); break
        same = [r for r in O if (r in back) == s]
        near = min(same, key=lambda r: dist(O[r], x, y)) if same else o
        if near != o and o in O and dist(O[near], x, y) < dist(O[o], x, y):
            bad.append(("실크 소속 혼동", "%s: %s 에 더 가까움, 자기 부품에 가장 가까워야 소속이 분명함" % (o, near)))
    # 부품 이름표가 아닌 글자(기능 이름, 보드 이름)도 같은 면의 패드와 몸체에 가려지면 안 됨
    for name, R, s in others:
        if not inside(R, grow(e, -m)) or not on_board(ps, R, m):
            bad.append(("실크 보드 밖", "'%s': 보드 가장자리 %.1fmm 안쪽이어야 인쇄가 잘리지 않음" % (name, m)))
        r = next((r for r, p, fcu, bcu in pads if on_side(fcu, bcu, s) and hit(R, p)), None)
        if r:
            bad.append(("실크 패드 덮음", "'%s': %s 패드와 닿거나 겹침, 패드 밖이어야 납땜을 방해하지 않음" % (name, r)))
        r = next((r for r, c in B.items() if (r in back) == s and hit(R, c)), None)
        if r:
            bad.append(("실크 몸체 밑", "'%s': %s 몸체 밑, 몸체 밖이어야 부품에 가려지지 않음" % (name, r)))
    return bad


def report(bad, title="위반"):  # 종류별 개수 한 줄 + 처음 SHOW 개, 넘으면 "외 N건"
    out, kinds = ["%s %d" % (title, len(bad))], {}
    for k, t in bad:
        kinds.setdefault(k, []).append(t)
    for k, ts in kinds.items():
        out.append("[%s] %d건" % (k, len(ts)))
        out += ["  " + t for t in ts[:SHOW]]
        if len(ts) > SHOW:
            out.append("  외 %d건" % (len(ts) - SHOW))
    return out


# 4. 참조 문자 자동 배치
def ring(c, w, h, g):  # 부품 외곽 c 둘레의 글자 상자(w×h) 중심 후보를 시험 순서대로, g 는 외곽과의 간격
    cx, cy = mid(c)
    top, bot, lef, rig = c[1] - g - h / 2, c[3] + g + h / 2, c[0] - g - w / 2, c[2] + g + w / 2
    return [(cx, top), (cx, bot), (lef, cy), (rig, cy),  # 상 하 좌 우
            (lef, top), (rig, top), (lef, bot), (rig, bot),  # 좌상 우상 좌하 우하
            (c[0] + w / 2, top), (c[2] - w / 2, top), (c[0] + w / 2, bot), (c[2] - w / 2, bot),  # 위·아래 변에 붙임
            (lef, c[1] + h / 2), (lef, c[3] - h / 2), (rig, c[1] + h / 2), (rig, c[3] - h / 2)]  # 왼쪽·오른쪽 변에 붙임


def silk(b, size, roles, keep=frozenset()):
    e, ps = grow(box(b.GetBoardEdgesBoundingBox()), -K["board_margin_mm"]), board_poly(b)
    fps = list(b.GetFootprints())
    O = {f.GetReference(): outline(f) for f in fps if not is_hole(f)}
    roles = {r: n for r, n in roles.items() if r not in keep}  # 유지할 참조 문자는 역할 글자도 건드리지 않음
    names = {"%s %s" % (r, ref) for ref, r in roles.items()}
    old = {t.GetText(): t for t in silk_texts(b) if t.GetText() in names}  # 이전 실행에서 만든 역할 글자는 다시 씀
    # 장애물과 이미 놓인 글자는 면별로 나눔(키 True = 뒷면). 반대 면의 글자, 부품, SMD 패드는 가리지 않음
    back = {f.GetReference() for f in fps if f.IsFlipped()}
    placed = {s: [box(t.GetBoundingBox()) for t in silk_texts(b) if t.GetText() not in names and (t.GetLayer() == pcbnew.B_SilkS) == s] for s in (False, True)}
    for f in fps:  # 유지할 글자는 장애물
        if f.GetReference() in keep and f.Reference().IsVisible():
            placed[f.Reference().GetLayer() == pcbnew.B_SilkS].append(box(f.Reference().GetBoundingBox()))
    obst = {s: [grow(box(p.GetBoundingBox()), K["silk_pad_gap_mm"]) for f in fps for p in f.Pads() if p.IsOnLayer(pcbnew.B_Cu if s else pcbnew.F_Cu)]
           + [grow(o, K["silk_body_gap_mm"]) for r, o in O.items() if (r in back) == s]
           + [grow(A, K["silk_art_gap_mm"]) for r, A in silk_art(fps) if (r in back) == s] for s in (False, True)}
    fail = []
    for f in sorted([f for f in fps if not is_hole(f)], key=lambda f: (O[f.GetReference()][2] - O[f.GetReference()][0]) * (O[f.GetReference()][3] - O[f.GetReference()][1])):
        ref, c = f.GetReference(), O[f.GetReference()]
        r = f.Reference()
        if ref in keep or (not r.IsVisible() and ref not in roles):
            continue
        layer = pcbnew.B_SilkS if f.IsFlipped() else pcbnew.F_SilkS
        if ref in roles:
            r.SetVisible(False)
            item = old.get("%s %s" % (roles[ref], ref))
            if item is None:
                item = pcbnew.PCB_TEXT(b)
                item.SetText("%s %s" % (roles[ref], ref)); item.SetLayer(layer); item.SetMirrored(f.IsFlipped())
                b.Add(item)
                item.thisown = 0  # 보드가 소유
        else:
            item = r
        item.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(size), pcbnew.FromMM(size)))
        item.SetTextThickness(pcbnew.FromMM(K["silk_w_mm"]))
        item.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); item.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
        ok = None
        for ang in (0, 90):  # 0° 먼저, 안 되면 90°(오른쪽에서 읽음)
            item.SetTextAngleDegrees(ang)
            item.SetPosition(pcbnew.VECTOR2I(0, 0))
            bb = box(item.GetBoundingBox())
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            cands = []
            for g in (K["silk_gap_mm"], K["silk_gap_mm"] + K["silk_ring_step_mm"]):  # 부품 바로 옆 줄, 안 되면 한 줄 더 바깥
                cands += ring(c, w, h, g)
            for x, y in cands:
                R = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                if not inside(R, e) or not on_board(ps, R, K["board_margin_mm"]) or any(hit(R, o) for o in obst[f.IsFlipped()]) or any(hit(R, grow(p, K["silk_text_gap_mm"])) for p in placed[f.IsFlipped()]):
                    continue
                if any(dist(O[o], x, y) <= dist(c, x, y) for o in O if o != ref and (o in back) == f.IsFlipped()):
                    continue
                ok = (x, y, R)
                break
            if ok:
                break
        if ok:
            item.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(ok[0]), pcbnew.FromMM(ok[1])))
            placed[f.IsFlipped()].append(ok[2])
        else:
            if item is not r:
                b.Delete(item)
            r.SetVisible(False)
            fail.append(ref)
    return fail


# 5. 자체 점검 (pcbnew 없이)
def selftest():
    import tempfile
    # 1) 닿기만 해도 겹침, 떨어지면 아님
    assert hit((0, 0, 1, 1), (1, 0, 2, 1)) and hit((0, 0, 1, 1), (1, 1, 2, 2)) and hit((0, 0, 2, 2), (1, 1, 3, 3))
    assert not hit((0, 0, 1, 1), (1.001, 0, 2, 1)) and not hit((0, 0, 1, 1), (0, 1.001, 1, 2))
    assert inside((1, 1, 2, 2), (1, 1, 3, 3)) and not inside((0.9, 1, 2, 2), (1, 1, 3, 3))
    # 2) 8방향 후보 순서: 상 하 좌 우 좌상 우상 좌하 우하, 그 뒤 변에 붙인 후보
    c = (0, 0, 10, 10)
    r = ring(c, 2, 1, 0.25)
    assert len(r) == 16
    assert r[:8] == [(5, -0.75), (5, 10.75), (-1.25, 5), (11.25, 5), (-1.25, -0.75), (11.25, -0.75), (-1.25, 10.75), (11.25, 10.75)], r[:8]
    assert r[8] == (1, -0.75) and r[15] == (11.25, 9.5)
    # 3) 설정 병합: 최상위 키 덮어쓰기만, "_" 키 무시
    base = {"a": 1, "b": {"x": 1, "y": 2}, "_설명": {"a": "가"}}
    assert merge(base, {"a": 5, "b": {"x": 9}, "_설명": 0, "_z": 1}) == {"a": 5, "b": {"x": 9}, "_설명": {"a": "가"}}
    # 4) 기본값 파일: 키와 _설명 일치, 정규식 컴파일, design-rules.json 우선 적용, 깨진 파일은 ValueError
    with tempfile.TemporaryDirectory() as d:
        cfg = load_cfg(d)
        assert set(cfg) - {"_설명"} == set(cfg["_설명"]), set(cfg) ^ set(cfg["_설명"])
        re.compile(cfg["edge_parts"]); re.compile(cfg["power_net"])
        with open(os.path.join(d, RULES), "w", encoding="utf-8") as fh:
            json.dump({"decap_max_mm": 5.0, "_메모": 1}, fh)
        assert load_cfg(d)["decap_max_mm"] == 5.0 and load_cfg(d)["edge_gap_mm"] == cfg["edge_gap_mm"]
        with open(os.path.join(d, RULES), "w", encoding="utf-8") as fh:
            fh.write("{깨짐")
        try:
            load_cfg(d)
            assert False
        except ValueError:
            pass
    # 5) 위반 출력: 종류별 개수 한 줄 + 처음 SHOW 개 + "외 N건"
    out = report([("가", "항목%d" % i) for i in range(SHOW + 2)] + [("나", "하나")])
    assert out[0] == "위반 %d" % (SHOW + 3) and out[1] == "[가] %d건" % (SHOW + 2) and out[1 + SHOW] == "  항목%d" % (SHOW - 1)
    assert out[SHOW + 2] == "  외 2건" and out[-2:] == ["[나] 1건", "  하나"], out
    # 6) 외곽 다각형: 오른쪽 위 모서리를 깎은 보드(우노처럼), 깎인 자리 글자는 bbox 안이어도 밖
    if pcbnew:  # 일반 python 에서는 pcbnew 가 없어 건너뜀
        ps = pcbnew.SHAPE_POLY_SET(); ps.NewOutline()
        for x, y in [(0, 0), (60, 0), (66, 6), (66, 50), (0, 50)]:
            ps.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
        assert on_board(ps, (10, 10, 20, 12), 0.3) and not on_board(ps, (62, 1, 65, 3), 0.3) and not on_board(ps, (10, 49, 20, 49.9), 0.3)
    assert on_board(None, (99, 99, 100, 100), 0.3)
    print("selftest 통과")


# 6. 실행
def die(msg):  # 실행 못 함: 종료 코드 2
    print(msg, file=sys.stderr)
    sys.exit(2)


def parse_silk(a):  # silk 옵션 해석. 사용법 오류는 ValueError
    size, roles, keep, i = K["silk_h_mm"], {}, set(), 2  # [mm] 글자 높이
    while i < len(a):
        if a[i] not in ("--size", "--role", "--keep") or i + 1 >= len(a):
            raise ValueError("알 수 없는 인자 또는 값 없음: %s" % a[i])
        v = a[i + 1]
        if a[i] == "--size":
            size = float(v)
        elif a[i] == "--role":
            ref, _, name = v.partition("=")
            if not ref or not name:
                raise ValueError("--role 은 REF=역할 형식: %s" % v)
            roles[ref] = name
        else:
            keep |= {x for x in v.split(",") if x}
        i += 2
    return size, roles, keep


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(a) < 2 or a[0] not in ("check", "silk"):
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    if pcbnew is None:
        die("pcbnew 를 불러올 수 없음. KiCad 내장 python 으로 실행(kpaths.py 출력의 python 줄)")
    if not os.path.isfile(a[1]):
        die("보드 파일 없음: %s" % a[1])
    try:
        K.update(load_cfg(os.path.dirname(os.path.abspath(a[1]))))
        args = parse_silk(a) if a[0] == "silk" else None
        b = pcbnew.LoadBoard(a[1])
    except (ValueError, OSError, RuntimeError) as ex:
        die("실행 못 함: %s" % ex)
    if a[0] == "check":
        bad = check(b)
        print("\n".join(report(bad)))
        sys.exit(1 if bad else 0)
    size, roles, keep = args
    if keep - {f.GetReference() for f in b.GetFootprints()}:
        die("--keep 참조 문자가 보드에 없음: %s" % ", ".join(sorted(keep - {f.GetReference() for f in b.GetFootprints()})))
    fail = silk(b, size, roles, keep)
    pcbnew.SaveBoard(a[1], b)
    print("실크 배치 완료. 자리 없어 숨김: %s" % (", ".join(fail) or "없음"))
    shown = {t.GetText().split()[-1] for t in silk_texts(b) if t.GetText().split()}  # "역할 REF" 글자로 보이는 부품
    hidden = sorted(f.GetReference() for f in b.GetFootprints() if not is_hole(f) and not f.Reference().IsVisible() and f.GetReference() not in shown)
    print("참조 문자가 안 보이는 부품 전체(이전 실행에서 숨긴 것 포함, 보고에 적을 것): %s" % (", ".join(hidden) or "없음"))
    bad = [x for x in check(b) if x[0].startswith("실크")]
    print("\n".join(report(bad, "남은 실크 위반")))
    sys.exit(1 if bad else 0)
