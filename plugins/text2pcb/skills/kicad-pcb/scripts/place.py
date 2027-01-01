# 자동 배치 초안 — 외곽·장착 구멍·가장자리 부품·RF 모듈·IC·수동 부품 좌표를 규칙으로 정해 place.json 으로 저장하고 kce 로 적용
# 사용: python place.py <프로젝트 폴더 또는 .kicad_pro> --size W,H [--at X,Y] [--holes 0|2|4] [--edge REF=bottom|top|left|right ...] [--keep REF,REF,...] [--keep-outline] [--npth] [--dry-run]
#       python place.py --selftest        (kce·KiCad 없이 도는 자체 점검)
#   전제: kce pcb update 로 풋프린트가 보드에 들어와 있음(위치는 아무 데나). 규칙은 references/placement.md
#   결과: 보드 폴더에 place.json(kce run 용, 재현용) 저장 + 적용. --dry-run 이면 파일만 저장하고 보드는 그대로
#   --at 은 외곽 왼쪽 위(기본 100,100), --holes 는 장착 구멍 총 개수(회로도에서 온 H* 포함, 기본 4, 기존 H* 가 더 많으면 그 개수). 수치 기준은 design-defaults.json 과 design-rules.json (layout.load_cfg)
#   모자란 구멍은 앞뒤로 구리가 드러난 도금 홀을 GND 에 붙여 보드 전용으로 만듦(회로도 일치 검사에 안 걸림). 회로도의 H*(Mechanical:MountingHole_Pad, GND)를 먼저 씀
#   --npth 는 비도금 구멍: 절연, 고전압, 상용 전원 보드와 케이스를 GND 에서 떼는 보드
#   --keep 은 지금 자리에 그대로 두고 장애물로만 쓰는 부품(표준 외곽 템플릿 좌표에 먼저 놓은 헤더·구멍·잭). 그대로 둔 H* 가 있으면 구멍을 새로 만들거나 옮기지 않음
#   --keep-outline 은 이미 그린 외곽(템플릿 다각형)을 그대로 둠. --at·--size 는 그 외곽을 감싸는 사각형
#   kce pcb place near 대신 직접 자리를 찾음: kce 는 안테나 금지영역까지 덮는 RF 모듈 코트야드를 장애물로 봐서 모듈 둘레 부품을 멀리 밀어냄
#   종료 코드: 0 성공, 1 일부 부품을 못 놓음(남은 일 참고), 2 실행 못 함(사용법 오류, kce 실패)
import sys, os, re, json, math, glob, shutil, tempfile, subprocess
import layout, kpaths
from layout import hit, grow, inside, dist, mid

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

GRID = 0.25      # [mm] 좌표 격자 (placement.md)
SEARCH_R = 30.0  # [mm] 앵커에서 자리를 찾는 최대 반경 (임의 값, 큰 보드에서 확인 후 조정 필요)
RUN_TIMEOUT = 300  # [s] kce 호출 하나의 제한 시간 (임의 값, 큰 보드에서 확인 후 조정 필요)
SIDES = ("top", "left", "bottom", "right")  # 반시계 순서. 인덱스가 곧 방향 번호(위 0, 왼쪽 1, 아래 2, 오른쪽 3)
SIDE_KO = {"top": "위", "left": "왼쪽", "bottom": "아래", "right": "오른쪽"}
# design-defaults.json 에 없는 기준: 보드 폴더 design-rules.json 으로 덮어쓸 수 있는 기본값 (추가 제안 키)
EXTRA = {
    "place_gap_mm": 0.25,    # [mm] 부품 코트야드 사이 최소 간격
    "inner_margin_mm": 3.0,  # [mm] 가장자리 부품이 아닌 부품과 보드 변 사이 간격 (placement.md "3mm inside the edge")
    "hole_drill_mm": 3.2,    # [mm] 장착 구멍 지름 (M3)
    "rf_ant_min_mm": 3.0,    # [mm] 코트야드가 패드 범위보다 이만큼 더 나온 쪽을 안테나 쪽으로 봄 (임의 값, 다른 RF 모듈로 확인 후 조정 필요)
}


# 1. 격자·회전 계산
def snap(v, mode="round"):  # v 를 격자에 맞춤. ceil 은 값이 커지는 쪽, floor 는 작아지는 쪽
    n = v / GRID
    n = round(n) if mode == "round" else math.ceil(n - 1e-9) if mode == "ceil" else math.floor(n + 1e-9)
    return round(n * GRID, 4)


def rot_off(dx, dy, k):  # (dx, dy) 를 화면 기준 반시계 k*90° 돌린 값 (y 는 아래로 증가)
    return [(dx, dy), (dy, -dx), (-dx, -dy), (-dy, dx)][k % 4]


def rot_box(b, k):  # 원점 기준 상자를 반시계 k*90° 돌린 상자
    pts = [rot_off(x, y, k) for x in (b[0], b[2]) for y in (b[1], b[3])]
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def shift(b, x, y):
    return (b[0] + x, b[1] + y, b[2] + x, b[3] + y)


# 2. 보드 파일에서 풋프린트 하나의 글을 잘라 내는 함수. 없으면 None
def fp_text(text, ref):
    i = text.find('(property "Reference" "%s"' % ref)
    s = text.rfind("(footprint ", 0, i) if i >= 0 else -1
    if s < 0:
        return None
    depth, j, quoted = 0, s, False  # 괄호 짝 맞추기, 따옴표 안의 괄호는 무시
    while j < len(text):
        ch = text[j]
        if ch == '"' and text[j - 1] != "\\":
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    return text[s:j]


# 2-1. 풋프린트 F.Fab 선의 범위(원점 기준, 현재 회전 반영)를 읽는 함수. 없으면 None
def fab_box(text, ref, rot):
    pts = []
    for m in re.finditer(r'\(fp_(?:line|rect)\s+\(start ([-\d.]+) ([-\d.]+)\)\s+\(end ([-\d.]+) ([-\d.]+)\)(?:(?!\(fp_).)*?\(layer "F\.Fab"\)', fp_text(text, ref) or "", re.S):
        v = [float(g) for g in m.groups()]
        pts += [(v[0], v[1]), (v[2], v[3])]
    if not pts:
        return None
    b = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    return rot_box(b, round(rot / 90) % 4)


# 2-2. 커넥터 풋프린트의 "PCB Edge" 선(제조사가 정한 보드 끝, 원점 기준, 현재 회전 반영)을 납작한 상자로 읽는 함수. 선이 하나로 분명하지 않으면 None
#      D-sub 는 선 대신 이름(EdgePinOffset7.70mm)에 있음: 원점 기준 아래쪽(+y) 마지막 핀 줄에서 그만큼 떨어진 곳
EDGE_OFF = re.compile(r"EdgePinOffset([\d.]+)mm")


def edge_line(text, ref, rot):
    t = fp_text(text, ref) or ""
    m = EDGE_OFF.search(t.split("\n", 1)[0])
    pins = [(float(x), float(y)) for x, y in re.findall(r'\(pad "[1-9]\d*" [^()]*\(at ([-\d.]+) ([-\d.]+)', t)]
    if m and pins:
        y = max(p[1] for p in pins) + float(m[1])
        return rot_box((min(p[0] for p in pins), y, max(p[0] for p in pins), y), round(rot / 90) % 4)
    if not re.search(r'\(fp_text user "(?:[^"]*PCB edge[^"]*|board edge)"(?:(?!\(fp_).)*?\(layer "Dwgs\.User"', t, re.S | re.I):
        return None
    ls = [[float(g) for g in m.groups()] for m in re.finditer(r'\(fp_line\s+\(start ([-\d.]+) ([-\d.]+)\)\s+\(end ([-\d.]+) ([-\d.]+)\)(?:(?!\(fp_).)*?\(layer "Dwgs\.User"\)', t, re.S)]
    ls = [v for v in ls if math.dist(v[:2], v[2:]) > 3 and min(abs(v[0] - v[2]), abs(v[1] - v[3])) < 0.01]
    if len(ls) != 1:
        return None
    a, b, c, d = ls[0]
    return rot_box((min(a, c), min(b, d), max(a, c), max(b, d)), round(rot / 90) % 4)


# 3. 풋프린트 하나(kce pcb footprint JSON)를 계산용 부품으로 바꾸는 함수. 좌표는 모두 원점 기준 오프셋(현재 회전 상태)
def pads_box(pads):
    return (min(q["dx"] - q["w"] / 2 for q in pads), min(q["dy"] - q["h"] / 2 for q in pads),
            max(q["dx"] + q["w"] / 2 for q in pads), max(q["dy"] + q["h"] / 2 for q in pads))


def antenna_dir(court, pbox, need):  # 코트야드가 패드 범위보다 가장 많이 나온 쪽의 방향 번호, need 이하면 None
    ext = [pbox[1] - court[1], pbox[0] - court[0], court[3] - pbox[3], court[2] - pbox[2]]  # 위 왼쪽 아래 오른쪽
    i = max(range(4), key=lambda n: ext[n])
    return i if ext[i] > need else None


def make_part(j, K, fab=None, lip=None):
    x, y = j["x"], j["y"]
    c = j["courtyard"]
    pads = [dict(n=p["number"], net="" if p["net"].startswith("unconnected-") else p["net"], dx=p["x"] - x, dy=p["y"] - y, w=p["size"][0], h=p["size"][1])
            for p in j.get("pads", []) if any(l.endswith(".Cu") for l in p["layers"])]
    ref, fpid = j["reference"], j["fpid"]
    p = dict(ref=ref, fpid=fpid, value=j.get("value", ""), x=x, y=y, rot=j["rotation"] % 360, npads=len(pads), pads=pads,
             court=(c["min"][0] - x, c["min"][1] - y, c["max"][0] - x, c["max"][1] - y), body=fab if fpid.startswith("RF_Module:") else None, fab=fab, ant=None,
             hole=bool(re.match(r"^H\d", ref) or "MountingHole" in fpid), rf=fpid.startswith("RF_Module:"))
    if p["rf"] and pads:
        p["ant"] = antenna_dir(p["court"], pads_box(pads), K["rf_ant_min_mm"])
    if lip:  # 보드 변에 맞출 상자: 코트야드의 입구 쪽 변을 "PCB Edge" 선으로 바꾼 것. 그 선 바깥은 보드 밖으로 나가는 것이 맞음
        c, k = list(p["court"]), 1 if lip[2] - lip[0] > lip[3] - lip[1] else 0
        c[k if abs(lip[k] - c[k]) < abs(lip[k] - c[k + 2]) else k + 2] = lip[k]
        p["flush"] = tuple(c)
    return p


