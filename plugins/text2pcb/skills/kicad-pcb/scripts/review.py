# 주문 전 전기·제조 검토: kicad-happy(MIT, 별도 설치) 분석기를 돌리고 요약만 출력
# 사용: python review.py <보드 폴더 또는 .kicad_pro>
#   kicad-happy 위치: 환경 변수 KICAD_HAPPY_DIR → ~/kicad-happy → Claude 플러그인 캐시
#   결과 JSON 은 <보드 폴더>/review/ 에 저장(세부 확인용), 화면에는 출고 판정과 warning 이상 항목만
#   종료 코드: 0 PASS/WARN, 1 FAIL, 2 kicad-happy 없음·분석 실패·보드 풋프린트 수를 잘못 읽음
#   확인한 kicad-happy: 6b9767e (2026-11-15). 발열·EMC 는 skills/emc/scripts 가 없으면 건너뜀
#   자체 점검: python review.py --selftest
import sys, os, re, json, glob, zipfile, tempfile, subprocess, collections
from pathlib import Path
import drc
from gate import REPORT_LANG

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
GROUP_MIN = 3  # 같은 규칙 항목이 이보다 많으면 개수와 앞 3개만 출력


# 1. kicad-happy 분석 스크립트 폴더를 찾는 함수
def happy_dir():
    cands = [os.environ.get("KICAD_HAPPY_DIR"), str(Path.home() / "kicad-happy")]
    for cfg in (os.environ.get("CLAUDE_CONFIG_DIR"), str(Path.home() / ".claude")):
        if cfg:
            cands += sorted(glob.glob(os.path.join(cfg, "plugins", "cache", "kicad-happy", "*", "*")), reverse=True)
    for c in cands:
        if c and (Path(c) / "skills/kicad/scripts/analyze_schematic.py").exists():
            return Path(c) / "skills/kicad/scripts"
    return None


# 2. 분석기 하나를 실행하는 함수 (Windows 콘솔 cp949 에서 깨지지 않게 UTF-8 강제)
def run(script, *args, check=True):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(K / script), *map(str, args)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env, cwd=OUT)
    if check and r.returncode not in (0, 1):
        print(f"{script} 실패:\n{(r.stderr or r.stdout)[-800:]}")
        sys.exit(2)
    return r


# 3. warning 이상 항목을 규칙별로 묶어 출력하는 함수 (분석기가 계산하지 않았으면 이유를 대신 출력)
def show(name, path):
    if not path.exists():
        return
    d = json.loads(path.read_text(encoding="utf-8"))
    fs = [f for f in d.get("findings", []) if f.get("severity") in ("error", "warning")]
    skipped = (d.get("summary") or {}).get("skipped_reason")
    if skipped and not d.get("findings"):
        print(f"\n[{name}] 건너뜀(검사 없음): {skipped}")
        return
    if not fs:
        print(f"\n[{name}] warning 이상 없음")
        return
    print(f"\n[{name}] warning 이상 {len(fs)}개")
    by = collections.defaultdict(list)
    for f in fs:
        by[(f.get("severity"), f.get("rule_id") or f.get("detector"))].append(f.get("summary") or f.get("title") or "")
    for (sev, rule), items in sorted(by.items(), key=lambda kv: (kv[0][0] != "error", kv[0][1] or "")):
        head = f"  {sev:7} {rule}"
        if len(items) > GROUP_MIN:
            uniq = list(dict.fromkeys(items))  # 같은 문장이 반복되는 규칙(EMC GP-001 등)은 한 번만
            print(f"{head} x{len(items)}: " + " / ".join(uniq[:3]) + (" ..." if len(uniq) > 3 else ""))
        else:
            for s in items:
                print(f"{head}: {s}")


# 4. .kicad_pcb 의 최상위 풋프린트 수를 직접 세는 함수
def count_footprints(text):
    return len(re.findall(r"^[ \t]*\(footprint\s", text, re.M))


# 5. kicad-happy 가 읽은 수가 실제와 크게 다른지 판정하는 함수 (임의 값: 차이가 1개 넘고 10% 넘으면 불일치, 실측 후 조정 필요)
def fp_mismatch(actual, read):
    return abs(actual - read) > max(1, actual * 0.1)


