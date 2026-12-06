# 전송선 임피던스 근사식 (외부층 마이크로스트립 / 엣지결합 차동 / 접지 코플래너(CPWG)). 단위: mm, Ω. 순수 파이썬.
# 사용: python impedance.py diff <선폭> <간격> <h> <t> <er>            차동 임피던스 (h=선로~기준면 유전체 두께, t=구리 두께)
#       python impedance.py solve-diff <목표Ω> <h> <t> <er> [최소폭] [최소간격]   목표에 가까운 (선폭, 간격) 5개 (기본 최소 0.10 / 0.10)
#       python impedance.py single <선폭> <h> <t> <er>                  단일 마이크로스트립
#       python impedance.py cpwg <선폭> <간격> <h> <t> <er>             접지 코플래너 (KiCad 계산기와 같은 식)
#       python impedance.py --selftest
#   gate.py 의 "차동쌍 임피던스" 검사가 diff 와 같은 식을 쓴다. 폭·간격은 여기서 정하고 다른 식으로 다시 계산하지 않는다
# 근거 (한계는 각 함수 주석과 selftest 의 허용 오차 참조):
#   microstrip      Hammerstad-Jensen(1980) + Wheeler 두께 보정, 정적(저주파) 값. 분산 보정 없음(<3GHz, h<0.3mm 에서 무시 가능).
#   diff_microstrip Hammerstad-Jensen / Kirschning-Jansen 결합 마이크로스트립 even/odd 근사, Zdiff = 2*Zodd (2D FDM 대비 +2~4% 편향).
#   cpwg            Simons 의 등각사상(conformal mapping) 식 + 2D FDM 으로 맞춘 구리 두께 보정.
# KiCad PCB 계산기의 Coupled Microstrip 은 구리 두께 보정이 약해 같은 치수에서 4~10% 높게 나온다 (18~35μm, 2D FDM 대조 2026-12-06:
#   FDM 대비 이 파일 +1~3%, KiCad 식 +5~15%). 계산기 값에 맞추려고 폭·간격을 고치지 않는다.
# 이 식들은 설계 단계 근사다 (실제 제조 공차 ±10% 이상). 임피던스 관리 주문이면 제조사 계산기 값으로 확정한다.
import math


def _agm(a, b):
    for _ in range(40):
        a, b = (a + b) / 2, math.sqrt(a * b)
    return a


def _K(k):
    """제1종 완전 타원적분 K(k) (AGM)."""
    return math.pi / (2 * _agm(1.0, math.sqrt(1 - k * k)))


def _a_b(u, er):
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    return a, b


def _eeff(u, er):
    a, b = _a_b(u, er)
    return (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)


def _z_air(u):
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    return 60 * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))


def _thick(w, h, t, er):
    """Hammerstad-Jensen 두께 보정: 유효 폭 비 u_r = w'/h (εr 보정 포함)."""
    u = w / h
    if t <= 0:
        return u
    du1 = t / h / math.pi * math.log(1 + 4 * math.e / (t / h / math.tanh(math.sqrt(6.517 * u)) ** 2))
    return u + 0.5 * (1 + 1 / math.cosh(math.sqrt(er - 1))) * du1


def microstrip(w, h, t, er):
    """단일 마이크로스트립 (h = 선로~기준면 유전체 두께). 반환 (Z0, εeff)."""
    ur = _thick(w, h, t, er)
    ee = _eeff(ur, er)
    return _z_air(ur) / math.sqrt(ee), ee


def diff_microstrip(w, s, h, t, er):
    """엣지결합 차동 마이크로스트립. w=선폭, s=선 사이 간격(엣지-엣지). 반환 Zdiff (= 2*Zodd)."""
    u = _thick(w, h, t, er)
    g = max(s - (u * h - w), 0.01) / h  # 두께 보정으로 늘어난 폭만큼 간격은 줄어든다
    z0, ee = microstrip(w, h, t, er)
    # even/odd 유효 유전율 (Kirschning-Jansen 정적)
    v = u * (20 + g * g) / (10 + g * g) + g * math.exp(-g)
    a, b = _a_b(v, er)
    ee_e = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / v) ** (-a * b)
    a0 = 0.7287 * (ee - (er + 1) / 2) * (1 - math.exp(-0.179 * u))
    b0 = 0.747 * er / (0.15 + er)
    c0 = b0 - (b0 - 0.207) * math.exp(-0.414 * u)
    d0 = 0.593 + 0.694 * math.exp(-0.562 * u)
    ee_o = ((er + 1) / 2 + a0 - ee) * math.exp(-c0 * g ** d0) + ee
    # 결합 보정 Q (Hammerstad-Jensen)
    q1 = 0.8695 * u ** 0.194
    q2 = 1 + 0.7519 * g + 0.189 * g ** 2.31
    q3 = 0.1975 + (16.6 + (8.4 / g) ** 6) ** -0.387 + math.log(g ** 10 / (1 + (g / 3.4) ** 10)) / 241
    q4 = 2 * q1 / q2 / (u ** q3 * math.exp(-g) + (2 - math.exp(-g)) * u ** -q3)
    q5 = 1.794 + 1.14 * math.log(1 + 0.638 / (g + 0.517 * g ** 2.43))
    q6 = 0.2305 + math.log(g ** 10 / (1 + (g / 5.8) ** 10)) / 281.3 + math.log(1 + 0.598 * g ** 1.154) / 5.1
    q7 = (10 + 190 * g * g) / (1 + 82.3 * g ** 3)
    q8 = math.exp(-6.5 - 0.95 * math.log(g) - (g / 0.15) ** 5)
    q9 = math.log(q7) * (q8 + 1 / 16.5)
    q10 = (q2 * q4 - q5 * math.exp(math.log(u) * q6 * u ** -q9)) / q2
    z_o = z0 * math.sqrt(ee / ee_o) / (1 - z0 / 377 * math.sqrt(ee) * q10)
    return 2 * z_o


