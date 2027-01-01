# 배치·실크 검사와 참조 문자 자동 배치 (닫힌 보드 파일, KiCad 내장 python. 경로는 kpaths.py 출력의 python 줄 = $KPY)
# 사용: "$KPY" layout.py check <board.kicad_pcb>
#       "$KPY" layout.py silk  <board.kicad_pcb> [--size 1.0] [--role SW1=RESET --role J2=UART ...] [--keep U1,J2]
#       "$KPY" layout.py pins  <board.kicad_pcb> J2 J3 ... [--back] [--size 1.0] [--name J3.20=EN ...]
#       "$KPY" layout.py --selftest        (pcbnew 없이 도는 자체 점검)
#   check  배치(꽂거나 누르는 부품은 가장자리, 버튼은 한 변, 디커플링 거리, 3상 게이트 드라이버 위치, 장착 구멍 여유, 회전, 면적 사용률)와
#          실크(패드 덮음, 부품 밑, 겹침, 보드 밖, 다른 부품과 헷갈림, 글자 규격, 180° 글자) 위반 목록.
#          위반마다 이유 문장이 붙고, 같은 종류는 개수 한 줄 + 처음 10개만 보임
#          보드가 너무 비었으면 마지막에 "알림" 줄(면적 사용률, 가장 큰 빈 사각형). 위반으로 세지 않음
#          종료 코드 0 위반 없음 / 1 위반 / 2 실행 못 함(사용법 오류, 보드 못 엶)
#   silk   참조 문자를 부품 바로 옆 빈자리에 놓고 크기를 통일. 자리가 없으면 숨기고 목록 출력
#          숨긴 참조 문자는 다시 실행해도 다시 놓지 않으므로, 마지막 줄에 지금 안 보이는 부품 전체를 출력
#          --role REF=역할 은 참조 문자 대신 "역할 REF" 글자 하나로 표시(다시 실행해도 중복 안 됨)
#          --keep REF,REF 는 그 참조 문자를 옮기지도 숨기지도 않음(다른 글자에는 장애물로 작용)
#          정리 뒤에도 실크 위반이 있으면 종료 코드 1, 없으면 0, 실행 못 하면 2
#   pins   핀 헤더(커넥터) 핀마다 넷 이름표(/GP0 → GP0, +3V3 → 3V3)를 핀 옆에 놓음. 이름 없는 넷(Net-(…), 연결 없음)은 건너뜀
#          한 줄 헤더는 보드 안쪽으로, 두 줄 헤더는 줄마다 바깥쪽으로. 부품과 같은 면이면 몸체 밖에서 시작
#          --name REF.핀=글자 는 그 핀 이름표를 넷 이름 대신 그 글자로. --back 은 뒷면 실크(앞면이 붐빌 때). 다시 실행하면 그 핀 근처의 같은 이름표를 지우고 새로 놓음
#          자리 없는 핀은 놓지 않고 목록 출력. 참조 문자 silk 보다 먼저 실행(silk 가 이름표를 장애물로 봄)
#          놓지 못한 핀이나 실크 위반이 있으면 종료 코드 1
# silk, pins 는 저장할 때 바로 전 파일을 X.kicad_pcb.bak 으로 남긴다
# 설계값은 design-defaults.json 에 있고, 보드 파일과 같은 폴더의 design-rules.json 이 있으면 최상위 키 단위로 덮어씀
import sys, os, re, math, json, shutil
import kpaths
from gate import POWER_FET, POWER_NAME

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
    out = {**base, **{k: v for k, v in over.items() if not k.startswith("_")}}
    if "diffpair_rules" in base and "diffpair_rules" in over:  # 보드 항목을 먼저 보고, 적지 않은 쌍에는 기본 항목을 계속 씀
        out["diffpair_rules"] = {**over["diffpair_rules"], **{k: v for k, v in base["diffpair_rules"].items() if k not in over["diffpair_rules"]}}
    return out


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


def inset_part(ref, fpid):  # 꽂는 입구가 없는 가장자리 부품(위에서 누르는 버튼, 핀 헤더/소켓): 변에 붙이는 대신 edge_inset_mm 안쪽
    return bool(re.search(r"PinHeader|PinSocket", fpid) or (ref.startswith("SW") and not re.search(r"side|hori|right|MSK-?12|PCM12", fpid, re.I)))  # MSK12C02, PCM12 는 손잡이가 옆으로 나오는 슬라이드 스위치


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
    return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs)) if rs else box(fp.GetBoundingBox(False))


def outline(fp):  # 몸체 + 패드 범위
    rs = [body(fp)] + [box(p.GetBoundingBox()) for p in fp.Pads()]
    return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))


def farad(v):  # "100nF", "4u7", "u1", "100NF", "C_100n_0402" 를 읽음. 못 읽은 커패시터는 디커플링 검사에서 조용히 빠지므로 넓게 받음
    m = re.search(r"(?:^|[_\s])(\d*\.?\d*)\s*([pnuµμ])(\d*)(?=F|[_\s/]|$)", v.replace(",", "."), re.I)
    if m and (m[1].strip(".") or m[3]):
        return float((m[1] or "0") + ("." + m[3] if m[3] else "")) * {"p": 1e-12, "n": 1e-9}.get(m[2].lower(), 1e-6)
    m = re.match(r"([\d.]+)\s*([pnuµμm]?)", v.replace(",", "."), re.I)
    return float(m[1]) * {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "": 1}[m[2].lower()] if m else None


def is_hole(f):
    return re.match(r"^H\d", f.GetReference()) or re.search(r"MountingHole(?!s)", str(f.GetFPID().GetLibItemName()))  # D-sub 이름의 MountingHolesOffset 은 구멍이 아님


def is_part(f):  # 로고, 글자 그림, 모듈 윤곽처럼 패드도 3D 모델도 없는 풋프린트는 부품이 아님
    return bool(len(f.Pads()) or len(f.Models()))


def ink(t):  # 글자 획이 실제로 차지하는 상자. GetBoundingBox 는 사방 0.13~0.16mm 넓어 닿지 않은 글자도 겹침으로 셈
    ps = pcbnew.SHAPE_POLY_SET()
    t.TransformTextToPolySet(ps, 0, pcbnew.FromMM(0.01), pcbnew.ERROR_INSIDE)
    return box(ps.BBox() if ps.OutlineCount() else t.GetBoundingBox())


OWN_TOL = 0.3  # [mm] 글자가 남의 부품에 이만큼 더 가까울 때만 소속 혼동으로 봄 (임의 값, 차이가 이보다 작으면 눈으로 구별되지 않음)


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
IC_REF = re.compile(r"^(U|IC|X|Y|OSC)\d")  # 디커플링이 붙는 부품. 발진기(X, Y)는 전원 핀이 있고, 수정은 전원 핀이 없어 판정에 영향 없음


ESD_LINE = re.compile(r"SRV05|USBLC|TPD\d|ESD|PRTR|SP05|NUP\d|RCLAMP|SM712|CDSOT")  # 커넥터 신호선에 다는 보호 소자
ESD_PART = re.compile(r"SRV05|USBLC|TPD\dE|ESD|PRTR|SP05|NUP|RCLAMP")  # 전원 핀에 커패시터가 필요 없는 보호 소자


