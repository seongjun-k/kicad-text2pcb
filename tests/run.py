# 전체 테스트 — 스크립트들의 --selftest 모음(KiCad 불필요)과 실제 KiCad·kce 로 도는 통합 테스트(없으면 건너뜀)
# 사용: python tests/run.py          (python tests/run.py --selftest 로 이 파일의 자체 점검)
#   자체 점검: scripts 폴더에서 소스에 "--selftest" 가 있는 스크립트를 모두 실행
#   통합 테스트: 임시 폴더에 KiCad 데모 ecc83 을 복사해 실제 kicad-cli·KiCad 내장 Python·kce 로 실행 (모킹 없음)
#     KiCad 는 kpaths 로 찾고, 못 찾거나 kce·파이썬 모듈이 없으면 그 항목은 "건너뜀"(실패로 치지 않음)
#   화면은 항목당 한 줄과 합계. 실행한 명령의 출력은 임시 폴더의 text2pcb_tests.log 에 저장
#   종료 코드: 0 실패 없음(건너뜀 포함), 1 실패 있음
import sys, os, re, io, json, time, shutil, hashlib, tempfile, zipfile, contextlib, itertools, subprocess, importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "plugins" / "text2pcb" / "skills" / "kicad-pcb" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import kpaths

TIMEOUT = 300  # [s] 외부 명령 하나의 제한 시간 (임의 값, 느린 PC 에서 확인 후 조정 필요)
WORKERS = 4    # 동시에 돌릴 시험 수 (KiCad 프로세스 하나가 약 0.3GB)
LOG = Path(tempfile.gettempdir()) / "text2pcb_tests.log"
STATUS = {"PASS", "FAIL", "NO_COVERAGE", "SKIPPED"}  # gate.py 가 쓰는 검사 상태 값
LAYER = {"top_cu": "F.Cu", "bottom_cu": "B.Cu"}      # kce 층 이름 → KiCad 층 이름
TMP, LOGBUF, CACHE = None, [], {}


class Fail(Exception):
    pass


class Skip(Exception):
    pass


def check(ok, msg):
    if not ok:
        raise Fail(msg)


# 1. 외부 명령 실행: (종료 코드, 표준출력, 표준오류). 출력은 로그에 쌓음
def sh(cmd, env=None):
    cmd = [str(c) for c in cmd]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=TIMEOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})})
    except subprocess.TimeoutExpired:
        raise Fail("제한 시간(%ds) 초과: %s" % (TIMEOUT, " ".join(Path(c).name for c in cmd[:3])))
    LOGBUF.append("$ %s\n[종료 코드 %d]\n%s%s" % (" ".join(cmd), r.returncode, r.stdout[-4000:], r.stderr[-4000:]))
    return r.returncode, r.stdout, r.stderr


def tail(out, err):
    return ((err or out).strip().splitlines() or ["출력 없음"])[-1][:100]


def kce(pro, *args):
    rc, out, err = sh(["kce", "--json", "-p", pro, *args])
    try:
        return json.loads(out)
    except ValueError:
        raise Fail("kce %s 실패(종료 코드 %d): %s" % (" ".join(args[:2]), rc, tail(out, err)))


# 2. 시험 보드: 데모 ecc83 을 새 폴더에 복사(ecc83-pp_v2.* 제외)하고 cut 넷의 트랙을 지운 .kicad_pro 경로를 돌려주는 함수
def project(cut=None):
    d = Path(tempfile.mkdtemp(dir=TMP)) / "p"
    shutil.copytree(kpaths.demos() / "ecc83", d, ignore=shutil.ignore_patterns("ecc83-pp_v2.*"))
    pro = d / "ecc83-pp.kicad_pro"
    if cut:
        rc, out, err = sh(["kce", "-p", pro, "pcb", "delete-tracks", "--net", cut])
        check(rc == 0, "kce delete-tracks 실패: " + tail(out, err))
    return pro


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# 3. 시험 대상 넷: 패드 2개에 트랙이 있는 첫 넷의 (이름, 패드 "REF:번호" 목록)을 찾는 함수
def target():
    if "net" not in CACHE:
        nets = kce(project(), "pcb", "nets")
        c = [n for n in nets if len(n["pads"]) == 2 and n["track_length"] > 0]
        check(c, "패드 2개이고 트랙이 있는 넷이 데모에 없음")
        CACHE["net"] = (c[0]["name"], c[0]["pads"], [n for n in nets if n["name"] != c[0]["name"] and n["pads"]])
    return CACHE["net"]


# 4. 패드 하나(좌표 x, y [mm], 구리 층 목록)를 kce 로 읽는 함수
def pad(pro, ref_num):
    ref, num = ref_num.rsplit(":", 1)
    p = next(p for p in kce(pro, "pcb", "footprint", ref)["pads"] if p["number"] == num)
    return dict(xy=(p["x"], p["y"]), layers=[LAYER[l] for l in p["layers"] if l in LAYER])