# 4. 부품을 (x, y, rot) 에 놓았을 때의 자세: 코트야드·패드 절대 좌표, solid(몸체+패드, 보드 안·구멍 거리 검사), obst(다른 부품과 겹침 검사)
def at(p, x, y, rot):
    k = round((rot - p["rot"]) / 90) % 4
    court = shift(rot_box(p["court"], k), x, y)
    pads = []
    for q in p["pads"]:
        dx, dy = rot_off(q["dx"], q["dy"], k)
        w, h = (q["h"], q["w"]) if k % 2 else (q["w"], q["h"])
        pads.append((q["net"], q["n"], x + dx, y + dy, w, h))
    solid, obst = shift(rot_box(p["flush"], k), x, y) if p.get("flush") else court, [court]
    if p["rf"] and pads:  # RF 모듈: 코트야드는 안테나 금지영역까지 덮으므로 몸체+패드를 몸체로 보고, 금지영역은 따로 장애물
        pb = (min(q[2] - q[4] / 2 for q in pads), min(q[3] - q[5] / 2 for q in pads), max(q[2] + q[4] / 2 for q in pads), max(q[3] + q[5] / 2 for q in pads))
        solid = union(shift(rot_box(p["body"], k), x, y), pb) if p["body"] else pb
        obst = [solid]
        if p["ant"] is not None:
            d = (p["ant"] + k) % 4
            i = {0: 1, 1: 0, 2: 3, 3: 2}[(d + 2) % 4]  # 안테나 반대쪽 변의 상자 인덱스
            obst = [grow(solid, abs(court[i] - solid[i]))]  # 몸체 둘레 코트야드 여유(안테나 반대쪽에서 잼)까지 장애물, gate 겹침 검사와 맞춤
            obst.append([(court[0], court[1], court[2], pb[1]), (court[0], court[1], pb[0], court[3]),
                         (court[0], pb[3], court[2], court[3]), (pb[2], court[1], court[2], court[3])][d])
    return dict(ref=p["ref"], x=x, y=y, rot=rot % 360, court=court, pads=pads, solid=solid, obst=obst, ant=None if p["ant"] is None else (p["ant"] + k) % 4)


def pad_xy(pz, num, net=None):  # 자세 pz 의 패드(번호, 넷이 주어지면 넷도 맞는 것) 중심, 없으면 None
    for q in pz["pads"]:
        if q[1] == num and (net is None or q[0] == net):
            return q[2], q[3]
    return None


# 5. 놓을 수 있는 자리인지 검사. occ 는 gap 만큼 키워 둔 장애물 상자 목록, holes 는 장착 구멍 중심 목록
def legal(pz, occ, B, holes, K, margin):
    if not inside(pz["solid"], grow(B, -margin)):
        return False
    if any(hit(o, g) for o in pz["obst"] for g in occ):
        return False
    return all(dist(pz["solid"], hx, hy) >= K["hole_keep_mm"] for hx, hy in holes)


def offsets(radius):  # 앵커에서 가까운 순서의 격자 오프셋 (거리, dx, dy)
    n = int(radius / GRID)
    out = [(math.hypot(i, j) * GRID, i * GRID, j * GRID) for i in range(-n, n + 1) for j in range(-n, n + 1)]
    return sorted(t for t in out if t[0] <= radius)


OFFS = []  # 처음 쓸 때 만듦


def find_spot(p, anchor, link_net, occ, B, holes, K, margin):
    # 앵커 근처에서 가장 가까운 자리: 점수 = link_net 패드와 앵커 거리(없으면 몸체 중심과 앵커 거리). 회전은 4가지(현재 회전 우선)
    if not OFFS:
        OFFS.extend(offsets(SEARCH_R))
    rots = [(p["rot"] + 90 * i) % 360 for i in range(4)]
    ax, ay = snap(anchor[0]), snap(anchor[1])
    z = [at(p, 0, 0, r) for r in rots]
    reach = max([math.hypot(q[2], q[3]) for pz in z for q in pz["pads"]] + [math.hypot(*mid(pz["solid"])) for pz in z]) + GRID
    best = None
    for r, dx, dy in OFFS:
        if best and r - reach > best[0]:
            break
        x, y = ax + dx, ay + dy
        for i, rot in enumerate(rots):
            pz = at(p, x, y, rot)
            if not legal(pz, occ, B, holes, K, margin):
                continue
            ds = [math.hypot(q[2] - anchor[0], q[3] - anchor[1]) for q in pz["pads"] if q[0] == link_net] if link_net else []
            sc = (min(ds) if ds else math.hypot(*[a - b for a, b in zip(mid(pz["solid"]), anchor)])) + 0.01 * i
            if best is None or sc < best[0]:
                best = (sc, x, y, rot)
    return best


# 6. 부품 분류
def is_gnd(net):
    return "GND" in net.upper()


def classify(parts, K):  # {종류: [ref...]}  종류: hole rf edge ic sat
    edge = re.compile(K["edge_parts"])
    out = {"hole": [], "rf": [], "edge": [], "ic": [], "sat": []}
    for r in sorted(parts, key=natkey):
        p = parts[r]
        out["hole" if p["hole"] else "rf" if p["rf"] else "edge" if edge.match(r) else "ic" if re.match(r"^U\d", r) else "sat"].append(r)
    return out


def natkey(r):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", r)]


def power_nets(p, K):  # 부품에 물린 전원 넷(GND 제외). 배럴잭은 넷 이름과 상관없이 전원
    pw = re.compile(K["power_net"])
    return {q["net"] for q in p["pads"] if q["net"] and not is_gnd(q["net"]) and ("BarrelJack" in p["fpid"] or pw.match(q["net"].rsplit("/", 1)[-1].upper()))}


def power_inputs(parts, refs, K):
    # 전원 입력 커넥터: VBUS 넷이 있는 가장자리 부품(그중 USB 커넥터가 있으면 그것만, VBUS 핀을 내놓은 핀 헤더 제외), 없으면 전원 넷이 있는 USB 커넥터,
    # 그것도 없으면 전원 넷 하나와 GND 말고는 물린 넷이 없는 커넥터(단자대, 배럴잭, 납땜 패드). 여럿이면 넷 이름이 입력을 뜻하는 것(VIN, BATT 등)만
    a = [r for r in refs if any(re.search("VBUS", q["net"], re.I) for q in parts[r]["pads"])]
    usb = [r for r in a if "USB" in parts[r]["fpid"].upper()] or a or [r for r in refs if "USB" in parts[r]["fpid"].upper() and power_nets(parts[r], K)]
    if usb:
        return usb
    dc = [r for r in refs if r.startswith("J") and len(power_nets(parts[r], K)) == 1
          and all(q["net"] in power_nets(parts[r], K) or is_gnd(q["net"]) for q in parts[r]["pads"] if q["net"])]
    return [r for r in dc if re.search(r"VIN|BAT|RAW|VMOT|_IN\b|DC", " ".join(power_nets(parts[r], K)), re.I)] or dc


def input_nets(parts, pin, K):  # 전원 입력 커넥터의 전원 넷과, 거기서 퓨즈, 다이오드, 비드(2핀 F, D, FB)를 지나 이어지는 넷
    nets = set().union(*(power_nets(parts[r], K) for r in pin))
    grew = True
    while grew:
        grew = False
        for r, p in parts.items():
            ends = {q["net"] for q in p["pads"] if q["net"]}
            if re.match(r"^(FB?|D)\d", r) and len(ends) == 2 and ends & nets and not any(map(is_gnd, ends)) and ends - nets:
                nets |= ends
                grew = True
    return nets


def regulators(parts, refs, vin_nets, K):  # 입력(전원 입력 넷)이 물리고, 다른 전원 넷이나 인덕터로 이어지는 넷(스위칭 레귤레이터)도 물린 IC
    coil = {q["net"] for r, p in parts.items() if re.match(r"^L\d", r) for q in p["pads"] if q["net"]} - vin_nets
    return [r for r in refs if {q["net"] for q in parts[r]["pads"]} & vin_nets and (power_nets(parts[r], K) - vin_nets or {q["net"] for q in parts[r]["pads"]} & coil)]


def decap_refs(parts, refs, K):  # 디커플링: decap_c_max_f 이하 2핀 C, 한 패드는 전원 넷 다른 패드는 GND. [(값, ref, 전원 넷)] 값 오름차순
    pw = re.compile(K["power_net"])
    out = []
    for r in refs:
        p = parts[r]
        v = layout.farad(p["value"]) if r.startswith("C") and p["npads"] == 2 else None
        if v is None or v > K["decap_c_max_f"]:
            continue
        pn = [q["net"] for q in p["pads"] if pw.match(q["net"].rsplit("/", 1)[-1].upper())]
        if len(pn) == 1 and any(is_gnd(q["net"]) for q in p["pads"]):
            out.append((v, r, pn[0]))
    return sorted(out, key=lambda t: (t[0], natkey(t[1])))


def pick_pin(parts, ics, net, load):  # 전원 넷 net 의 IC 핀 중 담당 커패시터가 적은 핀 (같으면 핀이 많은 IC, 앞 번호). load 는 (ref, 번호) → 개수
    cand = [(ic, q["n"]) for ic in ics for q in parts[ic]["pads"] if q["net"] == net]
    if not cand:
        return None
    ic, n = min(cand, key=lambda c: (load.get(c, 0), sum(v for (r, _), v in load.items() if r == c[0]), -parts[c[0]]["npads"], natkey(c[0]), natkey(c[1])))
    load[(ic, n)] = load.get((ic, n), 0) + 1
    return ic, n, net


def sat_anchors(parts, ref, K):  # 일반 부품의 앵커 후보 [(앵커 ref, 핀 번호, 넷)] 우선순위 순: 신호 넷을 공유하는 크리스털(Y) 핀과 IC 핀, 그다음 넷을 가장 많이 공유하는 부품
    # 크리스털 부하 C 가 MCU XIN 핀 자리를 먼저 차지하면 크리스털이 밀려나 손으로 다시 배치함(사례 3, 2026-12-22)
    pw = re.compile(K["power_net"])
    me = parts[ref]
    nets = {q["net"] for q in me["pads"] if q["net"] and not is_gnd(q["net"])}
    sig = sorted((n for n in nets if not pw.match(n.rsplit("/", 1)[-1].upper())), key=lambda n: (sum(1 for p in parts.values() for q in p["pads"] if q["net"] == n), n))
    out = []
    for n in sig:
        for r in sorted((r for r in parts if r != ref and (re.match(r"^[UY]\d", r) or parts[r]["rf"])), key=lambda r: (r[0] != "Y", natkey(r))):
            pad = next((q for q in parts[r]["pads"] if q["net"] == n), None)
            if pad:
                out.append((r, pad["n"], n))
    share = {}
    for r, p in parts.items():
        if r != ref and not p["hole"]:
            s = sorted({q["net"] for q in p["pads"]} & nets)
            if s:
                share[r] = s
    for r in sorted(share, key=lambda r: (-len(share[r]), -parts[r]["npads"], natkey(r))):
        out.append((r, next(q["n"] for q in parts[r]["pads"] if q["net"] == share[r][0]), share[r][0]))
    return out