WIRED = re.compile(r"PinHeader|PinSocket|TerminalBlock|Phoenix|KF\d|JST|Molex_(?:Pico|Micro|KK)|MX1\.25|XH", re.I)  # 사람이 선을 골라 꽂는 커넥터
NAME_PITCH = 1.9  # [mm] 핀마다 이름을 찍을 수 있는 최소 핀 간격 (글자 높이 1mm + 틈, 임의 값)
NAME_FAR = 8.0  # [mm] 이름 글자가 핀이나 부품에서 떨어져도 되는 거리 (임의 값)
NAME_NEAR = 2.0  # [mm] 참조 문자가 없는 글자를 LED, 버튼의 이름으로 보는 거리 (임의 값)
NAME_MANY = 8  # LED, 버튼이 이보다 많으면 배열(키보드, 표시기)로 보고 이름을 요구하지 않음


def words(text, ref, refs=()):  # 글자에서 자기 참조 문자를 뺀 낱말 목록. "역할 REF" 가 다른 부품의 것이면 빈 목록
    ws = [w for w in re.split(r"[\s/|,]+", text) if w]
    return [] if len(ws) > 1 and ws[-1] != ref and ws[-1] in refs else [w for w in ws if w != ref]


def unnamed(pins, texts, ref, refs=()):  # 이름 글자가 옆에 없는 핀 목록. pins {번호: (x, y)}, texts [(글자, 상자)]. 글자 하나는 낱말 수만큼의 핀에만 이름이 됨
    ps = list(pins.values())
    pitch = min([math.dist(p, q) for i, p in enumerate(ps) for q in ps[i + 1:] if p != q] or [0])
    if len(ps) > 2 and pitch < NAME_PITCH:
        return []
    left, out = [len(words(t, ref, refs)) for t, _ in texts], []
    for n, (x, y) in pins.items():
        near = []
        for i, (_, r) in enumerate(texts):
            gx, gy = max(r[0] - x, x - r[2], 0), max(r[1] - y, y - r[3], 0)
            if left[i] and max(gx, gy) <= NAME_FAR and min(gx, gy) <= pitch / 2:
                near.append((gx + gy, i))
        if near:
            left[min(near)[1]] -= 1
        else:
            out.append(n)
    return out if len(out) > 1 or len(out) == len(pins) else []  # 하나 빠진 것은 배열로 알 수 있음


def missing_names(b, fps):  # 이름이 인쇄되지 않은 커넥터 핀, LED, 버튼의 위반 목록. 보드 글자가 하나도 없으면(실크 단계 전) 빈 목록
    if not silk_texts(b):
        return []
    xy = lambda v: (pcbnew.ToMM(v.x), pcbnew.ToMM(v.y))
    texts, bad = [(t.GetText(), box(t.GetBoundingBox())) for t in silk_texts(b)], []
    refs = {f.GetReference() for f in fps}
    fps = [f for f in fps if f.GetReference() not in K["silk_unnamed_ok"]]
    named = lambda f: any(words(t, f.GetReference(), refs) and (f.GetReference() in t.split() or hit(r, grow(outline(f), NAME_NEAR))) for t, r in texts)
    for f in fps:
        for it in f.GraphicalItems():
            if it.GetClass() == "PCB_TEXT" and it.GetLayer() in SILK:
                texts.append((it.GetText().replace("${REFERENCE}", ""), box(it.GetBoundingBox())))
    for f in fps:
        if re.match(r"(J|P|CN|TB)\d", f.GetReference()) and WIRED.search(str(f.GetFPID().GetLibItemName())):
            pins = {p.GetNumber(): xy(p.GetPosition()) for p in f.Pads() if p.GetNumber() not in ("", "MP", "SH") and p.GetNetname() and not p.GetNetname().startswith("unconnected-")}
            miss = unnamed(pins, texts, f.GetReference(), refs)
            if miss:
                bad.append(("실크 핀 이름 없음", "%s(%s): 핀 %s 옆에 이름 글자가 없음, 선을 꽂는 사람이 극성과 신호를 알 수 있어야 함(layout.py pins <보드> %s, 자리가 없으면 --back)"
                            % (f.GetReference(), f.GetValue(), " ".join(miss[:12]), f.GetReference())))
    led = [f for f in fps if re.match(r"(D|LED)\d", f.GetReference()) and "LED" in (str(f.GetFPID().GetLibItemName()) + f.GetValue()).upper() and len(list(f.Pads())) == 2]
    sw = [f for f in fps if re.match(r"SW\d", f.GetReference())]
    for f in (led if len(led) <= NAME_MANY else []) + (sw if len(sw) <= NAME_MANY else []):
        if not named(f):
            bad.append(("실크 이름 없음", "%s(%s): 무엇을 알리거나 누르는 부품인지 글자가 없음(layout.py silk <보드> --role %s=이름)" % (f.GetReference(), f.GetValue(), f.GetReference())))
    return bad


def m2_backwards(pads, holes):  # M.2 소켓(핀 1~75)의 카드가 나가는 쪽 반대편에 있는 고정 구멍 목록. 카드는 홀수 핀 줄에서 짝수 핀 줄 방향으로 나감. pads {번호: (x, y)}, holes [(참조, (x, y))]
    odd, even = ([p for n, p in pads.items() if n.isdigit() and int(n) <= 75 and int(n) % 2 == k] for k in (1, 0))
    if not {"1", "2", "74", "75"} <= set(pads):
        return []
    c = lambda ps: (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))
    (ox, oy), (ex, ey) = c(odd), c(even)
    d = math.dist((ox, oy), (ex, ey))
    if not 5 < d < 10:  # 두 줄 간격은 약 7.5mm. 한 줄이거나 다른 75핀 부품이면 판단하지 않음
        return []
    ux, uy, mx, my = (ex - ox) / d, (ey - oy) / d, (ox + ex) / 2, (oy + ey) / 2
    on = [(r, (x - mx) * ux + (y - my) * uy) for r, (x, y) in holes if abs((x - mx) * uy - (y - my) * ux) < 2]  # 소켓 가운데 선 위의 구멍
    return [r for r, t in on if t < -25] if not any(t > 25 for _, t in on) else []  # 가장 짧은 카드가 30mm


def seg_dist(p, a, b):  # 점 p 와 선분 ab 사이 거리
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def lip_gap(f, ring):  # 풋프린트의 "PCB Edge" 선(제조사가 정한 보드 끝)과 보드 외곽선 사이 거리 [mm]. 선이 하나로 분명하지 않으면 None (place.edge_line 과 같은 기준)
    import place
    xy = lambda v: (mm(v.x), mm(v.y))
    m = place.EDGE_OFF.search(f.GetFPIDAsString())
    pins = [xy(p.GetFPRelativePosition()) for p in f.Pads() if re.fullmatch(r"[1-9]\d*", p.GetNumber())]
    if ring and m and pins and not f.IsFlipped():
        x, y, t = sum(p[0] for p in pins) / len(pins), max(p[1] for p in pins) + float(m[1]), f.GetOrientation().AsRadians()
        o = xy(f.GetPosition())
        q = (o[0] + x * math.cos(t) + y * math.sin(t), o[1] - x * math.sin(t) + y * math.cos(t))
        return min(seg_dist(q, ring[i - 1], ring[i]) for i in range(len(ring)))
    user = [g for g in f.GraphicalItems() if g.GetLayer() == pcbnew.Dwgs_User]
    if not ring or not any(g.GetClass() == "PCB_TEXT" and ("PCB EDGE" in g.GetText().upper() or g.GetText().upper() == "BOARD EDGE") for g in user):
        return None
    ls = [(xy(g.GetStart()), xy(g.GetEnd())) for g in user if g.GetClass() == "PCB_SHAPE" and g.GetShape() == pcbnew.SHAPE_T_SEGMENT]
    ls = [(a, b) for a, b in ls if math.dist(a, b) > 3 and min(abs(a[0] - b[0]), abs(a[1] - b[1])) < 0.01]
    if len(ls) != 1:
        return None
    (a, b), = ls
    return min(seg_dist(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), ring[i - 1], ring[i]) for i in range(len(ring)))