# 5-1. 회로도에 없고 넷에도 안 붙은 보드 전용 풋프린트(장착 구멍, 피듀셜) 참조 목록을 돌려주는 함수
def board_only(sch, pcb):
    refs = {c.get("reference") for c in sch.get("components", [])}
    return sorted(f["reference"] for f in pcb.get("footprints", []) if f.get("reference") not in refs and not f.get("connected_nets"))


# 5-2. 출고 판정의 FAIL 이 모두 오탐이면 True 를 돌려주는 함수
#   부품 수 불일치: 차이가 보드 전용 풋프린트 수와 같음 / 미연결 넷: islands_ok(아래 5-3)
COUNT_FAIL = re.compile(r"\[FAIL\] Component count mismatch: schematic (\d+) vs PCB (\d+)")
ROUTE_FAIL = re.compile(r"\[FAIL\] \d+ unrouted net")


def only_false_fails(text, n_board_only, islands_ok=False):
    def false_alarm(line):
        m = COUNT_FAIL.search(line)
        return int(m.group(2)) - int(m.group(1)) == n_board_only if m else islands_ok and bool(ROUTE_FAIL.search(line))
    fails = [l for l in text.splitlines() if "[FAIL]" in l]
    return bool(fails) and all(map(false_alarm, fails))


# 5-3. kicad-happy 가 미연결로 본 넷(RT-001) 이름을 돌려주는 함수
#   패드 안쪽 점만 찍어 봐서, 패드 끝에 닿은 서멀 스포크 하나로 이어진 핀을 떨어진 섬으로 셈(LQFP-48 GND 핀, 2026-12-23 확인)
def split_nets(pcb):
    return sorted({n for f in pcb.get("findings", []) if f.get("rule_id") == "RT-001" for n in f.get("nets", [])})


