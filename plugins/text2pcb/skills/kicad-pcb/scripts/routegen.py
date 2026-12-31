# 배치가 끝난 닫힌 보드에서 안 이어진 연결마다 45° 경로 후보를 만들어 plan.json(route.py 형식) 초안으로 저장
# 사용: "$KPY" routegen.py <board.kicad_pcb> [--out plan.json] [--nets 정규식] [--skip 정규식] [--layer F.Cu] [--width 0.2]
#                            [--widths widths.json] [--box x0,y0,x1,y1] [--no-vias] [--no-fanout] [--no-maze] [--no-stitch]
#       python routegen.py --selftest                                       (후보 생성·충돌 판정·비아·폭·차동쌍 판별·팬아웃 자체 점검, pcbnew 불필요)
#   --out     저장할 plan 경로 (기본: 보드 폴더의 plan.json)
#   --nets    이 정규식(전체 일치)에 맞는 넷만. 주면 기본 제외(존 넷·차동쌍)를 적용하지 않음 (안쪽 면 위 패드끼리는 이때도 팬아웃 비아로만 이음)
#             Git Bash 가 / 로 시작하는 값을 Windows 경로로 바꾼 것(E:/Git/D10)은 되돌리고 알림. 맞는 넷이 없으면 알림
#   --skip    이 정규식(전체 일치)에 맞는 넷은 제외
#   --box     양 끝이 모두 이 상자 [mm] 안에 있는 연결과 팬아웃만 (한 구역을 다시 그릴 때, 보드 전체보다 빠름)
#   --layer   이 층에만 그림(비아 안 씀, 면 층이어도 허용). 없으면 두 끝에 공통인 구리 층을 F.Cu → B.Cu → 나머지 순으로 시도
#   --width   모든 경로 폭 [mm]
#   --widths  넷별 폭 JSON. {"VBAT":0.5,"/SDA|/SCL":0.2} 또는 그 표를 "widths" 키로 가진 plan.json (route.py 와 같은 이름·정규식 규칙)
#             폭 우선순위: --width → --widths → 그 넷의 넷클래스 폭 (route.py 의 항목 width → widths → 넷클래스와 같은 순서)
#   --no-vias 비아를 쓰지 않음 (같은 층 경로만, 팬아웃도 안 함)
#   --no-fanout 존 넷 팬아웃을 만들지 않음
#   --no-maze 격자 탐색(아래 후보 목록 맨 끝 단계)을 쓰지 않음
#   --no-stitch 신호 비아 옆 GND 이음 비아를 두지 않음
# 기본 제외: 구리 존이 있는 넷(존으로 이어짐), 차동쌍(gate.py 4 의 이름 규칙으로 짝지어진 넷. 길이 맞춰 따로 그림)
# 팬아웃(기본 켬): 존 넷의 SMD 패드 중 패드 층에 같은 넷 존이 없는 것(4층 안쪽 면, 2층 반대면 존)은 존에 안 닿으므로
#   (안쪽 면이 있는 넷은 패드 층에 붓기가 있어도 대상: 붓기는 배선이 지나가면 조각나 핀이 고립됨)
#   패드 중심에서 45° 배수 방향 짧은 선(패드 가장자리 밖 0.6~2mm) 끝에 비아 하나를 둠. 몸체 바깥쪽 방향 먼저, 막히면 옆, 안쪽
#   (비아보다 좁은 패드는 안쪽 먼저). 같은 부품에 같은 넷 노출 패드/탭이 있는 핀은 비아 대신 그 패드로 잇는 연결을 만듦
#   이미 이어진 패드 덩어리(같은 부품 GND 핀끼리 등)는 비아 하나. 비아·관통 패드가 붙었거나 존 층 패드가 있는 덩어리는 건너뜀
#   큰 패드(노출 패드·탭, 짧은 변 ≥ 비아 지름 3배)는 패드 안 비아를 먼저 시도, 작은 패드에는 패드 안 비아를 두지 않음. 폭은 경로와 같은 규칙, 간격 검사도 경로와 같음
#   팬아웃을 먼저 만들고 연결 경로는 그것을 비켜 감. 비아 자리가 없는 패드는 면에 이미 닿은 가까운 같은 넷 비아나 패드(옆 커패시터 등)에
#   트랙으로 잇고(FAN_SHARE 안), 그것도 안 되면 목록으로 출력 (손으로 이음)
# 면 층: 구리 존(어느 넷이든, 같은 넷 존 포함)이 있는 안쪽 층(In*.Cu)은 경로 층·비아 가운데 구간 층에서 뺌
#   안쪽 존은 GND·전원 면이라 트랙이 지나가면 면이 갈라짐. 바깥 층(F.Cu·B.Cu) 존은 트랙을 비켜 채우는 붓기라 그대로 씀
#   --layer 로 직접 준 층은 면 층이어도 허용
# 연결: 넷마다 이미 이어진 덩어리(패드와 거기 붙은 트랙·비아)를 묶고, 덩어리 사이를 최소 신장 트리로 잇는다. 짧은 연결부터 그림
#   끝점 = 패드 중심, 기존 비아 중심, 기존 트랙 위 가장 가까운 점(직선 트랙은 중간도 됨. KiCad 는 트랙 끝이 다른 트랙 위에 닿으면 연결로 봄)
# 후보(앞에서부터 시도): 직선 → 한 번 꺾임(대각선 먼저, 직선 먼저) → 두 번 꺾임(직선-대각선-직선 등) → 직선 우회(옆으로 비켜 감)
#   → 그래도 막히면 양 끝에 탈출 직선(8방향 1·2mm)을 붙인 조합을 길이 짧은 순으로
#   → 같은 층 후보가 모두 막히면 비아 1개(시작 층 → 끝 층, 관통 패드는 층만 바꿈)를 양 끝 둘레·중간에 두고 시도
#   → 그래도 막히면 비아 2개(양 끝 둘레에 하나씩, 가운데 구간은 다른 층)를 짧은 조합부터 시도
#   → 위가 모두 실패한 연결은 격자 탐색: 0.1mm 전역 격자 위 가중 A*(8방향, 꺾임 45° 이하, 층 바꿈은 비아 비용. 최단 경로는 아님)
#     양 끝은 끝점에서 곧게 나온 뒤 짧게 꺾어 격자에 잇고, 정확한 충돌 검사를 다시 통과한 경로만 채택. 못 찾으면 실패로 남김 (--no-maze 로 끔)
#     끝점에서 0.1mm 도 곧게 못 나오는 패드(좁은 패드 열 사이가 간격에 막힘)는 격자 탐색도 못 함
# 겹침 조정: 한 번 그려서 남는 연결이나 팬아웃이 있으면, 겹침을 허용하고 모두 그린 뒤 겹친 칸의 비용을 회차마다 올려 서로 비키게 함
#   (먼저 그린 이웃 핀이 통로를 차지해 가운데 핀이 갇히는 것을 풂). 존 넷 팬아웃 비아 자리도 함께 정함 (최대 약 240초: NEGO_SECONDS)
#   그래도 남으면 아래 방법으로도 그려 보고 덜 남는 쪽을 씀
# 뜯어 다시 그리기: 못 만든 연결이 팬아웃만 있는 판에서는 그려지면, 그 경로와 부딪히는 먼저 그린 연결(2개 → 4개 → 6개 이하 순)을 지우고
#   못 만든 연결을 먼저 그린 뒤 지운 연결을 다시 그림. 모두 다시 그려질 때만 채택하고, 아니면 되돌림 (최대 약 90초 더 걸림: RIPUP_SECONDS)
#   끝까지 남은 연결은 양쪽에 이미 이어진 같은 넷의 다른 패드나 비아끼리로도 시도함
#   혼자 그린 경로는 보통 후보를 먼저 쓰고, 안 되면 다른 넷 경로가 지나는 칸에 비용을 더한 격자 탐색 경로로 다시 시도
#   비아는 관통 비아만 씀. 블라인드·베리드 비아는 제조 비용이 커서 지원하지 않음 (관통 비아는 안쪽 면 존이 비켜 채워짐)
#   모든 세그먼트는 45° 배수, 꺾임은 45° 이하(route.py 검사와 같은 규칙)
# 2층 보드에서 B.Cu 에 존이 있으면 B.Cu 를 기준면으로 보고 격자 탐색에서 B.Cu 길이에 비용을 더함 (MAZE_REF)
# 클록/크리스털 넷(CLOCK_NETS)은 비아 없는 경로를 먼저 찾고, 없을 때만 비아를 씀
# 이음 비아(기본 켬): GND 존이 2개 층 이상이면 신호 비아마다 STITCH_R 안에 GND 비아가 없을 때 하나를 둠 (plan 의 vias 에 GND 비아로 들어감)
#   존을 채워 2개 층 이상의 GND 면에 닿는 자리만 남김. 자리가 없으면 그 비아는 건너뜀
# 계단 정리: 다 그린 뒤 경로마다 나머지 plan 항목을 장애물로 두고, 앞에서부터 가장 멀리 닿는 점까지 직선 또는 한 번 꺾인 45° 경로로 바꿈
#   (격자 탐색의 0.1mm 계단 모양을 줄임. 어느 연결을 그릴지와 양 끝점은 그대로)
# 비아 크기: 보드 설정의 사용자 비아 크기 첫 항목, 없으면 넷클래스 비아 (보드 최소 비아 크기·드릴보다 작으면 최소값)
# 충돌: 다른 넷의 패드·트랙·비아와 이번에 만든 경로(같은 층끼리, 관통 패드·비아는 모든 층), 트랙 금지 룰 영역, 보드 외곽 간격
#   비아는 모든 층에서 같은 검사 + 비아 금지 룰 영역 + 구멍끼리 간격(보드 hole-to-hole 최소값)
#   간격 = 보드 최소 간격과 넷클래스 간격 중 큰 값 (route.py 와 같음). 통과하는 첫 후보를 채택
# 보드 파일은 고치지 않는다(삽입은 route.py). 못 만든 연결은 손으로 그림. 그 줄 끝 "막는 넷:" 은 다른 경로를 비용으로 피한 격자 탐색 경로가 지나는 다른 넷
# 종료 코드: 0 모두 생성 / 1 일부 연결·팬아웃 못 만듦 / 2 실행 못 함
import sys, os, json, math, re, heapq, time, hashlib
import kpaths, boardcheck
from gate import diff_pair_nets
from route import pt_seg, seg_seg, plan_gaps, angle_check, pick_width, die, show, edge_ok, inside, board_outline, hole_of, rule_areas, screw_gap, is_screw, in_box

SPLITS = (0.5, 0.25, 0.75)   # 두 번 꺾임 경로에서 첫 직선이 차지하는 비율 후보
DETOURS = (0.5, 1.0, 2.0)    # 직선 우회 때 옆으로 비키는 거리 [mm] (임의 값, 보드 밀도 보고 조정 필요)
ESCAPES = (1.0, 2.0)         # 끝점 탈출 직선 길이 [mm] (임의 값, 패드 크기 보고 조정 필요)
DIRS8 = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
EPS = 1e-6                   # 길이 0 판정 [mm]
VIA_RINGS = (1.0, 1.5, 2.0, 3.0, 4.0)  # 끝점 둘레 비아 후보 거리 [mm] (4층 면 층 제외 시험 보드에서 3·4mm 가 필요했음, 2026-12-07)
VIA_PAIRS = 100              # 비아 2개 조합을 시도하는 최대 수 (실행 시간 상한, 같은 시험에서 60 은 부족)
FAN_LENS = (0.6, 1.0, 1.5, 2.0)  # 팬아웃 비아 중심의 패드 가장자리 밖 거리 [mm] (임의 값, 시험 보드 보고 조정 필요)
FAN_SIDE = 0.4               # 좁은 패드의 팬아웃 비아를 옆으로 비키는 거리 [mm] (0.5mm 간격 핀, 0.6 비아, 폭 0.3, 간격 0.15 에서 0.3 은 꺾기 전 선이 옆 비아에 걸림)
MAZE_PITCH = 0.1             # 격자 탐색 격자 간격 [mm] (전역 격자, 원점 (0, 0). 임의 값, 시험 보드 보고 조정 필요)
MAZE_MARGIN = 6.0            # 격자 탐색 창 = 두 끝 외접 사각형 + 이 여유 [mm] (3.0 은 2층 시험 보드에서 우회로가 창 밖이라 못 찾는 연결이 있었음, 2026-12-10)
MAZE_VIA_COST = 3.0          # 격자 탐색에서 층을 바꾸는 비용 [mm 길이 환산] (임의 값, 시험 보드 보고 조정 필요)
MAZE_TURN = 0.05             # 격자 탐색에서 45° 꺾을 때 더하는 비용 [mm 길이 환산]
MAZE_EXPAND = 100000         # 격자 탐색 상태 꺼내기 상한 (연결 하나에 몇 초, 임의 값. 실패 연결이 상한까지 돌면 가장 오래 걸림)
MAZE_HW = 4.0                # 격자 탐색 휴리스틱 가중치 (1 = 최단 보장, 크면 빨리 찾고 조금 돌아감. 1.0 은 2층 시험 보드 10개 중 2개, 4.0 은 6개를 찾았고 실행 시간도 짧았음, 2026-12-10)
MAZE_REACH = 1.5             # 격자 탐색에서 끝점과 격자 사이를 잇는 최대 거리 [mm] (임의 값)
MAZE_JOG = 0.6               # 끝점에서 곧게 나온 점과 격자 칸 사이를 짧게 꺾어 잇는 최대 거리 [mm] (임의 값)
MAZE_VIA_STEP = 2            # 격자 탐색 비아 후보 위치 간격 (격자 칸 수. 2 = 0.2mm 간격)
MAZE_SLACK = 0.02            # 격자 점유 판정에 더하는 여유 [mm] (격자 점 사이 세그먼트가 간격을 살짝 파고드는 것 방지)
FAN_IN_PAD = 3.0             # 패드 짧은 변이 비아 지름의 이 배수 이상인 큰 패드(노출 패드, 탭)에만 패드 안 비아를 둠. 2.0 은 크리스털 패드 1.2mm 에도 0.5 비아가 들어감 (2026-12-10)
RIPUP_CAPS = (2, 4, 6, 10)  # 뜯어 다시 그리기 회차별 최대 연결 수 (() 이면 안 함). 예시 보드 4종 못 만든 연결 합계 끔 22개 → 켬 9개 (2026-12-17 측정), 10 회차 더해 시험 보드 4개 8개 → 7개, 16 은 더 줄지 않음 (2026-12-18 측정)
RIPUP_SECONDS = 90           # 뜯어 다시 그리기에 쓰는 시간 상한 [s] (4층 RP2040 보드에서 40 은 남는 연결 5개, 90 은 4개, 전체 실행 약 130s, 2026-12-17 측정)
MAZE_REF = 2.0               # 2층 보드 기준면(B.Cu) 칸에 길이 대비 더하는 비용 배수 (2 = B.Cu 길이를 3배로 침, 임의 값)
STITCH_R = 0.95              # 이음 비아를 둘 신호 비아 중심 거리 상한 [mm] (kicad-happy RP-001 이 1.0mm 안 GND 비아를 봄)
CLOCK_NETS = re.compile(r"XTAL|XIN|XOUT|OSC|CLK|SCK", re.I)  # 비아 없는 경로를 먼저 찾는 넷 이름
SMOOTH_REACH = 60            # 계단 정리에서 한 번에 건너뛰어 보는 최대 점 수 (실행 시간 상한)
MAZE_SOFT = 1.0              # 뜯을 연결을 고를 때 다른 넷 경로가 지나는 칸에 더하는 비용 [mm 길이 환산] (칸 0.1mm 의 10배, 트랙 하나 가로지르기 ≈ 6mm 우회, 임의 값)
FAN_SHARE = 3.0              # 비아 자리가 없는 팬아웃 패드를 이을 같은 넷 비아나 패드까지의 최대 거리 [mm] (임의 값)
FAN_SHARE_N = 4              # 그중 가까운 것부터 시도할 수 (임의 값)
ALT_ENDS = 8                 # 못 만든 연결을 같은 넷의 다른 패드나 비아 쌍으로 시도할 최대 수 (임의 값)
NEGO_ITERS = 60              # 겹침 조정 최대 회차 (임의 값)
NEGO_SECONDS = 240           # 겹침 조정 시간 상한 [s] (임의 값)
NEGO_PRES = (0.1, 1.4, 3.0)  # 겹친 칸 비용 [mm 길이 환산]: 첫 회차 값, 회차마다 곱하는 배수, 상한 (임의 값)
NEGO_KICK = 4                # 겹친 쌍이 이 회차 동안 안 줄 때마다 모든 연결을 다시 그림 (임의 값)
NEGO_STALL = 20              # 겹친 쌍이 이 회차 동안 안 줄면 멈춤 (임의 값)
NEGO_HIST = 1.0              # 회차마다 아직 겹치는 칸에 쌓는 비용 [mm 길이 환산] (임의 값)
NEGO_VIA = 5.0               # 비아 자리가 겹칠 때 칸 비용 배수 (트랙 하나 가로지르기 ≈ 7칸, 임의 값)
NEGO_HW = 2.0                # 겹침 조정 때 격자 탐색 휴리스틱 가중치 (임의 값)
NEGO_SLACK = 0.3             # 겹침 조정 때 같은 칸에 이만큼 더 비싸게 온 상태를 버림 [mm 길이 환산] (임의 값)
PH_CELL = 1.0                # plan_hit 칸 색인 한 칸 크기 [mm]
PH_MIN = 64                  # plan_hit 이 칸 색인을 쓰는 최소 항목 수 (작은 목록은 그냥 훑는 게 빠름, 임의 값)
EP_AREA, EP_PITCH = 4.0, 1.2  # 열 비아를 채우는 바닥 패드 최소 면적 [mm2], 비아 간격 [mm] (임의 값, TI 권장 1.0~1.2)
EP_MIN = 1.0                 # 노출 패드/탭으로 보는 패드 짧은 변 최소 [mm] (QFN 핀 0.2~0.3, RP2040 노출 패드 3.2)
_PH = {}                     # id(목록) → [목록, 색인한 항목 수, {(칸 x, 칸 y): [항목]}]