def esd_far(parts, limit, power):  # 커넥터에서 먼 ESD 보호 소자 [(참조, 넷, 거리)]. parts {참조: (이름, [(넷, (x, y))])}. 저항이나 초크를 건너 이어진 넷은 보지 않음
    out = []
    for r, (name, pads) in parts.items():
        if not re.match(r"(D|U|IC|TVS)\d", r) or not ESD_LINE.search(name.upper()):
            continue
        ds = []
        for n, a in pads:
            if "GND" in n.upper() or POWER_NAME.match(n) or power.match(n.rsplit("/", 1)[-1].upper()):
                continue
            to = [math.dist(a, q) for o, (_, ps) in parts.items() if re.match(r"(J|P|CN|USB|SW|S)\d", o) for m, q in ps if m == n]
            if to:
                ds.append((min(to), n))
        if ds and max(ds)[0] > limit:
            out.append((r, max(ds)[1], max(ds)[0]))
    return out


def entry_side(f):  # 커넥터 입구가 향한 변 이름, 모르거나 뒷면 부품이면 None (판단은 자동 배치와 같은 place.entry_dir)
    import place  # place 가 layout 을 부르므로 여기서 불러옴
    if f.IsFlipped():
        return None
    x, y = mm(f.GetPosition().x), mm(f.GetPosition().y)
    off = lambda r: (r[0] - x, r[1] - y, r[2] - x, r[3] - y)
    pads = []
    for p in f.Pads():
        r = off(box(p.GetBoundingBox()))
        pads.append(dict(n=p.GetNumber(), dx=(r[0] + r[2]) / 2, dy=(r[1] + r[3]) / 2, w=r[2] - r[0], h=r[3] - r[1]))
    d = place.entry_dir(dict(fpid=f.GetFPIDAsString(), rot=f.GetOrientationDegrees() % 360, pads=pads, court=off(court(f)), fab=off(body(f))))
    return None if d is None else place.SIDE_KO[place.SIDES[d]]


FLEX = re.compile(r"FFC|FPC|AFC\d|FH\d\d", re.I)  # 필름 케이블 커넥터: 케이블이 휘고 보드 구멍으로도 지나가므로 보드 변에 붙일 필요가 없음


def cut_dist(c, ps):  # 사각형 c 에서 가장 가까운 외곽선(안쪽 구멍 포함)까지 거리 [mm]. 모서리를 깎은 보드와 구멍 옆 커넥터는 바깥 사각형까지 재면 실제보다 멂
    out = []
    for o in range(ps.OutlineCount()):
        for r in [ps.Outline(o)] + [ps.Hole(o, h) for h in range(ps.HoleCount(o))]:
            v = [(mm(r.CPoint(i).x), mm(r.CPoint(i).y)) for i in range(r.PointCount())]
            for a, q in zip(v, v[1:] + v[:1]):
                n = int(math.dist(a, q) / 0.1) + 1
                out += [dist(c, a[0] + (q[0] - a[0]) * i / n, a[1] + (q[1] - a[1]) * i / n) for i in range(n)]
    return min(out, default=float("inf"))


EMPTY_MIN = 1000  # [mm2] 이보다 작은 빈 사각형은 비율이 커도 알리지 않음 (작은 보드의 버튼, 안테나 둘레)


def empty_rect(e, boxes, step=1.0):  # 상자 e 안에서 boxes 를 피한 가장 큰 빈 사각형 (step [mm] 격자, 줄마다 위로 이어진 빈 칸 높이로 찾음). 없으면 None
    nx, ny, best = int((e[2] - e[0]) / step), int((e[3] - e[1]) / step), (0, None)
    full = [[False] * nx for _ in range(ny)]
    for r in boxes:
        for j in range(max(0, int((r[1] - e[1]) / step)), min(ny, int((r[3] - e[1]) / step) + 1)):
            for i in range(max(0, int((r[0] - e[0]) / step)), min(nx, int((r[2] - e[0]) / step) + 1)):
                full[j][i] = True
    h = [0] * nx
    for j in range(ny):
        h = [0 if full[j][i] else h[i] + 1 for i in range(nx)]
        st = []
        for i, v in enumerate(h + [0]):
            k = i
            while st and st[-1][1] >= v:
                k, q = st.pop()
                if q * (i - k) > best[0]:
                    best = (q * (i - k), (e[0] + k * step, e[1] + (j + 1 - q) * step, e[0] + i * step, e[1] + (j + 1) * step))
            st.append((k, v))
    return best[1]


def fill_ratio(e, fps):  # 부품(몸체+패드) 면적 / 보드 면적
    return sum((o[2] - o[0]) * (o[3] - o[1]) for o in (outline(f) for f in fps if not is_hole(f))) / ((e[2] - e[0]) * (e[3] - e[1]))


def sparse(b):  # 너무 빈 보드 알림 문장 목록. 규격 외곽이나 케이스 때문에 빈 것일 수 있어 위반으로 세지 않음
    e, fps = box(b.GetBoardEdgesBoundingBox()), list(b.GetFootprints())
    area, ratio = (e[2] - e[0]) * (e[3] - e[1]), fill_ratio(e, fps)
    areas = [box(z.GetBoundingBox()) for z in list(b.Zones()) + [z for f in fps for z in f.Zones()] if z.GetIsRuleArea()]  # 안테나 금지 영역은 비워 둔 것이 맞음
    r, out = empty_rect(e, [outline(f) for f in fps] + areas), []
    if ratio < K["fill_min"]:
        out.append("부품 면적 사용률 %.0f%% (%.0f%% 아래). 외곽이 정해진 보드가 아니면 줄일 것" % (100 * ratio, 100 * K["fill_min"]))
    if r and (r[2] - r[0]) * (r[3] - r[1]) >= max(EMPTY_MIN, K["empty_max"] * area):
        out.append("빈 사각형 %.0fx%.0fmm (%.0f,%.0f)~(%.0f,%.0f), 보드의 %.0f%%. 블록을 모으거나 보드를 줄일 것" % (r[2] - r[0], r[3] - r[1], *r, 100 * (r[2] - r[0]) * (r[3] - r[1]) / area))
    return out


