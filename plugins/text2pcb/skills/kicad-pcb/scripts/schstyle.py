# 회로도 정리 그리기: intent.json(전체 넷리스트) + style.json(배치·전원 심볼·실선) → 빈 회로도에서 다시 그리고 검증
# 사용: python schstyle.py <프로젝트 폴더> <intent.json> <style.json> [--force]
#       python schstyle.py --selftest
#   style.json = {"paper":"A4",
#                 "place":{"U1":[152.4,88.9,0], ...},            # REF: [x, y, 각도], 2.54 배수
#                 "power":{"GND":"power:GND","+3V3":"power:+3V3"}, # 이 넷의 모든 핀에 짧은 선 + 전원 심볼
#                 "power_wires":[["U2:4","U2:1","vh"]],          # 같은 전원 넷 핀끼리 실선, 뒤 핀은 심볼 생략
#                   없으면 같은 부품·같은 변에서 이웃한(간격 5.08 이하, 사이에 다른 핀 없음) 같은 전원 넷 핀을 자동으로 묶음
#                 "auto_power_wires":false,                        # 자동 묶기 끄기
#                 "stubs":{"J2:2":7.62},                           # 핀별 선 길이 고정 [mm]. 없으면 전원 심볼(이름 글자 포함)이
#                                                                  # 부품 몸체·Reference·Value·라벨·다른 전원 심볼과 겹칠 때 선을 2.54 씩(최대 +10.16) 늘리거나
#                                                                  # 가로 핀이면 심볼을 반대로 세워 피함. 못 피하면 "겹침:" 목록 출력(종료 코드에는 영향 없음)
#                 "pwr_flags":["J1:A4"],                           # 이 핀의 전원 심볼 옆에 PWR_FLAG. 깃발(PWR_FLAG 글자 포함)·잇는 선이 위 장애물과 겹치면
#                                                                  # 반대쪽, 간격 7.62 → 10.16 → 12.7, 깃발 뒤집기, 전원 심볼 위·아래(바로, 또는 심볼 옆으로 꺾어),
#                                                                  # 간격 15.24 → 20.32 로 옮김. 용지 테두리·표제란·다른 선·핀도 피함. 그래도 막히면 같은 넷의 가까운 다른
#                                                                  # 전원 심볼 옆에 둠(ERC 는 넷 어디든 같음). 못 피하면 "겹침:" 목록
#                 "wires":{"SW":{"pairs":[["U2:3","L1:1"]],"label":true}},  # 실선으로만 잇는 넷(쌍이 넷의 모든 핀을 이어야 함)
#                   label: true(첫 핀) | "REF:PIN" | [x, y, 각도] | false
#                 "fields":{"L1":{"Reference":[81.28,119.38],"Value":[81.28,121.92]}},  # 필드 위치 지정. 없으면 글자가 겹치는 IC(핀 셋 이상)는 빈자리로 자동 이동
#                 "texts":[["USB-C INPUT",25.4,30.48,2.0]],        # 블록 제목 [글자, x, y, 크기]
#                 "title":{"title":"...","date":"2026-12-05","rev":"1"}}
#   나머지 넷은 sch apply 가 넷 라벨로 잇는다. 끝에 sch verify(전체 intent)·ERC 를 돌려 하나라도 실패하면 종료 코드 1
#   wire·power 는 kce 넷 합침 검사 없이 그리고(약 3배 빠름), verify 가 어긋나면 검사를 켜고 한 번 더 그려 합친 단계를 kce 오류로 알림
#   겹침이 있으면 목록만 내고 회로도를 바꾸지 않은 채 종료 코드 1 (부품 150개 보드에서 약 10초, 다 그리면 75초). --force 는 겹침을 두고 그림
#   덮어쓰기 전 기존 회로도를 <이름>.kicad_sch.bak 으로 남긴다
import sys, os, re, json, math, glob, uuid, shutil, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
import kpaths
from schplace import CHAR, BODY, POWER_HALF, POWER_LEN, LABEL_CHAR, BORDER, PAPER, TITLE, hit, slash_nets

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
STUB = 2.54  # [mm] 핀 끝 ~ 전원 심볼 사이 선 길이
FLAG_GAP = 7.62  # [mm] 전원 심볼 ~ PWR_FLAG 가로 간격 (5.08 은 두 이름 글자가 겹침)
BUNDLE = 5.08  # [mm] 자동 묶기 핀 간격 상한
WIRE_PAD = 0.1  # [mm] 선·핀 점 상자 반폭 (닿기만 해도 겹침으로 보게)
PIN_LEN = 2.54  # [mm] 핀 선 길이 (KiCad 표준 심볼 대부분), 글자가 핀 선·핀 번호에 걸치는지 볼 때 씀
PIN_PAD = 0.3  # [mm] 핀 선 상자 반폭
FIELD_ROWS = 6  # 글자 자리를 찾을 줄 수(몸체 위아래 각각, 2.54 간격)
STUB_MORE = 4  # 겹침 피하기에서 선을 STUB 씩 늘리는 최대 횟수 (임의 값, 큰 보드에서 확인 후 조정 필요)


# 1. 순수 계산 (자체 검사 대상)
def power_angle(lib_id, outward):
    """전원 심볼 회전: GND 는 아래, 전원 레일은 위를 향하게. 핀이 반대쪽을 보면 180"""
    gnd = "GND" in lib_id.upper()
    if outward == [0, -1]:
        return 180 if gnd else 0
    if outward == [0, 1]:
        return 0 if gnd else 180
    return 0


def label_angle(outward):
    return {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}[tuple(outward)]


def wired_ok(net_pins, pairs):
    """쌍이 넷의 모든 핀을 하나로 잇는지(다른 넷 핀이 섞이지 않았는지) 확인하는 함수"""
    parent = {p: p for p in net_pins}

    def find(p):
        while parent[p] != p:
            p = parent[p]
        return p
    for a, b, *_ in pairs:  # 세 번째 값은 배선 방향(hv/vh)
        if a not in parent or b not in parent:
            return False
        parent[find(a)] = find(b)
    return len({find(p) for p in net_pins}) == 1


def fast(step):
    """wire·power 단계에 --allow-merge 를 붙이는 함수. kce 의 단계별 넷 합침 검사(단계당 넷리스트 2회 내보내기, 약 1초)를 끄고 끝의 sch verify 로 대신함.
    connect 는 이 값으로 배선 경로를 바꾸므로(켜면 다른 넷 핀을 지나감) 그대로 둠"""
    return step + ["--allow-merge"] if step[:2] in (["sch", "wire"], ["sch", "power"]) else step


def wrong_symbols(power, nets):
    """style.power 에서 심볼 이름이 회로의 다른 넷 이름이거나 다른 넷과 같은 심볼을 쓰는 짝을 돌려주는 함수"""
    name = lambda lib: lib.split(":")[-1]
    return ["%s → %s" % (n, lib) for n, lib in power.items()
            if name(lib) != n and (name(lib) in nets or any(m != n and name(l) == name(lib) for m, l in power.items()))]