# 6. 자체 점검 함수
def selftest():
    sch = {"components": [{"reference": "U1"}, {"reference": "R1"}]}
    pcb = {"footprints": [{"reference": "U1", "connected_nets": ["GND"]}, {"reference": "H1", "connected_nets": []},
                          {"reference": "TP9", "connected_nets": ["X"]}]}
    assert board_only(sch, pcb) == ["H1"]
    t = "  [WARN] x\n  [FAIL] Component count mismatch: schematic 37 vs PCB 41 footprints (diff 4, 11%)"
    assert only_false_fails(t, 4) and not only_false_fails(t, 3) and not only_false_fails(t + "\n  [FAIL] other", 4)
    u = "  [FAIL] 1 unrouted net(s) out of 100"
    assert only_false_fails(u, 0, True) and not only_false_fails(u, 0) and only_false_fails(t + "\n" + u, 4, True)
    assert not only_false_fails(t + "\n" + u, 3, True) and not only_false_fails("  [PASS] x", 0, True)
    assert split_nets({"findings": [{"rule_id": "RT-001", "nets": ["GND"]}, {"rule_id": "X", "nets": ["A"]}]}) == ["GND"]
    two = '(kicad_pcb\n\t(footprint "A:B"\n\t\t(pad "1")\n\t)\n\t(footprint\n\t)\n\t(segment)\n)'
    assert count_footprints(two) == 2 and count_footprints("(kicad_pcb)") == 0
    assert fp_mismatch(15, 2) and not fp_mismatch(15, 15) and not fp_mismatch(1, 0) and fp_mismatch(2, 0)
    print("selftest 통과")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(sys.argv) != 2:
        print("사용: python review.py <보드 폴더 또는 .kicad_pro>")
        sys.exit(2)
    p = Path(sys.argv[1]).resolve()
    pro = p if p.suffix == ".kicad_pro" else next(iter(sorted(p.glob("*.kicad_pro"))), None)
    if not pro:
        print(f".kicad_pro 없음: {p}")
        sys.exit(2)
    sch, pcb = pro.with_suffix(".kicad_sch"), pro.with_suffix(".kicad_pcb")
    K = happy_dir()
    if not K:
        print("kicad-happy 없음: python doctor.py --install 로 설치한 뒤 다시 실행"
              " (다른 위치에 있으면 KICAD_HAPPY_DIR 지정). 이 검토를 건너뛰지 않는다")
        sys.exit(2)
    OUT = pro.parent / "review"
    OUT.mkdir(exist_ok=True)

    # 7. 회로도 → PCB(회로도 교차) → 교차 분석 → 거버(fab 폴더 zip 이 있으면) → 출고 판정
    run("analyze_schematic.py", sch, "--output", "sch.json")
    run("analyze_pcb.py", pcb, "--full", "--schematic", "sch.json", "--output", "pcb.json")
    actual = count_footprints(pcb.read_text(encoding="utf-8", errors="replace"))
    read = json.loads((OUT / "pcb.json").read_text(encoding="utf-8")).get("statistics", {}).get("footprint_count", 0)
    if fp_mismatch(actual, read):
        print(f"경고: 보드 파일 풋프린트 {actual}개인데 kicad-happy 는 {read}개로 읽음. 이 분석 결과를 믿지 말고 보고에 적는다")
        sys.exit(2)
    run("cross_analysis.py", "-s", "sch.json", "-p", "pcb.json", "--output", "cross.json")
    for f in ("thermal.json", "emc.json"):
        (OUT / f).unlink(missing_ok=True)  # 이전 실행 결과가 남아 게이트에 들어가지 않게
    # 발열·EMC: 출력이 없으면(분석기 없음·실패) 게이트가 SKIP 으로 표시함
    run("analyze_thermal.py", "-s", "sch.json", "-p", "pcb.json", "-o", "thermal.json", check=False)
    run(K.parents[1] / "emc/scripts/analyze_emc.py", "-s", "sch.json", "-p", "pcb.json", "-o", "emc.json", check=False)
    gate = ["--schematic", "sch.json", "--pcb", "pcb.json"]
    for opt, f in (("--thermal", "thermal.json"), ("--emc", "emc.json")):
        if (OUT / f).exists():
            gate += [opt, f]
    zips = sorted(pro.parent.glob("fab*/*gerber*.zip"), key=lambda z: -z.stat().st_mtime)  # 다시 만든 fab-v2 등이 있으면 가장 최근 것
    if zips:
        with tempfile.TemporaryDirectory() as tmp:
            print("거버: %s" % zips[0].relative_to(pro.parent))
            zipfile.ZipFile(zips[0]).extractall(tmp)
            run("analyze_gerbers.py", tmp, "--output", "gerbers.json")
        gate += ["--gerbers", "gerbers.json"]
    r = run("fab_release_gate.py", *gate, "--text", check=False)
    print(r.stdout.strip() or r.stderr[-800:])
    code = r.returncode
    load = lambda f: json.loads((OUT / f).read_text(encoding="utf-8"))
    bo = board_only(load("sch.json"), load("pcb.json"))
    split, islands_ok = split_nets(load("pcb.json")), False
    if split:
        try:
            islands_ok = not drc.run(str(pcb))[1]
        except (RuntimeError, SystemExit) as e:
            print(f"KiCad 미연결 확인 못 함: {e}")
        if islands_ok:
            print(f"RT-001 오탐: {', '.join(split)} 은 KiCad DRC 미연결 0(kicad-happy 는 가는 서멀 스포크로 이어진 핀을 놓침)")
    if code == 1 and only_false_fails(r.stdout, len(bo), islands_ok):
        if COUNT_FAIL.search(r.stdout):
            print(f"부품 수 차이 {len(bo)}개는 회로도에 없는 보드 전용 풋프린트({', '.join(bo)})")
        print("판정 보정: 위 FAIL 은 모두 오탐 → WARN")
        code = 0

    for name, f in (("회로도", "sch.json"), ("PCB", "pcb.json"), ("교차", "cross.json"), ("거버", "gerbers.json"), ("발열", "thermal.json"), ("EMC", "emc.json")):
        show(name, OUT / f)
    print(f"\n세부: {OUT}")
    print(REPORT_LANG)  # 이 출력은 영어(kicad-happy)라 보고가 영어로 따라가는 일이 있어 끝에 둠
    sys.exit(1 if code == 1 else 0 if code == 0 else 2)