# 1. 후보 경로 생성 (순수 파이썬, 단위 mm)
def clean(pts):
    # 1-1. 길이 0 세그먼트와 일직선 위 중간점을 지우고 좌표를 0.1um 로 반올림하는 함수
    out = []
    for p in pts:
        p = (round(p[0], 4), round(p[1], 4))
        if out and math.dist(out[-1], p) < EPS:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if abs((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) < EPS and (bx - ax) * (p[0] - bx) + (by - ay) * (p[1] - by) > 0:
                out[-1] = p
                continue
        out.append(p)
    return out


def walk(a, moves):
    # 1-2. 시작점 a 에서 (방향 단위벡터, 축 방향 길이) 이동을 차례로 밟아 꼭짓점 목록을 만드는 함수
    pts = [a]
    for (ux, uy), n in moves:
        x, y = pts[-1]
        pts.append((x + ux * n, y + uy * n))
    return pts


def candidates(a, b, most=None):
    # 1-3. a → b 45° 경로 후보를 단순한 것부터 (most 개까지) 돌려주는 함수 (끝점은 정확히 b)
    dx, dy = b[0] - a[0], b[1] - a[1]
    ex, ey = abs(dx), abs(dy)
    sx, sy = math.copysign(1, dx), math.copysign(1, dy)
    H, V, D = (sx, 0), (0, sy), (sx, sy)
    m, r = min(ex, ey), abs(ex - ey)
    L, S = (H, V) if ex >= ey else (V, H)   # L: 남는 길이를 가는 축, S: 짧은 축
    out = []
    if m < EPS or r < EPS:
        out.append([a, b])
        if m < EPS:                        # 수평·수직 직선은 양옆으로 비켜 가는 우회
            u = H if ex >= ey else V
            for side in (1, -1):
                n = (-u[1] * side, u[0] * side)          # u 의 수직 방향
                for o in DETOURS:
                    if 2 * o < r:
                        d1, d2 = (u[0] + n[0], u[1] + n[1]), (u[0] - n[0], u[1] - n[1])
                        out.append(walk(a, [(d1, o), (u, r - 2 * o), (d2, o)]))
        else:                               # 순수 대각선은 직선-대각선-직선으로 비켜 가는 우회
            for o in DETOURS:
                if o < m:
                    out.append(walk(a, [(H, o), (D, m - o), (V, o)]))
                    out.append(walk(a, [(V, o), (D, m - o), (H, o)]))
    else:
        out.append(walk(a, [(D, m), (L, r)]))
        out.append(walk(a, [(L, r), (D, m)]))
        for f in SPLITS:
            out.append(walk(a, [(L, r * f), (D, m), (L, r * (1 - f))]))
        for f in SPLITS:
            out.append(walk(a, [(S, m * f), (D, m * (1 - f)), (L, r + m * f)]))
            out.append(walk(a, [(L, r + m * f), (D, m * (1 - f)), (S, m * f)]))
        out.append(walk(a, [(D, m / 2), (L, r), (D, m / 2)]))
    res, seen = [], set()
    for c in out:
        c = clean(c)
        c[-1] = (round(b[0], 4), round(b[1], 4))
        k = tuple(c)
        if k not in seen:
            seen.add(k)
            res.append(c)
            if len(res) == most:
                break
    return res


_ESC = {}  # (a, b) → escaped 결과 (뜯어 다시 그리기 회차마다 같은 끝점 쌍을 다시 계산하지 않게)


def escaped(a, b):
    # 1-4. 끝점에 짧은 탈출 직선(8방향)을 붙인 뒤 candidates 로 이은 경로를 길이 짧은 순으로 돌려주는 함수
    #      패드 열 사이에 있는 패드에서 바깥으로 먼저 빠져나오는 경로. 꺾임 규칙에 안 맞는 조합은 버림
    #      결과는 기억해 두고 매번 새 목록으로 복사해 돌려줌 (호출한 쪽이 고쳐도 기억한 값은 그대로)
    k = (tuple(a), tuple(b))
    if k not in _ESC:
        _ESC[k] = [tuple(c) for c in _escaped(a, b)]
    return [list(c) for c in _ESC[k]]


def _escaped(a, b):
    def ends(p):
        out = [p]
        for ux, uy in DIRS8:
            k = 1 / math.hypot(ux, uy)
            out += [(p[0] + ux * e * k, p[1] + uy * e * k) for e in ESCAPES]
        return out
    res, seen = [], set()
    for sa in ends(a):
        for sb in ends(b):
            if sa == a and sb == b:
                continue
            for c in candidates(sa, sb):
                full = clean([a] + c + [b])
                full[0], full[-1] = (round(a[0], 4), round(a[1], 4)), (round(b[0], 4), round(b[1], 4))
                k = tuple(full)
                if len(full) >= 2 and k not in seen and angle_check({"routes": [{"net": "", "pts": full}]}) == []:
                    seen.add(k)
                    res.append(full)
    res.sort(key=lambda c: sum(math.dist(p, q) for p, q in zip(c, c[1:])))
    return res


def first_free(a, b, blocked, groups=(candidates, escaped)):
    # 1-5. 후보(단순 → 탈출 직선 조합) 중 모든 세그먼트가 blocked(p1, p2) 를 통과하는 첫 경로를 돌려주는 함수 (없으면 None)
    memo = {}

    def hit(p, q):
        if (p, q) not in memo:
            memo[(p, q)] = blocked(p, q)
        return memo[(p, q)]
    for group in groups:
        for c in group(a, b):
            if not any(hit(p, q) for p, q in zip(c, c[1:])):
                return c
    return None


def ring(p):
    # 1-6. 점 p 둘레 8방향 VIA_RINGS 거리의 비아 후보 위치를 돌려주는 함수
    out = []
    for r in VIA_RINGS:
        for ux, uy in DIRS8:
            k = r / math.hypot(ux, uy)
            out.append((round(p[0] + ux * k, 4), round(p[1] + uy * k, 4)))
    return out


def via_route(a, la, b, lb, layers, via_ok, blocked, sep=0.0):
    # 1-7. 비아로 층을 바꿔 a(층 집합 la) → b(층 집합 lb) 를 잇는 함수. ([(층, 경로)...], [비아 위치...]) 또는 None
    #      via_ok(v) 는 비아를 둘 수 있으면 True, blocked(층, p1, p2) 는 세그먼트가 막히면 True
    #      sep 는 비아 2개 사이 최소 중심 거리 [mm] (같은 넷이라 간격 검사에 안 걸리는 구멍끼리 간격)
    #      비아 구간은 단순 후보만 씀 (탈출 조합까지 넣으면 비아 위치 수만큼 느려짐)
    def leg(p, q, lay):
        return first_free(p, q, lambda s, t: blocked(lay, s, t), (candidates,))
    ok = {}

    def vok(v):
        if v not in ok:
            ok[v] = via_ok(v)
        return ok[v]
    order = lambda s: layer_order(s, s, None)
    # 1) 비아 1개: 양 끝 둘레와 a-b 중간점들, a 에서 b 까지 돌아가는 길이가 짧은 순
    mids = [(round(a[0] + (b[0] - a[0]) * f, 4), round(a[1] + (b[1] - a[1]) * f, 4)) for f in SPLITS]
    for v in sorted(set(ring(a) + ring(b) + mids), key=lambda v: (math.dist(a, v) + math.dist(v, b), v)):  # 거리가 같으면 좌표 순 (집합 순서는 실행마다 다름)
        if v in (a, b) or not vok(v):
            continue
        for l1 in order(la):
            for l2 in order(lb):
                if l1 == l2:
                    continue
                p1 = leg(a, v, l1)
                p2 = p1 and leg(v, b, l2)
                if p2:
                    return [(l1, p1), (l2, p2)], [v]
    # 2) 비아 2개: a 둘레 하나, b 둘레 하나, 가운데 구간은 양 끝 층과 다른 층
    va, vb = [v for v in ring(a) if vok(v)], [v for v in ring(b) if vok(v)]
    pairs = sorted(((v1, v2) for v1 in va for v2 in vb if math.dist(v1, v2) >= max(sep, EPS)),
                   key=lambda vv: math.dist(a, vv[0]) + math.dist(*vv) + math.dist(vv[1], b))
    for v1, v2 in pairs[:VIA_PAIRS]:
        for l1 in order(la):
            for l3 in order(lb):
                for l2 in layers:
                    if l2 in (l1, l3):
                        continue
                    p1 = leg(a, v1, l1)
                    p3 = p1 and leg(v2, b, l3)
                    p2 = p3 and leg(v1, v2, l2)
                    if p2:
                        return [(l1, p1), (l2, p2), (l3, p3)], [v1, v2]
    return None


def dir_of(p, q):
    # 1-8. 점 p → q 방향의 DIRS8 번호를 돌려주는 함수 (45° 배수가 아니거나 길이 0 이면 8 = 방향 제약 없음)
    dx, dy = q[0] - p[0], q[1] - p[1]
    k = ((dx > EPS) - (dx < -EPS), (dy > EPS) - (dy < -EPS))
    return DIRS8.index(k) if k in DIRS8 else 8


def turn_ok(d1, d2):
    # 1-9. 방향 번호 d1 → d2 꺾임이 45° 이하인지 보는 함수 (8 은 제약 없음)
    return d1 == 8 or d2 == 8 or (d2 - d1) % 8 in (0, 1, 7)


def maze_route(a, la, b, lb, layers, cell_free, via_ok, stub, pitch=MAZE_PITCH, margin=MAZE_MARGIN, via_cost=MAZE_VIA_COST,
               max_expand=MAZE_EXPAND, reach=MAZE_REACH, via_step=MAZE_VIA_STEP, hw=MAZE_HW, cell_cost=None,
               leg_cost=None, via_extra=None, stubs=None, slack=math.inf):
    # 1-10. 전역 격자(칸 (i, j) = (i*pitch, j*pitch) [mm]) 위 A* 로 a(층 집합 la) → b(층 집합 lb) 를 잇는 함수. via_route 와 같은 모양으로 돌려줌
    #       ([(층, 경로)...], [비아 위치...]) 또는 None. layers 는 경로에 쓸 수 있는 층, cell_free(층, i, j) 는 칸 중심에 선 트랙이 안 막히면 True
    #       via_ok(점) 는 비아를 둘 수 있으면 True (None 이면 층을 안 바꿈). stub(층, p, q) 는 p → q 를 정확히 검사한 단순 후보 경로 목록(짧은 순)
    #       상태 = (i, j, 층, 방향), 이동 = 같은 방향 한 칸 또는 ±45° 꺾어 한 칸 (한 꼭짓점에서 90° 이상 꺾지 않음)
    #       a 와 b 는 격자 밖이라 가까운 칸(reach 이내)과 stub 으로 이음. 꺾임은 stub 끝 방향과 격자 첫 이동 사이에서도 45° 이하로 맞춤
    #       비용 = 길이 + 꺾임 MAZE_TURN + 층 바꿈 via_cost (+ cell_cost(층, i, j) 가 있으면 들어가는 칸마다 그 값), 휴리스틱 = 8방향 거리
    #       비아는 via_step 칸 간격 위치에만 둠
    s2 = math.sqrt(2)
    lidx = {l: k for k, l in enumerate(layers)}
    starts, ends = [lidx[l] for l in layers if l in la], {lidx[l] for l in lb if l in lidx}
    if not starts or not ends:
        return None
    pt = lambda i, j: (round(i * pitch, 4), round(j * pitch, 4))
    i0, i1 = math.floor((min(a[0], b[0]) - margin) / pitch), math.ceil((max(a[0], b[0]) + margin) / pitch)
    j0, j1 = math.floor((min(a[1], b[1]) - margin) / pitch), math.ceil((max(a[1], b[1]) + margin) / pitch)

    def h(i, j):
        dx, dy = abs(i * pitch - b[0]), abs(j * pitch - b[1])
        return dx + dy - (2 - s2) * min(dx, dy)
    SEED, heap, n = 9, [], 0
    best, par, spath = {}, {}, {}
    stubs = {} if stubs is None else stubs
    leg = lambda li, s: sum(math.dist(p, q) for p, q in zip(s, s[1:])) + (leg_cost(layers[li], s) if leg_cost else 0)

    def stubs_of(li, p, q):
        k = (li, p, q)
        if k not in stubs:
            stubs[k] = stub(layers[li], p, q)
        return stubs[k]

    def push(key, g, goal=None):
        nonlocal n
        n += 1
        heapq.heappush(heap, (g + (0 if goal else hw * h(key[0], key[1])), n, g, key, goal))
    ra = int(reach / pitch) + 1
    ia, ja = round(a[0] / pitch), round(a[1] / pitch)
    for li in starts:
        for i in range(ia - ra, ia + ra + 1):
            for j in range(ja - ra, ja + ra + 1):
                g = math.dist(a, pt(i, j))
                if g <= reach and i0 <= i <= i1 and j0 <= j <= j1 and cell_free(layers[li], i, j):
                    best[(i, j, li, SEED)] = g
                    par[(i, j, li, SEED)] = None
                    push((i, j, li, SEED), g)
    vmemo, expanded = {}, 0
    cells, low = [{} for _ in layers], {}        # 층별 칸 값 기억(-1 막힘, 아니면 들어가는 비용), 칸마다 지금까지 가장 싼 비용
    step = (pitch, pitch * s2)
    while heap:
        f, _, g, key, goal = heapq.heappop(heap)
        if goal:                                 # 도착 stub 까지 붙은 완성 경로가 가장 싼 것으로 나옴
            return build_maze(layers, key, goal, par, spath, pt)
        if g > best.get(key, math.inf) + EPS:
            continue
        expanded += 1
        if expanded > max_expand:
            return None
        i, j, li, d = key
        c, lay = pt(i, j), layers[li]
        if d == SEED:                            # a 에서 이 칸까지 정확한 stub 이 있어야 출발점이 됨. 끝 방향마다 상태가 하나
            for s in stubs_of(li, a, c):
                sd = dir_of(s[-2], s[-1]) if len(s) > 1 else 8
                k2, gs = (i, j, li, sd), leg(li, s)
                if gs < best.get(k2, math.inf) - EPS:
                    best[k2], par[k2], spath[k2] = gs, None, s
                    push(k2, gs)
            continue
        if li in ends and math.dist(c, b) <= reach:
            for s in stubs_of(li, c, b):
                if turn_ok(d, dir_of(s[0], s[1]) if len(s) > 1 else 8):
                    push(key, g + leg(li, s), s)
        for nd in (range(8) if d == 8 else ((d - 1) % 8, d, (d + 1) % 8)):
            ni, nj = i + DIRS8[nd][0], j + DIRS8[nd][1]
            if not (i0 <= ni <= i1 and j0 <= nj <= j1):
                continue
            c2 = (ni, nj)
            v = cells[li].get(c2)
            if v is None:
                v = cells[li][c2] = (cell_cost(lay, ni, nj) if cell_cost else 0) if cell_free(lay, ni, nj) else -1
            if v < 0:
                continue
            k2 = (ni, nj, li, nd)
            g2 = g + step[nd & 1] + (MAZE_TURN if d != 8 and nd != d else 0) + v
            if g2 < best.get(k2, math.inf) - EPS:
                k3 = (ni, nj, li)
                m = low.get(k3, math.inf)
                if g2 > m + slack:               # 같은 칸에 다른 방향으로 훨씬 싸게 온 상태가 있으면 버림
                    continue
                if g2 < m:
                    low[k3] = g2
                best[k2], par[k2] = g2, key
                push(k2, g2)
        pk = par.get(key)
        if via_ok and len(layers) > 1 and i % via_step == 0 and j % via_step == 0 and not (pk and pk[0] == i and pk[1] == j):
            vc = via_cost + (via_extra(i, j) if via_extra else 0)
            for l2 in range(len(layers)):
                k2 = (i, j, l2, d)
                if l2 != li and g + vc < best.get(k2, math.inf) - EPS and cell_free(layers[l2], i, j):
                    if c not in vmemo:
                        vmemo[c] = via_ok(c)
                    if vmemo[c]:
                        best[k2], par[k2] = g + vc, key
                        push(k2, g + vc)
    return None


def build_maze(layers, last, goal, par, spath, pt):
    # 1-11. maze_route 의 부모 표를 따라 올라가 (층별 경로, 비아 위치) 를 만드는 함수. 도착 stub(goal)은 마지막 칸 뒤에 붙음
    chain = []
    k = last
    while k is not None:
        chain.append(k)
        k = par[k]
    chain.reverse()
    legs, vs = [], []
    pts = list(spath[chain[0]])
    lay = chain[0][2]
    for k in chain[1:]:
        p = pt(k[0], k[1])
        if k[2] != lay:
            legs.append((layers[lay], clean(pts)))
            vs.append(p)
            pts, lay = [p], k[2]
        else:
            pts.append(p)
    legs.append((layers[lay], clean(pts + list(goal[1:]))))
    if any(len(p) < 2 for _, p in legs):
        return None
    return legs, vs


def smooth(pts, hit, reach=SMOOTH_REACH):
    # 1-12. 45° 꺾은선을 앞에서부터 가장 멀리 닿는 점까지 직선 또는 한 번 꺾은 경로로 바꿔 줄이는 함수 (격자 탐색의 계단 모양 정리)
    #       hit(p, q) 가 True 면 그 선분은 막힘. 바꾼 구간 양 끝 꺾임도 45° 이하일 때만 바꿈. 끝점은 그대로
    pts = clean(pts)
    n = len(pts)
    if n <= 3:
        return pts
    out, i = [pts[0]], 0
    while i < n - 1:
        best = None
        for j in range(min(n - 1, i + reach), i + 1, -1):
            for c in candidates(pts[i], pts[j], 3):
                if len(c) > 3 or any(dir_of(p, q) == 8 for p, q in zip(c, c[1:])):
                    continue
                if len(out) > 1 and not turn_ok(dir_of(out[-2], out[-1]), dir_of(c[0], c[1])):
                    continue
                if j < n - 1 and not turn_ok(dir_of(c[-2], c[-1]), dir_of(pts[j], pts[j + 1])):
                    continue
                if len(c) == 3 and not turn_ok(dir_of(c[0], c[1]), dir_of(c[1], c[2])):
                    continue
                if not any(hit(p, q) for p, q in zip(c, c[1:])):
                    best = (j, c)
                    break
            if best:
                break
        if best is None:
            out.append(pts[i + 1])
            i += 1
        else:
            out += best[1][1:]
            i = best[0]
    return clean(out)


def legs_ok(legs, vs, a, b, blocked, via_ok, sep):
    # 1-12. via_route 와 같은 모양의 (층별 경로, 비아) 가 정확한 검사(blocked, via_ok), 45° 규칙, 끝점, 비아 간격을 모두 지키는지 보는 함수
    if legs[0][1][0] != (round(a[0], 4), round(a[1], 4)) or legs[-1][1][-1] != (round(b[0], 4), round(b[1], 4)):
        return False
    if any(angle_check({"routes": [{"net": "", "pts": p}]}) for _, p in legs):
        return False
    if any(blocked(lay, p, q) for lay, pts in legs for p, q in zip(pts, pts[1:])):
        return False
    if vs and not (via_ok and all(via_ok(v) for v in vs)):
        return False
    return all(math.dist(v, w) >= sep for i, v in enumerate(vs) for w in vs[i + 1:])


# 2. 넷 고르기·연결 순서 (순수 파이썬)
def diff_nets(names):
    # 2-1. 차동쌍 넷 이름 집합을 돌려주는 함수 (판별 규칙은 gate.py 4 와 같음)
    return {n for _, p, q in diff_pair_nets(names) for n in (p, q)}


def foot(p, a, b):
    # 2-2. 선분 ab 위에서 점 p 에 가장 가까운 점을 돌려주는 함수 (0.1um 반올림)
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return (round(a[0] + t * dx, 4), round(a[1] + t * dy, 4))


def near(p, q):
    # 2-3. 끝점 후보 두 개를 실제로 이을 두 점으로 바꾸는 함수. 트랙 후보(4번째 값 = 선분)는 상대 점에 가장 가까운 트랙 위 점
    #      둘 다 트랙이면 None (트랙끼리는 끝점 후보로 이어짐)
    if len(p) > 3 and len(q) > 3:
        return None
    if len(p) > 3:
        p = (p[0], foot(q[1], *p[3]), p[2])
    elif len(q) > 3:
        q = (q[0], foot(p[1], *q[3]), q[2])
    return p, q


def mst(groups, same_layer=False):
    # 2-4. 덩어리 목록(덩어리 = [(이름, (x, y), 층 집합[, 트랙 선분])...])을 최소 신장 트리로 잇는 끝점 쌍 목록을 돌려주는 함수
    #      두 덩어리 사이 거리는 가장 가까운 끝점 쌍 거리 (트랙 선분이면 선분 위 가장 가까운 점)
    #      same_layer 면 공통 구리 층이 있는 쌍을 먼저 고름 (비아를 못 쓸 때. 그런 쌍이 없으면 가장 가까운 쌍)
    if len(groups) < 2:
        return []
    done, rest, edges = [groups[0]], list(groups[1:]), []
    while rest:
        best = None
        for g in rest:
            for p0 in (x for d in done for x in d):
                for q0 in g:
                    pq = near(p0, q0)
                    if pq is None:
                        continue
                    p, q = pq
                    d = (same_layer and not (p[2] & q[2]), math.dist(p[1], q[1]))
                    if best is None or d < best[0]:
                        best = (d, p, q, g)
        edges.append(best[1:3])
        done.append(best[3])
        rest.remove(best[3])
    return edges


def layer_order(la, lb, force):
    # 2-5. 두 끝에 공통인 구리 층을 시도 순서(F.Cu, B.Cu, 나머지)로 돌려주는 함수. force 가 있으면 그 층만
    common = la & lb
    if force:
        return [force] if force in common else []
    return sorted(common, key=lambda n: (n != "F.Cu", n != "B.Cu", n))


def net_width(net, width, widths, netclass_w):
    # 2-6. 넷 폭을 고르는 함수: --width → --widths(이름·정규식) → 넷클래스 폭 (route.py 의 우선순위와 같음)
    if width is not None:
        return width
    w = pick_width(net, widths)
    return netclass_w if w is None else w


def bucket(boxes, cell=PH_CELL):
    # 2-5-1. 상자 목록 [(좌, 위, 우, 아래)] [mm] 을 칸 색인 {(칸 x, 칸 y): [번호]} 으로 만드는 함수 (보드 항목, 외곽 변처럼 바뀌지 않는 목록용)
    idx = {}
    for k, (l, t, r, bt) in enumerate(boxes):
        for i in range(math.floor(l / cell), math.floor(r / cell) + 1):
            for j in range(math.floor(t / cell), math.floor(bt / cell) + 1):
                idx.setdefault((i, j), []).append(k)
    return idx


def bucket_hits(idx, l, t, r, bt, cell=PH_CELL):
    # 2-5-2. 칸 색인에서 상자 (좌, 위, 우, 아래) 와 칸이 겹치는 항목 번호를 원래 순서로 돌려주는 함수 (상자 밖 항목은 반드시 빠짐)
    hit = set()
    for i in range(math.floor(l / cell), math.floor(r / cell) + 1):
        for j in range(math.floor(t / cell), math.floor(bt / cell) + 1):
            hit.update(idx.get((i, j), ()))
    return sorted(hit)


# 2-5-2. 점유 격자의 칸 값(막는 넷 집합). 칸마다 set 을 만들면 160x115mm 4층 보드에서 6.8GB 가 되어(2026-12-23 측정) 같은 집합은 하나를 함께 씀
#        칸 번호 (i, j) 는 정수 i * ROW + j 하나로 둠
ROW = 1 << 16
_WITH = {}  # (집합 또는 None, 넷) → 넷을 더한 집합


def with_net(s, n):
    k = (s, n)
    if k not in _WITH:
        v = (s or frozenset()) | {n}
        _WITH[k] = _WITH.setdefault(v, v)
    return _WITH[k]


# 2-5-2-1. 겹침 조정표의 칸 값 {넷: 개수} 도 같은 내용끼리 함께 씀. 돌려준 dict 는 고치지 않음
_COUNTS, _STEP = {}, {}


def with_count(e, n, d):
    k = (id(e) if e else 0, n, d)  # _COUNTS 가 모두 붙들고 있어 id 가 재사용되지 않음
    if k not in _STEP:
        t = dict(e or {})
        t[n] = t.get(n, 0) + d
        if not t[n]:
            del t[n]
        _STEP[k] = _COUNTS.setdefault(frozenset(t.items()), t)
    return _STEP[k]


class Overlay:
    # 2-5-3. 기본 점유 격자(보드 항목) 위에 이번 plan 항목이 찍힌 칸만 따로 두는 격자 (회차마다 기본 격자 전체를 복사하지 않음)
    __slots__ = ("base", "top")

    def __init__(self, base):
        self.base, self.top = base, {}

    def get(self, k):
        v = self.top.get(k)
        return self.base.get(k) if v is None else v

    def add(self, k, n):
        self.top[k] = with_net(self.get(k), n)


def plan_hit(it, placed, clr_of):
    # 2-6-1. 항목 it 가 placed 중 하나와 간격이 모자라는지 보는 함수 (plan_gaps 와 같은 판정. 외접 사각형이 간격보다 멀리 떨어진 항목은 건너뜀)
    def box(x):
        h = x[5] / 2
        q = x[4] if x[0] == "seg" else x[3]
        return min(x[3][0], q[0]) - h, min(x[3][1], q[1]) - h, max(x[3][0], q[0]) + h, max(x[3][1], q[1]) + h
    x0, y0, x1, y1 = box(it)
    if len(placed) < PH_MIN:
        near = placed
    else:  # 큰 목록은 칸 색인으로 가까운 항목만 봄 (같은 목록이 늘어난 만큼만 덧넣음)
        ent = _PH.get(id(placed))
        if ent is None or ent[0] is not placed or ent[1] > len(placed):
            if len(_PH) > 16:
                _PH.clear()
            ent = _PH[id(placed)] = [placed, 0, {}]
        grid = ent[2]
        for o in placed[ent[1]:]:
            b, r = box(o), clr_of(o[1])
            for gx in range(math.floor((b[0] - r) / PH_CELL), math.floor((b[2] + r) / PH_CELL) + 1):
                for gy in range(math.floor((b[1] - r) / PH_CELL), math.floor((b[3] + r) / PH_CELL) + 1):
                    grid.setdefault((gx, gy), []).append(o)
        ent[1] = len(placed)
        r, seen, near = clr_of(it[1]) + 1e-6, set(), []
        for gx in range(math.floor((x0 - r) / PH_CELL), math.floor((x1 + r) / PH_CELL) + 1):
            for gy in range(math.floor((y0 - r) / PH_CELL), math.floor((y1 + r) / PH_CELL) + 1):
                for o in grid.get((gx, gy), ()):
                    if id(o) not in seen:
                        seen.add(id(o))
                        near.append(o)
    for o in near:
        if o[1] == it[1] or (o[0] == "seg" and it[0] == "seg" and o[2] != it[2]):
            continue
        ox0, oy0, ox1, oy1 = box(o)
        need = max(clr_of(it[1]), clr_of(o[1])) + 1e-6   # 경계(간격과 딱 같은 거리)는 plan_gaps 의 부동소수점 판정에 맡김
        if ox0 - x1 > need or x0 - ox1 > need or oy0 - y1 > need or y0 - oy1 > need:
            continue
        if plan_gaps([it, o], clr_of):
            return True
    return False


def checkers(net, w, blocked_board, clr_of, via, placed, vias):
    # 2-7. 넷 net·폭 w 의 세그먼트 검사 blocked(층, p1, p2)와 비아 검사 via_ok(v)를 만드는 함수
    #      보드 기존 항목(blocked_board, via["blocked"])과 이번 plan 항목(placed = plan_gaps 항목, vias = plan 비아 dict) 모두 봄
    memo = {}

    def blocked(lay, p, q):
        k = (lay, p, q)
        if k not in memo:
            it = ("seg", net, lay, p, q, w)
            memo[k] = blocked_board(net, lay, w, p, q) or plan_hit(it, placed, clr_of)
        return memo[k]

    def via_ok(v):
        d, drill = via["size"](net)
        it = ("via", net, None, v, None, d)
        return not (via["blocked"](net, v, d, drill) or plan_hit(it, placed, clr_of)
                    or any(math.dist(v, (o["x"], o["y"])) < (drill + o["drill"]) / 2 + via["h2h"] for o in vias))
    return blocked, via_ok


def plan_items(routes, vias):
    # 2-8. plan 의 routes·vias(dict)를 plan_gaps 항목 목록으로 바꾸는 함수
    out = []
    for r in routes:
        pts = [tuple(p) for p in r["pts"]]
        out += [("seg", r["net"], r["layer"], p, q, r["width"]) for p, q in zip(pts, pts[1:])]
    return out + [("via", v["net"], None, (v["x"], v["y"]), None, v["d"]) for v in vias]


def cell_runs(p, q, R, a):
    # 2-8-0. 선분 p-q 에서 R 안에 중심이 드는 칸(간격 a)을 줄별 구간 [(i, j 시작, j 끝)] 으로 돌려주는 함수
    #        볼록한 모양이라 줄마다 한 구간. 칸마다 튜플로 두면 회차가 쌓일 때 수백 MB 가 됨 (이더넷 보드 583MB, 2026-12-22 측정)
    out = []
    js = range(math.ceil((min(p[1], q[1]) - R) / a), math.floor((max(p[1], q[1]) + R) / a) + 1)
    for i in range(math.ceil((min(p[0], q[0]) - R) / a), math.floor((max(p[0], q[0]) + R) / a) + 1):
        lo = next((j for j in js if pt_seg((i * a, j * a), p, q) < R), None)
        if lo is not None:
            out.append((i, lo, next(j for j in reversed(js) if pt_seg((i * a, j * a), p, q) < R)))
    return out


class Nego:
    # 2-8-1. 겹침 조정용 점유표: 연결마다 지금 경로가 막는 칸을 넷별 개수로 두고, 다른 넷과 겹치는 칸의 비용을 돌려줌
    def __init__(self, clr_of, cu, pitch=MAZE_PITCH):
        self.clr_of, self.cu, self.pitch = clr_of, cu, pitch
        self.items, self.maps, self.stamp, self.hist, self.memo = {}, {}, {}, {}, {}
        self.pres = NEGO_PRES[0]

    def cells(self, w, ck, it):  # 폭 w 트랙(또는 지름 w 비아)의 중심이 서면 항목 it 와 간격이 모자라는 칸들
        k = (w, ck, it)
        if k not in self.stamp:
            kind, n2, _, p, q, sw = it
            q, R, a = p if kind == "via" else q, w / 2 + max(ck, self.clr_of(n2)) + sw / 2, self.pitch
            self.stamp[k] = cell_runs(p, q, R, a)
        return [c for i, j0, j1 in self.stamp[k] for c in range(i * ROW + j0, i * ROW + j1 + 1)]

    def mark(self, key, m, its, d):
        lay, w, ck = key
        for it in its:
            if it[0] == "seg" and it[2] != lay:
                continue
            for c in self.cells(w, ck, it):
                m[c] = with_count(m.get(c), it[1], d)
                if not m[c]:
                    del m[c]

    def put(self, k, its):  # 연결 k 의 경로 항목을 its 로 바꿈
        for key, m in self.maps.items():
            self.mark(key, m, self.items.get(k, ()), -1)
            self.mark(key, m, its, 1)
        self.items[k] = its

    def map(self, lay, w, ck):
        key = (lay, w, ck)
        if key not in self.maps:
            self.maps[key] = {}
            for its in self.items.values():
                self.mark(key, self.maps[key], its, 1)
        return self.maps[key]

    def path_cells(self, pts):
        a, out = self.pitch, []
        for p, q in zip(pts, pts[1:]):
            n = max(1, round(math.dist(p, q) / a))
            out += [(round((p[0] + (q[0] - p[0]) * k / n) / a), round((p[1] + (q[1] - p[1]) * k / n) / a)) for k in range(1, n + 1)]
        return out

    def costs(self, net, w, ck, vd, layers):  # (칸 비용, 경로 비용, 비아 비용) 함수
        ms, vm, hist, pres = {l: self.map(l, w, ck) for l in layers}, [self.map(l, vd, ck) for l in self.cu], self.hist, self.pres

        def cell(lay, i, j):
            e = ms[lay].get(i * ROW + j)
            return ((len(e) - (net in e)) * pres if e else 0) + hist.get((lay, i, j), 0)

        def via(i, j):
            return NEGO_VIA * pres * sum(len(e) - (net in e) for m in vm for e in (m.get(i * ROW + j),) if e)
        return cell, lambda lay, pts: sum(cell(lay, i, j) for i, j in self.path_cells(pts)), via


def clashes(its, clr_of):
    # 2-8-2. 연결별 항목 목록 {번호: [항목]} 에서 간격이 모자라는 연결 쌍을 {번호: {번호...}} 로 돌려주는 함수
    out, grid = {}, {}
    for k, L in its.items():
        for it in L:
            q, h = it[4] if it[0] == "seg" else it[3], it[5] / 2 + clr_of(it[1])
            for gx in range(math.floor(min(it[3][0], q[0]) - h), math.floor(max(it[3][0], q[0]) + h) + 1):
                for gy in range(math.floor(min(it[3][1], q[1]) - h), math.floor(max(it[3][1], q[1]) + h) + 1):
                    grid.setdefault((gx, gy), []).append((k, it))
    seen = set()
    for L in grid.values():
        for x, (k, a) in enumerate(L):
            for m, b in L[x + 1:]:
                if k == m or a[1] == b[1] or (k, m) in seen or (a[0] == "seg" == b[0] and a[2] != b[2]):
                    continue
                if plan_hit(a, [b], clr_of):
                    seen |= {(k, m), (m, k)}
                    out.setdefault(k, set()).add(m)
                    out.setdefault(m, set()).add(k)
    return out


def negotiate(order, route, nego, clr_of):
    # 2-8-3. 겹침을 허용하고 모든 연결을 그린 뒤, 겹친 칸의 비용을 회차마다 올려 겹친 연결만 다시 그리는 함수. 겹친 쌍이 가장 적은 회차의 {번호: 경로}
    #        route(번호, 회차) 는 보드 항목과 팬아웃만 막힌 것으로 보고 nego 비용으로 그린 (경로 목록, 비아 목록, True) 또는 None
    t_end, paths, dead, best, bad, since = time.monotonic() + NEGO_SECONDS, {}, set(), None, None, 0
    for n in range(NEGO_ITERS):
        kick = since and since % NEGO_KICK == 0
        for k in [k for k in order if k not in dead and (bad is None or kick or k in bad)]:
            old = nego.items.get(k, [])
            nego.put(k, [])
            got = route(k, n)
            if got is None:  # 처음부터 못 그리면 빼고, 그린 적이 있으면 그 경로를 그대로 둠
                nego.put(k, old)
                if k not in paths:
                    dead.add(k)
                continue
            paths[k] = got
            nego.put(k, plan_items(got[0], got[1]))
            if time.monotonic() > t_end:
                break
        bad = clashes({k: nego.items[k] for k in paths}, clr_of)
        pairs = sum(map(len, bad.values())) // 2
        if best is None or pairs < best[0]:
            best, since = (pairs, dict(paths), bad), 0
        else:
            since += 1
        if not bad or since >= NEGO_STALL or time.monotonic() > t_end:
            break
        for k in bad:
            for r in paths[k][0]:
                w, ck = round(r["width"], 4), clr_of(r["net"])
                m = nego.map(r["layer"], w, ck)
                for c in set(nego.path_cells(r["pts"])):
                    e = m.get(c[0] * ROW + c[1])
                    if e and len(e) > (r["net"] in e):
                        nego.hist[(r["layer"],) + c] = nego.hist.get((r["layer"],) + c, 0) + NEGO_HIST
        nego.pres = min(nego.pres * NEGO_PRES[1], NEGO_PRES[2])
    return best[1], best[2]


def route_all(conns, blocked_board, clr_of, force=None, via=None, avoid=frozenset(), pre=None, maze=None, stats=None, ripup=RIPUP_CAPS, nego=None, fans=(), ffails=None):
    # 2-9. 연결들을 짧은 것부터 그려 (routes, vias, 실패 목록)을 돌려주는 함수
    #      conns = [(넷, 폭, 끝A, 끝B)], 끝 = (이름, (x, y), 층 집합)
    #      blocked_board(net, layer, w, p1, p2) 는 보드 기존 항목·금지영역과 충돌하면 True, force 는 --layer 값
    #      via = None 이면 비아 안 씀. 있으면 {"layers": 구리 층 목록, "size": 넷 → (지름, 드릴), "h2h": 구멍끼리 최소 간격 [mm],
    #            "blocked": (넷, (x, y), 지름, 드릴) → 보드 기존 항목·금지영역·외곽과 충돌하면 True}
    #      avoid 는 경로를 긋지 않을 면 층 이름 집합 (끝 층·비아 구간 층 모두에서 뺌. force 가 있으면 무시)
    #      pre = (routes, vias) 는 먼저 만든 plan 항목(팬아웃). 장애물로 보고 돌려주는 목록 앞에 그대로 붙음
    #      maze = 격자 탐색 함수 maze(넷, 폭, 끝A, 층A, 끝B, 층B, 경로 층 목록, via_ok 또는 None, blocked, placed) → via_route 와 같은 결과 또는 None.
    #            패턴 후보와 비아 후보가 모두 실패한 연결에만 부르고, 결과는 정확한 검사를 다시 통과해야 채택. 채택된 수를 stats["maze"] 에 넣음
    #      ripup = 회차별로 뜯어 다시 그릴 수 있는 최대 연결 수 목록 (빈 목록이면 안 함). 못 만든 연결이 팬아웃만 있는 판에서는 그려지면,
    #              그 경로와 부딪히는 먼저 그린 연결(그 수 이하)을 지우고 못 만든 연결을 그린 뒤 지운 연결을 다시 그림.
    #              모두 그려지면 채택, 하나라도 못 그리면 되돌림. 적게 뜯는 회차부터 해서 큰 뜯기가 자리를 먼저 차지하지 않게 함
    if force:
        avoid = frozenset()
    vlayers = via and [l for l in via["layers"] if l not in avoid]
    pre_r, pre_v = (list(pre[0]), list(pre[1])) if pre else ([], [])

    def one(c, placed, vias, soft=None):
        # 2-9-0. 클록/크리스털 넷은 비아 없이 먼저 그려 보고, 안 되면 비아를 씀 (층을 바꾸면 귀환 전류가 기준면을 갈아탐)
        if via and CLOCK_NETS.search(c[0]):
            got = one_v(c, placed, vias, soft, None)
            if not isinstance(got, str):
                return got
        return one_v(c, placed, vias, soft, via)

    def one_v(c, placed, vias, soft, via):
        # 2-9-1. 연결 c 하나를 placed·vias 를 피해 그려 (경로 dict 목록, 비아 dict 목록, 격자 탐색 여부) 또는 실패 이유를 돌려주는 함수
        #        soft 가 있으면 패턴 후보 없이 격자 탐색만, soft 항목(다른 넷)이 지나는 칸은 막지 않고 비용만 더함 (뜯을 연결을 적게 고르는 용도)
        net, w, pa, pb = c
        blocked, via_ok = checkers(net, w, blocked_board, clr_of, via, placed, vias)
        la, lb = pa[2] - avoid, pb[2] - avoid
        layers = layer_order(la, lb, force)
        d, drill = via["size"](net) if via else (0, 0)
        legs, vs, used = None, [], False
        for lay in layers if soft is None else ():
            path = first_free(pa[1], pb[1], lambda p, q, lay=lay: blocked(lay, p, q))
            if path:
                legs = [(lay, path)]
                break
        if legs is None and via and not force and soft is None:
            got = via_route(pa[1], la, pb[1], lb, vlayers, via_ok, blocked, drill + via["h2h"])
            if got:
                legs, vs = got
        if legs is None and maze and la and lb:
            ml = vlayers if via and not force else layers
            got = maze(net, w, pa[1], la, pb[1], lb, ml, via_ok if via and not force else None, blocked, placed,
                       **({} if soft is None else {"soft": soft}))
            if got and legs_ok(got[0], got[1], pa[1], pb[1], blocked, via_ok if via and not force else None,
                               drill + via["h2h"] if via else 0):
                legs, vs = got
                used = True
        if legs is None:
            return "후보 모두 충돌" if la and lb and layers else ("면 층 말고 쓸 구리 층 없음" if not (la and lb) else "공통 구리 층 없음")
        return ([{"net": net, "layer": lay, "width": w, "pts": [list(p) for p in path]} for lay, path in legs],
                [{"net": net, "x": v[0], "y": v[1], "d": d, "drill": drill} for v in vs], used)

    def flat(done):  # 그린 연결들 → (routes, vias), 팬아웃이 앞
        return (pre_r + [r for g in done.values() for r in g[0]], pre_v + [v for g in done.values() for v in g[1]])

    order = sorted(range(len(conns)), key=lambda i: math.dist(conns[i][2][1], conns[i][3][1]))
    done, why = {}, {}
    placed, vias = plan_items(pre_r, pre_v), list(pre_v)
    ffails = [] if ffails is None else ffails
    gname = lambda g: ",".join(p[0] for p in g[2])
    late = [g for g in fans if (g[0], gname(g)) in {f[:2] for f in ffails}]  # 비아 자리를 못 얻은 팬아웃 덩어리
    ffails.clear()
    conns, n0, lname, tied = list(conns), len(conns), {}, set()  # tied = 옆 패드에 묶은 팬아웃 번호

    def share(g, reach):  # 팬아웃 덩어리 g 를 면에 닿은 지점 reach 로 잇는 연결 후보를 가까운 것부터 돌려주는 함수 (FAN_SHARE 안)
        near = sorted((math.dist(p[1], e[1]), k, m) for k, p in enumerate(g[2]) for m, e in enumerate(reach))[:FAN_SHARE_N]
        return [(g[0], round(min(g[1], 2 * min(g[2][k][3])), 4), g[2][k][:3], reach[m]) for d, k, m in near if d <= FAN_SHARE]

    def add_share(g, c):  # 연결 목록 끝에 더하고 번호를 돌려주는 함수
        lname[len(conns)] = gname(g)
        conns.append(c)
        order.append(len(conns) - 1)
        return len(conns) - 1
    if nego and maze and via and not force:
        # 2-9-2. 겹침 조정으로 먼저 그리고, 정확한 검사를 통과한 것만 채택. 나머지는 아래에서 보통 방법과 뜯어 다시 그리기로
        #        fans(존 넷 팬아웃)도 함께 조정함: 먼저 고정하면 촘촘한 IC 핀 앞을 비아가 막음. 번호 -1-f 로 둠
        chk, hard, spots = {}, [], {}
        for f, (net, w0, pads) in enumerate(fans):  # 보드 항목에 안 막힌 후보 (층, 선 점들(끝이 비아), 폭)
            spots[f], d = [], via["size"](net)[0]
            for name, xy, lays, half, body, _ in pads:
                lay, w = next(iter(lays)), round(min(w0, 2 * min(half)), 4)
                blocked, via_ok = checkers(net, w, blocked_board, clr_of, via, [], [])
                if 2 * min(half) >= FAN_IN_PAD * d and via_ok(xy):
                    spots[f].append((None, (xy,), w))
                spots[f] += [(lay, leg, w) for leg in fan_legs(xy, half, body, 2 * min(half) < d) if via_ok(leg[-1]) and not any(blocked(lay, a, b) for a, b in zip(leg, leg[1:]))]
        for f, g in enumerate(fans):  # 비아 자리가 하나도 없는 핀은 처음부터 옆 패드까지의 연결로 조정에 넣음 (안 넣으면 이웃 신호가 그 길을 차지함)
            opts = [] if spots[f] else share(g, [p[:3] for h, g2 in enumerate(fans) if g2[0] == g[0] and spots.get(h) for p in g2[2]])
            if opts:
                add_share(g, opts[0])
                del spots[f]
        tied = set(range(len(fans))) - set(spots)

        def fan_route(f):
            net = fans[f][0]
            d, drill = via["size"](net)
            best = None
            for k, (lay, pts, w) in enumerate(spots[f]):
                _, leg, ve = nego.costs(net, w, clr_of(net), round(d, 4), [lay] if lay else [])
                c = k * 0.02 + ve(round(pts[-1][0] / nego.pitch), round(pts[-1][1] / nego.pitch)) + (leg(lay, pts) if lay else 0)
                if best is None or c < best[0]:
                    best = (c, lay, pts, w)
            if best is None:
                return None
            _, lay, pts, w = best
            v = pts[-1]
            return [{"net": net, "layer": lay, "width": w, "pts": [list(p) for p in pts]}] if lay else [], [{"net": net, "x": v[0], "y": v[1], "d": d, "drill": drill}], False

        def soft_route(i, n):
            if i < 0:
                return fan_route(-1 - i)
            net, w, pa, pb = conns[i]
            la, lb = pa[2] - avoid, pb[2] - avoid
            if not la or not lb:
                return None
            if i not in chk:
                chk[i] = checkers(net, w, blocked_board, clr_of, via, hard, [])
            blocked, via_ok = chk[i]
            d, drill = via["size"](net)
            # 먼 연결은 가중치가 낮으면 탐색 상한에 걸리므로 가중치를 올려 다시 (시험 보드 8개에서 못 닿은 33개 중 대부분)
            for vo, hw in [(None, NEGO_HW), (None, MAZE_HW)] * (bool(CLOCK_NETS.search(net)) and n < 8) + [(via_ok, NEGO_HW), (via_ok, MAZE_HW)]:
                got = maze(net, w, pa[1], la, pb[1], lb, vlayers, vo, blocked, hard, nego=(nego, i), hw=hw)
                if got and legs_ok(got[0], got[1], pa[1], pb[1], blocked, vo, drill + via["h2h"]):
                    return ([{"net": net, "layer": lay, "width": w, "pts": [list(p) for p in path]} for lay, path in got[0]],
                            [{"net": net, "x": v[0], "y": v[1], "d": d, "drill": drill} for v in got[1]], True)
            got = one(conns[i], hard, []) if n == 0 else None
            return None if isinstance(got, str) else got
        rank = {i: k for k, i in enumerate([-1 - f for f in range(len(fans)) if f not in tied] + order)}
        paths, bad = negotiate(list(rank), soft_route, nego, clr_of)
        pre_r, pre_v, placed, vias, late = [], [], [], [], []
        for i in sorted(paths, key=lambda i: (0 <= i < n0, len(bad.get(i, ())), rank[i])):  # 팬아웃 먼저: 놓을 자리가 몇 곳뿐이라 신호에 밀리면 못 놓음
            rs, vs, _ = paths[i]
            net = conns[i][0] if i >= 0 else fans[-1 - i][0]
            blocked, via_ok = checkers(net, rs[0]["width"] if rs else 0, blocked_board, clr_of, via, placed, vias)
            if all(not blocked(r["layer"], tuple(p), tuple(q)) for r in rs for p, q in zip(r["pts"], r["pts"][1:])) and all(via_ok((v["x"], v["y"])) for v in vs):
                if i >= 0:
                    done[i] = paths[i]
                else:
                    pre_r += rs
                    pre_v += vs
                    spots.pop(-1 - i)
                placed += plan_items(rs, vs)
                vias += vs
        for f in sorted(set(spots)):  # 자리를 못 얻은 팬아웃은 남은 자리에
            net, w0, pads = fans[f]
            for lay, pts, w in spots[f]:
                v = pts[-1]
                blocked, via_ok = checkers(net, w, blocked_board, clr_of, via, placed, vias)
                if via_ok(v) and not (lay and any(blocked(lay, a, b) for a, b in zip(pts, pts[1:]))):
                    d, drill = via["size"](net)
                    rs, vs = [{"net": net, "layer": lay, "width": w, "pts": [list(p) for p in pts]}] if lay else [], [{"net": net, "x": v[0], "y": v[1], "d": d, "drill": drill}]
                    pre_r += rs
                    pre_v += vs
                    placed += plan_items(rs, vs)
                    vias += vs
                    break
            else:
                late.append(fans[f])
        nego.nfan = (len(pre_r), len(pre_v))
    for i in order:
        if i in done:
            continue
        got = one(conns[i], placed, vias)
        if isinstance(got, str):
            why[i] = got
            continue
        done[i] = got
        placed += plan_items(got[0], got[1])
        vias += got[1]
    # 2-9-3. 비아 자리가 없는 팬아웃은 면에 이미 닿은 가까운 같은 넷 비아나 패드(옆 커패시터 등)까지 보통 연결로 그림. 안 되면 뜯어 다시 그리기까지 감
    for g in late:
        opts = share(g, [("비아", (v["x"], v["y"]), frozenset(via["layers"])) for v in pre_v if v["net"] == g[0]]
                     + [p[:3] for f, h in enumerate(fans) if h[0] == g[0] and h not in late and f not in tied for p in h[2]])
        if not opts:
            ffails.append((g[0], gname(g), "둘 곳 없음"))
            continue
        i = add_share(g, opts[0])
        got = next((x for x in (one(c, placed, vias) for c in opts) if not isinstance(x, str)), None)
        if got is None:
            why[i] = "후보 모두 충돌"
            continue
        done[i] = got
        placed += plan_items(got[0], got[1])
        vias += got[1]
    t_end = time.monotonic() + RIPUP_SECONDS
    for cap, i in [(cap, i) for cap in ripup for i in order if why.get(i) == "후보 모두 충돌"]:
        if i not in why:
            continue
        if time.monotonic() > t_end:
            break
        # 혼자 그린 경로: 보통 후보(최단에 가까움) 먼저, 안 되면 다른 넷 경로를 비용으로 피한 격자 탐색 경로
        for soft in (None, True) if maze else (None,):
            alone = one(conns[i], plan_items(pre_r, pre_v), list(pre_v), soft and plan_items(*flat(done)))
            if isinstance(alone, str):
                continue
            mine = plan_items(alone[0], alone[1])
            hits = [k for k, g in done.items() if any(plan_hit(it, plan_items(g[0], g[1]), clr_of) for it in mine)]
            if not hits or len(hits) > cap:
                continue
            ok = False  # 막던 연결을 다시 그리는 순서: 원래 순서가 실패하면 반대 순서 (시험 보드 5개 못 만든 연결 13 → 9, 2026-12-19 측정)
            for seq in ([i] + hits, [i] + hits[::-1]) if len(hits) > 1 else ([i] + hits,):
                trial = {k: g for k, g in done.items() if k not in hits}
                for k in seq:
                    rs, vs = flat(trial)
                    got = one(conns[k], plan_items(rs, vs), vs)
                    if isinstance(got, str):
                        break
                    trial[k] = got
                else:
                    ok = True
                    break
            if ok:
                done = trial
                del why[i]
                break
    # 2-9-4. 그래도 남은 연결은 양쪽이 이미 이어진 같은 넷의 다른 패드나 비아끼리로도 시도. 뜯으면 그 비아가 없어질 수 있어 뜯기가 끝난 뒤에 함
    def side(net, e):  # 끝 e 에서 그린 연결을 따라 닿는 패드와 비아 목록을 돌려주는 함수
        pts, todo = {e[:2]: e}, {k for k in done if conns[k][0] == net}
        while True:
            hit = [k for k in todo if conns[k][2][:2] in pts or conns[k][3][:2] in pts]
            if not hit:
                return list(pts.values())
            todo -= set(hit)
            for k in hit:
                new = list(conns[k][2:4]) + [("비아", (v["x"], v["y"]), frozenset(via["layers"])) for v in done[k][1]]
                pts.update({q[:2]: q for q in new})
    for i in [i for i in order if why.get(i) == "후보 모두 충돌" and i < n0]:
        net, w, pa, pb = conns[i]
        pairs = sorted(((math.dist(a[1], b[1]), a[:2], b[:2], a, b) for a in side(net, pa) for b in side(net, pb)), key=lambda t: t[:3])
        rs, vs = flat(done)
        its = plan_items(rs, vs)
        for a, b in [t[3:] for t in pairs if t[1:3] != (pa[:2], pb[:2])][:ALT_ENDS]:
            got = one((net, w, a, b), its, vs)
            if not isinstance(got, str):
                conns[i], done[i] = (net, w, a, b), got
                del why[i]
                break
    if stats is not None and maze:
        stats["maze"] = sum(g[2] for g in done.values())
    # 남은 연결마다 다른 경로를 비용으로 피한 격자 탐색 경로가 지나는 다른 넷 = 막는 넷 (손으로 뜯을 후보)
    for i in [i for i in order if why.get(i) == "후보 모두 충돌"] if maze else ():
        alone = one(conns[i], plan_items(pre_r, pre_v), list(pre_v), plan_items(*flat(done)))
        if not isinstance(alone, str):
            mine = plan_items(alone[0], alone[1])
            nets = sorted({conns[k][0] for k, g in done.items() if any(plan_hit(it, plan_items(g[0], g[1]), clr_of) for it in mine)})
            if nets:
                why[i] += ", 막는 넷: " + " ".join(nets)
    routes, vias = flat(done)
    ffails += [(conns[i][0], lname[i], "둘 곳 없음, 옆 비아나 패드까지도 " + why[i]) for i in order if i in why and i >= n0]
    return routes, vias, [(conns[i][0], conns[i][2][0], conns[i][3][0], why[i]) for i in order if i in why and i < n0]


def fan_pads(pads, zlay, reached):
    # 2-10. 한 덩어리(이미 이어진 같은 넷 패드들)에서 팬아웃을 시도할 SMD 패드를 큰 패드부터 돌려주는 함수
    #       pads = [(이름, (x, y), 층 집합, (반폭, 반높이), 몸체 중심, SMD 여부)], zlay = 그 넷 존이 있는 층 집합
    #       reached = 덩어리에 비아가 붙어 있으면 True. 비아·관통 패드·존 층 위 패드가 있으면 이미 면에 닿아 빈 목록
    #       덩어리 하나에 비아 하나면 전기적으로 충분 (QFN 노출 패드와 GND 핀이 이미 이어진 경우 등)
    if reached or any(not p[5] or p[2] & zlay for p in pads):
        return []
    return sorted(pads, key=lambda p: -p[3][0] * p[3][1])


def plane_layers(lays):
    # 2-10-1. 패드가 닿아 있으면 이어졌다고 볼 존 층을 돌려주는 함수. 안쪽 면이 있으면 안쪽 층만: 바깥층 붓기는 배선 뒤 조각나 핀이 고립됨
    return {l for l in lays if l.startswith("In")} or lays


def fan_dirs(p, body):
    # 2-11. 8방향을 몸체 바깥쪽(몸체 중심 → 패드)과의 각도 차가 작은 순으로 돌려주는 함수 (패드가 중심이면 DIRS8 순서)
    if math.dist(p, body) < EPS:
        return list(DIRS8)
    a0 = math.atan2(p[1] - body[1], p[0] - body[0])
    return sorted(DIRS8, key=lambda u: abs((math.atan2(u[1], u[0]) - a0 + math.pi) % (2 * math.pi) - math.pi))


def fan_spots(p, half, body, inward=False):
    # 2-12. 패드 중심 p 에서 45° 배수 방향으로 패드 가장자리 + FAN_LENS 만큼 나간 비아 후보 위치를 시도 순서대로 돌려주는 함수
    #       바깥쪽 3방향(짧은 것부터) → 옆 2방향 → 안쪽 3방향. inward 면 안쪽 3방향을 먼저. 가장자리 거리는 패드 외접 사각형(half) 기준
    dirs, out = fan_dirs(p, body), []
    for grp in ((dirs[5:], dirs[:3], dirs[3:5]) if inward else (dirs[:3], dirs[3:5], dirs[5:])):
        for L in FAN_LENS:
            for ux, uy in grp:
                n = math.hypot(ux, uy)
                ext = min(half[0] * n / abs(ux) if ux else math.inf, half[1] * n / abs(uy) if uy else math.inf)
                k = round((ext + L) / n, 4)         # 축 방향 이동량. 두 축에 같은 값을 더해 45° 를 정확히 유지
                out.append((round(p[0] + ux * k, 4), round(p[1] + uy * k, 4)))
    return out


def fan_legs(p, half, body, inward=False):
    # 2-12-1. 비아까지 가는 선 후보 [(점, ...)] 를 시도 순서대로 돌려주는 함수: 곧은 선(fan_spots), 좁은 패드는 끝을 45° 꺾어 비아를 옆으로 비킨 선도
    #         (0.5mm 간격으로 붙은 전원/GND 핀 쌍은 곧은 선만으로는 비아 두 개가 간격에 걸려 한쪽이 늘 실패함)
    out = [(p, v) for v in fan_spots(p, half, body, inward)]
    if not inward:
        return out
    ux, uy = next(d for d in fan_dirs(p, body) if not (d[0] and d[1]) and (d[0] if half[0] > half[1] else d[1]))
    for sg in (-1, 1):  # 안쪽 먼저
        for L in FAN_LENS:
            k = max(half) + L - FAN_SIDE
            if k < max(half):
                continue
            knee = (round(p[0] + sg * ux * k, 4), round(p[1] + sg * uy * k, 4))
            for t in (1, -1):
                out.append((p, knee, (round(knee[0] + FAN_SIDE * (sg * ux or t), 4), round(knee[1] + FAN_SIDE * (sg * uy or t), 4))))
    return out


def fan_all(fans, blocked_board, clr_of, via):
    # 2-13. 존 넷 SMD 패드마다 짧은 45° 선 끝에 비아 하나를 두어 면 층까지 잇는 (routes, vias, 실패 목록)을 돌려주는 함수
    #       fans = [(넷, 폭, [패드...])], 패드 = (이름, (x, y), 층 집합, (반폭, 반높이), 몸체 중심, SMD 여부), 덩어리마다 하나
    #       덩어리 안 패드를 차례로 시도해 하나가 성공하면 끝. 큰 패드(짧은 변 ≥ FAN_IN_PAD × 비아 지름)는 패드 안 비아를 먼저 시도
    #       비아 자리는 그 넷의 면 안이어야 함 (via["plane"], 안쪽 면을 넷 둘로 나눈 보드에서 면 밖 비아는 아무 데도 안 이어짐)
    #       선 폭은 넷 폭과 패드 짧은 변 중 작은 값 (0.4mm 피치 QFN 전원 핀에 넷 폭 0.4 를 쓰면 옆 핀과 간격이 안 나옴)
    routes, vias, placed, fails = [], [], [], []
    for net, w0, pads in fans:
        d, drill = via["size"](net)
        got = None
        for name, xy, lays, half, body, _ in pads:
            lay = next(iter(lays))
            w = round(min(w0, 2 * min(half)), 4)
            blocked, free = checkers(net, w, blocked_board, clr_of, via, placed, vias)
            via_ok = lambda v: free(v) and via.get("plane", lambda n, q: True)(net, v)
            if 2 * min(half) >= FAN_IN_PAD * d and via_ok(xy):
                got = (None, (xy,), w)
                break
            # 비아보다 좁은 패드(촘촘한 IC 핀)는 몸체 안쪽부터: 바깥쪽은 신호 핀이 빠져나갈 자리
            for leg in fan_legs(xy, half, body, 2 * min(half) < d):
                if via_ok(leg[-1]) and not any(blocked(lay, a, b) for a, b in zip(leg, leg[1:])):
                    got = (lay, leg, w)
                    break
            if got:
                break
        if not got:
            fails.append((net, ",".join(p[0] for p in pads), "둘 곳 없음"))
            continue
        lay, leg, w = got
        v = leg[-1]
        if lay:
            routes.append({"net": net, "layer": lay, "width": w, "pts": [list(p) for p in leg]})
            placed += [("seg", net, lay, a, b, w) for a, b in zip(leg, leg[1:])]
        vias.append({"net": net, "x": v[0], "y": v[1], "d": d, "drill": drill})
        placed.append(("via", net, None, v, None, d))
    return routes, vias, fails


# 3. 자체 점검
def selftest():
    # 0.5mm 간격으로 붙은 전원/GND 핀: 곧은 선만으로는 한쪽이 실패, 꺾은 후보가 있으면 둘 다 놓이고 각도 규칙도 지킴 (몸체 안쪽만 열려 있음)
    pin = lambda n, y: (n, 0.3, [("U1." + n, (0.0, y), {"F.Cu"}, (0.8, 0.15), (5.0, 0.0), True)])
    fr, fv, ff = fan_all([pin("VDD", 0.0), pin("GND", 0.5)], lambda net, lay, w, a, b: min(a[0], b[0]) < -0.01 or (a[0] < 0.8 and a[1] != b[1]), lambda n: 0.15,
                         {"layers": ["F.Cu"], "size": lambda n: (0.6, 0.3), "h2h": 0.25, "blocked": lambda n, v, d, dr: v[0] < 0})
    assert not ff and len(fv) == 2 and not angle_check({"routes": fr}) and math.dist(*[(v["x"], v["y"]) for v in fv]) >= 0.75, (fr, fv, ff)
    side = lambda n, y: ("seg", n, "F.Cu", (152.32, y), (153.3, y), 0.3)
    assert not plan_gaps([side("A", 134.5), side("B", 135.0)], lambda n: 0.2) and plan_gaps([side("A", 134.5), side("B", 134.99)], lambda n: 0.2)
    dru = '(rule "a"\n\t(constraint hole_to_hole (min %smm))\n\t(condition "%s"))'
    assert pad_hole_gap(dru % ("0.45", "A.Type == 'Pad' || B.Type == 'Pad'")) == 0.45 and pad_hole_gap(dru % ("0.6", "A.Type == 'Via'")) == 0
    # 줄별 구간 = 칸마다 재어 본 것과 같음 (가로, 대각선, 점)
    for p, q in (((0, 0), (1.03, 0)), ((0.21, 0.4), (-0.79, 1.4)), ((0.5, 0.5), (0.5, 0.5))):
        full = {(i, j) for i in range(-30, 31) for j in range(-30, 31) if pt_seg((i * 0.1, j * 0.1), p, q) < 0.37}
        assert {(i, j) for i, j0, j1 in cell_runs(p, q, 0.37, 0.1) for j in range(j0, j1 + 1)} == full
    def ok45(c):
        return angle_check({"routes": [{"net": "N", "pts": [list(p) for p in c]}]}) == []
    pairs = [((0, 0), (10, 3)), ((0, 0), (-3, 10)), ((5, 5), (5, -2)), ((0, 0), (4, 4)), ((1, 1), (-6, 1)), ((0, 0), (2.5, -7.25))]
    for a, b in pairs:
        cs = candidates(a, b)
        assert cs, (a, b)
        for c in cs:
            assert c[0] == a and c[-1] == b, c
            assert ok45(c), c                                                  # 45° 배수, 꺾임 ≤45°
            assert all(math.dist(p, q) > EPS for p, q in zip(c, c[1:])), c     # 길이 0 세그먼트 없음
    assert candidates((0, 0), (10, 0))[0] == [(0, 0), (10, 0)]                # 직선이 맞으면 직선 먼저
    assert len(candidates((0, 0), (10, 4))[0]) == 3                           # 한 번 꺾임
    # 장애물: (5, 0) 에 반지름 1 원 → 직선 대신 우회 후보를 고름
    blk = lambda p, q: seg_seg(p, q, (5, 0), (5, 0)) < 1
    c = first_free((0, 0), (10, 0), blk)
    assert c and len(c) == 4 and ok45(c) and not any(blk(p, q) for p, q in zip(c, c[1:])), c
    assert first_free((0, 0), (10, 0), lambda p, q: True) is None
    # 패드 열 사이: 끝점 양옆(x=±1)이 막혀 있으면 위나 아래로 먼저 빠져나오는 탈출 조합을 고름
    wall = [((-1, -0.6), (-1, 0.6)), ((1, -0.6), (1, 0.6)), ((9, -0.6), (9, 0.6)), ((11, -0.6), (11, 0.6))]
    blk = lambda p, q: any(seg_seg(p, q, w1, w2) < 0.3 for w1, w2 in wall)
    c = first_free((0, 0), (10, 0), blk)
    assert c and ok45(c) and not any(blk(p, q) for p, q in zip(c, c[1:])) and abs(c[1][0]) < EPS, c
    assert all(ok45(c) and c[0] == (0, 0) and c[-1] == (3, 7) for c in escaped((0, 0), (3, 7)))
    # 계획끼리 간격: 먼저 그린 짧은 A 넷 직선을 가로지르는 B 넷은 비켜 감
    pad = lambda n, x, y: (n, (x, y), {"F.Cu"})
    conns = [("A", 0.2, pad("U1.1", 0, 0), pad("U2.1", 1, 0)), ("B", 0.2, pad("U1.2", 0.5, -3), pad("U2.2", 0.5, 3))]
    rs, vs, fl = route_all(conns, lambda *a: False, lambda n: 0.15)
    assert not fl and not vs and len(rs) == 2 and rs[0]["pts"] == [[0, 0], [1, 0]] and len(rs[1]["pts"]) > 2, (rs, fl)
    assert ok45(rs[1]["pts"])
    fb = [("A", 0.2, pad("U1.1", 0, 0), ("J1.1", (3, 0), {"B.Cu"}))]
    rs, vs, fl = route_all(fb, lambda *a: False, lambda n: 0.15)
    assert not rs and fl[0][3] == "공통 구리 층 없음"
    # 비아 1개: F.Cu 패드 → B.Cu 패드는 비아를 두고 층을 바꿈. 구간 2개, 비아 크기는 via["size"]
    vd = {"layers": ["F.Cu", "B.Cu"], "size": lambda n: (0.6, 0.3), "h2h": 0.25, "blocked": lambda *a: False}
    rs, vs, fl = route_all(fb, lambda *a: False, lambda n: 0.15, via=vd)
    assert not fl and [r["layer"] for r in rs] == ["F.Cu", "B.Cu"] and len(vs) == 1, (rs, vs, fl)
    assert rs[0]["pts"][-1] == rs[1]["pts"][0] == [vs[0]["x"], vs[0]["y"]] and vs[0]["d"] == 0.6 and vs[0]["drill"] == 0.3
    assert route_all(fb, lambda *a: False, lambda n: 0.15, force="F.Cu", via=vd)[1] == []      # --layer 면 비아 안 씀
    # 비아 금지: 둘 곳이 없으면 실패로 남김
    rs, vs, fl = route_all(fb, lambda *a: False, lambda n: 0.15, via=dict(vd, blocked=lambda *a: True))
    assert not rs and not vs and fl
    # 비아 2개: 둘 다 F.Cu 인데 F.Cu 의 x=5 세로 벽이 길을 막으면 B.Cu 로 내려갔다 올라옴
    wall = lambda lay, p, q: lay == "F.Cu" and seg_seg(p, q, (5, -50), (5, 50)) < 0.5
    rs, vs, fl = route_all([("A", 0.2, pad("U1.1", 0, 0), pad("U2.1", 10, 0))], lambda n, lay, w, p, q: wall(lay, p, q),
                           lambda n: 0.15, via=vd)
    assert not fl and [r["layer"] for r in rs] == ["F.Cu", "B.Cu", "F.Cu"] and len(vs) == 2, (rs, vs, fl)
    assert all(ok45(r["pts"]) for r in rs) and math.dist(*[(v["x"], v["y"]) for v in vs]) >= 0.3 + 0.25
    got = via_route((0, 0), {"F.Cu"}, (10, 0), {"F.Cu"}, ["F.Cu", "B.Cu"], lambda v: True, wall)
    assert got and len(got[1]) == 2 and not any(wall(l, p, q) for l, c in got[0] for p, q in zip(c, c[1:]))
    # 관통 패드(두 층)는 비아 없이 층만 바꿈: B.Cu 경로가 열려 있으면 그대로 B.Cu
    th = [("A", 0.2, ("J2.1", (0, 0), {"F.Cu", "B.Cu"}), ("J3.1", (10, 0), {"F.Cu", "B.Cu"}))]
    rs, vs, fl = route_all(th, lambda n, lay, w, p, q: wall(lay, p, q), lambda n: 0.15, via=vd)
    assert not vs and [r["layer"] for r in rs] == ["B.Cu"], (rs, vs)
    # 면 층: 4층 관통 패드끼리, F.Cu·B.Cu 가 막히면 예전에는 In1.Cu 에 그렸지만 면 층이면 안 씀
    v4 = dict(vd, layers=["F.Cu", "B.Cu", "In1.Cu", "In2.Cu"])
    cu4 = {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}
    th4 = [("A", 0.2, ("J2.1", (0, 0), cu4), ("J3.1", (10, 0), cu4))]
    wall2 = lambda n, lay, w, p, q: lay in ("F.Cu", "B.Cu") and seg_seg(p, q, (5, -50), (5, 50)) < 0.5
    rs, vs, fl = route_all(th4, wall2, lambda n: 0.15, via=v4)
    assert [r["layer"] for r in rs] == ["In1.Cu"], rs                                    # 면 정보 없으면 안쪽 층 사용
    planes = frozenset({"In1.Cu", "In2.Cu"})
    rs, vs, fl = route_all(th4, wall2, lambda n: 0.15, via=v4, avoid=planes)
    assert not rs and not vs and fl, (rs, vs)                                            # 면 층은 경로·비아 구간 모두 제외
    rs, vs, fl = route_all(th4, wall2, lambda n: 0.15, force="In1.Cu", via=v4, avoid=planes)
    assert [r["layer"] for r in rs] == ["In1.Cu"] and not fl, rs                         # --layer 로 준 층은 허용
    # 비아 2개 가운데 구간: F.Cu 만 막히면 B.Cu 로, 면 층 In1.Cu 는 가운데 구간에도 안 씀
    wf = lambda n, lay, w, p, q: wall(lay, p, q)
    rs, vs, fl = route_all([("A", 0.2, pad("U1.1", 0, 0), pad("U2.1", 10, 0))], wf, lambda n: 0.15,
                           via=dict(vd, layers=["F.Cu", "In1.Cu", "B.Cu"]), avoid=frozenset({"In1.Cu"}))
    assert [r["layer"] for r in rs] == ["F.Cu", "B.Cu", "F.Cu"] and len(vs) == 2, rs
    fl = route_all([("A", 0.2, ("T", (0, 0), {"In1.Cu"}), pad("U2.1", 3, 0))], wf, lambda n: 0.15, via=vd, avoid=planes)[2]
    assert fl and fl[0][3] == "면 층 말고 쓸 구리 층 없음", fl
    # 팬아웃 대상 판정: 존 층(In1.Cu)에 없는 SMD 패드만, 관통 패드·존 층 패드·비아가 붙은 덩어리는 제외, 큰 패드 먼저
    fp = lambda n, lay, h=(0.3, 0.3), smd=True: (n, (0, 0), {lay}, h, (0, 0), smd)
    assert [p[0] for p in fan_pads([fp("C1.2", "F.Cu"), fp("U1.9", "F.Cu", (1, 1))], {"In1.Cu"}, False)] == ["U1.9", "C1.2"]
    assert fan_pads([fp("C1.2", "F.Cu")], {"F.Cu"}, False) == []                       # 같은 층 존이 이어 줌
    assert fan_pads([fp("C1.2", "F.Cu"), fp("J1.1", "F.Cu", smd=False)], {"In1.Cu"}, False) == []
    assert fan_pads([fp("C1.2", "F.Cu")], {"In1.Cu"}, True) == []                      # 이미 비아로 면에 닿음
    # 방향 후보: 바깥쪽(몸체 중심 → 패드) 3방향 먼저, 모든 비아 후보는 패드 중심에서 45° 배수이고 가장자리 밖
    assert set(fan_dirs((1, 0), (0, 0))[:3]) == {(1, 0), (1, 1), (1, -1)} and fan_dirs((0, 0), (0, 0)) == list(DIRS8)
    ss = fan_spots((1.0, 0.5), (0.4, 0.3), (0, 0.5))
    assert len(ss) == 8 * len(FAN_LENS) and ss[0] == (1.0 + 0.4 + FAN_LENS[0], 0.5), ss[0]
    assert all(ok45([(1.0, 0.5), v]) for v in ss)
    assert all(max(abs(v[0] - 1.0) - 0.4, abs(v[1] - 0.5) - 0.3) > 0.4 for v in ss)        # 패드 사각형 밖
    # 팬아웃: 바깥쪽(+x)이 막히면 다른 방향으로, 경로 1개 + 비아 1개. 모두 막히면 실패 목록
    fan = [("GND", 0.2, [("C1.2", (1.0, 0.0), {"F.Cu"}, (0.3, 0.3), (0.0, 0.0), True)])]
    rs, vs, fl = fan_all(fan, lambda *a: False, lambda n: 0.15, vd)
    assert not fl and len(rs) == 1 and len(vs) == 1 and rs[0]["pts"] == [[1.0, 0.0], [1.9, 0.0]], (rs, vs)
    east = lambda n, lay, w, p, q: q[0] > p[0] + EPS
    rs, vs, fl = fan_all(fan, east, lambda n: 0.15, vd)
    assert not fl and rs[0]["pts"][1][0] <= 1.0 and ok45(rs[0]["pts"]), rs
    assert [v["x"] < 0.5 for v in fan_all(fan, lambda *a: False, lambda n: 0.15, dict(vd, plane=lambda n, q: q[0] < 0.5))[1]] == [True]
    assert len(fan_all(fan, lambda *a: False, lambda n: 0.15, dict(vd, plane=lambda n, q: False))[2]) == len(fan)
    rs, vs, fl = fan_all(fan, lambda *a: True, lambda n: 0.15, vd)
    assert not rs and not vs and fl[0][1] == "C1.2", fl
    rs, vs, fl = fan_all([("GND", 0.2, [("U1.9", (0.0, 0.0), {"F.Cu"}, (1.0, 1.0), (0.0, 0.0), True)])],
                         lambda *a: True, lambda n: 0.15, vd)
    assert not rs and len(vs) == 1 and (vs[0]["x"], vs[0]["y"]) == (0.0, 0.0), vs          # 큰 패드(2.0mm ≥ 3 × 0.6)는 패드 안 비아
    rs, vs, fl = fan_all([("GND", 0.2, [("Y1.2", (0.0, 0.0), {"F.Cu"}, (0.7, 0.6), (0.0, 0.0), True)])],
                         lambda *a: True, lambda n: 0.15, vd)
    assert not vs and fl, vs                                                                 # 크리스털 패드 1.2mm 에는 패드 안 비아 안 둠
    rs, vs, fl = fan_all([("+3V3", 0.4, [("U1.1", (1.0, 0.0), {"F.Cu"}, (0.4, 0.1), (0.0, 0.0), True)])],
                         lambda *a: False, lambda n: 0.15, vd)
    assert rs[0]["width"] == 0.2, rs                                                         # 좁은 QFN 핀은 넷 폭 대신 패드 폭
    assert vs[0]["x"] < 1.0, vs                                                              # 비아보다 좁은 핀은 몸체 안쪽(-x)에 비아
    # 다른 끝점으로 잇기: B-C 가 막혀도 B 와 이어진 A 에서 C 로 감. 이어진 것이 없으면 그대로 실패
    abc = [("V", 0.2, pad("U1.1", 0, 0), pad("U1.2", 1, 0)), ("V", 0.3, pad("U1.2", 1, 0), pad("C1.1", 0, 4))]
    noend = lambda n, lay, w, p, q: w == 0.3 and any(math.dist(e, (1, 0)) < 0.1 for e in (p, q))  # 둘째 연결만 U1.2 에서 못 나옴
    rs, vs, fl = route_all(abc, noend, lambda n: 0.15, ripup=())
    assert not fl and [r["pts"][0] for r in rs] == [[0, 0], [0, 0]], (rs, fl)
    assert len(route_all(abc[1:], noend, lambda n: 0.15, ripup=())[2]) == 1
    assert plane_layers({"F.Cu", "In1.Cu", "B.Cu"}) == {"In1.Cu"} and plane_layers({"F.Cu", "B.Cu"}) == {"F.Cu", "B.Cu"}
    # 비아 자리가 없는 팬아웃: 면에 닿은 옆 패드까지 트랙으로 잇고, 그 길도 막히면 실패 목록에 그대로
    two = fan + [("GND", 0.2, [("C2.2", (3.9, 0.0), {"F.Cu"}, (0.3, 0.3), (4.9, 0.0), True)])]
    novia = dict(vd, blocked=lambda n, p, d, h: p[0] > 1.1)
    for wall1, want in ((lambda *a: False, 0), (lambda n, lay, w, p, q: max(p[0], q[0]) > 2, 1)):
        rs, vs, fl = fan_all(two, wall1, lambda n: 0.15, novia)
        assert len(vs) == 1 and [f[1] for f in fl] == ["C2.2"], (vs, fl)
        rs, vs, bad = route_all([], wall1, lambda n: 0.15, via=novia, pre=(rs, vs), fans=two, ffails=fl)
        assert not bad and len(fl) == want and len(vs) == 1 and len(rs) == 2 - want, (rs, fl)
    # 비아 자리가 없는 같은 넷 팬아웃이 둘이어도 겹침 조정이 옆 패드로 이음
    three = two + [("GND", 0.2, [("C3.2", (3.9, 0.8), {"F.Cu"}, (0.3, 0.3), (4.9, 0.8), True)])]
    rs, vs, bad = route_all([], lambda *a: False, lambda n: 0.15, via=novia, maze=lambda *a, **k: None, stats={}, nego=Nego(lambda n: 0.15, ["F.Cu", "B.Cu"]), fans=three)
    assert not bad and len(vs) == 1 and len(rs) == 3, (rs, vs, bad)
    # 계단 정리: 0.1mm 계단은 대각선 하나로, 가운데가 막히면 그 구간은 그대로, 양 끝점은 그대로
    stair = [(0.0, 0.0)] + [(0.1 * k, 0.1 * (k + (k % 2))) for k in range(1, 20)] + [(2.0, 2.0)]
    assert smooth(stair, lambda p, q: False) == [(0.0, 0.0), (2.0, 2.0)]
    zz = [(0, 0), (1, 0), (2, 1), (3, 1), (4, 1)]
    wall = lambda p, q: seg_seg(p, q, (2, -1), (2, 0.5)) < 0.1                         # (2, 0.5) 아래를 막음
    sm = smooth(zz, wall)
    assert sm[0] == (0, 0) and sm[-1] == (4, 1) and ok45(sm) and not any(wall(p, q) for p, q in zip(sm, sm[1:])), sm
    assert unmsys("C:/Program Files/Git/D10|/DTR") == "/D10|/DTR" and unmsys("E:/Git/D10") == "/D10" and unmsys("/D10") == "/D10" and unmsys("GND") == "GND"
    assert CLOCK_NETS.search("/XTAL1") and CLOCK_NETS.search("/SWCLK") and not CLOCK_NETS.search("/PA1")  # 비아 없는 경로를 먼저 찾는 넷
    # 팬아웃 뒤 연결: pre 항목은 장애물이자 결과 앞부분
    rs2, vs2, fl = route_all([("A", 0.2, pad("U1.1", 1.9, -2), pad("U2.1", 1.9, 2))], lambda *a: False, lambda n: 0.15,
                             pre=fan_all(fan, lambda *a: False, lambda n: 0.15, vd)[:2])
    assert rs2[0]["net"] == "GND" and len(rs2) == 2 and len(rs2[1]["pts"]) > 2 and vs2[0]["net"] == "GND", rs2
    # 격자 탐색: x=5 세로 벽(반폭 0.3)에 y 7.4~8.6 틈 하나. 패턴 후보는 못 지나가고 격자 탐색은 틈으로 감
    gap = [((5, -20), (5, 7.4)), ((5, 8.6), (5, 20))]
    wall_hit = lambda lay, p, q, on=("F.Cu",): lay in on and any(seg_seg(p, q, w1, w2) < 0.3 for w1, w2 in gap)
    mstub = lambda hit: lambda lay, p, q: [c for c in candidates(p, q) if not any(hit(lay, s, t) for s, t in zip(c, c[1:]))][:3]
    mfree = lambda lay, i, j: not wall_hit(lay, (i * MAZE_PITCH, j * MAZE_PITCH), (i * MAZE_PITCH, j * MAZE_PITCH))
    assert first_free((0, 0), (10, 0), lambda p, q: wall_hit("F.Cu", p, q)) is None
    got = maze_route((0, 0), {"F.Cu"}, (10, 0), {"F.Cu"}, ["F.Cu"], mfree, None, mstub(wall_hit), margin=10.0, hw=1.0)
    assert got and len(got[0]) == 1 and not got[1], got
    mp = got[0][0][1]
    assert mp[0] == (0, 0) and mp[-1] == (10, 0) and ok45(mp), mp                        # 끝점 정확, 45° 배수, 꺾임 ≤45°
    assert not any(wall_hit("F.Cu", p, q) for p, q in zip(mp, mp[1:])), mp
    assert maze_route((0, 0), {"F.Cu"}, (10, 0), {"F.Cu"}, ["F.Cu"], lambda *a: False, None, mstub(wall_hit)) is None   # 전부 막힘
    # 벽이 틈 없이 길을 막으면 못 찾고, F.Cu 만 막힌 벽이면 비아 하나로 B.Cu 로 넘어감 (F.Cu 패드 → B.Cu 패드)
    full = lambda lay, p, q: lay == "F.Cu" and seg_seg(p, q, (5, -20), (5, 20)) < 0.3
    ffree = lambda lay, i, j: not full(lay, (i * MAZE_PITCH, j * MAZE_PITCH), (i * MAZE_PITCH, j * MAZE_PITCH))
    assert maze_route((0, 0), {"F.Cu"}, (10, 0), {"F.Cu"}, ["F.Cu"], ffree, None, mstub(full), margin=2.0) is None
    got = maze_route((0, 0), {"F.Cu"}, (10, 0), {"B.Cu"}, ["F.Cu", "B.Cu"], ffree, lambda v: True, mstub(full), margin=2.0)
    assert got and [l for l, _ in got[0]] == ["F.Cu", "B.Cu"] and len(got[1]) == 1, got
    assert all(ok45(c) and not any(full(l, p, q) for p, q in zip(c, c[1:])) for l, c in got[0])
    assert got[0][0][1][-1] == got[0][1][1][0] == got[1][0] and got[0][1][1][-1] == (10, 0)
    # route_all 연결: 격자 탐색 결과는 정확한 검사(blocked)를 다시 통과해야 채택. 검사에서 걸리면 실패로 남김
    mz = lambda net, w, a, la, b, lb, ml, vok, blk, placed, soft=None: maze_route(a, la, b, lb, ml, mfree, vok, mstub(lambda l, p, q: blk(l, p, q)), margin=10.0, hw=1.0)
    ra = ("A", 0.2, pad("U1.1", 0, 0), pad("U2.1", 10, 0))
    wb = lambda n, lay, w, p, q: wall_hit(lay, p, q)
    st = {}
    rs, vs, fl = route_all([ra], wb, lambda n: 0.15, maze=mz, stats=st)
    assert not fl and not vs and len(rs) == 1 and ok45(rs[0]["pts"]) and st == {"maze": 1}, (rs, fl, st)
    rs, vs, fl = route_all([ra], wb, lambda n: 0.15)
    assert fl and not rs, rs                                                              # --no-maze 와 같음
    lie = lambda net, w, a, la, b, lb, ml, vok, blk, placed, soft=None: ([("F.Cu", [a, b])], [])      # 벽을 지나는 엉터리 결과
    rs, vs, fl = route_all([ra], wb, lambda n: 0.15, maze=lie, stats={})
    assert fl and not rs, (rs, fl)
    # 뜯어 다시 그리기: 짧은 A 직선이 먼저 서면 양옆 벽 때문에 B 가 못 지나감. B 를 먼저 세우고 A 를 B 끝 너머로 돌리면 둘 다 됨
    walls = [((-0.35, -50), (-0.35, 50)), ((2.85, -50), (2.85, 50))]
    wb2 = lambda n, lay, w, p, q: any(seg_seg(p, q, w1, w2) < 0.3 for w1, w2 in walls)
    ab = [("A", 0.2, pad("U1.1", 0, 0), pad("U2.1", 2.5, 0)), ("B", 0.2, pad("U3.1", 1.25, -1.4), pad("U4.1", 1.25, 1.4))]
    assert [f[0] for f in route_all(ab, wb2, lambda n: 0.15, ripup=())[2]] == ["B"]
    rs, vs, fl = route_all(ab, wb2, lambda n: 0.15, ripup=(2, 4, 6))
    assert not fl and [r["net"] for r in rs] == ["B", "A"] and rs[0]["pts"] == [[1.25, -1.4], [1.25, 1.4]] and ok45(rs[1]["pts"]), (rs, fl)
    assert not plan_gaps(plan_items(rs, vs), lambda n: 0.15) and not any(wb2(0, 0, 0, p, q) for r in rs for p, q in zip(r["pts"], r["pts"][1:]))
    # 폭 우선순위: --width → widths(이름 → 정규식) → 넷클래스
    ws ={"VBAT": 0.5, "/SDA|/SCL": 0.2}
    assert net_width("VBAT", 0.3, ws, 0.25) == 0.3 and net_width("VBAT", None, ws, 0.25) == 0.5
    assert net_width("/SCL", None, ws, 0.25) == 0.2 and net_width("GND", None, ws, 0.25) == 0.25
    # 기존 트랙에서 잇기: 트랙 선분이 있는 덩어리는 선분 위 가장 가까운 점에서 시작 (패드 중심보다 짧음)
    g = [[pad("A", 0, 0)], [pad("B", 10, 8), ("트랙", (10, 8), {"F.Cu"}, ((10, 8), (10, -8)))]]
    e = mst(g)
    assert len(e) == 1 and e[0][1][1] == (10.0, 0.0) and e[0][1][0] == "트랙", e
    g = [[pad("A", 0, 0)], [("트랙", (1, 0), {"B.Cu"}), pad("B", 5, 0)]]
    assert mst(g)[0][1][0] == "트랙" and mst(g, same_layer=True)[0][1][0] == "B"           # 비아 없으면 같은 층 쌍 먼저
    assert mst([[pad("A", 0, 0)], [("트랙", (1, 0), {"B.Cu"})]], same_layer=True)[0][1][0] == "트랙"
    assert near(("트랙", (0, 0), set(), ((0, 0), (1, 0))), ("트랙", (2, 0), set(), ((2, 0), (3, 0)))) is None
    assert foot((5, 5), (0, 0), (10, 0)) == (5, 0) and foot((-3, 1), (0, 0), (10, 0)) == (0, 0)
    # 차동쌍 이름
    d = diff_nets(["/USB_D+", "/USB_D-", "+5V", "/ETH_TX_P", "/ETH_TX_N", "USB_DP", "USB_DN", "/LED", "/RX+"])
    assert d == {"/USB_D+", "/USB_D-", "/ETH_TX_P", "/ETH_TX_N", "USB_DP", "USB_DN"}, d
    # 최소 신장 트리: 세 덩어리 → 연결 2개, 가까운 쌍끼리
    g = [[pad("A", 0, 0)], [pad("B", 10, 0)], [pad("C", 1, 0), pad("D", 9, 0)]]
    e = mst(g)
    assert len(e) == 2 and {(p[0], q[0]) for p, q in e} == {("A", "C"), ("D", "B")}, e
    assert layer_order({"F.Cu", "B.Cu"}, {"F.Cu", "B.Cu", "In1.Cu"}, None) == ["F.Cu", "B.Cu"]
    assert layer_order({"F.Cu"}, {"F.Cu"}, "B.Cu") == []
    import random   # plan_hit 칸 색인 결과가 전부 훑기와 같은지
    rnd = random.Random(1)
    rp = lambda: (round(rnd.uniform(0, 20), 2), round(rnd.uniform(0, 20), 2))
    many = [("seg", "N%d" % (k % 7), rnd.choice(("F.Cu", "B.Cu")), rp(), rp(), 0.2) if k % 3 else ("via", "N%d" % (k % 7), None, rp(), None, 0.6)
            for k in range(PH_MIN + 40)]
    for k in range(200):
        it = ("seg", "N%d" % (k % 9), "F.Cu", rp(), rp(), 0.2) if k % 2 else ("via", "N%d" % (k % 9), None, rp(), None, 0.6)
        assert plan_hit(it, many, lambda n: 0.15) == any(plan_gaps([it, o], lambda n: 0.15) for o in many if o[1] != it[1]), it
    # 3-9. 겹침 조정: 둘 다 짧은 길(y=0)을 고르면 겹치므로 비용이 오르며 하나가 옆길로 비킴, 경로를 빼면 점유표가 빔
    ng, clr = Nego(lambda n: 0.15, ["F.Cu"]), lambda n: 0.15

    def lane(k, n):
        net = "AB"[k]
        leg = ng.costs(net, 0.2, 0.15, 0.6, ["F.Cu"])[1]
        cand = [[[0, 0], [3, 0]], [[0, 0.5 + k], [3, 0.5 + k]]]
        pts = min(cand, key=lambda c: 3 + c[0][1] + leg("F.Cu", c))
        return [{"net": net, "layer": "F.Cu", "width": 0.2, "pts": pts}], [], True
    assert clashes({0: plan_items(lane(0, 0)[0], []), 1: plan_items(lane(1, 0)[0], [])}, clr) == {0: {1}, 1: {0}}
    got, bad = negotiate([0, 1], lane, ng, clr)
    assert not bad and len({g[0][0]["pts"][0][1] for g in got.values()}) == 2, (got, bad)
    ng.put(0, [])
    ng.put(1, [])
    assert not any(e for m in ng.maps.values() for e in m.values())
    assert unknown_opts(["r", "b.kicad_pcb", "--boxx", "1", "--nets", "--x", "--no-vias"]) == ["--boxx"]
    print("selftest 통과")


# 4. 닫힌 보드(pcbnew)에서 연결 목록과 장애물 만들기
def arg(argv, name, default=None):
    if name not in argv:
        return default
    i = argv.index(name)
    if i + 1 >= len(argv):
        die("%s 뒤에 값이 필요함" % name)
    return argv[i + 1]


def unmsys(s):
    # 2-14. Git Bash 가 / 로 시작하는 인자를 Windows 경로로 바꾼 값(C:/Program Files/Git/D10|/DTR)을 원래 넷 이름 정규식으로 되돌리는 함수
    return re.sub(r"^[A-Za-z]:/(?:[^|()]*?/)?Git(?=/)", "", s, flags=re.I)


def pad_hole_gap(dru):
    # 2-14-1. .kicad_dru 글에서 패드 구멍에 거는 구멍 간격 규칙(new-board.md 1단계의 JLC 규칙)의 최소값 [mm]. 없으면 0
    return max([float(m) for m, cond in re.findall(r"\(constraint\s+hole_to_hole\s+\(min\s+([\d.]+)mm\)\)\s*\(condition\s+\"([^\"]*)\"", dru) if "'Pad'" in cond] or [0])


def placement_runs(path, fps):
    # 2-15. 보드 폴더의 .routegen-runs.json 에 보드 상태(배치, 트랙, 비아, 옵션)별 실행 횟수를 더하고 이번 횟수를 돌려주는 함수. 기록 못 하면 0
    key = hashlib.sha1(repr(fps).encode()).hexdigest()[:16]
    f = os.path.join(os.path.dirname(os.path.abspath(path)), ".routegen-runs.json")
    try:
        d = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
        d[key] = d.get(key, 0) + 1
        json.dump(d, open(f, "w", encoding="utf-8"))
        return d[key]
    except (OSError, ValueError, AttributeError):
        return 0


VALUED = ("--out", "--nets", "--skip", "--layer", "--width", "--widths", "--box")  # 뒤에 값이 오는 옵션
FLAGS = ("--no-vias", "--no-fanout", "--no-maze", "--no-stitch")


def unknown_opts(argv):  # 모르는 옵션 목록 (무시하면 준 사람은 적용된 줄 앎. 옵션 값은 건너뜀)
    return [a for i, a in enumerate(argv) if a.startswith("--") and a not in VALUED + FLAGS and argv[i - 1] not in VALUED]


def run(argv):
    path = argv[1]
    bad = unknown_opts(argv)
    if bad:
        die("모르는 옵션: %s (쓸 수 있는 것: %s)" % (", ".join(bad), " ".join(VALUED + FLAGS)))
    out = arg(argv, "--out") or os.path.join(os.path.dirname(os.path.abspath(path)), "plan.json")
    try:
        regs = {}
        for k in ("--nets", "--skip"):
            if k in argv:
                v = unmsys(arg(argv, k))
                if v != arg(argv, k):
                    print("%s 값이 Git Bash 경로로 바뀌어 있어 되돌림: %s → %s (MSYS_NO_PATHCONV=1 을 앞에 붙이면 안 바뀜)" % (k, arg(argv, k), v))
                regs[k] = re.compile(v)
        only, skip = regs.get("--nets"), regs.get("--skip")
        width = float(arg(argv, "--width")) if "--width" in argv else None
        box = [float(v) for v in arg(argv, "--box").split(",")] if "--box" in argv else None
        if box and len(box) != 4:
            die("--box 는 x0,y0,x1,y1 [mm]")
    except (re.error, ValueError) as e:
        die("인자 오류: %s" % e)
    widths = {}
    if "--widths" in argv:
        try:
            widths = json.load(open(arg(argv, "--widths"), encoding="utf-8"))
            widths = widths.get("widths", widths)                 # plan.json 이면 그 안의 widths 표
            [float(v) for v in widths.values()]
        except (OSError, ValueError, AttributeError, TypeError) as e:
            die("--widths 를 읽지 못함: %s" % e)
    force = arg(argv, "--layer")
    try:
        import pcbnew
    except ImportError:
        die("pcbnew 를 불러오지 못함 (KiCad 내장 python 으로 실행: kpaths.py 의 python 줄)")
    try:
        kpaths.quiet()
        b = pcbnew.LoadBoard(path)
    except Exception as e:
        die("보드를 열지 못함: %s (%s)" % (path, e))
    if b is None:
        die("보드를 열지 못함: %s" % path)
    if force and b.GetLayerID(force) < 0:
        die("층 없음: %s" % force)
    opts = [a for i, a in enumerate(argv[2:]) if a != "--out" and (i == 0 or argv[2:][i - 1] != "--out")]
    runs = placement_runs(path, (sorted((f.GetReference(), f.GetPosition().x, f.GetPosition().y, f.GetOrientationDegrees(), f.IsFlipped())
                                        for f in b.GetFootprints()),
                                 sorted((t.GetNetname(), t.GetLayer(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y)
                                        for t in b.GetTracks()),
                                 sorted((p.GetParentFootprint().GetReference(), p.GetNumber(), p.GetNetname()) for p in b.GetPads()),
                                 sorted((z.GetNetname(), str(list(z.GetLayerSet().Seq())), z.Outline().Area()) for z in b.Zones()), opts))
    if runs >= 2:
        print("같은 보드(배치, 넷, 트랙, 비아, 존)와 같은 옵션으로 %d번째 실행: 결과가 앞과 같음(뜯어 다시 그리기 시간 상한에 걸린 경우만 다를 수 있음). "
              "남은 연결은 plan 의 rip 으로 막는 선을 지우며 손으로 잇거나, 막는 부품을 옮긴 뒤 다시 실행" % runs)
    mm = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
    to = pcbnew.ToMM
    nm = pcbnew.FromMM
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    cu = list(b.GetEnabledLayers().CuStack())

    clr_memo = {}

    def clr_of(n):  # 넷 간격 [mm] (보드 최소 간격과 넷클래스 간격 중 큰 값, route.py 와 같은 계산. 넷별로 한 번만 계산)
        if n not in clr_memo:
            c = max(to(ds.m_MinClearance), to(ns.GetEffectiveNetClass(n).GetClearance()))
            clr_memo[n] = c if c > 0 else 0.15
        return clr_memo[n]

    # 4-1. 대상 넷: 패드 2개 이상, 기본 제외(존 넷·차동쌍) 또는 --nets, 그리고 --skip
    pads = {}
    for p in b.GetPads():
        if p.GetNetname():
            pads.setdefault(p.GetNetname(), []).append(p)
    zone_nets = {z.GetNetname() for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetname()}
    diffs = diff_nets(pads)
    nets, skipped = [], []
    for n in sorted(pads):
        if len(pads[n]) < 2 or (skip and skip.fullmatch(n)):
            continue
        if only:
            if only.fullmatch(n):
                nets.append(n)
        elif n in zone_nets:
            skipped.append("%s(존)" % n)
        elif n in diffs:
            skipped.append("%s(차동쌍)" % n)
        else:
            nets.append(n)

    if only and not nets:
        print("--nets 정규식(전체 일치)에 맞는 넷 없음: %s (넷 이름은 보드와 같이, 예: /SDA)" % only.pattern)

    # 4-2. 연결: 이미 이어진 패드는 한 덩어리, 덩어리 사이 최소 신장 트리
    b.BuildConnectivity()
    conn = b.GetConnectivity()
    name = lambda p: "%s.%s" % (p.GetParentFootprint().GetReference(), p.GetNumber())
    xy = lambda v: (round(to(v.x), 4), round(to(v.y), 4))
    cu_names = {b.GetLayerName(l) for l in cu}
    # 관통 패드의 층 집합에는 꺼진 안쪽 층(In3~In30)도 들어 있어 켜진 구리 층만 남김
    info = lambda p: (name(p), xy(p.GetPosition()), {b.GetLayerName(l) for l in p.GetLayerSet().CuStack()} & cu_names)
    conns = []
    for n in nets:
        rest = {p.m_Uuid.AsString(): p for p in pads[n]}
        groups = []
        while rest:
            first = rest.pop(next(iter(rest)))
            items = conn.GetConnectedItems(first)
            g = [first] + [rest.pop(x.m_Uuid.AsString()) for x in items if x.m_Uuid.AsString() in rest]
            grp = [info(p) for p in g]
            for x in items:                 # 덩어리에 붙은 트랙·비아도 끝점 후보
                if x.Type() == pcbnew.PCB_VIA_T:
                    grp.append(("비아@%s,%s" % xy(x.GetPosition()), xy(x.GetPosition()), cu_names))
                elif x.Type() in (pcbnew.PCB_TRACE_T, pcbnew.PCB_ARC_T):
                    s0, s1, lay = xy(x.GetStart()), xy(x.GetEnd()), {b.GetLayerName(x.GetLayer())}
                    if x.Type() == pcbnew.PCB_TRACE_T:
                        grp.append(("트랙@%s,%s" % s0, s0, lay, (s0, s1)))
                    else:
                        grp += [("트랙@%s,%s" % s0, s0, lay), ("트랙@%s,%s" % s1, s1, lay)]
            groups.append(grp)
        w = net_width(n, width, widths, to(ns.GetEffectiveNetClass(n).GetTrackWidth()))
        conns += [(n, round(w, 4), pa, pb) for pa, pb in mst(groups, "--no-vias" in argv or force)]
    # 4-2-0. 차동쌍 넷은 빼지만, 칩(U, D) 안 같은 넷 패드끼리(USBLC6 1↔6, 3↔4)는 그림: 칩 안은 이어져 있지 않아 보드에서 이어야 하고,
    #        비워 두면 다른 넷(VBUS)이 칩 밑을 먼저 지나가 에이전트가 지우고 다시 그렸음 (사례 3, 2026-12-21)
    for n in ([] if only else sorted(diffs & set(pads))):
        w = round(net_width(n, width, widths, to(ns.GetEffectiveNetClass(n).GetTrackWidth())), 4)
        gid = {}
        for p in pads[n]:
            if p.m_Uuid.AsString() not in gid:
                for x in [p] + list(conn.GetConnectedItems(p)):
                    gid.setdefault(x.m_Uuid.AsString(), p.m_Uuid.AsString())
        by_fp = {}
        for p in pads[n]:
            by_fp.setdefault(p.GetParentFootprint().GetReference(), []).append(p)
        for ref, ps in sorted(by_fp.items()):
            if re.match(r"^[UD]\d", ref) and len({gid[p.m_Uuid.AsString()] for p in ps}) > 1:
                ps.sort(key=lambda p: p.GetNumber())
                conns += [(n, w, info(ps[0]), info(q)) for q in ps[1:] if gid[q.m_Uuid.AsString()] != gid[ps[0].m_Uuid.AsString()]]

    # 4-2-1. 팬아웃 대상: 존 넷(--nets·--skip·차동쌍 규칙 적용)의 덩어리 중 아직 면에 안 닿은 SMD 패드
    zlay = {}
    for z in b.Zones():
        if not z.GetIsRuleArea() and z.GetNetname():
            zlay.setdefault(z.GetNetname(), set()).update(b.GetLayerName(l) for l in z.GetLayerSet().CuStack())
    fan_on = not ("--no-fanout" in argv or "--no-vias" in argv or force)
    # 두 끝이 모두 같은 넷의 안쪽 면 위인 연결은 뺌: 팬아웃 비아가 이미 이어 주고, 덤으로 그린 GND 선은 바깥 층 전력 존을 자름 (--nets 로 존 넷까지 고른 경우)
    zones = [(z.GetNetname(), z.Outline(), {b.GetLayerName(l) for l in z.GetLayerSet().CuStack()}) for z in b.Zones() if not z.GetIsRuleArea()]
    over = lambda n, q, lays: any(n == m and ls & lays and o.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(q[0]), pcbnew.FromMM(q[1]))) for m, o, ls in zones)
    on_plane = lambda n, q: over(n, q, {l for l in zlay.get(n, ()) if l.startswith("In")})
    fan_plane = lambda n, q: over(n, q, plane_layers(zlay[n]))
    if fan_on:
        conns = [c for c in conns if not (on_plane(c[0], c[2][1]) and on_plane(c[0], c[3][1]))]
    # 내층 면이 있는 넷은 붓기를 비우고 덩어리를 다시 나눔(파일에는 저장 안 함): 채워 두면 바깥층 붓기로 먼 비아 하나에 이어진 패드가 모두 면에 닿은 것으로 보여
    #      팬아웃이 빠지고, 접지가 20mm 넘게 돌거나 나중에 신호가 붓기를 자르면 끊김 (통과 보드 71장 중 19장에 8mm 넘는 패드, 2026-12-24 측정)
    if fan_on:
        for z in b.Zones():
            if not z.GetIsRuleArea() and any(l.startswith("In") for l in zlay.get(z.GetNetname(), ())):
                z.UnFill()
        b.BuildConnectivity()
        conn = b.GetConnectivity()
    fans, body = [], {}
    for p in b.GetPads():
        body.setdefault(p.GetParentFootprint().GetReference(), []).append(xy(p.GetPosition()))
    body = {k: (sum(x for x, _ in v) / len(v), sum(y for _, y in v) / len(v)) for k, v in body.items()}
    for n in sorted(zlay) if fan_on else []:
        if n not in pads or (skip and skip.fullmatch(n)) or (only and not only.fullmatch(n)) or (not only and n in diffs):
            continue
        w = round(net_width(n, width, widths, to(ns.GetEffectiveNetClass(n).GetTrackWidth())), 4)
        rest = {p.m_Uuid.AsString(): p for p in pads[n]}
        while rest:
            first = rest.pop(next(iter(rest)))
            items = conn.GetConnectedItems(first)
            g = [first] + [rest.pop(x.m_Uuid.AsString()) for x in items if x.m_Uuid.AsString() in rest]
            reached = any(x.Type() == pcbnew.PCB_VIA_T for x in items)
            cand = []
            for p in g:
                bb = p.GetBoundingBox()
                ref = p.GetParentFootprint().GetReference()
                cand.append(info(p) + ((to(bb.GetWidth()) / 2, to(bb.GetHeight()) / 2), body[ref],
                                       p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD))
            cand = fan_pads(cand, plane_layers(zlay[n]), reached)
            if only:  # 면 밖 패드는 위의 연결(conns)이 이음
                cand = [c for c in cand if fan_plane(n, c[1])]
            if not cand:
                continue
            # 같은 부품에 같은 넷 큰 패드(노출 패드, 탭)가 따로 있으면 비아 대신 그 패드로 잇는 연결 (QFN 안쪽 비아 사이에 갇힌 비아는 면에 안 닿음)
            short = lambda p: min(to(p.GetBoundingBox().GetWidth()), to(p.GetBoundingBox().GetHeight()))
            gid = {q.m_Uuid.AsString() for q in g}
            big = [e for e in pads[n] if e.m_Uuid.AsString() not in gid and e.GetAttribute() == pcbnew.PAD_ATTRIB_SMD and short(e) >= EP_MIN]
            pair = next(((q, e) for q in g for e in big if short(q) < EP_MIN
                         and q.GetParentFootprint().GetReference() == e.GetParentFootprint().GetReference()), None)
            if pair:
                conns.append((n, round(min(w, short(pair[0])), 4), info(pair[0]), info(pair[1])))
            else:
                fans.append((n, w, cand))
    conns = [c for c in conns if in_box(box, c[2][1], c[3][1])]
    fans = [f for f in fans if in_box(box, *[c[1] for c in f[2]])]

    # 4-3. 장애물: 패드·트랙·비아(넷별), 트랙·비아 금지 룰 영역, 보드 외곽선, 구멍(관통 패드·비아)
    obst = []   # (넷, 좌, 위, 우, 아래 [mm], 항목)
    h2h, dru = to(ds.m_HoleToHoleMin), os.path.splitext(path)[0] + ".kicad_dru"
    if os.path.exists(dru) and re.search(r"\(constraint\s+clearance\b", open(dru, encoding="utf-8").read()):
        print("주의: .kicad_dru 의 간격(clearance) 규칙은 배선이 보지 않음. 그 넷들의 넷 클래스 간격에도 같은 값을 넣고 다시 돌릴 것 (넣지 않으면 DRC 에서 간격 오류가 남)")
    pad_gap = max(0, pad_hole_gap(open(dru, encoding="utf-8").read()) - h2h) if os.path.exists(dru) else 0
    hole_clr = to(ds.m_HoleClearance)  # 다른 넷 구멍(NPTH 포함)과 구리 사이 [mm]
    screw = screw_gap(path)  # 장착 구멍 H* 는 나사 머리만큼 더 띄움. 상자와 구멍 반지름을 그만큼 키워 둠 (GND 도 같이 비켜 가지만 규칙에는 어긋나지 않음)
    items = list(b.GetPads()) + list(b.GetTracks())  # id() 로 찾으므로 한 번 만든 객체를 계속 씀
    grow = {id(e): max(0, screw - hole_clr) for e in items if is_screw(e, pcbnew)} if screw else {}
    holes = []  # (x, y, 구멍 반지름(패드는 규칙이 더 요구하는 간격을 더함)) [mm]
    for e in items:
        bb, g = e.GetBoundingBox(), grow.get(id(e), 0)
        obst.append((e.GetNetname(), to(bb.GetLeft()) - g, to(bb.GetTop()) - g, to(bb.GetRight()) + g, to(bb.GetBottom()) + g, e))
        if e.Type() == pcbnew.PCB_PAD_T and e.GetDrillSize().x > 0:
            holes.append(xy(e.GetPosition()) + (to(max(e.GetDrillSize().x, e.GetDrillSize().y)) / 2 + pad_gap,))
        elif e.Type() == pcbnew.PCB_VIA_T:
            holes.append(xy(e.GetPosition()) + (to(e.Cast().GetDrillValue()) / 2,))
    areas = rule_areas(b, pcbnew)
    keepouts = [(z, own) for z, own, _ in areas if z.GetDoNotAllowTracks()]
    via_keep = [(z, own) for z, own, _ in areas if z.GetDoNotAllowVias()]
    hole_at = {id(e[5]): hole_of(e[5], pcbnew) for e in obst}
    for k, g in grow.items():
        hole_at[k] = hole_at[k][:2] + (hole_at[k][2] + g,)
    vlist = list(ds.m_ViasDimensionsList)
    outlines, edges = board_outline(b, pcbnew)
    edge_clr = to(ds.m_CopperEdgeClearance)
    shapes = {}
    oidx = bucket([o[1:5] for o in obst])
    eidx = bucket([(min(a[0], c[0]), min(a[1], c[1]), max(a[0], c[0]), max(a[1], c[1])) for a, c in edges])
    obst_clr = max([clr_of(o[0]) for o in obst] or [0])

    def near_obst(net, l, t, r, bt, half):  # 상자 둘레 (반폭 + 간격) 안에 들 수 있는 보드 항목 (아래 항목별 상자 거르기보다 여유가 같거나 넓음)
        m = half + max(clr_of(net), obst_clr, hole_clr)
        return [obst[k] for k in bucket_hits(oidx, l - m, t - m, r + m, bt + m)]

    def near_edges(l, t, r, bt, m):  # 상자 둘레 m 안에 들 수 있는 외곽 변
        return [edges[k] for k in bucket_hits(eidx, l - m, t - m, r + m, bt + m)]

    def shape(e, lid):  # 항목의 층별 구리 형상 (재사용)
        k = (id(e), lid)
        if k not in shapes:
            shapes[k] = e.GetEffectiveShape(lid)
        return shapes[k]

    def blocked_board(net, lay, w, p, q):
        if outlines and not (any(inside(p, o) for o in outlines) and any(inside(q, o) for o in outlines)):
            return True
        x0, y0, x1, y1 = min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])
        if not edge_ok(p, q, w, near_edges(x0, y0, x1, y1, w / 2 + edge_clr), edge_clr):
            return True
        lid = b.GetLayerID(lay)
        seg = pcbnew.SHAPE_SEGMENT(mm(*p), mm(*q), nm(w))
        for z, own in keepouts:
            if net not in own and z.IsOnLayer(lid) and z.Outline().Collide(pcbnew.SEG(mm(*p), mm(*q)), nm(w / 2)):
                return True
        for n2, l, t, r, bt, e in near_obst(net, x0, y0, x1, y1, w / 2):
            if n2 == net:
                continue
            need = max(clr_of(net), clr_of(n2))
            m = w / 2 + max(need, hole_clr)
            if r < min(p[0], q[0]) - m or l > max(p[0], q[0]) + m or bt < min(p[1], q[1]) - m or t > max(p[1], q[1]) + m:
                continue
            if e.IsOnLayer(lid) and shape(e, lid).Collide(seg, nm(need)):
                return True
            h = hole_at[id(e)]
            if h and seg_seg(p, q, h[0], h[1]) < w / 2 + h[2] + hole_clr:
                return True
        return False

    def via_size(n):  # 비아 (지름, 드릴) [mm]: 사용자 비아 크기 첫 항목, 없으면 넷클래스. 보드 최소값 이상
        if vlist:
            d, dr = to(vlist[0].m_Diameter), to(vlist[0].m_Drill)
        else:
            nc = ns.GetEffectiveNetClass(n)
            d, dr = to(nc.GetViaDiameter()), to(nc.GetViaDrill())
        return round(max(d, to(ds.m_ViasMinSize)), 4), round(max(dr, to(ds.m_MinThroughDrill)), 4)

    bottom = {p.m_Uuid.AsString() for p, _ in map(boardcheck.exposed_pad, b.GetFootprints()) if p}  # 작아도 gate 가 비아를 요구하는 IC 노출 패드

    def blocked_via(net, v, d, drill):
        if outlines and not any(inside(v, o) for o in outlines):
            return True
        if any(pt_seg(v, e1, e2) < d / 2 + edge_clr for e1, e2 in near_edges(v[0], v[1], v[0], v[1], d / 2 + edge_clr)):
            return True
        if any(z.Outline().Collide(mm(*v), nm(d / 2)) for z, own in via_keep if net not in own):
            return True
        if any(math.dist(v, (x, y)) < drill / 2 + r + h2h for x, y, r in holes):
            return True
        c = pcbnew.SHAPE_CIRCLE(mm(*v), nm(d / 2))
        for n2, l, t, r, bt, e in near_obst(net, v[0], v[1], v[0], v[1], d / 2):
            if n2 == net:
                # 같은 넷 패드에 걸친 비아는 납이 구멍으로 빠져 막음. 큰 패드(노출 패드, 탭) 안에 다 들어가는 비아만 허용
                if (e.Type() == pcbnew.PCB_PAD_T and not ((min(r - l, bt - t) >= FAN_IN_PAD * d or e.m_Uuid.AsString() in bottom)
                                                          and l <= v[0] - d / 2 and v[0] + d / 2 <= r and t <= v[1] - d / 2 and v[1] + d / 2 <= bt)
                        and any(e.IsOnLayer(lid) and shape(e, lid).Collide(c, 0) for lid in cu)):
                    return True
                continue
            need = max(clr_of(net), clr_of(n2))
            m = d / 2 + max(need, hole_clr)
            if r < v[0] - m or l > v[0] + m or bt < v[1] - m or t > v[1] + m:
                continue
            if any(e.IsOnLayer(lid) and shape(e, lid).Collide(c, nm(need)) for lid in cu):
                return True
            h = hole_at[id(e)]
            if h and pt_seg(v, h[0], h[1]) < d / 2 + h[2] + hole_clr:
                return True
        return False

    # 4-4. 경로 생성·저장·보고
    # 4-3-1. 격자 탐색용 점유 격자: (층, 폭, 넷 간격)마다 칸 중심에 그 폭 트랙이 서면 간격이 모자라는 다른 넷 집합을 칸별로 둠
    #        보드 기존 항목은 처음 쓸 때 한 번 찍고, 이번 plan 항목(placed)은 같은 목록이 늘어난 만큼만 덧찍음. 외곽선 판정은 층과 무관해 따로 둠
    pitch = MAZE_PITCH
    occ, edge_memo, soft_occ, stamp_memo = {}, {}, {}, {}
    mobst = []  # (넷, 좌, 위, 우, 아래 [mm], 항목, 직선 트랙이면 (시작, 끝, 폭))
    for n2, l, t, r, bt, e in obst:
        sg = (xy(e.GetStart()), xy(e.GetEnd()), to(e.GetWidth())) if e.Type() == pcbnew.PCB_TRACE_T else None
        mobst.append((n2, l, t, r, bt, e, sg))

    def cell_range(lo, hi):  # 구간 [lo, hi] mm 에 걸치는 칸 번호 범위
        return range(math.ceil(lo / pitch), math.floor(hi / pitch) + 1)

    def occ_map(lay, w, ck):
        k = (lay, round(w, 4), round(ck, 4))
        if k not in occ:
            cells, lid = {}, b.GetLayerID(lay)
            for n2, l, t, r, bt, e, sg in mobst:
                if not e.IsOnLayer(lid):
                    continue
                R = w / 2 + max(ck, clr_of(n2), screw if id(e) in grow else 0) + MAZE_SLACK
                shp = None if sg else shape(e, lid)
                for i in cell_range(l - R, r + R):
                    for j in cell_range(t - R, bt + R):
                        x, y = i * pitch, j * pitch
                        if (pt_seg((x, y), sg[0], sg[1]) < sg[2] / 2 + R) if sg else \
                                shp.Collide(pcbnew.SHAPE_CIRCLE(mm(x, y), nm(w / 2)), nm(R - w / 2)):
                            cells[i * ROW + j] = with_net(cells.get(i * ROW + j), n2)
            for z, own in keepouts:
                if z.IsOnLayer(lid):
                    bb = z.GetBoundingBox()
                    R = w / 2 + MAZE_SLACK
                    for i in cell_range(to(bb.GetLeft()) - R, to(bb.GetRight()) + R):
                        for j in cell_range(to(bb.GetTop()) - R, to(bb.GetBottom()) + R):
                            if z.Outline().Collide(mm(i * pitch, j * pitch), nm(R)):
                                # 자기 패드가 걸친 영역은 칸마다 가장 가까운 패드의 넷만 지나감
                                near = min(((math.dist(q, (i * pitch * 1e6, j * pitch * 1e6)), n2) for n2, qs in own.items() for q in qs), default=(0, "\0keepout"))[1]
                                cells[i * ROW + j] = with_net(cells.get(i * ROW + j), near)
            occ[k] = {"base": cells, "cells": None, "done": 0, "src": None}
        return occ[k]

    def occ_sync(m, lay, w, ck, placed):  # 점유 격자 m 에 placed 의 새 항목(이번 plan 의 경로와 비아)을 덧찍는 함수
        if m["src"] is not placed or len(placed) < m["done"]:  # 다른 목록(뜯어 다시 그리기)이면 보드 항목만 찍힌 격자에서 다시 시작
            m["cells"], m["src"], m["done"] = Overlay(m["base"]), placed, 0
        cells = m["cells"]
        for it in placed[m["done"]:]:
            kind, n2, ly, p, q, sw = it
            if kind == "seg" and ly != lay:
                continue
            k = (w, ck, it)  # 뜯어 다시 그리기 회차마다 같은 항목을 다시 찍으므로 찍을 칸 목록을 기억
            if k not in stamp_memo:
                R = w / 2 + max(ck, clr_of(n2)) + MAZE_SLACK + sw / 2
                q = p if kind == "via" else q
                stamp_memo[k] = cell_runs(p, q, R, pitch)
            for i, j0, j1 in stamp_memo[k]:
                for c in range(i * ROW + j0, i * ROW + j1 + 1):
                    cells.add(c, n2)
        m["done"] = len(placed)

    def edge_blocked(w, i, j):  # 칸 중심이 외곽 밖이거나 외곽선과 (폭/2 + 외곽 간격) 안이면 True. 칸마다 한 번만 계산
        memo, k = edge_memo.setdefault(w, {}), i * ROW + j
        if k not in memo:
            p = (i * pitch, j * pitch)
            memo[k] = bool((outlines and not any(inside(p, o) for o in outlines))
                                or any(pt_seg(p, e1, e2) < w / 2 + edge_clr + MAZE_SLACK
                                       for e1, e2 in near_edges(p[0], p[1], p[0], p[1], w / 2 + edge_clr + MAZE_SLACK)))
        return memo[k]

    def maze_fn(net, w, a, la, b2, lb, layers, via_ok, blocked, placed, soft=None, nego=None, hw=NEGO_HW):
        ck, wk, vd = clr_of(net), round(w, 4), round(via_size(net)[0], 4)
        maps, smaps = {}, {}
        nc = nego[0].costs(net, wk, ck, vd, layers) if nego else None
        keep = nego[0].memo.setdefault((nego[1], via_ok is None), ({}, {})) if nego else ({}, None)
        for lay in layers if soft is not None else ():  # soft 항목 점유 격자 (보드 항목 없이)
            m = soft_occ.setdefault((lay, wk, ck), {"base": {}, "cells": None, "done": 0, "src": None})
            occ_sync(m, lay, wk, ck, soft)
            smaps[lay] = m["cells"]

        def soft_cost(lay, i, j):
            s = smaps[lay].get(i * ROW + j) if soft is not None else None
            return (MAZE_SOFT if s and (len(s) > 1 or net not in s) else 0) + (MAZE_REF * pitch if lay == ref else 0)
        for lay in set(layers) | (set(cu_names) if via_ok else set()):
            for ww in ((wk,) if lay in layers else ()) + ((vd,) if via_ok else ()):
                m = occ_map(lay, ww, ck)
                occ_sync(m, lay, ww, ck, placed)
                maps[(lay, ww)] = m["cells"]

        def free(cs, ww, i, j):
            s = cs.get(i * ROW + j)
            return not (s and (len(s) > 1 or net not in s)) and not edge_blocked(ww, i, j)

        def cell_free(lay, i, j):
            return free(maps[(lay, wk)], wk, i, j)

        def vok(p):  # 모든 층에서 비아 지름으로 빠르게 거른 뒤 정확한 검사
            i, j = round(p[0] / pitch), round(p[1] / pitch)
            return all(free(maps[(lay, vd)], vd, i, j) for lay in cu_names) and via_ok(p)

        def rough(lay, c):  # 후보 경로를 반 칸 간격으로 찍어 보고, 점 둘레 4칸이 모두 막혔으면 False (정확한 검사 전에 거르는 용도)
            cs = maps[(lay, wk)]
            for s, t in zip(c, c[1:]):
                n = max(1, int(math.dist(s, t) / (pitch / 2)))
                for k in range(n + 1):
                    fi, fj = math.floor((s[0] + (t[0] - s[0]) * k / n) / pitch), math.floor((s[1] + (t[1] - s[1]) * k / n) / pitch)
                    if not any(free(cs, wk, fi + di, fj + dj) for di in (0, 1) for dj in (0, 1)):
                        return False
            return True

        rays_memo = keep[0]

        def rays(lay, x):  # x 에서 8방향으로 0.1mm 씩 늘린 곧은 직선 중 정확한 검사를 통과하는 끝점 (MAZE_REACH 까지, 막히면 그 방향 끝)
            if (lay, x) not in rays_memo:
                out = []
                for ux, uy in DIRS8:
                    k = 1 / math.hypot(ux, uy)
                    for e in range(1, int(MAZE_REACH / 0.1 + 0.5) + 1):
                        E = (round(x[0] + ux * k * e * 0.1, 4), round(x[1] + uy * k * e * 0.1, 4))
                        if blocked(lay, x, E):
                            break
                        out.append(E)
                rays_memo[(lay, x)] = out
            return rays_memo[(lay, x)]

        def stub(lay, p, q):  # p → q 후보 중 정확한 검사를 통과하는 짧은 것 3개
            #  (직접 후보) + (끝점 a/b 에서 곧게 빠져나온 뒤 짧게 꺾어 q/p 에 닿는 후보). 패드 열 사이 좁은 틈은 곧은 직선만 지나므로
            #  끝점에서 먼저 곧게 나와야 격자에 닿을 수 있음. 곧은 부분은 정확히 검사됐고 나머지만 거칠게 거른 뒤 정확히 검사
            cs = [(c, c) for c in candidates(p, q)]
            if p == a:
                for E in rays(lay, p):
                    if math.dist(E, q) <= MAZE_JOG:
                        cs += [(clean([p] + c), c) for c in candidates(E, q, 3)]
            if q == b2:
                for E in rays(lay, q):
                    if math.dist(E, p) <= MAZE_JOG:
                        cs += [(clean(c + [q]), c) for c in candidates(p, E, 3)]
            seen, ok = set(), []
            for full, tail in sorted(cs, key=lambda x: sum(math.dist(s, t) for s, t in zip(x[0], x[0][1:]))):
                if tuple(full) in seen or len(full) < 2:
                    continue
                seen.add(tuple(full))
                if (rough(lay, tail) and angle_check({"routes": [{"net": "", "pts": full}]}) == []
                        and not any(blocked(lay, s, t) for s, t in zip(full, full[1:]))):
                    ok.append(full)
                    if len(ok) == 3:
                        break
            return ok
        if not (any(rays(l, a) for l in layers if l in la) and any(rays(l, b2) for l in layers if l in lb)):
            return None                     # 한쪽 끝점에서 0.1mm 도 곧게 못 나오면(패드 열 사이가 간격에 막힘) 격자까지 닿을 길이 없음
        if nego:
            cost = nc[0] if not ref else lambda lay, i, j: nc[0](lay, i, j) + (MAZE_REF * pitch if lay == ref else 0)
            return maze_route(a, la, b2, lb, layers, cell_free, vok if via_ok else None, stub, pitch, hw=hw,
                              cell_cost=cost, leg_cost=nc[1], via_extra=nc[2], stubs=keep[1], slack=NEGO_SLACK)
        return maze_route(a, la, b2, lb, layers, cell_free, vok if via_ok else None, stub, pitch,
                          cell_cost=soft_cost if soft is not None or ref else None)

    via = None if "--no-vias" in argv else {
        "layers": layer_order(cu_names, cu_names, None), "size": via_size, "h2h": h2h, "blocked": blocked_via, "plane": fan_plane}
    planes = frozenset(b.GetLayerName(l) for z in b.Zones() if not z.GetIsRuleArea()
                       for l in z.GetLayerSet().CuStack() if l not in (pcbnew.F_Cu, pcbnew.B_Cu))
    # 2층 보드에서 B.Cu 에 존이 있으면 B.Cu 를 기준면으로 보고 그 위 경로를 짧게 (긴 B.Cu 트랙은 면을 갈라 윗면 신호의 귀환 경로를 끊음)
    ref = "B.Cu" if len(cu_names) == 2 and any(not z.GetIsRuleArea() and z.IsOnLayer(pcbnew.B_Cu) for z in b.Zones()) else None
    fr, fv, ffails = fan_all(fans, blocked_board, clr_of, via) if fans else ([], [], [])
    stats = {}
    no_maze = "--no-maze" in argv
    mz, args = None if no_maze else maze_fn, (conns, blocked_board, clr_of, force, via, planes)
    nego_on = not no_maze and via and not force
    # 4-3-2. 먼저 뜯지 않고 한 번 그려 다 되면 끝. 남으면 겹침 조정(남은 것은 뜯어 다시 그리기까지)과 견주어 덜 남는 쪽
    #        조정 없이 뜯어 다시 그리기만 하는 판도 견주었으나 조정이 남은 보드 8개에서 한 번도 덜 남지 않아 뺌 (2026-12-22 측정)
    routes, vias, fails = route_all(*args, (fr, fv), mz, stats, ripup=() if nego_on else RIPUP_CAPS, fans=fans, ffails=ffails)
    if nego_on and (fails or ffails):
        ng, st2, lost = Nego(clr_of, cu_names), {}, []
        got = route_all(*args, None, mz, st2, nego=ng, fans=fans, ffails=lost)
        if len(got[2]) + len(lost) <= len(fails) + len(ffails):
            (routes, vias, fails), stats, ffails = got, st2, lost
            fr, fv = routes[:ng.nfan[0]], vias[:ng.nfan[1]]
    # 4-4-0. 계단 정리: 다 그린 뒤 경로마다 나머지 plan 항목을 장애물로 두고 직선/한 번 꺾임으로 줄임 (어느 연결을 그릴지는 그대로)
    nf = len(fr)
    for i in range(nf, len(routes)):
        r = routes[i]
        if len(r["pts"]) <= 3:
            continue
        others = plan_items(routes[:i] + routes[i + 1:], vias)
        blocked, _ = checkers(r["net"], r["width"], blocked_board, clr_of, via, others, vias)
        new = smooth([tuple(p) for p in r["pts"]], lambda p, q, lay=r["layer"]: blocked(lay, p, q))
        if len(new) < len(r["pts"]) and not angle_check({"routes": [{"net": r["net"], "pts": [list(p) for p in new]}]}):
            routes[i] = dict(r, pts=[list(p) for p in new])
    # 4-4-0-1. 열 비아: IC 와 FET 의 바닥 패드 안 빈자리에, 같은 넷 존이 다른 층에 있는 곳만 채움 (배선이 끝난 뒤라 연결을 막지 않음)
    ep = []
    for n in sorted(zlay) if fan_on and via else []:
        if n not in pads or (skip and skip.fullmatch(n)) or (only and not only.fullmatch(n)):
            continue
        for p in pads[n]:
            bb, c = p.GetBoundingBox(), xy(p.GetPosition())
            bw, bh = to(bb.GetWidth()), to(bb.GetHeight())
            if (p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or min(bw, bh) < EP_MIN or (bw * bh < EP_AREA and p.m_Uuid.AsString() not in bottom) or not in_box(box, c)
                    or not re.match(r"^(U|IC|PS|Q)\d", p.GetParentFootprint().GetReference())):
                continue
            d, drill = via_size(n)
            _, ok = checkers(n, 0, blocked_board, clr_of, via, plan_items(routes, vias + ep), vias + ep)
            near = [xy(t.GetPosition()) for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == n] + [(v["x"], v["y"]) for v in vias if v["net"] == n]
            nx, ny = (min(4, int((s - d) / EP_PITCH) + 1) for s in (bw, bh))
            for i in range(nx):
                for j in range(ny):
                    v = (round(c[0] + (i - (nx - 1) / 2) * EP_PITCH, 4), round(c[1] + (j - (ny - 1) / 2) * EP_PITCH, 4))
                    if (over(n, v, zlay[n] - {b.GetLayerName(l) for l in p.GetLayerSet().CuStack()}) and all(math.dist(v, q) >= EP_PITCH * 0.7 for q in near) and ok(v)):
                        ep.append({"net": n, "x": v[0], "y": v[1], "d": d, "drill": drill})
    vias = vias + ep
    # 4-4-1. 이음 비아: 층을 바꾼 신호 비아 옆 STITCH_R 안에 GND 비아가 없으면 하나 둠 (바뀐 층의 기준면으로 귀환 전류가 건너갈 길)
    #        GND 존이 2개 층 이상일 때만. 존을 채워 2개 층 이상의 GND 면에 닿는 비아만 남김 (면에 안 닿는 비아는 DRC 에서 떠 있음)
    #        2층 보드에 B.Cu GND 존만 있으면 배선 뒤 넣을 F.Cu GND 붓기를 같은 모양으로 메모리에만 만들어 보고 판단 (보드 파일은 안 바뀜)
    gz_b = [z for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "GND"]
    front = via and len(cu_names) == 2 and zlay.get("GND") == {"B.Cu"} and "--no-stitch" not in argv
    if front:
        for z in gz_b:
            z2 = z.Duplicate().Cast()
            z2.SetLayer(pcbnew.F_Cu)
            b.Add(z2)
    gnd = "GND" if via and "GND" in zlay and (len(zlay["GND"]) >= 2 or front) and "--no-stitch" not in argv else None
    stitch = []
    if gnd:
        gd, gdrill = via_size(gnd)
        gv = [xy(t.GetPosition()) for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == gnd]
        gv += [(v["x"], v["y"]) for v in vias if v["net"] == gnd]
        placed = plan_items(routes, vias)
        for v in [v for v in vias if v["net"] not in zlay]:
            p = (v["x"], v["y"])
            if any(math.dist(p, g) <= STITCH_R for g in gv):
                continue
            _, ok = checkers(gnd, 0, blocked_board, clr_of, via, placed, vias + stitch)
            r0 = (v["d"] + gd) / 2 + max(clr_of(gnd), clr_of(v["net"]))
            got = next((c for r in [r0 + 0.02 + 0.05 * k for k in range(20)] if r <= STITCH_R
                        for c in [(round(p[0] + r * math.cos(k * math.pi / 8), 4), round(p[1] + r * math.sin(k * math.pi / 8), 4))
                                  for k in range(16)] if ok(c)), None)
            if got:
                stitch.append({"net": gnd, "x": got[0], "y": got[1], "d": gd, "drill": gdrill})
                placed.append(("via", gnd, None, got, None, gd))
                gv.append(got)
        if stitch:
            for r in routes:
                for s0, s1 in zip(r["pts"], r["pts"][1:]):
                    t = pcbnew.PCB_TRACK(b)
                    t.SetStart(mm(*s0)); t.SetEnd(mm(*s1)); t.SetWidth(nm(r["width"]))
                    t.SetLayer(b.GetLayerID(r["layer"])); t.SetNet(b.FindNet(r["net"]))
                    b.Add(t)
            for v in vias + stitch:
                o = pcbnew.PCB_VIA(b)
                o.SetPosition(mm(v["x"], v["y"])); o.SetViaType(pcbnew.VIATYPE_THROUGH); o.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
                o.SetWidth(nm(v["d"])); o.SetDrill(nm(v["drill"])); o.SetNet(b.FindNet(v["net"]))
                b.Add(o)
            pcbnew.ZONE_FILLER(b).Fill(b.Zones())
            gz = [z for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetname() == gnd]

            def zone_layers(v):  # 비아 바로 바깥 둘레 16점 중 하나라도 채운 GND 면 안인 층 수 (열 패턴 살도 셈)
                r = v["d"] / 2 + 0.05
                ring_pts = [mm(v["x"] + r * math.cos(k * math.pi / 8), v["y"] + r * math.sin(k * math.pi / 8)) for k in range(16)]
                return sum(any(z.IsOnLayer(l) and z.HitTestFilledArea(l, q) for z in gz for q in ring_pts) for l in cu)
            stitch = [v for v in stitch if zone_layers(v) >= 2]
        vias = vias + stitch
    plan = {"routes": routes, "vias": vias}
    if widths:
        plan["widths"] = widths
    with open(out, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    if planes and not force:
        print("면 층이라 경로에서 뺀 층: %s" % ", ".join(sorted(planes)))
    if skipped:
        print("제외한 넷 %d개: %s" % (len(skipped), ", ".join(skipped)))
    if not fan_on:
        print("팬아웃 끔 (--no-fanout·--no-vias·--layer)")
    elif fans:
        per = {}
        for v in fv:
            per[v["net"]] = per.get(v["net"], 0) + 1
        print("팬아웃 %d개(%s) / 못 한 패드 %d개"
              % (len(fv), ", ".join("%s %d" % kv for kv in sorted(per.items())) or "-", len(ffails)))
        show(["%s %s (%s%s)" % (*f, ", 바깥층 붓기에 닿으면 이어질 수 있으니 존을 채운 뒤 확인" if zlay[f[0]] & {"F.Cu", "B.Cu"} else "") for f in ffails])
    print("연결 %d개 → 생성 %d개(경로 %d개·비아 %d개) / 못 만든 연결 %d개"
          % (len(conns), len(conns) - len(fails), len(routes) - len(fr), len(vias) - len(fv) - len(stitch) - len(ep), len(fails))
          + ("" if "--no-maze" in argv else " (격자 탐색으로 만든 연결 %d개)" % stats.get("maze", 0)))
    show(["%s %s ↔ %s (%s)" % f for f in fails])
    if ep:
        print("바닥 패드 열 비아 %d개" % len(ep))
    if gnd:
        print("이음 비아(신호 비아 옆 %gmm 안 GND 비아) %d개" % (STITCH_R, len(stitch))
              + (" (F.Cu GND 붓기가 있다고 보고 둠: 경로를 넣은 뒤 F.Cu 에도 GND 존을 넣어야 비아가 뜨지 않음)" if front and stitch else ""))
    print("저장 →", out)
    print("다음: route.py %s --check --board %s 로 검사 뒤 --check 없이 삽입" % (out, path))
    return 1 if fails or ffails else 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in argv:
        return selftest()
    if len(argv) < 2 or argv[1].startswith("--"):
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    sys.exit(run(argv))


if __name__ == "__main__":
    try:
        main(sys.argv)
    except SystemExit:
        raise
    except Exception as e:  # 예상 밖 오류는 트레이스백 대신 한 줄로 알리고 2로 종료
        die("실행 못 함: %s: %s" % (type(e).__name__, e))
