# 라이브 보드의 패드 좌표·넷·크기(bbox) — 배선 계획 전에 반드시 뽑는다 (추정 금지)
# 사용: python pads.py [REF ...]   (인자 없으면 전 부품)
import sys
from kipy import KiCad

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
b = KiCad().get_board()
want = set(sys.argv[1:])
for fp in sorted(b.get_footprints(), key=lambda f: f.reference_field.text.value):
    ref = fp.reference_field.text.value
    if want and ref not in want:
        continue
    seen = {}
    for p in fp.definition.pads:
        if not p.number or p.number in seen:
            continue
        bb = b.get_item_bounding_box(p)
        seen[p.number] = "%s[%s](%.3f,%.3f) bb x%.2f..%.2f y%.2f..%.2f" % (
            p.number, p.net.name, p.position.x / 1e6, p.position.y / 1e6,
            bb.pos.x / 1e6, (bb.pos.x + bb.size.x) / 1e6, bb.pos.y / 1e6, (bb.pos.y + bb.size.y) / 1e6)
    print(ref, "@(%.2f,%.2f) rot%.0f" % (fp.position.x / 1e6, fp.position.y / 1e6, fp.orientation.degrees))
    for s in seen.values():
        print("   ", s)