# 7. 장착 구멍 좌표. 2개는 대각선, 4개는 네 모서리
def hole_pts(B, n, inset):
    # inset: M3 와셔 바깥지름 7mm(반지름 3.5)가 보드 밖으로 나가지 않는 값이며 hole_keep_mm(M3 기준 3.5)와 같음
    c = [(B[0] + inset, B[1] + inset), (B[2] - inset, B[3] - inset), (B[2] - inset, B[1] + inset), (B[0] + inset, B[3] - inset)]
    return c[:n]


def hole_clear(pt, B, inset, boxes, r):
    # 구멍 중심 pt 가 boxes(안테나 금지영역 등)에서 r 이상 떨어지도록 모서리에서 변을 따라 안쪽으로 미는 함수. 못 찾으면 pt 그대로
    sx, sy = (1 if pt[0] < (B[0] + B[2]) / 2 else -1), (1 if pt[1] < (B[1] + B[3]) / 2 else -1)
    for n in range(int(max(B[2] - B[0], B[3] - B[1]) / GRID)):
        for c in ((pt[0], pt[1] + sy * n * GRID), (pt[0] + sx * n * GRID, pt[1])):
            if B[0] + inset - 1e-9 <= c[0] <= B[2] - inset + 1e-9 and B[1] + inset - 1e-9 <= c[1] <= B[3] - inset + 1e-9 and all(dist(b, c[0], c[1]) >= r for b in boxes):
                return c
    return pt


# 8. 가장자리 부품
def entry_dir(p, need=1.0):
    # 커넥터 입구 쪽 방향 번호(SIDES 순서: 위, 왼쪽, 아래, 오른쪽), 판단 못 하면 None
    # 1) USB 는 코트야드, 배럴잭은 몸체(F.Fab)가 패드 범위보다 가장 많이 나온 쪽(두 번째보다 need[mm] 이상 더 나와야 함)
    # 2) 나사 단자대(가로형, 45도): 라이브러리 풋프린트의 아래쪽이 전선 입구 (Phoenix 는 3D 모델, 다른 회사 5곳은 1번 핀 표시 위치로 확인, 2026-12-22)
    #    배리어형 HB9500 은 이름에 방향이 없지만 같은 쪽: 핀에서 막힌 뒷벽까지 5.1mm, 전선 쪽까지 12.7mm (제조사 도면, 2026-12-23)
    # 3) RJ 잭: 고정 구멍(번호 없는 패드)이 신호 핀보다 입구 쪽에 있음 (KiCad 10 Connector_RJ 가로형에서 4) 로 판단되는 18종과 모두 일치)
    # 4) 이름에 Horizontal 이 든 가로형: 몸체(F.Fab) 중심이 신호 핀 중심에서 핀 줄과 수직으로 need[mm] 이상 벗어난 쪽
    #    (핀은 뒤, 몸체는 입구 쪽으로 뻗음. KiCad 10 라이브러리 JST PH·XH 75/75, SH 29/33, Phoenix MSTB 90/90 이 이 규칙, 몸체가 핀 가운데면 None)
    # 5) 카드와 SIM 소켓: 끼운 카드 윤곽(F.Fab)이 패드 범위보다 가장 많이 나온 쪽. 카드 윤곽이 없는 JAE SF72S006 은 도면의 "PCB EDGE" 쪽인 위(0도 기준)
    if not p["pads"]:
        return None
    f = p.get("fab")
    if "SF72S006" in p["fpid"]:
        return round(p["rot"] / 90) % 4
    if "Connector_Card:" in p["fpid"] and f:
        pb = pads_box(p["pads"])
        ext = [pb[1] - f[1], pb[0] - f[0], f[3] - pb[3], f[2] - pb[2]]
        d = max(range(4), key=lambda i: ext[i])
        return d if ext[d] - sorted(ext)[-2] >= need else None
    barrel = "BarrelJack" in p["fpid"] and f
    if "USB" in p["fpid"].upper() or barrel:
        pb, c = pads_box(p["pads"]), f if barrel else p["court"]
        ext = [pb[1] - c[1], pb[0] - c[0], c[3] - pb[3], c[2] - pb[2]]
        d = max(range(4), key=lambda i: ext[i])
        if ext[d] - sorted(ext)[-2] >= need:
            return d
    if re.search(r"TerminalBlock.*(Horizontal|45Degree|HB9500)", p["fpid"]):
        return (2 + round(p["rot"] / 90)) % 4
    sig = [q for q in p["pads"] if re.fullmatch(r"P?\d+", q["n"])]  # 고정용 MP 패드 제외, HR911130 은 신호 핀이 P1~P10
    holes = [q for q in p["pads"] if not q["n"]]
    if re.search(r":RJ\d", p["fpid"]) and not re.search("Vertical|Plug", p["fpid"]) and holes and sig:
        dx, dy = (sum(q[k] for q in holes) / len(holes) - sum(q[k] for q in sig) / len(sig) for k in ("dx", "dy"))
        if max(abs(dx), abs(dy)) >= need:
            return (3 if dx > 0 else 1) if abs(dx) > abs(dy) else (2 if dy > 0 else 0)
    if "Horizontal" not in p["fpid"] or not f or not sig:
        return None
    xs, ys = [q["dx"] for q in sig], [q["dy"] for q in sig]
    if max(xs) - min(xs) >= max(ys) - min(ys):
        v = (f[1] + f[3]) / 2 - (min(ys) + max(ys)) / 2
        d = 2 if v > 0 else 0
    else:
        v = (f[0] + f[2]) / 2 - (min(xs) + max(xs)) / 2
        d = 3 if v > 0 else 1
    return d if abs(v) >= need else None


def edge_rot(p, side):  # 입구 방향을 아는 커넥터는 입구가 변을 향하게, 핀 헤더·소켓은 긴 쪽이 변과 나란하게, 나머지는 현재 회전 유지
    d = entry_dir(p)
    if d is not None:
        return (p["rot"] + 90 * ((SIDES.index(side) - d) % 4)) % 360
    w, h = p["court"][2] - p["court"][0], p["court"][3] - p["court"][1]
    if re.search(r"PinHeader|PinSocket", p["fpid"]) and ((h > w) == (side in ("top", "bottom"))) and abs(h - w) > 1e-6:
        return (p["rot"] + 90) % 360
    return p["rot"]


def along(p, side):  # 변 side 에 붙였을 때 변을 따라 차지하는 길이(edge_rot 회전 반영)
    c = rot_box(p["court"], round((edge_rot(p, side) - p["rot"]) / 90))
    return (c[2] - c[0]) if side in ("top", "bottom") else (c[3] - c[1])


def edge_xy(c, side, pos, B, exact=False):  # 상자 c(원점 기준)를 변에 붙이고 변을 따라 pos 에 중심을 둔 원점 좌표. 법선 방향은 안쪽으로 격자에 맞춤(exact 면 격자 없이 딱 붙임)
    if exact:
        x, y = snap(pos - (c[0] + c[2]) / 2), snap(pos - (c[1] + c[3]) / 2)
        return {"top": (x, round(B[1] - c[1], 4)), "bottom": (x, round(B[3] - c[3], 4)), "left": (round(B[0] - c[0], 4), y), "right": (round(B[2] - c[2], 4), y)}[side]
    if side == "top":
        return snap(pos - (c[0] + c[2]) / 2), snap(B[1] - c[1], "ceil")
    if side == "bottom":
        return snap(pos - (c[0] + c[2]) / 2), snap(B[3] - c[3], "floor")
    if side == "left":
        return snap(B[0] - c[0], "ceil"), snap(pos - (c[1] + c[3]) / 2)
    return snap(B[2] - c[2], "floor"), snap(pos - (c[1] + c[3]) / 2)


def edge_try(p, rot, side, centre, flush, occ, B, holes, K, span):
    # 변을 따라 centre 에서 가까운 순서로 밀어 가며 놓을 수 있는 첫 자리의 자세, 없으면 None. flush 는 변에 붙일 원점 기준 상자(회전 전)
    k = round((rot - p["rot"]) / 90) % 4
    c = rot_box(flush, k)
    for s in range(int(span / GRID) + 1):
        for d in ((0,) if s == 0 else (s * GRID, -s * GRID)):
            x, y = edge_xy(c, side, centre + d, B, bool(p.get("flush")))
            pz = at(p, x, y, rot)
            if legal(pz, occ, B, holes, K, 0):
                return pz
    return None


def spread(sizes, lo, hi):  # 길이 sizes 인 항목들을 [lo, hi] 안에 같은 간격으로 놓은 중심 목록
    gap = max((hi - lo - sum(sizes)) / (len(sizes) + 1), 0)
    out, pos = [], lo
    for s in sizes:
        out.append(pos + gap + s / 2)
        pos += gap + s
    return out


def assign_sides(parts, edge, pin, has_rf, forced, B):
    # 변 배정: --edge 지정 > 전원 입력 커넥터는 아래 > SW* 는 왼쪽 > 나머지는 (RF 모듈이 있으면 위, SW 가 있으면 왼쪽 제외) 변 중 채움 비율이 낮은 쪽
    length = {"top": B[2] - B[0], "bottom": B[2] - B[0], "left": B[3] - B[1], "right": B[3] - B[1]}
    side, used = {}, dict.fromkeys(SIDES, 0.0)
    fill = lambda r, s: along(parts[r], s)
    for r in edge:
        if r in forced:
            side[r] = forced[r]
        elif r in pin:
            side[r] = "bottom"
        elif r.startswith("SW"):
            side[r] = "left"
    for r, s in side.items():
        used[s] += fill(r, s)
    banned = {s for s in ("top",) if has_rf} | {"left" for r in edge if r.startswith("SW")}
    for r in sorted((r for r in edge if r not in side), key=lambda r: -max(along(parts[r], "top"), along(parts[r], "left"))):
        s = min((s for s in ("right", "bottom", "left", "top") if s not in banned), key=lambda s: (used[s] + fill(r, s)) / length[s])
        side[r] = s
        used[s] += fill(r, s)
    return side