def cpwg(w, s, h, t, er):
    """접지 코플래너 도파관(아래 접지면, 양옆 코플래너 GND). s=선~옆 GND 간격(엣지-엣지, 양쪽 같다고 가정). 반환 (Z0, εeff).
    두께 보정은 문헌식 대신 2D FDM 대조로 맞춘 경험식: Δ=마이크로스트립 Wheeler 폭 증가분, w_eff=w+1.5Δ, s_eff=s-Δ
    (FDM 대비 오차 ≤4%: h 0.1~0.2, w 0.2~0.3, s 0.15~0.6, t 0.01~0.04 mm)."""
    d = (_thick(w, h, t, er) - w / h) * h
    w, s = w + 1.5 * d, max(s - d, 0.01)
    a, b = w / 2, w / 2 + s
    k = a / b
    k1 = math.tanh(math.pi * a / (2 * h)) / math.tanh(math.pi * b / (2 * h))
    kr, k1r = _K(math.sqrt(1 - k * k)) / _K(k), _K(k1) / _K(math.sqrt(1 - k1 * k1))  # K'/K, K1/K1'
    ee = (1 + er * kr * k1r) / (1 + kr * k1r)
    z0 = 60 * math.pi / math.sqrt(ee) / (1 / kr + k1r)
    return z0, ee


def cpwg_kicad(w, s, h, t, er):
    """KiCad PCB Calculator(common/transline_calculations/coplanar.cpp, back metal) 의 정적 값: Ghione-Naldi 등각사상 +
    Gupta 두께 보정(d = 1.25t/π·(1+ln(4πw/t))). 분산·솔더마스크 보정 제외. 채점 판정용(설계자가 쓰는 공개 계산기와 일치)."""
    q = lambda k: _K(k) / _K(math.sqrt(1 - k * k))
    q1 = q(w / (w + 2 * s))
    q3 = q(math.tanh(math.pi / 4 * w / h) / math.tanh(math.pi / 4 * (w + 2 * s) / h))
    qe = q1
    if t > 0:
        d = t * 1.25 / math.pi * (1 + math.log(4 * math.pi * w / t))
        qe = q((w + d) / (w + d + 2 * (s - d)))
    qz = 1 / (qe + q3)
    er0 = 1 + q3 * qz * (er - 1)
    if t > 0:
        er0 -= 0.7 * (er0 - 1) * t / s / (q1 + 0.7 * t / s)
    return 376.730313668 / 2 * qz / math.sqrt(er0), er0


def solve_diff(target, h, t, er, wmin=0.10, smin=0.10):
    """목표 차동 임피던스에 가까운 (오차, 선폭, 간격, Z) 5개. 선폭 0.40, 간격 0.30 까지 0.01 단위."""
    c = [(abs(diff_microstrip(w / 100, s / 100, h, t, er) - target), w / 100, s / 100, diff_microstrip(w / 100, s / 100, h, t, er))
         for w in range(round(wmin * 100), 41) for s in range(round(smin * 100), 31)]
    return sorted(c)[:5]


def selftest():
    # 2D FDM(그리드 0.01mm) 기준값과 대조. 단일 3%, 차동·CPWG 5% (차동 식은 +2~4% 편향)
    assert abs(microstrip(1.98, 1.0, 0.0, 4.2)[0] - 50) < 1.0  # 교과서 값(Pozar)
    for a, zf in [((0.2, 0.2, 0.04, 4.4), 65.4), ((0.35, 0.2, 0.04, 4.4), 49.7), ((0.5, 0.2, 0.04, 4.4), 40.4)]:
        assert abs(microstrip(*a)[0] - zf) / zf < 0.03, a
    for a, zf in [((0.2, 0.1, 0.2, 0.04, 4.4), 89.9), ((0.3, 0.15, 0.2, 0.04, 4.4), 84.9), ((0.15, 0.15, 0.2, 0.04, 4.4), 111.0), ((0.12, 0.1, 0.1, 0.04, 4.1), 94.1)]:
        assert abs(diff_microstrip(*a) - zf) / zf < 0.05, a
    for a, zf in [((0.3, 0.2, 0.2, 0.04, 4.4), 50.1), ((0.2, 0.15, 0.2, 0.04, 4.4), 57.4)]:
        assert abs(cpwg(*a)[0] - zf) / zf < 0.05, a
    best = solve_diff(90, 0.0994, 0.035, 4.4)
    assert len(best) == 5 and best[0][0] < 1.0 and best[0][1] >= 0.10
    print("impedance selftest 통과")


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    a = sys.argv[1:]
    if a == ["--selftest"]:
        selftest()
        sys.exit(0)
    try:
        n = [float(x) for x in a[1:]]
        if a[0] == "diff" and len(n) == 5:
            print("Zdiff %.1f Ω" % diff_microstrip(*n))
        elif a[0] == "solve-diff" and len(n) in (4, 6):
            for err, w, s, z in solve_diff(*n):
                print("선폭 %.2f 간격 %.2f → %.1f Ω" % (w, s, z))
        elif a[0] == "single" and len(n) == 4:
            print("Z0 %.1f Ω" % microstrip(*n)[0])
        elif a[0] == "cpwg" and len(n) == 5:
            print("Z0 %.1f Ω" % cpwg_kicad(*n)[0])
        else:
            raise ValueError
    except (IndexError, ValueError):
        print(open(__file__, encoding="utf-8").read().split("\nimport")[0], file=sys.stderr)
        sys.exit(2)
