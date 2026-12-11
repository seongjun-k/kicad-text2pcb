# 상자 안 구리 목록: 닫힌 보드에서 상자 [x0,y0,x1,y1] 에 걸친 패드, 트랙, 비아를 한 줄씩 (손배선 전 주변 확인용)
# 사용: "$KPY" area.py <board.kicad_pcb> x0,y0,x1,y1 [--layer F.Cu] [--net 정규식]
#   --layer 는 그 층 트랙과 그 층에 있는 패드만 (비아는 항상), --net 은 넷 이름 전체 일치
#   줄 형식(mm): PAD 참조.번호 넷 x y [w,h] 층 / TRK 넷 층 (x,y) (x,y) 폭 / VIA 넷 x y 지름
#   route.py plan 의 "rip" box 와 같은 좌표를 쓰면 지울 대상을 미리 볼 수 있음
#   종료 코드: 0 정상 / 2 실행 못 함(인자, 보드, 층 오류)
import sys, re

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
    except ValueError:
        die("상자 형식은 x0,y0,x1,y1 [mm]: %s" % argv[2])
    opt = lambda k: argv[argv.index(k) + 1] if k in argv and argv.index(k) + 1 < len(argv) else None
    lname, pat = opt("--layer"), opt("--net")
    try:
        import pcbnew
    except ImportError:
        die("pcbnew 를 불러오지 못함 (KiCad 내장 python 으로 실행: kpaths.py 의 python 줄)")
    b = pcbnew.LoadBoard(argv[1])
    if b is None:
        die("보드를 열지 못함: %s" % argv[1])
    lid = None
    if lname:
        lid = b.GetLayerID(lname)
        if lid < 0 or not pcbnew.IsCopperLayer(lid):
            die("구리 층 아님: %s" % lname)
    r2 = lambda v: round(pcbnew.ToMM(v), 3)
    box = pcbnew.BOX2I(pcbnew.VECTOR2I(pcbnew.FromMM(min(x0, x1)), pcbnew.FromMM(min(y0, y1))),
                       pcbnew.VECTOR2L(pcbnew.FromMM(abs(x1 - x0)), pcbnew.FromMM(abs(y1 - y0))))
    want = lambda n: pat is None or re.fullmatch(pat, n)

    # 1) 패드, 트랙, 비아를 상자와 겹치는 것만 모음 (외곽 사각형 기준)
    out = []
    for f in b.GetFootprints():
        for p in f.Pads():
            if not want(p.GetNetname()) or not p.GetBoundingBox().Intersects(box):
                continue
            if lid is not None and not p.IsOnLayer(lid):
                continue
            ls = [b.GetLayerName(l) for l in p.GetLayerSet().CuStack()]
            s = p.GetBoundingBox().GetSize()
            out.append("PAD %s.%s %s %s %s [%s,%s] %s" % (f.GetReference(), p.GetNumber(), p.GetNetname() or "-",
                       r2(p.GetPosition().x), r2(p.GetPosition().y), r2(s.x), r2(s.y), "*.Cu" if len(ls) > 2 else ",".join(ls)))
    for t in b.GetTracks():
        if not want(t.GetNetname()) or not t.GetBoundingBox().Intersects(box):
            continue
        if t.Type() == pcbnew.PCB_VIA_T:
            out.append("VIA %s %s %s %s" % (t.GetNetname(), r2(t.GetPosition().x), r2(t.GetPosition().y), r2(t.GetWidth(pcbnew.F_Cu))))
        elif lid is None or t.GetLayer() == lid:
            out.append("TRK %s %s (%s,%s) (%s,%s) %s" % (t.GetNetname(), b.GetLayerName(t.GetLayer()), r2(t.GetStart().x), r2(t.GetStart().y),
                       r2(t.GetEnd().x), r2(t.GetEnd().y), r2(t.GetWidth())))

    # 2) 출력
    for s in out[:LIST_MAX]:
        print(s)
    if len(out) > LIST_MAX:
        print("... 외 %d건" % (len(out) - LIST_MAX))
    print("합계 %d (상자 %.2f,%.2f ~ %.2f,%.2f)" % (len(out), x0, y0, x1, y1))


if __name__ == "__main__":
    main(sys.argv)