def check(b):
    bad = []
    e = box(b.GetBoardEdgesBoundingBox())
    fps = list(b.GetFootprints())
    C = {f.GetReference(): court(f) for f in fps}
    edge_parts, power = re.compile(K["edge_parts"]), re.compile(K["power_net"])
    side, ps = {}, board_poly(b)
    for f in fps:
        ref, c = f.GetReference(), C[f.GetReference()]
        gaps = {"왼쪽": c[0] - e[0], "위": c[1] - e[1], "오른쪽": e[2] - c[2], "아래": e[3] - c[3]}
        s = min(gaps, key=gaps.get)
        if edge_parts.match(ref):
            side[ref] = s
            if FLEX.search(f.GetFPIDAsString()):
                pass
            elif gaps[s] > K["edge_gap_mm"] + 0.005 and (ps is None or cut_dist(c, ps) > K["edge_gap_mm"] + 0.005):  # 1.00mm 로 놓은 부품이 반올림으로 걸리지 않게 함
                bad.append(("배치 가장자리", "%s: 가장자리에서 %.2fmm(가까운 변 %s), %.1fmm 안이어야 꽂거나 누를 수 있음" % (ref, gaps[s], s, K["edge_gap_mm"])))
            elif gaps[s] < K["edge_inset_mm"] - 1e-6 and inset_part(ref, f.GetFPIDAsString()):
                bad.append(("배치 가장자리", "%s: 가장자리에서 %.2fmm(가까운 변 %s), 버튼과 핀 헤더는 %.1fmm 이상 안쪽이어야 기판 분리 때 손상되지 않음" % (ref, gaps[s], s, K["edge_inset_mm"])))
            else:
                d = entry_side(f)
                if d and gaps[s] <= K["edge_gap_mm"] + 0.005 and gaps[d] > K["edge_gap_mm"]:
                    bad.append(("배치 커넥터 방향", "%s(%s): 입구가 %s 변을 향하는데 그 변까지 %.1fmm(붙어 있는 변은 %s), 입구 쪽이 변에 닿게 돌려야 케이블이나 카드를 꽂을 수 있음" % (ref, f.GetFPIDAsString().split(":")[-1], d, gaps[d], s)))
        elif gaps[s] < K["edge_inset_mm"] - 1e-6 and not is_hole(f) and not any(z.GetIsRuleArea() for z in f.Zones()):  # 안테나 모듈은 일부러 변 밖으로 냄
            bad.append(("배치 가장자리", "%s: 가장자리에서 %.2fmm(가까운 변 %s), %.1fmm 이상 안쪽이어야 기판 분리 때 손상되지 않음(가장자리 부품이 아니면 3mm 안쪽)" % (ref, gaps[s], s, K["edge_inset_mm"])))
        if f.IsFlipped() and f.GetAttributes() & pcbnew.FP_SMD and not K["bottom_smd"]:
            bad.append(("배치 뒷면", "%s: 뒷면 SMD, 윗면이어야 JLC 단면 조립으로 주문됨(양면 조립이 꼭 필요하면 design-rules.json 에 bottom_smd: true 와 이유)" % ref))
        if f.GetOrientationDegrees() % 90:
            bad.append(("배치 회전", "%s: 회전 %.1f°, 90° 배수여야 부품 정렬과 배선이 단순함" % (ref, f.GetOrientationDegrees())))
    ring = [(mm(ps.Outline(0).CPoint(i).x), mm(ps.Outline(0).CPoint(i).y)) for i in range(ps.Outline(0).PointCount())] if ps and ps.OutlineCount() else []
    for f in fps:
        d = lip_gap(f, ring) if edge_parts.match(f.GetReference()) else None
        if d is not None and d > K["pcb_edge_tol_mm"]:
            bad.append(("배치 커넥터 끝선", "%s(%s): 풋프린트의 PCB Edge 선이 보드 변에서 %.2fmm, %.1fmm 안으로 겹쳐야 플러그 몸통이 보드에 걸리지 않고 끝까지 꽂힘(코트야드가 보드 밖으로 나가는 것은 정상)"
                        % (f.GetReference(), f.GetFPIDAsString().split(":")[-1], d, K["pcb_edge_tol_mm"])))
    nets = {f.GetReference(): (f.GetValue(), [(p.GetNetname(), (mm(p.GetPosition().x), mm(p.GetPosition().y))) for p in f.Pads() if p.GetNetname()]) for f in fps}
    for r, n, d in esd_far(nets, K["esd_conn_max_mm"], power):
        bad.append(("배치 ESD", "%s(%s): %s 선이 커넥터 핀에서 %.1fmm, %gmm 안이어야 정전기가 보드 안으로 들어오기 전에 빠짐(커넥터가 여럿이면 소자를 나눔)" % (r, nets[r][0], n, d, K["esd_conn_max_mm"])))
    ratio = fill_ratio(e, fps)
    if ratio > K["fill_max"]:
        bad.append(("배치 면적", "보드: 부품 면적 사용률 %.0f%%, %.0f%% 이하여야 2층 배선 통로가 남음(보드를 키우거나 부품을 줄임)" % (100 * ratio, 100 * K["fill_max"])))
    sw = {s for r, s in side.items() if r.startswith("SW")}
    if len(sw) > 1:
        bad.append(("배치 버튼", "버튼: 여러 변에 흩어짐(%s), 한 변에 나란히 있어야 조작 위치가 일정함" % ", ".join("%s=%s" % kv for kv in sorted(side.items()) if kv[0].startswith("SW"))))
    ics = [p for f in fps if IC_REF.match(f.GetReference()) for p in f.Pads()]
    fet_pads = [p for f in fps if re.match(r"^Q\d", f.GetReference()) and POWER_FET.search(f.GetFPIDAsString()) for p in f.Pads()]
    # RJ45 센터탭 커패시터는 IC 핀 대신 잭 몸체까지의 거리로 봄 (핀이 몸체 안쪽이라 핀 기준 거리는 못 맞춤)
    jacks = [(outline(f), {p.GetNetname() for p in f.Pads()}) for f in fps if "RJ45" in f.GetFPIDAsString()]
    # 그 밖의 커넥터(LCD, SD, 센서)는 전원 넷마다 옆에 둔 커패시터 하나를 그 커넥터 몫으로 봄 (여럿 허용하면 IC 커패시터가 커넥터 옆에 몰려도 통과함)
    # 그 넷의 IC 전원 핀이 모두 자기 커패시터를 가졌으면 몰린 것이 아니므로 개수를 세지 않음 (USB-C 는 양쪽 VBUS 핀마다 하나씩 둠)
    conns = [(f.GetReference(), outline(f), {p.GetNetname() for p in f.Pads()}) for f in fps if re.match(r"^J\d", f.GetReference())]
    served = set()
    caps = [(p.GetNetname(), mm(p.GetPosition().x), mm(p.GetPosition().y), f.GetReference()) for f in fps if f.GetReference().startswith("C") and len(f.Pads()) == 2
            and (farad(f.GetValue()) or 0) >= 1e-8 and any("GND" in p.GetNetname().upper() for p in f.Pads()) for p in f.Pads()]
    pin_lim = lambda f: K["decap_max_mm"] if len({p.GetNumber() for p in f.Pads()}) > 6 else K["reg_cap_max_mm"]
    supplied = lambda net: all(any(n == net and dist(box(p.GetBoundingBox()), x, y) <= pin_lim(p.GetParentFootprint()) for n, x, y, _ in caps)
                               for p in ics if p.GetNetname() == net and not ESD_PART.search(p.GetParentFootprint().GetValue().upper()))
    for f in fps:
        v = farad(f.GetValue()) if f.GetReference().startswith("C") and len(f.Pads()) == 2 else None
        if v is None or v > K["decap_c_max_f"]:
            continue
        pw = [p for p in f.Pads() if power.match(p.GetNetname().rsplit("/", 1)[-1].upper())]
        if len(pw) != 1 or not any("GND" in p.GetNetname().upper() for p in f.Pads()):
            continue
        pins = [p for p in ics if p.GetNetname() == pw[0].GetNetname()]
        if pins:
            x, y = mm(pw[0].GetPosition().x), mm(pw[0].GetPosition().y)
            if any(pw[0].GetNetname() in nets and dist(o, x, y) <= K["decap_max_mm"] for o, nets in jacks):
                continue
            if any(p.GetNetname() == pw[0].GetNetname() and dist(box(p.GetBoundingBox()), x, y) <= K["decap_max_mm"] for p in fet_pads):  # 하프브리지 커패시터는 IC 대신 MOSFET 옆이 제자리
                continue
            p = min(pins, key=lambda p: dist(box(p.GetBoundingBox()), x, y))
            d = dist(box(p.GetBoundingBox()), x, y)
            own = next(((r, pw[0].GetNetname()) for r, o, nets in conns if pw[0].GetNetname() in nets and dist(o, x, y) <= K["decap_max_mm"]
                        and ((r, pw[0].GetNetname()) not in served or supplied(pw[0].GetNetname()))), None)
            if d > K["decap_max_mm"] and own:
                served.add(own)
            elif d > K["decap_max_mm"]:
                bga = " (BGA 는 뒷면에서 전원 볼 바로 아래에 둠, 한도를 늘리지 말 것: packs/bga.md)" if "BGA" in p.GetParentFootprint().GetFPIDAsString().upper() else ""
                con = min(((dist(o, x, y), r) for r, o, nets in conns if pw[0].GetNetname() in nets), default=None)  # 센터탭 커패시터를 IC 것으로 오해해 위반을 넘기는 것을 막음
                bad.append(("배치 디커플링", "%s(%s): %s 전원 핀(%s)에서 %.1fmm%s, %.1fmm 안이어야 전원 잡음을 막음%s" % (f.GetReference(), f.GetValue(), p.GetParentFootprint().GetReference(), p.GetNumber(), d, ", 커넥터 %s 몸체에서 %.1fmm" % con[::-1] if con else "", K["decap_max_mm"], bga)))
    # 위 검사는 커패시터마다 가까운 IC 가 있는지만 봄. 같은 전원을 쓰는 IC 가 여럿이면 한 IC 에 커패시터가 몰리고 다른 IC 는 비어도 통과하므로 IC 쪽에서도 봄
    # (ESC 4벌 보드에서 MCU 3개의 가장 가까운 커패시터가 26~41mm 떨어져 있었음, 2026-12-23 확인)
    for f in fps:
        if not re.match(r"^(U|IC)\d", f.GetReference()) or ESD_PART.search(f.GetValue().upper()) or len({p.GetNumber() for p in f.Pads()}) <= 6:
            continue
        ds = [(dist(box(p.GetBoundingBox()), x, y), p.GetNetname(), r) for p in f.Pads() if power.match(p.GetNetname().rsplit("/", 1)[-1].upper()) for n, x, y, r in caps if n == p.GetNetname()]
        if ds and min(ds)[0] > K["ic_cap_max_mm"]:
            d, n, r = min(ds)
            bad.append(("배치 디커플링", "%s(%s): 전원 %s 의 가장 가까운 커패시터가 %s, %.1fmm. 이 IC 몫의 커패시터를 전원 핀 옆 %.1fmm 안에 둬야 함(다른 IC 옆에 몰려 있는지 확인)"
                        % (f.GetReference(), f.GetValue(), n, r, d, K["decap_max_mm"])))
    # 스위칭 전원 인덕터: 스위칭 노드 쪽 패드가 IC 의 SW 핀을 향해야 함. 거꾸로면 SW 구리가 인덕터를 돌아가 비아 하나로 이어지거나 길어짐
    # (과제 보드 인덕터 58개 중 10개가 거꾸로였고 그중 하나는 5A 가 비아 하나를 지남, 2026-12-23 확인)
    by = {f.GetReference(): f for f in fps}
    for f in fps:
        ends = {p.GetNetname() for p in f.Pads()} - {""} if re.match(r"^L\d", f.GetReference()) else ()
        out = [n for n in ends if POWER_NAME.match(n)] or [n for n in ends if re.search(r"\d\s*[uµμ]", f.GetValue()) and any(n == c[0] for c in caps)]
        if len(ends) != 2 or len(out) != 1:
            continue
        sw = next(n for n in ends if n != out[0])
        gap = lambda ps, xy: min((math.hypot(mm(p.GetPosition().x) - x, mm(p.GetPosition().y) - y) for p in ps for x, y in xy), default=0)
        pins = [(mm(q.GetPosition().x), mm(q.GetPosition().y)) for g in fps if re.match(r"^[UQ]\d", g.GetReference()) for q in g.Pads() if q.GetNetname() == sw]
        if not pins:
            continue
        near = {n: gap([p for p in f.Pads() if p.GetNetname() == n], pins) for n in ends}
        if near[sw] > near[out[0]] + 0.5:
            bad.append(("배치 인덕터", "%s: 스위칭 노드 %s 패드가 IC 의 그 핀에서 %.1fmm, 출력 쪽 패드는 %.1fmm. 180도 돌려 스위칭 노드 쪽이 IC 를 향하게 할 것" % (f.GetReference(), sw, near[sw], near[out[0]])))
        # 같은 전원의 다이오드와 출력 커패시터 (과제 보드 58개 회로의 중앙값: 다이오드 5mm, 커패시터 3.5mm. 출력 커패시터가 29~60mm 떨어진 보드도 통과했음)
        bulk = lambda n: [(x, y) for c, x, y, r in caps if c == n and (farad(by[r].GetValue()) or 0) >= 9e-7]
        far = [("출력 커패시터", f.GetReference(), gap([p for p in f.Pads() if p.GetNetname() == out[0]], bulk(out[0])))]
        for d in fps:
            k = [p for p in d.Pads() if p.GetNetname() == sw] if re.match(r"^D\d", d.GetReference()) else []
            to = [p for p in d.Pads() if p.GetNetname() not in ("", sw)] if k else []
            if to and ("GND" in to[0].GetNetname().upper() or bulk(to[0].GetNetname())):
                far.append(("IC 의 SW 핀", d.GetReference(), gap(k, pins)))
                if "GND" in to[0].GetNetname().upper() and not re.search(r"SM[ABCF]J?\d|P[46]SM|TVS|ESD", d.GetValue().upper()):  # 환류 다이오드 접지와 입력 커패시터 접지 (과제 보드 30개 중 12개가 10mm 를 넘었음, 2026-12-23 측정)
                    vin = {q.GetNetname() for g in fps if re.match(r"^[UQ]\d", g.GetReference()) and any(q.GetNetname() == sw for q in g.Pads()) for q in g.Pads()} - {"", sw, out[0]}
                    cin = {r for n, x, y, r in caps if n in vin and "GND" not in n.upper() and (farad(by[r].GetValue()) or 0) >= 9e-7}
                    far.append(("입력 커패시터의 접지 패드", d.GetReference(), gap(to, [(x, y) for n, x, y, r in caps if r in cin and "GND" in n.upper()])))
                if "GND" not in to[0].GetNetname().upper():
                    far.append(("출력 커패시터", d.GetReference(), gap(to, bulk(to[0].GetNetname()))))
        for what, r, d in far:
            if d > K["switch_loop_max_mm"] + 0.05:
                bad.append(("배치 인덕터", "%s: %s 까지 %.1fmm, %gmm 안이어야 스위칭 전류 고리가 작음(잡음, 전압 튐)" % (r, what, d, K["switch_loop_max_mm"])))
    # 3상 게이트 드라이버: IC 하나가 전력 MOSFET 6개 이상의 게이트를 몰면(게이트 저항 하나 건너 포함) MOSFET 줄의 가운데에 있어야 함
    # (통과한 보드 2개는 정가운데, 줄 밖 10mm 에 둔 보드는 게이트선이 서로 엇갈려 9개를 못 이음. 2026-12-22 확인)
    gates = {}  # 넷 → 그 넷이 여는 MOSFET
    for f in fps:
        if re.match(r"^Q\d", f.GetReference()) and POWER_FET.search(f.GetFPIDAsString()):
            g = "1" if re.search(r"D2PAK|TO-", f.GetFPIDAsString()) else "4"
            for p in f.Pads():
                if p.GetNumber() in (g, "G") and p.GetNetname():
                    gates.setdefault(p.GetNetname(), {})[f.GetReference()] = f
    direct = dict(gates)
    for f in fps:
        ends = [p.GetNetname() for p in f.Pads()] if f.GetReference().startswith("R") else []
        for a, c in (ends, ends[::-1]) if len(ends) == 2 else ():
            if a in direct and "GND" not in c.upper() and not power.match(c.rsplit("/", 1)[-1].upper()):
                gates[c] = {**gates.get(c, {}), **direct[a]}
    for f in fps:
        q = {r: o for p in f.Pads() for r, o in gates.get(p.GetNetname(), {}).items()} if re.match(r"^U\d", f.GetReference()) else {}
        if len(q) >= 6:
            pos = [[mm(v) for v in o.GetPosition()] for o in q.values()]
            k = max((0, 1), key=lambda i: max(v[i] for v in pos) - min(v[i] for v in pos))
            lo, hi, at = min(v[k] for v in pos), max(v[k] for v in pos), mm(f.GetPosition()[k])
            if abs(at - (lo + hi) / 2) > (hi - lo) / 4:
                bad.append(("배치 게이트 드라이버", "%s(%s): %s=%.1f, MOSFET %d개 줄(%.1f~%.1f)의 가운데 %.1f 근처(±%.1f)여야 세 상의 게이트선이 서로 엇갈리지 않음" % (f.GetReference(), f.GetValue(), "xy"[k], at, len(q), lo, hi, (lo + hi) / 2, (hi - lo) / 4)))
    # 레귤레이터: 패드 6개 이하 U 중 GND 와 전원 넷 둘 이상에 걸린 것, 전원 넷마다 값과 상관없이 가장 가까운 커패시터
    caps = [(c, q) for c in fps if c.GetReference().startswith("C") and len(c.Pads()) == 2 and any("GND" in q.GetNetname().upper() for q in c.Pads()) for q in c.Pads()]
    for f in fps:
        if not re.match(r"^U\d", f.GetReference()) or len({p.GetNumber() for p in f.Pads()}) > 6:
            continue
        nets = {p.GetNetname() for p in f.Pads()}
        if not any("GND" in n.upper() for n in nets):
            continue
        pnets = sorted(n for n in nets if power.match(n.rsplit("/", 1)[-1].upper()))
        for n in pnets if len(pnets) > 1 else ():
            pins = [box(p.GetBoundingBox()) for p in f.Pads() if p.GetNetname() == n]
            near = [(min(dist(r, mm(q.GetPosition().x), mm(q.GetPosition().y)) for r in pins), c.GetReference()) for c, q in caps if q.GetNetname() == n]
            if near and min(near)[0] > K["reg_cap_max_mm"]:
                bad.append(("배치 레귤레이터", "%s(%s): %s 핀에서 가장 가까운 커패시터 %s 가 %.1fmm, %.1fmm 안이어야 레귤레이터가 발진하지 않고 전압이 흔들리지 않음" % (f.GetReference(), f.GetValue(), n.lstrip("/"), min(near)[1], min(near)[0], K["reg_cap_max_mm"])))
    for h in [f for f in fps if is_hole(f)]:
        hx, hy = mm(h.GetPosition().x), mm(h.GetPosition().y)
        for f in fps:
            if not is_hole(f) and is_part(f) and "Fiducial" not in f.GetFPIDAsString() and dist(C[f.GetReference()], hx, hy) < K["hole_keep_mm"]:
                bad.append(("배치 장착 구멍", "%s: 장착 구멍 %s 중심에서 %.1fmm, %.1fmm 밖이어야 나사머리가 닿지 않음" % (f.GetReference(), h.GetReference(), dist(C[f.GetReference()], hx, hy), K["hole_keep_mm"])))

    # 실크: 참조 문자 + "역할 REF" 글자는 부품 이름표, 나머지 글자는 장애물
    labels, others = [], []
    texts = [(f.GetReference(), f.Reference()) for f in fps if f.Reference().IsVisible() and f.Reference().GetLayer() in SILK]
    for name, t in texts + [(t.GetText(), t) for t in silk_texts(b)]:
        if mm(t.GetTextHeight()) < K["silk_h_mm"] - 1e-3 or mm(t.GetTextThickness()) < K["silk_w_mm"] - 1e-3:
            bad.append(("실크 글자 규격", "'%s': 글자 %.2f/%.2fmm(높이/선폭), %.2f/%.2fmm 이상이어야 제조사가 또렷이 인쇄함" % (name, mm(t.GetTextHeight()), mm(t.GetTextThickness()), K["silk_h_mm"], K["silk_w_mm"])))
        ang = round(t.GetDrawRotation().AsDegrees()) % 360  # 저장된 각도가 180/270 이어도 "읽기 방향 유지" 글자는 0/90 으로 그려짐
        if ang in (180, 270):
            bad.append(("실크 글자 방향", "'%s': %d° 글자, 0° 또는 90°여야 한 방향으로 읽힘" % (name, ang)))
    # 글자마다 면(True = 뒷면)을 붙이고, 패드, 몸체, 실크 선, 다른 글자와는 같은 면끼리만 비교함
    back = {f.GetReference() for f in fps if f.IsFlipped()}
    for f in fps:
        r = f.Reference()
        if r.IsVisible() and r.GetLayer() in SILK:
            labels.append((f.GetReference(), ink(r), r.GetLayer() == pcbnew.B_SilkS))
    for t in silk_texts(b):
        last = t.GetText().split()[-1] if len(t.GetText().split()) > 1 else ""  # "역할 REF" 만 부품 이름표. 한 단어 글자(핀 이름표 D2 등)는 같은 이름 부품이 있어도 아님
        it = (last if last in C else t.GetText(), ink(t), t.GetLayer() == pcbnew.B_SilkS)
        (labels if last in C else others).append(it)
    shown = {(o, bk) for o, _, bk in labels}
    for f in fps:  # 누르는 부품(SW*)은 부품과 같은 면에 참조 문자나 "역할 REF" 글자가 보여야 함 (누르는 쪽에서 읽힘)
        ref = f.GetReference()
        if ref.startswith("SW") and (ref, f.IsFlipped()) not in shown:
            where = "반대 면에만 있음" if (ref, not f.IsFlipped()) in shown else "참조 문자도 '역할 REF' 글자도 안 보임"
            bad.append(("실크 버튼 표시 없음", "%s(%s): %s, 누르는 면에서 무엇을 누르는 버튼인지 보여야 함(layout.py silk --role %s=%s, 자리가 없으면 주변 글자나 부품을 옮김)" % (ref, f.GetValue(), where, ref, f.GetValue())))
    bad += missing_names(b, fps)
    holes = [(f.GetReference(), (mm(f.GetPosition().x), mm(f.GetPosition().y))) for f in fps if is_hole(f)]
    for f in fps:
        wrong = m2_backwards({p.GetNumber(): (mm(p.GetPosition().x), mm(p.GetPosition().y)) for p in f.Pads()}, holes)
        if wrong:
            bad.append(("M.2 소켓 방향", "%s: 카드가 고정 구멍 %s 의 반대쪽으로 나감, 소켓을 180° 돌려야 카드를 끼울 수 있음" % (f.GetReference(), " ".join(wrong))))
    pads = [(f.GetReference(), box(p.GetBoundingBox()), p.IsOnLayer(pcbnew.F_Mask), p.IsOnLayer(pcbnew.B_Mask)) for f in fps for p in f.Pads()]  # 마스크로 덮인 패드는 납땜하지 않음
    B = {f.GetReference(): body(f) for f in fps if not is_hole(f) and is_part(f)}
    O = {f.GetReference(): outline(f) for f in fps if not is_hole(f) and is_part(f)}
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
        if near != o and o in O and dist(O[near], x, y) + OWN_TOL < dist(O[o], x, y):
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