def nc_only(ver):
    """verify 불일치가 no_connect 에 빠진 핀뿐이면 그 핀 목록, 아니면 None 을 돌려주는 함수.
    빠진 핀은 KiCad 가 'unconnected-(...)' 이름의 한 핀 넷으로 내보내 extra_nets 에만 나타남"""
    extra = ver.get("extra_nets") or []
    if not extra or any(ver.get(k) for k in ("missing_nets", "missing_components")):
        return None
    if all(e["name"].startswith("unconnected-") and len(e["pins"]) == 1 for e in extra):
        return [e["pins"][0] for e in extra]
    return None


def bundle(pins, pnet):
    """같은 부품·같은 변에서 이웃한(간격 BUNDLE 이하) 같은 전원 넷 핀을 잇는 쌍 [[앞, 뒤, "hv"]] 과 심볼을 생략할 핀 집합을 돌려주는 함수.
    pins = {"REF:PIN": {x, y, outward}}. 변의 모든 핀을 위치순으로 늘어놓고 바로 옆끼리만 이어 사이 핀을 지나가는 선이 없게 함.
    같은 자리에 겹친 핀(USB-C VBUS 묶음)은 한 자리로 보고, 그 자리의 핀이 모두 같은 넷일 때만 묶음"""
    side = {}
    for k, p in pins.items():
        o = tuple(p["outward"])
        line, along = (p["x"], p["y"]) if o[0] else (p["y"], p["x"])  # 가로로 나가는 핀은 x 가 같은 변
        side.setdefault((k.split(":")[0], o, round(line, 3)), {}).setdefault(round(along, 3), []).append(k)
    pairs, skip = [], set()
    for pos in side.values():
        ks = sorted(pos)
        for a, b in zip(ks, ks[1:]):
            na, nb = {pnet.get(k) for k in pos[a]}, {pnet.get(k) for k in pos[b]}
            if len(na) == 1 and na == nb and None not in na and b - a <= BUNDLE + 1e-6:
                pairs.append([sorted(pos[a])[0], sorted(pos[b])[0], "hv"])
                skip |= set(pos[b])
    return sorted(pairs), skip


def text_box(x, y, ang, n, just="", w=CHAR):
    """글자 n 개(한 글자 폭 w)의 상자를 돌려주는 함수. ang 은 화면 기준 글자 방향 [도], just 는 left/right/그 외 가운데"""
    d = (round(math.cos(math.radians(ang))), -round(math.sin(math.radians(ang))))
    L = n * w
    s0, s1 = (0, L) if "left" in just else (-L, 0) if "right" in just else (-L / 2, L / 2)
    xs, ys = (x + d[0] * s0, x + d[0] * s1), (y + d[1] * s0, y + d[1] * s1)
    hx, hy = (CHAR / 2 if d[0] == 0 else 0), (CHAR / 2 if d[1] == 0 else 0)
    return (min(xs) - hx, min(ys) - hy, max(xs) + hx, max(ys) + hy)


def body_box(pl, at):
    """핀 연결점 범위를 핀 없는 쪽으로 BODY 만큼 넓힌 몸체 상자를 돌려주는 함수(schplace.shape 의 첫 상자에서 MARGIN 뺀 것). 핀 없는 기호는 at 둘레 BODY"""
    if not pl:
        return (at[0] - BODY, at[1] - BODY, at[0] + BODY, at[1] + BODY)
    xs, ys, sides = [p["x"] for p in pl], [p["y"] for p in pl], {tuple(p["outward"]) for p in pl}
    return (min(xs) - (0 if (-1, 0) in sides else BODY), min(ys) - (0 if (0, -1) in sides else BODY),
            max(xs) + (0 if (1, 0) in sides else BODY), max(ys) + (0 if (0, 1) in sides else BODY))


def power_box(ex, ey, lib, angle, net):
    """선 끝 (ex, ey) 에 선 전원 심볼(이름 글자 포함) 상자를 돌려주는 함수. GND 는 회전 0 이 아래, 레일은 회전 0 이 위"""
    h = max(POWER_HALF, len(net) * CHAR / 2)
    L = POWER_LEN - STUB
    up = ("GND" in lib.upper()) == (angle == 180)
    return (ex - h, ey - L, ex + h, ey) if up else (ex - h, ey, ex + h, ey + L)


def title_box(t, x, y, size):
    """블록 제목 글자 상자를 돌려주는 함수 (kce sch text 는 왼쪽 아래 기준, 글자 폭은 크기와 같다고 봄)"""
    return (x, y - size, x + len(t) * size, y)


def field_clashes(obst, got):
    """보이는 Reference·Value 글자가 다른 부품의 글자·몸체, 블록 제목, 또는 핀이 셋 이상인 자기 부품의 핀 선과 겹치는 곳 목록을 돌려주는 함수.
    got = {ref: kce sch pins 결과}. 2핀 수동 부품은 글자가 핀 옆에 붙는 것이 정상이라 자기 핀은 보지 않음"""
    fields = [o for o in obst if o[2] and not o[3]]
    out = ["%s ↔ %s" % (a[1], b[1]) for i, a in enumerate(fields) for b in fields[i + 1:] if a[2] != b[2] and hit(a[0], b[0])]
    out += ["%s ↔ %s" % (a[1], b[1]) for a in fields for b in obst if (b[3] or b[1].startswith("제목")) and a[2] != b[2] and hit(a[0], b[0])]
    for a in fields:
        pl = got.get(a[2], [])
        for p in pl if len(pl) > 2 else []:
            o = p["outward"]
            x0, y0, x1, y1 = seg_box(p["x"], p["y"], p["x"] - o[0] * PIN_LEN, p["y"] - o[1] * PIN_LEN)
            w, h = (PIN_PAD if o[0] == 0 else 0), (PIN_PAD if o[1] == 0 else 0)
            if hit(a[0], (x0 - w, y0 - h, x1 + w, y1 + h)):
                out.append("%s ↔ 자기 핀 %s" % (a[1], p["number"]))
                break
    return out


