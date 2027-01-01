# 대전류 경로의 동박 검사: 한 넷의 존, 트랙, 패드, 비아를 저항망으로 풀어 저항, 전압 강하, 손실, 전류가 몰리는 자리, 비아당 전류를 잰다
# 사용: "$KPY" current.py <board.kicad_pcb> --path "PH_A:Q1,Q2:J3:35" [--path ...] [--oz 1,0.5,0.5,1] [--rise 20] [--grid 0.25]
#       python current.py --selftest
#   --path   넷:출발 부품:도착 부품:전류[A RMS]. 부품은 쉼표로 여러 개, 패드 하나만이면 Q1.5 (넷 이름 앞 / 는 없어도 됨)
#   --oz     구리 층별 두께 [oz], 위층부터. 없으면 보드 스택업, 그것도 없으면 바깥 1 / 안쪽 0.5
#   --rise   허용 온도 상승 [°C] (기본 20). 준 경로가 모두 함께 흐를 때의 값으로 판정
#   --drop   허용 전압 강하 [%] (기본 3). 이름에서 전압을 읽을 수 있는 넷(+5V, +3V3, +24V)만 판정
#   --grid   격자 한 칸 [mm] (기본 0.25, 칸이 아주 많은 넓은 면은 0.5). 이보다 좁은 틈과 목은 뭉개짐. 두 칸보다 가는 트랙과 패드는 폭만큼 컨덕턴스를 줄여 따로 그림
# 계산: 부품 패드는 같은 전위로 보고 격자 저항망을 풂(구리 60°C 비저항). 존은 파일에 저장된 채움을 씀 (먼저 kce pcb zone fill)
# 온도: 위 손실을 열원으로 두고 기판을 얇은 판으로 풂(모든 넷 존의 구리와 FR4 로 퍼지고 양면 자연 대류로 식음). 부품 발열, 방열판, 바람은 넣지 않음
#       FR4 위 1oz 트랙에서 IPC-2221 식보다 폭 0.5~3mm 에 약 1~2배 높게(안전 쪽으로) 나옴
# 비아: 홀로 선 비아 기준 허용 전류(도금 단면을 IPC-2221 안쪽 도체 식에 넣음)와 비교해 참고로 알림. 넓은 동박 사이 비아는 더 견디므로 판정에는 쓰지 않음
# 종료 코드: 0 허용 안 / 1 온도 상승이나 전압 강하 초과, 이어지지 않은 경로 / 2 실행 못 함 (numpy나 pcbnew 없음, 인자 오류)
# 실행한 인자는 보드 폴더의 current.json 에 적어 두고, gate.py 가 같은 경로로 다시 돌림
import sys, os, re, json, math, argparse
import kpaths

try:
    import numpy as np
except ImportError:
    np = None

RHO = 1.99e-5       # 구리 비저항, 60°C [Ω mm]
OZ = 0.035          # 1oz 두께 [mm]
PLATING = 0.018     # 비아 도금 두께 [mm] (임의 값, 제조사 확인 후 조정 필요)
WINDOW = 1.0        # 전류 밀도를 평균하는 창 [mm] (격자 모서리의 튀는 값을 누름, 임의 값)
K_CU = 0.39         # 구리 열전도율 [W/(mm K)]
K_FR4 = 3e-4        # FR4 면 방향 열전도율 [W/(mm K)] (임의 값, 제조사 확인 후 조정 필요)
H_AIR = 1e-5        # 자연 대류와 복사의 열전달, 한 면 [W/(mm2 K)] (10 W/m2K, 임의 값)
T_GRID = 0.5        # 온도 격자 한 칸 [mm]
BIG = 100000        # 한 넷의 구리 칸이 이보다 많으면 온도 격자로 풂 (GND 면 24만 칸 25초 → 3초, 저항 차이 4%, 2026-12-22 측정)
TOL = 1e-6          # 반복 풀이 상대 오차


def die(msg):
    print("실행 못 함: " + msg, file=sys.stderr)
    sys.exit(2)


# 1. IPC-2221: 단면 [mm2] 의 도체가 온도 상승 dt [°C] 안에서 흘릴 수 있는 전류 [A]
def ipc_amps(dt, area, outer):
    return (0.048 if outer else 0.024) * dt ** 0.44 * (area * 1550.0) ** 0.725