PIN_SLIDE = (0, 0.3, -0.3, 0.6, -0.6)  # [mm] 자리가 없을 때 이름표를 핀 줄 방향으로 비키는 거리 (2.54mm 간격에서 이웃 핀 이름표와 안 섞이는 범위, 임의 값)


def pin_label(net):  # 넷 이름 → 핀 이름표 글자. 이름 없는 넷이면 None
    n = net.split("/")[-1]
    if not n or n.startswith(("unconnected-", "Net-(")):
        return None
    return n[1:] if n[0] == "+" and len(n) > 1 else n


def pin_sides(pts, centre, tol=0.5):
    """핀 중심 [(x, y)] → 핀마다 (축, 방향). 축 "x" = 세로 줄이라 이름표를 x 방향으로 비킴, "y" = 가로 줄.
    방향 +1/-1, 놓을 수 없는 가운데 줄은 None. 한 줄이면 보드 중심(centre) 쪽, 여러 줄이면 바깥 두 줄만 바깥쪽"""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    ax = "x" if max(ys) - min(ys) >= max(xs) - min(xs) else "y"
    k = 0 if ax == "x" else 1
    rows = []
    for v in sorted(p[k] for p in pts):
        if not rows or v - rows[-1] > tol:
            rows.append(v)
    out = []
    for p in pts:
        i = min(range(len(rows)), key=lambda j: abs(rows[j] - p[k]))
        if len(rows) == 1:
            out.append((ax, 1 if centre[k] > rows[0] else -1))
        else:
            out.append((ax, -1 if i == 0 else 1 if i == len(rows) - 1 else None))
    return out