def free_fields(s, refs, got, obst):
    """refs 부품마다 Reference, Value 두 줄이 아무것과도 겹치지 않는 가까운 자리를 찾아 {ref: {필드: [x, y]}} 로 돌려주는 함수(못 찾은 부품은 뺌).
    IC 기호의 기본 글자 자리는 위아래로 난 핀 위라서, 몸체 위쪽 줄부터 왼쪽→오른쪽, 그다음 아래쪽 줄을 봄"""
    base = {}  # 글자 기준점이 (0, 0) 일 때의 상자
    for b, d, r in sch_texts(s, {r: {"Reference": [0, 0], "Value": [0, 0]} for r in refs})[1]:
        if r in refs:
            base.setdefault(r, {})[d.split()[-1]] = b
    out, obst = {}, [o for o in obst if o[3] or o[2] not in refs]
    for r in refs:
        x0, y0, x1, y1 = body_box(got[r], (0, 0))
        rows = [y for k in range(FIELD_ROWS) for y in (y0 - CHAR - STUB * (k + 1), y1 + CHAR + STUB * k)]
        cols = [x0 + STUB * k for k in range(int((x1 - x0) / STUB) + 1)]
        for x, y in ((x, y) for y in rows for x in cols):
            spot = {f: [round(x - b[0], 2), round(y + (STUB if f == "Value" else 0), 2)] for f, b in base.get(r, {}).items()}
            boxes = [((b[0] + spot[f][0], b[1] + spot[f][1], b[2] + spot[f][0], b[3] + spot[f][1]), "%s %s" % (r, f), r, False) for f, b in base.get(r, {}).items()]
            if boxes and not any(hit(b[0], o[0]) for b in boxes for o in obst):
                out[r] = spot
                obst += boxes
                break
    return out


def seg_box(x0, y0, x1, y1):
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def pick_spot(p, net, lib, st0, fixed, obst, own):
    """전원 심볼 자리 (선 길이, 회전, 겹친 장애물 설명 또는 None) 를 고르는 함수.
    후보: 기본 회전으로 선 st0, st0+STUB …(fixed 면 st0 만), 그다음 가로 핀이면 반대 회전으로 같은 길이들. 심볼 상자는 장애물 obst [(상자, 설명, 주인 ref, 몸체 여부)] 전부,
    선은 다른 부품 몸체와 겹치지 않는 첫 후보. 모두 겹치면 기본 자리(st0, 기본 회전)와 첫 장애물"""
    o = p["outward"]
    a0 = power_angle(lib, o)
    lens = [st0] if fixed else [st0 + i * STUB for i in range(STUB_MORE + 1)]
    angs = [a0, 180 - a0] if o[1] == 0 else [a0]
    first = None
    for a in angs:
        for L in lens:
            ex, ey = p["x"] + o[0] * L, p["y"] + o[1] * L
            pb, sb = power_box(ex, ey, lib, a, net), seg_box(p["x"], p["y"], ex, ey)
            bad = next((d for b, d, r, body in obst if (r != own or not body) and hit(pb, b)), None) or \
                next((d for b, d, r, body in obst if body and r != own and hit(sb, b)), None)
            if bad is None:
                return L, a, None
            first = first or bad
    return st0, a0, first


def pick_flag(ex, ey, lib, net, obst):
    """PWR_FLAG 자리 (선 꺾임점 목록 [(ex, ey), …, 깃발 자리], 회전, 겹친 장애물 설명 또는 None) 를 고르는 함수. (ex, ey) 는 전원 심볼 연결점.
    후보 순서: 가로 간격 FLAG_GAP·+2.54·+5.08 의 오른쪽·왼쪽, 같은 자리에 깃발을 뒤집어서, 그다음 같은 간격들로 위(깃발 위)·아래(깃발 아래),
    마지막으로 가로 간격 +7.62·+10.16·+12.7 (기본 방향, 뒤집어서). 위·아래는 바로 위·아래, 그다음 자기 심볼(이름 글자 포함) 옆으로 비켜 꺾은 자리.
    깃발 상자(PWR_FLAG 글자 포함)와 잇는 선 조각 모두 장애물 obst 전부와 판정(자기 전원 심볼, 다른 선·핀 점 포함). 모두 겹치면 기본 자리와 첫 장애물"""
    fa = 180 if "GND" in lib.upper() else 0  # GND 쪽 깃발은 아래로 (위로 세우면 부품 값 글자와 겹침)
    near, far = [FLAG_GAP + i * STUB for i in range(3)], [FLAG_GAP + i * STUB for i in range(3, 6)]
    side = STUB * math.ceil(max(POWER_HALF, len(net) * CHAR / 2) / STUB - 1e-6) + STUB  # 자기 심볼 반폭 + 한 칸
    flat = lambda gs: [([(ex, ey), (ex + s * g, ey)], a) for a in (fa, 180 - fa) for g in gs for s in (1, -1)]
    cands = flat(near) + [([(ex, ey), (ex + dx, ey), (ex + dx, ey + v * g)] if dx else [(ex, ey), (ex, ey + v * g)], 0 if v < 0 else 180)
                          for g in near for dx in (0, side, -side) for v in (-1, 1)] + flat(far)
    first = None
    for pts, a in cands:
        boxes = [power_box(*pts[-1], "power:PWR_FLAG", a, "PWR_FLAG")] + [seg_box(*p, *q) for p, q in zip(pts, pts[1:])]
        bad = next((d for b, d, r, body in obst for fb in boxes if hit(fb, b)), None)
        if bad is None:
            return pts, a, None
        first = first or bad
    return cands[0] + (first,)


def pad(b):
    return (b[0] - WIRE_PAD, b[1] - WIRE_PAD, b[2] + WIRE_PAD, b[3] + WIRE_PAD)


def line_boxes(s, pins):
    """회로도 파일 글의 선과 핀 연결점을 장애물 형식으로 돌려주는 함수. 깃발 선이 다른 넷 선·핀을 지나거나 끝이 닿아 넷이 합쳐지는 것을 막음"""
    ws = re.findall(r'\(wire\s+\(pts\s+\(xy ([-\d.]+) ([-\d.]+)\)\s+\(xy ([-\d.]+) ([-\d.]+)\)', s)
    return [(pad(seg_box(*map(float, w))), "선", None, False) for w in ws] +         [(pad((p["x"], p["y"], p["x"], p["y"])), "핀 " + k, None, False) for k, p in pins.items()]


def edge_boxes(paper):
    """용지 테두리 띠(BORDER 바깥)와 오른쪽 아래 표제란 상자를 장애물 형식으로 돌려주는 함수. 모르는 용지면 빈 목록"""
    if paper not in PAPER:
        return []
    W, H, F = *PAPER[paper], 1e4
    return [((-F, -F, F, BORDER), "용지 테두리", None, False), ((-F, H - BORDER, F, F), "용지 테두리", None, False),
            ((-F, -F, BORDER, F), "용지 테두리", None, False), ((W - BORDER, -F, F, F), "용지 테두리", None, False),
            ((W - BORDER - TITLE[0], H - BORDER - TITLE[1], W, H), "표제란", None, False)]


