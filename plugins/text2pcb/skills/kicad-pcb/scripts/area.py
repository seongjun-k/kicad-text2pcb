# 상자 안 구리 목록: 닫힌 보드에서 상자 [x0,y0,x1,y1] 에 걸친 패드, 트랙, 비아를 한 줄씩 (손배선 전 주변 확인용)
# 사용: "$KPY" area.py <board.kicad_pcb> x0,y0,x1,y1 [--layer F.Cu] [--net 정규식]
#       "$KPY" area.py <board.kicad_pcb> REF [REF ...]     (부품마다 FP 줄 + 그 부품 패드 줄)
#   --layer 는 그 층 트랙과 그 층에 있는 패드만 (비아는 항상), --net 은 넷 이름 전체 일치
#   줄 형식(mm): FP 참조 x y 회전 면 코트야드[x0,y0,x1,y1] / PAD 참조.번호 넷 x y [w,h] 층 / TRK 넷 층 (x,y) (x,y) 폭 / VIA 넷 x y 지름
#   route.py plan 의 "rip" box 와 같은 좌표를 쓰면 지울 대상을 미리 볼 수 있음
#   종료 코드: 0 정상 / 2 실행 못 함(인자, 보드, 층 오류)
import sys, re
import kpaths

LIST_MAX = 200  # [줄] 출력 상한 (넘으면 "외 N건")


def die(msg):
    print(msg)
    sys.exit(2)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) < 3:
        die(open(__file__, encoding="utf-8").read().split("\nimport")[0])
    try:
        x0, y0, x1, y1 = map(float, argv[2].split(","))
        refs = None
    except ValueError:
        if "," in argv[2]:
            die("상자 형식은 x0,y0,x1,y1 [mm]: %s" % argv[2])
        refs = [a for a in argv[2:] if not a.startswith("--")]
    opt = lambda k: argv[argv.index(k) + 1] if k in argv and argv.index(k) + 1 < len(argv) else None
    lname, pat = opt("--layer"), opt("--net")
    try:
        import pcbnew
    except ImportError:
        die("pcbnew 를 불러오지 못함 (KiCad 내장 python 으로 실행: kpaths.py 의 python 줄)")
    kpaths.quiet()
    b = pcbnew.LoadBoard(argv[1])
    if b is None:
        die("보드를 열지 못함: %s" % argv[1])
    lid = None
    if lname:
        lid = b.GetLayerID(lname)
        if lid < 0 or not pcbnew.IsCopperLayer(lid):
            die("구리 층 아님: %s" % lname)
    r2 = lambda v: round(pcbnew.ToMM(v), 3)

    def pad_line(f, p):  # 패드 한 줄 (층이 셋 이상이면 관통으로 보고 *.Cu)
        ls = [b.GetLayerName(l) for l in p.GetLayerSet().CuStack()]
        bb = p.GetBoundingBox()  # 상자를 변수로 잡지 않으면 GetSize 가 해제된 메모리를 가리킴
        return "PAD %s.%s %s %s %s [%s,%s] %s" % (f.GetReference(), p.GetNumber(), p.GetNetname() or "-",
               r2(p.GetPosition().x), r2(p.GetPosition().y), r2(bb.GetWidth()), r2(bb.GetHeight()), "*.Cu" if len(ls) > 2 else ",".join(ls))

    # 1) 부품 모드: 참조마다 위치, 회전, 면, 코트야드 외곽과 패드
    if refs is not None:
        fps = {f.GetReference(): f for f in b.GetFootprints()}
        for r in refs:
            f = fps.get(r)
            if f is None:
                die("부품 없음: %s" % r)
            side = "B" if f.IsFlipped() else "F"
            cy = f.GetCourtyard(pcbnew.B_CrtYd if f.IsFlipped() else pcbnew.F_CrtYd).BBox()
            if cy.GetWidth() == 0:
                cy = f.GetBoundingBox(False)
            print("FP %s %s %s %s %s [%s,%s,%s,%s]" % (r, r2(f.GetPosition().x), r2(f.GetPosition().y), round(f.GetOrientationDegrees(), 1), side,
                  r2(cy.GetLeft()), r2(cy.GetTop()), r2(cy.GetRight()), r2(cy.GetBottom())))
            for p in sorted(f.Pads(), key=lambda p: (len(p.GetNumber()), p.GetNumber())):
                if p.GetLayerSet().CuStack():  # 구리 없는 패드(페이스트 분할 등)는 뺌
                    print(pad_line(f, p))
        return
    box = pcbnew.BOX2I(pcbnew.VECTOR2I(pcbnew.FromMM(min(x0, x1)), pcbnew.FromMM(min(y0, y1))),
                       pcbnew.VECTOR2L(pcbnew.FromMM(abs(x1 - x0)), pcbnew.FromMM(abs(y1 - y0))))
    want = lambda n: pat is None or re.fullmatch(pat, n)
    names = [str(n) for n in b.GetNetsByName()]
    if pat and not any(want(n) for n in names):
        die("--net %s 와 이름 전체가 맞는 넷이 없음%s" % (pat, "".join(", 비슷한 넷 " + n for n in sorted(n for n in names if re.search(pat, n))[:5])))

    # 2) 상자 모드: 패드, 트랙, 비아를 상자와 겹치는 것만 모음 (외곽 사각형 기준)
    out = []
    for f in b.GetFootprints():
        for p in f.Pads():
            if not want(p.GetNetname()) or not p.GetBoundingBox().Intersects(box):
                continue
            if (lid is not None and not p.IsOnLayer(lid)) or not p.GetLayerSet().CuStack():
                continue
            out.append(pad_line(f, p))
    for t in b.GetTracks():
        if not want(t.GetNetname()) or not t.GetBoundingBox().Intersects(box):
            continue
        if t.Type() == pcbnew.PCB_VIA_T:
            out.append("VIA %s %s %s %s" % (t.GetNetname(), r2(t.GetPosition().x), r2(t.GetPosition().y), r2(t.GetWidth(pcbnew.F_Cu))))
        elif lid is None or t.GetLayer() == lid:
            out.append("TRK %s %s (%s,%s) (%s,%s) %s" % (t.GetNetname(), b.GetLayerName(t.GetLayer()), r2(t.GetStart().x), r2(t.GetStart().y),
                       r2(t.GetEnd().x), r2(t.GetEnd().y), r2(t.GetWidth())))

    # 3) 출력
    for s in out[:LIST_MAX]:
        print(s)
    if len(out) > LIST_MAX:
        print("... 외 %d건" % (len(out) - LIST_MAX))
    print("합계 %d (상자 %.2f,%.2f ~ %.2f,%.2f)" % (len(out), x0, y0, x1, y1))


if __name__ == "__main__":
    main(sys.argv)
