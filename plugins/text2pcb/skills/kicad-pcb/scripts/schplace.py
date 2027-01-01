# 회로도 기호 자동 배치: intent.json 의 부품마다 at, angle, sheet 를 규칙으로 정하고 그리기 정보(용지, 반전, 블록)를 sch-style.json 에 적음. 그리기는 schstyle.py
# 사용: python schplace.py <intent.json> [--paper A4|A3] [--one-sheet] [--dry-run]
#       python schplace.py --selftest        (kce 없이 도는 자체 점검)
#   규칙은 references/schematic.md "Schematic rules". IC 핀마다 신호 사슬을 가로로 펴고(직렬 부품 가로, 전원/GND 로 가는 부품은 마디에서 세로)
#   사슬 끝의 작은 부품(필터, 발룬, 증폭기, 커넥터)까지 이어서 한 블록으로 묶음. 차동쌍은 두 줄 나란히, 두 핀 사이 부품(피드백, 크리스털)은 그 핀 옆,
#   인덕터와 다이오드 뒤의 전원은 출력 커패시터를 매단 선, 나머지 디커플링은 전원마다 한 줄. 선은 schstyle.py 가 이 자리로 그음
#   시트: 부품이 ONE_SHEET 개 이하이고 A3 한 장에 들어가면 한 장. 넘으면 intent 의 IC, 커넥터에 적은 "sheet"(영문, 숫자, _ -)로 나누고
#   적지 않은 부품은 이어진 부품의 시트를 따라감. 하나도 없으면 블록끼리 신호를 많이 나누는 것부터 묶어 제안함. --one-sheet 는 나누지 않음
#   이름이 전원인 넷은 sch-style.json 의 "power" 에 있는 넷(없으면 design-rules 의 power_net 정규식과 GND)
#   다중 유닛 기호는 부품의 "unit"(기본 1)과 공통 유닛 핀만 계산함. 다른 유닛 핀이 넷에 있으면 남은 일로 알림(kce intent 가 유닛 하나만 놓음)
#   덮어쓰기 전 intent.json.bak, sch-style.json.bak 저장, --dry-run 이면 요약만 출력
#   종료 코드: 0 성공, 1 일부 못 놓음, 용지 밖 남음(남은 일 참고), 2 실행 못 함(사용법 오류, kce 실패)
import sys, os, re, json, math, shutil, subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import layout, kpaths, schread
from schwire import LABEL_H, FLAG_H
import place
from place import rot_off, natkey, power_inputs, regulators, decap_refs, pick_pin

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

G = 2.54          # [mm] 블록을 옮기는 격자
S = 1.27          # [mm] 블록 안 자리 격자 (KiCad 연결 격자)
BLOCK_GAP = 12.7  # [mm] 블록 상자 사이 간격
BODY = 2.54       # [mm] 핀 없는 쪽으로 넓히는 몸체 폭
CHAR = 1.27       # [mm] 필드 글자 하나 폭 (글자 크기 1.27 기준 어림값)
LABEL_CHAR = 1.2  # [mm] 넷 라벨 글자 하나 폭
FLAG = 3.8        # [mm] 계층 라벨 화살표 자리
STUB = 2.54       # [mm] 핀 끝 ~ 전원 심볼, 라벨 사이 선
POWER_LEN = 7.62  # [mm] 전원 핀 바깥쪽 자리: 선 2.54 + 전원 심볼
POWER_HALF = 2.54  # [mm] 전원 심볼 자리 반폭
BORDER = 12.7     # [mm] 용지 테두리 여유
PAPER = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0), "A0": (1189.0, 841.0)}  # [mm] 가로 x 세로
TITLE = (116.84, 38.1)  # [mm] 오른쪽 아래 표제란 자리(가로, 세로) (KiCad 기본 표제란 어림값, 다른 양식이면 조정 필요)
HEAD = 7.62       # [mm] 블록 위 제목 자리
FRAME = 2.54      # [mm] 블록 상자 ~ 테두리
ONE_SHEET = 90    # 이보다 많으면 시트를 나눔
FULL_SHEET = 80   # 자동으로 나눌 때 한 시트에 모으는 부품 수 상한 (임의 값, 사람 회로도의 시트당 최대 부품 중앙값 74)
FEW = 30          # 자동으로 나눌 때 이보다 적은 시트는 다른 시트에 합침 (임의 값)
SMALL = {"A4": (240.0, 150.0), "A3": (365.0, 235.0)}  # [mm] 한 블록이 자랄 수 있는 크기(가로, 세로)
FLOW_STEPS = 200000  # 흐름 순서 늘어놓기에서 살펴볼 경우 수 상한 (임의 값, 블록이 많은 보드에서 시간 확인 후 조정 필요)
KCE_TIMEOUT = 60  # [s] kce 호출 하나의 제한 시간 (임의 값, 느린 PC 에서 확인 후 조정 필요)
PAIR_H = 12.7     # [mm] 차동쌍 두 줄 간격
GAP = 0.3         # [mm] 글자 상자 좌우 여유. 글자끼리는 이 두 배만큼 떨어짐
HUB = 40          # 이 핀 수 이상인 IC 는 다른 블록에 끌려가지 않음 (임의 값)
KIND_KO = {"pin": "전원 입력", "reg": "레귤레이터·충전", "ic": "IC", "mcu": "MCU", "conn": "커넥터", "misc": "기타"}
MATE = re.compile(r"^(.*?)(_?[PN]|[+-])(\d*)$")


# 1. 격자, 핀 좌표, 상자 (기호 좌표계는 y 위가 +, 회로도는 y 아래가 +)
def is_gnd(net):  # 아래로 그릴 전원: GND 와 음의 전원(VSSA, VEE, -5V)
    return place.is_gnd(net) or bool(re.match(r"/?(VSS|VEE|-\d)", net.upper()))


def r2(v):
    return round(v, 2)


def mate(net):
    """차동쌍 이름의 짝(_P ↔ _N, 끝 글자 P ↔ N, + ↔ -)을 돌려주는 함수, 쌍 이름이 아니면 빈 글"""
    m = MATE.match(net)
    return m[1] + m[2].translate(str.maketrans("PN+-", "NP-+")) + m[3] if m else ""


def pins_at(pins, angle, mirror=False):
    """기호 핀들을 회전 angle, 좌우 반전 mirror 로 놓았을 때 원점 기준 화면 좌표 [(번호, x, y, 바깥쪽 dx, dy)] 를 돌려주는 함수.
    orientation 은 핀 끝(연결점)에서 몸체 쪽 방향이라 바깥쪽은 그 반대"""
    k = round(angle / 90) % 4
    out = []
    for p in pins:
        x, y = rot_off(p["x"], -p["y"], k)
        a = math.radians(p["orientation"])
        ox, oy = rot_off(-round(math.cos(a)), round(math.sin(a)), k)
        m = -1 if mirror else 1
        out.append((p["number"], round(m * x, 3), round(y, 3), m * ox, oy))
    return out


def hit(a, b):  # 두 상자가 겹치는지(맞닿기만 하면 겹치지 않음)
    e = 1e-6
    return a[0] < b[2] - e and b[0] < a[2] - e and a[1] < b[3] - e and b[1] < a[3] - e