def sch_texts(s, moved=None):
    """회로도 파일 글에서 부품 자리·글자 상자를 읽는 함수. 돌려줌: {ref: (x, y)}, [(상자, 설명, 주인 ref)] (보이는 Reference·Value, 넷 라벨).
    필드 화면 방향 = 필드 각도 + 부품 각도, justify 는 그 방향 기준. moved = style fields({ref: {필드: [x, y]}}), 나중에 옮길 필드는 그 자리로 판정"""
    # shortcut: 부품 mirror 와 글자 크기 1.27 외 글꼴은 무시함, 그런 기호가 겹침 판정을 틀리면 effects 를 읽도록 바꿔야 함
    at, boxes = {}, []
    for m in re.finditer(r'\n\t\(symbol\n\t\t\(lib_id "[^"]*"\)\n\t\t\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\)', s, re.S):
        sx, sy, sa, body = float(m.group(1)), float(m.group(2)), float(m.group(3)), m.group(4)
        ref = re.search(r'\(property "Reference" "([^"]*)"', body)
        if not ref or ref.group(1).startswith("#"):
            continue
        ref = ref.group(1)
        at[ref] = (sx, sy)
        for f in re.finditer(r'\(property "(Reference|Value)" "([^"]*)"\n\t+\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\t\)', body, re.S):
            if "(hide yes)" in f.group(6):
                continue
            j = re.search(r"\(justify ([^)]*)\)", f.group(6))
            fx, fy = (moved or {}).get(ref, {}).get(f.group(1)) or (float(f.group(3)), float(f.group(4)))
            b = text_box(fx, fy, float(f.group(5)) + sa, len(f.group(2)), j.group(1) if j else "")
            boxes.append((b, "%s %s" % (ref, f.group(1)), ref))
    for m in re.finditer(r'\n\t\((?:label|global_label) "([^"]*)"\n\t\t\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)', s):
        boxes.append((text_box(float(m.group(2)), float(m.group(3)), float(m.group(4)), len(m.group(1)), "left", LABEL_CHAR), "라벨 " + m.group(1), None))
    return at, boxes