# 5. 두 점을 45° 배수 선분으로 잇는 꼭짓점 목록(대각선 뒤 직선)을 돌려주는 함수
def path45(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    m = min(abs(dx), abs(dy))
    if m == 0 or abs(dx) == abs(dy):
        return [list(a), list(b)]
    return [list(a), [round(a[0] + m * (1 if dx > 0 else -1), 6), round(a[1] + m * (1 if dy > 0 else -1), 6)], list(b)]


def plan_file(net, layer, a, b):
    f = TMP / ("plan%d.json" % len(list(TMP.glob("plan*.json"))))
    f.write_text(json.dumps({"routes": [{"net": net, "layer": layer, "width": 0.25, "pts": path45(a, b)}]}), encoding="utf-8")
    return f


def py(*a):
    return sh([sys.executable, *a])


def kpy(*a):
    return sh([kpaths.python(), *a])


# 6. 항목: 자체 점검 / 통합 테스트
def t_selftest(p):
    rc, out, err = py(p, "--selftest")
    check(rc == 0, "종료 코드 %d: %s" % (rc, tail(out, err)))


def t_kpaths():
    rc, out, err = py(SCRIPTS / "kpaths.py")
    check(rc == 0, "종료 코드 %d: %s" % (rc, tail(out, err)))


def t_doctor():
    rc, out, err = py(SCRIPTS / "doctor.py")
    check(rc == 0, "종료 코드 %d: %s" % (rc, tail(out, err)))


def t_drc():
    net = target()[0]
    rc, out, err = py(SCRIPTS / "drc.py", project().with_suffix(".kicad_pcb"))
    check(rc == 0, "원본 종료 코드 %d (0 기대): %s" % (rc, tail(out, err)))
    rc, out, err = py(SCRIPTS / "drc.py", project(cut=net).with_suffix(".kicad_pcb"))
    check(rc == 1, "트랙 삭제 뒤 종료 코드 %d (1 기대): %s" % (rc, tail(out, err)))


def run_gate(pro):
    rc, out, err = py(SCRIPTS / "gate.py", pro)
    check(rc in (0, 1), "종료 코드 %d (0 또는 1 기대): %s" % (rc, tail(out, err)))
    g = pro.parent / "gate.json"
    check(g.is_file(), "gate.json 없음")
    return json.loads(g.read_text(encoding="utf-8"))["checks"]


def t_gate():
    checks = run_gate(project())
    names = [c["name"] for c in checks]
    check(len(names) == 12 and len(set(names)) == 12, "검사 이름 12개 아님(차동쌍과 비아가 없는 보드): %s" % names)
    check(any(c["name"] == "나사 홀 접지" and c["violations"] == 4 for c in checks), "넷에 안 붙은 도금 나사 홀 P5~P8 을 못 잡음: %s" % names)
    check(checks[-2]["name"] == "배선 각도" and checks[-2]["status"] != "SKIPPED", "boardcheck.py 가 돌지 않음: %s" % checks[-2])
    check(checks[-1]["name"] == "핀-패드 번호" and checks[-1]["status"] == "PASS", "핀-패드 번호 검사 이상: %s" % checks[-1])
    check(all(c["status"] in STATUS for c in checks), "정해진 값 밖의 상태: %s" % [c["status"] for c in checks])
    st = {c["name"]: c["status"] for c in run_gate(project(cut=target()[0]))}
    check(st.get("미연결(DRC)") == "FAIL", "트랙 삭제 뒤 미연결(DRC) 상태 %s (FAIL 기대)" % st.get("미연결(DRC)"))


def t_route():
    net, pads, others = target()
    cut = project(cut=net)
    a, b = pad(cut, pads[0]), pad(cut, pads[1])
    c = pad(cut, others[0]["pads"][0])
    common = [l for l in a["layers"] if l in b["layers"] and l in c["layers"]]
    check(common, "두 패드가 공통 구리 층이 없음")
    pcb = str(cut.with_suffix(".kicad_pcb"))
    # 6-1) 지운 넷을 패드 좌표로 다시 이음: --check 를 통과하는 층으로 생성하면 그 넷 미연결 0
    for layer in common:
        plan = plan_file(net, layer, a["xy"], b["xy"])
        if kpy(SCRIPTS / "route.py", plan, "--board", pcb, "--check")[0] == 0:
            break
    else:
        raise Fail("간격 검사를 통과하는 재배선 경로를 찾지 못함(층 %s)" % common)
    rc, out, err = kpy(SCRIPTS / "route.py", plan, "--board", pcb)
    check(rc == 0 and "%s: 미연결 0" % net in out, "재배선 종료 코드 %d, 출력에 '%s: 미연결 0' 없음: %s" % (rc, net, tail(out, err)))
    check(Path(pcb + ".bak").is_file(), "저장했는데 %s.bak 이 없음" % pcb)
    # 6-3) area.py: 첫 패드 둘레 0.3mm 상자에 그 패드와 방금 그린 넷 트랙이 나옴
    x, y = a["xy"]
    rc, out, err = kpy(SCRIPTS / "area.py", pcb, "%s,%s,%s,%s" % (x - 0.3, y - 0.3, x + 0.3, y + 0.3))
    want = "PAD %s.%s %s " % (*pads[0].rsplit(":", 1), net)
    check(rc == 0 and want in out and "TRK %s " % net in out, "area.py 종료 코드 %d, '%s' 와 그 넷 TRK 줄 없음: %s" % (rc, want, tail(out, err)))
    rc, out, err = kpy(SCRIPTS / "area.py", pcb, pads[0].rsplit(":", 1)[0])
    check(rc == 0 and out.startswith("FP ") and want in out, "area.py 부품 모드 종료 코드 %d, FP 줄이나 '%s' 없음: %s" % (rc, want, tail(out, err)))
    # 6-4) plan "rip" 으로 방금 그린 넷을 지우고 다시 잇지 않으면 종료 코드 1, 그 넷 미연결 1 이상, 보드 파일 그대로
    rip = TMP / "rip.json"
    rip.write_text(json.dumps({"routes": [], "rip": [{"net": net}]}), encoding="utf-8")
    before = sha(pcb)
    rc, out, err = kpy(SCRIPTS / "route.py", rip, "--board", pcb)
    check(rc == 1 and re.search(r"%s: 미연결 [1-9]" % re.escape(net), out) and "부분 제거" in out and "저장 안 함" in out,
          "rip 종료 코드 %d, 출력에 '%s: 미연결 N(>0)' 나 '저장 안 함' 없음: %s" % (rc, net, tail(out, err)))
    check(sha(pcb) == before, "rip 뒤 미연결이 늘었는데 보드 파일이 바뀜")
    # 6-5) 보드 외곽 밖 트랙: 종료 코드 1, '외곽 밖' 위반, 보드 파일 그대로
    rc, out, err = kpy(SCRIPTS / "route.py", plan_file(net, common[0], (a["xy"][0] + 500, a["xy"][1]), (a["xy"][0] + 510, a["xy"][1])), "--board", pcb)
    check(rc == 1 and "외곽 밖" in out, "외곽 밖 plan 종료 코드 %d, '외곽 밖' 없음: %s" % (rc, tail(out, err)))
    check(sha(pcb) == before, "외곽 밖 plan 인데 보드 파일이 바뀜")
    # 6-2) 다른 넷 패드 위로 가는 plan: 종료 코드 1, 보드 파일 그대로
    base = project().with_suffix(".kicad_pcb")
    before = sha(base)
    rc, out, err = kpy(SCRIPTS / "route.py", plan_file(net, common[0], a["xy"], c["xy"]), "--board", base)
    m = re.search(r"간격 검사: .* · 위반 (\d+)", out)
    check(rc == 1 and m and int(m.group(1)) > 0, "다른 넷 패드 위 plan 종료 코드 %d (간격 위반 1 기대): %s" % (rc, tail(out, err)))
    check(sha(base) == before, "간격 위반인데 보드 파일이 바뀜")


def t_layout():
    rc, out, err = kpy(SCRIPTS / "layout.py", "check", project().with_suffix(".kicad_pcb"))
    check(rc in (0, 1), "종료 코드 %d (0 또는 1 기대): %s" % (rc, tail(out, err)))
    # 미리 숨긴 참조 문자는 silk 가 다시 놓지 않으므로 마지막 줄 전체 목록에 나와야 함
    pro = project()
    ref = kce(pro, "pcb", "footprints")[0]["reference"]
    rc, out, err = sh(["kce", "-p", pro, "pcb", "set-field", ref, "Reference", ref, "--hidden"])
    check(rc == 0, "kce set-field --hidden 실패: " + tail(out, err))
    rc, out, err = kpy(SCRIPTS / "layout.py", "silk", pro.with_suffix(".kicad_pcb"))
    m = re.search(r"참조 문자가 안 보이는 부품 전체[^:]*: (.*)", out)
    check(rc in (0, 1) and m and ref in m.group(1).split(", "), "silk 전체 숨김 목록에 %s 없음: %s" % (ref, tail(out, err)))
    # pins: --name 으로 준 핀 이름표가 놓이거나(보드에 한 번) 못 놓은 핀 목록에 나오고, 다시 실행해도 겹쳐 쌓이지 않음
    _, pads, _ = target()
    pref, num = pads[0].rsplit(":", 1)
    pcb = pro.with_suffix(".kicad_pcb")
    for _ in range(2):
        rc, out, err = kpy(SCRIPTS / "layout.py", "pins", pcb, pref, "--back", "--name", "%s.%s=TSTA" % (pref, num))
        n = pcb.read_text(encoding="utf-8").count('"TSTA"')
        m = re.search(r"못 놓은 핀: (.*)", out)
        check(rc in (0, 1) and m and (n == 1 or (n == 0 and "%s.%s" % (pref, num) in m.group(1).split(", "))),
              "pins 종료 코드 %d, 이름표 %d개: %s" % (rc, n, tail(out, err)))


def t_place():
    pro = project()
    rc, out, err = py(SCRIPTS / "place.py", pro, "--size", "120,90", "--dry-run")
    check(rc in (0, 1), "종료 코드 %d (0 또는 1 기대): %s" % (rc, tail(out, err)))
    f = pro.parent / "place.json"
    check(f.is_file(), "place.json 없음")
    steps = [s["args"] for s in json.loads(f.read_text(encoding="utf-8"))["steps"]]
    n = len(kce(pro, "pcb", "footprints"))
    check(steps[0][:3] == ["pcb", "outline", "rect"], "첫 단계가 외곽이 아님: %s" % steps[0])
    check(sum(1 for s in steps if s[1] == "move") >= n - 1, "이동 단계 %d개, 풋프린트 %d개" % (sum(1 for s in steps if s[1] == "move"), n))



def t_zonestitch():
    # 6-6) 데모 GND 존을 B.Cu 왼쪽, F.Cu 오른쪽으로 나눠(가운데 겹침, GND 패드는 겹침 밖) 섬을 만들고 비아 하나로 이음
    pro = project()
    pcb = str(pro.with_suffix(".kicad_pcb"))
    rc, out, err = kpy(SCRIPTS / "zonestitch.py", pcb)
    check(rc == 0 and "GND: 끊긴 곳 없음" in out, "원본 데모 종료 코드 %d, 'GND: 끊긴 곳 없음' 없음: %s" % (rc, tail(out, err)))
    for args in (["delete", "--net", "GND"], ["add", "--net", "GND", "--layer", "B.Cu", "--rect", "110,85,25,50"],
                 ["add", "--net", "GND", "--layer", "F.Cu", "--rect", "131,85,50,50"]):
        rc, o, e = sh(["kce", "-p", pro, "pcb", "zone", *args])
        check(rc == 0, "kce zone %s 실패: %s" % (args[0], tail(o, e)))
    rc, out, err = kpy(SCRIPTS / "zonestitch.py", pcb)
    check(rc == 0 and "GND: 덩어리 2 → 1 (비아 1개)" in out, "나눈 존 종료 코드 %d, 'GND: 덩어리 2 → 1' 없음: %s" % (rc, tail(out, err)))
    rc, out, err = kpy(SCRIPTS / "route.py", pro.parent / "stitch.json", "--board", pcb)
    check(rc == 0 and "GND: 미연결 0" in out, "stitch.json 삽입 종료 코드 %d, 'GND: 미연결 0' 없음: %s" % (rc, tail(out, err)))


def t_current():
    # 6-7) 트랙 하나로 이어진 넷: 0.1A 는 통과(저항 출력), 100A 는 온도 초과, 트랙을 지우면 이어지지 않음
    net, pads, _ = target()
    spec = "%s:%s:%s:" % (net, *(p.replace(":", ".") for p in pads))
    for pro, amps, want, text in ((project(), "0.1", 0, "PASS"), (project(), "100", 1, "FAIL 경로"), (project(net), "0.1", 1, "이어지지 않음")):
        rc, out, err = kpy(SCRIPTS / "current.py", pro.with_suffix(".kicad_pcb"), "--path", spec + amps)
        check(rc == want and text in out, "%s A 종료 코드 %d (%d 기대), '%s' 없음: %s" % (amps, rc, want, text, tail(out, err)))


def t_gnd_plane():
    # 6-8) 4층으로 늘리고 In1.Cu 를 GND 존으로 채운 보드: 신호 트랙이 없으면 통과, In1.Cu 에 트랙을 놓으면 넷 이름이 잡힘
    net, pads, _ = target()
    pro = project()
    pcb = pro.with_suffix(".kicad_pcb")
    for args in (["set-layers", "4"], ["zone", "add", "--net", "GND", "--layer", "In1.Cu"]):
        rc, o, e = sh(["kce", "-p", pro, "pcb", *args])
        check(rc == 0, "kce pcb %s 실패: %s" % (args[0], tail(o, e)))
    a = pad(pro, pads[0])["xy"]
    for want in ([], ["In1.Cu %s" % net]):
        rc, out, err = kpy(SCRIPTS / "boardcheck.py", pcb)
        check(rc == 0, "boardcheck 종료 코드 %d: %s" % (rc, tail(out, err)))
        gp = json.loads(out)["gnd_plane"]
        check(gp["layers"] == ["In1.Cu"] and [c.rsplit(" ", 1)[0] for c in gp["cross"]] == want, "gnd_plane %s (%s 기대)" % (gp, want))
        if not want:
            rc, o, e = kpy(SCRIPTS / "route.py", plan_file(net, "In1.Cu", a, (a[0] + 1, a[1])), "--board", pcb)
            check(rc == 0, "route.py 삽입 실패: %s" % tail(o, e))


TAP = r"""
import os, sys, pcbnew
V = pcbnew.VECTOR2I_MM
b = pcbnew.BOARD()
nets = {n: pcbnew.NETINFO_ITEM(b, n) for n in ("VDDA", "GND")}
for n in nets.values(): b.Add(n)
r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT); r.SetLayer(pcbnew.Edge_Cuts); r.SetStart(V(0, 0)); r.SetEnd(V(60, 60)); b.Add(r)
def part(ref, value, lib, x, y, pads):
    f = pcbnew.FOOTPRINT(b); f.SetReference(ref); f.SetValue(value); f.SetFPID(pcbnew.LIB_ID(*lib)); f.SetPosition(V(x, y)); b.Add(f)
    for i, (net, dx) in enumerate(pads):
        p = pcbnew.PAD(f); p.SetNumber(str(i + 1)); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(pcbnew.PAD.SMDMask()); p.SetSize(V(1, 1))
        f.Add(p); p.SetPosition(V(x + dx, y)); p.SetNet(nets[net])
part("U1", "PHY", ("Lib", "QFN"), 50, 30, [("VDDA", 0), ("GND", 2)])
part("J1", "RJ45", ("Lib", "RJ45_X"), 10, 30, [("VDDA", 0), ("GND", 10)])
part("C1", "100nF", ("Lib", "C"), float(sys.argv[2]), 30, [("VDDA", 0), ("GND", 1.6)])
for n in ["GA"] + ["G%d" % i for i in range(6)]:
    nets[n] = pcbnew.NETINFO_ITEM(b, n); b.Add(nets[n])
for i in range(6): part("Q%d" % (i + 1), "FET", ("Lib", "TDSON-8"), 5 + 4 * i, 5, [("GND", 0), ("GND", 0.5), ("GND", 1), ("G%d" % i, 1.5)])
part("R1", "10", ("Lib", "R"), 40, 5, [("G0", 0), ("GA", 1.6)])  # 게이트 저항 건너도 세어야 6개
part("U2", "DRV", ("Lib", "QFN"), float(sys.argv[2]) - 7, 12, [("GA", 0)] + [("G%d" % i, i) for i in range(1, 6)])
part("J2", "LCD", ("Lib", "FPC"), 10, 50, [("VDDA", 0), ("GND", 10)])
for i in (2, 3): part("C%d" % i, "100nF", ("Lib", "C"), 22, 46 + 2 * i, [("VDDA", 0), ("GND", 1.6)])
part("Q7", "FET", ("Lib", "VSON-8_NexFET"), 50, 50, [("VDDA", 0), ("GND", 2)])
part("C4", "100nF", ("Lib", "C"), 50, 48, [("VDDA", 0), ("GND", 1.6)])
for n in ("/SW", "+5V"):
    nets[n] = pcbnew.NETINFO_ITEM(b, n); b.Add(nets[n])
part("L1", "10uH", ("Lib", "L"), 60, 50, [("/SW", 0), ("+5V", 4)])
part("C8", "22uF", ("Lib", "C"), 64 + (0 if float(sys.argv[2]) < 30 else 15), 53, [("+5V", 0), ("GND", 1.6)])
part("D9", "SS34", ("Lib", "D"), 57 if float(sys.argv[2]) < 30 else 45, 52, [("/SW", 0), ("GND", 4)])
part("U9", "BUCK", ("Lib", "SOT"), 56 if float(sys.argv[2]) < 30 else 68, 50, [("/SW", 0)])
part("U3", "MCU", ("Lib", "QFN"), 22, 36, [("VDDA", 0), ("GND", 1)] + [("G0", 1 + i) for i in range(1, 6)])
pcbnew.SaveBoard(sys.argv[1], b)
sys.stdout.flush(); os._exit(0)
"""


def t_tap():
    # 6-9) RJ45 센터탭 커패시터: 잭 몸체 옆이면 IC 핀에서 멀어도 통과, 잭에서도 멀면 디커플링 위반
    #      3상 게이트 드라이버 U2: MOSFET 줄 가운데(x=15)면 통과, 줄 밖(x=28)이면 위반
    d = tempfile.mkdtemp(dir=TMP)
    gen, pcb = Path(d) / "gen.py", Path(d) / "b.kicad_pcb"
    gen.write_text(TAP, encoding="utf-8")
    for x, want in ((22, False), (35, True)):
        rc, out, err = kpy(gen, pcb, str(x))
        check(pcb.is_file(), "시험 보드 생성 실패: %s" % tail(out, err))
        rc, out, err = kpy(SCRIPTS / "layout.py", "check", pcb)
        check(rc in (0, 1) and ("C1(100nF)" in out) == want, "C1 x=%d: 위반 %s 기대: %s" % (x, want, tail(out, err)))
        check(("U2(DRV)" in out) == want and ("커넥터 J1 몸체에서" in out) == want, "U2 x=%d: 위반 %s 기대: %s" % (x - 7, want, tail(out, err)))
        check(("U3(MCU)" in out) == want, "U3 (C1 x=%d, 가까운 커패시터): 위반 %s 기대: %s" % (x, want, tail(out, err)))
        check(("L1: 스위칭 노드 /SW" in out) == want, "L1 (U9 가 %s): 위반 %s 기대: %s" % ("출력 쪽" if want else "SW 쪽", want, tail(out, err)))
        check(("L1: 출력 커패시터 까지" in out) == want and ("D9: IC 의 SW 핀 까지" in out) == want, "C8, D9 거리: 위반 %s 기대: %s" % (want, tail(out, err)))
        check("C4(100nF)" not in out, "MOSFET Q7 옆 커패시터는 IC 에서 멀어도 통과해야 함: %s" % tail(out, err))
        # 다른 커넥터 옆은 하나까지만 커넥터 몫, 둘째는 위반
        check(sum("C%d(100nF)" % i in out for i in (2, 3)) == 1, "J2 옆 커패시터 2개 중 1개만 위반 기대: %s" % tail(out, err))


CARD = r"""
import os, sys, pcbnew
V = pcbnew.VECTOR2I_MM
b = pcbnew.BOARD()
r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT); r.SetLayer(pcbnew.Edge_Cuts); r.SetStart(V(0, 0)); r.SetEnd(V(60, 60)); b.Add(r)
f = pcbnew.FOOTPRINT(b); f.SetReference("J1"); f.SetValue("SD"); f.SetFPID(pcbnew.LIB_ID("Connector_Card", "microSD_X")); b.Add(f)
g = pcbnew.PCB_SHAPE(f, pcbnew.SHAPE_T_RECT); g.SetLayer(pcbnew.F_Fab); g.SetStart(V(-6, -9)); g.SetEnd(V(6, 6)); g.SetWidth(0); f.Add(g)
for i, y in enumerate((-5, 5)):
    p = pcbnew.PAD(f); p.SetNumber(str(i + 1)); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(pcbnew.PAD.SMDMask()); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetSize(V(11, 1)); f.Add(p); p.SetPosition(V(0, y))
f.SetOrientationDegrees(float(sys.argv[2])); f.SetPosition(V(float(sys.argv[3]), 30))
u = pcbnew.FOOTPRINT(b); u.SetReference("U5"); u.SetFPID(pcbnew.LIB_ID("Lib", "X")); b.Add(u)  # 뒷면 부품과 그 위 앞면 글자: 다른 면이라 위반이 아님
g = pcbnew.PCB_SHAPE(u, pcbnew.SHAPE_T_RECT); g.SetLayer(pcbnew.F_Fab); g.SetStart(V(-5, -5)); g.SetEnd(V(5, 5)); g.SetWidth(0); u.Add(g)
u.Reference().SetVisible(False); u.SetPosition(V(20, 30)); u.Flip(V(20, 30), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
t = pcbnew.PCB_TEXT(b); t.SetText("FRONT"); t.SetLayer(pcbnew.F_SilkS); t.SetTextSize(V(1, 1)); t.SetTextThickness(pcbnew.FromMM(0.15)); t.SetPosition(V(20, 30)); b.Add(t)
pcbnew.SaveBoard(sys.argv[1], b)
sys.stdout.flush(); os._exit(0)
"""


def t_entry():
    # 6-9-1) 오른쪽 변에 붙은 카드 소켓: 입구(카드 윤곽이 나온 쪽)가 위를 보면 위반, 오른쪽으로 돌리면 통과
    d = tempfile.mkdtemp(dir=TMP)
    gen, pcb = Path(d) / "gen.py", Path(d) / "b.kicad_pcb"
    gen.write_text(CARD, encoding="utf-8")
    for rot, x, want in ((0, 53.9, True), (270, 50.9, False)):
        rc, out, err = kpy(gen, pcb, str(rot), str(x))
        check(pcb.is_file(), "시험 보드 생성 실패: %s" % tail(out, err))
        rc, out, err = kpy(SCRIPTS / "layout.py", "check", pcb)
        check(rc in (0, 1) and ("배치 커넥터 방향" in out) == want and "배치 가장자리" not in out, "%d도: 방향 위반 %s 기대: %s" % (rot, want, tail(out, err)))
        check("U5 몸체 밑" not in out, "앞면 글자를 뒷면 부품과 비교함: %s" % tail(out, err))


FAN = r"""
import os, sys, pcbnew
V = pcbnew.VECTOR2I_MM
b = pcbnew.BOARD(); b.SetCopperLayerCount(4)
r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT); r.SetLayer(pcbnew.Edge_Cuts); r.SetStart(V(0, 0)); r.SetEnd(V(40, 40)); b.Add(r)
g, a = pcbnew.NETINFO_ITEM(b, "GND"), pcbnew.NETINFO_ITEM(b, "/A"); b.Add(g); b.Add(a)
def area(parent, layers, pts, net=None):
    z = pcbnew.ZONE(parent); s = pcbnew.LSET(); [s.AddLayer(l) for l in layers]; z.SetLayerSet(s)
    if net: z.SetNet(net)
    else:
        z.SetIsRuleArea(True); z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True); z.SetDoNotAllowZoneFills(True); z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
    o = z.Outline(); o.NewOutline(); [o.Append(V(*p)) for p in pts]; parent.Add(z)
box = lambda x, y, X, Y: ((x, y), (X, y), (X, Y), (x, Y))
for i in range(4):
    f = pcbnew.FOOTPRINT(b); f.SetReference("C%d" % (i + 1)); b.Add(f)
    for n, dx, net in (("1", 0, a), ("2", 1.6, g)):
        p = pcbnew.PAD(f); p.SetNumber(n); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(pcbnew.PAD.SMDMask()); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetSize(V(0.8, 0.9)); p.SetNet(net); f.Add(p); p.SetPosition(V(8 + dx, 6 + 8 * i))
u = pcbnew.FOOTPRINT(b); u.SetReference("U1"); b.Add(u)  # 안테나 모듈: 금지 영역이 풋프린트 안에 있음, C2 와 C3 사이를 막음
area(u, [pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu], box(5, 17, 11, 19))
q = pcbnew.FOOTPRINT(b); q.SetReference("U2"); q.SetFPID(pcbnew.LIB_ID("Package_DFN_QFN", "QFN-4-1EP")); b.Add(q)
for i, (dx, dy, w, h) in enumerate(((-2, 0, 0.4, 0.8), (2, 0, 0.4, 0.8), (0, -2, 0.8, 0.4), (0, 2, 0.8, 0.4), (0, 0, 3, 3))):
    p = pcbnew.PAD(q); p.SetNumber(str(i + 1)); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(pcbnew.PAD.SMDMask()); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetSize(V(w, h)); q.Add(p); p.SetPosition(V(27 + dx, 20 + dy))
    if i == 4: p.SetNet(g)
for l in (pcbnew.F_Cu, pcbnew.In1_Cu): area(b, [l], box(0.5, 0.5, 39.5, 39.5), g)
v = pcbnew.PCB_VIA(b); v.SetPosition(V(37, 37)); v.SetWidth(pcbnew.FromMM(0.6)); v.SetDrill(pcbnew.FromMM(0.3)); v.SetNet(g); b.Add(v)
if len(sys.argv) > 2:
    t = pcbnew.PCB_TRACK(b); t.SetStart(V(8, 14)); t.SetEnd(V(8, 22)); t.SetLayer(pcbnew.F_Cu); t.SetWidth(pcbnew.FromMM(0.2)); t.SetNet(a); b.Add(t)
pcbnew.SaveBoard(sys.argv[1], b); b = pcbnew.LoadBoard(sys.argv[1])  # 메모리에서 만든 보드를 바로 채우면 pcbnew 가 죽음
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(sys.argv[1], b)
sys.stdout.flush(); os._exit(0)
"""


def t_fan():
    # 6-9-2) 바깥층과 내층 GND 존을 모두 채운 4층 보드, GND 비아는 구석에 하나: 패드 4개가 저마다 비아를 받아야 함
    #        풋프린트 안의 금지 영역(안테나)은 routegen 이 돌아가고, 가로지른 선은 route.py --check 와 boardcheck.py 가 잡음
    d = tempfile.mkdtemp(dir=TMP)
    gen, pcb, plan = Path(d) / "gen.py", Path(d) / "b.kicad_pcb", Path(d) / "plan.json"
    gen.write_text(FAN, encoding="utf-8")
    rc, out, err = kpy(gen, pcb)
    check(pcb.is_file(), "시험 보드 생성 실패: %s" % tail(out, err))
    rc, out, err = kpy(SCRIPTS / "routegen.py", pcb, "--nets", ".+", "--out", plan)
    check(rc == 0 and "팬아웃 5개(GND 5)" in out and "바닥 패드 열 비아" in out, "GND 패드마다 비아가 있어야 함, 종료 코드 %d: %s" % (rc, tail(out, err)))
    rc, out, err = kpy(SCRIPTS / "route.py", plan, "--board", pcb, "--check")
    check(rc == 0 and "금지 영역" not in out, "금지 영역을 돌아가야 함, 종료 코드 %d: %s" % (rc, tail(out, err)))
    plan.write_text(json.dumps({"routes": [{"net": "/A", "layer": "F.Cu", "width": 0.2, "pts": [[8, 14], [8, 22]]}]}), encoding="utf-8")
    rc, out, err = kpy(SCRIPTS / "route.py", plan, "--board", pcb, "--check")
    check(rc == 1 and "금지 영역" in out and "U1 풋프린트" in out, "금지 영역을 지난 선을 못 잡음, 종료 코드 %d: %s" % (rc, tail(out, err)))
    rc, out, err = kpy(SCRIPTS / "boardcheck.py", pcb)
    check(rc == 0 and len(json.loads(out)["ep"]["few"]) == 1, "비아 없는 바닥 패드를 못 잡음: %s" % tail(out, err))
    for extra, want in ((), 0), (("선",), 1):
        kpy(gen, pcb, *extra)
        rc, out, err = kpy(SCRIPTS / "boardcheck.py", pcb)
        check(rc == 0 and len(json.loads(out)["keepout"]["inside"]) == want, "boardcheck 금지 영역 %d건 기대: %s" % (want, tail(out, err)))


REPL = r"""
import os, sys, pcbnew
V = pcbnew.VECTOR2I_MM
b = pcbnew.BOARD()
nets = {n: pcbnew.NETINFO_ITEM(b, n) for n in ("+5V", "GND", "A1", "A2", "OUT1", "OUT2")}
for n in nets.values(): b.Add(n)
r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT); r.SetLayer(pcbnew.Edge_Cuts); r.SetStart(V(0, 0)); r.SetEnd(V(60, 60)); b.Add(r)
def part(ref, value, lib, x, y, pads):
    f = pcbnew.FOOTPRINT(b); f.SetReference(ref); f.SetValue(value); f.SetFPID(pcbnew.LIB_ID("Lib", lib)); f.SetPosition(V(x, y)); b.Add(f)
    for i, (net, dx) in enumerate(pads):
        p = pcbnew.PAD(f); p.SetNumber(str(i + 1)); p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(pcbnew.PAD.SMDMask()); p.SetSize(V(0.6, 0.6))
        f.Add(p); p.SetPosition(V(x + dx, y)); p.SetNet(nets[net])
for k, x, y in (("1", 10, 10), ("2", 40, 40)):
    part("U" + k, "DRV", "SOT", x, y, [("+5V", 0), ("GND", 1), ("A" + k, 2)])
    part("R" + k, "10k", "R", x + 6 if k == "1" else 50, y if k == "1" else 5, [("A" + k, 0), ("OUT" + k, 1.6)])
part("J1", "OUT", "J", 30, 55, [("OUT1", 0), ("OUT2", 2), ("+5V", 4), ("GND", 6)])
t = pcbnew.PCB_TRACK(b); t.SetStart(V(12, 10)); t.SetEnd(V(16, 10)); t.SetWidth(pcbnew.FromMM(0.2)); t.SetLayer(pcbnew.F_Cu); t.SetNet(nets["A1"]); b.Add(t)
v = pcbnew.PCB_VIA(b); v.SetPosition(V(11, 11)); v.SetWidth(pcbnew.FromMM(0.6)); v.SetDrill(pcbnew.FromMM(0.3)); v.SetNet(nets["GND"]); b.Add(v)
pcbnew.SaveBoard(sys.argv[1], b)
sys.stdout.flush(); os._exit(0)
"""
REPL_READ = r"""
import os, sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1]); mm = pcbnew.ToMM; r = lambda v: "%g,%g" % (round(mm(v.x), 3), round(mm(v.y), 3))
f = b.FindFootprintByReference("R2"); print("R2", r(f.GetPosition()), f.GetOrientationDegrees())
print("\n".join(sorted("%s %s %s" % (t.GetNetname(), r(t.GetStart()), r(t.GetEnd())) for t in b.GetTracks())))
sys.stdout.flush(); os._exit(0)
"""


def t_replicate():
    # U1/R1 과 그 선, GND 비아를 90도 돌린 U2 자리로 복제. 두 번 실행해도 선이 늘지 않아야 함
    d = Path(tempfile.mkdtemp(dir=TMP))
    pcb = d / "b.kicad_pcb"
    (d / "gen.py").write_text(REPL, encoding="utf-8"); (d / "read.py").write_text(REPL_READ, encoding="utf-8")
    kpy(d / "gen.py", pcb)
    for _ in range(2):
        rc, out, err = kpy(SCRIPTS / "replicate.py", pcb, "--src", "U1,R1", "--anchor", "U1", "--to", "U2=40,40,90")
        check(rc == 0, "종료 코드 %d: %s" % (rc, tail(out, err)))
        rc, out, err = kpy(d / "read.py", pcb)
        got = out.split("\n")
        want = ["R2 40,34 90.0", "A1 12,10 16,10", "A2 40,38 40,34", "GND 11,11 11,11", "GND 41,39 41,39"]
        check([l.strip() for l in got if l.strip()] == want, "복제 결과 %s, 기대 %s" % (got, want))
    rc, out, err = kpy(SCRIPTS / "replicate.py", pcb, "--src", "U1,R1", "--anchor", "U1", "--to", "J1")
    check(rc == 2, "회로가 다른 부품으로 복제: 종료 코드 %d, 2 기대: %s" % (rc, tail(out, err)))


# 7. order.py 결과 폴더는 한 번만 만들어 bom_xlsx 항목이 씀. 만들지 못하면 order 항목이 실패로 잡히므로 bom_xlsx 는 건너뜀
def order_dir():
    if "order" not in CACHE:
        out = TMP / "order"
        rc, o, e = py(SCRIPTS / "order.py", project(), "-o", out)
        CACHE["order"] = (out, None if rc == 0 else "종료 코드 %d: %s" % (rc, tail(o, e)))
    if CACHE["order"][1]:
        raise Fail(CACHE["order"][1])
    return CACHE["order"][0]


def t_order():
    files = [f.name for f in order_dir().iterdir()]
    check(len(files) == 3, "주문 폴더 파일 %d개 (3개 기대): %s" % (len(files), files))


def t_bom_xlsx():
    try:
        d = order_dir()
    except Fail:
        raise Skip("order.py 결과 없음")
    bom = next(iter(d.glob("*-bom.csv")), None)
    check(bom, "주문 폴더에 BOM csv 없음")
    x = TMP / "BOM.xlsx"
    rc, out, err = py(SCRIPTS / "bom_xlsx.py", bom, "-o", x)
    check(rc == 0 and x.is_file(), "종료 코드 %d: %s" % (rc, tail(out, err)))
    with zipfile.ZipFile(x) as z:
        n = len(re.findall(r"<sheet ", z.read("xl/workbook.xml").decode("utf-8")))
    check(n == 2, "시트 %d개 (2개 기대)" % n)


def t_pins():
    out_md = TMP / "pins.md"
    rc, out, err = py(SCRIPTS / "pins.py", project(), "-o", out_md)
    check(rc == 0 and out_md.is_file(), "종료 코드 %d: %s" % (rc, tail(out, err)))
    rows = [l for l in out_md.read_text(encoding="utf-8").splitlines() if l.startswith("| ") and not l.startswith("| 핀 번호")]
    check(rows, "pins.md 에 표 줄 없음")


def t_render():
    png = TMP / "board.png"
    # 열려 있는 KiCad 의 보드를 저장해 버리지 않도록 kipy 가 없는 소켓을 보게 함
    rc, out, err = sh([sys.executable, SCRIPTS / "render.py", project().with_suffix(".kicad_pcb"), png],
                      env={"KICAD_API_SOCKET": str(TMP / "no.sock")})
    check(rc == 0 and png.is_file(), "종료 코드 %d: %s" % (rc, tail(out, err)))
    check(png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "PNG 파일이 아님")
    # --box: 패드 둘레 2mm 상자 → 80px/mm 로 160x160, 흰색 아닌(구리) 픽셀이 10% 넘음 (스루홀 패드라 가운데는 구멍)
    from PIL import Image
    net, pads, _ = target()
    x, y = pad(project(), pads[0])["xy"]
    rc, out, err = sh([sys.executable, SCRIPTS / "render.py", project().with_suffix(".kicad_pcb"), png, "--no-save", "--layers", "F.Cu,B.Cu",
                       "--box", "%s,%s,%s,%s" % (x - 1, y - 1, x + 1, y + 1)])
    im = Image.open(png).convert("RGB") if rc == 0 else None
    ink = im and sum(n for n, c in im.getcolors(im.width * im.height) if c != (255, 255, 255)) / (im.width * im.height)
    check(im and abs(im.width - 160) <= 1 and abs(im.height - 160) <= 1 and ink > 0.1,
          "--box 종료 코드 %d, 크기 %s, 구리 비율 %s: %s" % (rc, im and im.size, ink, tail(out, err)))
    # 회로도: 종이 전체 그림, --box 는 회로도 좌표라 첫 기호 둘레 20mm 상자에 선(흰색 아닌 픽셀)이 있음
    sch = project().with_suffix(".kicad_sch")
    rc, out, err = sh([sys.executable, SCRIPTS / "render.py", sch, png])
    check(rc == 0 and Image.open(png).width > 1500, "회로도 종료 코드 %d: %s" % (rc, tail(out, err)))
    x, y = map(float, re.search(r'\(lib_id "[^"]+"\)\s*\(at ([-\d.]+) ([-\d.]+)', sch.read_text(encoding="utf-8")).groups())
    rc, out, err = sh([sys.executable, SCRIPTS / "render.py", sch, png, "--box", "%s,%s,%s,%s" % (x - 10, y - 10, x + 10, y + 10)])
    im = Image.open(png).convert("RGB") if rc == 0 else None
    ink = im and sum(n for n, c in im.getcolors(im.width * im.height) if max(c) < 200) / (im.width * im.height)
    check(im and abs(im.width - 1600) <= 2 and ink > 0.005, "회로도 --box 종료 코드 %d, 크기 %s, 선 비율 %s: %s" % (rc, im and im.size, ink, tail(out, err)))


VIAS = r"""
import os, sys, pcbnew
V = pcbnew.VECTOR2I_MM
bad = sys.argv[2] == "1"
b = pcbnew.BOARD(); b.SetCopperLayerCount(4)
r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT); r.SetLayer(pcbnew.Edge_Cuts); r.SetStart(V(0, 0)); r.SetEnd(V(60, 40)); b.Add(r)
nets = {n: pcbnew.NETINFO_ITEM(b, n) for n in ("GND", "+5V", "/SSTXM_P", "/SSTXM_N", "/SSTX_P", "/SSTX_N")}
for n in nets.values(): b.Add(n)
def part(ref, lib, x, y, pads, val="X"):  # pads = [(넷, dx, dy, w, h, 드릴)]
    f = pcbnew.FOOTPRINT(b); f.SetReference(ref); f.SetValue(val); f.SetFPID(pcbnew.LIB_ID("Lib", lib)); f.SetPosition(V(x, y)); b.Add(f)
    for i, (net, dx, dy, w, h, dr) in enumerate(pads):
        p = pcbnew.PAD(f); p.SetNumber(str(i + 1)); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetSize(V(w, h)); f.Add(p); p.SetPosition(V(x + dx, y + dy))
        if dr: p.SetAttribute(pcbnew.PAD_ATTRIB_PTH if net is not None else pcbnew.PAD_ATTRIB_NPTH); p.SetLayerSet(pcbnew.PAD.PTHMask()); p.SetDrillSize(V(dr, dr))
        else: p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(pcbnew.PAD.SMDMask())
        if net: p.SetNet(nets[net])
def via(x, y, net="GND"):
    v = pcbnew.PCB_VIA(b); v.SetPosition(V(x, y)); v.SetWidth(pcbnew.FromMM(0.45)); v.SetDrill(pcbnew.FromMM(0.2)); v.SetNet(nets[net]); b.Add(v)
def track(net, *pts):
    for p, q in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(b); t.SetStart(V(*p)); t.SetEnd(V(*q)); t.SetLayer(pcbnew.F_Cu); t.SetWidth(pcbnew.FromMM(0.2)); t.SetNet(nets[net]); b.Add(t)
q = 0.25
part("U1", "QFN-16-1EP", 10, 20, [("/SSTXM_P", 1.5, 0, 0.8, q, 0), ("/SSTXM_N", 1.5, 1, 0.8, q, 0), (None, -1.5, 0, 0.8, q, 0), (None, -1.5, 1, 0.8, q, 0), ("GND", 0, 0, 1.3, 1.3, 0)])
part("C1", "C", 20, 20, [("/SSTXM_P", 0, 0, 0.6, 0.6, 0), ("/SSTX_P", 1, 0, 0.6, 0.6, 0)], "100nF")
part("C2", "C", 20, 21, [("/SSTXM_N", 0, 0, 0.6, 0.6, 0), ("/SSTX_N", 1, 0, 0.6, 0.6, 0)], "100nF")
part("U2", "QFN", 30, 20, [("/SSTX_P", 0, 0, 0.8, q, 0), ("/SSTX_N", 0, 1, 0.8, q, 0)])
track("/SSTXM_P", (11.5, 20), (11.9, 20), (20, 20)); track("/SSTX_P", (21, 20), (30, 20)); track("/SSTX_N", (21, 21), (30, 21))
track("/SSTXM_N", (11.5, 21), *([(14, 21), (14.5, 21.5), (15, 21)] if bad else []), (20, 21))
part("C3", "C", 40, 20, [("+5V", 0, 0, 0.6, 0.6, 0), ("GND", 1, 0, 0.6, 0.6, 0)], "100nF")
part("H1", "MountingHole_Pad", 5, 5, [("" if bad else "GND", 0, 0, 6, 6, 3.2)]); part("H2", "MountingHole", 55, 5, [(None, 0, 0, 3.2, 3.2, 3.2)])
if bad: via(41, 20); via(50, 30); via(50.1, 30)
else: via(42, 20); via(50, 30); via(51, 30); via(10, 20)
z = pcbnew.ZONE(b); z.SetLayer(pcbnew.In1_Cu); z.SetNet(nets["GND"]); o = z.Outline(); o.NewOutline()
for p in ((1, 1), (59, 1), (59, 39), (1, 39)): o.Append(V(*p))
b.Add(z)
pcbnew.SaveBoard(sys.argv[1], b)
sys.stdout.flush(); os._exit(0)
"""


def t_vias():
    # 6-10) 패드 안 비아, 겹친 드릴, 빈 노출 패드, 넷 없는 도금 나사 홀, 직렬 커패시터를 건넌 쌍의 길이차: 나쁜 보드는 모두 잡히고 고친 보드는 깨끗함
    d = tempfile.mkdtemp(dir=TMP)
    gen, pcb = Path(d) / "gen.py", Path(d) / "b.kicad_pcb"
    gen.write_text(VIAS, encoding="utf-8")
    for bad in (1, 0):
        rc, out, err = kpy(gen, pcb, str(bad))
        check(pcb.is_file(), "시험 보드 생성 실패: %s" % tail(out, err))
        rc, out, err = kpy(SCRIPTS / "boardcheck.py", pcb)
        check(rc == 0, "boardcheck 종료 코드 %d: %s" % (rc, tail(out, err)))
        g = json.loads(out[out.index("{"):])
        got = (len(g["vias"]["in_pad"]), len(g["vias"]["overlap"]), len(g["ep"]["few"]), g["screws"]["bare"], g["screws"]["npth"])
        check(got == ((1, 1, 1, ["H1 넷 없음"], ["H2"]) if bad else (0, 0, 0, [], ["H2"])), "bad=%d 결과 %s" % (bad, got))
        c = g["chains"]
        check(len(c) == 1 and c[0]["ends"] == ["U1", "U2"] and abs(c[0]["skew"] - (0.414 if bad else 0)) < 0.01, "bad=%d 합친 길이차 %s" % (bad, c))


K, KCE = ("kicad",), ("kicad", "kce")
XL, REN = ("openpyxl",), ("pypdfium2", "PIL")
CASES = [("통합 kpaths.py", K, t_kpaths), ("통합 doctor.py", KCE + XL + REN, t_doctor), ("통합 drc.py", KCE, t_drc),
         ("통합 gate.py", KCE, t_gate), ("통합 route.py", KCE, t_route), ("통합 layout.py check", K, t_layout),
         ("통합 place.py", KCE, t_place), ("통합 order.py", KCE, t_order), ("통합 bom_xlsx.py", KCE + XL, t_bom_xlsx), ("통합 pins.py", KCE, t_pins),
         ("통합 render.py", K + REN, t_render), ("통합 zonestitch.py", KCE, t_zonestitch),
         ("통합 current.py", KCE, t_current), ("통합 boardcheck.py GND 내층", KCE, t_gnd_plane), ("통합 layout.py 센터탭", K, t_tap), ("통합 layout.py 커넥터 방향", K, t_entry), ("통합 routegen.py 팬아웃과 금지 영역", K, t_fan), ("통합 replicate.py", K, t_replicate), ("통합 boardcheck.py 비아와 나사 홀", K, t_vias)]


# 8. 필요한 것이 없으면 건너뜀 이유를, 있으면 None 을 돌려주는 함수
def lack(needs):
    for n in needs:
        if n == "kicad":
            if not all(kpaths.locate(k)[0] for k in ("cli", "python", "demos")):
                return "KiCad 없음"
        elif n == "kce":
            if not shutil.which("kce"):
                return "kce 없음"
        elif not importlib.util.find_spec(n):
            return "%s 없음" % n
    return None


def selftests(d):
    return sorted(p for p in Path(d).glob("*.py") if "--selftest" in p.read_text(encoding="utf-8", errors="replace"))


def selftest():
    assert path45((0, 0), (10, 0)) == [[0, 0], [10, 0]] and path45((0, 0), (3, 3)) == [[0, 0], [3, 3]]
    assert path45((0, 0), (10, 4)) == [[0, 0], [4, 4], [10, 4]] and path45((5, 5), (1, 2)) == [[5, 5], [2, 2], [1, 2]]
    assert path45((0, 0), (-2, 7)) == [[0, 0], [-2, 2], [-2, 7]]
    assert lack(("없는모듈",)) == "없는모듈 없음" and lack(()) is None
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "a.py").write_text("x = '--selftest'")
        (Path(t) / "b.py").write_text("x = 1")
        assert [p.name for p in selftests(t)] == ["a.py"]
    assert "kpaths.py" in [p.name for p in selftests(SCRIPTS)]
    print("tests/run.py selftest 통과")