# 1-1. 넷 이름에서 전압 [V] 을 읽는 함수 (+5V, +3V3, /24V_IN), 못 읽으면 None
def volts(net):
    m = re.match(r"(?:.*/)?\+?(\d+)(?:V(\d*)|\.(\d+)V)A?(?![A-Za-z0-9])", net.upper())
    return float("%s.%s" % (m[1], m[2] or m[3] or 0)) if m else None


# 1-2. 가는 트랙(폭 w [mm])을 가운데 선을 따라 한 칸 폭 계단으로 옮기는 함수. (칸 번호 y, x 배열, 컨덕턴스 비율)
#      계단은 실제 길이보다 (|dx| + |dy|) / 길이 배 길므로 비율에 되돌려 넣음
def stair(p, q, w, x0, y0, h):
    (ax, ay), (bx, by) = [(math.floor((x - x0) / h), math.floor((y - y0) / h)) for x, y in (p, q)]
    dx, dy, sx, sy = abs(bx - ax), abs(by - ay), 1 if bx >= ax else -1, 1 if by >= ay else -1
    xs, ys, i, j = [ax], [ay], 0, 0
    while i < dx or j < dy:
        if j >= dy or (i < dx and (i + 0.5) * dy <= (j + 0.5) * dx):
            i += 1
        else:
            j += 1
        xs.append(ax + sx * i)
        ys.append(ay + sy * j)
    L = math.hypot(q[0] - p[0], q[1] - p[1])
    return np.array(ys), np.array(xs), w / h * ((abs(q[0] - p[0]) + abs(q[1] - p[1])) / L if L else 1)


# 1-3. 패드의 긴 방향 가운데 선 (끝1, 끝2, 폭) [mm]. at 중심, sx/sy 크기, deg 회전 [°] (y 는 아래로 증가)
def spine(at, sx, sy, deg):
    a = math.radians(deg if sx >= sy else deg + 90)
    dx, dy = max(sx, sy) / 2 * math.cos(a), -max(sx, sy) / 2 * math.sin(a)
    return (at[0] - dx, at[1] - dy), (at[0] + dx, at[1] + dy), min(sx, sy)


# 2. 꺾은선 고리 목록(바깥선과 구멍)을 격자 칸 중심 기준 홀짝 규칙으로 채운 칸 배열을 만드는 함수
def raster(rings, x0, y0, nx, ny, h):
    m = np.zeros((ny, nx), bool)
    segs = [np.concatenate([np.asarray(r, float), np.roll(np.asarray(r, float), -1, 0)], 1) for r in rings if len(r) > 2]
    if not segs:
        return m
    s = np.concatenate(segs)
    s = s[s[:, 1] != s[:, 3]]
    j0 = max(0, math.floor((s[:, [1, 3]].min() - y0) / h))
    j1 = min(ny, math.ceil((s[:, [1, 3]].max() - y0) / h) + 1)
    for j in range(j0, j1):
        y = y0 + (j + 0.5) * h
        c = s[(s[:, 1] <= y) != (s[:, 3] <= y)]
        xs = np.sort(c[:, 0] + (y - c[:, 1]) * (c[:, 2] - c[:, 0]) / (c[:, 3] - c[:, 1]))
        for a, b in zip(xs[::2], xs[1::2]):
            m[j, max(0, math.ceil((a - x0) / h - 0.5)):max(0, math.floor((b - x0) / h - 0.5) + 1)] = True
    return m


# 3. 저항망 풀이
# 3-1. 마디 A-B 를 컨덕턴스 G 로 잇고 leak 로 새는 망에 rhs 를 넣었을 때의 마디 값을 켤레기울기법으로 구하는 함수 (free 가 아닌 마디는 v 값 고정)
def pcg(A, B, G, leak, rhs, free, v):
    n = len(v)
    diag = np.bincount(A, G, n) + np.bincount(B, G, n) + leak
    free = free & (diag > 0)

    def mul(x):
        f = G * (x[A] - x[B])
        return (np.bincount(A, f, n) - np.bincount(B, f, n) + leak * x) * free
    inv = np.where(free, 1 / np.where(diag > 0, diag, 1), 0)
    r = rhs * free - mul(v)
    z = inv * r
    p, rz = z.copy(), float(r @ z)
    stop = rz * TOL ** 2
    for _ in range(20000):
        if rz <= stop or rz == 0:
            break
        q = mul(p)
        a = rz / float(p @ q)
        v = v + a * p
        r -= a * q
        z = inv * r
        rz, old = float(r @ z), rz
        p = z + (rz / old) * p
    return v