# 9. 전체 계획: kce run 용 steps 와 화면용 요약·남은 일을 만드는 함수
def make_plan(parts, B, n_holes, forced, K, edges_only=False, keep=frozenset(), keep_outline=False, npth=False):
    # edges_only 면 가장자리 부품까지만 놓고 돌려줌(크기 찾기용). keep 은 지금 자리에 두고 장애물로만 쓰는 부품(표준 외곽 템플릿 좌표의 헤더·구멍·잭)
    gap = K["place_gap_mm"]
    steps = [] if keep_outline else [["pcb", "outline", "rect", "--at", "%g,%g" % (B[0], B[1]), "--size", "%g,%g" % (B[2] - B[0], B[3] - B[1])]]
    todo, lines, placed, occ, fail = [], [], {}, [], []
    cls = classify(parts, K)
    for r in sorted(keep & set(parts)):
        placed[r] = at(parts[r], parts[r]["x"], parts[r]["y"], parts[r]["rot"])
        occ.extend(grow(o, gap) for o in placed[r]["obst"])
    for c in cls:
        cls[c] = [r for r in cls[c] if r not in keep or c == "hole"]
    if keep:
        lines.append("0) 그대로 둔 부품 %d개: %s%s" % (len(keep & set(parts)), ", ".join(sorted(keep & set(parts), key=natkey)), ", 외곽 그대로" if keep_outline else ""))
    num = lambda v: "%g" % round(v, 3)

    def put(pz):
        placed[pz["ref"]] = pz
        occ.extend(grow(o, gap) for o in pz["obst"])
        steps.append(["pcb", "move", pz["ref"], "--at", "%s,%s" % (num(pz["x"]), num(pz["y"])), "--rotation", num(pz["rot"])])

    # 1) 장착 구멍 좌표(이미 있는 H* 는 옮기고 모자라면 새로 만듦). RF 모듈의 안테나 금지영역은 2) 뒤에 피함
    old = [r for r in cls["hole"] if r not in keep]
    if any(r in keep for r in cls["hole"]):  # 구멍을 그대로 두면 그 자리가 구멍, 새로 만들거나 옮기지 않음
        n_holes, old = 0, []
    if n_holes < len(old) in (2, 4):  # 회로도에서 온 H* 를 --holes 0 으로 두면 아무 데나 남음, 있는 개수만큼 모서리로
        lines.append("1-1) --holes %d 보다 기존 장착 구멍(%s)이 많아 %d개 모두 모서리로 옮김" % (n_holes, ", ".join(old), len(old)))
        n_holes = len(old)
    pts = hole_pts(B, n_holes, K["hole_keep_mm"])
    holes = pts + [(parts[r]["x"], parts[r]["y"]) for r in old[len(pts):]] + [(parts[r]["x"], parts[r]["y"]) for r in cls["hole"] if r in keep]
    if old[len(pts):]:
        todo.append("기존 장착 구멍 %s 는 옮기지 않음(--holes %d 보다 많음), 필요 없으면 삭제" % (", ".join(old[len(pts):]), n_holes))

    # 2) RF 모듈: 위 변 가운데, 안테나 쪽이 변을 향함
    rf_side = None
    for r in cls["rf"]:
        p, s = parts[r], forced.get(r, "top")
        k = 0
        if p["ant"] is None:
            todo.append("%s: 안테나 쪽을 풋프린트(코트야드·패드 범위)로 판단하지 못함, 회전을 직접 확인" % r)
        else:
            k = (SIDES.index(s) - p["ant"]) % 4
        if p["body"] is None:
            todo.append("%s: 몸체(Fab 선)를 읽지 못해 패드 범위를 변에 붙임, 안테나 쪽 돌출 확인" % r)
        rot = (p["rot"] + 90 * k) % 360
        centre = (B[0] + B[2]) / 2 if s in ("top", "bottom") else (B[1] + B[3]) / 2
        pz = edge_try(p, rot, s, centre, p["body"] or pads_box(p["pads"]), occ, B, holes, K, max(B[2] - B[0], B[3] - B[1]))
        if pz:
            put(pz)
            rf_side = s
            lines.append("2) RF 모듈 %s: %s 변 가운데, 회전 %g, 안테나 쪽 %s" % (r, SIDE_KO[s], pz["rot"], "확인 못 함" if p["ant"] is None else SIDE_KO[SIDES[pz["ant"]]]))
        else:
            fail.append(r)
            todo.append("%s: RF 모듈을 %s 변에 놓을 자리가 없음" % (r, SIDE_KO[s]))
    has_rf = rf_side == "top"
    walls = [o for pz in placed.values() for o in pz["obst"]]  # 구멍은 안테나 금지영역(과 RF 몸체)에서 떨어뜨림
    pts = [hole_clear(pt, B, K["hole_keep_mm"], walls, K["hole_keep_mm"]) for pt in pts]  # 구멍 코트야드(M3 반지름 약 3.45)가 금지영역에 닿지 않게 와셔 반지름만큼
    holes = pts + holes[len(pts):]
    free = ("H%d" % n for n in range(1, 1000) if "H%d" % n not in parts)
    gnds = sorted({q["net"] for p in parts.values() for q in p["pads"] if is_gnd(q["net"])}, key=lambda n: (n.lstrip("/").upper() != "GND", n))
    if len(pts) > len(old) and not npth:
        todo.append("장착 구멍 %d개가 회로도에 없음, %s" % (len(pts) - len(old), "보드 전용 도금 홀로 만들어 %s 에 붙임. 금속 케이스에 달면 케이스가 %s 가 됨" % (gnds[0], gnds[0]) if gnds else "보드에 GND 넷이 없어 비도금으로 만듦"))
        if len(gnds) > 1:
            todo.append("GND 넷이 여럿(%s): 절연된 구역에 놓인 구멍은 비도금이어야 함(--npth 로 다시 실행하거나 그 구멍만 바꿈)" % ", ".join(gnds))
    for i, (hx, hy) in enumerate(pts):
        xy = "%s,%s" % (num(hx), num(hy))
        if i < len(old):
            steps.append(["pcb", "move", old[i], "--at", xy])
        elif gnds and not npth:  # 라이브러리의 Pad_Via 풋프린트를 바로 놓으면 kce set-pad-net 이 같은 번호 패드 9개 중 하나에만 넷을 붙이므로 한 패드짜리를 씀 (kce 0.2.0). 패드 지름은 라이브러리와 같은 구멍의 2배
            steps.append(["pcb", "hole", "--at", xy, "--drill", num(K["hole_drill_mm"]), "--pad", num(2 * K["hole_drill_mm"]), "--net", gnds[0], "--ref", next(free)])
        elif K["hole_drill_mm"] == 3.2:  # M3 는 라이브러리 풋프린트(라이브러리 링크 유지). kce pcb hole 은 링크 없는 보드 전용 풋프린트를 만듦
            steps.append(["pcb", "add-footprint", "MountingHole:MountingHole_3.2mm_M3", "--ref", next(free), "--at", xy])
        else:
            steps.append(["pcb", "hole", "--at", xy, "--drill", num(K["hole_drill_mm"])])

    lines.append("1) 외곽 %gx%g (%g,%g 시작), 장착 구멍 %d개%s" % (B[2] - B[0], B[3] - B[1], B[0], B[1], n_holes, (": " + " ".join("(%g,%g)" % p for p in pts)) if pts else ""))

    # 3) 가장자리 부품
    pin = power_inputs(parts, cls["edge"], K)
    if not pin and cls["edge"]:
        todo.append("전원 입력 커넥터(VBUS 넷, USB, 전원과 GND 만 물린 커넥터)를 찾지 못함, 레귤레이터를 board 중앙 기준으로 놓음")
    side = assign_sides(parts, cls["edge"], pin, has_rf, forced, B)
    desc = []
    for s in SIDES:
        refs = [r for r in cls["edge"] if side[r] == s]
        rots = {r: edge_rot(parts[r], s) for r in refs}
        lo, hi = (B[0], B[2]) if s in ("top", "bottom") else (B[1], B[3])
        for r, c in zip(refs, spread([along(parts[r], s) for r in refs], lo, hi)):
            court = grow(parts[r]["court"], K["edge_inset_mm"]) if layout.inset_part(r, parts[r]["fpid"]) else parts[r].get("flush") or parts[r]["court"]
            pz = edge_try(parts[r], rots[r], s, c, court, occ, B, holes, K, hi - lo)
            if pz:
                put(pz)
                desc.append("%s=%s" % (r, SIDE_KO[s]))
            else:
                fail.append(r)
                todo.append("%s: %s 변에 놓을 자리가 없음(변이 짧거나 다른 부품과 겹침), --edge 로 다른 변 지정" % (r, SIDE_KO[s]))
    if cls["edge"]:
        lines.append("3) 가장자리 부품 %d개: %s" % (len(cls["edge"]), ", ".join(desc)))
        unsure = [r for r in cls["edge"] if r in placed and not re.search(r"PinHeader|PinSocket|Vertical|SolderWire", parts[r]["fpid"]) and entry_dir(parts[r]) is None
                  and not (r.startswith("SW") and not re.search(r"side|hori|right", parts[r]["fpid"], re.I))]  # 위에서 누르는 스위치·세로형 커넥터는 입구 방향 없음
        if unsure:
            todo.append("커넥터 입구 방향은 확인 못 함(회전은 풋프린트 기본값, 배선 전에 render.py --3d 로 확인): %s" % ", ".join(unsure))
    if edges_only:
        return dict(fail=fail)

    # 4) IC: 가장 핀이 많은 IC 는 남은 공간 가운데, 레귤레이터(충전 IC 포함)는 넷을 공유하는 놓인 부품들 사이, 나머지는 공유 넷이 많은 IC 쪽
    def place_near(r, anchor, link=None):
        for m in (K["inner_margin_mm"], 0.5):
            b = find_spot(parts[r], anchor, link, occ, B, holes, K, m)
            if b:
                put(at(parts[r], b[1], b[2], b[3]))
                return True
        return False

    def centroid():  # 남은 빈 공간의 중심: 1mm 칸 중 놓을 수 있는 칸의 평균
        cells = [(x + 0.5, y + 0.5) for x in range(int(B[0]), int(B[2])) for y in range(int(B[1]), int(B[3]))
                 if inside((x, y, x + 1, y + 1), grow(B, -K["inner_margin_mm"])) and not any(hit((x, y, x + 1, y + 1), g) for g in occ)
                 and all(math.hypot(x + 0.5 - hx, y + 0.5 - hy) >= K["hole_keep_mm"] for hx, hy in holes)]
        return (sum(c[0] for c in cells) / len(cells), sum(c[1] for c in cells) / len(cells)) if cells else mid(B)

    def link_anchor(r):  # GND 아닌 넷을 공유하는 놓인 부품마다 공유 패드 중심을 구해 평균(충전 IC 는 USB 와 배터리 커넥터 사이). 없으면 None
        nets = {q["net"] for q in parts[r]["pads"] if q["net"] and not is_gnd(q["net"])}
        pts = []
        for pz in placed.values():
            sh = [(q[2], q[3]) for q in pz["pads"] if q[0] in nets]
            if sh:
                pts.append((sum(a for a, _ in sh) / len(sh), sum(b for _, b in sh) / len(sh)))
        return (sum(a for a, _ in pts) / len(pts), sum(b for _, b in pts) / len(pts)) if pts else None

    ics = [r for r in cls["ic"] if r not in placed]
    vin = input_nets(parts, pin, K)  # 신호 넷(D+, CC)은 빼야 MCU 가 레귤레이터로 안 잡힘
    regs = regulators(parts, ics, vin, K)
    big = sorted(ics, key=lambda r: (-parts[r]["npads"], natkey(r)))
    if big and not cls["rf"]:
        main = big[0]
        if not place_near(main, centroid()):
            fail.append(main)
    order = [r for r in regs if r not in placed] + [r for r in big if r not in placed and r not in regs]
    for r in order:
        if r in regs:
            anchor = link_anchor(r) or (mid(placed[pin[0]]["court"]) if pin and pin[0] in placed else mid(B))
        else:
            nets = {q["net"] for q in parts[r]["pads"] if q["net"] and not is_gnd(q["net"])}
            bestr = max((u for u in placed if u in cls["ic"] + cls["rf"] + cls["edge"]), key=lambda u: (len(nets & {q[0] for q in placed[u]["pads"]}), u not in cls["edge"]), default=None)  # ESD 칩처럼 커넥터와 넷을 더 많이 나누면 커넥터 옆
            sh = [(q[2], q[3]) for q in placed[bestr]["pads"] if q[0] in nets] if bestr else []
            anchor = (sum(a for a, _ in sh) / len(sh), sum(b for _, b in sh) / len(sh)) if sh else mid(B)
        if not place_near(r, anchor):
            fail.append(r)
    mains = cls["rf"] + ([big[0]] if big and not cls["rf"] else [])
    if cls["rf"] or cls["ic"]:
        lines.append("4) IC %d개: 레귤레이터 %s, 가장 핀이 많은 IC %s" % (len(cls["rf"]) + len(cls["ic"]), ", ".join(regs) or "없음", ", ".join(mains) or "없음"))

    # 5) 수동 부품: 디커플링은 같은 전원 넷의 IC 핀에 값이 작은 것부터, 나머지는 신호 넷을 공유하는 IC 핀 또는 넷을 가장 많이 공유하는 부품에
    all_ics = [r for r in cls["rf"] + cls["ic"] if r in placed]
    dec = decap_refs(parts, cls["sat"], K)
    load, anchors = {}, {}
    for v, r, net in dec:
        a = pick_pin(parts, all_ics, net, load)
        if a:
            anchors[r] = [a]
    others = [r for r in cls["sat"] if r not in anchors]
    for r in others:
        anchors[r] = sat_anchors(parts, r, K)
    # 크리스털은 디커플링보다 먼저 MCU 핀 옆에: 크리스털~MCU 핀 8~24mm → 2~5mm, 못 만든 연결 19/12/4 → 18/9/1 (사례 3, 4 보드 5개, 2026-12-22 측정)
    pending = [r for r in others if r[0] == "Y"] +[r for _, r, _ in dec if r in anchors] + [r for r in others if r[0] != "Y"]
    dec_n = len([1 for _, r, _ in dec if r in anchors])
    progress = True
    while pending and progress:
        progress = False
        for r in list(pending):
            a = next(((u, n, net) for u, n, net in anchors[r] if u in placed and pad_xy(placed[u], n)), None)
            if a is None:
                if any(u in pending for u, _, _ in anchors[r]):
                    continue
                pending.remove(r)
                continue
            pending.remove(r)
            progress = True
            if not place_near(r, pad_xy(placed[a[0]], a[1]), a[2]):
                fail.append(r)
    rest = [r for r in cls["sat"] if r not in placed]
    lines.append("5) 수동 부품 %d개: 디커플링 %d개, 앵커 없어 남김 %d개" % (len(cls["sat"]), dec_n, len([r for r in rest if r not in fail])))
    if fail:
        todo.append("자리를 못 찾은 부품(보드가 좁거나 앵커 주변이 꽉 참, 보드를 키우거나 손으로 배치): %s" % ", ".join(sorted(set(fail), key=natkey)))
    return dict(steps=steps, lines=sorted(lines), todo=todo, rest=[r for r in rest if r not in fail], fail=sorted(set(fail), key=natkey), placed=placed)