def pins(b, refs, size, back_side, given=None):
    # 4-1. 헤더 핀 이름표를 놓고 (놓지 못한 "REF.핀" 목록, 놓은 글자 집합)을 돌려주는 함수
    e, ps = grow(box(b.GetBoardEdgesBoundingBox()), -K["board_margin_mm"]), board_poly(b)
    centre = mid(box(b.GetBoardEdgesBoundingBox()))
    fps = list(b.GetFootprints())
    fail, done = [], set()
    for ref in refs:
        f = next(x for x in fps if x.GetReference() == ref)
        s = back_side or f.IsFlipped()  # 이름표 면 (True = 뒷면)
        layer = pcbnew.B_SilkS if s else pcbnew.F_SilkS
        label = lambda p: (given or {}).get("%s.%s" % (ref, p.GetNumber())) or pin_label(p.GetNetname())
        pads = [p for p in f.Pads() if p.GetNumber() and label(p)]
        if not pads:
            continue
        mine = [(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)) for p in pads]
        names = {label(p) for p in pads} | {pin_label(p.GetNetname()) for p in pads}
        for t in silk_texts(b):  # 이전 실행의 같은 이름표(핀에서 6mm 안)는 지우고 새로 놓음
            if t.GetLayer() == layer and t.GetText() in names and any(math.dist(mid(box(t.GetBoundingBox())), q) < 6 for q in mine):
                b.Delete(t)
        others = [x for x in fps if x is not f and not is_hole(x)]
        obst = ([grow(box(p.GetBoundingBox()), K["silk_pad_gap_mm"]) for x in fps for p in x.Pads() if p.IsOnLayer(pcbnew.B_Cu if s else pcbnew.F_Cu)]
                + [grow(outline(x), K["silk_body_gap_mm"]) for x in others if x.IsFlipped() == s]
                + [grow(A, K["silk_art_gap_mm"]) for r, A in silk_art(others) if (next(x for x in others if x.GetReference() == r).IsFlipped()) == s])
        placed = [box(t.GetBoundingBox()) for t in silk_texts(b) if (t.GetLayer() == pcbnew.B_SilkS) == s]
        placed += [box(x.Reference().GetBoundingBox()) for x in fps if x.Reference().IsVisible() and (x.Reference().GetLayer() == pcbnew.B_SilkS) == s]
        own = [outline(f)] + [A for r, A in silk_art([f])] if f.IsFlipped() == s else []  # 같은 면이면 몸체, 실크 선 밖에서 시작
        for p, (ax, side) in zip(pads, pin_sides(mine, centre)):
            pr = box(p.GetBoundingBox())
            if side is None:
                fail.append("%s.%s" % (ref, p.GetNumber())); continue
            t = pcbnew.PCB_TEXT(b)
            t.SetText(label(p)); t.SetLayer(layer); t.SetMirrored(s)
            t.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(size), pcbnew.FromMM(size)))
            t.SetTextThickness(pcbnew.FromMM(K["silk_w_mm"]))
            t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
            t.SetTextAngleDegrees(0 if ax == "x" else 90)
            t.SetPosition(pcbnew.VECTOR2I(0, 0))
            bb = box(t.GetBoundingBox())
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            px, py = mid(pr)
            band = [pr] + [o for o in own if (o[1] <= py <= o[3] if ax == "x" else o[0] <= px <= o[2])]  # 핀과 같은 높이(세로 줄) 또는 같은 열(가로 줄)에 걸친 것
            g = K["silk_gap_mm"]
            if ax == "x":
                edge = max(o[2] for o in band) if side > 0 else min(o[0] for o in band)
                cands = [(edge + side * (g + w / 2), py + d) for d in PIN_SLIDE]
            else:
                edge = max(o[3] for o in band) if side > 0 else min(o[1] for o in band)
                cands = [(px + d, edge + side * (g + h / 2)) for d in PIN_SLIDE]
            for x, y in cands:
                R = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                if (inside(R, e) and on_board(ps, R, K["board_margin_mm"]) and not any(hit(R, o) for o in obst)
                        and not any(hit(R, grow(q, K["silk_text_gap_mm"])) for q in placed)):
                    break
            else:
                fail.append("%s.%s" % (ref, p.GetNumber())); continue
            t.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
            b.Add(t)
            t.thisown = 0  # 보드가 소유
            placed.append(R)
            done.add(label(p))
    return fail, done