# 3-2. mask[층, y, x] 구리, thick 층 두께 [mm], src/dst 출발과 도착 칸, vias = [(칸 번호 배열 A, 칸 번호 배열 B, 컨덕턴스 [S])]
#      (전체 저항 [Ω], 칸별 전위(출발 1, 도착 0), 칸별 전류 밀도 [A/mm], 비아별 전류 [A], 층별 손실 비율, 비아 손실 비율, 칸별 손실 [W, 층 합]) 또는 이어지지 않으면 None. 모두 1A 기준
#      part[층, y, x] 는 칸이 가는 트랙뿐일 때의 컨덕턴스 비율 (없으면 모두 1)
def solve(mask, thick, src, dst, vias, h, part=None):
    nl, ny, nx = mask.shape
    part = np.ones(mask.shape) if part is None else part
    idx = np.full(mask.shape, -1)
    n = int(mask.sum())
    idx[mask] = np.arange(n)
    A, B, G = [], [], []
    for l in range(nl):
        f = part[l]
        for a, b, u, v in ((idx[l, :, :-1], idx[l, :, 1:], f[:, :-1], f[:, 1:]), (idx[l, :-1, :], idx[l, 1:, :], f[:-1], f[1:])):
            ok = (a >= 0) & (b >= 0)
            A.append(a[ok])
            B.append(b[ok])
            G.append(np.minimum(u, v)[ok] * thick[l] / RHO)
    horiz = np.concatenate([np.full(len(a), k % 2 == 0) for k, a in enumerate(A)])
    ne, owner = len(horiz), []
    for k, (ca, cb, g) in enumerate(vias):  # 비아 둘레 칸끼리 고르게 나눠 이음
        m = max(len(ca), len(cb))
        A.append(idx.ravel()[np.resize(ca, m)])
        B.append(idx.ravel()[np.resize(cb, m)])
        G.append(np.full(m, g / m))
        owner += [k] * m
    A, B, G = np.concatenate(A), np.concatenate(B), np.concatenate(G)
    s, d = src[mask], dst[mask]
    v = pcg(A, B, G, 0, np.zeros(n), ~(s | d), s.astype(float))
    f = G * (v[A] - v[B])
    total = float(np.sum(f[s[A] & ~s[B]]) - np.sum(f[s[B] & ~s[A]]))
    if total <= 1e-9 * G.max():
        return None
    f /= total

    def grid(x):
        out = np.zeros(mask.shape)
        out[mask] = x
        return out

    def spread(w, sel=slice(None)):  # 선분 값을 양 끝 칸에 절반씩
        return (np.bincount(A[sel], w, n) + np.bincount(B[sel], w, n)) / 2
    e = np.arange(ne)
    ex, ey = e[horiz], e[~horiz]
    j = np.hypot(spread(f[ex], ex), spread(f[ey], ey)) / h
    loss = f * f / G
    layer = np.nonzero(mask)[0]
    iv = np.bincount(owner, f[ne:], len(vias)) if vias else np.zeros(0)
    return (1 / total, grid(v), grid(j) / part, np.abs(iv), np.bincount(layer[A[:ne]], loss[:ne], nl) / loss.sum(),
            loss[ne:].sum() / loss.sum(), grid(spread(loss)).sum(0))


# 3-3. 칸별 손실 q [W] 가 판에 퍼질 때 온도 상승 [°C]. kt 칸별 (열전도율 x 두께) 합 [W/K], 기판 밖은 0
def heat(q, kt, h):
    ny, nx = kt.shape
    idx, k = np.arange(ny * nx).reshape(ny, nx), kt.ravel()
    A = np.concatenate([idx[:, :-1].ravel(), idx[:-1].ravel()])
    B = np.concatenate([idx[:, 1:].ravel(), idx[1:].ravel()])
    G = 2 * k[A] * k[B] / np.maximum(k[A] + k[B], 1e-12)
    return pcg(A, B, G, 2 * H_AIR * h * h * (k > 0), q.ravel(), k > 0, np.zeros(ny * nx)).reshape(ny, nx)