# 9-1. 가장자리 부품을 못 놓았을 때 보드를 1mm 씩 키워 모두 들어가는 가장 작은 (W, H)를 찾는 함수, 30mm 까지 안 되면 None
#      사례 3 에서 헤더가 안 들어가자 에이전트가 보드를 오히려 줄여 손으로 배치하고 배선 시간 초과(2026-12-21)
def fit_size(parts, B, n_holes, forced, K, keep=frozenset()):
    edge = set(classify(parts, K)["edge"])
    W, H = B[2] - B[0], B[3] - B[1]
    for g in range(1, 31):
        for w, h in sorted(((W, H + g), (W + g, H), (W + g, H + g)), key=lambda c: c[0] * c[1]):
            if not edge & set(make_plan(parts, (B[0], B[1], B[0] + w, B[1] + h), n_holes, forced, K, edges_only=True, keep=keep)["fail"]):
                return w, h
    return None


# 10. 자체 점검 (kce·KiCad 없이)
def selftest():
    K = {**EXTRA, **layout.load_cfg(os.getcwd())}

    def mk(ref, fpid, x, y, cw, ch, pads, rot=0, val=""):  # 점검용 풋프린트 JSON: pads 는 (번호, 넷, dx, dy, w, h)
        return dict(reference=ref, fpid=fpid, value=val, x=x, y=y, rotation=rot, courtyard=dict(min=[x - cw / 2, y - ch / 2], max=[x + cw / 2, y + ch / 2]),
                    pads=[dict(number=n, net=net, x=x + dx, y=y + dy, size=[w, h], layers=["F.Cu"]) for n, net, dx, dy, w, h in pads])
    # 1) 격자와 회전: 오른쪽 점을 반시계 90° 돌리면 위, 상자 회전, 격자 올림·내림
    assert rot_off(1, 0, 1) == (0, -1) and rot_off(0, -1, 1) == (-1, 0) and rot_off(2, 3, 2) == (-2, -3) and rot_off(1, 0, 3) == (0, 1)
    assert rot_box((-2, -1, 3, 4), 1) == (-1, -3, 4, 2) and rot_box((-2, -1, 3, 4), 4) == (-2, -1, 3, 4)
    assert snap(1.1) == 1.0 and snap(1.13) == 1.25 and snap(1.01, "ceil") == 1.25 and snap(1.24, "floor") == 1.0 and snap(1.25, "ceil") == 1.25
    # 2) 부품 자세: 90° 돌리면 패드가 같이 돌고 크기가 바뀜, 원점은 그대로
    c = make_part(mk("C1", "Capacitor_SMD:C_0603", 10, 10, 3, 1.5, [("1", "+3V3", -0.75, 0, 0.8, 0.9), ("2", "GND", 0.75, 0, 0.8, 0.9)], val="100nF"), K)
    z = at(c, 20, 30, 90)
    assert z["pads"][0][2:4] == (20, 30.75) and z["pads"][1][2:4] == (20, 29.25) and z["pads"][0][4:] == (0.9, 0.8) and z["court"] == (19.25, 28.5, 20.75, 31.5), z
    # 3) 안테나 쪽: 코트야드가 패드 범위보다 위로 22mm 나옴 → 위(0), 같은 모듈을 90° 돌려 본 모양은 왼쪽(1)
    j = mk("U1", "RF_Module:ESP32", 0, 0, 48, 41, [("1", "GND", -8, 5, 1.5, 0.9), ("2", "+3V3", 8, 5, 1.5, 0.9), ("3", "X", 0, 12, 1.5, 0.9)])
    j["courtyard"] = dict(min=[-24, -27.75], max=[24, 13.45])
    rf = make_part(j, K, fab=(-9, -12.75, 9, 12.75))
    assert rf["ant"] == 0 and antenna_dir((-1, -1, 1, 1), (-1, -1, 1, 1), 3) is None
    zr = at(rf, 50, 50, 90)  # 90° 돌리면 안테나는 왼쪽(번호 1), 금지영역은 패드 범위 왼쪽
    assert zr["ant"] == 1 and abs(zr["obst"][1][2] - 54.55) < 1e-9 and zr["obst"][1][0] == zr["court"][0], zr
    assert (SIDES.index("top") - rf["ant"]) % 4 == 0 and (SIDES.index("top") - 1) % 4 == 3  # 왼쪽 안테나를 위로 보내려면 270°
    # 4) F.Fab 선 읽기: 괄호 짝 맞추기, 다른 층 선 무시, 회전 반영
    txt = '(footprint "X" (property "Reference" "U9" (at 0 0)) (fp_line (start -1 -2) (end 3 -2) (stroke (width 0.1)) (layer "F.Fab")) (fp_line (start -9 -9) (end 9 9) (layer "F.CrtYd")) (fp_rect (start -1 2) (end 3 4) (layer "F.Fab")))(footprint "Y" (property "Reference" "U8"))'
    assert fab_box(txt, "U9", 0) == (-1, -2, 3, 4) and fab_box(txt, "U9", 90) == (-2, -3, 4, 1) and fab_box(txt, "U8", 0) is None and fab_box(txt, "U7", 0) is None
    # 5) 장착 구멍과 변 간격 나누기
    B = (100, 100, 155, 145)
    assert hole_pts(B, 4, 3.5) == [(103.5, 103.5), (151.5, 141.5), (151.5, 103.5), (103.5, 141.5)] and hole_pts(B, 2, 3.5) == [(103.5, 103.5), (151.5, 141.5)] and hole_pts(B, 0, 3.5) == []
    assert hole_clear((103.5, 103.5), B, 3.5, [(103, 85, 152, 107.5)], 2.1) == (103.5, 109.75) and hole_clear((103.5, 103.5), B, 3.5, [], 2.1) == (103.5, 103.5)
    assert [round(v, 3) for v in spread([10, 10], 0, 40)] == [11.667, 28.333] and spread([30, 30], 0, 40) == [15, 45]
    # 6) 분류·디커플링 짝·핀 고르기·앵커
    fps = [mk("U1", "RF_Module:X", 0, 0, 10, 10, [("1", "+3V3", -4, 0, 1, 1), ("2", "GND", 4, 0, 1, 1)]),
           mk("U2", "Package_TO_SOT_SMD:SOT-23-5", 0, 0, 4, 3, [("1", "+5V", -1, 0, 1, 1), ("2", "+3V3", 1, 0, 1, 1)]),
           mk("U3", "Package_QFP:Q", 0, 0, 6, 6, [(str(i), "/S%d" % i, i, 0, 1, 1) for i in range(1, 9)]),
           mk("J1", "Connector_USB:USB_C", 0, 0, 9, 8, [("A4", "+5V", 0, 0, 1, 1), ("A1", "GND", 1, 0, 1, 1)]),
           mk("J3", "Connector_PinHeader_2.54mm:PinHeader_1x04", 0, 0, 3.6, 11, [("1", "+3V3", 0, 0, 1, 1)]),
           mk("SW1", "Button:SW", 0, 0, 6, 4, [("1", "/BTN", 0, 0, 1, 1)]),
           mk("H1", "MountingHole:MountingHole_3.2mm_M3", 0, 0, 7, 7, [("1", "", 0, 0, 3, 3)]),
           mk("C1", "Capacitor_SMD:C_0603", 0, 0, 3, 1.5, [("1", "+3V3", -0.75, 0, 0.8, 0.9), ("2", "GND", 0.75, 0, 0.8, 0.9)], val="100nF"),
           mk("C2", "Capacitor_SMD:C_0603", 0, 0, 3, 1.5, [("1", "+3V3", -0.75, 0, 0.8, 0.9), ("2", "GND", 0.75, 0, 0.8, 0.9)], val="10nF"),
           mk("C3", "Capacitor_SMD:C_0805", 0, 0, 3, 1.5, [("1", "+3V3", -0.75, 0, 0.8, 0.9), ("2", "GND", 0.75, 0, 0.8, 0.9)], val="10uF"),
           mk("R1", "Resistor_SMD:R_0603", 0, 0, 3, 1.5, [("1", "/S3", -0.75, 0, 0.8, 0.9), ("2", "/RX", 0.75, 0, 0.8, 0.9)], val="10k"),
           mk("R2", "Resistor_SMD:R_0603", 0, 0, 3, 1.5, [("1", "/RX", -0.75, 0, 0.8, 0.9), ("2", "GND", 0.75, 0, 0.8, 0.9)], val="1k")]
    # 끝선: 0도에서 아래쪽 y=3.67 에 선, 코트야드는 y=5 까지
    lt = '(footprint "U" (property "Reference" "J7") (fp_text user "PCB Edge" (at 0 3) (layer "Dwgs.User")) (fp_line (start -5 3.67) (end 5 3.67) (stroke (width 0.1)) (layer "Dwgs.User")))'
    assert edge_line(lt, "J7", 0) == (-5, 3.67, 5, 3.67) and edge_line(lt, "J7", 90)[0] == edge_line(lt, "J7", 90)[2] and edge_line(lt.replace("PCB Edge", "note"), "J7", 0) is None
    ds = '(footprint "Connector_Dsub:DSUB-9_EdgePinOffset7.70mm_Housed"\n(property "Reference" "J4" (at 0 0))\n(pad "1" thru_hole rect (at 0 0) (size 1.6 1.6))\n(pad "6" thru_hole circle (at -1.385 2.84 90) (size 1.6 1.6))\n(pad "SH" thru_hole circle (at 5 9) (size 4 4)))'
    assert edge_line(ds, "J4", 0) == (-1.385, 10.54, 0, 10.54), edge_line(ds, "J4", 0)
    uj = make_part(mk("J7", "Connector_USB:USB_C", 0, 0, 10, 10, [("A4", "+5V", 0, -4, 1, 1)]), K, lip=(-5, 3.67, 5, 3.67))
    assert uj["flush"] == (-5, -5, 5, 3.67)
    for sd, want in (("bottom", (120, 145 - 3.67)), ("right", (145 - 3.67, 120))):
        z = edge_try(uj, edge_rot(uj, sd), sd, 120, uj["flush"], [], (100, 100, 145, 145), [], K, 45)
        assert z and math.dist((z["x"], z["y"]), want) < 0.01, (sd, z and (z["x"], z["y"]))
    parts = {f["reference"]: make_part(f, K) for f in fps}
    cl = classify(parts, K)
    assert cl == {"hole": ["H1"], "rf": ["U1"], "edge": ["J1", "J3", "SW1"], "ic": ["U2", "U3"], "sat": ["C1", "C2", "C3", "R1", "R2"]}, cl
    assert power_inputs(parts, cl["edge"], K) == ["J1"] and regulators(parts, cl["ic"], {"+5V"}, K) == ["U2"]
    hv = {"J1": parts["J1"], "J3": make_part(mk("J3", "Connector_PinHeader_2.54mm:PinHeader_1x04", 0, 0, 3.6, 11, [("1", "VBUS", 0, 0, 1, 1)]), K),
          "J5": make_part(mk("J5", "Connector_USB:USB_C", 0, 0, 9, 8, [("A4", "VBUS", 0, 0, 1, 1)]), K)}
    assert power_inputs(hv, ["J1", "J3", "J5"], K) == ["J5"]  # VBUS 핀을 내놓은 헤더는 전원 입력이 아님
    # 6-1) USB 없는 보드: 24V 단자대(J1) → 퓨즈 → 역접속 다이오드 → 벅(U1, 출력은 인덕터 L1 너머). 신호가 섞인 커넥터(J2)는 전원 입력이 아님
    two = lambda ref, a, b: mk(ref, "X:X", 0, 0, 3, 2, [("1", a, -1, 0, 1, 1), ("2", b, 1, 0, 1, 1)])
    dc = {f["reference"]: make_part(f, K) for f in (
        two("J1", "/VIN_RAW", "GND"), two("J3", "+3V3", "GND"), mk("J2", "X:X", 0, 0, 5, 2, [("1", "+3V3", 0, 0, 1, 1), ("2", "GND", 1, 0, 1, 1), ("3", "/SDA", 2, 0, 1, 1)]),
        two("F1", "/VIN_RAW", "Net-(D2-A)"), two("D2", "Net-(D2-A)", "+24V"), two("D1", "+24V", "GND"), two("L1", "Net-(U1-SW)", "+3V3"),
        mk("U1", "X:X", 0, 0, 3, 3, [("1", "+24V", 0, 0, 1, 1), ("2", "Net-(U1-SW)", 1, 0, 1, 1), ("3", "GND", 2, 0, 1, 1)]),
        mk("U2", "X:X", 0, 0, 3, 3, [("1", "+3V3", 0, 0, 1, 1), ("2", "/SDA", 1, 0, 1, 1)]))}
    assert power_inputs(dc, ["J1", "J2", "J3"], K) == ["J1"] and input_nets(dc, ["J1"], K) == {"/VIN_RAW", "Net-(D2-A)", "+24V"}
    dc["J4"] = make_part(mk("J4", "Connector_BarrelJack:BarrelJack_Horizontal", 0, 0, 9, 9, [("1", "Net-(D9-A)", 0, 0, 1, 1), ("2", "GND", 3, 0, 1, 1)]), K)
    assert power_inputs(dc, ["J2", "J4"], K) == ["J4"]
    assert regulators(dc, ["U1", "U2"], input_nets(dc, ["J1"], K), K) == ["U1"]
    assert [(round(v * 1e9), r) for v, r, _ in decap_refs(parts, cl["sat"], K)] == [(10, "C2"), (100, "C1")]  # 10uF 는 디커플링이 아님, 값 오름차순
    load = {}
    assert pick_pin(parts, ["U1", "U2"], "+3V3", load) == ("U1", "1", "+3V3") and pick_pin(parts, ["U1", "U2"], "+3V3", load) == ("U2", "2", "+3V3")
    assert sat_anchors(parts, "R1", K)[0] == ("U3", "3", "/S3") and sat_anchors(parts, "R2", K)[0] == ("R1", "2", "/RX")
    xt = {**parts, "Y1": make_part(mk("Y1", "Crystal:Crystal_SMD_3225", 0, 0, 4, 3, [("1", "/S5", -1, 0, 1, 1), ("2", "GND", 1, 0, 1, 1)]), K),
          "C9": make_part(mk("C9", "Capacitor_SMD:C_0603", 0, 0, 3, 1.5, [("1", "/S5", -0.75, 0, 0.8, 0.9), ("2", "GND", 0.75, 0, 0.8, 0.9)], val="22pF"), K)}
    assert sat_anchors(xt, "Y1", K)[0] == ("U3", "5", "/S5") and sat_anchors(xt, "C9", K)[0] == ("Y1", "1", "/S5")  # 부하 C 는 MCU 핀 대신 크리스털 핀에
    # 7) 변 배정: 전원 입력은 아래, SW 는 왼쪽, RF 모듈이 위면 나머지는 위·왼쪽을 피함
    sd = assign_sides(parts, cl["edge"], ["J1"], True, {}, B)
    assert sd["J1"] == "bottom" and sd["SW1"] == "left" and sd["J3"] == "right" and assign_sides(parts, cl["edge"], ["J1"], True, {"J3": "top"}, B)["J3"] == "top"
    assert edge_rot(parts["J3"], "top") == 90 and edge_rot(parts["J3"], "left") == 0 and edge_rot(parts["J1"], "top") == 0
    # 7-1) USB 입구: 코트야드가 패드보다 아래로 2.25mm 더 나온 USB-C(실측 GCT USB4105 모양)는 아래 변이면 그대로, 오른쪽 변이면 입구가 오른쪽을 향하게
    u = make_part(mk("J9", "Connector_USB:USB_C_Receptacle_GCT_USB4105", 0, 0, 9.0, 7.0, [("A1", "GND", -3.5, -2.0, 0.6, 1.1), ("B1", "GND", 3.5, -2.0, 0.6, 1.1)]), K)
    u["court"] = (-4.05, -3.05, 4.05, 1.25 + 2.25)
    assert entry_dir(u) == 2 and edge_rot(u, "bottom") == 0 and (entry_dir(u) + round(edge_rot(u, "right") / 90)) % 4 == SIDES.index("right")
    assert entry_dir(make_part(mk("J8", "Connector_JST:JST_PH", 0, 0, 6, 6, [("1", "X", 0, 0, 1, 1)]), K)) is None
    # 7-2) 가로형 JST: 핀 줄(x 방향) 아래로 몸체가 뻗으면 입구는 아래, MP 패드는 무시, Fab 없거나 몸체가 핀 가운데면 None
    ph = [("1", "X", -1, 0, 1, 1.5), ("2", "Y", 1, 0, 1, 1.5), ("MP", "", -3, 5, 1.5, 3), ("MP", "", 3, 5, 1.5, 3)]
    j = mk("J7", "Connector_JST:JST_PH_S2B-PH-SM4-TB_1x02-1MP_P2.00mm_Horizontal", 0, 0, 8, 10, ph)
    assert entry_dir(make_part(j, K, fab=(-3, 0.5, 3, 6))) == 2 and make_part(j, K, fab=(-3, 0.5, 3, 6))["body"] is None
    assert entry_dir(make_part(j, K)) is None and entry_dir(make_part(j, K, fab=(-3, -3, 3, 3))) is None
    assert edge_rot(make_part(j, K, fab=(-3, 0.5, 3, 6)), "left") == 270
    # 7-3) 단자대는 아래쪽(회전 반영), RJ45 는 고정 구멍 쪽, 배럴잭은 몸체가 패드보다 많이 나온 쪽
    tb = [mk("J6", "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", 0, 0, 11, 11, [("1", "A", 0, 0, 2, 2), ("2", "B", 5, 0, 2, 2)], rot=r) for r in (0, 90)]
    assert [entry_dir(make_part(t, K)) for t in tb] == [2, 3] and edge_rot(make_part(tb[0], K), "top") == 180 and edge_rot(make_part(tb[1], K), "top") == 180
    rj = [(str(i), "X", i, 0, 1, 1) for i in range(1, 9)] + [("", "", 0, 3.5, 3, 3), ("", "", 9, 3.5, 3, 3), ("SH", "", -3, 2, 2, 2)]
    assert edge_rot(make_part(mk("J5", "Connector_RJ:RJ45_Hanrun_HR911105A_Horizontal", 0, 0, 16, 20, rj), K), "left") == 270
    # 신호 핀이 P1~P10 이고 숫자 핀은 LED 뿐인 잭(HR911130C 실측 좌표): 입구는 LED 핀 쪽
    hr = [("P%d" % (i + 1), "X", 5.72 - 1.27 * i, 4.38 if i % 2 else 6.92, 1, 1) for i in range(10)] + [(str(n), "L", x, -6.92, 1, 1) for n, x in ((11, 6.6), (12, 4.06), (13, -4.06), (14, -6.6))]
    hr += [("", "", -5.7, -1.97, 3.25, 3.25), ("", "", 5.7, -1.97, 3.25, 3.25)]
    assert entry_dir(make_part(mk("J5", "lib:RJ45-TH_HR911130C", 0, 0, 16, 21, hr), K)) == 0
    # 카드 소켓: 끼운 카드 윤곽이 나온 쪽(Molex 104031 은 접점 쪽인 위), 어느 쪽으로도 안 나오면 None, SF72S006 은 0도에서 위, 90도에서 왼쪽
    sd = mk("J6", "Connector_Card:microSD_HC_Molex_104031-0811", 0, 0, 12, 16, [("1", "X", 0, -5.4, 11, 1), ("S", "GND", 0, 5.4, 11, 1)])
    assert entry_dir(make_part(sd, K, fab=(-5.7, -9.7, 5.7, 5.6))) == 0 and entry_dir(make_part(sd, K, fab=(-5.7, -5.9, 5.7, 5.9))) is None
    assert [entry_dir(make_part(mk("J3", "Connector_JAE:JAE_SIM_Card_SF72S006", 0, 0, 12, 16, [("C1", "X", 0, 0, 1, 1)], rot=r), K)) for r in (0, 90)] == [0, 1]
    bj = make_part(mk("J4", "Connector_BarrelJack:BarrelJack_Horizontal", 0, 0, 16, 12, [("1", "V", 0, 0, 3, 3), ("2", "GND", -6, 0, 3, 3), ("3", "GND", -3, 5, 3, 3)]), K, fab=(-14, -4.5, 1, 4.5))
    assert entry_dir(bj) == 1
    assert edge_xy((-4, -2, 4, 2), "bottom", 120, B) == (120, 143.0) and edge_xy((-4, -2, 4, 2), "left", 120, B) == (104.0, 120)
    # 8) 자리 찾기: 장애물 옆 가장 가까운 합법 자리, 구멍·보드 변 피함
    anchor = (120, 120)
    occ = [grow((118, 118, 122, 122), 0.25)]
    b = find_spot(parts["C1"], anchor, "+3V3", occ, B, [], K, 3.0)
    pz = at(parts["C1"], b[1], b[2], b[3])
    assert legal(pz, occ, B, [], K, 3.0) and min(math.hypot(q[2] - 120, q[3] - 120) for q in pz["pads"] if q[0] == "+3V3") < 4.5, b
    assert find_spot(parts["C1"], (100.5, 100.5), "+3V3", [], B, [], K, 3.0)[1] >= 104.5 - 1.5  # 보드 변에서 3mm 안쪽
    assert not legal(at(parts["C1"], 104, 104, 0), [], B, [(104, 104)], K, 0)
    # 9) 전체 계획: 모든 부품이 겹치지 않고 놓이고 장착 구멍·외곽 검사 통과
    plan = make_plan(parts, B, 4, {}, K)
    pl = plan["placed"]
    assert not plan["fail"] and not plan["rest"] and set(pl) == {"U1", "U2", "U3", "J1", "J3", "SW1", "C1", "C2", "C3", "R1", "R2"}, plan["todo"]
    assert plan["steps"][0][:3] == ["pcb", "outline", "rect"] and sum(1 for s in plan["steps"] if s[1] == "move" and s[2] == "H1") == 1 and [s[-3:] for s in plan["steps"] if s[1] == "hole"] == [["GND", "--ref", "H%d" % n] for n in (2, 3, 4)]
    assert [s[4] for s in make_plan(parts, B, 4, {}, K, npth=True)["steps"] if s[1] == "add-footprint"] == ["H2", "H3", "H4"]  # 비도금은 라이브러리 풋프린트
    assert any("절연된 구역" in t for t in make_plan({**parts, "U9": dict(parts["U2"], ref="U9", pads=[dict(parts["U2"]["pads"][0], net="GND_ISO")])}, B, 4, {}, K)["todo"])
    refs = sorted(pl)
    for i, a in enumerate(refs):
        for r in refs[i + 1:]:
            assert not any(hit(o1, o2) for o1 in pl[a]["obst"] for o2 in pl[r]["obst"]), (a, r)
    for r, z in pl.items():
        assert inside(z["solid"], B) and all(dist(z["solid"], hx, hy) >= K["hole_keep_mm"] for hx, hy in hole_pts(B, 4, 3.5)), r
    assert pl["J1"]["court"][3] <= 145 and 145 - pl["J1"]["court"][3] < K["edge_gap_mm"] and pl["U1"]["solid"][1] >= 100 and pl["U1"]["rot"] == 0
    assert K["edge_inset_mm"] - 1e-9 <= pl["SW1"]["court"][0] - B[0] < K["edge_gap_mm"], pl["SW1"]["court"]  # 버튼은 변에서 edge_inset_mm 안쪽
    # 9-1) 회로도에서 온 H1·H2 가 있으면 --holes 0 이어도 둘 다 모서리로 옮기고 새로 만들지 않음
    p2 = dict(parts, H2=dict(parts["H1"], ref="H2"))
    st = make_plan(p2, B, 0, {}, K)["steps"]
    assert sorted(s[2] for s in st if s[1] == "move" and s[2].startswith("H")) == ["H1", "H2"] and not any(s[1] in ("add-footprint", "hole") for s in st)
    # 9-2) 변이 짧아 가장자리 부품을 못 놓으면 fit_size 가 모두 들어가는 크기를 찾음
    Bs = (100, 100, 155, 110)
    assert set(make_plan(parts, Bs, 0, {"J3": "left"}, K, edges_only=True)["fail"]) & {"J3", "SW1"}
    f = fit_size(parts, Bs, 0, {"J3": "left"}, K)
    assert f and f[1] > 10 and not make_plan(parts, (100, 100, 100 + f[0], 100 + f[1]), 0, {"J3": "left"}, K, edges_only=True)["fail"], f
    # 9-3) --keep: 그대로 둔 부품은 옮기지 않고(이동 명령 없음) 다른 부품과 겹치지 않음, 그대로 둔 H1 이 있으면 구멍을 새로 만들지 않음
    kp = make_plan(parts, B, 4, {}, K, keep=frozenset({"J1", "H1"}), keep_outline=True)
    moved = {st[2] for st in kp["steps"] if st[1] in ("move", "add-footprint")} | {st[4] for st in kp["steps"] if st[1] == "add-footprint"}
    assert not moved & {"J1", "H1"} and not any(st[1] in ("outline", "hole", "add-footprint") for st in kp["steps"]), kp["steps"]
    assert not any(hit(o1, o2) for o1 in kp["placed"]["J1"]["obst"] for r in kp["placed"] if r not in ("J1", "H1") for o2 in kp["placed"][r]["obst"])
    assert parse(["p", "--size", "50,40", "--keep", "J1,H1", "--keep-outline"])[1]["keep"] == {"J1", "H1"}
    # 10) 인자: --edge 를 여러 번 주든 한 번에 여러 값을 주든 같음
    e = {"J1": "bottom", "J2": "right", "SW1": "left"}
    assert parse(["p", "--size", "50,40", "--edge", "J1=bottom", "--edge", "J2=right", "--edge", "SW1=left", "--holes", "2"])[1]["edge"] == e
    assert parse(["p", "--size", "50,40", "--npth"])[1]["npth"] and not parse(["p", "--size", "50,40"])[1]["npth"]
    assert parse(["p", "--edge", "J1=bottom", "J2=right", "SW1=left", "--size", "50,40"])[1]["edge"] == e
    print("selftest 통과")