# 5. 자체 점검 (pcbnew 없이)
def selftest():
    es = {"J1": ("USB", [("/DP", (0, 0)), ("VBUS", (0, 1))]), "U3": ("USBLC6-2SC6", [("/DP", (3, 4)), ("VBUS", (40, 0))]), "D4": ("SM712", [("/DP", (30, 40))]), "D5": ("SS34", [("/DP", (90, 0))])}
    assert esd_far(es, 15, re.compile("VBUS")) == [("D4", "/DP", 50.0)] and seg_dist((1, 2), (0, 0), (4, 0)) == 2
    m2 = {str(n): (n * 0.25, 3.8 if n % 2 == 0 else -3.8) for n in range(1, 76)}
    assert m2_backwards(m2, [("H1", (9.5, -78))]) == ["H1"] and m2_backwards(m2, [("H1", (9.5, 78))]) == []
    assert m2_backwards(m2, [("H1", (40, -78)), ("H2", (9.5, -4))]) == [] and m2_backwards({"1": (0, 0), "2": (0, 5)}, [("H1", (0, -78))]) == []
    row = {"1": (0, 0), "2": (2.54, 0), "3": (5.08, 0)}
    word = lambda t, x: (t, (x - 0.8, 2, x + 0.8, 3))
    assert unnamed(row, [word("H", 0), word("L", 2.54), word("GND", 5.08)], "J5") == []
    assert unnamed(row, [("CAN J5", (0, 2, 5, 3))], "J5") == ["2", "3"] and unnamed(row, [("H L GND", (0, 2, 5, 3))], "J5") == []  # 제목 한 낱말은 핀 하나 몫
    assert unnamed(row, [("BOOT SW2 X J6", (0, 2, 5, 3))], "J5", {"J6"}) == ["1", "2", "3"] and words("PWR D3", "D3", {"D3"}) == ["PWR"]
    assert unnamed({k: (x / 2, y) for k, (x, y) in row.items()}, [], "J5") == []  # 1.27mm 간격은 요구하지 않음
    assert empty_rect((0, 0, 40, 30), [(0, 0, 9.5, 29), (20, 20, 39, 29)]) == (10, 0, 40, 20) and empty_rect((0, 0, 4, 4), [(0, 0, 4, 4)]) is None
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
        assert cfg["edge_inset_mm"] < cfg["edge_gap_mm"]
        assert FLEX.search("Connector_FFC-FPC:Hirose_FH12-40S-0.5SH_1x40-1MP_P0.50mm_Horizontal") and not FLEX.search("Connector_JST:JST_GH_SM06B-GHS-TB_1x06-1MP_P1.25mm_Horizontal")
        assert inset_part("SW1", "Button_Switch_SMD:SW_SPST_TL3342") and not inset_part("SW1", "Button_Switch_SMD:SW_SPST_EVQP7A_SideActuated")
        assert not inset_part("SW1", "Button_Switch_SMD:SW_SPDT_Shouhan_MSK12C02") and inset_part("SW1", "Button_Switch_SMD:SW_SPDT_CK_JS102011SAQN")
        assert inset_part("J2", "Connector_PinHeader_2.54mm:PinHeader_1x20_P2.54mm_Vertical") and not inset_part("J1", "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12")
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
    for v, f in (("100nF", 1e-7), ("4u7", 4.7e-6), ("u1", 1e-7), ("100NF", 1e-7), ("C_100n_0402", 1e-7), ("10uF 25V", 1e-5), ("0.1uF/50V", 1e-7), ("100n50V", 1e-7), ("2.2 uF", 2.2e-6), ("22p", 2.2e-11)):
        assert abs(farad(v) / f - 1) < 1e-6, (v, farad(v))
    assert farad("DNP") is None and farad("CL10A106KP8NNNC") is None
    assert IC_REF.match("U1") and IC_REF.match("X1") and not IC_REF.match("USB1") and not IC_REF.match("J1")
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
    # 7) 핀 이름표: 넷 이름 정리, 한 줄 헤더는 보드 중심 쪽, 두 줄 헤더는 줄마다 바깥, 세 줄이면 가운데 줄 없음
    assert pin_label("/GP0") == "GP0" and pin_label("+3V3") == "3V3" and pin_label("GND") == "GND" and pin_label("/sub/SDA") == "SDA"
    assert pin_label("Net-(J2-Pad3)") is None and pin_label("unconnected-(J2-Pin_4-Pad4)") is None and pin_label("") is None
    col = [(10, 0), (10, 2.54), (10, 5.08)]
    assert pin_sides(col, (30, 3)) == [("x", 1)] * 3 and pin_sides(col, (0, 3)) == [("x", -1)] * 3
    assert pin_sides([(0, 50), (2.54, 50), (5.08, 50)], (3, 20)) == [("y", -1)] * 3
    two = [(0, 0), (2.54, 0), (0, 2.54), (2.54, 2.54), (0, 5.08), (2.54, 5.08)]
    assert [s for _, s in pin_sides(two, (99, 99))] == [-1, 1, -1, 1, -1, 1]
    grid = [(x, y) for y in (0, 2.54, 5.08) for x in (0, 2.54, 5.08)]
    assert [s for _, s in pin_sides(grid, (99, 99))][:3] == [-1, None, 1]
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


