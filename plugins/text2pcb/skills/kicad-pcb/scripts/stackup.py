# 4층 보드 파일에 스택업(구리·유전체 두께, εr)을 써넣는다. kce set-layers 는 층 수만 늘리므로 그 다음에 실행 (보드는 닫힌 상태)
# 사용: python stackup.py <board.kicad_pcb> --prepreg <mm> --core <mm> --er <프리프레그 εr> [--core-er <εr>] [--cu 0.035] [--inner-cu 0.0175]
#       python stackup.py --selftest
#   --prepreg  외층과 바로 아래 내층 사이 유전체 두께. impedance.py 의 h 와 같은 값
#   수치는 주문할 제조사의 적층표에서 가져온다(여기에 기본값을 두지 않음). 이미 스택업이 있으면 바꿔 쓴다
# 종료 코드: 0 씀 / 2 실행 못 함(4층 아님·입력 오류)
import sys, re, argparse

MASK = 0.01  # [mm] 솔더마스크 두께 (KiCad 기본값)


# 1. 스택업 절 문자열을 만드는 함수 (KiCad 10 저장 형식, 탭 들여쓰기)
def clause(prepreg, core, er, core_er, cu, inner_cu):
    def layer(name, typ, th=None, e=None):
        rows = ['(type "%s")' % typ] + (["(thickness %g)" % th] if th else [])
        rows += ['(material "FR4")', "(epsilon_r %g)" % e, "(loss_tangent 0.02)"] if e else []
        return '\t\t\t(layer "%s"\n%s\t\t\t)\n' % (name, "".join("\t\t\t\t%s\n" % r for r in rows))
    body = [layer("F.SilkS", "Top Silk Screen"), layer("F.Paste", "Top Solder Paste"), layer("F.Mask", "Top Solder Mask", MASK),
            layer("F.Cu", "copper", cu), layer("dielectric 1", "prepreg", prepreg, er), layer("In1.Cu", "copper", inner_cu),
            layer("dielectric 2", "core", core, core_er), layer("In2.Cu", "copper", inner_cu),
            layer("dielectric 3", "prepreg", prepreg, er), layer("B.Cu", "copper", cu),
            layer("B.Mask", "Bottom Solder Mask", MASK), layer("B.Paste", "Bottom Solder Paste"), layer("B.SilkS", "Bottom Silk Screen")]
    return '(stackup\n%s\t\t\t(copper_finish "None")\n\t\t\t(dielectric_constraints no)\n\t\t)' % "".join(body)


# 2. 보드 글에 스택업을 넣거나 바꾸는 함수. 반환 (새 글, 전체 두께 mm)
def apply(text, prepreg, core, er, core_er, cu, inner_cu):
    crlf = "\r\n" in text  # Windows 에서 만든 보드는 CRLF. 정규식은 \n 기준이라 바꿨다가 되돌림
    text = text.replace("\r\n", "\n")
    n = len(re.findall(r'^\s*\(\d+ "[^"]+" (?:signal|power|mixed|jumper)', text, re.M))
    if n != 4:
        raise ValueError("구리 %d층 보드 (4층만 지원, 먼저 kce pcb set-layers 4)" % n)
    new, total = clause(prepreg, core, er, core_er, cu, inner_cu), 2 * (MASK + cu + prepreg + inner_cu) + core
    old = re.search(r"\(stackup.*?\n\t\t\)", text, re.S)
    if old:
        text = text[:old.start()] + new + text[old.end():]
    else:
        m = re.search(r"\n\t\(setup\n", text)
        if not m:
            raise ValueError("(setup 절 없음")
        text = text[:m.end()] + "\t\t" + new + "\n" + text[m.end():]
    text = re.sub(r"(\(general\s*\(thickness )[\d.]+", lambda g: g.group(1) + "%g" % round(total, 4), text, count=1)
    return (text.replace("\n", "\r\n") if crlf else text), total


def selftest():
    import boardcheck
    base = ('(kicad_pcb\n\t(general\n\t\t(thickness 1.6)\n\t)\n\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(4 "In1.Cu" signal)\n'
            '\t\t(6 "In2.Cu" signal)\n\t\t(2 "B.Cu" signal)\n\t)\n\t(setup\n\t\t(pad_to_mask_clearance 0)\n\t)\n)\n')
    t, total = apply(base, 0.0994, 1.265, 4.1, 4.6, 0.035, 0.0175)
    assert boardcheck.outer_stack(t) == {"F.Cu": (0.0994, 0.035, 4.1), "B.Cu": (0.0994, 0.035, 4.1)}
    assert abs(total - 1.5888) < 1e-6 and "(thickness 1.5888)" in t and "(pad_to_mask_clearance 0)" in t
    t2, _ = apply(t, 0.2104, 1.065, 4.4, 4.6, 0.035, 0.0175)  # 다시 실행하면 바꿔 씀
    assert t2.count("(stackup") == 1 and boardcheck.outer_stack(t2)["F.Cu"] == (0.2104, 0.035, 4.4)
    t3, _ = apply(base.replace("\n", "\r\n"), 0.0994, 1.265, 4.1, 4.6, 0.035, 0.0175)  # CRLF 보드
    assert "(stackup" in t3 and "\r\n" in t3 and "\n" not in t3.replace("\r\n", "")
    try:
        apply(base.replace('\t\t(4 "In1.Cu" signal)\n\t\t(6 "In2.Cu" signal)\n', ""), 0.1, 1.2, 4.4, 4.6, 0.035, 0.0175)
        assert False
    except ValueError:
        pass
    print("stackup selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("--prepreg", type=float, required=True)
    ap.add_argument("--core", type=float, required=True)
    ap.add_argument("--er", type=float, required=True)
    ap.add_argument("--core-er", type=float)
    ap.add_argument("--cu", type=float, default=0.035)
    ap.add_argument("--inner-cu", type=float, default=0.0175)
    a = ap.parse_args()
    try:
        src = open(a.board, encoding="utf-8", newline="").read()
        out, total = apply(src, a.prepreg, a.core, a.er, a.core_er or a.er, a.cu, a.inner_cu)
    except (OSError, ValueError) as e:
        print("실행 못 함: %s" % e, file=sys.stderr)
        sys.exit(2)
    open(a.board, "w", encoding="utf-8", newline="").write(out)
    print("스택업 씀: F.Cu %g / 프리프레그 %g(εr %g) / In1 %g / 코어 %g / In2 / 프리프레그 / B.Cu, 전체 %.3fmm" % (a.cu, a.prepreg, a.er, a.inner_cu, a.core, total))