def main():
    global TMP
    TMP = Path(tempfile.mkdtemp(prefix="text2pcb_test_"))
    items = [("자체 점검 %s" % p.name, (), lambda p=p: t_selftest(p)) for p in selftests(SCRIPTS)]
    items = [("자체 점검 tests/run.py", (), selftest)] + items + CASES
    n = {"통과": 0, "실패": 0, "건너뜀": 0}

    def one(item):
        name, needs, fn = item
        t0, why = time.time(), lack(needs)
        try:
            if why:
                raise Skip("%s" % why)
            fn()
            return name, "통과", "(%.1fs)" % (time.time() - t0)
        except Skip as e:
            return name, "건너뜀", "건너뜀(%s)" % e
        except (Fail, AssertionError, OSError, StopIteration) as e:
            LOGBUF.append("[실패] %s: %s" % (name, e))
            return name, "실패", (str(e) if isinstance(e, Fail) else "%s: %s" % (type(e).__name__, e))[:120]
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # tests/run.py 자체 점검의 출력 줄을 감춤
            first = one(items[0])
        pool = ThreadPoolExecutor(WORKERS)  # 시험마다 자기 임시 폴더에서 외부 명령만 실행하므로 동시에 돌려도 됨
        for name, st, note in itertools.chain([first], pool.map(one, items[1:])):
            n[st] += 1
            print("%-26s %s %s" % (name, st, note) if st != "건너뜀" else "%-26s %s" % (name, note), flush=True)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
        LOG.write_text("\n\n".join(LOGBUF), encoding="utf-8")
    print("합계: 통과 %d · 실패 %d · 건너뜀 %d  (로그: %s)" % (n["통과"], n["실패"], n["건너뜀"], LOG))
    return 1 if n["실패"] else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    sys.exit(main())