def parse_pins(a):  # pins 옵션 해석 → (참조 목록, 글자 높이, 뒷면 여부, {"REF.핀": 글자}). 사용법 오류는 ValueError
    refs, size, back_side, given, i = [], K["silk_h_mm"], False, {}, 2
    while i < len(a):
        if a[i] == "--back":
            back_side = True; i += 1
        elif a[i] == "--size" and i + 1 < len(a):
            size = float(a[i + 1]); i += 2
        elif a[i] == "--name" and i + 1 < len(a):
            k, _, v = a[i + 1].partition("=")
            if "." not in k or not v:
                raise ValueError("--name 은 REF.핀=글자 형식: %s" % a[i + 1])
            given[k] = v; i += 2
        elif a[i].startswith("--"):
            raise ValueError("알 수 없는 인자 또는 값 없음: %s" % a[i])
        else:
            refs.append(a[i]); i += 1
    if not refs:
        raise ValueError("pins 는 헤더 참조(J2 J3 ...)가 하나 이상 필요")
    return refs, size, back_side, given


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(a) < 2 or a[0] not in ("check", "silk", "pins"):
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    if pcbnew is None:
        die("pcbnew 를 불러올 수 없음. KiCad 내장 python 으로 실행(kpaths.py 출력의 python 줄)")
    if not os.path.isfile(a[1]):
        die("보드 파일 없음: %s" % a[1])
    try:
        K.update(load_cfg(os.path.dirname(os.path.abspath(a[1]))))
        args = parse_silk(a) if a[0] == "silk" else parse_pins(a) if a[0] == "pins" else None
        kpaths.quiet()
        b = pcbnew.LoadBoard(a[1])
    except (ValueError, OSError, RuntimeError) as ex:
        die("실행 못 함: %s" % ex)
    if a[0] == "check":
        bad = check(b)
        print("\n".join(report(bad) + ["알림: " + t for t in sparse(b)]))
        sys.exit(1 if bad else 0)
    if a[0] == "pins":
        refs, size, back_side, given = args
        if set(refs) - {f.GetReference() for f in b.GetFootprints()}:
            die("보드에 없는 참조: %s" % ", ".join(sorted(set(refs) - {f.GetReference() for f in b.GetFootprints()})))
        fail, done = pins(b, refs, size, back_side, given)
        shutil.copy2(a[1], a[1] + ".bak")
        pcbnew.SaveBoard(a[1], b)
        print("핀 이름표 배치 완료(%s). 자리 없어 못 놓은 핀: %s" % ("뒷면" if back_side else "부품 면", ", ".join(fail) or "없음"))
        if fail and not back_side:
            print("  부품 면에 자리가 없으면 --back 으로 뒷면에 놓을 수 있음(다른 면의 같은 이름표는 지우지 않으므로 한쪽만 쓸 것)")
        labels = {"'%s'" % t for t in done}
        bad = [x for x in check(b) if x[0].startswith("실크") and x[1].split(":")[0] in labels]  # 이 명령이 놓은 이름표의 위반만
        print("\n".join(report(bad, "핀 이름표 실크 위반")))
        sys.exit(1 if bad or fail else 0)
    size, roles, keep = args
    if keep - {f.GetReference() for f in b.GetFootprints()}:
        die("--keep 참조 문자가 보드에 없음: %s" % ", ".join(sorted(keep - {f.GetReference() for f in b.GetFootprints()})))
    fail = silk(b, size, roles, keep)
    shutil.copy2(a[1], a[1] + ".bak")
    pcbnew.SaveBoard(a[1], b)
    print("실크 배치 완료. 자리 없어 숨김: %s" % (", ".join(fail) or "없음"))
    shown = {t.GetText().split()[-1] for t in silk_texts(b) if len(t.GetText().split()) > 1}  # "역할 REF" 글자로 보이는 부품
    hidden = sorted(f.GetReference() for f in b.GetFootprints() if not is_hole(f) and not f.Reference().IsVisible() and f.GetReference() not in shown)
    print("참조 문자가 안 보이는 부품 전체(이전 실행에서 숨긴 것 포함, 보고에 적을 것): %s" % (", ".join(hidden) or "없음"))
    bad = [x for x in check(b) if x[0].startswith("실크")]
    print("\n".join(report(bad, "남은 실크 위반")))
    sys.exit(1 if bad else 0)
