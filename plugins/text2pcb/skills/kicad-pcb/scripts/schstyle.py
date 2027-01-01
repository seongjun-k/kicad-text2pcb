# 회로도 정리 그리기: intent.json(전체 넷리스트) + style.json(전원 심볼, 배치 정보) → 빈 회로도에서 다시 그리고 검증
# 사용: python schstyle.py <프로젝트 폴더> <intent.json> <style.json> [--force]
#       python schstyle.py --selftest
#   style.json = {"power":{"GND":"power:GND","+3V3":"power:+3V3"}, # 이 넷의 모든 핀에 짧은 선 + 전원 심볼
#                 "paper":"A3","mirror":["U11"],"blocks":[["U1","C1",...]], # schplace.py 가 적음. 용지, 좌우 반전할 부품, 블록(첫 부품이 이름)
#                   blocks 가 있으면 가까운 같은 넷 핀을 선으로 잇고(못 이으면 이름표), 블록 제목과 테두리를 그리고, 읽기 검사 A 기준을 종료 코드에 넣음.
#                   없으면(옛 배치) 핀마다 이름표를 달고 읽기 검사는 알리기만 함
#                 "titles":{"U10":"RF SWITCH / FILTER BANK"},      # 그 부품이 든 블록의 제목. 없으면 첫 부품의 이름과 값
#                 "texts":[["fc = 160 kHz",25.4,30.48,1.5,"RF"]],  # 덧붙일 글 [글자, x, y, 크기, 시트 이름(시트로 나눴을 때)]
#                 "title":{"title":"...","date":"2026-12-05","rev":"1"},
#                 "place":{"U1":[152.4,88.9,0], ...},            # 손으로 옮길 부품 REF: [x, y, 각도], 1.27 배수 (intent 의 at 보다 앞섬)
#                 "fields":{"L1":{"Reference":[81.28,119.38],"Value":[81.28,121.92]}},  # 글자 자리 지정
#                 "stubs":{"J2:2":7.62},                           # 전원 핀별 선 길이 고정 [mm]. 없으면 심볼(이름 글자 포함)이 부품 몸체, 글자, 라벨, 다른 전원 심볼과
#                                                                  # 겹칠 때 선을 2.54 씩 늘리거나, 가로 핀이면 심볼을 반대로 세워 피함
#                 "power_wires":[["U2:4","U2:1"]],               # 같은 전원 넷 핀끼리 실선, 뒤 핀은 심볼 생략. 적으면 자동 묶기는 꺼짐
#                   없으면 같은 변에서 이웃한(간격 5.08 이하) 핀과, 한 줄로 놓인 디커플링 커패시터를 자동으로 묶음
#                 "auto_power_wires":false,                        # 자동 묶기 끄기
#                 "pwr_flags":["J1:A4"],                           # 이 핀의 전원 심볼 옆에 PWR_FLAG. 막히면 간격, 방향, 같은 넷의 다른 심볼 순으로 자리를 찾음
#                 "wires":{"SW":{"pairs":[["U2:3","L1:1"]],"label":true}}}  # 거리와 상관없이 실선으로 이을 넷(쌍이 넷의 모든 핀을 이어야 함)
#                   label: true(자동) | "REF:PIN" | [x, y, 각도] | false(이름표 없음)
#   시트: intent 부품에 "sheet" 가 있으면 시트마다 <이름>.kicad_sch 로 그리고 최상위에는 시트 상자를 놓음. 시트를 넘는 넷은 계층 라벨이고
#   최상위 이름표가 이름을 정하므로 /LOC 그대로, 시트 안에서 끝나는 넷은 /RF/B1_1 이 됨(배선한 PCB 는 pcbnets.py 로 이름을 맞춤)
#   선이 다른 넷에 닿는지 그리기 전에 확인하고, 끝에 sch verify(전체 intent), ERC 를 돌려 하나라도 실패하면 종료 코드 1
#   겹침이 있으면 목록만 내고 회로도를 바꾸지 않은 채 종료 코드 1. --force 는 겹침을 두고 그림
#   덮어쓰기 전 기존 회로도를 <이름>.kicad_sch.bak 으로 남긴다
import sys, os, re, json, math, glob, uuid, shutil, subprocess, tempfile
from collections import defaultdict
import kpaths, schread, schwire
from schplace import (S, GAP, CHAR, BODY, POWER_HALF, POWER_LEN, LABEL_CHAR, FLAG, BORDER, PAPER, TITLE, FRAME, HEAD, hit, slash_nets, bbox,
                      body_rect, field_spots, text_rect, is_gnd, natkey, head_box, heading)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
STUB = 2.54  # [mm] 핀 끝 ~ 전원 심볼 사이 선 길이
FLAG_GAP = 7.62  # [mm] 전원 심볼 ~ PWR_FLAG 가로 간격 (5.08 은 두 이름 글자가 겹침)
BUNDLE = 5.08  # [mm] 자동 묶기 핀 간격 상한
BANK = 38.1  # [mm] 한 줄로 놓인 디커플링 커패시터를 잇는 핀 간격 상한
WIRE_PAD = 0.1  # [mm] 선·핀 점 상자 반폭 (닿기만 해도 겹침으로 보게)
PIN_LEN = 2.54  # [mm] 핀 선 길이 (KiCad 표준 심볼 대부분), 글자가 핀 선·핀 번호에 걸치는지 볼 때 씀
PIN_PAD = 0.3  # [mm] 핀 선 상자 반폭
FIELD_ROWS = 6  # 글자 자리를 찾을 줄 수(몸체 위아래 각각, 2.54 간격)
STUB_MORE = 8  # 겹침 피하기에서 선을 STUB 씩 늘리는 최대 횟수 (임의 값, 큰 보드에서 확인 후 조정 필요)
FAR = 150.0  # [mm] 같은 블록 안에서 선으로 이어 볼 핀 거리 (임의 값)
FRAMES = 3  # 한 시트에 블록이 이만큼 있으면 테두리를 그림


# 1. 순수 계산 (자체 검사 대상)
def power_angle(lib_id, outward):
    """전원 심볼 회전: GND 는 아래, 전원 레일은 위를 향하게. 핀이 반대쪽을 보면 180"""
    gnd = "GND" in lib_id.upper()
    if outward == [0, -1]:
        return 180 if gnd else 0
    if outward == [0, 1]:
        return 0 if gnd else 180
    return 180 if re.match(r"\w+:(VSS|VEE|-\d)", lib_id.upper()) else 0  # 음의 전원 기호는 위를 보고 그려져 있음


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


def power_box(ex, ey, lib, angle, net, gap=0.0):
    """선 끝 (ex, ey) 에 선 전원 심볼(이름 글자 포함) 상자를 돌려주는 함수. GND 는 회전 0 이 아래, 레일은 회전 0 이 위. gap = 좌우 여유"""
    h = max(POWER_HALF, len(net) * CHAR / 2) + gap * (len(net) > 4)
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


def pick_spot(p, net, lib, st0, fixed, obst, own, gap=0.0):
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
            pb, sb = power_box(ex, ey, lib, a, net, gap), pad(seg_box(p["x"], p["y"], ex, ey))  # 선은 끝만 닿아도 이어지므로 여유를 둠
            bad = next((d for b, d, r, body in obst if (r != own or not body) and hit(pb, b)), None) or \
                next((d for b, d, r, body in obst if body and r != own and hit(sb, b)), None)
            if bad is None:
                return L, a, None
            first = first or bad
    return st0, a0, first