def bbox(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def span(x0, y0, x1, y1):
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def body_rect(pa, box, angle=0, mirror=False):
    """핀 연결점(pa, 원점 기준)과 기호 그림 상자 box(기호 좌표, 없으면 None)를 감싼 몸체 상자를 돌려주는 함수. 그림 상자가 없으면 핀 없는 쪽으로 BODY 넓힘"""
    pts = [(p[1], p[2]) for p in pa]
    if box:
        pts += [schread.turn(x, y, angle, "y" if mirror else None) for x in (box[0], box[2]) for y in (box[1], box[3])]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    if not pts:
        return (-BODY, -BODY, BODY, BODY)
    sides = {(p[3], p[4]) for p in pa}
    b = bbox([(x, y, x, y) for x, y in pts])
    return (b[0] - BODY * ((-1, 0) not in sides), b[1] - BODY * ((0, -1) not in sides), b[2] + BODY * ((1, 0) not in sides), b[3] + BODY * ((0, 1) not in sides))


def field_spots(ref, value, pa, body):
    """Reference, Value 글자 자리 {필드: (x, y, 정렬)} (원점 기준, 화면 가로 글자) 를 돌려주는 함수.
    세로 2핀 부품은 오른쪽 두 줄, 가로 2핀 부품은 위 두 줄 가운데, 나머지는 몸체 위 왼쪽(위로 난 핀이 있으면 그 옆)"""
    w = max(len(ref), len(value)) * CHAR
    if len(pa) == 2 and pa[0][2] == pa[1][2] and pa[0][3] and pa[0][3] == -pa[1][3]:
        x, y = r2((body[0] + body[2]) / 2), r2(min(body[1], pa[0][2] - 1.8))
        return {"Reference": (x, r2(y - 3.8), ""), "Value": (x, r2(y - 1.5), "")}
    if len(pa) == 2 and pa[0][1] == pa[1][1] and pa[0][4]:
        x, y = r2(max(body[2], pa[0][1] + 1.3) + 0.9), r2((pa[0][2] + pa[1][2]) / 2)
        return {"Reference": (x, r2(y - 1.15), "left"), "Value": (x, r2(y + 1.15), "left")}
    top = sorted(p[1] for p in pa if p[4] == -1)
    x, y = body[0], body[1]
    if any(p[3] and p[2] < y + 1 for p in pa):  # 윗변 높이의 옆 핀은 이름과 번호가 선 위에 있음
        y = y - 1.8
    if top:  # 위로 난 핀의 전원 심볼(반폭 POWER_HALF) 옆. 몸체 상자는 핀 끝까지라 글자는 핀 선 높이에 걸침
        y = y + STUB
        if top[0] - POWER_HALF - 1.3 - x < w:
            x = top[-1] + POWER_HALF + 1.3
    return {"Reference": (r2(x), r2(y - 3.8), "left"), "Value": (r2(x), r2(y - 1.5), "left")}


def text_rect(t, x, y, just):
    w = len(t) * CHAR
    x0 = x if just == "left" else x - w if just == "right" else x - w / 2
    return (x0 - GAP, y - 1.0, x0 + w + GAP, y + 1.0)


def rail_rect(x, y, net, up):  # 연결점 (x, y) 에 선 전원 심볼(이름 글자 포함) 상자. 연결점 위로 다른 선이 지나가지 못하게 0.3 넘김
    h = max(POWER_HALF, len(net) * CHAR / 2) + GAP * (len(net) > 4)  # 네 글자까지는 바로 옆 핀(2.54)의 선이 지나갈 수 있게 둠
    return (x - h, y - (POWER_LEN - STUB) - 0.2, x + h, y + 0.3) if up else (x - h, y - 0.3, x + h, y + POWER_LEN - STUB + 0.2)


# 2. 배치 조각: 부품 자리, 막힌 상자, 선, 다른 부품으로 이어지는 끝
#    겹침은 줄마다 비트 묶음(칸 0.635mm)으로 봄: 자리 후보가 수만 개라 상자끼리 비교하면 부품 26개 보드도 1분을 넘음
U = S / 2         # [mm] 겹침 판정 칸
BIAS = 1 << 12    # 음수 좌표를 비트 번호로 쓰기 위한 치우침 [칸]


def shift(m, d):
    return m << d if d >= 0 else m >> -d


class Lay:
    def __init__(self):
        self.items, self.solid, self.wire, self.ends = {}, [], [], []
        self.key = self.map = None

    def add(self, o, dx=0.0, dy=0.0):
        for r, (x, y, a, m) in o.items.items():
            self.items[r] = (r2(x + dx), r2(y + dy), a, m)
        self.solid += [(a + dx, b + dy, c + dx, d + dy) for a, b, c, d in o.solid]
        self.wire += [(a + dx, b + dy, c + dx, d + dy) for a, b, c, d in o.wire]
        self.ends += [(n, x + dx, y + dy) for n, x, y in o.ends]
        return self

    def line(self, *pts):
        self.wire += [span(*a, *b) for a, b in zip(pts, pts[1:]) if a != b]

    def box(self):
        return bbox(self.solid + self.wire) if self.solid or self.wire else (0, 0, 0, 0)

    def swap(self, old, new=()):  # 막힌 상자 old 를 빼고 new 를 더함
        self.solid = [b for b in self.solid if b not in old] + list(new)
        self.key = None

    def bits(self):
        """줄 번호 → 비트 묶음 7개. C 상자가 덮은 칸, HL/VL 상자 안을 지나는 가로/세로 격자선, HW 가로 선이 지나는 칸, HN/VN 선이 닿는 점(끝 포함), HI/VI 끝을 뺀 점"""
        if self.key == (len(self.solid), len(self.wire)):
            return self.map
        C, HL, VL, HN, HI, VN, VI = (defaultdict(int) for _ in range(7))
        run = lambda a, b: ((1 << (b - a + 1)) - 1) << (a + BIAS) if b >= a else 0
        for x0, y0, x1, y1 in self.solid:
            i0, i1 = math.floor(x0 / U + 1e-6), math.ceil(x1 / U - 1e-6) - 1
            j0, j1 = math.floor(y0 / U + 1e-6), math.ceil(y1 / U - 1e-6) - 1
            m, v = run(i0, i1), run(math.floor(x0 / U + 1e-6) + 1, math.ceil(x1 / U - 1e-6) - 1)  # 상자 안쪽의 세로 격자선
            for j in range(j0, j1 + 1):
                C[j] |= m
            for j in range(j0 + 1, j1 + 1):  # 상자 안쪽의 가로 격자선
                HL[j] |= m | m << 1
            for j in range(j0, j1 + 2):
                VL[j] |= v
        for x0, y0, x1, y1 in self.wire:
            i0, j0, i1, j1 = round(x0 / U), round(y0 / U), round(x1 / U), round(y1 / U)
            if j0 == j1:
                HN[j0] |= run(i0, i1)
                HI[j0] |= run(i0 + 1, i1 - 1)
            else:
                for j in range(j0, j1 + 1):
                    VN[j] |= 1 << (i0 + BIAS)
                    if j0 < j < j1:
                        VI[j] |= 1 << (i0 + BIAS)
        self.key, self.map = (len(self.solid), len(self.wire)), (C, HL, VL, HN, HI, VN, VI)
        return self.map

    def cross(self, o, dx=0.0, dy=0.0):
        """조각 o 를 (dx, dy) 옮겨 놓을 때 가로지르는 선 수를 돌려주는 함수. 겹치거나 선 끝이 닿으면 None"""
        C, HL, VL, HN, HI, VN, VI = self.bits()
        c, hl, vl, hn, hi, vn, vi = o.bits()
        i, j, n = round(dx / U), round(dy / U), 0
        for mine, his in ((C, c), (HL, hi), (VL, vi), (HI, hl), (VI, vl), (HN, hn), (VN, vn)):
            for y, m in his.items():
                k = mine.get(y + j)
                if k and k & shift(m, i):
                    return None
        for N, I, on, oi in ((HN, HI, vn, vi), (VN, VI, hn, hi)):
            for y, m in on.items():
                k = N.get(y + j)
                if k:
                    k &= shift(m, i)
                    if k & ~(I.get(y + j, 0) & shift(oi.get(y, 0), i)):
                        return None
                    n += bin(k).count("1")
        return n


# 2-1. 부품 분류
def make_parts(intent, syms):
    """intent + 부품별 기호 핀 syms {ref: 핀 목록} 으로 place.py 함수가 쓰는 부품 dict {ref: {pads, npads, fpid, value, rf, hole}} 를 만드는 함수"""
    netof = {pin: n["name"] for n in intent["nets"] for pin in n["pins"]}
    parts = {}
    for c in intent["components"]:
        pins = syms.get(c["ref"], [])
        pads = [dict(n=p["number"], net=netof.get("%s:%s" % (c["ref"], p["number"]), "")) for p in pins]
        parts[c["ref"]] = dict(pads=pads, npads=len(pads), fpid=c.get("footprint", ""), value=c.get("value", ""),
                               rf=c["lib_id"].startswith("RF_Module:") or c.get("footprint", "").startswith("RF_Module:"),
                               hole=not pads)
    return parts


def is_anchor(ref, p):  # 핀 3개 이상이거나 커넥터
    return p["npads"] >= 3 or (bool(re.match(r"^J\d", ref)) and p["npads"] > 0)


def order_anchors(parts, anchors, K):
    """앵커를 블록 순서로 정렬해 [(ref, 종류)] 를 돌려주는 함수. 종류: pin(전원 입력) reg ic mcu conn"""
    pw = re.compile(K["power_net"])
    conns = [r for r in anchors if re.match(r"^J\d", r)]
    ics = [r for r in anchors if r not in conns]
    pin = power_inputs(parts, conns, K)
    vin = {q["net"] for r in pin for q in parts[r]["pads"] if q["net"] and pw.match(q["net"].lstrip("/").upper()) and not is_gnd(q["net"])}
    reg = regulators(parts, ics, vin, K)
    rest = [r for r in ics if r not in reg]
    mcu = max(rest, key=lambda r: parts[r]["npads"]) if rest else None  # 같은 핀 수면 앞 번호
    out = [(r, "pin") for r in pin] + [(r, "reg") for r in reg]
    out += [(r, "ic") for r in rest if r != mcu] + ([(mcu, "mcu")] if mcu else [])
    return out + [(r, "conn") for r in conns if r not in pin]

# 3. 블록 만들기
CANDS = sorted((abs(k) + 0.6 * j + (4 if k else 0), k, j) for k in range(-90, 91) for j in range(0, 64)
               if (abs(k) < 8 or k % 2 == 0) and (j < 8 or j % 2 == 0))  # (비용, 줄 이동 칸, 바깥쪽 칸). 먼 자리는 두 칸씩


class Planner:
    """부품 묶음 하나의 블록을 만드는 계획. parts = make_parts 결과, pins = {ref: 핀 목록}, boxes = {ref: 그림 상자}, sheet = {앵커: 시트}"""

    def __init__(self, comp, parts, pins, boxes, power, nc, sheet, size, K, cut=(), tight={}, memo=None):
        self.comp, self.parts, self.pins, self.boxes, self.power, self.size = comp, parts, pins, boxes, power, size
        self.sheet = sheet
        self.wide, self.tight, self.memo = size, tight, {} if memo is None else memo  # tight = {시트: 그 시트 블록의 크기}, memo = 앞선 배치에서 푼 가지 놓기
        self.net = {(r, q["n"]): q["net"] for r, p in parts.items() for q in p["pads"] if q["net"]}
        self.nc = nc
        self.on = defaultdict(list)  # 넷 → [(ref, 핀)]
        for (r, n), net in self.net.items():
            self.on[net].append((r, n))
        self.anchors = [r for r in sorted(parts, key=natkey) if is_anchor(r, parts[r])]
        self.isan = set(self.anchors)
        self.signets = {r: {q["net"] for q in p["pads"] if q["net"] and not power(q["net"])} for r, p in parts.items()}
        self.used, self.loops, self.home = set(), defaultdict(list), None
        self.cross = {n for n, ps in self.on.items() if not power(n) and len({sheet[r] for r, _ in ps if r in sheet}) > 1} | set(cut)
        order = order_anchors(parts, self.anchors, K)
        self.kind = dict(order)
        self.hubs = {r for r in self.anchors if parts[r]["npads"] >= HUB or self.kind[r] == "mcu" and parts[r]["npads"] >= 14}
        self.caps = self.assign_caps(K)

    # 3-1. 전원과 GND 사이 커패시터를 IC 와 전원 넷에 나누는 함수: {(앵커, 전원 넷): [ref]}. 커넥터는 IC 가 없을 때만
    def assign_caps(self, K):
        rail = [r for r, p in self.parts.items() if p["npads"] == 2 and r not in self.isan and r.startswith("C") and all(q["net"] and self.power(q["net"]) for q in p["pads"])
                and sum(is_gnd(q["net"]) for q in p["pads"]) == 1]
        small = [t[1] for t in decap_refs(self.parts, sorted(rail, key=natkey), K)]
        ics = [r for r in self.anchors if not re.match(r"^J\d", r)]
        out, load = defaultdict(list), {}
        for r in small + sorted((r for r in rail if r not in small), key=natkey):
            net = next(q["net"] for q in self.parts[r]["pads"] if not is_gnd(q["net"]))
            near = [u for u in ics if self.at(u, net)]
            if r not in small:  # 큰 커패시터는 그 전원을 내보내거나 받는 레귤레이터 쪽이 먼저
                near = [u for u in near if self.kind[u] == "reg"] or [u for u in near if any(q["net"] in self.coil(net) for q in self.parts[u]["pads"])] or near
            else:
                near += [u for u in ics if u not in near and any(q["net"] in self.coil(net) for q in self.parts[u]["pads"])]
            a = pick_pin(self.parts, near, net, load) or pick_pin(self.parts, [u for u in self.anchors if self.at(u, net)], net, load)
            if not a and near:
                a = (near[0], "", net)
            if a:
                out[a[0], net].append(r)
        return out

    def coil(self, rail):  # 인덕터를 지나 전원 넷 rail 로 이어지는 신호 넷(스위칭 마디)
        out = set()
        for r, n in self.on[rail]:
            if re.match(r"^L\d", r) and self.parts[r]["npads"] == 2:
                out |= {self.other(r, n)[1]} & self.signets[r]
        return out

    def at(self, r, net):
        return [n for q, n in self.on[net] if q == r]

    def other(self, r, n):  # 2핀 부품의 반대쪽 (핀, 넷)
        m = next(q for q in self.parts[r]["pads"] if q["n"] != n)
        return m["n"], m["net"]

    def text(self, r):
        return r, self.comp[r].get("value", "")

    # 3-2. 2핀 부품 하나: 핀 n 을 원점에 두고 반대 핀이 방향 (dx, dy) 로 가게 놓은 조각과 반대 핀 거리를 돌려주는 함수
    def two(self, r, n, dx, dy, symbols=True):
        for a in (0, 90, 180, 270):
            pa = pins_at(self.pins[r], a)
            p = next(p for p in pa if p[0] == n)
            q = next((p for p in pa if p[0] != n), None)
            if q is None:  # 핀 하나짜리(시험점): 핀 바깥쪽이 (-dx, -dy) 이거나 몸체가 (dx, dy) 쪽
                q = (None, p[1] + dx * 0.0, p[2] + dy * 0.0, dx, dy)
                if (p[3], p[4]) == (-dx, -dy):
                    break
            elif (q[1] - p[1]) * dx + (q[2] - p[2]) * dy > 1 and abs((q[1] - p[1]) * dy) + abs((q[2] - p[2]) * dx) < 1e-6:
                break
        L = Lay()
        L.items[r] = (r2(-p[1]), r2(-p[2]), a, False)
        b = body_rect(pa, self.boxes.get(r), a)
        b = (b[0] - 0.4, b[1], b[2] + 0.4, b[3]) if dy else (b[0], b[1] - 0.4, b[2], b[3] + 0.4)
        ref, val = self.text(r)
        sp = field_spots(ref, val, pa, b)
        for rc in [b] + [text_rect(t, *sp[k]) for k, t in (("Reference", ref), ("Value", val)) if t]:
            L.solid.append((rc[0] - p[1], rc[1] - p[2], rc[2] - p[1], rc[3] - p[2]))
        far = (r2(q[1] - p[1]), r2(q[2] - p[2]))
        net = self.net.get((r, q[0]))
        if symbols and net and self.power(net):
            if dy:
                L.solid.append(rail_rect(*far, net, dy < 0))
            else:
                self.tip(L, far[0], dx, net)
        return L, far

    def tip(self, L, x, d, net):
        """가로 부품의 끝 x 에서 d 쪽으로, 심볼 이름이 부품 글자에 닿지 않을 만큼 선을 빼고 전원 심볼을 세우는 함수"""
        s = STUB
        while any(hit(rail_rect(x + d * s, 0, net, not is_gnd(net)), b) for b in L.solid):
            s = r2(s + STUB)
        L.line((x, 0), (x + d * s, 0))
        L.solid.append(rail_rect(x + d * s, 0, net, not is_gnd(net)))

    def label(self, net, x, y, d):  # 선 위(시트를 넘는 넷은 선 끝 화살표) 이름표 상자
        flag = net in self.cross or self.home is not None and any(r in self.isan and self.sheet.get(r) != self.home for r, _ in self.on[net])
        w = len(net) * LABEL_CHAR + (FLAG if flag else 0) + GAP + 0.4  # 0.4 = schwire 가 막힌 칸을 볼 때 두는 여유
        x0, x1 = sorted((x, x + d * w))
        return (x0, y - (FLAG_H if flag else LABEL_H), x1, y + (FLAG_H if flag else -0.2))

    def slide(self, L, P, d, s0, limit=80):
        """조각 P 를 줄기 방향으로 밀어 L 과 겹치지 않는 첫 자리(거리)를 돌려주는 함수"""
        s = s0
        for _ in range(limit):
            if L.cross(P, d * s, 0) is not None:
                return s
            s = r2(s + S)
        return s

    def take(self, net, src, seen):
        """넷 net 에 붙은 아직 안 놓은 2핀 부품을 차지해 [(ref, 핀, 반대쪽 넷)] 로 돌려주는 함수. 양쪽이 모두 src 핀에 닿는 부품은 loops 로 미룸"""
        out = []
        deep = len(seen) > 1 and any(r in self.isan and r != src and r not in self.used for r, _ in self.on[net])
        for r, n in sorted(self.on[net], key=lambda t: natkey(t[0])):
            if r in self.used or r in self.isan or self.parts[r]["npads"] > 2:
                continue
            o = self.other(r, n)[1] if self.parts[r]["npads"] == 2 else None
            if o and mate(o) in self.on and any(r in t for t in self.centre(o, mate(o))):  # 차동쌍 두 줄에서 가운데 넷으로 모이는 부품은 그 쌍이 그림
                continue
            if src and o and len(seen) < 2 and not self.power(o) and o in self.signets[src]:
                if o != net:
                    self.loops[src].append(r)
                    self.used.add(r)
                continue
            if o and not self.power(o) and deep:  # 다른 IC 핀에 닿은 마디 뒤의 직렬 부품은 그 IC 가 끌고 감
                continue
            self.used.add(r)
            out.append((r, n, o))
        return out

    def weight(self, net, seen):  # 넷 뒤에 매달릴 부품 수(다른 IC 로 이어지면 더 무겁게)
        todo, n, seen = [net], 0, set(seen)
        while todo:
            m = todo.pop()
            if not m or m in seen or self.power(m):
                continue
            seen.add(m)
            for r, p in self.on[m]:
                if r in self.isan:
                    n += 5
                elif r not in self.used and self.parts[r]["npads"] == 2:
                    n += 1
                    todo.append(self.other(r, p)[1])
        return n

    # 3-3. 전원 줄기: 커패시터를 매단 전원 선. 커패시터 위 핀이 줄기에 바로 닿고 심볼은 가운데 하나
    def rail(self, net, d, caps, s0=STUB, lead=True):
        L = Lay()
        if not caps:
            up = not is_gnd(net)
            L.line((0, 0), (d * s0, 0))
            L.solid.append(rail_rect(d * s0, 0, net, up))
            return L
        xs, s, low = [], s0, 0
        for r in caps:
            self.used.add(r)
            n = next(q["n"] for q in self.parts[r]["pads"] if q["net"] == net)
            P, far = self.two(r, n, 0, 1, symbols=False)
            s = self.slide(L, P, d, s)
            L.add(P, d * s, 0)
            xs.append(d * s)
            low = max(low, far[1])
        mid = sorted(xs)[(len(xs) - 1) // 2]
        gnd = self.other(caps[0], next(q["n"] for q in self.parts[caps[0]]["pads"] if q["net"] == net))[1]
        L.solid += [rail_rect(mid, 0, net, True), rail_rect(mid, low, gnd, False)]
        L.line((0 if lead else xs[0], 0), (xs[-1], 0))
        L.line((xs[0], low), (xs[-1], low))
        return L

    # 3-4. 넷 하나의 가지: 원점에서 방향 d 로 뻗는 줄기에 부품을 매단 조각
    def grow(self, net, d, src, seen=(), given=None, frm=()):
        L, seen = Lay(), set(seen) | {net}
        parts = self.take(net, src, seen) if given is None else given
        mine = {r for r, _, _ in parts}
        others = [(r, n) for r, n in self.on[net] if r in self.isan and r != src]
        open_ = bool(others) or any(r not in mine and r not in self.isan and r not in frm for r, _ in self.on[net])
        shunt, series = [], []
        for r, n, o in parts:
            led = "LED" in (self.comp[r]["lib_id"] + self.comp[r].get("value", "")).upper()
            if o and (not self.power(o) or re.match(r"^(L|FB|F)\d|^D\d", r) and not is_gnd(o) and not led):
                series.append((r, n, o))
            else:
                shunt.append((r, n, o))
        if len(series) > 1 or others:  # 신호가 따로 이어지는 마디의 바이어스 인덕터는 전원 쪽으로 세움(레귤레이터 출력은 가로)
            up = [t for t in series if self.power(t[2]) and not self.caps.get((src, t[2])) and self.kind.get(src) != "reg"]
            series, shunt = [t for t in series if t not in up], shunt + up
        w = len(net) * LABEL_CHAR
        s0 = STUB
        if series or not open_:
            L.solid.append(self.label(net, d * S, 0, d))
        nodes = []  # 줄기에서 갈라진 자리 [mm]
        ups = [t for t in shunt if t[2] and not is_gnd(t[2]) or self.parts[t[0]]["npads"] == 1]
        both = len(ups) == 1 and len(shunt) == 2 and not series and not open_  # 분압: 위아래로 같은 자리
        for r, n, o in [t for t in shunt if t not in ups] + ups:
            v = -1 if (r, n, o) in ups else 1
            P, _ = self.two(r, n, 0, v)
            P = Lay().add(P, 0, v * STUB)
            P.line((0, 0), (0, v * STUB))
            s = s0
            while L.cross(P, d * s, 0) is None or not both and any(abs(s - q) < 4 * S - 0.01 for q in nodes):
                s = r2(s + S)
                if s > 200:
                    break
            nodes.append(s)
            L.add(Lay().add(P, d * s, 0))
        end = max(nodes or [0.0])
        groups = defaultdict(list)
        for t in series:
            groups[t[2]].append(t)
        order = sorted(groups, key=lambda o: (-self.weight(o, seen) - (3 if self.power(o) else 0), natkey(groups[o][0][0])))
        for i, o in enumerate(order):
            P = self.serial(groups[o], o, d, src, seen)
            if i == 0:
                s = self.slide(L, P, d, max(end + STUB if nodes else 0, r2(math.ceil((S + w) / S - 1e-6) * S)))
                end = max(end, s)
                L.add(P, d * s, 0)
                continue
            # 둘째 갈래부터는 줄기에서 아래나 위로 내려 새 줄에 놓음
            P.line((-d * STUB, 0), (0, 0))
            best = None
            for c, k, j in CANDS:
                if abs(k) < 6 or best and c >= best[0]:
                    continue
                x, y = r2(STUB + j * S), k * S
                if any(abs(x - q) < S for q in nodes) or x > end + 60:
                    continue
                q = Lay().add(P, d * (x + STUB), y)
                q.line((d * x, 0), (d * x, y))
                if L.cross(q) == 0:
                    best = (c, x, q)
            if best:
                L.add(best[2])
                nodes.append(best[1])
                end = max(end, best[1])
            else:
                L.add(P, d * (end + STUB), r2(L.box()[3] + 10 * S))
        if end:
            L.line((0, 0), (d * end, 0))
        if open_ and not series:
            s = end + S if nodes else STUB
            L.line((0, 0), (d * s, 0))
            L.solid.append(self.label(net, d * s, 0, d))
            L.ends.append((net, d * end, 0.0))
        return L

    # 3-5. 직렬 부품(같은 두 넷에 나란한 부품은 아래로 쌓음)과 그 뒤 가지
    def serial(self, group, o, d, src, seen):
        L, y, far = Lay(), 0.0, None
        for r, n, _ in group:
            P, f = self.two(r, n, d, 0, symbols=False)
            while y and L.cross(P, 0, y) is None:
                y = r2(y + S)
            L.add(P, 0, y)
            if y:
                L.line((0, 0), (0, y))
                L.line((far[0], 0), (far[0], y))
            else:
                far = f
            y = r2(y + 7 * S)
        if self.power(o):
            caps = self.caps.pop((src, o), []) if src else []
            Q = self.rail(o, d, caps[:5], 4 * S if caps else STUB)
            if caps[5:]:
                self.caps[src, o] = caps[5:]
        elif o in seen:
            Q = Lay()
            Q.solid.append(self.label(o, d * STUB, 0, d))
            Q.line((0, 0), (d * STUB, 0))
        else:
            Q = self.grow(o, d, src, seen, frm=[t[0] for t in group])
        s = self.slide(L, Q, d, abs(far[0]))
        L.line(far, (d * s, 0))
        return L.add(Q, d * s, 0)

    # 3-6. 차동쌍: 두 넷 a(위), b(아래) 를 나란한 두 줄로. 사이에 걸친 부품은 두 줄 사이 세로
    def bridges(self, a, b):
        return [r for r, n in self.on[a] if r not in self.used and r not in self.isan and self.parts[r]["npads"] == 2 and self.other(r, n)[1] == b]

    def centre(self, a, b):
        """두 줄 a, b 에서 같은 신호 넷(공통 모드 전압, 가운데 탭)으로 모이는 같은 종류의 부품 짝 [(a 쪽 ref, b 쪽 ref, 그 넷)] 을 돌려주는 함수"""
        two = lambda m: [(r, self.other(r, n)[1]) for r, n in sorted(self.on[m], key=lambda t: natkey(t[0])) if r not in self.used and r not in self.isan and self.parts[r]["npads"] == 2]
        out = []
        for r, x in two(a):
            q = next((q for q, y in two(b) if x and y == x and q[0] == r[0] and x not in (a, b) and not self.power(x) and q not in {t[1] for t in out}), None)
            if q:
                out.append((r, q, x))
        return out

    def is_pair(self, a, b, src, depth=0):
        if a == b or self.power(a) or self.power(b) or depth > 6:
            return False
        # 사이에 걸친 부품이 있고 나머지 모양이 대칭이면 쌍(비대칭이면 부트스트랩 커패시터나 루프 필터 저항)
        kinds = lambda m: sorted(re.match(r"[A-Z]*", r)[0] for r, _ in self.on[m] if r not in self.isan)
        if self.bridges(a, b):
            return kinds(a) == kinds(b)
        free = lambda m: [(r, n) for r, n in self.on[m] if r not in self.used and r not in self.isan and self.parts[r]["npads"] == 2 and (depth or self.other(r, n)[1] not in self.signets[src])]
        if not free(a) or not free(b):
            return False
        if mate(a) == b:
            return True
        go = [[(r, self.other(r, n)[1]) for r, n in free(m) if self.other(r, n)[1] and not self.power(self.other(r, n)[1])] for m in (a, b)]
        return all(len(g) == 1 for g in go) and go[0][0][0][0] == go[1][0][0][0] and self.is_pair(go[0][0][1], go[1][0][1], src, depth + 1)

    def pair(self, a, b, d, src):
        L, H, s, seen = Lay(), PAIR_H, 0.0, set()
        while True:
            top = not seen
            seen |= {a, b}
            far_ic = not top and any(r in self.isan and r != src and r not in self.used and not self.joins(r, src, m) for m in (a, b) for r, _ in self.on[m])  # 다른 IC 핀에 닿은 줄의 부품은 그 IC 가 끌고 감
            br, mid = ([], []) if far_ic else (self.bridges(a, b), self.centre(a, b))
            self.used |= set(br) | {r for t in mid for r in t[:2]}
            ta, tb = (self.take(m, src, {m}) if top else self.take(m, None, seen) for m in (a, b))
            w = max(len(a), len(b)) * LABEL_CHAR
            L.solid += [self.label(a, d * (s + S), 0, d), self.label(b, d * (s + S), H, d)]
            nodes, sig = [], []
            if mid and not any(o and not self.power(o) for _, _, o in ta + tb):  # 더 이어지는 부품이 없으면 두 줄 끝에서 가운데 넷으로 모음
                shut, mid = mid[0], mid[1:]
            else:
                shut = None
            mids = {q: v for t in mid for q, v in ((t[0], -1), (t[1], 1))}
            for t, y, v in [(t, 0.0, -1) for t in ta] + [(t, H, 1) for t in tb] + [((r, self.at(r, m)[0], x), y, v) for p, q, x in mid for r, m, y, v in ((p, a, 0.0, -1), (q, b, H, 1))] + [((r, None, None), None, 0) for r in br]:
                r, n, o = t
                if v and o and not self.power(o) and r not in mids:
                    sig.append((t, v))
                    continue
                if v:
                    if r not in mids:  # 전원으로 가는 부품은 위 줄 위에, GND 로 가는 부품은 아래 줄 아래에(다른 줄을 곧게 가로지름)
                        v = 1 if not o or is_gnd(o) else -1
                    P, f = self.two(r, n, 0, v)
                    P = Lay().add(P, 0, (H if v > 0 else 0) + v * STUB)
                    P.line((0, y), (0, (H if v > 0 else 0) + v * STUB))
                    if r in mids:
                        Q = Lay()
                        Q.line((0, 0), (d * S, 0))
                        Q.solid.append(self.label(o, d * S, 0, d))
                        P.add(self.grow(o, d, src, seen, None, [r]) if v > 0 else Q, 0, r2((H if v > 0 else 0) + v * STUB + f[1]))
                else:
                    n = self.at(r, a)[0]
                    P, f = self.two(r, n, 0, 1)
                    top = r2(round((H - f[1]) / 2 / S) * S)
                    P = Lay().add(P, 0, top)
                    P.line((0, 0), (0, top))
                    P.line((0, r2(top + f[1])), (0, H))
                q = s + STUB
                while L.cross(P, d * q, 0) is None and q < s + 200:
                    q = r2(q + S)
                L.add(P, d * q, 0)
                nodes.append(q)
            end = max(nodes or [s])
            sa, sb = [t for t, v in sig if v < 0], [t for t, v in sig if v > 0]
            go = max(end + STUB if nodes else 0, r2(s + math.ceil((S + w) / S - 1e-6) * S))
            fa, fb = {t[2] for t in sa}, {t[2] for t in sb}
            if len(sa) == len(sb) and len(fa) == len(fb) == 1 and fa != fb and not (fa | fb) & seen:
                P, far = Lay(), 0.0
                for row, y, v in ((sa, 0.0, -1), (sb, H, 1)):
                    dy = 0.0
                    for r, n, _ in row:  # 나란한 부품은 두 줄 바깥쪽으로 쌓음
                        Q, f = self.two(r, n, d, 0)
                        while dy and P.cross(Q, 0, y + v * dy) is None:
                            dy = r2(dy + S)
                        P.add(Q, 0, y + v * dy)
                        if dy:
                            P.line((0, y), (0, y + v * dy))
                            P.line((f[0], y), (f[0], y + v * dy))
                        dy, far = r2(dy + 7 * S), max(far, abs(f[0]))
                q = self.slide(L, P, d, go)
                L.add(P, d * q, 0)
                L.line((d * s, 0), (d * q, 0))
                L.line((d * s, H), (d * q, H))
                s, a, b = r2(q + far), sa[0][2], sb[0][2]
                continue
            if shut:
                p, q, x = shut
                P, f = self.two(p, self.at(p, a)[0], d, 0)
                P.add(self.two(q, self.at(q, b)[0], d, 0)[0], 0, H)
                P.line((f[0], 0), (f[0], H))
                P.line((f[0], r2(round(H / 2 / S) * S)), (f[0] + d * S, r2(round(H / 2 / S) * S)))
                P.add(self.grow(x, d, src, seen, None, [p, q]), f[0], r2(round(H / 2 / S) * S))
                at = self.slide(L, P, d, go)
                L.add(P, d * at, 0)
                L.line((d * s, 0), (d * at, 0))
                L.line((d * s, H), (d * at, H))
                return L
            L.line((d * s, 0), (d * end, 0))
            L.line((d * s, H), (d * end, H))
            for net, rest, y, v in ((a, sa, 0.0, -1), (b, sb, H, 1)):  # 짝이 안 맞는 나머지는 줄마다 따로 이어 감
                P = self.grow(net, d, src, seen, rest, [r for r, _ in self.on[net] if r in self.used])
                for k in range(40):
                    if L.cross(P, d * end, y + v * k * S) is not None:
                        break
                L.add(P, d * end, y + v * k * S)
                if k:
                    L.line((d * end, y), (d * end, y + v * k * S))
            return L

    # 3-7. 다른 앵커 r 을 src 블록에 이어 붙일 수 있는지
    def joins(self, r, src, net):
        if r in self.used or r in self.hubs or self.sheet.get(r) != self.sheet.get(src):
            return False
        reach = self.signets[src]
        own = self.signets[r]
        ext = [m for m in own if m not in reach and any(q in self.isan and q not in (r, src) for q, _ in self.on[m])]
        if src in self.hubs and r.startswith("J"):
            return False
        if not ext and self.parts[r]["npads"] <= 10 and own & self.near_nets(src):
            return True
        if src in self.hubs:
            return False
        return len({q for q, _ in self.on[net] if q in self.isan} - {src, r}) == 0

    def near_nets(self, r):  # 앵커의 신호 넷과 2핀 부품 하나를 건넌 넷
        return self.signets[r] | {self.other(q, n)[1] for m in self.signets[r] for q, n in self.on[m] if q not in self.isan and self.parts[q]["npads"] == 2}

    def snap(self):
        return set(self.used), {k: list(v) for k, v in self.loops.items()}, {k: list(v) for k, v in self.caps.items()}

    def back(self, st):
        self.used, self.caps = set(st[0]), {k: list(v) for k, v in st[2].items()}
        self.loops = defaultdict(list, {k: list(v) for k, v in st[1].items()})

    def fits(self, *boxes):
        b = bbox(boxes)
        return b[2] - b[0] <= self.size[0] and b[3] - b[1] <= self.size[1]

    def side_of(self, r, nets, d):
        """앵커 r 을 넷 nets 가 들어오는 쪽(방향 d 로 뻗은 줄기의 끝)을 보게 놓을 때 반전 여부와 그쪽 핀 [(핀, x, y, 넷)] 을 돌려주는 함수, 그쪽 핀이 없으면 None"""
        best = None
        for m in (False, True):
            ps = [(p[0], p[1], p[2], self.net[r, p[0]]) for p in pins_at(self.pins[r], 0, m) if self.net.get((r, p[0])) in nets and p[3] == -d]
            if ps and (best is None or len(ps) > len(best[1])):
                best = (m, ps)
        return best

    def attach_one(self, T, d, src, x0):
        """가지 T 의 끝마다 이어 붙일 수 있는 앵커를 그 줄에 맞춰 놓는 함수. x0 = 가지가 시작하는 자리(폭 계산용)"""
        for net, x, y in list(T.ends):
            for r in sorted({q for q, _ in self.on[net] if q in self.isan and q != src}, key=lambda q: (self.parts[q]["npads"], natkey(q))):
                if not self.joins(r, src, net):
                    continue
                f = self.side_of(r, {net}, d)
                if not f:
                    if self.attach_down(T, d, src, x0, net, x, y, r):
                        break
                    continue
                st = self.snap()
                C = self.compose(r, f[0], {net}, x0 + abs(x), d)
                px, py = f[1][0][1:3]
                T.swap([self.end_label(net, x, y, d)])
                s = self.slide(T, Lay().add(C, x - px, y - py), d, max(4 * S, r2(math.ceil((len(net) * LABEL_CHAR + S) / S) * S)), 120)
                nb = [(b[0] + x - px + d * s, b[1] + y - py, b[2] + x - px + d * s, b[3] + y - py) for b in [C.box()]]
                if not self.fits(T.box(), *nb, (min(0, -d * x0), 0, max(0, -d * x0), 0)):
                    self.back(st)
                    T.swap([], [self.end_label(net, x, y, d)])
                    continue
                T.solid.append(self.label(net, x + d * S, y, d))
                T.add(C, x - px + d * s, y - py)
                T.line((x, y), (x + d * s, y))
                T.ends = [e for e in T.ends if e != (net, x, y)]
                break

    def attach_down(self, T, d, src, x0, net, x, y, r):
        """들어오는 핀이 위나 아래로 난 앵커(트랜지스터의 드레인)를 가지 끝에서 꺾어 붙이는 함수. 붙였으면 True"""
        p = next((p for p in pins_at(self.pins[r], 0) if self.net.get((r, p[0])) == net and p[4]), None)
        if not p:
            return False
        st = self.snap()
        C = self.compose(r, False, {net}, x0 + abs(x), d)
        T.swap([self.end_label(net, x, y, d)])
        lab = self.label(net, x + d * S, y, d)
        for i in range(60):
            for j in (1, 2, 4, 6, 8, 12):
                tx, ty = r2(x + d * (abs(lab[2] - lab[0]) + S * (1 + i))), r2(y - p[4] * j * S)
                tx = r2(round(tx / S) * S)
                Q = Lay().add(C, tx - p[1], ty - p[2])
                Q.line((x + d * 3 * S, y), (tx, y), (tx, ty))  # 가지 줄기는 이름표 시작(2S)까지 와 있음
                Q.solid.append(lab)
                if T.cross(Q) == 0:
                    if self.fits(T.box(), Q.box(), (min(0, -d * x0), 0, max(0, -d * x0), 0)):
                        T.add(Q).line((x, y), (x + d * 3 * S, y))
                        T.ends = [e for e in T.ends if e != (net, x, y)]
                        return True
                    break
        self.back(st)
        T.swap([], [self.end_label(net, x, y, d)])
        return False

    def end_label(self, net, x, y, d):  # grow 가 열린 끝에 둔 이름표 상자
        return next((b for s in (S, STUB) for b in [self.label(net, x + d * s, y, d)]), None)

    # 3-8. 앵커 하나와 둘레 전부. entry = 이미 다른 블록에서 들어온 넷, used_w = 앞쪽이 차지한 폭
    def compose(self, X, mirror=False, entry=(), used_w=0.0, d_in=None):
        self.used.add(X)
        pa = pins_at(self.pins[X], 0, mirror)
        L = Lay()
        L.items[X] = (0.0, 0.0, 0, mirror)
        body = body_rect(pa, self.boxes.get(X), 0, mirror)
        ref, val = self.text(X)
        L.solid.append(body)
        sp = field_spots(ref, val, pa, body)
        L.solid += [text_rect(t, *sp[k]) for k, t in (("Reference", ref), ("Value", val)) if t]
        net = lambda p: self.net.get((X, p[0]))
        inn = -(d_in or 0)  # 이미 들어온 넷은 그쪽 변의 핀이 받고, 다른 변의 같은 넷 핀에는 이름표
        L.solid += [span(p[1] - 0.9 * (p[3] == 0), p[2] - 0.9 * (p[4] == 0), p[1] + p[3] * S + 0.9 * (p[3] == 0), p[2] + p[4] * S + 0.9 * (p[4] == 0))
                    for p in pa if not net(p) and "%s:%s" % (X, p[0]) in self.nc]
        gate = [span(p[1], p[2] - 0.6, p[1] + p[3] * 8 * S, p[2] + 0.6) for p in pa if p[3] == inn and net(p) in entry]  # 들어오는 선 자리(끝에 지움)
        L.solid += gate
        done_nets, trees, rails = set(), [], []
        for d in (1, -1):
            done_nets = done_nets | set(entry) if d == inn else done_nets - set(entry)
            col = sorted((p for p in pa if p[3] == d and net(p)), key=lambda p: (p[2], p[1]))
            sig = [p for i, p in enumerate(col) if not self.power(net(p)) and net(p) not in {net(q) for q in col[:i]}]
            i = 0
            while i < len(sig):
                p = sig[i]
                n = net(p)
                i += 1
                if n in done_nets:
                    if d != inn or n not in entry:  # 반대쪽 변에서 이미 편 넷은 이 핀에 이름표만
                        L.solid.append(self.label(n, p[1] + d * STUB, p[2], d))
                    continue
                q = sig[i] if i < len(sig) else None
                if q and net(q) not in done_nets and net(q) != n and q[2] - p[2] <= 3 * G + 1e-6 and self.is_pair(n, net(q), X):
                    trees.append([p, d, self.pair(n, net(q), d, X), q])
                    done_nets |= {n, net(q)}
                    i += 1
                    continue
                done_nets.add(n)
                trees.append([p, d, self.grow(n, d, X), None])
            last = None
            for p in col:
                n = net(p)
                if not self.power(n):
                    last = None
                    continue
                if last and net(last) == n and p[2] - last[2] <= 2 * G + 1e-6:  # 이웃한 같은 전원 핀은 심볼 하나로 묶임
                    last = p
                    continue
                last = p
                caps = self.caps.get((X, n), [])
                caps = self.caps.pop((X, n)) if caps and len(caps) <= 5 and not is_gnd(n) else []
                rails.append([p, d, self.rail(n, d, caps), None])
        done_nets -= set(entry)
        for p in sorted((p for p in pa if p[4] and net(p) and not self.power(net(p))), key=lambda p: -abs(p[1])):  # 위아래로 난 신호 핀: 꺾어서 옆으로
            if net(p) not in done_nets:
                done_nets.add(net(p))
                d = 1 if p[1] >= (body[0] + body[2]) / 2 else -1
                trees.append([p, d, self.grow(net(p), d, X), None])
        self.vertical_power(L, pa, net)
        # 가지 끝의 앵커: 한 가지로만 이어지면 그 줄에 바로, 여러 가지가 모이면 가지들 뒤에
        many = defaultdict(set)
        for i, (p, d, T, q) in enumerate(trees):
            for n, x, y in T.ends:
                for r in {r for r, _ in self.on[n] if r in self.isan and r != X}:
                    if self.joins(r, X, n):
                        many[r, d].add(n)
        many = {k: v for k, v in many.items() if len((self.side_of(k[0], v, k[1]) or (0, ()))[1]) > 1}
        held = {r for r, _ in many}
        hold = held - self.used
        self.used |= hold
        w = body[2] - body[0]
        for t in trees:
            self.attach_one(t[2], t[1], X, used_w + w)
        self.used -= hold
        self.stack(L, X, [t for t in trees if t[0][3]] + rails)
        self.stack(L, X, [t for t in trees if t[0][4]])
        for (r, d), nets in sorted(many.items(), key=lambda t: -len(t[1])):
            if r not in self.used:
                self.attach_many(L, r, d, nets, used_w)
        for r in self.loops.pop(X, []):
            self.near(L, r, pa, X)
        for (a, n) in [k for k in self.caps if k[0] == X]:
            self.bank(L, X, n, self.caps.pop((a, n)))
        L.swap(gate)
        return L

    def vertical_power(self, L, pa, net):
        """위아래로 난 전원 핀의 심볼 자리를 잡는 함수. 이웃한 같은 넷은 하나로, 다른 넷 심볼과 겹치면 선을 늘림"""
        for v in (-1, 1):
            last = None
            for p in sorted((p for p in pa if p[4] == v), key=lambda p: p[1]):
                n = net(p)
                if not n or not self.power(n):
                    last = None
                    continue
                if last and net(last) == n and p[1] - last[1] <= 2 * G + 1e-6:
                    L.line((last[1], last[2]), (p[1], p[2]))
                    last = p
                    continue
                last = p
                for k in range(8):
                    P = Lay()
                    y = p[2] + v * STUB * (k + 1)
                    P.line((p[1], p[2]), (p[1], y))
                    P.solid.append(rail_rect(p[1], y, n, v < 0))
                    if L.cross(P) is not None or k == 7:
                        L.add(P)
                        break

    # 3-9. 핀마다 가지를 놓을 줄 고르기: 위에서, 아래에서, 가운데서부터 세 순서로 놓아 보고 가장 작은 것
    def stack(self, L, X, trees):
        if not trees:
            return
        self.top = X
        flat = lambda P: (tuple(P.solid), tuple(P.wire), tuple(P.items.items()), tuple(P.ends))
        key0 = (X, flat(L), tuple((t[0], t[1], t[3], flat(t[2])) for t in trees))
        if key0 not in self.memo:
            self.memo[key0] = self.order(L, X, trees)
        T = self.memo[key0]
        L.items, L.solid, L.wire, L.ends, L.key = dict(T.items), list(T.solid), list(T.wire), list(T.ends), None

    def order(self, L, X, trees):
        best, bad = None, []
        mid = sorted(t[0][2] for t in trees)[len(trees) // 2]
        simple = lambda t: len(t[2].items) == 0  # 이름표만 있는 핀 먼저, 그다음 전원 심볼만 있는 핀
        first = set()  # 앞선 순서에서 자리를 못 찾은 핀은 맨 먼저 놓아 봄
        keys = (lambda t: t[0][2], lambda t: -t[0][2], lambda t: abs(t[0][2] - mid))
        for i in range(9):
            if i >= 3:
                more = first | set(best[2] if i == 3 else bad)
                if best[0] < 500 or i == 6 and more == first:  # 순서가 앞과 같으면 결과도 같음
                    break
                first = more
            key = keys[i % 3]
            T, cost, bad = Lay().add(L), 0.0, []
            for d in (1, -1):
                todo = sorted((t for t in trees if t[1] == d), key=lambda t: (not simple(t), t[0] not in first, self.power(self.net[X, t[0][0]]) if simple(t) else 0, key(t)))
                while todo:
                    t = todo.pop(0)
                    c = self.put(T, t, [v[2] for u in todo if not simple(u) for v in (u[0], u[3]) if v])
                    cost += c
                    if c >= 500:
                        bad.append(t[0])
            b = T.box()
            cost += 0.5 * (b[3] - b[1]) + 0.2 * (b[2] - b[0])
            if best is None or cost < best[0]:
                best = (cost, T, bad)
        return best[1]

    def put(self, L, t, wait):
        """가지 하나를 가장 싼 자리에 더하고 비용을 돌려주는 함수. wait = 아직 안 놓은 같은 변 핀들의 y (꺾는 자리를 그만큼 비워 둠)"""
        p, d, P, q = t
        px, py = p[1], p[2]
        memo = {}

        def seg(*a):  # 곧은 선 하나가 가로지르는 선 수, 못 지나가면 99
            if a not in memo:
                W = Lay()
                W.line(a[:2], a[2:])
                n = L.cross(W)
                memo[a] = 99 if n is None else n
            return memo[a]

        def way(*pts):
            n = 0
            for a, b in zip(pts, pts[1:]):
                n += seg(*a, *b) if a != b else 0
                if n > 9:
                    return 99
            return n

        def routes(x, y, k, j):  # 핀에서 조각 시작점 (x, y) 까지의 선 후보
            if p[4]:  # 위아래로 난 핀: 세로로 나가서 꺾음
                if k * p[4] >= 2:
                    yield [((px, py), (px, y), (x, y))]
            elif q:  # 쌍은 두 핀에서 각각 꺾음
                for g in range(2 + 2 * sum(1 for u in wait if min(py, y) < u < max(q[2], y + PAIR_H)), j):
                    a, b = r2(px + d * g * S), r2(px + d * (g + 1) * S)
                    if seg(px, py, a, py) > 9 or seg(px, q[2], a, q[2]) > 9:
                        return
                    u, v = (a, b) if y + PAIR_H < q[2] else (b, a) if y > py else (a, a)  # 둘 다 위로, 둘 다 아래로, 벌어짐
                    yield [((px, py), (u, py), (u, y), (x, y)), ((px, q[2]), (v, q[2]), (v, r2(y + PAIR_H)), (x, r2(y + PAIR_H)))]
            elif k == 0:
                yield [((px, py), (x, y))]
            else:
                for g in range(2 + 2 * sum(1 for u in wait if min(py, y) < u < max(py, y)), j + 1):
                    jx = r2(px + d * g * S)
                    if seg(px, py, jx, py) > 9:  # 여기서 막히면 더 멀리도 막힘
                        return
                    yield [((px, py), (jx, py), (jx, y), (x, y))]
        door = Lay()  # 아직 안 놓은 핀이 나갈 자리
        door.solid = [span(px, u - 0.6, px + d * (4 + 2 * len(wait)) * S, u + 0.6) for u in wait]
        net = self.net[self.top, p[0]]
        if not P.items and p[3] and self.power(net):  # 심볼만 있는 전원 핀: 곧은 선 끝에 세우고, 막히면 거꾸로 세움
            for up in (not is_gnd(net), is_gnd(net)):
                for j in range(20):
                    x = r2(px + d * j * S)
                    Q = Lay()
                    Q.line((0, 0), (d * STUB, 0))
                    Q.solid.append(rail_rect(d * STUB, 0, net, up))
                    if L.cross(Q, x, py) == 0 and way((px, py), (x, py)) == 0 and door.cross(Q, x, py) is not None:
                        L.add(Q, x, py).line((px, py), (x, py))
                        return 0.6 * j
        met = {}  # 자리 → 가로지르는 선 수(겹치면 99). 세 번 훑는 동안 다시 셈하지 않게
        for free in (0, 1, 3):  # 다른 선을 가로지르지 않는 자리가 먼저
            for c, k, j in CANDS:
                if c > 110:
                    break
                if k and p[3] and self.power(net):  # 커패시터를 매단 전원 줄은 핀과 같은 높이에만(schstyle 이 곧은 선으로만 이음)
                    continue
                x, y = r2(px + d * j * S), r2(py + k * S)
                if (k, j) not in met:
                    n = None if k and any(abs(y - u) < 0.1 for u in wait) or door.cross(P, x, y) is None else L.cross(P, x, y)
                    met[k, j] = 99 if n is None else n
                n = met[k, j]
                if n > free:
                    continue
                for rt in routes(x, y, k, j):
                    if n + sum(way(*w) for w in rt) <= free:
                        L.add(P, x, y)
                        for w in rt:
                            L.line(*w)
                        return c + 10 * free
        if p[3] and self.power(net):  # 핀에는 심볼만, 커패시터 줄은 따로
            c = self.put(L, [p, d, self.rail(net, d, []), None], wait) if P.items else 500
            if P.items:
                self.drop(L, P)
            return c + 300
        b = L.box()  # 자리를 못 찾으면 아래쪽 빈 곳(선 대신 이름표로 이어짐)
        L.add(P, px + d * 10 * S, r2(math.ceil((b[3] - P.box()[1]) / S + 2) * S))
        return 500

    def attach_many(self, L, r, d, nets, used_w):
        """여러 가지가 모이는 앵커 r 을 가지들 뒤에 놓는 함수"""
        ends = [e for e in L.ends if e[0] in nets]
        f = self.side_of(r, nets, d)
        if len(ends) < 2 or not f:
            return
        st = self.snap()
        b0 = L.box()
        C = self.compose(r, f[0], set(nets), used_w + max(abs(e[1]) for e in ends), d)
        rows = {n: y for n, _, y in ends}
        bare = [n for n, ex, _ in ends if len({q for q, _ in self.on[n] if q in L.items}) < 2]  # 부품 없이 바로 이어지는 넷은 선 대신 이름표 둘이 들어갈 수 있게 띄움
        C.solid += [self.label(n, a - d * STUB, b, -d) for _, a, b, n in f[1]]
        off = sorted(rows[n] - y for _, _, y, n in f[1] if n in rows)
        y = off[len(off) // 2]
        cb = C.box()
        x = max(d * e[1] for e in ends) + STUB * (len(ends) + 1) + max([math.ceil(len(n) * LABEL_CHAR / S) * S for n in bare] or [0])
        px = f[1][0][1]
        ok = None
        for i in range(160):
            for j in (0, 1, -1, 2, -2, 3, -3, 4, -4, 6, -6, 8, -8):
                if L.cross(C, r2(d * (x + i * S) - px), r2(y + j * S)) is not None:
                    ok = (r2(d * (x + i * S) - px), r2(y + j * S))
                    break
            if ok:
                break
        if not ok or not self.fits(b0, (cb[0] + ok[0], cb[1] + ok[1], cb[2] + ok[0], cb[3] + ok[1]), (min(0, -d * used_w), 0, max(0, -d * used_w), 0)):
            self.back(st)
            return
        L.swap([self.label(n, ex + d * k, ey, d) for n, ex, ey in ends for k in (S, STUB)])
        L.add(C, *ok)
        L.ends = [e for e in L.ends if e not in ends]
        for i, (n, ex, ey) in enumerate(ends):  # 선 자리 어림(실제 선은 schstyle 이 그음)
            t = next(((ok[0] + a, ok[1] + b) for _, a, b, m in f[1] if m == n), None)
            if t:
                jx = r2(t[0] - d * STUB * (i + 1))
                L.solid.append(self.label(n, ex + d * S, ey, d))
                L.line((ex, ey), (jx, ey), (jx, t[1]), t)

    # 3-10. 두 넷이 모두 앵커 핀에 닿는 부품(피드백, 부트스트랩): 두 핀에서 가장 가깝고 선이 덜 엇갈리는 빈자리.
    #       두 핀이 앵커의 마주 보는 변에 있으면(증폭기 피드백) 앵커 위나 아래에 가로로
    def near(self, L, r, pa, X):
        (n, a), (m, b) = [(q["n"], q["net"]) for q in self.parts[r]["pads"]]
        side = {k: {p[3] for p in pa if self.net.get((X, p[0])) == k} for k in (a, b)}
        ways = ((1, 0) if side[a] == {-1} else (-1, 0),) if {-1, 1} == side[a] | side[b] and len(side[a]) == len(side[b]) == 1 else ((0, 1), (0, -1), (1, 0), (-1, 0))
        # 선이 닿을 수 있는 자리: 이미 놓은 같은 넷 핀에서 바깥으로 조금 나간 점
        tip = {k: [(x + p[1] + p[3] * i * S, y + p[2] + p[4] * i * S) for q, (x, y, t, f) in L.items.items() for p in pins_at(self.pins[q], t, f) if self.net.get((q, p[0])) == k for i in (1, 2, 3)] for k in (a, b)}
        cands = []
        x0, y0, x1, y1 = bbox([(p[1], p[2], p[1], p[2]) for p in pa if self.net.get((X, p[0])) in (a, b)] or [(0, 0, 0, 0)])
        dist = lambda k, x, y: min((abs(x - u) + abs(y - v) for u, v in tip[k]), default=0)
        for d in ways:
            P, far = self.two(r, n, *d)
            w = P.box()
            wide = Lay().add(P)
            wide.solid.append((w[0] - 0.6, min(0, far[1]) - S, w[2] + 0.6, max(0, far[1]) + S) if d[1] else (min(0, far[0]) - S, -0.6, max(0, far[0]) + S, 0.6))
            if d[0]:  # 선을 못 이으면 이름표가 앉을 자리
                wide.solid += [self.label(a, -d[0] * S, 0, -d[0]), self.label(b, far[0] + d[0] * S, 0, d[0])]
            over = (x0 + STUB, x1 - STUB) if len(ways) == 1 else (x0 - 45, x1 + 45)  # 마주 보는 두 핀이면 몸체 폭 안
            for i in range(math.floor(over[0] / S), math.ceil(over[1] / S)):
                if len(ways) == 1 and not over[0] <= i * S + far[0] / 2 <= over[1]:
                    continue
                for j in range(math.floor((y0 - 45) / S), math.ceil((y1 + 45) / S)):
                    x, y = i * S, j * S
                    u, v = dist(a, x, y), dist(b, x + far[0], y + far[1])
                    cands.append((u + v + 0.6 * abs(u - v), len(cands), x, y, P, wide, far))

        def way(k, x, y):  # 부품 핀 (x, y) 에서 넷 k 까지 가로로 가다 한 번 꺾은 선이 가로지르는 선 수, 길이 막히면 None
            out = []
            for u, v in sorted(tip[k], key=lambda t: abs(t[0] - x) + abs(t[1] - y))[:12]:
                W = Lay()
                W.line((x, y), (u, y), (u, v + S * ((y > v) - (y < v))))  # 닿을 선 바로 앞까지
                n = L.cross(W)
                out += [n] if n is not None else []
            return min(out, default=None)
        best = None
        for c, _, x, y, P, wide, far in sorted(cands, key=lambda t: t[:2]):
            if best and c >= best[0]:
                break
            if L.cross(wide, x, y) != 0:
                continue
            k = [way(a, x, y), way(b, x + far[0], y + far[1])]
            c += 60 * k.count(None) + 10 * sum(v or 0 for v in k)  # [mm] 막힌 길 하나는 60, 다른 선 하나를 가로지르면 10 만큼 먼 것으로 봄 (임의 값)
            if best is None or c < best[0]:
                best = (c, x, y, P)
        L.add(best[3], best[1], best[2]) if best else L.add(self.two(r, n, 0, 1)[0], 0, L.box()[3] + 10)

    # 3-11. 디커플링 줄: 위 전원 선, 아래 GND 선. 블록 상자를 가장 덜 키우는 자리
    def bank(self, L, X, net, caps):
        at = next(((p[1], p[2]) for p in pins_at(self.pins[X], 0, L.items[X][3]) if self.net.get((X, p[0])) == net), (0, 0))
        for i in range(0, len(caps), 8):
            self.drop(L, self.rail(net, 1, caps[i:i + 8], 0.0, lead=False), *at)

    def drop(self, L, P, cx=0.0, cy=0.0):
        """조각 P 를 (cx, cy) 가까이에서 블록 상자를 가장 덜 키우는 빈자리에 놓는 함수"""
        b, p, c = L.box(), P.box(), []
        for x in range(math.floor((b[0] - p[2] - G) / G), math.ceil((b[2] - p[0] + G) / G) + 1):
            for y in range(math.floor((b[1] - p[3] - G) / G), math.ceil((b[3] - p[1] + G) / G) + 1):
                u, v = x * G, y * G
                n = bbox([b, (p[0] + u, p[1] + v, p[2] + u, p[3] + v)])
                over = max(0, n[2] - n[0] - self.size[0]) + max(0, n[3] - n[1] - self.size[1])
                c.append(((n[2] - n[0]) * (n[3] - n[1]) + 20 * (abs(u + (p[0] + p[2]) / 2 - cx) + abs(v + (p[1] + p[3]) / 2 - cy)) + 1e4 * over, u, v))
        wide = Lay().add(P)
        wide.solid.append((p[0] - S, p[1] - S, p[2] + S, p[3] + S))
        L.add(P, *next(((u, v) for _, u, v in sorted(c) if L.cross(wide, u, v) == 0), (b[0] - p[0], b[3] - p[1] + G)))

    # 3-12. 블록 전부: 뿌리 순서 = 신호 커넥터 → 핀이 많은 IC → 커넥터 → 핀 많은 허브. 남은 2핀 부품은 전원 쪽부터 한 줄씩
    def blocks(self):
        out = []
        few = lambda r: re.match(r"^J\d", r) and len(self.signets[r]) <= 2 and self.kind[r] != "pin"
        # 허브에만 이어지는 작은 부품(크리스털, 플래시가 아닌 2~3선짜리)은 허브가 끌고 가게 맨 뒤로
        tail = lambda r: r not in self.hubs and not r.startswith("J") and self.signets[r] and self.parts[r]["npads"] <= 6 and any(self.joins(r, h, "") for h in self.hubs)
        order = sorted(self.anchors, key=lambda r: (3 if tail(r) else 0 if few(r) and self.signets[r] else 2 if r in self.hubs else 1, -self.parts[r]["npads"], natkey(r)))
        for X in order:
            if X not in self.used:
                self.home = self.sheet.get(X)
                self.size = self.tight.get(self.home, self.wide)
                turn = few(X) and all(p[3] == -1 for p in pins_at(self.pins[X], 0) if self.net.get((X, p[0])) in self.signets[X])  # 신호가 왼쪽에서 오른쪽으로 흐르게
                L = self.compose(X, turn)
                out.append((X, self.kind[X], L))
        rest, M = [], []
        for r in sorted(self.parts, key=natkey):  # 앵커와 이어지지 않는 부품: 전원 쪽 핀에서 시작해 한 줄
            if r in self.used or r in self.isan or self.parts[r]["npads"] != 2:
                continue
            pads = self.parts[r]["pads"]
            n = next((q["n"] for q in pads if q["net"] and self.power(q["net"]) and not is_gnd(q["net"])), pads[0]["n"])
            pw = [q for q in pads if q["net"] and self.power(q["net"])]
            if all(is_gnd(q["net"]) for q in pw) and self.starts(r):
                continue  # 사슬 가운데 부품: 전원 쪽 부품이 먼저 끌고 감
            rest.append((r, n))
        for r, n in rest + [(r, self.parts[r]["pads"][0]["n"]) for r in sorted(self.parts, key=natkey) if r not in self.isan and self.parts[r]["npads"] == 2]:
            if r in self.used:
                continue
            self.used.add(r)
            a, b = self.net.get((r, n)), self.other(r, n)[1]
            L = Lay()
            if a and b and self.power(a) and is_gnd(b) and r.startswith("C"):
                same = [r] + [q for q in self.parts if q not in self.used and q.startswith("C") and self.parts[q]["npads"] == 2 and {t["net"] for t in self.parts[q]["pads"]} == {a, b}]
                L = self.rail(a, 1, same[:8], 0.0, lead=False)
            elif a and b and self.power(a) and is_gnd(b):
                L.add(self.two(r, n, 0, 1)[0])
                L.solid.append(rail_rect(0, 0, a, True))
            else:
                L.add(self.serial([(r, n, b)], b, 1, None, {a}) if b else self.two(r, n, 1, 0)[0])
                if a and self.power(a):
                    self.tip(L, 0, -1, a)
                elif a:
                    L.solid.append(self.label(a, -STUB, 0, -1))
            M.append(L)
        for r in sorted(self.parts, key=natkey):  # 핀 하나짜리와 핀 없는 기호
            if r in self.used or r in self.isan:
                continue
            self.used.add(r)
            L = Lay()
            turn = 180 if any(p[4] == (-1 if is_gnd(n) else 1) for p in pins_at(self.pins[r], 0) for n in [self.net.get((r, p[0]))] if n and self.power(n)) else 0  # 전원 심볼이 위를, GND 가 아래를 보게
            pa = pins_at(self.pins[r], turn)
            b = body_rect(pa, self.boxes.get(r), turn)
            L.items[r] = (0.0, 0.0, turn, False)
            sp = field_spots(*self.text(r), pa, b)
            L.solid += [b] + [text_rect(t, *sp[k]) for k, t in zip(("Reference", "Value"), self.text(r)) if t]
            for p in pa:
                a = self.net.get((r, p[0]))
                if a:
                    x, y = p[1] + p[3] * STUB, p[2] + p[4] * STUB
                    L.solid.append(rail_rect(x, y, a, not is_gnd(a)) if self.power(a) else self.label(a, x, y, p[3] or 1))
            M.append(L)
        if M:  # 남은 조각은 폭 150mm 안에서 줄로 늘어놓아 기타 블록 하나로
            Q, x, y, low = Lay(), 0.0, 0.0, 0.0
            for L in M:
                b = L.box()
                if x and x + b[2] - b[0] > 150:
                    x, y = 0.0, low + G
                Q.add(L, math.ceil((x - b[0]) / S) * S, math.ceil((y - b[1]) / S) * S)
                x += b[2] - b[0] + 2 * G
                low = max(low, y + b[3] - b[1] + S)
            out.append((min(Q.items, key=natkey), "misc", Q))
        return out

    def starts(self, r):  # r 의 사슬 어딘가에 전원 쪽에서 시작할 부품이 있는지
        todo, seen = [r], {r}
        while todo:
            q = todo.pop()
            for p in self.parts[q]["pads"]:
                if p["net"] and self.power(p["net"]) and not is_gnd(p["net"]):
                    return True
                if p["net"] and not self.power(p["net"]):
                    new = [s for s, _ in self.on[p["net"]] if s not in seen and s not in self.isan]
                    seen |= set(new)
                    todo += new
        return False


# 4. 블록 늘어놓기: 왼쪽→오른쪽, 넘치면 다음 줄. 표제란 자리는 피함
def aligner(off):
    """블록 i 의 왼쪽(위) 끝을 v 이상이면서 '격자 배수 + 그 블록의 격자 어긋남'인 가장 작은 값으로 옮기는 함수 (v, i, 축) → 값을 돌려주는 함수.
    off = [(x 어긋남, y 어긋남)] (상자 왼쪽 위 - 격자 칸 경계), None 이면 그대로(크기가 이미 격자 칸 단위)"""
    if off is None:
        return lambda v, i, k: v
    return lambda v, i, k: math.ceil((v - off[i][k]) / G - 1e-9) * G + off[i][k]


def pack(sizes, paper, off=None):
    """블록 크기 [(w, h)] 를 용지에 늘어놓은 왼쪽 위 좌표 목록과 다 들어갔는지를 돌려주는 함수. off 는 aligner 참고"""
    W, H = PAPER[paper]
    x0, y0, x1, y1 = BORDER, BORDER, W - BORDER, H - BORDER
    title = (x1 - TITLE[0], y1 - TITLE[1], x1, y1)
    al = aligner(off)
    x, y, bot, out, ok = x0, y0, y0, [], True
    for i, (w, h) in enumerate(sizes):
        for _ in range(2):
            xa, ya = al(x, i, 0), al(y, i, 1)
            if x > x0 and (xa + w > x1 + 1e-6 or hit((xa, ya, xa + w, ya + h), title)):
                x, y = x0, bot + BLOCK_GAP
                continue
            break
        out.append((xa, ya))
        r = (xa, ya, xa + w, ya + h)
        if r[2] > x1 + 1e-6 or r[3] > y1 + 1e-6 or hit(r, title):
            ok = False
        x, bot = xa + w + BLOCK_GAP, max(bot, ya + h)
    return out, ok


def pack_flow(sizes, paper, gap=BLOCK_GAP, off=None):
    """흐름 순서를 지키는 늘어놓기: 블록마다 '앞 블록 아래(같은 열)', '오른쪽 새 열', '다음 줄' 중 하나를 골라
    용지·표제란 안에 들어가는 배치 중 아래 끝이 가장 높은(같으면 오른쪽 끝이 가장 왼쪽인) 것의 왼쪽 위 좌표 목록과 찾았는지를 돌려주는 함수.
    열의 위 끝은 줄 전체 높이 대신 윗줄 블록 중 그 열 폭에 걸치는 것의 아래 끝 + gap(낮은 블록 밑으로 다음 줄이 올라옴).
    읽는 순서(줄 → 열 → 위에서 아래)가 원래 순서와 같음. off 는 aligner 참고"""
    W, H = PAPER[paper]
    x0, y0, x1, y1 = BORDER, BORDER, W - BORDER, H - BORDER
    title = (x1 - TITLE[0], y1 - TITLE[1], x1, y1)
    n, e = len(sizes), 1e-6
    best, budget = [None, None], [FLOW_STEPS]
    al = aligner(off)

    def sky(rects, x, w):  # 윗줄 블록 중 x~x+w 에 gap 안으로 걸치는 것 아래로 gap 띄운 y
        return max([y0] + [r[3] + gap for r in rects if r[0] < x + w + gap - e and x < r[2] + gap - e])

    def put(i, pos, prev, cur, cx, cr, cy, bottom, right):
        # prev: 앞 줄들 상자, cur: 지금 줄 상자, cx·cr·cy: 지금 열 왼쪽·오른쪽 끝·다음 블록 위
        budget[0] -= 1
        if budget[0] < 0 or best[0] and (bottom, right) >= best[0]:
            return
        if i == n:
            best[0], best[1] = (bottom, right), list(pos)
            return
        w, h = sizes[i]
        xs = [(al(x0, i, 0), None, prev)] if not i else [
            (al(cx, i, 0), cy, prev),             # 같은 열 아래
            (al(cr + gap, i, 0), None, prev),     # 오른쪽 새 열
            (al(x0, i, 0), None, prev + cur)]     # 다음 줄
        for k, (x, top, pv) in enumerate(xs):
            y = al(max(top or y0, sky(pv, x, w)), i, 1)
            r = (x, y, x + w, y + h)
            if r[2] > x1 + e or r[3] > y1 + e or hit(r, title):
                continue
            same = i and k == 0
            put(i + 1, pos + [(x, y)], pv, (cur if pv is prev else []) + [r], cx if same else x,
                max(cr, r[2]) if same else r[2], r[3] + gap, max(bottom, r[3]), max(right, r[2]))
    put(0, [], [], [], x0, x0, y0, y0, x0)
    return (best[1], True) if best[1] else pack(sizes, paper, off)


def pack_fill(sizes, paper, gap):
    """줄 맞춤이 넘칠 때: 블록을 순서대로 가장 위, 그다음 가장 왼쪽 빈자리(다른 블록과 gap 이상)에 채운 왼쪽 위 좌표 목록과 다 들어갔는지를 돌려주는 함수"""
    W, H = PAPER[paper]
    x0, y0, x1, y1 = BORDER, BORDER, W - BORDER, H - BORDER
    title = (x1 - TITLE[0], y1 - TITLE[1], x1, y1)
    placed, out, ok = [], [], True
    for w, h in sizes:
        r = next(((x, y, x + w, y + h) for y in sorted({y0} | {q[3] + gap for q in placed})
                  for x in sorted({x0} | {q[2] + gap for q in placed})
                  if x + w <= x1 + 1e-6 and y + h <= y1 + 1e-6 and not hit((x, y, x + w, y + h), title)
                  and not any(hit((x - gap + 1e-6, y - gap + 1e-6, x + w + gap - 1e-6, y + h + gap - 1e-6), q) for q in placed)), None)
        if r is None:  # 자리 없음: 맨 아래에 두고 실패로 알림
            ok = False
            yb = max([y0] + [q[3] + gap for q in placed])
            r = (x0, yb, x0 + w, yb + h)
        placed.append(r)
        out.append(r[:2])
    return out, ok

def arrange(boxes, paper):
    """블록 상자 목록을 용지에 늘어놓은 이동량(G 배수) 목록, 다 들어갔는지, 쓴 방법 설명을 돌려주는 함수.
    흐름 순서로 줄 맞춤 → 흐름 순서 열 쌓기 → 빈자리 채우기 → 높은 블록부터 빈자리 채우기 → 간격 절반 순으로 들어가는 첫 방법"""
    cell = lambda lo, hi: (math.ceil(hi / G - 1e-9) - math.floor(lo / G + 1e-9)) * G
    sizes = [(cell(b[0], b[2]), cell(b[1], b[3])) for b in boxes]  # 격자 칸 경계까지 넓힌 크기(왼쪽 위가 격자 위에 오면 원점도 격자 위)
    frac = lambda v: v - math.floor(v / G + 1e-9) * G
    real, off = [(b[2] - b[0], b[3] - b[1]) for b in boxes], [(frac(b[0]), frac(b[1])) for b in boxes]
    tall = sorted(range(len(sizes)), key=lambda i: -sizes[i][1])

    def fill_tall(gap):  # 높은 블록부터 채우고 원래 순서로 되돌림
        p, ok = pack_fill([sizes[i] for i in tall], paper, gap)
        out = [None] * len(sizes)
        for j, i in enumerate(tall):
            out[i] = p[j]
        return out, ok
    pos, ok, how = [], False, ""
    for f, how in ((lambda: pack(real, paper, off), ""), (lambda: pack_flow(real, paper, off=off), "흐름 순서대로 열을 쌓음"),
                   (lambda: pack_fill(sizes, paper, BLOCK_GAP), "빈자리 채우기"), (lambda: fill_tall(BLOCK_GAP), "높은 블록부터 빈자리 채우기"),
                   (lambda: fill_tall(BLOCK_GAP / 2), "블록 간격을 줄여 높은 블록부터 채움"), (lambda: fill_tall(BLOCK_GAP / 4), "블록 간격을 줄여 높은 블록부터 채움")):
        pos, ok = f()
        if ok:
            break
    return [(r2(math.ceil((x - b[0]) / G - 1e-6) * G), r2(math.ceil((y - b[1]) / G - 1e-6) * G)) for (x, y), b in zip(pos, boxes)], ok, how


# 5. 시트 나누기
def head_box(b, title):  # 제목 글자가 블록보다 길면 블록 상자를 오른쪽으로 넓힘
    return (b[0], b[1], max(b[2], b[0] + 2.0 * len(title)), b[3])


def frame(L, title="OTHER PARTS"):  # 블록 상자에 테두리와 제목 자리를 더한 상자
    b = head_box(L.box(), title)
    return (b[0] - FRAME, b[1] - FRAME - HEAD, b[2] + FRAME, b[3] + FRAME)


def heading(refs, comp, parts, titles):
    """블록 제목을 돌려주는 함수. 정한 제목이 없으면 첫 부품의 이름과 값, 첫 부품이 앵커가 아니면(남은 부품 모음) OTHER PARTS"""
    r = refs[0]
    return " / ".join(t for k, t in titles.items() if k in refs) or ("%s  %s" % (r, comp[r].get("value", "")) if is_anchor(r, parts[r]) else "OTHER PARTS")


def split(blocks, parts, power, paper="A3"):
    """시트를 적지 않은 보드의 블록 [(뿌리, 종류, Lay)] 를 시트로 묶어 [[블록 번호]] 로 돌려주는 함수.
    신호를 많이 나누는 두 묶음부터 합치되 FULL_SHEET 개와 용지 한 장을 넘지 않음. 끝에 작은 묶음을 남는 자리에 합침"""
    nets = [{q["net"] for r in L.items for q in parts[r]["pads"] if q["net"] and not power(q["net"])} for _, _, L in blocks]
    grp = [[i] for i in range(len(blocks))]
    count = lambda g: sum(len(blocks[i][2].items) for i in g)
    reg = lambda g: all(blocks[i][1] in ("pin", "reg") for i in g)
    fit = {}

    def ok(g):
        k = tuple(sorted(g))
        if k not in fit:
            fit[k] = count(g) <= FULL_SHEET and arrange([frame(blocks[i][2]) for i in k], paper)[1]
        return fit[k]

    def score(a, b):  # 나누는 신호 수, 전원 블록끼리는 신호가 없어도 묶음
        na, nb = set().union(*(nets[i] for i in a)), set().union(*(nets[i] for i in b))
        return len(na & nb) / (1 + min(len(na), len(nb))) + (0.5 if reg(a) and reg(b) else 0)
    for least in (1e-9, -1.0):  # 신호를 나누는 것끼리, 그다음 FEW 개 미만인 묶음을 아무 데나
        while True:
            c = sorted(((-score(a, b), count(a) + count(b), i, j) for i, a in enumerate(grp) for j, b in enumerate(grp) if i < j
                        and (score(a, b) > least if least > 0 else min(count(a), count(b)) < FEW)))
            t = next(((i, j) for _, _, i, j in c if ok(grp[i] + grp[j])), None)
            if not t:
                break
            grp[t[0]] += grp.pop(t[1])
    return [sorted(g) for g in sorted(grp, key=min)]


def sheet_name(refs, blocks, comp, parts):  # 자동으로 나눈 시트 이름: 전원만 있으면 POWER, 아니면 핀이 가장 많은 IC 의 번호와 값
    if all(k in ("pin", "reg") for _, k, _ in blocks):
        return "POWER"
    r = max(refs, key=lambda r: (not r.startswith("J"), parts[r]["npads"]))
    return re.sub(r"[^A-Za-z0-9]+", "_", "%s_%s" % (r, comp[r].get("value", ""))).strip("_")[:24]


# 6. 전체 계획
def plan(intent, syms, K, paper=None, one=False, rails=None, titles={}):
    """전체 계획 {place: {ref: (x, y, angle)}, sheet: {ref: 이름}, mirror, blocks, paper, lines, todo, fail} 을 돌려주는 함수.
    syms = {lib_id: {pins: 모든 유닛 핀, box: 그림 상자}}, rails = 전원으로 그릴 넷 이름(없으면 이름으로 판정), titles = {ref: 블록 제목}"""
    pw = re.compile(K["power_net"])
    power = (lambda n: n in rails) if rails else (lambda n: is_gnd(n) or bool(pw.match(n.lstrip("/").upper())))
    comp = {c["ref"]: c for c in intent["components"]}
    allpins = {r: syms.get(c["lib_id"], {}).get("pins", []) for r, c in comp.items()}
    pins = {r: [p for p in ps if p.get("unit", 1) in (0, comp[r].get("unit", 1))] for r, ps in allpins.items()}
    parts = make_parts(intent, pins)
    todo, lines, fail = [], [], False
    missing = sorted({p for n in intent["nets"] for p in n["pins"] if p.split(":")[0] in comp
                      and not any(q["n"] == p.split(":", 1)[1] for q in parts[p.split(":")[0]]["pads"])})
    other = [p for p in missing if any(q["number"] == p.split(":", 1)[1] for q in allpins[p.split(":")[0]])]
    if other:  # 다른 유닛 핀: 그 유닛 기호가 회로도에 없어 라벨을 붙일 곳이 없음
        todo.append("놓지 않는 유닛의 핀: %s. kce intent 는 부품마다 unit 하나만 놓아 이 핀이 넷에 있으면 sch apply 가 'has no pin' 으로 멈춤"
                    " (단일 유닛 기호로 바꾸거나, 그 핀을 nets 에서 빼고 apply 뒤 손으로 잇기)"
                    % ", ".join("%s(유닛 %s)" % (p, next(q.get("unit") for q in allpins[p.split(":")[0]] if q["number"] == p.split(":", 1)[1])) for p in other))
        fail = True
    if set(missing) - set(other):
        todo.append("기호에 없는 핀: %s" % ", ".join(p for p in missing if p not in other))
    boxes = {r: syms.get(c["lib_id"], {}).get("box") for r, c in comp.items()}
    given = {} if one else {r: comp[r]["sheet"] for r in comp if comp[r].get("sheet") and is_anchor(r, parts[r])}
    if given:
        inherit(given, parts, power)
    nc = set(intent.get("no_connect", []))
    P, cut, tight, memo = None, set(), {}, {}  # cut = 2핀 부품까지 따져 시트를 넘는 넷(첫 배치 뒤에 알 수 있음)
    box = lambda b: frame(b[2], heading([b[0]] + list(b[2].items), comp, parts, titles))

    def build(size):
        nonlocal P
        P = Planner(comp, parts, pins, boxes, power, nc, given, size, K, cut, tight, memo)
        b = P.blocks()
        rank = {r: i for i, (r, _) in enumerate(order_anchors(parts, P.anchors, K))}
        kinds = ("pin", "reg", "ic", "mcu", "conn", "misc")
        out = []
        for root, _, L in b:  # 블록 종류는 안에 든 앵커 중 흐름이 가장 앞선 것
            an = sorted((r for r in L.items if r in rank), key=lambda r: rank[r])
            big = max(an, key=lambda r: (parts[r]["npads"], -rank[r])) if an else root
            out.append((big, P.kind[an[0]] if an else "misc", L))
        return sorted(out, key=lambda t: (kinds.index(t[1]), rank.get(t[0], 0)))

    # 한 장: 작은 보드는 A4 부터. 시트로 나누면 모두 A3
    sheets = None
    if not given and (one or len(comp) <= ONE_SHEET):
        for pp in [paper] if paper else (["A4", "A3"] if len(comp) <= 45 else ["A3"]) + (["A2", "A1", "A0"] if one else []):
            blocks = build(SMALL.get(pp, SMALL["A3"]))
            pos, ok, how = arrange([box(b) for b in blocks], pp)
            if ok:
                sheets = [("", list(range(len(blocks))), pos, ok, how)]
                break
    if sheets is None and one:
        sheets = [("", list(range(len(blocks))), pos, ok, how)]
    if sheets is None:
        pp = paper or "A3"
        W, H = SMALL.get(pp, SMALL["A3"])
        auto = not given
        for turn in range(2):
            if auto:  # 블록으로 시트를 먼저 정하고, 시트를 넘는 이름표 자리를 넣어 다시 배치. 그래서 용지를 넘으면 그 크기로 다시 나눔
                given.clear()
                blocks = build((W, H))
                groups, seen = split(blocks, parts, power, pp), set()
                for g in groups:
                    s = sheet_name([r for i in g for r in blocks[i][2].items], [blocks[i] for i in g], comp, parts)
                    while s in seen:
                        s += "_2"
                    seen.add(s)
                    given.update({r: s for i in g for r in blocks[i][2].items if r in P.isan})
            first = list(dict.fromkeys([c["sheet"] for c in intent["components"] if c.get("sheet")] + list(given.values())))
            sheets = None
            tight.clear()
            for k in (0.8, 0.6, 0.45, None):  # 용지를 넘는 시트는 블록을 덜 이어 붙여 다시
                for _ in range(2):  # 시트를 넘는 넷이 새로 드러나면 그 이름표 자리를 넣어 한 번 더
                    blocks, by, home = build((W, H)), {}, {}
                    for i, (r, _, L) in enumerate(blocks):
                        own = [q for q in sorted(L.items, key=natkey)]
                        s = next((given[q] for q in own if q in given), None) or next((comp[q]["sheet"] for q in own if comp[q].get("sheet")), first[0])
                        by.setdefault(s, []).append(i)
                        home.update(dict.fromkeys(own, s))
                    old, cut = cut, {n for n, ps in P.on.items() if not power(n) and len({home.get(r) for r, _ in ps}) > 1}
                    if cut <= old | P.cross:
                        break
                now = [(s, by[s]) + arrange([box(blocks[i]) for i in by[s]], pp) for s in sorted(by, key=first.index)]
                if sheets is None or sum(t[3] for t in now) > sum(t[3] for t in sheets):
                    sheets, keep = now, blocks
                if all(t[3] for t in now) or k is None:
                    break
                tight.update({t[0]: (W * k, H) for t in now if not t[3]})
            if not auto or all(t[3] for t in sheets):
                break
        if auto:
            lines.append("시트를 적지 않아 블록에서 %d장을 제안함 (intent 의 IC, 커넥터에 \"sheet\" 를 적으면 그대로 나눔)" % len(set(given.values())))
        blocks = keep
    place, sheet, mirror, out = {}, {}, [], []
    for s, g, pos, ok, how in sheets:
        n = sum(len(blocks[i][2].items) for i in g)
        lines.append("%s부품 %d개, 블록 %d개%s" % ("시트 %s: " % s if s else "", n, len(g), ", " + how if how else ""))
        if not ok:
            todo.append("%s용지 %s 밖으로 나간 블록이 있음 (%s)" % ("시트 %s: " % s if s else "", pp, "부품 sheet 를 더 나눌 것" if s else "--paper 를 줬으면 빼고 다시"))
            fail = True
        for i, (dx, dy) in zip(g, pos):
            root, kind, L = blocks[i]
            for r, (x, y, a, m) in L.items.items():
                place[r] = (r2(x + dx), r2(y + dy), a)
                sheet[r] = s
                if m:
                    mirror.append(r)
            b = L.box()
            out.append([root] + sorted((r for r in L.items if r != root), key=natkey))
            lines.append("  %-20s (%.0f, %.0f) %3.0fx%-3.0f mm  %s" % ("%s(%s)" % (root, KIND_KO[kind]), b[0] + dx, b[1] + dy, b[2] - b[0], b[3] - b[1], " ".join(out[-1][1:])))
    lost = [r for r in comp if r not in place]
    if lost:
        todo.append("자리를 못 정한 부품: %s" % ", ".join(lost))
        fail = True
    return dict(place=place, sheet=sheet, mirror=sorted(mirror, key=natkey), blocks=out, paper=pp, lines=lines, todo=todo, fail=fail)


def inherit(given, parts, power):
    """시트를 적지 않은 앵커에 신호를 가장 많이 나누는(2핀 부품 하나를 건너서도 셈) 앵커의 시트를 채워 주는 함수"""
    link = defaultdict(set)
    for r, p in parts.items():
        ns = {q["net"] for q in p["pads"] if q["net"] and not power(q["net"])}
        for n in ns:
            link[n] |= ns if p["npads"] == 2 else {n}
    reach = {r: set().union(*(link[q["net"]] for q in p["pads"] if q["net"] and not power(q["net"])), set()) for r, p in parts.items() if is_anchor(r, p)}
    rail = {r: {q["net"] for q in p["pads"] if q["net"] and power(q["net"]) and not is_gnd(q["net"])} for r, p in parts.items() if is_anchor(r, p)}
    left = sorted((r for r in reach if r not in given), key=natkey)
    while left:
        s, r, u = max(((len(reach[r] & reach[u]) + 0.1 * len(rail[r] & rail[u]), r, u) for r in left for u in given), key=lambda t: t[0])
        given[r] = given[u]
        left.remove(r)


# 7. 자체 점검 (kce 없이)
def selftest():
    K = layout.load_cfg(os.getcwd())
    pin = lambda n, x, y, o: dict(number=str(n), x=x, y=y, orientation=o)
    R = [pin(1, 0.0, 3.81, 270.0), pin(2, 0.0, -3.81, 90.0)]
    IC = [pin(1, -10.16, 5.08, 0.0), pin(2, -10.16, 0.0, 0.0), pin(3, 10.16, 5.08, 180.0), pin(4, 10.16, 0.0, 180.0), pin(5, 0.0, 12.7, 270.0), pin(6, 0.0, -12.7, 90.0)]
    CN = [pin(1, 5.08, 2.54, 180.0), pin(2, 5.08, 0.0, 180.0), pin(3, 5.08, -2.54, 180.0)]
    # 1) 좌표 변환: Device:R 핀 1 은 화면 위쪽, 90° 는 반시계, 반전은 좌우만
    assert pins_at(R, 0)[0][1:] == (0.0, -3.81, 0, -1) and pins_at(R, 90)[0][1:] == (-3.81, 0.0, -1, 0)
    assert pins_at(CN, 0, True)[0][1:] == (-5.08, -2.54, -1, 0)
    # 2) 겹침: 맞닿기만 하면 겹치지 않음
    assert hit((0, 0, 2, 2), (1, 1, 3, 3)) and not hit((0, 0, 2, 2), (2, 0, 4, 2))
    # 3) 작은 회로: 입력 커넥터 → 직렬 R → IC, 접지 C, 디커플링 셋, 출력 R 과 LED
    syms = {"D:R": dict(pins=R, box=(-1.0, -2.54, 1.0, 2.54)), "D:C": dict(pins=R, box=(-2.0, -0.8, 2.0, 0.8)), "X:U": dict(pins=IC, box=(-7.62, -10.16, 7.62, 10.16)),
            "X:J": dict(pins=CN, box=(-1.27, -3.81, 1.27, 3.81))}
    lib = {"R": "D:R", "C": "D:C", "D": "D:R", "U": "X:U", "J": "X:J"}

    def make(refs, nets):
        return dict(components=[dict(ref=r, lib_id=lib[r[0]], value="100nF" if r[0] == "C" else r) for r in refs], nets=[dict(name=n, pins=p.split()) for n, p in nets.items()])
    small = make(["J1", "R1", "C1", "U1", "C2", "C3", "C4", "R2", "D1"],
                 {"SIG": "J1:1 R1:1", "IN": "R1:2 C1:1 U1:1", "+3V3": "J1:2 U1:5 C2:1 C3:1 C4:1", "GND": "J1:3 C1:2 U1:6 U1:2 C2:2 C3:2 C4:2 D1:2", "OUT": "U1:3 R2:1", "LED": "R2:2 D1:1"})
    a = plan(small, syms, K)
    at = a["place"]
    assert not a["fail"] and set(at) == {c["ref"] for c in small["components"]} and a["paper"] == "A4" and set(a["sheet"].values()) == {""}
    assert at["R1"][2] in (90, 270) and at["R2"][2] in (90, 270) and at["C1"][2] == 0 and at["D1"][2] == 0      # 직렬은 가로, 접지 가지는 세로
    assert len({at[c][1] for c in ("C2", "C3", "C4")}) == 1                                                          # 디커플링 한 줄
    body = {c["ref"]: body_rect(pins_at(syms[c["lib_id"]]["pins"], at[c["ref"]][2], c["ref"] in a["mirror"]), syms[c["lib_id"]]["box"], at[c["ref"]][2], c["ref"] in a["mirror"]) for c in small["components"]}
    body = {r: (b[0] + at[r][0], b[1] + at[r][1], b[2] + at[r][0], b[3] + at[r][1]) for r, b in body.items()}
    assert not [(r, q) for r in body for q in body if r < q and hit(body[r], body[q])]
    assert all(abs(v / S - round(v / S)) < 1e-6 for x, y, _ in at.values() for v in (x, y))
    # 4) 시트: 적어 준 IC 의 시트를 붙은 부품이 물려받고, 부품이 많으면 스스로 나눔
    two = make(["U1", "U2", "R1", "R2"], {"A": "U1:3 R1:1", "B": "U2:3 R2:1", "X": "U1:4 U2:1", "GND": "U1:6 U2:6 R1:2 R2:2"})
    two["components"][0]["sheet"], two["components"][1]["sheet"] = "RF", "MCU"
    assert plan(two, syms, K)["sheet"] == {"U1": "RF", "R1": "RF", "U2": "MCU", "R2": "MCU"}
    n = 12
    many = make([r for i in range(1, n + 1) for r in ["U%d" % i] + ["R%d" % (10 * i + k) for k in range(8)]],
                {**{"N%d_%d" % (i, k): "U%d:%d R%d:1 R%d:1" % (i, k + 1, 10 * i + k, 10 * i + k + 4) for i in range(1, n + 1) for k in range(4)},
                 "GND": " ".join(["U%d:6" % i for i in range(1, n + 1)] + ["R%d:2" % (10 * i + k) for i in range(1, n + 1) for k in range(8)]),
                 "+3V3": " ".join("U%d:5" % i for i in range(1, n + 1))})
    b = plan(many, syms, K)
    assert len(set(b["sheet"].values())) >= 2 and "" not in b["sheet"].values() and b["paper"] == "A3"
    assert set(plan(many, syms, K, one=True)["sheet"].values()) == {""}
    # 5) 차동 사다리: 직렬은 두 줄에 가로로 나란히, 줄 사이 부품은 그 사이에 세로로. 줄의 풀업은 위, GND 로 가는 부품은 아래, 가운데 넷으로 모이는 저항은 끝에 가로로
    assert [mate(n) for n in ("FA_1P", "USB_DN", "D+", "CLK_N1", "VCM")] == ["FA_1N", "USB_DP", "D-", "CLK_P1", ""]
    pair = make(["U1", "R1", "R2", "C1", "R3", "C2", "R4", "R5"],
                {"A_P": "U1:3 R1:1", "A_N": "U1:4 R2:1", "B_P": "R1:2 C1:1 R4:1 C2:1", "B_N": "R2:2 C1:2 R5:1 R3:1", "+3V3": "R3:2 U1:5", "GND": "U1:6 C2:2", "VCM": "R4:2 R5:2 U1:1"})
    pair["components"][5]["value"] = "R9"
    at = plan(pair, syms, K)["place"]
    assert at["R1"][0] == at["R2"][0] and r2(at["R2"][1] - at["R1"][1]) == PAIR_H and at["R4"][0] == at["R5"][0] and {at[r][2] % 180 for r in ("R1", "R2", "R4", "R5")} == {90}, at
    assert at["C1"][2] % 180 == 0 and at["R1"][1] < at["C1"][1] < at["R2"][1] and at["R1"][0] < at["C1"][0] < at["R4"][0], at
    assert at["R3"][1] < at["R1"][1] and at["C2"][1] > at["R2"][1], at
    # 6) 증폭기 피드백은 몸체 위나 아래에 가로로, 핀 하나짜리 시험점은 전원이면 핀이 위로
    amp = make(["U1", "R1", "R2"], {"IN": "R2:2 U1:1 R1:1", "OUT": "U1:3 R1:2", "X": "R2:1", "+3V3": "U1:5", "GND": "U1:6"})
    at = plan(amp, syms, K)["place"]
    assert at["R1"][2] % 180 == 90 and abs(at["R1"][1] - at["U1"][1]) > 10.16, at
    syms["X:T"], lib["T"] = dict(pins=[pin(1, 0.0, 0.0, 90.0)], box=(-0.7, 0.0, 0.7, 3.0)), "X:T"
    tp = plan(make(["T1", "T2"], {"+5V": "T1:1", "GND": "T2:1"}), syms, K)["place"]
    assert tp["T1"][2] == 180 and tp["T2"][2] == 0, tp
    assert slash_nets({"nets": [{"name": "/A"}, {"name": "B/C"}]}) == ["/A"]
    print("selftest 통과")


# 8. 실행
def slash_nets(intent):  # 앞에 / 가 붙은 넷 이름 목록. sch apply 가 / 를 {slash} 로 바꿔 넷이 /{slash}VIN 이 되고 PCB 까지 그 이름으로 감
    return [n["name"] for n in intent.get("nets", []) if n["name"].startswith("/")]


def die(msg):  # 실행 못 함: 종료 코드 2
    print(msg, file=sys.stderr)
    sys.exit(2)


def sym_info(lib_id):  # {pins: 모든 유닛 핀(기본 모양), box: 그림 상자(기호 좌표)}. 실패는 RuntimeError
    r = subprocess.run(["kce", "--json", "lib", "sym", "show", lib_id], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=KCE_TIMEOUT)
    js = kpaths.kce_json(r.stdout, r.stderr)
    if not isinstance(js, dict) or js.get("error"):
        raise RuntimeError("kce lib sym show %s 실패: %s" % (lib_id, kpaths.kce_error(r.stdout, r.stderr, r.returncode)[:200]))
    return dict(pins=[p for p in js.get("pins", []) if p.get("body_style", 1) in (0, 1)], box=lib_box(js.get("library_path"), lib_id.split(":")[-1]))


def lib_box(path, name):
    """기호 라이브러리 파일에서 그림 상자를 읽는 함수. 물려받은 기호(extends)는 원본에서. 못 읽으면 None(핀 자리로 어림)"""
    try:
        text = open(path, encoding="utf-8").read()
    except (OSError, TypeError, ValueError):
        return None
    for _ in range(5):
        m = re.search(r'\n\t\(symbol "%s"\n' % re.escape(name), text)
        if not m:
            return None
        end = text.find('\n\t(symbol "', m.end())
        node = schread.sexp(text[m.start():end if end > 0 else text.rindex(")")])
        ext = schread.kid(node, "extends")
        if not ext:
            return schread.sym_box(node)
        name = ext[1]
    return None


def main(a):
    paper, path = None, None
    i = 0
    while i < len(a):
        if a[i] == "--paper" and i + 1 < len(a) and a[i + 1] in PAPER:
            paper = a[i + 1]
            i += 1
        elif a[i] not in ("--dry-run", "--one-sheet"):
            if a[i].startswith("--") or path:
                die("실행 못 함: 알 수 없는 인자 %s\n사용: python schplace.py <intent.json> [--paper A4|A3] [--one-sheet] [--dry-run]" % a[i])
            path = a[i]
        i += 1
    if not path or not os.path.isfile(path):
        die("실행 못 함: intent.json 경로가 필요함")
    if not shutil.which("kce"):
        die("실행 못 함: kce 를 찾지 못함(PATH)")
    here = os.path.dirname(os.path.abspath(path))
    spath = os.path.join(here, "sch-style.json")
    try:
        intent = json.load(open(path, encoding="utf-8"))
        style = json.load(open(spath, encoding="utf-8")) if os.path.isfile(spath) else {}
        K = layout.load_cfg(here)
    except (OSError, ValueError) as ex:
        die("실행 못 함: %s" % ex)
    if slash_nets(intent):
        die("실행 못 함: intent 넷 이름 앞의 / 를 빼야 함(/{slash}이름 이 됨): %s" % ", ".join(slash_nets(intent)))
    bad = sorted({c["sheet"] for c in intent["components"] if c.get("sheet") and not re.fullmatch(r"[A-Za-z0-9_-]+", c["sheet"])})
    if bad:
        die("실행 못 함: 시트 이름은 넷 이름에 들어가므로 영문, 숫자, _, - 만 씀: %s" % ", ".join(bad))
    libs = sorted({c["lib_id"] for c in intent["components"]})
    env = os.getcwd()
    os.chdir(here)  # 프로젝트 라이브러리 표(sym-lib-table)를 찾게
    try:
        with ThreadPoolExecutor(4) as ex:
            info = dict(zip(libs, ex.map(sym_info, libs)))
    except (RuntimeError, subprocess.TimeoutExpired) as ex:
        die("실행 못 함: %s" % ex)
    finally:
        os.chdir(env)
    print("1) 부품 %d개, 기호 %d종 핀 조회" % (len(intent["components"]), len(libs)))
    res = plan(intent, info, K, paper, "--one-sheet" in a, set(style.get("power", {})), style.get("titles", {}))
    print("2) 블록 %d개 (왼쪽 위 좌표, 크기, 붙은 부품), 용지 %s" % (len(res["blocks"]), res["paper"]))
    print("\n".join(res["lines"]))
    for c in intent["components"]:
        if c["ref"] in res["place"]:
            x, y, ang = res["place"][c["ref"]]
            c["at"], c["angle"] = [x, y], ang
            c.pop("sheet", None)
            if res["sheet"][c["ref"]]:
                c["sheet"] = res["sheet"][c["ref"]]
    old = [k for k in ("place", "texts", "fields", "stubs") if style.get(k)]
    style.update(paper=res["paper"], mirror=res["mirror"], blocks=res["blocks"])
    if "--dry-run" in a:
        print("3) --dry-run: 파일은 그대로")
    else:
        for p, js in ((path, intent), (spath, style)):
            if os.path.isfile(p):
                shutil.copy(p, p + ".bak")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(js, fh, ensure_ascii=False, indent=1)
        print("3) 저장: %s(at, angle, sheet), sch-style.json(paper, mirror, blocks). 이전 내용은 .bak" % path)
        if old:
            res["todo"].append("sch-style.json 의 %s 는 예전 배치 좌표일 수 있음: 새 자리에 맞지 않으면 지울 것" % ", ".join(old))
    print("남은 일:" if res["todo"] else "남은 일: 없음")
    for t in res["todo"]:
        print("  - " + t)
    sys.exit(1 if res["fail"] else 0)


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(sys.argv) < 2:
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    main(sys.argv[1:])