def selftest():
    assert wrong_symbols({"GND": "power:GND", "+3V3A": "power:+3V3", "VIN": "power:VCC"}, ["GND", "+3V3", "+3V3A", "VIN"]) == ["+3V3A → power:+3V3"]
    assert len(wrong_symbols({"A": "power:VCC", "B": "power:VCC"}, ["A", "B"])) == 2
    assert power_angle("power:GND", [0, 1]) == 0 and power_angle("power:GND", [0, -1]) == 180
    assert power_angle("power:+3V3", [0, -1]) == 0 and power_angle("power:+3V3", [0, 1]) == 180
    assert power_angle("power:+5V", [1, 0]) == 0
    assert label_angle([-1, 0]) == 180 and label_angle([0, 1]) == 270
    assert wired_ok(["A:1", "B:1", "C:1"], [["A:1", "B:1"], ["B:1", "C:1"]])
    assert not wired_ok(["A:1", "B:1", "C:1"], [["A:1", "B:1"]])
    assert not wired_ok(["A:1", "B:1"], [["A:1", "X:1"]])
    assert wired_ok(["A:1", "B:1"], [["A:1", "B:1", "vh"]])
    assert fast(["sch", "wire", "0,0;1,1"])[-1] == "--allow-merge" and fast(["sch", "power", "GND"])[-1] == "--allow-merge"
    assert fast(["sch", "connect", "A:1", "B:1"]) == ["sch", "connect", "A:1", "B:1"] and fast(["sch", "label", "X"]) == ["sch", "label", "X"]
    nc = {"name": "unconnected-(U1-IO1-Pad39)", "pins": ["U1:39"]}
    assert nc_only({"extra_nets": [nc]}) == ["U1:39"]
    assert nc_only({"extra_nets": [nc, {"name": "/SDA", "pins": ["U1:4", "R1:1"]}]}) is None
    assert nc_only({"extra_nets": [nc], "missing_nets": [{"name": "X", "pins": ["A:1", "B:1"]}]}) is None
    assert nc_only({"match": False}) is None
    # 자동 묶기: 왼쪽 변 U2:1·U2:3(VBUS, 간격 2.54) 묶음, U4:2·U4:7(GND) 은 사이에 U4:6 이 있어 안 묶음, 다른 변·다른 부품 핀은 안 묶음
    L = lambda x, y, o=(-1, 0): {"x": x, "y": y, "outward": list(o)}
    pins = {"U2:1": L(0, 0), "U2:3": L(0, 2.54), "U2:2": L(10, 0, (1, 0)), "U4:2": L(50, 0), "U4:6": L(50, 2.54), "U4:7": L(50, 5.08),
            "J1:A4": L(80, 0), "J1:B9": L(80, 0), "J1:A9": L(80, 2.54), "J1:B4": L(80, 2.54), "C1:1": L(0, 7.62)}
    pnet = {"U2:1": "VBUS", "U2:3": "VBUS", "U2:2": "VBUS", "U4:2": "GND", "U4:7": "GND", "J1:A4": "VBUS", "J1:B9": "VBUS",
            "J1:A9": "VBUS", "J1:B4": "VBUS", "C1:1": "VBUS"}
    pr, sk = bundle(pins, pnet)
    assert pr == [["J1:A4", "J1:A9", "hv"], ["U2:1", "U2:3", "hv"]] and sk == {"U2:3", "J1:A9", "J1:B4"}
    assert wired_ok(["U2:1", "U2:3"], [pr[1]])
    pins["U2:3"]["y"] = 7.62  # 간격 7.62 는 묶지 않음
    assert bundle(pins, pnet)[0] == [["J1:A4", "J1:A9", "hv"]]
    # 글자·심볼 상자
    assert text_box(10, 10, 0, 4) == (7.46, 9.365, 12.54, 10.635)
    assert text_box(10, 10, 90, 2, "left") == (9.365, 7.46, 10.635, 10)
    assert power_box(0, 0, "power:+3V3", 0, "+3V3") == (-2.54, -5.08, 2.54, 0)
    assert power_box(0, 0, "power:GND", 0, "GND")[3] == 5.08 and power_box(0, 0, "power:GND", 180, "GND")[1] == -5.08
    assert body_box([L(0, 0), L(0, 5.08)], (5, 2.54)) == (0, -2.54, 2.54, 7.62)
    # 글자 겹침: 다른 부품의 글자·몸체만, 자기 몸체와 라벨은 빼고 봄
    fb = lambda r: (body_box([L(0, 0), L(0, 5.08)], (0, 0)), r + " 몸체", r, True)
    ob = [((0, 0, 5, 1.27), "H1 Value", "H1", False), ((4, 0, 9, 1.27), "H2 Value", "H2", False), ((0, 2, 3, 3), "H1 Reference", "H1", False),
          ((10, 0, 12, 1), "라벨 X", None, False), fb("C1")]
    assert field_clashes(ob, {}) == ["H1 Value ↔ H2 Value", "H1 Value ↔ C1 몸체", "H1 Reference ↔ C1 몸체"], field_clashes(ob, {})
    assert field_clashes([((0, 0, 5, 1.27), "C1 Value", "C1", False), fb("C1")], {}) == []
    assert title_box("AB", 10, 20, 2.0) == (10, 18.0, 14.0, 20)
    assert field_clashes([((0, 0, 5, 1.27), "C1 Value", "C1", False), ((3, -1, 9, 0.5), "제목 X", None, False)], {}) == ["C1 Value ↔ 제목 X"]
    top = lambda n, x: {"number": n, "x": x, "y": 0, "outward": [0, -1]}
    u = [((-1, 1, 6, 2.27), "U1 Value", "U1", False)]  # 위 핀 선(y 0~2.54)에 걸친 값 글자
    assert field_clashes(u, {"U1": [top("5", 2.54), top("8", 20), top("6", 30)]}) == ["U1 Value ↔ 자기 핀 5"]
    assert field_clashes(u, {"U1": [top("1", 2.54), top("2", 20)]}) == [] and field_clashes(u, {"U1": [top("5", 7.0), top("8", 20), top("6", 30)]}) == []
    # 자리 고르기: 비면 기본 자리, 심볼 자리에 글자가 있으면 선을 늘림, 가로 핀은 심볼을 뒤집음, fixed 는 그대로 두고 겹침 알림
    up = {"x": 0, "y": 0, "outward": [0, -1]}
    assert pick_spot(up, "+3V3", "power:+3V3", STUB, False, [], "U1") == (STUB, 0, None)
    val = ((-3, -7, 3, -4), "C1 Value", "C1", False)
    assert round(pick_spot(up, "+3V3", "power:+3V3", STUB, False, [val], "U1")[0], 3) == 7.62
    assert pick_spot(up, "+3V3", "power:+3V3", STUB, True, [val], "U1") == (STUB, 0, "C1 Value")
    side = {"x": 0, "y": 0, "outward": [1, 0]}
    above = ((0, -6, 20, -1), "U2 Value", "U2", False)
    assert pick_spot(side, "+3V3", "power:+3V3", STUB, False, [above], "U2") == (STUB, 180, None)
    assert pick_spot(up, "+3V3", "power:+3V3", STUB, False, [((-3, -7, 3, -4), "U1 몸체", "U1", True)], "U1") == (STUB, 0, None)
    # 깃발 자리: 비면 오른쪽 7.62, 오른쪽 글자가 있으면 왼쪽, 양쪽이 막히면 더 먼 간격, 가로가 다 막히면 아래(자기 심볼이 위를 막음),
    # 아래도 막히면 심볼 옆으로 꺾어 위, 가까운 자리가 다 막히면 먼 가로 간격, 다 막히면 기본 자리와 겹침 알림
    me = (power_box(0, 0, "power:VBUS", 0, "VBUS"), "VBUS 심볼", None, False)
    assert pick_flag(0, 0, "power:VBUS", "VBUS", [me]) == ([(0, 0), (FLAG_GAP, 0)], 0, None)
    lab = ((3, -6, 4, -2), "라벨 CC1", None, False)
    assert pick_flag(0, 0, "power:VBUS", "VBUS", [me, lab]) == ([(0, 0), (-FLAG_GAP, 0)], 0, None)
    assert pick_flag(0, 0, "power:VBUS", "VBUS", [me, lab, ((-4, -6, -3, -2), "라벨 X", None, False)])[0][-1] == (FLAG_GAP + STUB, 0)
    wall = ((-20, -6, -3, 1), "U9 몸체", "U9", True), ((3, -6, 20, 1), "U8 몸체", "U8", True)
    assert pick_flag(0, 0, "power:VBUS", "VBUS", [me, *wall]) == ([(0, 0), (0, FLAG_GAP)], 180, None)
    far = ((8, -4, 9, -1), "라벨 CC1", None, False), ((-20, -6, -3, 6), "J1 몸체", "J1", True), ((-20, 1, 20, 20), "U6 몸체", "U6", True)
    assert pick_flag(0, 0, "power:VBUS", "VBUS", [me, *far]) == ([(0, 0), (2 * STUB, 0), (2 * STUB, -FLAG_GAP)], 0, None)
    assert pick_flag(BORDER, BORDER + STUB, "power:VBUS", "VBUS", edge_boxes("A4")) == ([(BORDER, BORDER + STUB), (BORDER + FLAG_GAP, BORDER + STUB)], 180, None)  # 왼쪽 위 구석은 뒤집어서
    ring = [((2, -20, 14, -0.5), "A", None, False), ((2, 0.5, 14, 20), "B", None, False), ((-14, -20, -1, 20), "C", None, False)]
    assert pick_flag(0, 0, "power:VBUS", "VBUS", ring) == ([(0, 0), (FLAG_GAP + 5 * STUB, 0)], 0, None)  # 가까운 자리가 다 막히면 먼 가로 간격
    ln = line_boxes('\n\t(wire\n\t\t(pts\n\t\t\t(xy 0 0) (xy 10 0)\n\t\t)', {"R1:1": {"x": 5, "y": 5}})
    assert [d for b, d, r, body in ln] == ["선", "핀 R1:1"] and ln[1][0] == pad((5, 5, 5, 5))
    assert pick_flag(0, 3, "power:VBUS", "VBUS", ln) == ([(0, 3), (-FLAG_GAP, 3)], 0, None)  # 오른쪽 깃발은 다른 선에 닿음
    assert edge_boxes("B5") == [] and edge_boxes("A4")[-1][0][:2] == (297 - BORDER - TITLE[0], 210 - BORDER - TITLE[1])
    assert pick_flag(0, 0, "power:GND", "GND", [((-20, -20, 20, 20), "U7 몸체", "U7", True)]) == ([(0, 0), (FLAG_GAP, 0)], 180, "U7 몸체")
    s = ('\n\t(symbol\n\t\t(lib_id "Device:R")\n\t\t(at 10 20 0)\n\t\t(property "Reference" "R1"\n\t\t\t(at 12 20 90)\n\t\t\t(effects)\n\t\t)'
         '\n\t\t(property "Value" "1k"\n\t\t\t(at 10 20 90)\n\t\t\t(hide yes)\n\t\t)\n\t)\n\t(label "SDA"\n\t\t(at 0 0 180)\n')
    at, bx = sch_texts(s)
    assert sch_texts(s, {"R1": {"Reference": [50, 50]}})[1][0][0][0] == 50 - CHAR / 2
    ic = ('\n\t(symbol\n\t\t(lib_id "X:U")\n\t\t(at 0 0 0)\n\t\t(property "Reference" "U1"\n\t\t\t(at 0 -9 0)\n\t\t\t(effects)\n\t\t)'
          '\n\t\t(property "Value" "ABCDEF"\n\t\t\t(at 0 -7 0)\n\t\t\t(effects)\n\t\t)\n\t)\n')
    ipin = {"U1": [{"number": str(i), "x": x, "y": -10.16, "outward": [0, -1]} for i, x in enumerate((-5.08, 0, 5.08))]}
    pin_ob = [((x - 0.1, -14, x + 0.1, -10.16), "핀", None, False) for x in (-5.08, 0, 5.08)]
    got_f = free_fields(ic, ["U1"], ipin, pin_ob)["U1"]
    moved_b = [b for b, _, r in sch_texts(ic, {"U1": got_f})[1]]
    assert len(moved_b) == 2 and not any(hit(b, o[0]) for b in moved_b for o in pin_ob) and not hit(*moved_b), got_f
    assert free_fields(ic, ["U1"], ipin, [((-99, -99, 99, 99), "막힘", None, False)]) == {}
    assert at == {"R1": (10.0, 20.0)} and [b[1] for b in bx] == ["R1 Reference", "라벨 SDA"] and bx[1][0][0] == -3 * LABEL_CHAR
    # 복제: 원본은 두고 자리, 글자 자리, uuid 만 바뀐 심볼을 돌려줌.
    gnd = '\n\t(symbol\n\t\t(lib_id "power:GND")\n\t\t(at 20 25 90)\n\t\t(unit %d)\n\t\t(uuid "a")\n\t\t(property "Reference" "%s"\n\t\t\t(at 20 31.35 0)\n\t\t)\n\t)'
    c = copies(gnd % (1, "#PWR?"), {(20.0, 25.0): [(30.5, 20.0)]}, new=lambda: "b")
    assert "(at 30.5 20 90)" in c and "(at 30.5 26.35 0)" in c and '(uuid "b")' in c and c.count("(symbol") == 1, c
    print("selftest ok")