# 11. 실행
def die(msg):  # 실행 못 함: 종료 코드 2
    print(msg, file=sys.stderr)
    sys.exit(2)


def kce(pro, *args):  # kce --json 호출: (종료 코드, JSON 또는 None, 마지막 줄 메시지)
    r = subprocess.run(["kce", "--json", "-p", pro, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=RUN_TIMEOUT)
    js = kpaths.kce_json(r.stdout, r.stderr)
    if not r.returncode:
        return 0, js, ""
    return r.returncode, js, kpaths.kce_error(r.stdout, r.stderr, r.returncode)[:200]


def apply_steps(pro, steps):  # place.json 의 steps 를 보드에 적용하고 오류 문구를 돌려주는 함수. kce run 은 단계마다 보드를 다시 열어 느리므로 이동은 pcb batch 로 한 번에 함
    moves, rest = [], []
    for s in steps:
        if s[:2] != ["pcb", "move"]:
            rest.append({"args": s})
            continue
        x, y = s[4].split(",")
        moves.append({"action": "move_fp", "ref": s[2], "x": float(x), "y": float(y), **({"rotation": float(s[6])} if len(s) > 6 else {})})
    with tempfile.TemporaryDirectory() as d:
        for cmd, data, n in ((("run",), {"version": 1, "steps": rest}, len(rest)), (("pcb", "batch"), moves, len(moves))):
            if n:
                f = os.path.join(d, "a.json")
                open(f, "w", encoding="utf-8").write(json.dumps(data))
                r, js, msg = kce(pro, *cmd, f)
                if r:
                    return "kce %s 실패: %s" % (" ".join(cmd), msg)
    return ""


def parse(a):  # (프로젝트 경로, 옵션 dict). 사용법 오류는 ValueError
    o = dict(size=None, at=(100.0, 100.0), holes=4, edge={}, dry=False, keep=frozenset(), keep_outline=False, npth=False)
    path, i = None, 0
    while i < len(a):
        t = a[i]
        if t == "--dry-run":
            o["dry"] = True
        elif t == "--keep-outline":
            o["keep_outline"] = True
        elif t == "--npth":
            o["npth"] = True
        elif t == "--keep" and i + 1 < len(a):
            o["keep"] = frozenset(x for x in a[i + 1].split(",") if x)
            i += 1
        elif t in ("--size", "--at", "--holes", "--edge") and i + 1 < len(a):
            v = a[i + 1]
            if t == "--edge":
                while i + 1 < len(a) and "=" in a[i + 1] and not a[i + 1].startswith("--"):
                    ref, _, s = a[i + 1].partition("=")
                    if s not in SIDES:
                        raise ValueError("--edge 는 REF=bottom|top|left|right 형식: %s" % a[i + 1])
                    o["edge"][ref] = s
                    i += 1
                i -= 1  # 아래 공통 i += 1 이 값 하나를 건너뛰지 않게(--edge 를 여러 번 줄 때)
            elif t == "--holes":
                if v not in ("0", "2", "4"):
                    raise ValueError("--holes 는 0, 2, 4 중 하나: %s" % v)
                o["holes"] = int(v)
            else:
                p = [float(x) for x in v.split(",")]
                if len(p) != 2:
                    raise ValueError("%s 는 X,Y 형식: %s" % (t, v))
                o["size" if t == "--size" else "at"] = tuple(p)
            i += 1
        elif t.startswith("--") or path:
            raise ValueError("알 수 없는 인자 또는 값 없음: %s" % t)
        else:
            path = t
        i += 1
    if not path or not o["size"] or min(o["size"]) <= 0:
        raise ValueError("프로젝트 경로와 --size W,H 가 필요함")
    return path, o


def project(path):  # .kicad_pro 경로, 못 찾으면 ValueError
    if os.path.isdir(path):
        pro = glob.glob(os.path.join(path, "*.kicad_pro"))
        if len(pro) != 1:
            raise ValueError("폴더에 .kicad_pro 가 정확히 하나 있어야 함: %s" % path)
        return os.path.abspath(pro[0])
    if path.endswith(".kicad_pro") and os.path.isfile(path):
        return os.path.abspath(path)
    raise ValueError("프로젝트 폴더 또는 .kicad_pro 가 아님: %s" % path)


def load_parts(pro, K):  # kce 로 풋프린트를 읽어 {ref: 부품}. 실패는 RuntimeError
    # pcb footprint 를 병렬로 부르면 가끔 멈추므로 읽기 단계만 담은 계획 하나를 kce run 으로 한 번에 읽음(보드 파일은 바뀌지 않음)
    rc, fps, msg = kce(pro, "pcb", "footprints")
    if rc or not isinstance(fps, list):
        raise RuntimeError("kce pcb footprints 실패: %s" % msg)
    refs = [f["reference"] for f in fps if f.get("side", "top") == "top" and not f.get("locked")]
    with tempfile.TemporaryDirectory() as d:
        plan = os.path.join(d, "read.json")
        with open(plan, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "steps": [{"args": ["pcb", "footprint", r]} for r in refs]}, fh)
        rc, js, msg = kce(pro, "run", plan)
    if rc or not isinstance(js, dict) or len(js.get("steps", [])) != len(refs):
        raise RuntimeError("kce run(풋프린트 읽기) 실패: %s" % msg)
    try:
        text = open(os.path.splitext(pro)[0] + ".kicad_pcb", encoding="utf-8").read()
    except OSError:
        text = ""
    parts = {}
    for r, st in zip(refs, js["steps"]):
        j = st["result"]
        parts[r] = make_part(j, K, fab_box(text, r, j["rotation"]) if j["fpid"].startswith("RF_Module:") or "Horizontal" in j["fpid"] else None, edge_line(text, r, j["rotation"]))
    return parts


