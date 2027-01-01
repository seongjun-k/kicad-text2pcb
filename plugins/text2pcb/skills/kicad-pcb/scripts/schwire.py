# 회로도 자동 선: 1.27mm 격자에서 같은 넷 핀을 직각 선으로 잇고 이름표 자리를 고름 (schstyle.py 가 부름, 파일은 만지지 않음)
# 사용: python schwire.py --selftest
#   다른 넷의 핀, 선 끝, 꺾임, 접점에는 닿지 않고 다른 선은 곧게 가로지르기만 함(접점이 없어 넷이 합쳐지지 않음).
#   길이 없거나 너무 많이 가로지르면 잇지 않고 돌려주므로 부르는 쪽이 이름표로 바꿈
import sys, heapq
from collections import defaultdict

G = 1.27         # [mm] 선 격자 (KiCad 연결 격자 50mil)
GAP = 0.3        # [mm] 이름표 끝에 두는 여유 (옆 글자와 붙어 한 낱말로 보이지 않게)
PAD = 0.2        # [mm] 글자와 몸체 상자 둘레 여유 (상자 변 위의 격자점도 막히게)
BEND = 3         # 꺾임 하나의 비용 (격자 칸 수로 환산, 임의 값)
CROSS = 12       # 다른 선 하나를 가로지르는 비용 (임의 값)
SIDE = 4         # 핀에서 바깥쪽이 아닌 방향으로 나가는 비용 (임의 값)
MAX_CROSS = 4    # 한 연결이 가로지를 수 있는 다른 선 수 (임의 값)
MARGIN = 24      # 길 찾기 범위: 두 끝을 감싼 상자 둘레 칸 수
DIRS = ((1, 0), (0, 1), (-1, 0), (0, -1))
LABEL_H = 2.0    # [mm] 선 위에 앉는 이름표 글자 높이(선과의 틈 포함)
FLAG_H = 0.75    # [mm] 화살표 꼴 이름표의 절반 높이


def cell(x, y):
    """격자 칸 (정수) 를 돌려주는 함수. 격자를 벗어난 점은 None"""
    c = (round(x / G), round(y / G))
    return c if abs(c[0] * G - x) < 0.02 and abs(c[1] * G - y) < 0.02 else None


