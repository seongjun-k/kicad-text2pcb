# 회로도 기호 자동 배치 초안 — intent.json 의 부품마다 at·angle 을 규칙으로 정해 채움. 그리기는 schstyle.py 가 이 좌표로 함
# 사용: python schplace.py <intent.json> [--paper A4|A3|A2|A1] [--dry-run]
#       python schplace.py --selftest        (kce 없이 도는 자체 점검)
#   규칙은 references/schematic.md "Schematic rules": 앵커(핀 3개 이상인 부품, 커넥터 J*) + 거기 붙는 2핀 부품 = 블록,
#   블록은 신호 흐름(전원 입력 → 레귤레이터·충전 → 그 외 IC → MCU → 나머지 커넥터) 순서로 왼쪽→오른쪽, 넘치면 다음 줄
#   핀 좌표는 kce lib sym show (lib_id 마다 한 번). 덮어쓰기 전 intent.json.bak 저장, --dry-run 이면 요약만 출력
#   다중 유닛 기호는 부품의 "unit"(기본 1)과 공통 유닛 핀만 계산함. 다른 유닛 핀이 넷에 있으면 남은 일로 알림(kce intent 가 유닛 하나만 놓음)
#   전원·GND 뿐인 2핀 부품(디커플링·벌크 C)은 전원 핀 바깥쪽에 쌓는 자리와 앵커 변 옆(세로, 같은 변은 한 줄, IC 몸체 끝에서 2칸 안) 자리를 둘 다 만들어 블록 상자가 작은 쪽을 씀.
#   흐름 순서로 안 들어가면 블록마다 다른 쪽 모양으로 바꾼 조합도 시도함. 앵커의 Reference·Value 글자 자리는 기호 라이브러리 파일에서 읽음
#   늘어놓기: 줄 맞춤 → 흐름 순서 유지 열 쌓기(앞 블록 아래·오른쪽 새 열·다음 줄) → 빈자리 채우기 → 블록 간격 절반 순으로 들어가는 첫 방법
#   --paper 를 주지 않으면 A4 에서 위 방법이 다 넘칠 때 A3, A2, A1 순으로 키움. 고른 용지는 style.json 의 "paper" 에 넣어야 함
#   종료 코드: 0 성공, 1 일부 못 놓음·겹침·용지 밖 남음(남은 일 참고), 2 실행 못 함(사용법 오류, kce 실패)
import sys, os, re, json, math, shutil, subprocess, itertools
from concurrent.futures import ThreadPoolExecutor
import layout, kpaths
from place import rot_off, natkey, is_gnd, power_inputs, regulators, decap_refs, pick_pin

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

G = 2.54          # [mm] 기호 좌표 격자
SAT_GAP = 5.08    # [mm] 앵커 핀 연결점 ~ 2핀 부품 상자(여유 포함) 최소 거리. 여유 2.54 를 더하면 몸체까지 7.62
BLOCK_GAP = 25.4  # [mm] 블록 상자 사이 간격
BODY = 2.54       # [mm] 핀 없는 쪽으로 넓히는 몸체 폭
SIDE_REACH = 5.08  # [mm] 변 옆 디커플링 몸체가 IC 몸체(핀 연결점 범위) 끝을 넘어갈 수 있는 거리(격자 2칸): 그 이상이면 다른 핀 옆이 됨
SAT_BODY = 1.27   # [mm] 2핀 부품의 몸체 폭(Device:R 반폭 1.02, C 판 반폭 2.03 은 MARGIN 안에 듦)
MARGIN = 2.54     # [mm] 상자 둘레 여유(Reference·Value 글자 자리)
CHAR = 1.27       # [mm] 필드 글자 하나 폭 (글자 크기 1.27 기준 어림값)
LABEL_CHAR = 1.5  # [mm] 넷 라벨 글자 하나 폭, 핀 끝 ~ 라벨 사이 선 LABEL_STUB 별도 (USB_D+ 라벨 약 11mm, PDF 2026-12-07 측정)
LABEL_STUB = 2.54  # [mm]
POWER_LEN = 7.62  # [mm] 전원 핀 바깥쪽 자리: 선 2.54 + 전원 심볼
POWER_HALF = 2.54  # [mm] 전원 심볼 자리 반폭(심볼 이름 글자 포함)
NC_LEN = 1.27     # [mm] 연결 안 함 표시 자리
SEARCH = 24       # 2핀 부품 자리 찾기 범위(격자 칸 수, 앵커 핀에서 바깥쪽·변 방향 각각) (임의 값, 큰 보드에서 확인 후 조정 필요)
BORDER = 12.7     # [mm] 용지 테두리 여유
PAPER = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0)}  # [mm] 가로 x 세로
TITLE = (116.84, 38.1)  # [mm] 오른쪽 아래 표제란 자리(가로, 세로) (KiCad 기본 표제란 어림값, 다른 양식이면 조정 필요)
FLOW_STEPS = 200000  # 흐름 순서 늘어놓기에서 살펴볼 경우 수 상한 (임의 값, 블록이 많은 보드에서 시간 확인 후 조정 필요)
COMBOS = 64      # 블록 모양(디커플링 바깥쪽·변 옆) 조합 수 상한 (임의 값, 블록이 많은 보드에서 시간 확인 후 조정 필요)
KCE_TIMEOUT = 60  # [s] kce 호출 하나의 제한 시간 (임의 값, 느린 PC 에서 확인 후 조정 필요)
KIND_KO = {"pin": "전원 입력", "reg": "레귤레이터·충전", "ic": "IC", "mcu": "MCU", "conn": "커넥터", "misc": "기타"}


# 1. 격자·핀 좌표 계산 (기호 좌표계는 y 위가 +, 회로도는 y 아래가 +)
def snap(v):
    return round(round(v / G) * G, 2)


def pins_at(pins, angle):
    """기호 핀들을 회전 angle 로 놓았을 때 원점 기준 화면 좌표 [(번호, x, y, 바깥쪽 dx, dy)] 를 돌려주는 함수.
    orientation 은 핀 끝(연결점)에서 몸체 쪽 방향이라 바깥쪽은 그 반대"""
    k = round(angle / 90) % 4
    out = []
    for p in pins:
        x, y = rot_off(p["x"], -p["y"], k)
        a = math.radians(p["orientation"])
        ox, oy = rot_off(-round(math.cos(a)), round(math.sin(a)), k)
        out.append((p["number"], round(x, 3), round(y, 3), ox, oy))
    return out


def hit(a, b):  # 두 상자가 겹치는지(맞닿기만 하면 겹치지 않음)
    e = 1e-6
    return a[0] < b[2] - e and b[0] < a[2] - e and a[1] < b[3] - e and b[1] < a[3] - e


