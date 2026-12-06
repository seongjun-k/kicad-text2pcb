# 라이브 보드(IPC) kipy 작업 묶음 — kce 에 없는 편집. 끝나면 저장한다. 좌표·길이는 mm.
# 사용:
#   python kp.py flip REF...                                  선택 후 KiCad 뒤집기 명령 (IPC flip_items 미지원 우회)
#   python kp.py model REF FILE [--offset x,y,z] [--scale x,y,z] [--rot x,y,z] [--replace]
#                                                             3D 모델 추가 (visible·scale·opacity 를 명시해 0 방지)
#   python kp.py ref REF [--at x,y] [--angle 0|90] [--hide|--show]   참조 문자 위치·각도·숨김
#   python kp.py rm-vias NET... | rm-zones NET... [--layer L]   비아·존 삭제
#   python kp.py zone NET --layer L [--clearance mm] [--outline "x,y x,y ..."]   존 간격·외곽 수정
import sys, argparse, time
from kipy import KiCad
from kipy.errors import ApiError
from kipy.board_types import Footprint3DModel
from kipy.geometry import Vector2, Vector3D, PolyLine, PolyLineNode
from kipy.proto.board.board_types_pb2 import BoardLayer

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
MM = 1e6
def retry(fn, *args):  # 직전 작업 처리 중이면 KiCad가 "busy"를 낸다 — 잠깐 기다렸다 다시
    for _ in range(10):
        try:
            return fn(*args)
        except ApiError as e:
            if "busy" not in str(e):
                raise
            time.sleep(1)
    return fn(*args)
xyz = lambda s: [float(v) for v in s.split(",")]
layer = lambda s: BoardLayer.Value("BL_" + s.replace(".", "_"))
lname = lambda l: BoardLayer.Name(l)[3:].replace("_", ".")

ap = argparse.ArgumentParser()
sp = ap.add_subparsers(dest="cmd", required=True)
sp.add_parser("flip").add_argument("refs", nargs="+")
p = sp.add_parser("model"); p.add_argument("ref"); p.add_argument("file")
p.add_argument("--offset", default="0,0,0"); p.add_argument("--scale", default="1,1,1")
p.add_argument("--rot", default="0,0,0"); p.add_argument("--replace", action="store_true")
p = sp.add_parser("ref"); p.add_argument("ref"); p.add_argument("--at"); p.add_argument("--angle", type=float)
p.add_argument("--hide", action="store_true"); p.add_argument("--show", action="store_true")
for c in ("rm-vias", "rm-zones"):
    p = sp.add_parser(c); p.add_argument("nets", nargs="+"); p.add_argument("--layer")
p = sp.add_parser("zone"); p.add_argument("net"); p.add_argument("--layer", required=True)
p.add_argument("--clearance", type=float); p.add_argument("--outline")
a = ap.parse_args()

k = KiCad(); b = k.get_board()
fps = {f.reference_field.text.value: f for f in retry(b.get_footprints)}
def fp(ref):
    if ref not in fps:
        sys.exit("없는 참조: " + ref)
    return fps[ref]
def zones(nets, lay):
    return [z for z in b.get_zones() if z.net and z.net.name in nets and (lay is None or layer(lay) in z.layers)]

if a.cmd == "flip":
    for r in a.refs:
        b.clear_selection(); b.add_to_selection(fp(r))
        k.run_action("pcbnew.InteractiveEdit.flip")
    b.clear_selection()
    after = {f.reference_field.text.value: f for f in b.get_footprints()}
    for r in a.refs:
        print(r, "→", lname(after[r].layer))
elif a.cmd == "model":
    f = fp(a.ref)
    if a.replace:
        f.definition.items = [i for i in f.definition.items if not isinstance(i, Footprint3DModel)]
    m = Footprint3DModel(); m.filename = a.file
    m.offset = Vector3D.from_xyz(*[v * MM for v in xyz(a.offset)])
    m.scale = Vector3D.from_xyz(*xyz(a.scale)); m.rotation = Vector3D.from_xyz(*xyz(a.rot))
    m.visible = True; m.opacity = 1.0
    f.definition.add_item(m); retry(b.update_items, [f])
    f = {x.reference_field.text.value: x for x in b.get_footprints()}[a.ref]
    print(a.ref, [(x.filename, x.visible, x.opacity, x.scale.x) for x in f.definition.models])
elif a.cmd == "ref":
    f = fp(a.ref); rf = f.reference_field
    if a.at:
        x, y = xyz(a.at); rf.text.position = Vector2.from_xy(round(x * MM), round(y * MM))
    if a.angle is not None:
        rf.text.attributes.angle = a.angle
    if a.hide or a.show:
        rf.visible = a.show
    retry(b.update_items, [f])
    p = rf.text.position
    print(a.ref, "(%.2f,%.2f) %.0f° %s" % (p.x / MM, p.y / MM, rf.text.attributes.angle, "표시" if rf.visible else "숨김"))
elif a.cmd == "rm-vias":
    v = [v for v in b.get_vias() if v.net.name in a.nets]
    b.remove_items(v); print("비아 삭제", len(v))
elif a.cmd == "rm-zones":
    z = zones(a.nets, a.layer)
    b.remove_items(z); print("존 삭제", len(z))
elif a.cmd == "zone":
    z = zones([a.net], a.layer)
    if len(z) != 1:
        sys.exit("존 %d개 — NET·레이어로 하나만 골라야 함" % len(z))
    z = z[0]
    if a.clearance is not None:
        z.clearance = round(a.clearance * MM)
    if a.outline:
        pl = PolyLine()
        for pt in a.outline.split():
            x, y = xyz(pt); pl.append(PolyLineNode.from_xy(round(x * MM), round(y * MM)))
        pl.closed = True
        o = z.outline; o.outline = pl; z.outline = o
    retry(b.update_items, [z]); retry(b.refill_zones)
    print(a.net, a.layer, "간격 %.2f" % (z.clearance / MM), "꼭짓점", len(z.outline.outline))
retry(b.save)