class Board:
    """시트 한 장의 막힌 칸, 핀, 그은 선을 들고 있는 판"""

    def __init__(self):
        self.rects = []                 # 막힌 상자 [mm]
        self.block = defaultdict(int)   # 칸 → 덮은 상자 수
        self.pin = {}                   # 칸 → 넷 (연결 안 함 핀은 None)
        self.edges = defaultdict(set)   # 넷 → {(칸, 칸)} 단위 선
        self.use = defaultdict(dict)    # 칸 → {넷: 방향 집합(0 가로, 1 세로)}
        self.ties = set()               # 전원 심볼이 선 가운데에 붙는 칸 (KiCad 는 여기서 선이 끊겨 있어야 이어진 것으로 봄)

    def rect(self, r):
        self.rects.append(r)
        x0, y0, x1, y1 = r
        for i in range(int((x0 - PAD) // G) + 1, int(-(-(x1 + PAD) // G))):
            for j in range(int((y0 - PAD) // G) + 1, int(-(-(y1 + PAD) // G))):
                self.block[i, j] += 1

    def free(self, r):  # 상자 안에 막힌 칸, 핀, 선이 없는지
        x0, y0, x1, y1 = r
        if any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1 for b in self.rects):
            return False
        return not any(self.block.get((i, j)) or (i, j) in self.pin or self.use.get((i, j))
                       for i in range(int((x0 - PAD) // G) + 1, int(-(-(x1 + PAD) // G))) for j in range(int((y0 - PAD) // G) + 1, int(-(-(y1 + PAD) // G))))

    def add(self, net, path):  # path = 이웃한 칸 목록
        for a, b in zip(path, path[1:]):
            self.edges[net].add((min(a, b), max(a, b)))
            for c in (a, b):
                self.use[c].setdefault(net, set()).add(0 if a[1] == b[1] else 1)

    def drop(self, net, path):
        for a, b in zip(path, path[1:]):
            self.edges[net].discard((min(a, b), max(a, b)))
        for c in path:
            self.use[c].pop(net, None)
        for a, b in self.edges[net]:
            for c in (a, b):
                if c in path:
                    self.use[c].setdefault(net, set()).add(0 if a[1] == b[1] else 1)

    def degree(self, net, c):
        return sum((min(c, (c[0] + d[0], c[1] + d[1])), max(c, (c[0] + d[0], c[1] + d[1]))) in self.edges[net] for d in DIRS)

    # 길 찾기: src 칸들 {칸: 바깥쪽 방향 또는 None} 에서 dst 칸들까지 가장 싼 길. home = 꺾는 자리를 가깝게 둘 x 칸
    def path(self, net, src, dst, home=None, limit=MAX_CROSS):
        xs, ys = [c[0] for c in src] + [c[0] for c in dst], [c[1] for c in src] + [c[1] for c in dst]
        x0, x1, y0, y1 = min(xs) - MARGIN, max(xs) + MARGIN, min(ys) - MARGIN, max(ys) + MARGIN
        gx0, gx1, gy0, gy1 = min(c[0] for c in dst), max(c[0] for c in dst), min(c[1] for c in dst), max(c[1] for c in dst)
        h = lambda c: max(gx0 - c[0], c[0] - gx1, 0) + max(gy0 - c[1], c[1] - gy1, 0)
        heap, best, came, n = [], {}, {}, 0
        for c, out in src.items():
            heapq.heappush(heap, (h(c), n, 0.0, c, -1, 0))
            best[c, -1] = 0.0
            n += 1
        while heap:
            _, _, g, c, d, k = heapq.heappop(heap)
            if g > best.get((c, d), 1e9) + 1e-9:
                continue
            if c in dst and d >= 0:
                p, s = [c], (c, d)
                while s in came:
                    s = came[s]
                    p.append(s[0])
                return p[::-1], g, k
            over = d >= 0 and any(o != net for o in self.use.get(c, ()))  # 다른 선 위: 곧게만 지나감
            for e, (dx, dy) in enumerate(DIRS):
                if d >= 0 and (e == (d + 2) % 4 or over and e != d):
                    continue
                q = (c[0] + dx, c[1] + dy)
                if not (x0 <= q[0] <= x1 and y0 <= q[1] <= y1):
                    continue
                goal, k2, w = q in dst, k, 1.0
                if q in self.pin and self.pin[q] != net or self.block.get(q) and not goal:
                    continue
                u = self.use.get(q)
                if u:
                    if net in u and not goal:
                        continue
                    hit = False
                    for o, ds in u.items():
                        if o == net:
                            continue
                        if ds != {1 - e % 2} or self.degree(o, q) != 2 or goal:  # 곧게 뻗은 수직 선만 가로지름
                            hit = True
                            break
                        w += CROSS
                        k2 += 1
                    if hit or k2 > limit:
                        continue
                w += BEND * (d >= 0 and e != d) + SIDE * (d < 0 and src[c] is not None and DIRS[e] != src[c])
                if goal and dst[q] is not None and (-dx, -dy) != dst[q]:
                    w += SIDE
                if e % 2:
                    w += 0.002 * abs(q[0] - home) if home is not None else 0
                    w += 0.15 * sum(any(1 in s for o, s in self.use.get((q[0] + i, q[1]), {}).items() if o != net) for i in (-1, 1))
                else:
                    w += 0.15 * sum(any(0 in s for o, s in self.use.get((q[0], q[1] + i), {}).items() if o != net) for i in (-1, 1))
                g2 = g + w
                if g2 < best.get((q, e), 1e9) - 1e-9:
                    best[q, e] = g2
                    came[q, e] = (c, d)
                    n += 1
                    heapq.heappush(heap, (g2 + h(q), n, g2, q, e, k2))
        return None

    def comps(self, net, pins):
        """핀 칸을 선으로 이어진 묶음으로 나눈 [칸 집합] 을 돌려주는 함수 (선이 지나는 칸 포함)"""
        adj = defaultdict(set)
        for a, b in self.edges[net]:
            adj[a].add(b)
            adj[b].add(a)
        seen, out = set(), []
        for p in pins:
            if p in seen:
                continue
            c, todo = set(), [p]
            while todo:
                q = todo.pop()
                if q not in c:
                    c.add(q)
                    todo += adj[q]
            seen |= c
            out.append(c)
        return out

    def segments(self, net):
        """단위 선을 핀, 접점, 꺾임에서 끊은 곧은 선 [((x, y), (x, y))] [mm] 과 접점 [(x, y)] 을 돌려주는 함수"""
        ed, out = self.edges[net], []
        stop = lambda c: c in self.pin or c in self.ties or self.degree(net, c) > 2
        for h in (0, 1):
            es = {a for a, b in ed if (a[1] == b[1]) == (h == 0)}
            nxt = lambda c: (c[0] + 1, c[1]) if h == 0 else (c[0], c[1] + 1)
            prv = lambda c: (c[0] - 1, c[1]) if h == 0 else (c[0], c[1] - 1)
            for a in sorted(es):
                if prv(a) in es and not stop(a):
                    continue
                b = nxt(a)
                while b in es and not stop(b):
                    b = nxt(b)
                out.append(((mm(a[0]), mm(a[1])), (mm(b[0]), mm(b[1]))))
        nodes = {c for e in ed for c in e}
        return out, [(mm(c[0]), mm(c[1])) for c in sorted(nodes) if self.degree(net, c) + (c in self.pin) + (c in self.ties) > 2]


def mm(i):
    return round(i * G, 2)


def connect(bd, nets, near, far, group, closed=None):
    """넷마다 가까운 핀끼리 선을 긋고 못 이은 짝 [(넷, 핀, 핀)] 을 돌려주는 함수.
    nets = {넷: [(핀 이름, 칸, 바깥쪽 방향, 부품 핀 수)]}, near = 반드시 이어 볼 거리(칸), far = 같은 묶음 group(핀 이름) 안에서 이어 볼 거리(칸).
    closed(넷) = 넷 하나를 다 이을 때마다 부름(이름표를 먼저 앉혀 뒤에 긋는 선이 그 자리를 비켜 가게)"""
    jobs = []
    for net, ps in nets.items():
        parent = {p[0]: p[0] for p in ps}

        def find(a):
            while parent[a] != a:
                a = parent[a]
            return a
        pairs = []
        gap = lambda a, b: abs(a[1][0] - b[1][0]) + abs(a[1][1] - b[1][1])
        twin = lambda a, b: b[3] > 2 and any(c[0].split(":")[0] == b[0].split(":")[0] and c[2] != b[2] and gap(a, c) < gap(a, b) for c in ps)  # b 와 같은 IC 의 다른 변에 더 가까운 같은 넷 핀이 있음
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                d = gap(a, b)
                same = group(a[0]) == group(b[0])
                part = a[0].split(":")[0] == b[0].split(":")[0]
                if part and a[3] > 2 and a[2] != b[2] or not part and (twin(a, b) or twin(b, a)):  # 한 IC 의 다른 변 핀끼리는 몸체를 돌아가는 선 대신 이름표
                    continue
                if d <= (far if same else near) and (same or min(a[3], b[3]) <= 2):  # 다른 블록의 IC 끼리는 이름표
                    pairs.append((d + 1000 * (not same), a[0], b[0], a, b))
        for d, _, _, a, b in sorted(pairs, key=lambda t: t[:3]):
            if find(a[0]) != find(b[0]):
                parent[find(a[0])] = find(b[0])
                jobs.append((net, a, b))

    def key(j):  # 아주 짧은 것 → 곧은 것 → 짧은 것 → IC 핀에서 꺾이는 것(바깥쪽 핀부터라 선이 순서대로 펴짐)
        _, a, b = j
        dx, dy = abs(a[1][0] - b[1][0]), abs(a[1][1] - b[1][1])
        big, small = (a, b) if a[3] >= b[3] else (b, a)
        if dx + dy <= 12:
            return (0, dx + dy, a[0])
        if not dx or not dy or big[3] < 3:
            return (0.5 if not dx or not dy else 1, dx + dy, a[0])
        up = small[1][1] < big[1][1]
        return (2, big[1][1] if up else -big[1][1], a[0])
    jobs.sort(key=key)
    pcell = {n: {p[1]: p[2] for p in ps} for n, ps in nets.items()}
    done, failed = [], []

    def route(j):
        net, a, b = j
        cs = bd.comps(net, [a[1], b[1]])
        if len(cs) < 2:
            return [], 0
        ca, cb = cs
        use = lambda c: {q: pcell[net].get(q) if not bd.degree(net, q) else None for q in c if bd.degree(net, q) + (q in bd.pin) < 3 or q in (a[1], b[1])}
        big = a if a[3] >= b[3] else b
        length = abs(a[1][0] - b[1][0]) + abs(a[1][1] - b[1][1])
        r = bd.path(net, use(ca), use(cb), big[1][0], MAX_CROSS if length <= near else 2)
        if r:  # 돌아가거나 많이 꺾이는 길이면 이름표가 나음. IC 핀끼리, 먼 짝일수록 엄하게
            turns = sum((p[0] == q[0]) != (q[0] == s[0]) for p, q, s in zip(r[0], r[0][1:], r[0][2:]))
            chips = min(a[3], b[3]) > 2
            if len(r[0]) - 1 > (1.2 * length + 6 if chips else 1.5 * length + 14) or turns > (2 if chips else 4 if length > near else 6) or chips and r[2] > 1:
                r = None
        if r:
            bd.add(net, r[0])
            return r[0], r[2]
        return None, 0
    left = defaultdict(int)
    for j in jobs:
        left[j[0]] += 1
    rough, shut = set(), set()  # 엇갈렸거나 못 이은 선이 있어 다시 그을 수 있는 넷, 이름표를 앉힌 넷
    for j in jobs:
        p, k = route(j)
        (failed if p is None else done).append([j, p, k])
        left[j[0]] -= 1
        if p is None or k:
            rough.add(j[0])
        if closed and not left[j[0]] and j[0] not in rough:
            closed(j[0])
            shut.add(j[0])
    for _ in range(2):  # 가로지른 선을 걷고 다시 그어 봄 (나중에 그은 선 때문에 생긴 엇갈림이 줄어듦)
        for t in done:
            if t[2] and t[1] and t[0][0] not in shut:
                bd.drop(t[0][0], t[1])
                p, k = route(t[0])
                if p is None or k > t[2] or any(c not in bd.pin and bd.degree(t[0][0], c) == 1 for c in t[1]):  # 걷은 선에 다른 가지가 붙어 있었으면 그 끝이 떠 버림
                    if p:
                        bd.drop(t[0][0], p)
                    bd.add(t[0][0], t[1])
                else:
                    t[1], t[2] = p, k
        still = []
        for t in failed:
            p, k = route(t[0])
            if p is None:
                still.append(t)
            else:
                done.append([t[0], p, k])
        failed = still
    return [(j[0], j[1][0], j[2][0]) for j, _, _ in failed], sum(t[2] for t in done)


def tag_box(x, y, s, w, flag):
    """기준점 (x, y) 에서 s(1 오른쪽, -1 왼쪽)로 앉는 가로 이름표 상자를 돌려주는 함수. 기준점 쪽은 자기 선 끝이 걸리지 않게 조금 줄임"""
    a, b = x + s * (PAD + 0.05), x + s * (w + GAP)
    return (min(a, b), y - (FLAG_H if flag else LABEL_H), max(a, b), y + (FLAG_H if flag else -PAD - 0.05))


def escape(bd, net, start, w, flag, reach=26):
    """start 칸들(선 묶음이나 핀)에서 빈 칸으로 선을 빼내 가로 이름표를 앉힐 가장 가까운 자리 (기준점, 방향, 선 칸 목록) 를 돌려주는 함수, 없으면 None"""
    heap, best, came, n = [], {}, {}, 0
    for c in sorted(start):
        if len(bd.use.get(c, ())) <= 1 and bd.degree(net, c) + (c in bd.pin) < 3:
            heap.append((0, n, c, -1))
            best[c, -1] = 0
            n += 1
    while heap:
        g, _, c, d = heapq.heappop(heap)
        if g > best[c, d] or g > reach:
            continue
        x, y = c[0] * G, c[1] * G
        if d in (0, 2) and bd.free(tag_box(x, y, 1 - d, w, flag)):
            p, s = [c], (c, d)
            while s in came:
                s = came[s]
                p.append(s[0])
            return (mm(c[0]), mm(c[1])), 0 if d == 0 else 180, p[::-1]
        for e, (dx, dy) in enumerate(DIRS):
            q = (c[0] + dx, c[1] + dy)
            if d >= 0 and e == (d + 2) % 4 or bd.block.get(q) or q in bd.pin or bd.use.get(q):
                continue
            g2 = g + 1 + BEND * (d >= 0 and e != d)
            if g2 < best.get((q, e), 1e9):
                best[q, e] = g2
                came[q, e] = (c, d)
                n += 1
                heapq.heappush(heap, (g2, n, q, e))
    return None


def label_spot(bd, net, comp, w, flag, end):
    """선 묶음 comp 에 이름표를 앉힐 자리 (글자 기준점 [mm], 글자 방향 0/180, 덧붙일 선 칸 목록) 를 돌려주는 함수, 없으면 None.
    w = 글자 폭 [mm], flag = 화살표 꼴(계층 이름표, 선 끝에만 앉음), end = 다른 곳으로 이어지는 넷이라 선 끝이 나음"""
    best = None
    xs = [c[0] for c in comp]
    for c in sorted(comp):
        x, y = c[0] * G, c[1] * G
        if len(bd.use.get(c, ())) > 1:  # 다른 넷 선과 엇갈리는 점에 이름표를 두면 두 넷이 합쳐짐
            continue
        if not flag:  # 가로 선 위에 앉힘
            for s in (1, -1):
                n = 0  # 글자 밑에 깔린 선 길이(칸)
                while (min((c[0] + s * n, c[1]), (c[0] + s * (n + 1), c[1])), max((c[0] + s * n, c[1]), (c[0] + s * (n + 1), c[1]))) in bd.edges[net]:
                    n += 1
                if bd.free(tag_box(x, y, s, w, False)):
                    sc = (max(0, w - n * G) * 2 + (3 if end else 0), s < 0, abs(c[0] - min(xs)))
                    if best is None or sc < best[0]:
                        best = (sc, ((round(x, 2), round(y, 2)), 0 if s > 0 else 180, []))
        if bd.degree(net, c) + (c in bd.pin) < 3:  # 선에서 가로로 조금 빼내 앉힘
            for s in (1, -1):
                for L in (1, 2, 3, 4, 6, 8):
                    path = [(c[0] + s * i, c[1]) for i in range(L + 1)]
                    if any(bd.block.get(q) or q in bd.pin or bd.use.get(q) for q in path[1:]):
                        break
                    if not bd.free(tag_box(path[-1][0] * G, y, s, w, flag)):
                        continue
                    sc = (L + (0 if c[0] == (max(xs) if s > 0 else min(xs)) else 4) + (0 if flag or end else 6), s < 0, 0)
                    if best is None or sc < best[0]:
                        best = (sc, ((mm(path[-1][0]), round(y, 2)), 0 if s > 0 else 180, path))
                    break
    return best[1] if best else escape(bd, net, comp, w, flag)


def pin_label(bd, net, c, out, w, flag):
    """선이 없는 핀의 이름표 자리 (기준점, 방향 0/90/180/270, 선 칸 목록) 를 돌려주는 함수. 위아래로 난 핀은 꺾어서 가로로 앉히고, 자리가 없으면 세로"""
    ok = lambda p: not any(bd.block.get(q) or q in bd.pin or bd.use.get(q) for q in p[1:])

    def flat(path, s):
        return ok(path) and bd.free(tag_box(path[-1][0] * G, path[-1][1] * G, s, w, flag))
    if out[0]:
        for L in (2, 1, 3, 4, 6, 8, 10, 12, 14, 16):
            path = [(c[0] + out[0] * i, c[1]) for i in range(L + 1)]
            if flat(path, out[0]):
                return (mm(path[-1][0]), mm(path[-1][1])), 0 if out[0] > 0 else 180, path
        far = escape(bd, net, [c], w, flag)
        if far:
            return far
        path = [(c[0] + out[0] * i, c[1]) for i in range(3)]
        path = path if ok(path) else [c]
        return (mm(path[-1][0]), mm(path[-1][1])), 0 if out[0] > 0 else 180, path
    best = None
    for k in range(1, 17):
        for s in (1, -1):
            for j in (1, 2, 4, 6, 8, 12):
                path = [(c[0], c[1] + out[1] * i) for i in range(k + 1)] + [(c[0] + s * i, c[1] + out[1] * k) for i in range(1, j + 1)]
                if (best is None or k + j < best[0]) and flat(path, s):
                    best = (k + j, ((mm(path[-1][0]), mm(path[-1][1])), 0 if s > 0 else 180, path))
    if best:
        return best[1]
    path = [(c[0], c[1] + out[1] * i) for i in range(3)]
    path = path if ok(path) else [c]
    return (mm(path[-1][0]), mm(path[-1][1])), 90 if out[1] < 0 else 270, path


def selftest():
    assert cell(2.54, 3.81) == (2, 3) and cell(1.0, 0) is None
    P = lambda name, x, y, o, n=2: (name, (x, y), o, n)

    def setup(nets, rects=()):
        b = Board()
        for n, ps in nets.items():
            for p in ps:
                b.pin[p[1]] = n
        for r in rects:
            b.rect(r)
        return b
    # 1) 마주 본 두 핀은 곧은 선 하나, 접지 가지는 바로 위에서 T 로 만나 접점 하나
    nets = {"A": [P("R1:2", 0, 0, (1, 0)), P("R2:1", 20, 0, (-1, 0)), P("C1:1", 10, 2, (0, -1))]}
    b = setup(nets)
    fail, k = connect(b, nets, 40, 100, lambda p: 0)
    seg, jn = b.segments("A")
    assert not fail and not k and jn == [(12.7, 0.0)] and len(seg) == 3 and ((12.7, 0.0), (12.7, 2.54)) in seg, (seg, jn)
    # 2) 막힌 상자는 돌아가고, 다른 넷 선은 곧게만 가로지름(합쳐지지 않음)
    nets = {"A": [P("R1:2", 0, 0, (1, 0)), P("R2:1", 20, 0, (-1, 0))], "B": [P("R3:2", 10, -8, (0, 1)), P("R4:1", 10, 8, (0, -1))]}
    b = setup(nets)
    fail, k = connect(b, nets, 40, 100, lambda p: 0)
    assert not fail and k == 1 and b.segments("A")[1] == [] and not (b.edges["A"] & b.edges["B"])
    b = setup({"A": nets["A"]}, [(8 * G, -2 * G, 12 * G, 2 * G)])
    fail, _ = connect(b, {"A": nets["A"]}, 40, 100, lambda p: 0)
    assert not fail and not any(b.block.get(c) for e in b.edges["A"] for c in e) and len(b.segments("A")[0]) == 5
    # 3) 사방이 막힌 핀은 못 이은 짝으로 돌려줌
    b = setup({"A": nets["A"]}, [(10 * G, -90 * G, 11 * G, 90 * G)])
    assert connect(b, {"A": nets["A"]}, 40, 100, lambda p: 0)[0] == [("A", "R1:2", "R2:1")]
    # 4) IC 핀 셋이 위로 펴질 때 엇갈리지 않음
    nets = {"N%d" % i: [P("U1:%d" % i, 0, 2 * i, (1, 0), 9), P("C%d:1" % i, 30, 8 * i - 40, (-1, 0))] for i in range(3)}
    b = setup(nets)
    fail, k = connect(b, nets, 80, 100, lambda p: 0)
    assert not fail and k == 0
    # 5) 이름표: 가로 선 위, 선이 없는 위쪽 핀은 꺾어서 가로로
    nets = {"A": [P("R1:2", 0, 0, (1, 0)), P("R2:1", 20, 0, (-1, 0))]}
    b = setup(nets)
    connect(b, nets, 40, 100, lambda p: 0)
    at, ang, more = label_spot(b, "A", b.comps("A", [(0, 0)])[0], 8.0, False, False)
    assert at[1] == 0.0 and ang == 0 and not more
    b.pin[40, 0] = "Q"
    at, ang, path = pin_label(b, "Q", (40, 0), (0, -1), 6.0, False)
    assert ang in (0, 180) and len(path) == 3 and path[1] == (40, -1)
    print("schwire selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    else:
        print(open(__file__, encoding="utf-8").read().split("\nimport")[0])
        sys.exit(2)