def bbox(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def move(rects, x, y):
    return [(r[0] + x, r[1] + y, r[2] + x, r[3] + y) for r in rects]


def label_len(net, power):  # 핀 바깥쪽으로 라벨·전원 심볼이 차지하는 길이 [mm]
    if net is None:
        return NC_LEN
    return POWER_LEN if power(net) else LABEL_STUB + LABEL_CHAR * len(net.lstrip("/"))


def shape(pa, netof, power, text=0):
    """회전된 핀 목록 pa 로 겹침 검사용 상자 목록(원점 기준)을 만드는 함수.
    첫 상자 = 핀 연결점 범위를 핀 없는 쪽으로 BODY(2핀 부품은 SAT_BODY) 만큼 넓히고 MARGIN 을 더한 몸체, 나머지 = 핀마다 바깥쪽 라벨 자리(폭 ±1.27, 전원 심볼은 ±POWER_HALF).
    text 는 세로 2핀 부품 오른쪽 필드 글자 폭, 핀 없는 기호는 Value 글자 폭 [mm]"""
    if not pa:  # 핀 없는 기호(장착 구멍): 아래 Value 글자 폭 text 만큼 가로로
        w = max(BODY, text / 2)
        return [(-w - MARGIN, -BODY - MARGIN, w + MARGIN, BODY + MARGIN)]
    xs, ys = [p[1] for p in pa], [p[2] for p in pa]
    bd = SAT_BODY if len(pa) == 2 else BODY
    sides = {(p[3], p[4]) for p in pa}
    b = [min(xs) - (0 if (-1, 0) in sides else bd), min(ys) - (0 if (0, -1) in sides else bd),
         max(xs) + (0 if (1, 0) in sides else bd), max(ys) + (0 if (0, 1) in sides else bd)]
    b = [b[0] - MARGIN, b[1] - MARGIN, b[2] + MARGIN + text, b[3] + MARGIN]
    out = [tuple(b)]
    for n, x, y, ox, oy in pa:
        L = label_len(netof.get(n), power) if n in netof else 0
        if not L:
            continue
        net = netof.get(n)
        if net and power(net) and ox:  # 가로로 나간 전원 핀: 짧은 선 끝에 심볼이 서므로 레일은 위로, GND 는 아래로 POWER_LEN
            ex = x + ox * (POWER_LEN - POWER_HALF)
            up = (POWER_LEN, CHAR) if not is_gnd(net) else (CHAR, POWER_LEN)
            out.append((min(x, ex - POWER_HALF), y - up[0], max(x, ex + POWER_HALF), y + up[1]))
            continue
        h = POWER_HALF if net and power(net) else CHAR  # 라벨 자리 반폭
        ex, ey = x + ox * L, y + oy * L
        out.append((min(x, ex) - (h if ox == 0 else 0), min(y, ey) - (h if oy == 0 else 0),
                    max(x, ex) + (h if ox == 0 else 0), max(y, ey) + (h if oy == 0 else 0)))
    return out


# 2. 부품 분류와 2핀 부품의 붙을 자리 (place.py 의 앵커·디커플링 우선순위)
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


def attach(parts, anchors, sats, K):
    """2핀 부품마다 붙을 자리 {ref: (대상 ref, 대상 핀 번호, 넷)} 와 못 붙인 목록을 돌려주는 함수. 우선순위:
    1) 신호 넷을 공유하는 앵커 핀(핀이 적은 앵커 먼저: 풀업이 센서 쪽에 붙어 큰 MCU 블록이 덜 커짐)
    2) 신호 넷이 2핀 부품끼리만 이어지면 사슬(LED-저항-GPIO)로 그 부품 핀
    3) 전원+GND 뿐인 부품(디커플링, 작은 C 먼저)은 같은 전원 넷 IC 핀 중 담당이 적은 핀(place.pick_pin)
    4) 넷을 가장 많이 공유하는 앵커"""
    pw = re.compile(K["power_net"])
    power = lambda n: is_gnd(n) or bool(pw.match(n.lstrip("/").upper()))
    pin_of = lambda r, net: next(q["n"] for q in parts[r]["pads"] if q["net"] == net)
    by_pins = sorted(anchors, key=lambda r: (parts[r]["npads"], natkey(r)))
    fan = lambda n: sum(1 for p in parts.values() for q in p["pads"] if q["net"] == n)
    out, chain, pwr = {}, [], []
    for r in sats:
        sig = sorted({q["net"] for q in parts[r]["pads"] if q["net"] and not power(q["net"])}, key=lambda n: (fan(n), n))
        a = next(((u, pin_of(u, n), n) for n in sig for u in by_pins if any(q["net"] == n for q in parts[u]["pads"])), None)
        if a:
            out[r] = a
        elif sig:
            chain.append(r)
        else:
            pwr.append(r)
    small = [t[1] for t in decap_refs(parts, pwr, K)]
    load, ics = {}, [r for r in anchors if not re.match(r"^J\d", r)]
    for r in small + [r for r in pwr if r not in small]:
        pn = [q["net"] for q in parts[r]["pads"] if q["net"] and not is_gnd(q["net"])]
        a = None
        for net in pn:
            a = pick_pin(parts, [u for u in ics if any(q["net"] == net for q in parts[u]["pads"])], net, load) or \
                pick_pin(parts, [u for u in anchors if any(q["net"] == net for q in parts[u]["pads"])], net, load)
            if a:
                break
        if a:
            out[r] = a
        else:
            chain.append(r)
    left = []
    while chain:
        progress = True
        while chain and progress:  # 사슬: 이미 자리를 받은 2핀 부품과 신호 넷을 공유하면 그 핀에
            progress = False
            for r in list(chain):
                nets = {q["net"] for q in parts[r]["pads"] if q["net"] and not power(q["net"])}
                t = next(((u, pin_of(u, n), n) for u in sorted(out, key=natkey) for n in sorted(nets) if any(q["net"] == n for q in parts[u]["pads"])), None)
                if t:
                    out[r] = t
                    chain.remove(r)
                    progress = True
        if not chain:
            break
        # 사슬이 2핀 부품끼리만 닫히면(LED-저항 전원 표시등) GND 아닌 넷을 가장 많이 공유하는 부품-앵커 쌍 하나를 붙이고 사슬을 다시 풂
        def score(r, u):
            nets, un = {q["net"] for q in parts[r]["pads"] if q["net"]}, {q["net"] for q in parts[u]["pads"]}
            return (len({n for n in nets & un if not is_gnd(n)}), len(nets & un), -parts[u]["npads"])
        r, u = max(((r, u) for r in chain for u in anchors), key=lambda t: score(*t), default=(chain[0], None))
        chain.remove(r)
        s = sorted({q["net"] for q in parts[r]["pads"] if q["net"]} & {q["net"] for q in parts[u]["pads"]}, key=lambda n: (is_gnd(n), n)) if u else []
        if s:
            out[r] = (u, pin_of(u, s[0]), s[0])
        else:
            left.append(r)
    return out, left


def sat_angle(pins, netof, power, conn, d):
    """2핀 부품 회전(0 또는 180, 기호 기본 방향 유지)을 고르는 함수. 세로 부품: GND 아래, 전원 위.
    그 외: 대상 핀과 이어지는 핀 conn 이 대상 쪽(바깥쪽 d 의 반대)을 보게"""
    p0 = pins_at(pins, 0)
    vertical = len(p0) == 2 and abs(p0[0][1] - p0[1][1]) < 1e-6
    if vertical:
        for n, x, y, *_ in p0:
            net = netof.get(n)
            if net and is_gnd(net):
                return 0 if y > 0 else 180
        for n, x, y, *_ in p0:
            net = netof.get(n)
            if net and power(net):
                return 0 if y < 0 else 180
    c = next((p for p in p0 if p[0] == conn), None)
    if c is None:
        return 0
    along = c[1] * d[0] + c[2] * d[1]  # 바깥쪽 방향 성분: 작을수록 대상 쪽
    other = [p[1] * d[0] + p[2] * d[1] for p in p0 if p[0] != conn]
    return 180 if other and along > min(other) + 1e-6 else 0


# 3. 자리 찾기: 대상 핀 연결점 T 에서 바깥쪽 d 로 SAT_GAP 이상, 겹치면 변을 따라 또는 더 바깥으로 밀기
def find_spot(rects, T, d, occ):
    """원점 기준 상자 목록 rects 를 놓을 원점 (x, y) 를 돌려주는 함수, 못 찾으면 None. 비용 = 바깥쪽 칸 수 + 변 방향 칸 수"""
    b = bbox(rects)
    near = -min(b[0] * d[0], b[2] * d[0]) if d[0] else -min(b[1] * d[1], b[3] * d[1])  # 원점에서 대상 쪽 상자 변까지
    perp = (abs(d[1]), abs(d[0]))
    cand = sorted(((i + abs(j), i, -j) for i in range(SEARCH) for j in range(-SEARCH, SEARCH + 1)))
    seen = set()
    for _, i, j in cand:
        j = -j
        dist = SAT_GAP + near + i * G
        x = snap(T[0] + d[0] * dist + perp[0] * j * G)
        y = snap(T[1] + d[1] * dist + perp[1] * j * G)
        if d[0] * (x - T[0]) + d[1] * (y - T[1]) < SAT_GAP + near - 1e-6:  # 격자 맞춤으로 대상 쪽으로 당겨진 자리
            continue
        if (x, y) in seen:
            continue
        seen.add((x, y))
        rs = move(rects, x, y)
        if not any(hit(r, o) for r in rs for o in occ):
            return x, y
    return None


def find_side(rects, T, d, occ, body, row=None):
    """전원 핀에 붙는 2핀 부품(디커플링)의 원점 (x, y) 를 고르는 함수, 못 찾으면 None.
    바깥쪽으로 쌓는 대신 핀 높이 근처에서 앵커 변을 따라 옆으로도 놓아 보고, 블록 상자 넓이가 가장 작은 자리를 고름.
    body = 대상 부품 몸체(핀 연결점 범위) 상자. 디커플링은 그 IC 전원 핀 옆이어야 하므로(references/schematic.md) 부품 몸체 상자가
    변 방향으로 대상 몸체 끝을 SIDE_REACH 넘지 않고, 바깥쪽 방향으로 대상 몸체 가운데를 넘어 반대쪽으로 가지 않는 자리만 봄
    앞서 같은 변에 놓은 부품이 있으면 그 줄(바깥쪽 좌표 row)이 먼저, 같으면 핀에서 가까운 자리"""
    b = bbox(rects)
    near = -min(b[0] * d[0], b[2] * d[0]) if d[0] else -min(b[1] * d[1], b[3] * d[1])
    perp = (abs(d[1]), abs(d[0]))
    ob = bbox(occ)
    best = None
    for i in range(-SEARCH, SEARCH):
        for j in range(-SEARCH, SEARCH + 1):
            dist = SAT_GAP + near + i * G
            x = snap(T[0] + d[0] * dist + perp[0] * j * G)
            y = snap(T[1] + d[1] * dist + perp[1] * j * G)
            rs = move(rects, x, y)
            sb = rs[0]  # 부품 몸체 상자(여유 포함)
            if perp[0] and (sb[0] > body[2] + SIDE_REACH or sb[2] < body[0] - SIDE_REACH) or \
                    perp[1] and (sb[1] > body[3] + SIDE_REACH or sb[3] < body[1] - SIDE_REACH) or \
                    x * d[0] + y * d[1] < (body[0] + body[2]) / 2 * d[0] + (body[1] + body[3]) / 2 * d[1] - 1e-6:
                continue
            rb = bbox(rs)
            nb = (min(ob[0], rb[0]), min(ob[1], rb[1]), max(ob[2], rb[2]), max(ob[3], rb[3]))
            along = x * d[0] + y * d[1]
            key = (0 if row is None else round(abs(along - row), 3), round((nb[2] - nb[0]) * (nb[3] - nb[1]), 3), abs(i) + abs(j))
            if best and key >= best[0]:
                continue
            # 이웃 상자와 격자 한 칸 띄움: 맞닿으면 schstyle 이 전원 심볼 선을 늘려 피하다 다른 선과 만나 넷이 합쳐짐
            wide = [(r[0] - G + 1e-6, r[1] - G + 1e-6, r[2] + G - 1e-6, r[3] + G - 1e-6) for r in rs]
            if not any(hit(r, o) for r in wide for o in occ if hit(bbox(wide), o)):
                best = (key, (x, y))
    return best[1] if best else None


def field_rects(fl, text):
    """앵커(회전 0)의 보이는 Reference·Value 글자 상자 목록을 돌려주는 함수. fl = lib_fields 결과, text = {필드: 글자}"""
    out = []
    for k, (x, y, ang, just) in fl.items():
        w, y = len(text.get(k) or "") * CHAR, -y
        lo = x - w / 2 if not just else (x if just == "left" else x - w)
        r = (lo, y - CHAR, lo + w, y + CHAR)
        if round(ang / 90) % 2:  # 세로 글자: 필드 자리 기준으로 돌림
            r = (x - CHAR, y - (r[2] - x), x + CHAR, y - (r[0] - x))
        if w:
            out.append(r)
    return out


# 4. 블록 하나 배치: 앵커는 원점·회전 0, 2핀 부품은 대상 핀 순서대로(사슬은 대상이 놓인 뒤)
def build_block(anchor, members, target, syms, comp, netsof, power, side=(), extra=()):
    """{ref: (x, y, angle, 상자 목록)} 과 못 놓은 목록을 돌려주는 함수. 좌표는 앵커 원점 기준.
    side 의 부품(전원·GND 뿐인 2핀 부품)은 find_side 로, 나머지는 find_spot 으로 자리를 찾음. extra = 앵커 필드 글자 상자"""
    pins = lambda r: syms.get(r, [])
    text = lambda r, pa: (max(len(r), len(comp[r].get("value", ""))) * CHAR) if len(pa) == 2 and abs(pa[0][1] - pa[1][1]) < 1e-6 else 0
    pa = pins_at(pins(anchor), 0)
    placed = {anchor: (0.0, 0.0, 0, shape(pa, netsof[anchor], power) + list(extra))}
    fail, todo, rows = [], list(members), {}
    while todo:
        r = next((r for r in todo if target[r][0] in placed), None)
        if r is None:
            fail += todo
            break
        todo.remove(r)
        u, n, net = target[r]
        ux, uy, ua, _ = placed[u]
        tp = next((p for p in pins_at(pins(u), ua) if p[0] == n), None)
        conn = next((q for q in netsof[r] if netsof[r][q] == net), None)
        if tp is None:
            fail.append(r)
            continue
        T, d = (ux + tp[1], uy + tp[2]), (tp[3], tp[4])
        a = sat_angle(pins(r), netsof[r], power, conn, d)
        pr = pins_at(pins(r), a)
        rects = shape(pr, netsof[r], power, text(r, pr))
        occ = [o for v in placed.values() for o in v[3]]
        ub = placed[u][3][0]  # 대상 몸체 상자(여유 포함) → 여유를 뺀 핀 연결점 범위
        spot = find_side(rects, T, d, occ, (ub[0] + MARGIN, ub[1] + MARGIN, ub[2] - MARGIN, ub[3] - MARGIN), rows.get((u, d))) if r in side else None
        if spot:
            rows[(u, d)] = spot[0] * d[0] + spot[1] * d[1]
        else:  # 변 옆에 자리가 없으면 바깥쪽 쌓기
            spot = find_spot(rects, T, d, occ)
        if spot is None:
            fail.append(r)
            continue
        placed[r] = (spot[0], spot[1], a, move(rects, *spot))
    return placed, fail


# 5. 블록 늘어놓기: 왼쪽→오른쪽, 넘치면 다음 줄. 표제란 자리는 피함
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


def layout_all(blocks, paper, flow_only=False):
    """블록마다 (dx, dy) 이동량(격자 배수), 다 들어갔는지, 쓴 방법 설명을 돌려주는 함수. blocks = [(이름, {ref: (x, y, a, 상자)})]
    줄 맞춤(왼쪽→오른쪽) → 흐름 순서 열 쌓기 → 빈자리 채우기(블록 간격 BLOCK_GAP) → 높은 블록부터 빈자리 채우기 → 간격 절반 순으로 들어가는 첫 방법.
    flow_only 면 흐름 순서를 지키는 앞의 둘만"""
    boxes = [bbox([o for v in pl.values() for o in v[3]]) for _, pl in blocks]
    # 빈자리 채우기용: 상자를 격자 칸 경계까지 넓힌 크기(왼쪽 위가 격자 위에 오면 원점도 격자 위)
    cell = lambda lo, hi: (math.ceil(hi / G - 1e-9) - math.floor(lo / G + 1e-9)) * G
    sizes = [(cell(b[0], b[2]), cell(b[1], b[3])) for b in boxes]
    # 줄 맞춤·흐름 순서용: 실제 상자 크기 + 격자 어긋남. 칸 경계로 넓히면 블록마다 오른쪽 올림이 블록 간격에 더해져 줄 폭이 커짐
    frac = lambda v: v - math.floor(v / G + 1e-9) * G
    real = [(b[2] - b[0], b[3] - b[1]) for b in boxes]
    off = [(frac(b[0]), frac(b[1])) for b in boxes]
    tall = sorted(range(len(sizes)), key=lambda i: -sizes[i][1])

    def fill_tall(gap):  # 높은 블록부터 채우고 원래 순서로 되돌림
        p, ok = pack_fill([sizes[i] for i in tall], paper, gap)
        out = [None] * len(sizes)
        for j, i in enumerate(tall):
            out[i] = p[j]
        return out, ok
    tries = [(lambda: pack(real, paper, off), ""), (lambda: pack_flow(real, paper, off=off), "줄 맞춤이 넘쳐 흐름 순서대로 열을 쌓아 늘어놓음"),
             (lambda: pack_fill(sizes, paper, BLOCK_GAP), "흐름 순서로는 넘쳐 빈자리 채우기로 늘어놓음"),
             (lambda: fill_tall(BLOCK_GAP), "줄 맞춤이 넘쳐 높은 블록부터 빈자리 채우기로 늘어놓음"),
             (lambda: fill_tall(BLOCK_GAP / 2), "블록 간격을 %.1fmm 로 줄여 높은 블록부터 늘어놓음" % (BLOCK_GAP / 2))]
    for f, how in tries[:2] if flow_only else tries:
        pos, ok = f()
        if ok:
            break
    shifts = [(math.ceil((px - b[0]) / G - 1e-6) * G, math.ceil((py - b[1]) / G - 1e-6) * G) for (px, py), b in zip(pos, boxes)]
    return [(round(sx, 2), round(sy, 2)) for sx, sy in shifts], ok, how


def plan(intent, syms, K, paper=None, fields=None):
    """전체 계획: {ref: (x, y, angle)}, 화면 요약 줄, 남은 일, 고른 용지, 실패 여부를 돌려주는 함수.
    syms = {lib_id: 모든 유닛 핀 목록}, fields = {lib_id: lib_fields 결과}(없으면 앵커 필드 글자 자리 없이 계산)"""
    pw = re.compile(K["power_net"])
    power = lambda n: is_gnd(n) or bool(pw.match(n.lstrip("/").upper()))
    comp = {c["ref"]: c for c in intent["components"]}
    unit = {r: c.get("unit", 1) for r, c in comp.items()}
    allpins = {r: syms.get(c["lib_id"], []) for r, c in comp.items()}
    # kce intent 는 ref 하나에 유닛 하나(unit, 기본 1)만 놓으므로 그 유닛과 공통(유닛 0) 핀만 계산함
    syms = {r: [p for p in ps if p.get("unit", 1) in (0, unit[r])] for r, ps in allpins.items()}
    parts = make_parts(intent, syms)
    nc = set(intent.get("no_connect", []))
    netsof = {}
    for r in comp:
        m = {}
        for q in parts[r]["pads"]:
            if q["net"]:
                m[q["n"]] = q["net"]
            elif "%s:%s" % (r, q["n"]) in nc:
                m[q["n"]] = None
        netsof[r] = m
    anchors = sorted((r for r in parts if is_anchor(r, parts[r])), key=natkey)
    sats = sorted((r for r in parts if r not in anchors and not parts[r]["hole"]), key=natkey)
    holes = sorted((r for r in parts if parts[r]["hole"]), key=natkey)
    target, orphan = attach(parts, anchors, sats, K)
    lines, todo, fail = [], [], False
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

    # 전원·GND 뿐인 2핀 부품(디커플링·벌크 C): 바깥쪽 쌓기와 변 옆 자리 중 블록 상자가 작은 쪽
    side = {r for r in sats if parts[r]["pads"] and all(q["net"] and power(q["net"]) for q in parts[r]["pads"])}
    ftext = lambda r: field_rects((fields or {}).get(comp[r]["lib_id"], {}), {"Reference": r, "Value": comp[r].get("value", "")})
    area = lambda pl: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(bbox([o for v in pl.values() for o in v[3]]))
    blocks, alts = [], []
    for a, kind in order_anchors(parts, anchors, K):
        mem = [r for r in sats if target.get(r, (None,))[0] is not None and root(target, r) == a]
        tries = [build_block(a, mem, target, syms, comp, netsof, power, s, ftext(a)) for s in ((), side & set(mem))]
        tries = sorted(tries[:1] + [t for t in tries[1:] if t[0] != tries[0][0]], key=lambda t: (len(t[1]), round(area(t[0]), 3)))
        pl, f = tries[0]
        blocks.append(("%s(%s)" % (a, KIND_KO[kind]), pl))
        alts.append([t[0] for t in tries if len(t[1]) == len(f)])
        if f:
            todo.append("%s 블록에서 자리를 못 찾음: %s" % (a, ", ".join(f)))
            fail = True
    extra = orphan + holes
    if extra:  # 붙을 곳 없는 부품·장착 구멍: 한 줄에 둘씩(한 줄로 길게 늘이면 A4 에 안 들어감)
        pl, x, y, row = {}, 0.0, 0.0, 0.0
        for i, r in enumerate(extra):
            pa = pins_at(syms.get(r, []), 0)
            rs = shape(pa, netsof[r], power, 0 if pa else len(comp[r].get("value", "")) * CHAR)
            b = bbox(rs)
            if i and i % 2 == 0:
                x, y, row = 0.0, snap(y + row + G), 0.0
            ox, oy = snap(x - b[0] + G / 2), snap(y - b[1])
            pl[r] = (ox, oy, 0, move(rs, ox, oy))
            x, row = ox + b[2], max(row, b[3] - b[1])
        blocks.append(("%s(%s)" % (extra[0], KIND_KO["misc"]), pl))
        alts.append([pl])
        if orphan:
            todo.append("넷을 공유하는 앵커가 없어 기타 줄에 놓음: %s" % ", ".join(orphan))

    # 블록마다 고른 모양(넓이 작은 쪽)으로 흐름 순서가 안 맞으면 다른 모양 조합으로 흐름 순서 늘어놓기를 먼저 시도
    # shortcut: 조합 수를 COMBOS 로 자름, 모양이 둘인 블록이 많은 보드에서 넘치면 블록별 탐색으로 바꿀 것
    combos = sorted(itertools.islice(itertools.product(*[range(len(v)) for v in alts]), COMBOS),
                    key=lambda c: (sum(area(alts[i][k]) for i, k in enumerate(c)), c))
    papers = [paper] if paper else list(PAPER)
    for pp in papers:
        for c in combos:
            cb = [(n, alts[i][k]) for i, ((n, _), k) in enumerate(zip(blocks, c))]
            shifts, ok, how = layout_all(cb, pp, flow_only=True)
            if ok:
                blocks = cb
                break
        else:
            shifts, ok, how = layout_all(blocks, pp)
        if ok:
            break
    if ok and how:
        lines.append("%s: %s" % (pp, how))
    if not paper and pp != "A4" and ok:
        lines.append("A4 에 안 들어가 %s 로 바꿈 (style.json 의 \"paper\": \"%s\")" % (pp, pp))
    if not ok:
        todo.append("용지 %s 밖으로 나간 블록이 있음 (--paper 를 줬으면 빼고 다시, 그래도 넘치면 회로도를 나누거나 손으로 배치)" % pp)
        fail = True

    out = {}
    for (name, pl), (sx, sy) in zip(blocks, shifts):
        for r, (x, y, a, rs) in pl.items():
            out[r] = (round(x + sx, 2), round(y + sy, 2), a)
        b = bbox([o for v in pl.values() for o in v[3]])
        others = [r for r in pl if r != name.split("(")[0]]
        lines.append("  %-22s (%.2f, %.2f) %4.0fx%-4.0f mm  %s" % (name, b[0] + sx, b[1] + sy, b[2] - b[0], b[3] - b[1], " ".join(sorted(others, key=natkey))))
    ov = overlaps(blocks, shifts)
    if ov:
        todo.append("상자가 겹친 부품 쌍: %s" % ", ".join("%s-%s" % t for t in ov))
        fail = True
    return dict(place=out, lines=lines, todo=todo, paper=pp, fail=fail)


def root(target, r):  # 사슬을 따라 올라간 앵커 ref
    seen = set()
    while r in target and r not in seen:
        seen.add(r)
        r = target[r][0]
    return r


def overlaps(blocks, shifts):  # 모든 부품 쌍의 상자 겹침 [(ref, ref)]
    allr = [(r, move(v[3], sx, sy)) for (_, pl), (sx, sy) in zip(blocks, shifts) for r, v in pl.items()]
    out = []
    for i in range(len(allr)):
        bi = bbox(allr[i][1])
        for j in range(i + 1, len(allr)):
            if hit(bi, bbox(allr[j][1])) and any(hit(a, b) for a in allr[i][1] for b in allr[j][1]):
                out.append((allr[i][0], allr[j][0]))
    return out


# 6. 자체 점검 (kce 없이)
def selftest():
    K = layout.load_cfg(os.getcwd())
    R = [dict(number="1", x=0.0, y=3.81, orientation=270.0), dict(number="2", x=0.0, y=-3.81, orientation=90.0)]
    LED = [dict(number="1", x=-3.81, y=0.0, orientation=0.0), dict(number="2", x=3.81, y=0.0, orientation=180.0)]
    # 1) 좌표 변환·회전: Device:R 핀1 은 화면 위, 바깥쪽 위. 90° 는 반시계(위 → 왼쪽), 180° 는 뒤집힘
    assert pins_at(R, 0)[0] == ("1", 0.0, -3.81, 0, -1)
    assert pins_at(R, 90)[0] == ("1", -3.81, 0.0, -1, 0)
    assert pins_at(R, 180)[0] == ("1", 0.0, 3.81, 0, 1)
    assert pins_at(LED, 0)[0][3:] == (-1, 0)
    # 2) 격자·겹침
    assert snap(3.81) == 5.08 and snap(-1.0) == 0.0 and snap(12.7) == 12.7
    assert hit((0, 0, 2, 2), (1, 1, 3, 3)) and not hit((0, 0, 2, 2), (2, 0, 4, 2))
    # 3) 상자: 세로 R 은 좌우로 SAT_BODY+MARGIN, 전원 핀 쪽은 POWER_LEN 라벨 자리
    pw = re.compile(K["power_net"])
    power = lambda n: is_gnd(n) or bool(pw.match(n.lstrip("/").upper()))
    s = shape(pins_at(R, 0), {"1": "+3V3", "2": "GND"}, power)
    assert s[0] == (-SAT_BODY - MARGIN, -3.81 - MARGIN, SAT_BODY + MARGIN, 3.81 + MARGIN)
    assert abs(s[1][1] - (-3.81 - POWER_LEN)) < 1e-9 and s[1][0] == -POWER_HALF
    assert shape([], {}, power, 20)[0][0] == -10 - MARGIN
    s = shape(pins_at(R, 90), {"1": "+3V3", "2": "GND"}, power)  # 가로 R: 왼쪽 핀 +3V3 심볼은 위로, 오른쪽 GND 는 아래로
    assert s[1][1] == -POWER_LEN and s[2][3] == POWER_LEN
    # 4) 2핀 부품 회전: 세로 C 는 GND 아래, 가로 LED 는 이어지는 핀이 대상 쪽(대상이 왼쪽이면 바깥쪽 (1,0))
    assert sat_angle(R, {"1": "GND", "2": "+3V3"}, power, "2", (1, 0)) == 180
    assert sat_angle(R, {"1": "+3V3", "2": "GND"}, power, "1", (1, 0)) == 0
    assert sat_angle(LED, {"1": "A", "2": "B"}, power, "2", (1, 0)) == 180
    assert sat_angle(LED, {"1": "A", "2": "B"}, power, "1", (1, 0)) == 0
    # 5) 분류·앵커 고르기: 가짜 보드 J1(USB, VBUS) U2(레귤레이터) U3(센서) U1(MCU) J2(헤더)
    def P(pads, fpid=""):
        return dict(pads=[dict(n=str(i + 1), net=n) for i, n in enumerate(pads)], npads=len(pads), fpid=fpid, value="", rf=False, hole=not pads)
    parts = {"J1": P(["VBUS", "GND", "CC1", "D+"], "USB_C"), "U2": P(["GND", "+3V3", "VBUS"]),
             "U1": P(["+3V3", "GND", "SDA", "LED", "D+", "EN", "X", "Y"]), "U3": P(["+3V3", "GND", "SDA", "Z"]),
             "J2": P(["SDA", "GND", "+3V3"]), "R1": P(["CC1", "GND"]), "R2": P(["+3V3", "SDA"]), "C1": P(["+3V3", "GND"]),
             "R3": P(["LED", "LEDK"]), "D1": P(["LEDK", "GND"]), "C2": P(["VBUS", "GND"]), "R9": P(["Q1", "Q2"]),
             "R5": P(["+3V3", "PWRLED"]), "D5": P(["PWRLED", "GND"])}
    parts["C1"]["value"], parts["C2"]["value"] = "100nF", "10uF"
    anchors = ["J1", "J2", "U1", "U2", "U3"]
    assert [r for r, _ in order_anchors(parts, anchors, K)] == ["J1", "U2", "U3", "U1", "J2"]
    assert [k for _, k in order_anchors(parts, anchors, K)] == ["pin", "reg", "ic", "mcu", "conn"]
    t, left = attach(parts, anchors, ["C1", "C2", "D1", "D5", "R1", "R2", "R3", "R5", "R9"], K)
    assert t["R1"] == ("J1", "3", "CC1")   # 신호 넷 공유 앵커
    assert t["R2"][0] == "J2"              # 핀이 가장 적은 앵커(J2 3핀)
    assert t["C1"] == ("U1", "1", "+3V3")  # 디커플링: 같은 전원 넷 IC 중 담당이 같으면 핀이 많은 IC
    assert t["C2"][0] == "U2"              # 벌크 C: VBUS 가 있는 IC
    assert t["R3"] == ("U1", "4", "LED") and t["D1"] == ("R3", "2", "LEDK")  # 사슬 LED-저항-GPIO
    assert root(t, "D1") == "U1" and left == ["R9"]
    assert t["R5"] == ("J2", "3", "+3V3") and t["D5"] == ("R5", "2", "PWRLED")  # 2핀끼리 닫힌 사슬: GND 아닌 넷 공유로 하나를 붙이고 이어 붙임
    # 6) 자리 찾기: 비어 있으면 바깥쪽 SAT_GAP, 막혀 있으면 변을 따라 밂, 결과는 격자 위
    rects = shape(pins_at(R, 0), {"1": "A", "2": "B"}, power)
    near = -bbox(rects)[0]
    x, y = find_spot(rects, (0.0, 0.0), (1, 0), [])
    assert x >= SAT_GAP + near - 1e-6 and y == 0.0 and x == snap(x)
    blocker = move(rects, x, y)
    x2, y2 = find_spot(rects, (0.0, 0.0), (1, 0), blocker)
    assert (x2, y2) != (x, y) and not any(hit(a, b) for a in move(rects, x2, y2) for b in blocker)
    assert x2 == snap(x2) and y2 == snap(y2)
    # 디커플링 변 옆 자리: 위쪽 전원 핀에 붙는 세로 C 가 바깥쪽 쌓기보다 블록 상자를 키우지 않고, 이웃과 한 칸 띄우며, 둘째는 같은 줄
    body = [(-10.16, -20.32, 10.16, 20.32), (-1.27, -30.48, 1.27, -20.32)]  # 앵커 몸체 + 위쪽 전원 핀 라벨 자리
    cr = shape(pins_at(R, 0), {"1": "+3V3", "2": "GND"}, power)
    out = move(cr, *find_spot(cr, (0.0, -22.86), (0, -1), body))
    x, y = find_side(cr, (0.0, -22.86), (0, -1), body, body[0])
    sd = move(cr, x, y)
    ar = lambda rs: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(bbox(rs))
    assert ar(body + sd) < ar(body + out) and bbox(body + sd)[1] >= bbox(body + out)[1]
    assert not any(hit((a[0] - G + 0.01, a[1] - G + 0.01, a[2] + G - 0.01, a[3] + G - 0.01), b) for a in sd for b in body)
    assert sd[0][0] <= body[0][2] + SIDE_REACH and sd[0][2] >= body[0][0] - SIDE_REACH and y < 0  # 몸체 끝 2칸 안, 핀 쪽 절반
    x2, y2 = find_side(cr, (0.0, -22.86), (0, -1), body + sd, body[0], -y)
    assert y2 == y and not any(hit(a, b) for a in move(cr, x2, y2) for b in sd)
    # 몸체 끝 2칸 안이 막혀 있으면 더 먼 빈자리(|x| > 40)가 있어도 변 옆 자리 없음(build_block 이 바깥쪽 쌓기로 감)
    wall = [(-40.0, -200.0, 40.0, 200.0)]
    assert find_side(cr, (0.0, -22.86), (0, -1), wall, body[0]) is None
    # 앵커 필드 글자 상자: 가운데·왼쪽 정렬, 세로 글자, 숨김 필드 없음
    fr = field_rects({"Reference": (-12.7, 26.67, 0, ""), "Value": (0, 0, 0, "left")}, {"Reference": "U1", "Value": "ABCD"})
    assert fr[0] == (-12.7 - CHAR, -26.67 - CHAR, -12.7 + CHAR, -26.67 + CHAR) and fr[1][0] == 0 and abs(fr[1][2] - 4 * CHAR) < 1e-9
    fr = field_rects({"Value": (5, 0, 90, "")}, {"Value": "ABCD"})
    assert abs(fr[0][3] - fr[0][1] - 4 * CHAR) < 1e-9 and fr[0][0] == 5 - CHAR
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        lp = os.path.join(td, "t.kicad_sym")
        with open(lp, "w", encoding="utf-8") as fh:
            fh.write('(kicad_symbol_lib\n\t(symbol "X"\n\t\t(property "Reference" "U"\n\t\t\t(at -2.54 5.08 0)\n\t\t\t(effects\n\t\t\t\t(justify left)\n\t\t\t)\n\t\t)\n'
                     '\t\t(property "Value" "X"\n\t\t\t(at 0 -5.08 0)\n\t\t\t(hide yes)\n\t\t)\n\t)\n\t(symbol "Y"\n\t\t(property "Value" "Y"\n\t\t\t(at 1 2 0)\n\t\t)\n\t)\n)\n')
        assert lib_fields(lp, "X") == {"Reference": (-2.54, 5.08, 0.0, "left")} and lib_fields(lp, "Z") == {} and lib_fields(None, "X") == {}
    # 7) 늘어놓기: A4 가로를 넘으면 다음 줄, 세로까지 넘으면 실패
    pos, ok = pack([(100, 50), (100, 50), (100, 50)], "A4")
    assert ok and pos[0] == (BORDER, BORDER) and pos[2][0] == BORDER and pos[2][1] > BORDER
    assert not pack([(100, 150)] * 4, "A4")[1] and pack([(100, 60)] * 4, "A3")[1]
    # 빈자리 채우기: 줄 맞춤은 넘치는 크기(높은 블록 하나 + 낮은 블록 셋)가 A4 에 들어가고, 블록끼리 gap 이상 떨어지며 표제란을 피함
    sz = [(120, 150), (100, 40), (100, 40), (100, 40)]
    assert not pack(sz, "A4")[1]
    pos, ok = pack_fill(sz, "A4", 12.7)
    rs = [(x, y, x + w, y + h) for (x, y), (w, h) in zip(pos, sz)]
    W, H = PAPER["A4"]
    assert ok and not any(hit(r, (W - BORDER - TITLE[0], H - BORDER - TITLE[1], W - BORDER, H - BORDER)) for r in rs)
    assert all(not hit((a[0] - 12.69, a[1] - 12.69, a[2] + 12.69, a[3] + 12.69), b) for i, a in enumerate(rs) for b in rs[i + 1:])
    # 흐름 순서 열 쌓기: 줄 맞춤은 넘치는 크기가 들어가고, 다음 블록은 앞 블록 오른쪽·아래 또는 다음 줄 왼쪽 끝, 블록 간격 BLOCK_GAP 이상
    sz = [(68, 56), (84, 43), (66, 53), (36, 53), (119, 99), (13, 20)]
    assert not pack(sz, "A4")[1]
    pos, ok = pack_flow(sz, "A4")
    rs = [(x, y, x + w, y + h) for (x, y), (w, h) in zip(pos, sz)]
    assert ok and all(b[0] >= a[2] - 1e-6 or b[1] >= a[3] - 1e-6 or (b[0] == BORDER and b[1] > rs[0][3]) for a, b in zip(rs, rs[1:]))
    g = BLOCK_GAP - 0.01
    assert all(not hit((a[0] - g, a[1] - g, a[2] + g, a[3] + g), b) for i, a in enumerate(rs) for b in rs[i + 1:])
    assert all(r[2] <= W - BORDER + 1e-6 and r[3] <= H - BORDER + 1e-6 for r in rs)
    assert not any(hit(r, (W - BORDER - TITLE[0], H - BORDER - TITLE[1], W - BORDER, H - BORDER)) for r in rs)
    # 격자 어긋남 늘어놓기: 실제 상자 + 어긋남이면 왼쪽 끝 - 어긋남이 격자 배수, 상자 사이 BLOCK_GAP 이상, 칸 경계로 넓힌 크기보다 줄 폭이 좁음
    sz, of = [(67.3, 54.0), (59.7, 26.7), (86.4, 61.3)], [(1.0, 0.5), (2.0, 1.27), (0.3, 0.0)]
    pos, ok = pack(sz, "A4", of)
    assert ok and all(abs((p[0] - o[0]) / G - round((p[0] - o[0]) / G)) < 1e-6 for p, o in zip(pos, of))
    assert all(b[0] - (a[0] + w) >= BLOCK_GAP - 1e-6 for a, b, (w, _) in zip(pos, pos[1:], sz)) and all(p[1] < BORDER + G for p in pos)
    cells = [((math.ceil((o[0] + w) / G - 1e-9)) * G, h) for (w, h), o in zip(sz, of)]
    assert pack(cells, "A4")[0][2][1] > BORDER + G  # 칸 경계로 넓히면 셋째 블록이 다음 줄로 밀림
    fp, ok = pack_flow(sz, "A4", off=of)
    assert ok and all(abs((p[1] - o[1]) / G - round((p[1] - o[1]) / G)) < 1e-6 for p, o in zip(fp, of))
    # 8) 다중 유닛: unit 1 부품이면 유닛 1·공통 핀만 계산, 유닛 2 핀이 넷에 있으면 남은 일
    OPA = [dict(number=n, x=x, y=y, orientation=o, unit=u) for n, x, y, o, u in
           [("1", 7.62, 0, 180, 1), ("2", -7.62, -2.54, 0, 1), ("3", -7.62, 2.54, 0, 1),
            ("6", -7.62, -2.54, 0, 2), ("7", 7.62, 0, 180, 2), ("4", -2.54, -7.62, 90, 3), ("8", -2.54, 7.62, 270, 3)]]
    it = dict(components=[dict(ref="U1", lib_id="X:OPA"), dict(ref="R1", lib_id="Device:R"), dict(ref="R2", lib_id="Device:R")],
              nets=[dict(name="A", pins=["U1:2", "R1:1"]), dict(name="B", pins=["U1:6", "R2:1"])])
    res = plan(it, {"X:OPA": OPA, "Device:R": R}, K, "A4")
    assert res["fail"] and any("U1:6(유닛 2)" in t for t in res["todo"]) and "R1" in res["place"]
    assert slash_nets(dict(nets=[dict(name="/JACK", pins=[]), dict(name="VIN", pins=[])])) == ["/JACK"]
    print("selftest 통과")


# 7. 실행
def slash_nets(intent):  # 앞에 / 가 붙은 넷 이름 목록. sch apply 가 / 를 {slash} 로 바꿔 넷이 /{slash}VIN 이 되고 PCB 까지 그 이름으로 감
    return [n["name"] for n in intent.get("nets", []) if n["name"].startswith("/")]


def die(msg):  # 실행 못 함: 종료 코드 2
    print(msg, file=sys.stderr)
    sys.exit(2)


def sym_pins(lib_id):  # kce lib sym show 의 (핀 목록(모든 유닛, 기본 모양), 필드 자리 lib_fields). 실패는 RuntimeError
    r = subprocess.run(["kce", "--json", "lib", "sym", "show", lib_id], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=KCE_TIMEOUT)
    js = kpaths.kce_json(r.stdout, r.stderr)
    if not isinstance(js, dict) or js.get("error"):
        raise RuntimeError("kce lib sym show %s 실패: %s" % (lib_id, kpaths.kce_error(r.stdout, r.stderr, r.returncode)[:200]))
    return [p for p in js.get("pins", []) if p.get("body_style", 1) in (0, 1)], lib_fields(js.get("library_path"), lib_id.split(":")[-1])


def lib_fields(path, name):
    """기호 라이브러리 파일에서 보이는 Reference·Value 필드 자리 {이름: (x, y, 각도, 정렬)} 를 돌려주는 함수(기호 좌표계).
    파일을 못 읽거나 기호가 없으면 빈 dict(글자 자리 없이 계산)"""
    try:
        text = open(path, encoding="utf-8").read()
    except (OSError, TypeError, ValueError):
        return {}
    m = re.search(r'\n\t\(symbol "%s"\n' % re.escape(name), text)
    if not m:
        return {}
    end = text.find('\n\t(symbol "', m.end())
    seg, out = text[m.end():end if end > 0 else len(text)], {}
    for f in re.finditer(r'\(property "(Reference|Value)" "[^"]*"\n\t+\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\t\)', seg, re.S):
        if "(hide yes)" not in f.group(5):
            j = re.search(r"\(justify[^)]*(left|right)", f.group(5))
            out[f.group(1)] = (float(f.group(2)), float(f.group(3)), float(f.group(4)), j.group(1) if j else "")
    return out


def main(a):
    paper, dry, path = None, False, None
    i = 0
    while i < len(a):
        if a[i] == "--dry-run":
            dry = True
        elif a[i] == "--paper" and i + 1 < len(a) and a[i + 1] in PAPER:
            paper = a[i + 1]
            i += 1
        elif a[i].startswith("--") or path:
            die("실행 못 함: 알 수 없는 인자 %s\n사용: python schplace.py <intent.json> [--paper A4|A3|A2|A1] [--dry-run]" % a[i])
        else:
            path = a[i]
        i += 1
    if not path or not os.path.isfile(path):
        die("실행 못 함: intent.json 경로가 필요함")
    if not shutil.which("kce"):
        die("실행 못 함: kce 를 찾지 못함(PATH)")
    try:
        intent = json.load(open(path, encoding="utf-8"))
        K = layout.load_cfg(os.path.dirname(os.path.abspath(path)))
    except (OSError, ValueError) as ex:
        die("실행 못 함: %s" % ex)
    if slash_nets(intent):
        die("실행 못 함: intent 넷 이름 앞의 / 를 빼야 함(/{slash}이름 이 됨): %s" % ", ".join(slash_nets(intent)))
    libs = sorted({c["lib_id"] for c in intent["components"]})
    try:
        with ThreadPoolExecutor(4) as ex:
            info = dict(zip(libs, ex.map(sym_pins, libs)))
    except (RuntimeError, subprocess.TimeoutExpired) as ex:
        die("실행 못 함: %s" % ex)
    print("1) 부품 %d개, 기호 %d종 핀 조회" % (len(intent["components"]), len(libs)))
    res = plan(intent, {k: v[0] for k, v in info.items()}, K, paper, {k: v[1] for k, v in info.items()})
    print("2) 블록 %d개 (왼쪽 위 좌표, 크기, 붙은 부품), 용지 %s" % (len(res["lines"]) - sum(1 for l in res["lines"] if not l.startswith("  ")), res["paper"]))
    print("\n".join(res["lines"]))
    for c in intent["components"]:
        if c["ref"] in res["place"]:
            x, y, ang = res["place"][c["ref"]]
            c["at"], c["angle"] = [x, y], ang
    if dry:
        print("3) --dry-run: intent.json 은 그대로")
    else:
        shutil.copy(path, path + ".bak")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(intent, fh, ensure_ascii=False, indent=1)
        print("3) 저장: %s (이전 내용 %s.bak), style.json 의 \"paper\" 는 \"%s\"" % (path, path, res["paper"]))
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
