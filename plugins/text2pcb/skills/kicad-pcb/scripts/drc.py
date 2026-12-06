# DRC 요약 — kicad-cli 결과를 종류별 개수 + 무시 목록 외 항목만 한 줄씩 (컨텍스트 절약)
# 사용: python drc.py <board.kicad_pcb> [--all]
#   종료 코드: 0 오류 0·미연결 0, 1 오류(severity error)나 미연결 있음, 2 실행 못 함(인자 없음, 보드 없음, kicad-cli 없음·실패)
#   항목 목록은 LIST_MAX 줄까지, 넘으면 "외 N건"
import sys, os, json, subprocess, tempfile, collections
import kpaths

IGNORE = {"lib_footprint_mismatch", "silk_edge_clearance"}   # IPC 표기차·의도된 가장자리 실크
LIST_MAX = 30  # [줄] 항목 목록 상한


# 1. kicad-cli DRC 를 돌려 (violations, unconnected_items) 를 돌려주는 함수, 실패하면 RuntimeError
def run(board):
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, "drc.json")
        r = subprocess.run([kpaths.cli(), "pcb", "drc", "--format", "json", "--severity-all", "-o", out, board],
                           capture_output=True)
        try:
            d = json.load(open(out, encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError("kicad-cli DRC 실패(종료 코드 %d): %s" % (
                r.returncode, (r.stderr or r.stdout).decode("utf-8", "replace").strip()[-200:]))
    return d["violations"], d["unconnected_items"]


# 2. 오류 수 (IGNORE 종류 제외, severity error 만)
def errors(v):
    return sum(1 for x in v if x.get("severity") == "error" and x["type"] not in IGNORE)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    a = [x for x in sys.argv[1:] if x != "--all"]
    if len(a) != 1 or not os.path.isfile(a[0]):
        print("사용: python drc.py <board.kicad_pcb> [--all]  (보드 파일 없음)", file=sys.stderr)
        sys.exit(2)
    try:
        v, un = run(os.path.abspath(a[0]))
    except RuntimeError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    print("DRC", dict(collections.Counter(x["type"] for x in v)), "| 미연결", len(un))
    rows = ["  %s | %s" % (x["type"], " / ".join(
        "%s@%.2f,%.2f" % (i["description"][:40], i["pos"]["x"], i["pos"]["y"]) for i in x["items"]))
        for x in v if "--all" in sys.argv or x["type"] not in IGNORE]
    rows += ["  미연결 | " + " / ".join(i["description"][:40] for i in u["items"]) for u in un]
    for row in rows[:LIST_MAX] + (["  외 %d건" % (len(rows) - LIST_MAX)] if len(rows) > LIST_MAX else []):
        print(row)
    sys.exit(1 if errors(v) or un else 0)