# 2. kce 호출
def kce(proj, *args):
    r = subprocess.run(["kce", "--json", "-p", proj, *args], capture_output=True, text=True, encoding="utf-8")
    js = kpaths.kce_json(r.stdout)
    if js is not None:
        return js
    sys.exit("kce %s 실패: %s" % (" ".join(args), kpaths.kce_error(r.stdout, r.stderr, r.returncode)))  # 실패하면 오류 JSON 은 표준오류에 있음


def run_steps(proj, steps):
    """단계 목록을 kce run 한 번으로 실행하고 단계별 결과 목록을 돌려주는 함수. 실패하면 그 단계를 알리고 끝냄"""
    if not steps:
        return []
    plan = os.path.join(proj, ".schstyle-plan.json")
    json.dump({"version": 1, "steps": [{"args": t} for t in steps]}, open(plan, "w", encoding="utf-8"))
    res = kce(proj, "run", plan)
    os.remove(plan)
    if res.get("error"):
        d = res.get("details") or {}
        sys.exit("kce run 실패: %s%s" % (res["error"], " (단계 %s: %s)" % (d.get("step"), " ".join(d.get("args") or [])) if d.get("step") else ""))
    return res["steps"]


SYMBOL = re.compile(r'\n\t\(symbol\n\t\t\(lib_id "([^"]*)"\)\n\t\t\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\)', re.S)


def copies(s, spots, new=uuid.uuid4):
    """회로도 파일 글 s 의 심볼을 복제한 글을 돌려주는 함수. spots = {원본 (x, y): [(x, y), ...]}"""
    num = lambda v: ("%.4f" % v).rstrip("0").rstrip(".")
    out = []
    for m in SYMBOL.finditer(s):
        x0, y0 = float(m[2]), float(m[3])
        for x, y in spots.get((x0, y0), []):
            t = re.sub(r"\(at ([-\d.]+) ([-\d.]+)", lambda a: "(at %s %s" % (num(float(a[1]) + x - x0), num(float(a[2]) + y - y0)), m[0])
            out.append(re.sub(r'\(uuid "[^"]*"\)', lambda a: '(uuid "%s")' % new(), t))
    return "".join(out)


def draw_power(proj, sch, steps):
    """빈 회로도에 선과 전원 심볼을 그리는 함수. 심볼은 (넷, 심볼, 각도)마다 하나만 kce 로 놓고 복제, 선은 파일에 바로 씀
    (단계마다 회로도 전체를 복사하는 kce run 으로는 640단계에 281초)"""
    point = lambda t: tuple(float(v) for v in t.split(","))
    kinds = {}
    for t in steps:
        if t[1] == "power":
            kinds.setdefault((t[2],) + tuple(t[5:]), []).append(t[4])
    run_steps(proj, [fast(["sch", "power", k[0], "--at", ats[0], *k[1:]]) for k, ats in kinds.items()])
    s = open(sch, encoding="utf-8").read()
    add = copies(s, {point(ats[0]): [point(a) for a in ats[1:]] for ats in kinds.values()})
    for t in steps:
        if t[1] == "wire":
            pts = [p.replace(",", " ") for p in t[2].split(";")]
            add += "".join('\n\t(wire\n\t\t(pts\n\t\t\t(xy %s) (xy %s)\n\t\t)\n\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n\t\t(uuid "%s")\n\t)' % (a, b, uuid.uuid4())
                           for a, b in zip(pts, pts[1:]))
    i = s.index("\n\t(sheet_instances")
    open(sch, "w", encoding="utf-8").write(s[:i] + add + s[i:])


def blank_schematic(dst, name):
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["kce", "--json", "project", "new", "blank"], cwd=t, capture_output=True, check=True)
        s = open(os.path.join(t, "blank", "blank.kicad_sch"), encoding="utf-8").read()
    open(dst, "w", encoding="utf-8").write(s.replace("blank", name))


def main(proj, intent_path, style_path, force=False):
    intent = json.load(open(intent_path, encoding="utf-8"))
    style = json.load(open(style_path, encoding="utf-8"))
    if slash_nets(intent):
        sys.exit(print("실행 못 함: intent 넷 이름 앞의 / 를 빼야 함(/{slash}이름 이 됨): %s" % ", ".join(slash_nets(intent)), file=sys.stderr) or 2)
    pro = glob.glob(os.path.join(proj, "*.kicad_pro"))[0]
    name = os.path.splitext(os.path.basename(pro))[0]
    sch = os.path.join(proj, name + ".kicad_sch")
    nets = {n["name"]: n["pins"] for n in intent["nets"]}
    power, wires = style.get("power", {}), style.get("wires", {})
    bad = wrong_symbols(power, nets)
    if bad:
        sys.exit(print("실행 못 함: 전원 심볼의 이름이 넷 이름이 되므로 다른 넷과 합쳐짐: %s\n"
                       "  넷마다 다른 심볼을 쓰거나(+3.3VA 등), power 에서 빼서 라벨로 둘 것" % ", ".join(bad), file=sys.stderr) or 2)
    pnet = {p: n for n in power for p in nets[n]}
    pwires = style.get("power_wires", [])
    for pr in pwires:
        if pnet.get(pr[0]) is None or pnet.get(pr[0]) != pnet.get(pr[1]):
            sys.exit("power_wires %s: 같은 전원 넷 핀이 아님" % pr[:2])
    skip = {pr[1] for pr in pwires}
    for n, w in wires.items():
        if not wired_ok(nets[n], w["pairs"]):
            sys.exit("wires.%s: 쌍이 넷의 모든 핀을 잇지 않음 %s" % (n, nets[n]))

    shutil.copy(sch, sch + ".bak")
    n = draw(proj, intent, style, sch, name, nets, power, wires, pwires, skip, guard=False, force=force)
    if n is None:
        shutil.copy(sch + ".bak", sch)
        sys.exit(print("그리지 않음(회로도는 그대로). 위 겹침을 고쳐 다시 실행하거나, 남겨도 되는 겹침이면 --force") or 1)
    ver = kce(proj, "sch", "verify", "--expect", intent_path)
    nc = None if ver.get("match") else nc_only(ver)
    if nc:  # 다시 그려도 같은 결과라 느린 재작도(넷 합침 검사)를 건너뜀
        print("intent.json 의 no_connect 에 빠진 핀 %d개 (쓰지 않는 핀이면 no_connect 에 넣고 다시 실행): %s" % (len(nc), json.dumps(nc)))
    elif not ver.get("match"):  # 어느 단계가 넷을 합쳤는지 kce 가 단계 번호로 알려 주도록 검사를 켜고 다시 그림
        print("verify 불일치 → 단계별 넷 합침 검사를 켜고 다시 그림")
        n = draw(proj, intent, style, sch, name, nets, power, wires, pwires, skip, guard=True)
        ver = kce(proj, "sch", "verify", "--expect", intent_path)

    # 4) 검증
    erc = kce(proj, "check", "erc")
    ok = bool(ver.get("match")) and erc.get("errors", 1) == 0
    print("단계 %d · verify match=%s · ERC 오류 %s 경고 %s" % (n, ver.get("match"), erc.get("errors"), erc.get("warnings")))
    if not ver.get("match") and not nc:
        print({k: ver.get(k) for k in ("missing_nets", "extra_nets", "unconnected_pins", "missing_components") if ver.get(k)})
    for v in (erc.get("violations") or [])[:0 if nc else 15]:  # 빠진 no_connect 는 핀마다 ERC 오류라 위 목록으로 대신함
        print("  ERC", v.get("severity"), v.get("type"), [i.get("pos") for i in v.get("items", [])])
    sys.exit(0 if ok else 1)