def pick_flag(ex, ey, lib, net, obst, gap=0.0):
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
        boxes = [power_box(*pts[-1], "power:PWR_FLAG", a, "PWR_FLAG", gap)] + [seg_box(*p, *q) for p, q in zip(pts, pts[1:])]
        bad = next((d for b, d, r, body in obst for fb in boxes if hit(fb, b)), None)
        if bad is None:
            return pts, a, None
        first = first or bad
    return cands[0] + (first,)


def pad(b):
    return (b[0] - WIRE_PAD, b[1] - WIRE_PAD, b[2] + WIRE_PAD, b[3] + WIRE_PAD)


def edge_boxes(paper, side=0.0, top=0.0):
    """용지 테두리 띠(BORDER + side, 위쪽은 BORDER + top 바깥)와 오른쪽 아래 표제란 상자를 장애물 형식으로 돌려주는 함수. 모르는 용지면 빈 목록"""
    if paper not in PAPER:
        return []
    W, H, F = *PAPER[paper], 1e4
    return [((-F, -F, F, BORDER + top), "용지 테두리", None, False), ((-F, H - BORDER - side, F, F), "용지 테두리", None, False),
            ((-F, -F, BORDER + side, F), "용지 테두리", None, False), ((W - BORDER - side, -F, F, F), "용지 테두리", None, False),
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


# 2. 파일 글 만들기
num = lambda v: ("%.4f" % v).rstrip("0").rstrip(".")
esc = lambda t: t.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
uid = lambda: '(uuid "%s")' % uuid.uuid4()
SYMBOL = re.compile(r'\n\t\(symbol\n\t\t\(lib_id "([^"]*)"\)\n\t\t\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)(.*?)\n\t\)', re.S)


def font(size=1.27, just="", bold=False):
    return "(effects (font (size %s %s)%s)%s)" % (num(size), num(size), " (bold yes)" if bold else "", " (justify %s)" % just if just else "")


def wire_text(a, b):
    return "\n\t(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) %s)" % (num(a[0]), num(a[1]), num(b[0]), num(b[1]), uid())


def label_text(net, x, y, ang, flag):
    if flag:
        return '\n\t(hierarchical_label "%s" (shape bidirectional) (at %s %s %d) %s %s)' % (esc(net), num(x), num(y), ang, font(just="right" if ang in (180, 270) else "left"), uid())
    return '\n\t(label "%s" (at %s %s %d) %s %s)' % (esc(net), num(x), num(y), ang, font(just=("right" if ang in (180, 270) else "left") + " bottom"), uid())


def patch(s, mirror, spots):
    """회로도 글 s 의 기호를 고친 글을 돌려주는 함수. mirror = 좌우 반전할 ref(이미 반전된 것은 그대로), spots = {ref: {필드: (x, y, 정렬)}} (화면 가로 글자)"""
    def one(m):
        t, ref = m[0], re.search(r'\(property "Reference" "([^"]*)"', m[5])
        ref, ang = ref[1] if ref else "", round(float(m[4])) % 360
        flip = (ang in (90, 180)) != (ref in mirror)  # 회전과 반전이 글자 정렬을 뒤집음
        if ref in mirror and "\n\t\t(mirror y)" not in t:
            t = t.replace("\n\t\t(unit ", "\n\t\t(mirror y)\n\t\t(unit ", 1)
        for f, (x, y, just) in spots.get(ref, {}).items():
            i = t.index('(property "%s"' % f)
            j = t.index("\n\t\t)", i)
            seg = re.sub(r"\(at [^)]*\)", "(at %s %s %d)" % (num(x), num(y), 90 if ang % 180 else 0), t[i:j], count=1)
            seg = re.sub(r"\n\t+\(justify[^)]*\)", "", seg)
            if just:
                k = seg.rindex("\n\t\t\t)")
                seg = seg[:k] + "\n\t\t\t\t(justify %s)" % ({"left": "right", "right": "left"}[just] if flip else just) + seg[k:]
            t = t[:i] + seg + t[j:]
        return t
    return SYMBOL.sub(one, s)


def power_symbols(tpl, spots, path, count):
    """전원 심볼 글을 돌려주는 함수. tpl = {(넷, 심볼, 각도): 견본 글}, spots = [(견본 열쇠, x, y)], path = 시트의 인스턴스 경로, count = [마지막 번호]"""
    out = []
    for k, x, y in spots:
        t = tpl[k]
        x0, y0 = map(float, SYMBOL.match(t).group(2, 3))
        t = re.sub(r"\(at ([-\d.]+) ([-\d.]+)", lambda a: "(at %s %s" % (num(float(a[1]) + x - x0), num(float(a[2]) + y - y0)), t)
        count[0] += 1
        ref = "%s%03d" % ("#FLG" if k[0] == "PWR_FLAG" else "#PWR", count[0])
        t = re.sub(r'(\(property "Reference" |\(reference )"[^"]*"', lambda a: '%s"%s"' % (a[1], ref), t)
        t = re.sub(r'\(path "[^"]*"', lambda a: '(path "%s"' % path, t)
        out.append(re.sub(r'\(uuid "[^"]*"\)', lambda a: uid(), t))
    return "".join(out)


def insert(s, libs, add, title, paper):
    """시트 글 s 에 기호 정의 libs {이름: 글}, 그림 add, 표제란, 용지를 넣은 글을 돌려주는 함수"""
    new = "".join(t for n, t in libs.items() if '\n\t\t(symbol "%s"\n' % n not in s)
    s = s.replace("\n\t(lib_symbols)", "\n\t(lib_symbols%s\n\t)" % new, 1) if "\n\t(lib_symbols)" in s else s.replace("\n\t(lib_symbols", "\n\t(lib_symbols" + new, 1)
    tb = "\n\t(title_block%s)" % "".join(' (%s "%s")' % (k, esc(str(title[k]))) for k in ("title", "date", "rev", "company") if title.get(k)) if title else ""
    s = re.sub(r"\n\t\(title_block.*?\n\t\)", "", s, count=1, flags=re.S)
    s = re.sub(r'\n\t\(paper "[^"]*"\)', lambda m: '\n\t(paper "%s")' % paper + tb, s, count=1)
    i = s.index("\n\t(sheet_instances") if "\n\t(sheet_instances" in s else s.rindex("\n)")
    return s[:i] + add + s[i:]


# 3. 시트 한 장 그리기
class Sheet:
    """시트 한 장의 그림을 모으는 판. s = schread.load 결과, nets = {넷: 이 시트의 핀}, cross = 시트를 넘는 넷, block = {ref: 블록 번호}, new = 새 배치(blocks 있음),
    late = 앞서 그려 볼 때 선을 못 이은 핀(이번에는 이름표를 먼저 앉힘), shy = 그때 전원 심볼과 겹친 이름표 상자(이번에는 심볼이 비켜 섬)"""

    def __init__(self, s, text, nets, cross, style, block, new, late=(), shy=()):
        self.syms = {y["ref"]: y for y in s["syms"] if not y["ref"].startswith("#")}
        self.nets, self.cross, self.style, self.block, self.new, self.late = nets, cross, style, block, new, set(late)
        self.shy = list(shy)
        self.power = {n: l for n, l in style.get("power", {}).items() if n in nets}
        self.paper = style.get("paper", "A4")
        self.gap = GAP if new else 0.0
        self.netof = {p: n for n, ps in nets.items() for p in ps}
        self.pins = {"%s:%s" % (r, n): {"x": p[0], "y": p[1], "outward": list(y["out"][n]), "number": n} for r, y in self.syms.items() for n, p in y["pins"].items()}
        self.got = {r: [self.pins["%s:%s" % (r, n)] for n in y["pins"]] for r, y in self.syms.items()}
        self.bd = schwire.Board()
        self.obst, self.clash, self.spots, self.sym, self.texts = [], [], {}, [], []
        self.raw = []           # 격자를 벗어난 선 [(점, 점)]
        self.labels = []        # (넷, x, y, 각도)
        self.area = defaultdict(list)  # 블록 번호 → 상자
        if new and self.paper in PAPER:  # 이름표와 선이 블록 테두리 자리 밖으로 나가지 않게
            W, H = PAPER[self.paper]
            for r in ((0, 0, W, BORDER + HEAD), (0, H - BORDER - FRAME, W, H), (0, 0, BORDER + FRAME - 1, H), (W - BORDER - FRAME + 1, 0, W, H)):
                self.bd.rect(r)
        self.dress(text)
        self.nc = [(self.pins[p]["x"], self.pins[p]["y"]) for p in style.get("no_connect", []) if p in self.pins]

    def cell(self, p):
        return schwire.cell(self.pins[p]["x"], self.pins[p]["y"])

    def put(self, box, what, ref=None, own=None, body=False):  # 장애물 하나를 더하고 블록 상자에도 넣음. ref = 글자 주인(자기 몸체와의 겹침은 안 봄)
        self.obst.append((box, what, own, body))
        self.bd.rect(box)
        if ref in self.block:
            self.area[self.block[ref]].append(box)

    def run(self, net, pts):  # 꺾은선을 판에 긋는 함수(격자를 벗어난 점이 있으면 그대로 둠)
        cs = [schwire.cell(*p) for p in pts]
        if None in cs:
            self.raw += list(zip(pts, pts[1:]))
            return
        path = [cs[0]]
        for a, b in zip(cs, cs[1:]):
            n = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
            path += [(a[0] + (b[0] - a[0]) * i // n, a[1] + (b[1] - a[1]) * i // n) for i in range(1, n + 1)] if n else []
        self.bd.add(net, path)

    # 3-1. 몸체와 글자 자리
    def dress(self, text):
        fixed = self.style.get("fields", {})
        for r, y in self.syms.items():
            x0, y0 = y["at"]
            pa = [(p["number"], p["x"] - x0, p["y"] - y0, *p["outward"]) for p in self.got[r]]
            b = body_rect(pa, y["box"], y["angle"], bool(y["mirror"]))
            self.put(tuple(v + (x0, y0)[i % 2] for i, v in enumerate(b)), r + " 몸체", r, r, True)
            if self.new and len(pa) == 2:  # 선이 부품 옆면에 붙어 지나가지 않게 (핀 옆으로 나가는 자리는 비워 둠)
                w, h = (0.2, -S) if pa[0][4] else (-S, 0.2)
                self.bd.rect((x0 + b[0] - w, y0 + b[1] - h, x0 + b[2] + w, y0 + b[3] + h))
            if self.new:
                self.spots[r] = {f: (round(x + x0, 2), round(yy + y0, 2), j) for f, (x, yy, j) in field_spots(r, y["value"], pa, b).items()}
            for f, (x, yy) in fixed.get(r, {}).items():
                self.spots.setdefault(r, {})[f] = (x, yy, "" if not self.new else self.spots[r][f][2])
        if self.new:
            for r, sp in self.spots.items():
                for f, t in (("Reference", r), ("Value", self.syms[r]["value"])):
                    if f in sp and t:
                        self.put(text_rect(t, *sp[f]), "%s %s" % (r, f), r, r)
        else:
            self.old_fields(text, fixed)
        for p, q in self.pins.items():
            c = self.cell(p)
            if c:
                self.bd.pin[c] = self.netof.get(p)

    def old_fields(self, text, fixed):  # 옛 배치: 라이브러리 기본 자리를 쓰고, 겹치는 IC(핀 셋 이상) 글자는 빈자리로 옮김
        texts = [(b, d, r, False) for b, d, r in sch_texts(text, fixed)[1]]
        bad = sorted({c.split()[0] for c in field_clashes(self.obst + texts + self.titles_old(), self.got)} - set(fixed))
        bad = [r for r in bad if len(self.got.get(r, [])) > 2]
        if bad:
            near = [(power_box(p["x"] + p["outward"][0] * STUB, p["y"] + p["outward"][1] * STUB, lib, power_angle(lib, p["outward"]), n), n, None, False)
                    for n, lib in self.power.items() for p in (self.pins[q] for q in self.nets[n])]
            near += [(pad(seg_box(p["x"], p["y"], p["x"] + p["outward"][0] * STUB, p["y"] + p["outward"][1] * STUB)), "핀 " + k, None, False) for k, p in self.pins.items()]
            free = free_fields(text, bad, self.got, self.obst + texts + self.titles_old() + edge_boxes(self.paper) + near)
            self.spots.update({r: {f: (x, y, "") for f, (x, y) in v.items()} for r, v in free.items()})
            texts = [(b, d, r, False) for b, d, r in sch_texts(text, {**free, **fixed})[1]]
            print("글자 자리 자동 이동: %s" % (" ".join(sorted(free, key=natkey)) or "빈자리 없음"))
        for b, d, r, _ in texts:
            self.put(b, d, r, r)

    def titles_old(self):
        return [(title_box(t[0], *t[1:4]), "제목 " + t[0], None, False) for t in self.style.get("texts", []) if len(t) < 5 or t[4] == self.style.get("sheet")]

    # 3-2. 전원: 이웃 핀과 디커플링 줄을 선으로 묶고 묶음마다 심볼 하나
    def rails(self):
        pnet = {p: n for n in self.power for p in self.nets[n] if p in self.pins}
        given, skip, own = self.style.get("power_wires", []), set(), {}
        if given:
            for a, b in ((t[0], t[1]) for t in given if t[0] in self.pins and t[1] in self.pins):
                skip.add(b)
                r = self.bd.path(pnet[a], {self.cell(a): tuple(self.pins[a]["outward"])}, {self.cell(b): tuple(self.pins[b]["outward"])})
                if r:
                    self.bd.add(pnet[a], r[0])
                else:
                    skip.discard(b)
                    print("power_wires %s-%s: 선을 그을 길이 없어 심볼을 따로 둠" % (a, b))
        elif self.style.get("auto_power_wires", True):
            pairs, skip = bundle(self.pins, pnet)
            for a, b, _ in pairs:
                self.run(pnet[a], [(self.pins[p]["x"], self.pins[p]["y"]) for p in (a, b)])
            if self.new:
                self.banks(pnet, skip)
        done = set()
        solid, order = [], list(pnet)
        if self.new:
            solid = [(seg_box(*a, *b), "선 " + n, None, True) for n in self.bd.edges for a, b in self.bd.segments(n)[0]] + self.pin_dots()
            solid += [(o[0], o[1], None, True) for o in self.obst if o[1].startswith("라벨 ")]  # 심볼까지 가는 선도 이름표를 비켜 감
            solid += self.shy
            order.sort(key=lambda p: (self.pins[p]["outward"][1] == 0, self.pins[p]["y"], self.pins[p]["x"]))
        for pin in order:
            p, net, r = self.pins[pin], pnet[pin], pin.split(":")[0]
            at = (p["x"], p["y"])
            if pin in skip or at in done:  # 같은 자리 핀(USB-C VBUS, GND 묶음)은 한 번만
                continue
            done.add(at)
            lib, o = self.power[net], p["outward"]
            fixed = pin in self.style.get("stubs", {})
            st0 = self.style.get("stubs", {}).get(pin, 0.0 if self.new and o[1] and len(self.got[r]) == 2 else STUB)  # 세로 2핀 부품은 핀 끝에 바로
            st, ang, bad = pick_spot(p, net, lib, st0, fixed, self.obst + [o for o in solid if o[1] != "선 " + net and self.netof.get(o[1][2:]) != net and not (o[0][0] < at[0] < o[0][2] and o[0][1] < at[1] < o[0][3])], r, self.gap)
            end = (round(p["x"] + o[0] * st, 2), round(p["y"] + o[1] * st, 2))
            if bad:
                self.clash.append("%s 심볼 (%s, %s) ↔ %s" % (pin, num(end[0]), num(end[1]), bad))
            self.put(power_box(*end, lib, ang, net, self.gap), "%s 심볼(%s)" % (net, pin), r)
            if st:
                self.run(net, [at, end])
                solid.append((seg_box(*at, *end), "선 " + net, None, True))
            self.mark((net, lib, ang), *end)
            own.setdefault(net, []).append((pin, *end, lib))
        self.own = own

    def pin_dots(self):
        return [(pad((p["x"], p["y"], p["x"], p["y"])), "핀 " + k, None, True) for k, p in self.pins.items()]

    def mark(self, key, x, y):  # 전원 심볼 하나를 놓음
        self.sym.append((key, x, y))
        c = schwire.cell(x, y)
        if c:
            self.bd.ties.add(c)

    def banks(self, pnet, skip):
        """같은 높이에 늘어선 디커플링(두 핀이 모두 전원)의 같은 넷 핀을 곧은 선으로 잇는 함수. 줄 끝의 IC, 인덕터 핀도 이음. 심볼은 가운데 핀 하나"""
        cap = lambda p: len(self.got[p.split(":")[0]]) == 2 and all("%s:%s" % (p.split(":")[0], q["number"]) in pnet for q in self.got[p.split(":")[0]])
        feed = lambda p: cap(p) or len(self.got[p.split(":")[0]]) > 2 or re.match(r"(L|FB|D|F)\d", p)  # 줄에 이을 핀: 커패시터, IC, 인덕터류
        rows = defaultdict(list)
        for p, n in ((p, n) for p, n in pnet.items() if feed(p)):
            rows[n, self.pins[p]["y"]].append(p)
        for (n, y), ps in rows.items():
            ps.sort(key=lambda p: self.pins[p]["x"])
            row = [ps[0]]
            for a, b in list(zip(ps, ps[1:])) + [(ps[-1], None)]:
                ca, cb = self.cell(a), self.cell(b) if b else None
                ok = b and ca and cb and (cap(a) or cap(b)) and 0 < cb[0] - ca[0] <= BANK / schwire.G + 0.1 and a.split(":")[0] != b.split(":")[0] and self.block.get(a.split(":")[0]) == self.block.get(b.split(":")[0])
                ok = ok and not any((x, ca[1]) in self.bd.pin or self.bd.use.get((x, ca[1])) for x in range(ca[0] + 1, cb[0]))
                ok = ok and not any(hit((self.pins[a]["x"], y, self.pins[b]["x"], y), o[0]) for o in self.obst)
                if ok:
                    self.run(n, [(self.pins[a]["x"], y), (self.pins[b]["x"], y)])
                    row.append(b)
                    continue
                if len(row) > 1:
                    good = [p for p in row if self.pins[p]["outward"][1] and (self.pins[p]["outward"][1] > 0) == is_gnd(n) and cap(p)] or row
                    keep = good[(len(good) - 1) // 2]
                    skip |= set(row) - {keep}
                    skip.discard(keep)
                row = [b]

    def flags(self, want):
        """PWR_FLAG 를 그리고 못 그린 핀 목록을 돌려주는 함수. 지정 핀에서 가까운 같은 넷 전원 심볼 순으로 빈자리를 찾음(ERC 는 넷 어디에 있어도 같음)"""
        own = self.own
        left = []
        edge = edge_boxes(self.paper, FRAME, HEAD) if self.new else edge_boxes(self.paper)  # 깃발 둘레에 블록 테두리와 제목이 들어갈 자리
        for fpin in want:
            net, q = self.netof.get(fpin), self.pins.get(fpin)
            if net is None or q is None:
                left.append(fpin)
                continue
            if net not in own:  # 전원 심볼이 없는 넷(이름표로 잇는 필터 뒤 전원)은 핀에 바로
                own[net] = [(p, self.pins[p]["x"], self.pins[p]["y"], "GND" if self.pins[p]["outward"][1] > 0 else "") for p in self.nets[net] if self.cell(p)]
            best = None
            for spin, ex, ey, lib in sorted(own[net], key=lambda t: math.hypot(self.pins[t[0]]["x"] - q["x"], self.pins[t[0]]["y"] - q["y"])):
                lines = [(pad(seg_box(*a, *b)), "선", None, False) for n in self.bd.edges if n != net for a, b in self.bd.segments(n)[0]]
                lines += [(pad((p["x"], p["y"], p["x"], p["y"])), "핀 " + k, None, False) for k, p in self.pins.items() if self.netof.get(k) != net]
                got = pick_flag(ex, ey, lib, net, self.obst + edge + lines, self.gap)
                if best is None or got[2] is None:
                    best = (spin, got)
                if got[2] is None:
                    break
            spin, (pts, fa, bad) = best
            if bad:
                self.clash.append("%s PWR_FLAG (%s, %s) ↔ %s" % (fpin, num(pts[-1][0]), num(pts[-1][1]), bad))
            elif spin != fpin and not self.new:
                print("PWR_FLAG %s: 그 심볼 옆에 빈자리가 없어 같은 넷 %s 의 심볼 옆에 둠" % (fpin, spin))
            self.put(power_box(*pts[-1], "power:PWR_FLAG", fa, "PWR_FLAG", self.gap), "PWR_FLAG(%s)" % fpin, spin.split(":")[0])
            self.run(net, [(round(x, 2), round(y, 2)) for x, y in pts])
            self.mark(("PWR_FLAG", "power:PWR_FLAG", fa), *pts[-1])
        return left

    # 3-3. 신호: 가까운 핀끼리 선, 나머지는 이름표
    def signals(self):
        bd, G, wires = self.bd, schwire.G, self.style.get("wires", {})
        sig = {n: ps for n, ps in self.nets.items() if n not in self.power}
        size = lambda n: len(n) * LABEL_CHAR + (FLAG if n in self.cross else 0)
        for n in list(sig):  # 격자를 벗어난 핀은 핀 끝에 바로 이름표
            for p in [p for p in sig[n] if self.cell(p) is None]:
                q = self.pins[p]
                self.tag(n, q["x"], q["y"], label_angle(q["outward"]), p)
            sig[n] = [p for p in sig[n] if self.cell(p)]
        info = {n: [(p, self.cell(p), tuple(self.pins[p]["outward"]), len(self.got[p.split(":")[0]])) for p in ps] for n, ps in sig.items()}
        grp = lambda p: self.block.get(p.split(":")[0], -1)
        near, far = schread.NEAR / G, FAR / G

        def alone(n, t):  # 선으로 이을 상대가 없는 핀
            if n in wires or t[0] in self.late:
                return n not in wires
            return not self.new or not any(u is not t and abs(u[1][0] - t[1][0]) + abs(u[1][1] - t[1][1]) <= (far if grp(u[0]) == grp(t[0]) else near if min(u[3], t[3]) <= 2 else -1) for u in info[n])
        for p, q in self.pins.items():  # 세로 2핀 부품의 전원 심볼은 핀 끝에 붙으므로 이름표와 선이 그 자리를 비워 둠
            lib = self.power.get(self.netof.get(p))
            if self.new and lib and q["outward"][1] and len(self.got[p.split(":")[0]]) == 2:
                bd.rect(power_box(q["x"], q["y"], lib, power_angle(lib, q["outward"]), self.netof[p], GAP))
        single = [(n, t) for n in info for t in info[n] if alone(n, t)]
        side = [t for t in single if t[1][2][0]]
        for n, t in sorted(side, key=lambda t: (t[1][1][1], t[1][1][0])):
            self.pin_tag(n, t, size(n))
        self.rails()
        for n, t in sorted((t for t in single if t[1][2][1]), key=lambda t: -abs(t[1][1][0] - schwire.cell(*[round(v / G) * G for v in self.syms[t[1][0].split(":")[0]]["at"]])[0])):
            self.pin_tag(n, t, size(n))
        lone = {t[0] for _, t in single}
        forced = {n: [t for t in info[n] if t[0] not in lone] for n in info if n in wires}
        schwire.connect(bd, forced, 9999, 9999, lambda p: 0)
        bad = [n for n in forced if len(bd.comps(n, [t[1] for t in forced[n]])) > 1]
        if bad:
            print("wires %s: 선을 다 그을 길이 없어 이름표로 이음" % ", ".join(bad))
        self.crossed, named = 0, set()

        def name(n):  # 넷 하나의 선 묶음마다 이름표
            named.add(n)
            ts = {t[1]: t for t in info[n] if t[0] not in lone}
            comps = bd.comps(n, sorted(ts))
            for c in sorted(comps, key=len):
                mine = [ts[q] for q in ts if q in c]
                if len(c) == 1:
                    self.late.add(mine[0][0])
                    self.pin_tag(n, mine[0], size(n))
                else:
                    self.wire_tag(n, c, mine[0][0], size(n), len(comps) > 1 or len(ts) < len(info[n]) or n in self.cross)
        if self.new:
            _, self.crossed = schwire.connect(bd, {n: [t for t in ts if t[0] not in lone] for n, ts in info.items() if n not in wires}, near, far, grp, name)
        for n in sorted(info, key=lambda n: (len(bd.edges[n]), n)):
            if n not in named:
                name(n)

    def wire_tag(self, n, c, pin, w, end):
        """선 묶음 c 에 이름표를 앉히는 함수. pin = 묶음의 핀 하나, end = 다른 곳으로도 이어지는 넷"""
        lab = self.style.get("wires", {}).get(n, {}).get("label", True)
        if lab is False and not end:
            return
        if isinstance(lab, list):
            self.tag(n, lab[0], lab[1], lab[2], pin)
            return
        r = schwire.label_spot(self.bd, n, c, w, n in self.cross, end)
        if r:
            (x, y), ang, path = r
            if path:
                self.bd.add(n, path)
            self.tag(n, x, y, ang, pin)
        else:
            q = self.pins[pin]
            self.tag(n, q["x"], q["y"], 0 if q["outward"][0] >= 0 else 180, pin)
            self.clash.append("이름표 %s (%s, %s): 선 둘레에 빈자리 없음" % (n, num(q["x"]), num(q["y"])))

    def pin_tag(self, n, t, w):
        if self.new:
            (x, y), ang, path = schwire.pin_label(self.bd, n, t[1], t[2], w, n in self.cross)
            if len(path) > 1:
                self.bd.add(n, path)
            self.tag(n, x, y, ang, t[0])
        else:
            q = self.pins[t[0]]
            end = (round(q["x"] + t[2][0] * STUB, 2), round(q["y"] + t[2][1] * STUB, 2))
            self.run(n, [(q["x"], q["y"]), end])
            self.tag(n, *end, label_angle(q["outward"]), t[0])

    def tag(self, n, x, y, ang, pin):
        flag = n in self.cross
        w = len(n) * LABEL_CHAR + (FLAG if flag else 0) + self.gap
        lo, hi = (schwire.FLAG_H, schwire.FLAG_H) if flag else (schwire.LABEL_H, -0.25)
        b = {0: (x + .25, y - lo, x + w, y + hi), 180: (x - w, y - lo, x - .25, y + hi), 90: (x - lo, y - w, x + hi, y - .25), 270: (x - lo, y + .25, x + hi, y + w)}[int(ang)]
        self.put(b, "라벨 " + n, pin.split(":")[0])
        self.labels.append((n, x, y, int(ang)))

    # 3-4. 블록 제목과 테두리, 손으로 적은 글, 남은 겹침
    def notes(self, names):
        """names = {블록 번호: 제목}"""
        add = ""
        for t in self.titles_old():
            self.texts.append(t)
        for t in self.style.get("texts", []):
            if len(t) < 5 or t[4] == self.style.get("sheet"):
                add += '\n\t(text "%s" (exclude_from_sim no) (at %s %s 0) %s %s)' % (esc(t[0]), num(t[1]), num(t[2]), font(t[3], "left bottom"), uid())
        frames = {}
        for i, bs in self.area.items():
            raw = bbox(bs)
            b = head_box(raw, names.get(i) or "")
            over = max(0, min(b[2] - raw[2], b[2] + FRAME - .6 - PAPER[self.paper][0] + BORDER)) if self.paper in PAPER else 0  # 제목 때문에 오른쪽으로 넘치면 왼쪽으로 넓힘
            b = (b[0] - over, b[1], b[2] - over, b[3])
            frames[i] = [b[0] - FRAME + .6, b[1] - HEAD, b[2] + FRAME - .6, b[3] + FRAME - .6]
        for i in frames:  # 조금(6mm 까지) 겹친 테두리는 가운데에서 나눔
            for j in frames:
                a, b = frames[i], frames[j]
                for k in (0, 1):
                    over = a[k + 2] - b[k]
                    if i != j and hit(a, b) and a[k] < b[k] and 0 < over < 6:
                        a[k + 2] = b[k] + over / 2 - .4
                        b[k] = a[k + 2] + .8
        for i in sorted(frames):
            f = frames[i]
            t = names.get(i)
            if not t:
                continue
            add += '\n\t(text "%s" (exclude_from_sim no) (at %s %s 0) %s %s)' % (esc(t), num(f[0] + 1.5), num(f[1] + 4.3), font(2.0, "left bottom", True), uid())
            self.texts.append((title_box(t, f[0] + 1.5, f[1] + 4.3, 2.0), "제목 " + t, None, False))
            if len(frames) >= FRAMES:
                add += "\n\t(rectangle (start %s %s) (end %s %s) (stroke (width 0.15) (type dash) (color 132 132 132 1)) (fill (type none)) %s)" % (*map(num, f), uid())
        if len(frames) >= FRAMES:
            for i in frames:
                self.clash += ["테두리 %s ↔ %s" % (names.get(i), e[1]) for e in edge_boxes(self.paper) if hit(frames[i], e[0])]
                for j in frames:
                    if i < j and hit(frames[i], frames[j]):
                        self.clash.append("테두리 %s ↔ 테두리 %s" % (names.get(i), names.get(j)))
        return add

    def finish(self):
        """겹침 목록을 마저 채우고 넷이 합쳐진 곳 목록을 돌려주는 함수"""
        self.clash += ["글자 " + c for c in field_clashes(self.obst + self.texts, self.got if not self.new else {})]
        for t in self.texts:
            self.clash += ["%s ↔ %s" % (o[1], t[1]) for o in self.obst if hit(o[0], t[0]) and not o[2] and (self.new or "심볼(" in o[1])]
        if self.new:  # 이름표와 심볼끼리
            loose = [o for o in self.obst if not o[2]]
            self.clash += ["%s ↔ %s" % (a[1], b[1]) for i, a in enumerate(loose) for b in loose[i + 1:] if hit(a[0], b[0])]
            self.clash += ["%s ↔ %s" % (a[1], b[1]) for a in loose for b in self.obst if b[2] and "(%s:" % b[2] not in a[1] and hit(a[0], b[0])]
        self.clash += ["%s ↔ %s" % (o[1], e[1]) for o in self.obst + self.texts for e in edge_boxes(self.paper) if hit(o[0], e[0])]
        self.clash = list(dict.fromkeys(self.clash))
        self.seg, self.jun = list(self.raw), []
        for n in self.bd.edges:
            a, b = self.bd.segments(n)
            self.seg += a
            self.jun += b
        uf = schread.join_wires(self.seg, [(p["x"], p["y"]) for p in self.pins.values()] + self.jun + [t[1:3] for t in self.labels] + [(round(x, 2), round(y, 2)) for _, x, y in self.sym])
        if self.new:  # 이름표가 다른 넷 선 위에 앉음
            for (n, x, y, a), o in zip(self.labels, [o for o in self.obst if o[1].startswith("라벨 ")]):
                self.clash += ["라벨 %s ↔ 선 %s" % (n, m) for m in sorted(self.bd.edges) if m != n and any(hit(o[0], seg_box(*c, *d)) for c, d in self.bd.segments(m)[0])]
        root = defaultdict(set)
        for p, q in self.pins.items():
            root[uf.find((q["x"], q["y"]))].add(self.netof.get(p, "(안 씀) " + p))
        for n, x, y, _ in self.labels:
            root[uf.find((x, y))].add(n)
        for (n, _, _), x, y in self.sym:
            if n != "PWR_FLAG":
                root[uf.find((round(x, 2), round(y, 2)))].add(n)
        return [sorted(v) for v in root.values() if len(v) > 1]

    def text(self):
        out = "".join(wire_text(a, b) for a, b in self.seg)
        out += "".join("\n\t(junction (at %s %s) (diameter 0) (color 0 0 0 0) %s)" % (num(x), num(y), uid()) for x, y in self.jun)
        out += "".join("\n\t(no_connect (at %s %s) %s)" % (num(x), num(y), uid()) for x, y in self.nc)
        return out + "".join(label_text(n, x, y, a, n in self.cross) for n, x, y, a in self.labels)


# 4. 최상위 시트 상자: 신호 순서로 늘어놓고, 뒤 시트로 가는 넷은 오른쪽, 앞 시트에서 오는 넷은 왼쪽 핀
def root_plan(names, nets_of, paper="A3"):
    """[(이름, x, y, 폭, 높이, [(넷, 쪽 ±1, y)])] 를 돌려주는 함수. nets_of = {시트: 시트를 넘는 넷 목록}"""
    G, out = 2.54, []
    first = {}
    for i, s in enumerate(names):
        for n in nets_of[s]:
            first.setdefault(n, i)
    W = PAPER[paper][0]
    x, y, low = 12 * G, 12 * G, 0.0
    for i, s in enumerate(names):
        right = sorted((n for n in nets_of[s] if first[n] == i), key=lambda n: (min(j for j, t in enumerate(names) if j != i and n in nets_of[t]), natkey(n)))
        left = sorted((n for n in nets_of[s] if first[n] != i), key=lambda n: (first[n], natkey(n)))
        wide = lambda ns: max([len(n) for n in ns] or [0]) * LABEL_CHAR
        w = max(math.ceil((wide(left) + wide(right) + 10) / G), 14) * G
        h = (max(len(left), len(right), 3) + 2) * G
        gl, gr = math.ceil((wide(left) + 4) / G) * G, math.ceil((wide(right) + 4) / G) * G
        if out and x + gl + w + gr > W - 12:
            x, y = 12 * G, low + 5 * G
        x += gl
        pins = [(n, d, round(y + (k + 1) * G, 2)) for d, ns in ((-1, left), (1, right)) for k, n in enumerate(ns)]
        out.append((s, round(x, 2), round(y, 2), round(w, 2), round(h, 2), pins))
        x += w + gr + 2 * G
        low = max(low, y + h)
    return out


def root_text(s, plan):
    """최상위 글 s 의 시트 상자에 핀을 넣고, 핀마다 선과 이름표를 단 글을 돌려주는 함수"""
    add = ""
    for name, x, y, w, h, pins in plan:
        i = s.index('(property "Sheetname" "%s"' % name)
        j = s.index("\n\t\t(instances", i)
        t = ""
        for n, d, py in pins:
            px = x + (w if d > 0 else 0)
            t += '\n\t\t(pin "%s" bidirectional (at %s %s %d) %s %s)' % (esc(n), num(px), num(py), 0 if d > 0 else 180, uid(), font(just="right" if d > 0 else "left"))
            add += wire_text((px, py), (px + d * STUB, py)) + label_text(n, px + d * STUB, py, 0 if d > 0 else 180, False)
        s = s[:j] + t + s[j:]
    return s, add


# 5. kce 호출
def kce(proj, *args):
    r = subprocess.run(["kce", "--json", "-p", proj, *args], capture_output=True, text=True, encoding="utf-8")
    js = kpaths.kce_json(r.stdout)
    if js is not None:
        return js
    sys.exit("kce %s 실패: %s" % (" ".join(args), kpaths.kce_error(r.stdout, r.stderr, r.returncode)))  # 실패하면 오류 JSON 은 표준오류에 있음


def run_steps(proj, steps):
    """단계 목록을 kce run 한 번으로 실행하고 단계별 결과 목록을 돌려주는 함수. 실패하면 그 단계를 알리고 끝냄"""
    plan = os.path.join(proj, ".schstyle-plan.json")
    json.dump({"version": 1, "steps": [{"args": t} for t in steps]}, open(plan, "w", encoding="utf-8"))
    res = kce(proj, "run", plan)
    os.remove(plan)
    if res.get("error"):
        d = res.get("details") or {}
        sys.exit("kce run 실패: %s%s" % (res["error"], " (단계 %s: %s)" % (d.get("step"), " ".join(d.get("args") or [])) if d.get("step") else ""))
    return res["steps"]


def blank_schematic(dst, name):
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["kce", "--json", "project", "new", "blank"], cwd=t, capture_output=True, check=True)
        s = open(os.path.join(t, "blank", "blank.kicad_sch"), encoding="utf-8").read()
    open(dst, "w", encoding="utf-8").write(s.replace("blank", name))


def templates(proj, sch, power):
    """전원 심볼 견본 {(넷, 심볼, 각도): 글} 과 기호 정의 {이름: 글} 을 빈 회로도에 kce 로 한 번 그려서 얻는 함수. 심볼마다 kce 로 놓으면 큰 보드에서 수 분 걸림"""
    keys = [(n, l, a) for n, l in list(power.items()) + [("PWR_FLAG", "power:PWR_FLAG")] for a in (0, 180)]
    run_steps(proj, [["sch", "power", n, "--at", "%d,50.8" % (25.4 * (i + 1)), "--lib-id", l, "--angle", str(a), "--allow-merge"] for i, (n, l, a) in enumerate(keys)])
    s = open(sch, encoding="utf-8").read()
    tpl = {keys[round(float(m[2]) / 25.4) - 1]: m[0] for m in SYMBOL.finditer(s)}
    a = s.index("\n\t(lib_symbols")
    seg = s[a:s.index("\n\t)", a)]
    libs = {m[1]: m[0] for m in re.finditer(r'\n\t\t\(symbol "([^"]*)"\n.*?\n\t\t\)', seg, re.S)}
    return tpl, libs


def old_ids(sch):
    """지금 회로도의 {ref: uuid} 와 {시트 이름: uuid} 를 돌려주는 함수. 다시 그려도 PCB 풋프린트의 연결이 끊기지 않게 그대로 씀"""
    ids, sheets, todo, seen = {}, {}, [sch], set()
    while todo:
        p = todo.pop()
        if p in seen or not os.path.isfile(p):
            continue
        seen.add(p)
        t = schread.sexp(open(p, encoding="utf-8").read())
        val = lambda n, k: next((q[2] for q in schread.kids(n, "property") if q[1] == k), "")
        for y in schread.kids(t, "symbol"):
            if not val(y, "Reference").startswith("#") and schread.kid(y, "uuid"):
                ids[val(y, "Reference")] = schread.kid(y, "uuid")[1]
        for y in schread.kids(t, "sheet"):
            sheets[val(y, "Sheetname")] = schread.kid(y, "uuid")[1]
            todo.append(os.path.join(os.path.dirname(p), val(y, "Sheetfile")))
    return ids, sheets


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
    above = ((0, -6, 40, -1), "U2 Value", "U2", False)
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
    # 새 배치 그리기: 가짜 시트 글로 R1 - R2 를 잇고, 시트를 넘는 넷은 계층 라벨, 전원 핀에는 심볼
    sym = ('\n\t(symbol\n\t\t(lib_id "Device:R")\n\t\t(at %s %s 90)\n\t\t(unit 1)\n\t\t(property "Reference" "%s"\n\t\t\t(at 0 0 0)\n\t\t\t(effects\n\t\t\t\t(font)\n\t\t\t)\n\t\t)'
           '\n\t\t(property "Value" "1k"\n\t\t\t(at 0 0 0)\n\t\t\t(effects\n\t\t\t\t(font)\n\t\t\t)\n\t\t)\n\t)')
    lib = ('\n\t(lib_symbols\n\t\t(symbol "Device:R"\n\t\t\t(symbol "R_1_1"\n\t\t\t\t(rectangle (start -1 -2.54) (end 1 2.54))'
           '\n\t\t\t\t(pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))\n\t\t\t\t(pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))\n\t\t\t)\n\t\t)\n\t)')
    page = '(kicad_sch\n\t(paper "A4")' + lib + sym % (76.2, 50.8, "R1") + sym % (101.6, 50.8, "R2") + "\n)\n"
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "a.kicad_sch")
        open(f, "w", encoding="utf-8").write(page)
        q = Sheet(schread.load(f), page, {"A": ["R1:2", "R2:1"], "GND": ["R2:2"], "IO": ["R1:1"]}, {"IO"}, {"power": {"GND": "power:GND"}, "sheet": ""}, {"R1": 0, "R2": 0}, True)
    q.signals()
    assert q.flags([]) == [] and not q.finish() and not q.clash, q.clash
    assert q.bd.segments("A")[0] == [((80.01, 50.8), (97.79, 50.8))] and [k[0] for k, _, _ in q.sym] == ["GND"], (q.bd.segments("A"), q.sym)
    txt = q.text()
    assert txt.count("(hierarchical_label") == 1 and '(label "A"' in txt and txt.count("(wire") >= 2, txt
    m = patch(page, ["R1"], {"R1": {"Value": (70.0, 48.0, "left")}})
    assert m.count("(mirror y)") == 1 and "(at 70 48 90)" in m and patch(m, ["R1"], {}) == m
    # 테두리가 용지 여백을 넘으면 겹침으로 알림, 글자끼리는 이름이 붙어 보이지 않게 띄움
    for x, out in ((40.0, False), (BORDER + 1, True)):
        q.area, q.clash = {i: [(x + 60 * i, 60.0, x + 60 * i + 30, 80.0)] for i in range(FRAMES)}, []
        q.notes({i: "B%d" % i for i in range(FRAMES)})
        assert any("테두리 B0 ↔ 용지 테두리" in c for c in q.clash) == out, q.clash
    val = (text_rect("100nF", 3.0, -3.0, "left"), "C1 Value", "C1", False)
    assert pick_spot(up, "+3.3VA", "power:+3.3VA", STUB, False, [val], "U1", GAP)[0] > STUB
    # 최상위: 시트 상자마다 넘는 넷의 핀, 먼저 나온 시트는 오른쪽 다음 시트는 왼쪽
    rp = root_plan(["RF", "MCU"], {"RF": ["SCK", "SDA"], "MCU": ["SCK", "SDA"]})
    assert [[(n, d) for n, d, _ in t[5]] for t in rp] == [[("SCK", 1), ("SDA", 1)], [("SCK", -1), ("SDA", -1)]] and rp[1][1] > rp[0][1] + rp[0][3]
    print("selftest ok")


# 6. 전체
def main(proj, intent_path, style_path, force=False):
    intent = json.load(open(intent_path, encoding="utf-8"))
    style = json.load(open(style_path, encoding="utf-8"))
    if slash_nets(intent):
        sys.exit(print("실행 못 함: intent 넷 이름 앞의 / 를 빼야 함(/{slash}이름 이 됨): %s" % ", ".join(slash_nets(intent)), file=sys.stderr) or 2)
    pro = glob.glob(os.path.join(proj, "*.kicad_pro"))[0]
    name = os.path.splitext(os.path.basename(pro))[0]
    sch = os.path.join(proj, name + ".kicad_sch")
    nets = {n["name"]: n["pins"] for n in intent["nets"]}
    power, wires = {n: l for n, l in style.get("power", {}).items() if n in nets}, style.get("wires", {})
    bad = wrong_symbols(power, nets)
    if bad:
        sys.exit(print("실행 못 함: 전원 심볼의 이름이 넷 이름이 되므로 다른 넷과 합쳐짐: %s\n"
                       "  넷마다 다른 심볼을 쓰거나(+3.3VA 등), power 에서 빼서 라벨로 둘 것" % ", ".join(bad), file=sys.stderr) or 2)
    pnet = {p: n for n in power for p in nets[n]}
    for pr in style.get("power_wires", []):
        if pnet.get(pr[0]) is None or pnet.get(pr[0]) != pnet.get(pr[1]):
            sys.exit("power_wires %s: 같은 전원 넷 핀이 아님" % pr[:2])
    for n, w in wires.items():
        if n not in nets or not wired_ok(nets[n], w["pairs"]):
            sys.exit("wires.%s: 쌍이 넷의 모든 핀을 잇지 않음 %s" % (n, nets.get(n)))
    sheet = {c["ref"]: c.get("sheet", "") for c in intent["components"]}
    names = list(dict.fromkeys(s for s in sheet.values()))
    if len(names) > 1 and "" in names:
        sys.exit(print("실행 못 함: sheet 가 없는 부품이 섞여 있음 (schplace.py 를 다시 돌리면 채워짐): %s" % " ".join(r for r, s in sheet.items() if not s), file=sys.stderr) or 2)
    if names == [""]:
        names = []

    # 1) 백업, 빈 회로도에서 전원 심볼 견본 얻기. 파일은 임시로 고치고 실패하면 되돌림
    files = [sch] + [os.path.join(proj, s + ".kicad_sch") for s in names]
    if name in names:
        sys.exit(print("실행 못 함: 시트 이름이 프로젝트 이름과 같음: %s" % name, file=sys.stderr) or 2)
    ids, sids = old_ids(sch)
    had = [f for f in files if os.path.isfile(f)]
    for f in had:
        shutil.copy(f, f + ".bak")
    try:
        done = draw(proj, intent, style, sch, name, nets, power, sheet, names, ids, sids, force)
    except BaseException:
        done = False
        raise
    finally:
        if not done:
            for f in files:
                shutil.copy(f + ".bak", f) if f in had else os.path.exists(f) and os.remove(f)
    if not done:
        sys.exit(print("그리지 않음(회로도는 그대로). 위 겹침을 고쳐 다시 실행하거나, 남겨도 되는 겹침이면 --force") or 1)

    # 5) 검증
    ver = kce(proj, "sch", "verify", "--expect", intent_path)
    nc = None if ver.get("match") else nc_only(ver)
    if nc:
        print("intent.json 의 no_connect 에 빠진 핀 %d개 (쓰지 않는 핀이면 no_connect 에 넣고 다시 실행): %s" % (len(nc), json.dumps(nc)))
    erc = kce(proj, "check", "erc")
    ok = bool(ver.get("match")) and erc.get("errors", 1) == 0
    print("verify match=%s, ERC 오류 %s 경고 %s" % (ver.get("match"), erc.get("errors"), erc.get("warnings")))
    if not ver.get("match") and not nc:
        print({k: ver.get(k) for k in ("missing_nets", "extra_nets", "unconnected_pins", "missing_components", "merged", "split") if ver.get(k)})
    for v in (erc.get("violations") or [])[:0 if nc else 15]:  # 빠진 no_connect 는 핀마다 ERC 오류라 위 목록으로 대신함
        print("  ERC", v.get("severity"), v.get("type"), [i.get("pos") for i in v.get("items", [])])
    read = schread.report(sch)
    if not style.get("blocks"):
        print("읽기 기준은 새 배치(schplace.py 로 다시 놓은 회로도)에만 종료 코드에 넣음")
        read = True
    sys.exit(0 if ok and read else 1)


def draw(proj, intent, style, sch, name, nets, power, sheet, names, ids, sids, force):
    """빈 회로도에서 다시 그리는 함수. 겹침이 있는데 force 가 아니거나 선이 넷을 합치면 False"""
    new = bool(style.get("blocks"))
    paper = style.get("paper", "A4")
    pins_in = lambda s: {n: [p for p in ps if sheet.get(p.split(":")[0]) == s] for n, ps in nets.items()}
    per = {s: {n: ps for n, ps in pins_in(s).items() if ps} for s in names} if names else {"": nets}
    cross = {n for n in nets if n not in power and sum(n in v for v in per.values()) > 1}
    blank_schematic(sch, name)
    tpl, libs = templates(proj, sch, power)
    blank_schematic(sch, name)

    # 2) 시트 상자와 부품. 넷은 넘기지 않고 아래에서 직접 그림
    plan = root_plan(names, {s: [n for n in per[s] if n in cross] for s in names}, "A3") if names else []
    for s in names:
        f = os.path.join(proj, s + ".kicad_sch")
        if os.path.exists(f):
            os.remove(f)
    if plan:
        run_steps(proj, [["sch", "add-sheet", s, "--at", "%g,%g" % (x, y), "--size", "%g,%g" % (w, h)] for s, x, y, w, h, _ in plan])
        t = open(sch, encoding="utf-8").read()
        for s in names:
            if s in sids:
                now = re.search(r'\(uuid "([^"]*)"\)\s+\(property "Sheetname" "%s"' % re.escape(s), t)[1]
                t = t.replace(now, sids[s])
        for s, x, y, w, h, _ in plan:  # kce 는 1.27 격자에 맞추므로 좌표를 그대로 다시 적음
            t = re.sub(r'\(at [^)]*\)(\s+)\(size [^)]*\)((?:(?!\(sheet\b).)*?\(property "Sheetname" "%s")' % re.escape(s),
                       lambda m: "(at %s %s)%s(size %s %s)%s" % (num(x), num(y), m[1], num(w), num(h), m[2]), t, count=1, flags=re.S)
        open(sch, "w", encoding="utf-8").write(t)
    red = dict(intent, components=[], nets=[])
    red.pop("no_connect", None)  # 반전한 뒤의 핀 자리에 직접 그림
    red.pop("power_flags", None)
    for c in intent["components"]:
        c = dict(c)
        if c["ref"] in style.get("place", {}):
            x, y, a = style["place"][c["ref"]]
            c["at"], c["angle"] = [x, y], a
        if c["ref"] in ids and "uuid" not in c:
            c["uuid"] = ids[c["ref"]]
        red["components"].append(c)
    tmp = os.path.join(proj, ".schstyle-intent.json")
    json.dump(red, open(tmp, "w", encoding="utf-8"), indent=1)
    try:
        kce(proj, "sch", "apply", tmp)
    finally:
        os.remove(tmp)

    # 3) 시트마다 그림 만들기
    mirror = set(style.get("mirror", []))
    block = {r: i for i, b in enumerate(style.get("blocks", [])) for r in b}
    comp = {c["ref"]: c for c in intent["components"]}
    count, want, clash, merged, out, crossed = [0], list(style.get("pwr_flags", [])), [], [], [], 0
    for s in names or [""]:
        f = os.path.join(proj, s + ".kicad_sch") if s else sch
        t = patch(open(f, encoding="utf-8").read(), mirror, {})
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(t)
        late, shy, best, todo = set(), [], None, want
        for _ in range(5):  # 선을 못 이은 핀이 나오면 그 이름표를 먼저 앉히고 다시 그림(전원 심볼이 비켜 섬). 겹침이 가장 적은 그림을 씀
            S = Sheet(schread.load(f), t, per[s], cross, dict(style, sheet=s, power=power, no_connect=intent.get("no_connect", [])), block, new, late, shy)
            S.signals()
            rest = S.flags(todo)
            add, bad = S.notes({i: heading(style["blocks"][i], comp, {r: {"npads": len(v)} for r, v in S.got.items()}, style.get("titles", {}))
                                for i in {block[r] for r in S.syms if r in block}}), S.finish()
            score = (len(bad), len(S.clash), len(S.late))
            if best is None or score < best[0]:
                best = (score, S, add, bad, rest)
            more = [(o[0], o[1], None, True) for o in S.obst if o[1].startswith("라벨 ") and any("심볼" in c and o[1] in c for c in S.clash)]
            more = [o for o in more if o not in shy]
            if not new or not S.clash or S.late == late and not more:
                break
            late, shy = set(S.late), shy + more
        _, S, add, bad, want = best
        merged += ["%s%s" % (s + ": " if s else "", " = ".join(m)) for m in bad]
        clash += ["%s%s" % (s + ": " if s else "", c) for c in S.clash]
        crossed += getattr(S, "crossed", 0)
        path = re.search(r'\(path "([^"]+)"\s+\(reference', t)
        ttl = dict(style.get("title", {}))
        used = {k[1] for k, _, _ in S.sym}
        t = insert(patch(t, mirror, S.spots), {n: v for n, v in libs.items() if n in used},
                   add + S.text() + power_symbols(tpl, S.sym, path[1] if path else "/", count), ttl, paper)
        out.append((f, t))
    if want:
        print("PWR_FLAG %s: 놓지 못함. intent.json 의 넷에 없는 핀" % ", ".join(want))
    if merged:
        print("선이 다른 넷에 닿음 %d곳 (그리지 않음):" % len(merged))
        for m in merged:
            print("  " + m)
        return False
    if clash:
        print("겹침 %d곳 (style.json 의 place, stubs, fields, texts 로 직접 옮길 것):" % len(clash))
        for c in clash:
            print("  겹침: " + c)
        if not force:
            return False
    if new:
        print("선이 서로 가로지르는 곳 %d" % crossed)

    # 4) 쓰기
    if plan:
        t, add = root_text(open(sch, encoding="utf-8").read(), plan)
        out.append((sch, insert(t, {}, add, style.get("title", {}), "A3")))
    for f, t in out:
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(t)
    return True


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif len(sys.argv) - ("--force" in sys.argv) == 4:
        main(*[a for a in sys.argv[1:] if a != "--force"], force="--force" in sys.argv)
    else:
        print(open(__file__, encoding="utf-8").read().split("\nimport")[0])
        sys.exit(1)