def main(a):
    try:
        path, o = parse(a)
        pro = project(path)
        K = {**EXTRA, **layout.load_cfg(os.path.dirname(pro))}
    except ValueError as ex:
        die("실행 못 함: %s" % ex)
    if not shutil.which("kce"):
        die("실행 못 함: kce 를 찾지 못함(PATH)")
    try:
        parts = load_parts(pro, K)
    except (RuntimeError, subprocess.TimeoutExpired) as ex:
        die("실행 못 함: %s" % ex)
    B = (o["at"][0], o["at"][1], o["at"][0] + o["size"][0], o["at"][1] + o["size"][1])
    bad = sorted((set(o["edge"]) | o["keep"]) - set(parts))
    if bad:
        die("실행 못 함: --edge/--keep 참조 문자가 보드에 없음(잠긴 부품, 뒷면 부품은 못 씀): %s" % ", ".join(bad))
    plan = make_plan(parts, B, o["holes"], o["edge"], K, keep=o["keep"], keep_outline=o["keep_outline"], npth=o["npth"])
    lost = [r for r in plan["fail"] if r in classify(parts, K)["edge"]]
    fits = [(n, fit_size(parts, B, n, o["edge"], K, o["keep"])) for n in sorted({o["holes"], 2, 0}, reverse=True) if n <= o["holes"]] if lost and not o["keep_outline"] else []
    pj = os.path.join(os.path.dirname(pro), "place.json")
    save = lambda steps: open(pj, "w", encoding="utf-8").write(json.dumps({"version": 1, "steps": [{"args": s} for s in steps]}, indent=1))
    save(plan["steps"])
    print("\n".join(plan["lines"]))
    todo, rc = list(plan["todo"]), 1 if plan["fail"] else 0
    if lost:
        todo.append("가장자리 부품 %s 를 못 놓음: %s (보드를 줄이면 더 안 들어감)" % (", ".join(lost), ", ".join("--size %g,%g --holes %d" % (f[0], f[1], n) for n, f in fits if f) + " 이면 모두 들어감" if any(f for _, f in fits) else "30mm 까지 키워도 안 들어감, --edge 로 변을 바꿈"))
    if o["dry"]:
        print("--dry-run: %s 만 저장, 보드는 그대로" % pj)
        if plan["rest"]:
            todo.append("앵커 없는 부품 %s: 적용 뒤 kce pcb place grid --only-unplaced --refs ... 와 pcb legalize --refs ..." % ", ".join(plan["rest"]))
    else:
        msg = apply_steps(pro, plan["steps"])
        if msg:
            die("실행 못 함: %s" % msg)
        print("6) 적용 완료: %s (명령 %d개)" % (pj, len(plan["steps"])))
        if plan["rest"]:  # 앵커 없는 부품은 남은 빈 곳에 채우고 겹침 해소
            refs = ",".join(plan["rest"])
            ok = True
            for cmd in (["pcb", "place", "grid", "--only-unplaced", "--refs", refs], ["pcb", "legalize", "--refs", refs]):
                r, js, msg = kce(pro, *cmd)
                if r:
                    todo.append("%s 실패(%s): %s" % (" ".join(cmd[:3]), refs, msg))
                    ok, rc = False, 1
                    break
            if ok:
                save(plan["steps"] + [["pcb", "place", "grid", "--only-unplaced", "--refs", refs], ["pcb", "legalize", "--refs", refs]])
            print("   앵커 없는 부품 %s: place grid + legalize %s" % (refs, "완료" if ok else "실패"))
        r, js, msg = kce(pro, "pcb", "score")
        if not r and isinstance(js, dict):
            ov = ["%s-%s" % (p["a"], p["b"]) for p in js["courtyard_overlaps"]["pairs"]]
            out = [f["reference"] for f in js["outside_outline"]["footprints"]]
            rf = [r for r in out if parts.get(r, {}).get("rf")]  # 안테나 금지영역이 든 코트야드만 나감, gate 는 세지 않음
            print("   배치 확인: 겹침 %d건%s, 외곽 밖 %d건%s, HPWL %.1f" % (
                len(ov), " (%s)" % ", ".join(ov) if ov else "", len(out) - len(rf), " (%s)" % ", ".join(r for r in out if r not in rf) if len(out) > len(rf) else "", js["hpwl"]["total"]))
            if rf:
                print("   %s: 코트야드(안테나 금지영역 포함)가 외곽 밖으로 나간 것은 정상, gate 도 위반으로 세지 않음" % ", ".join(rf))
    print("남은 일:" if todo else "남은 일: 없음")
    for t in todo:
        print("  - " + t)
    sys.exit(rc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(sys.argv) < 2:
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    main(sys.argv[1:])