# 3-4. c x c 칸을 하나로 합치는 함수
def coarse(a, c):
    ny, nx = (-(-x // c) * c for x in a.shape)
    return np.pad(a, ((0, ny - a.shape[0]), (0, nx - a.shape[1]))).reshape(ny // c, c, nx // c, c).sum((1, 3))


# 4. 구리 칸만 세어 창 평균을 내는 함수 (한 층)
def smooth(j, mask, k):
    def box(a):
        c = np.pad(a, ((k + 1, k), (k + 1, k))).cumsum(0).cumsum(1)
        w = 2 * k + 1
        return c[w:, w:] - c[:-w, w:] - c[w:, :-w] + c[:-w, :-w]
    n = box(mask.astype(float))
    return np.where(mask, box(j * mask) / np.maximum(n, 1), 0)


# 5. 스택업 글에서 구리 층 두께와 층 중심 높이 [mm] 를 읽는 함수. 없으면 (None, None)
def stack(text, names):
    m = re.search(r"\(stackup(.*?)\n\t\t\)", text.replace("\r\n", "\n"), re.S)
    if not m:
        return None, None
    cu, z, at = {}, 0.0, {}
    for name, body in re.findall(r'\(layer "([^"]+)"(.*?)(?=\(layer "|\Z)', m.group(1), re.S):
        t = sum(float(x) for x in re.findall(r"\(thickness ([\d.]+)", body))
        if name in names:
            cu[name], at[name] = t, z + t / 2
        z += t
    if set(cu) != set(names) or not all(cu.values()):
        return None, None
    return [cu[x] for x in names], [at[x] for x in names]


def selftest():
    if np is None:
        print("current selftest 건너뜀: numpy 없음")
        return
    h, t = 0.25, 0.035
    # 1) 40 x 5mm 직선 동박: R = rho L / (w t), 밀도 = 1A / 5mm
    m = np.ones((1, 20, 160), bool)
    s, d = np.zeros_like(m), np.zeros_like(m)
    s[:, :, 0] = True
    d[:, :, -1] = True
    R, v, j, _, _, _, q = solve(m, [t], s, d, [], h)
    want = RHO * (159 * h) / (5.0 * t)
    assert abs(v[0, 10, 40] - (1 - 40 / 159)) < 1e-3                 # 길이의 1/4 지점 전위: 같은 배선을 나눠 쓰는 부하의 강하를 더할 때 씀
    assert abs(q.sum() / R - 1) < 1e-3 and abs(R / want - 1) < 1e-3 and abs(j[0, 10, 80] - 0.2) < 1e-3, (R, want, j[0, 10, 80])
    # 2) 가운데를 1mm 로 조이면 저항이 늘고 가장 몰리는 자리가 목에 있음
    m2 = m.copy()
    m2[0, :8, 76:84] = m2[0, 12:, 76:84] = False
    R2, _, j2 = solve(m2, [t], s, d, [], h)[:3]
    sj = smooth(j2[0], m2[0], 2)
    y, x = np.unravel_index(sj.argmax(), sj.shape)
    assert R2 > R * 1.1 and 74 <= x <= 85 and 8 <= y < 12 and 0.8 < sj.max() < 1.3, (R2, x, y, sj.max())
    # 3) 두 층을 비아 4개로만 이으면 비아 전류 합이 1A, 끊으면 None
    m3 = np.zeros((2, 20, 160), bool)
    m3[0, :, :90] = m3[1, :, 70:] = True
    s3, d3 = np.zeros_like(m3), np.zeros_like(m3)
    s3[0, :, 0] = True
    d3[1, :, -1] = True
    vias = [(np.array([yy * 160 + 80]), np.array([20 * 160 + yy * 160 + 80]), 1 / 6e-4) for yy in (3, 8, 12, 17)]
    R3, _, _, iv, layers, vl, _ = solve(m3, [t, t], s3, d3, vias, h)
    assert abs(iv.sum() - 1) < 1e-3 and R3 > R and abs(layers.sum() + vl - 1) < 1e-6, (R3, iv, layers, vl)
    assert solve(m3, [t, t], s3, d3, [], h) is None
    # 3-1) 두 칸보다 가는 0.2mm 트랙: 가로와 45도 모두 R = rho L / (w t) 와 10% 안
    for q0 in ((30.1, 10.1), (20.1, 20.1)):
        ys, xs, f = stair((0.1, 0.1), q0, 0.2, 0, 0, h)
        m4, p4 = np.zeros((1, 90, 130), bool), np.ones((1, 90, 130))
        m4[0, ys, xs], p4[0, ys, xs] = True, f
        s4, d4 = np.zeros_like(m4), np.zeros_like(m4)
        s4[0, ys[0], xs[0]] = d4[0, ys[-1], xs[-1]] = True
        got = solve(m4, [t], s4, d4, [], h, p4)[0]
        want = RHO * math.hypot(q0[0] - 0.1, q0[1] - 0.1) / (0.2 * t)
        assert abs(got / want - 1) < 0.1, (q0, got, want)
    # 3-2) 칸 중심을 하나도 덮지 못하는 0.25 x 1.0mm 패드도 가운데 선으로는 칸이 생김. 90도 돌린 패드는 세로
    (px, py), (qx, qy), w = spine((0.5, 0.75), 1.0, 0.25, 90)
    pad = [(0.375, 0.25), (0.625, 0.25), (0.625, 1.25), (0.375, 1.25)]
    assert abs(px - 0.5) < 1e-9 and abs(qx - 0.5) < 1e-9 and abs(abs(py - qy) - 1) < 1e-9 and w == 0.25
    assert raster([pad], 0, 0, 8, 8, 0.5).sum() == 0 and len(stair((px, py), (qx, qy), w, 0, 0, 0.5)[0]) >= 2
    assert [volts(n) for n in ("+5V", "+3V3", "/24V_IN", "+3.3VA", "+1V8", "/PH_A", "GND", "+BATT")] == [5, 3.3, 24, 3.3, 1.8, None, None, None], [volts(n) for n in ("/24V_IN", "+3.3VA")]
    # 4) 채우기: 구멍 뚫린 사각형 10 x 10, 구멍 4 x 4
    r = raster([[(0, 0), (10, 0), (10, 10), (0, 10)], [(3, 3), (7, 3), (7, 7), (3, 7)]], -1, -1, 48, 48, h)
    assert abs(r.sum() * h * h - 84) < 1.5 and not r[24, 24], r.sum() * h * h
    # 5) 허용 전류: 0.3mm 비아는 10°C 에 0.7~0.9A (TI SLVA959B 표는 12mil 0.84A)
    assert 0.6 < ipc_amps(10, math.pi * 0.3 * PLATING, False) < 0.9
    # 6) 온도: FR4 만 있는 판의 1oz 트랙에 IPC-2221 의 10°C 전류. 손계산(양옆 FR4 핀 + 트랙 자리 대류)과 5% 안, IPC 의 0.7~2.2배
    for w in (0.5, 1, 3):
        c, kt, q = int(w / h), np.full((400, 8), K_FR4 * 1.6), np.zeros((400, 8))
        kt[200:200 + c] += K_CU * t
        q[200:200 + c] = ipc_amps(10, w * t, True) ** 2 * RHO * h / (w * t) / c
        want = q[200:200 + c, 0].sum() / h / (2 * math.sqrt(K_FR4 * 1.6 * 2 * H_AIR) + w * 2 * H_AIR)
        got = heat(q, kt, h).max()
        assert abs(got / want - 1) < 0.05 and 7 < got < 22, (w, got, want)
    print("current selftest 통과")


# 6. 다각형 묶음을 [[바깥선, 구멍, ...], ...] 점 목록 [mm] 으로 바꾸는 함수
def rings(poly):
    return [[[(c.CPoint(q).x / 1e6, c.CPoint(q).y / 1e6) for q in range(c.PointCount())]
             for c in [poly.Outline(i)] + [poly.Hole(i, q) for q in range(poly.HoleCount(i))]] for i in range(poly.OutlineCount())]


# 7. 보드에서 넷 하나의 구리를 격자로 옮기고 경로 하나를 풀어 결과 줄을 출력하고 c x c 칸씩 합친 손실 [W] 을 돌려주는 함수. 이어지지 않으면 None
#    둘째 값은 (넷, 출발, 도착, 칸별 전압 강하 [V], 도착 칸)
def path(b, pcbnew, spec, names, thick, zpos, rise, x0, y0, nx, ny, h, c):
    to = pcbnew.ToMM
    try:
        net, frm, dest, amps = spec.rsplit(":", 3)
        amps = float(amps)
    except ValueError:
        die("--path 형식은 넷:출발:도착:전류 (받은 값: %s)" % spec)
    pads = [p for p in b.GetPads() if net and p.GetNetname().lstrip("/") == net.lstrip("/")] or \
        [p for p in b.GetPads() if net and p.GetNetname().rsplit("/", 1)[-1] == net.rsplit("/", 1)[-1]]  # 시트 안 넷은 /POWER/VIN 꼴이라 끝 이름으로도 찾음
    if not pads:
        die("넷 %s 의 패드가 없음" % net)
    full = pads[0].GetNetname()

    def pick(arg):
        out = []
        for one in arg.split(","):
            ref, _, num = one.strip().partition(".")
            got = [p for p in pads if p.GetParentFootprint().GetReference() == ref and (not num or p.GetNumber() == num)]
            if not got:
                die("%s 에 넷 %s 패드가 없음" % (one, full))
            out += got
        return out
    a, z = pick(frm), pick(dest)
    lids = [b.GetLayerID(x) for x in names]
    shapes = [[] for _ in names]  # 층별 [고리 목록]

    def outline(item, k):
        poly = pcbnew.SHAPE_POLY_SET()
        item.TransformShapeToPolygon(poly, lids[k], 0, pcbnew.FromMM(0.01), pcbnew.ERROR_INSIDE)
        return rings(poly)
    zones = [zn for zn in b.Zones() if not zn.GetIsRuleArea() and zn.GetNetname() == full]
    filled = [(k, zn) for zn in zones for k, l in enumerate(lids) if zn.IsOnLayer(l) and zn.HasFilledPolysForLayer(l)]
    if zones and not filled:
        die("넷 %s 존이 채워져 있지 않음 (먼저 kce pcb zone fill)" % full)
    for k, zn in filled:
        shapes[k] += rings(zn.GetFilledPolysList(lids[k]))
    tracks = [t for t in b.GetTracks() if t.GetNetname() == full]
    xy = lambda v: (to(v.x), to(v.y))
    # 가는 트랙과 패드 [(항목, (끝1, 끝2, 폭))]. 칸보다 좁은 패드는 칸 중심을 하나도 덮지 못해 도착 칸이 비고 끊긴 것으로 나옴 (0.25mm 폭 QFN 패드, 격자 0.5)
    thin = [(t, (xy(t.GetStart()), xy(t.GetEnd()), to(t.GetWidth()))) for t in tracks if t.Type() == pcbnew.PCB_TRACE_T and to(t.GetWidth()) < 2 * h]
    fine = {id(t) for t, _ in thin}
    small = {id(p): spine(xy(p.GetBoundingBox().Centre()), to(p.GetSize().x), to(p.GetSize().y), p.GetOrientationDegrees()) for p in pads if to(min(p.GetSize().x, p.GetSize().y)) < 2 * h}
    thin += [(p, small[id(p)]) for p in pads if id(p) in small]
    for it in [t for t in tracks if id(t) not in fine] + pads:
        for k, l in enumerate(lids):
            if it.IsOnLayer(l):
                shapes[k] += outline(it, k)
    barrels = [(to(t.GetPosition().x), to(t.GetPosition().y), to(t.Cast().GetDrillValue())) for t in tracks if t.Type() == pcbnew.PCB_VIA_T]
    n_via = len(barrels)
    barrels += [(to(p.GetPosition().x), to(p.GetPosition().y), to(min(p.GetDrillSize().x, p.GetDrillSize().y))) for p in pads if p.GetDrillSize().x > 0]
    mask = np.zeros((len(names), ny, nx), bool)
    for k, L in enumerate(shapes):
        for g in L:
            mask[k] |= raster(g, x0, y0, nx, ny, h)
    part = np.where(mask, 1.0, 0.0)
    for t, line in thin:
        ys, xs, f = stair(*line, x0, y0, h)
        for k in [k for k, l in enumerate(lids) if t.IsOnLayer(l)]:
            part[k, ys, xs] = np.maximum(part[k, ys, xs], min(f, 1))
            mask[k, ys, xs] = True
    part[~mask] = 1
    if c > 1 and mask.sum() > BIG:
        return path(b, pcbnew, spec, names, thick, zpos, rise, x0, y0, nx // c, ny // c, h * c, 1)

    def cells(ps):
        m = np.zeros_like(mask)
        for p in ps:
            for k, l in enumerate(lids):
                if p.IsOnLayer(l):
                    for g in outline(p, k):
                        m[k] |= raster(g, x0, y0, nx, ny, h)
                    if id(p) in small:
                        ys, xs, _ = stair(*small[id(p)], x0, y0, h)
                        m[k, ys, xs] = True
        return m & mask
    src, dst = cells(a), cells(z)
    if (src & dst).any():
        die("출발과 도착 패드가 겹침: " + spec)
    yy, xx = np.mgrid[0:ny, 0:nx]
    vias, who = [], []
    for q, (x, y, drill) in enumerate(barrels):  # 도금 통: 이웃 구리 층끼리 이음
        near = np.hypot(x0 + (xx + 0.5) * h - x, y0 + (yy + 0.5) * h - y) <= max(drill / 2, h * 0.75)
        on = [(k, np.flatnonzero(near & mask[k]) + k * nx * ny) for k in range(len(names))]
        on = [(k, c) for k, c in on if len(c)]
        for (k1, c1), (k2, c2) in zip(on, on[1:]):
            vias.append((c1, c2, math.pi * drill * PLATING / (RHO * (zpos[k2] - zpos[k1]))))
            who.append(q)
    got = solve(mask, thick, src, dst, vias, h, part)
    print("[%s] %s → %s, %g A (격자 %g mm)" % (full, frm, dest, amps, h))
    if got is None:
        print("  FAIL 구리로 이어지지 않음 (존 채움과 비아 확인)")
        return None, None
    R, pot, j, iv, share, vshare, loss = got
    print("  저항 %.2f mΩ, 전압 강하 %.0f mV, 손실 %.2f W (비아 %.0f%%, %s)" % (
        R * 1e3, R * amps * 1e3, R * amps ** 2, vshare * 100, ", ".join("%s %.0f%%" % (x, s * 100) for x, s in zip(names, share) if s >= 0.005)))
    for k, name in enumerate(names):
        s = smooth(j[k], mask[k], round(WINDOW / h / 2)) * ~(src[k] | dst[k]) * amps
        iy, ix = np.unravel_index(s.argmax(), s.shape)
        if share[k] >= 0.02:                    # 전류가 거의 없는 층은 뺌
            print("  %s 가장 몰리는 자리 (%.1f, %.1f) %.1f A/mm" % (name, x0 + (ix + 0.5) * h, y0 + (iy + 0.5) * h, s[iy, ix]))
    per = {}
    for q, i in zip(who, iv):
        if q < n_via:
            per[q] = max(per.get(q, 0), i * amps)
    if per:
        lim = {q: ipc_amps(rise, math.pi * barrels[q][2] * PLATING, False) for q in per}
        over = [q for q in per if per[q] > lim[q]]
        top = max(per, key=lambda q: per[q] / lim[q])
        print("  비아 %d개, 가장 센 곳 (%.1f, %.1f) 드릴 %g 에 %.2f A (참고: 홀로 선 비아 허용 약 %.2f A%s)" % (
            n_via, *barrels[top], per[top], lim[top], ", 넘는 비아 %d개" % len(over) if over else ""))
    return coarse(loss, c) * amps ** 2, (full, frm, dest, (1 - pot) * R * amps, dst)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("--path", action="append", required=True)
    ap.add_argument("--oz")
    ap.add_argument("--rise", type=float, default=20)
    ap.add_argument("--drop", type=float, default=3)
    ap.add_argument("--grid", type=float)
    a = ap.parse_args(argv)
    if np is None:
        die("numpy 없음 (이 python 에 설치: python -m pip install numpy)")
    try:
        import pcbnew
    except ImportError:
        die('pcbnew 없음, KiCad 내장 python("$KPY")으로 실행')
    try:
        text = open(a.board, encoding="utf-8").read()
        kpaths.quiet()
        b = pcbnew.LoadBoard(a.board)
    except OSError as e:
        die("보드를 열 수 없음: %s" % e)
    names = [b.GetLayerName(l) for l in b.GetEnabledLayers().CuStack()]
    thick, zpos = stack(text, names)
    src = "스택업"
    if zpos is None:
        n, total = len(names), pcbnew.ToMM(b.GetDesignSettings().GetBoardThickness())
        zpos = [total * k / max(n - 1, 1) for k in range(n)]
        thick, src = [OZ if x in ("F.Cu", "B.Cu") else OZ / 2 for x in names], "기본값, 스택업 없음"
    if a.oz:
        try:
            thick, src = [float(x) * OZ for x in a.oz.split(",")], "--oz"
        except ValueError:
            die("--oz 는 1,0.5,0.5,1 형식")
    if len(thick) != len(names):
        die("--oz 값 %d개, 구리 층 %d개" % (len(thick), len(names)))
    print("구리 두께(%s): %s" % (src, ", ".join("%s %.4g mm" % x for x in zip(names, thick))))
    c = max(1, round(T_GRID / (a.grid or 0.25)))
    h, to, edge = a.grid or 0.25, pcbnew.ToMM, pcbnew.SHAPE_POLY_SET()
    if not b.GetBoardPolygonOutlines(edge, False):
        die("보드 외곽선이 닫혀 있지 않음")
    edge = rings(edge)
    pts = np.array([q for g in edge for q in g[0]])
    x0, y0 = pts.min(0) - c * h
    nx, ny = (int(v) * c for v in np.ceil((pts.max(0) + c * h - (x0, y0)) / (c * h)))
    grid = (x0, y0, nx, ny, h)
    board = np.any([raster(g, *grid) for g in edge], 0)
    kt = board * K_FR4 * to(b.GetDesignSettings().GetBoardThickness())
    for k, l in enumerate(b.GetLayerID(x) for x in names):
        cu = [raster(g, *grid) for zn in b.Zones() if not zn.GetIsRuleArea() and zn.IsOnLayer(l) and zn.HasFilledPolysForLayer(l)
              for g in rings(zn.GetFilledPolysList(l))]
        if cu:
            kt = kt + np.any(cu, 0) * board * K_CU * thick[k]
    kt = coarse(kt, c) / c ** 2
    ok, total, runs = True, 0, []
    for s in a.path:
        loss, run = path(b, pcbnew, s, names, thick, zpos, a.rise, *grid, 1 if a.grid else c)
        if loss is None:
            ok = False
            continue
        runs.append(run)
        t = heat(loss if loss.shape == kt.shape else coarse(loss, c), kt, c * h)
        print("  이 경로로 오르는 온도 최고 +%.0f°C" % t.max())
        total = total + t
    for net, frm, dest, _, dst in runs:  # 같은 넷의 같은 출발에서 나간 경로는 배선을 나눠 쓰므로 강하를 더함
        v, sag = volts(net), max(sum(r[3] for r in runs if r[:2] == (net, frm))[dst])
        if v:
            low = sag > v * a.drop / 100
            print("%s 전압 강하 [%s] %s → %s: 함께 흐를 때 %.0f mV = %.1f%%, 허용 %g%%" % ("FAIL" if low else "PASS", net, frm, dest, sag * 1e3, sag / v * 100, a.drop))
            ok = ok and not low
    if np.any(total):
        iy, ix = np.unravel_index(total.argmax(), total.shape)
        hot = total[iy, ix] > a.rise
        print("%s 경로 %d개가 함께 흐를 때 최고 +%.0f°C (%.1f, %.1f), 허용 +%g°C (어림값, 부품 발열과 방열판 제외)" % (
            "FAIL" if hot else "PASS", len(a.path), total[iy, ix], x0 + (ix + 0.5) * c * h, y0 + (iy + 0.5) * c * h, a.rise))
        ok = ok and not hot
    with open(os.path.join(os.path.dirname(os.path.abspath(a.board)), "current.json"), "w", encoding="utf-8") as f:
        json.dump({"path": a.path, "oz": a.oz, "rise": a.rise, "drop": a.drop, "grid": a.grid}, f, ensure_ascii=False, indent=1)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