def draw(proj, intent, style, sch, name, nets, power, wires, pwires, skip, guard, force=True):
    """빈 회로도에서 다시 그리고 단계 수를 돌려주는 함수. guard=False 면 wire·power 의 넷 합침 검사를 끔. force=False 면 겹침이 있을 때 그리지 않고 None"""
    # 1) 빈 회로도 → 배치 좌표 반영한 축소 intent 로 apply (전원·실선 넷 제외)
    blank_schematic(sch, name)
    red = dict(intent)
    red["components"] = []
    for c in intent["components"]:
        c = dict(c)
        if c["ref"] in style.get("place", {}):
            x, y, a = style["place"][c["ref"]]
            c["at"], c["angle"] = [x, y], a
        red["components"].append(c)
    red["nets"] = [n for n in intent["nets"] if n["name"] not in power and n["name"] not in wires]
    red.pop("power_flags", None)
    tmp = os.path.join(proj, ".schstyle-intent.json")
    json.dump(red, open(tmp, "w", encoding="utf-8"), indent=1)
    if style.get("paper"):
        kce(proj, "sch", "paper", style["paper"])
    empty = open(sch, encoding="utf-8").read()
    kce(proj, "sch", "apply", tmp)

    # 2) 핀 좌표 조회(모든 부품, 겹침 판정 몸체용), 장애물 상자(몸체·Reference·Value·라벨)
    refs = [c["ref"] for c in intent["components"]]
    got = dict(zip(refs, (t["result"] for t in run_steps(proj, [["sch", "pins", r] for r in refs]))))
    pins = {"%s:%s" % (r, p["number"]): p for r in refs for p in got[r]}
    text = open(sch, encoding="utf-8").read()
    fields = dict(style.get("fields", {}))
    at, texts = sch_texts(text, fields)
    bodies = [(body_box(got[r], at.get(r, (0, 0))), r + " 몸체", r, True) for r in refs if r in at]
    obst = [(b, d, r, False) for b, d, r in texts] + bodies
    titles = [(title_box(t, x, y, size), "제목 " + t, None, False) for t, x, y, size in style.get("texts", [])]  # 피하지 않고 알림만(선을 늘리면 테두리로 감)
    xy = lambda x, y: "%g,%g" % (round(x, 3), round(y, 3))
    auto = "power_wires" not in style and style.get("auto_power_wires", True)
    if auto:
        pnet = {p: n for n in power for p in nets[n] if p in pins}
        pwires, skip = bundle(pins, pnet)  # 다른 넷 핀도 넘겨야 그 핀을 사이에 둔 쌍을 거름
        if pwires and not guard:
            print("전원 핀 자동 묶음 %d쌍: %s" % (len(pwires), " ".join("%s-%s" % (a, b) for a, b, _ in pwires)))

    # 라이브러리 기본 글자 자리가 겹치는 IC(핀 셋 이상)는 빈자리로 옮김. 전원 심볼의 기본 자리도 피해야 심볼이 밀려나지 않음
    edge = edge_boxes(style.get("paper", "A4"))
    move = sorted({c.split()[0] for c in field_clashes(obst + titles, got)} - set(fields))
    move = [r for r in move if len(got.get(r, [])) > 2]
    if move:
        ends = [(pins[q], lib, n) for n, lib in power.items() for q in nets[n] if q not in skip]
        syms = [(power_box(p["x"] + p["outward"][0] * STUB, p["y"] + p["outward"][1] * STUB, lib, power_angle(lib, p["outward"]), n), n, None, False) for p, lib, n in ends]
        syms += [(pad(seg_box(p["x"], p["y"], p["x"] + p["outward"][0] * STUB, p["y"] + p["outward"][1] * STUB)), "핀 " + k, None, False) for k, p in pins.items()]
        fields.update(free_fields(text, move, got, obst + titles + edge + syms))
        obst = [(b, d, r, False) for b, d, r in sch_texts(text, fields)[1]] + bodies
        if not guard:
            print("글자 자리 자동 이동: %s" % (" ".join(r for r in move if r in fields) or "빈자리 없음"))
    clash = ["글자 " + c for c in field_clashes(obst + titles, got)]

    # 3) 전원 심볼(핀마다 짧은 선, 겹치면 늘리거나 뒤집음), PWR_FLAG, 실선, 실선 넷 이름표, 블록 제목, 표제란
    steps, done = [], set()
    # edge 는 깃발에만 적용(전원 심볼은 부품 바로 옆이라 테두리 판정을 넣지 않음)
    lines = line_boxes(text, pins)  # 깃발 선 판정용 선·핀 점, 깃발 선을 그리는 대로 더함
    spots, stubs = {}, {}  # 넷별 전원 심볼 자리 [(핀, ex, ey, lib)], 핀별 전원 심볼 선 상자
    for net, lib in power.items():
        for pin in nets[net]:
            if pin in skip:
                continue
            p = pins[pin]
            if (round(p["x"], 3), round(p["y"], 3)) in done:  # 같은 자리 핀(USB-C VBUS·GND 묶음)은 한 번만
                continue
            done.add((round(p["x"], 3), round(p["y"], 3)))
            o = p["outward"]
            fixed = pin in style.get("stubs", {})
            st, ang, bad = pick_spot(p, net, lib, style.get("stubs", {}).get(pin, STUB), fixed, obst, pin.split(":")[0])
            ex, ey = p["x"] + o[0] * st, p["y"] + o[1] * st
            if bad:
                clash.append("%s 심볼 (%s) ↔ %s" % (pin, xy(ex, ey), bad))
            obst.append((power_box(ex, ey, lib, ang, net), "%s 심볼(%s)" % (net, pin), None, False))
            clash += ["%s 심볼 (%s) ↔ %s" % (pin, xy(ex, ey), t[1]) for t in titles if hit(obst[-1][0], t[0]) or hit(pad(seg_box(p["x"], p["y"], ex, ey)), t[0])]
            steps.append(["sch", "wire", xy(p["x"], p["y"]) + ";" + xy(ex, ey)])
            steps.append(["sch", "power", net, "--at", xy(ex, ey), "--lib-id", lib, "--angle", str(ang)])
            spots.setdefault(net, []).append((pin, ex, ey, lib))
            stubs[pin] = (pad(seg_box(p["x"], p["y"], ex, ey)), "%s 선(%s)" % (net, pin), None, False)
    # PWR_FLAG: 전원 심볼을 다 놓은 뒤, 지정 핀에서 가까운 같은 넷 심볼 순으로 빈자리를 찾음(ERC 는 넷 어디에 있어도 같음)
    pnet = {p: n for n in power for p in nets[n]}
    for fpin in style.get("pwr_flags", []):
        net, q = pnet.get(fpin), pins.get(fpin)
        if net is None or q is None or not spots.get(net):
            if not guard:
                print("PWR_FLAG %s: 놓지 못함. 전원 심볼이 있는 넷의 핀에만 놓으므로 그 넷을 style.json 의 power 에 넣을 것 (예: \"LM_RTN\":\"power:GNDREF\")" % fpin)
            continue
        best = None
        for spin, ex, ey, lib in sorted(spots[net], key=lambda t: math.hypot(pins[t[0]]["x"] - q["x"], pins[t[0]]["y"] - q["y"])):
            others = [b for k, b in stubs.items() if k != spin]  # 자기 심볼 선은 깃발 선 시작점과 닿으므로 뺌
            got_flag = pick_flag(ex, ey, lib, net, obst + edge + lines + others)
            if best is None or got_flag[2] is None:
                best = (spin, got_flag)
            if got_flag[2] is None:
                break
        spin, (pts, fa, bad) = best
        fx, fy = pts[-1]
        if bad:
            clash.append("%s PWR_FLAG (%s) ↔ %s" % (fpin, xy(fx, fy), bad))
        elif spin != fpin and not guard:
            print("PWR_FLAG %s: 그 심볼 옆에 빈자리가 없어 같은 넷 %s 의 심볼 옆에 둠" % (fpin, spin))
        obst.append((power_box(fx, fy, "power:PWR_FLAG", fa, "PWR_FLAG"), "PWR_FLAG(%s)" % fpin, None, False))
        lines += [(pad(seg_box(*a, *b)), "PWR_FLAG 선(%s)" % fpin, None, False) for a, b in zip(pts, pts[1:])]
        steps.append(["sch", "wire", ";".join(xy(*t) for t in pts)])
        steps.append(["sch", "power", "PWR_FLAG", "--at", xy(fx, fy), "--lib-id", "power:PWR_FLAG", "--angle", str(fa)])
    for pr in pwires:
        if auto:  # 같은 변에서 바로 이웃한 핀끼리라 곧은 선 하나 (connect 는 넷 합침 검사로 한 번에 약 2.8초)
            steps.append(["sch", "wire", ";".join(xy(pins[p]["x"], pins[p]["y"]) for p in pr[:2])])
            continue
        steps.append(["sch", "connect", pr[0], pr[1], "--mode", pr[2] if len(pr) > 2 else "hv"])
    for net, w in wires.items():
        for pr in w["pairs"]:
            steps.append(["sch", "connect", pr[0], pr[1], "--mode", pr[2] if len(pr) > 2 else "hv"])
        lab = w.get("label", True)  # 넷 이름을 PCB 와 같게 유지(없으면 KiCad 자동 이름으로 바뀜)
        if lab is True or isinstance(lab, str):
            pin = w["pairs"][0][0] if lab is True else lab
            steps.append(["sch", "label", net, "--at", pin, "--angle", str(label_angle(pins[pin]["outward"]))])
        elif isinstance(lab, list):  # [x, y, 각도]: 선 위 임의 지점
            steps.append(["sch", "label", net, "--at", xy(lab[0], lab[1]), "--angle", str(lab[2])])
    vals = {c["ref"]: c.get("value", "") for c in intent["components"]}
    for ref, fs in fields.items():  # 라이브러리 기본 필드 위치가 선·심볼과 겹칠 때
        for fname, (fx, fy) in fs.items():
            steps.append(["sch", "set-field", ref, fname, ref if fname == "Reference" else vals[ref], "--at", xy(fx, fy)])
    for t, x, y, size in style.get("texts", []):
        steps.append(["sch", "text", t, "--at", xy(x, y), "--size", str(size)])
    if style.get("title"):
        t = style["title"]
        steps.append(["sch", "title"] + sum([["--" + k, str(v)] for k, v in t.items()], []))
    # 용지 테두리와 표제란에 걸친 몸체, 글자, 전원 심볼, 블록 제목 (자리 고를 때는 깃발만 피하므로 나머지는 알림만)
    clash += ["%s ↔ %s" % (o[1], e[1]) for o in obst + titles for e in edge if hit(o[0], e[0])]
    if clash and not guard:
        print("겹침 %d곳 (style.json 의 place·stubs·fields·texts 로 직접 옮길 것):" % len(clash))
        for c in clash:
            print("  겹침: " + c)
        if not force:
            os.remove(tmp)
            return None
    # 4) 그리기. kce run 은 단계마다 회로도 전체를 복사하므로, 좌표만 쓰는 선과 전원 심볼은 빈 회로도에 먼저 그리고 부품을 얹음
    first = [] if guard else [t for t in steps if t[:2] in (["sch", "wire"], ["sch", "power"])]
    if first:
        open(sch, "w", encoding="utf-8").write(empty)
        draw_power(proj, sch, first)
        kce(proj, "sch", "apply", tmp)
    os.remove(tmp)
    run_steps(proj, [t for t in steps if t not in first] + ([["sch", "auto-junctions"]] if first else []))
    return len(steps)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif len(sys.argv) - ("--force" in sys.argv) == 4:
        main(*[a for a in sys.argv[1:] if a != "--force"], force="--force" in sys.argv)
    else:
        print(open(__file__, encoding="utf-8").read().split("\nimport")[0])
        sys.exit(1)
