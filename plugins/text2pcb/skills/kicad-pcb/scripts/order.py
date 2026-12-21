# JLCPCB 주문 폴더 — kce fab package 결과에서 업로드용 세 파일(거버 zip, BOM csv, CPL csv)만 모으고 경고를 요약
# 사용: python order.py <프로젝트 폴더 또는 .kicad_pro> [-o 주문 폴더]   (기본: <프로젝트>/order-jlcpcb/)
#       python order.py --selftest
# 종료 코드: 0 통과 / 1 DRC 오류·미완성·파일 누락 / 2 실행 못 함(kce 없음·입력 오류)
# 업로드·견적 확인·결제는 사용자가 JLCPCB 사이트에서 직접 한다. 한 zip 으로 다시 묶지 않는다.
import sys, os, json, glob, shutil, subprocess, tempfile, argparse
import kpaths

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 1. 업로드 파일 세 개 (찾는 패턴, 올리는 곳) — 올리는 순서대로
UPLOADS = [("*-jlcpcb-gerbers.zip", "견적 페이지에서 먼저 올림(기판)"),
           ("*-bom.csv", "조립 단계 BOM 칸"),
           ("*-cpl-jlcpcb.csv", "조립 단계 CPL 칸")]


# 2. kce 결과 JSON 경고를 한국어 요약 줄로 바꾸는 함수
def summarize(res):
    drc = res.get("drc") or {}
    lines = ["DRC 오류 %s개, 경고 %s개, 미연결 %s개" % (drc.get("errors", "?"), drc.get("warnings", "?"), drc.get("unconnected", "?")),
             "complete: %s" % res.get("complete")]
    miss = (res.get("bom") or {}).get("missing_lcsc") or []
    if miss:
        lines.append("LCSC 번호 없는 부품 %d개: %s" % (len(miss), ", ".join(miss)))
    for r in (res.get("cpl") or {}).get("review") or []:
        lines.append("핀 1 방향 확인: %s (%s) — JLCPCB 배치 뷰어에서 확인" % (r.get("ref"), r.get("why")))
    return lines


# 3. 종료 코드 판정 — DRC 오류가 있거나 complete 가 아니면 1
def failed(res):
    return bool((res.get("drc") or {}).get("errors")) or res.get("complete") is not True


def selftest():
    ok = {"complete": True, "drc": {"errors": 0, "warnings": 8, "unconnected": 0},
          "bom": {"missing_lcsc": ["R1", "U1"]}, "cpl": {"review": [{"ref": "U1", "why": "pin 1 orientation"}]}}
    assert not failed(ok) and len(summarize(ok)) == 4
    assert failed({**ok, "complete": False}) and failed({**ok, "drc": {"errors": 2}})
    assert failed({"drc": {"errors": 0}})   # complete 키가 없으면 실패로 본다
    print("selftest ok")


# 4. 실행 — 임시 폴더에 패키지를 만들고 세 파일만 주문 폴더로 복사하는 함수
def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    if not shutil.which("kce"):
        print("kce 를 찾지 못함 (PATH 확인)", file=sys.stderr)
        sys.exit(2)
    proj = os.path.abspath(a.project)
    if not os.path.exists(proj):
        print("프로젝트 경로 없음: %s" % proj, file=sys.stderr)
        sys.exit(2)
    out = os.path.abspath(a.out or os.path.join(proj if os.path.isdir(proj) else os.path.dirname(proj), "order-jlcpcb"))

    with tempfile.TemporaryDirectory() as tmp:
        pkg = os.path.join(tmp, "pkg")   # kce 는 기존 폴더를 덮어쓰지 않으므로 새 경로를 줌
        # DRC 오류도 JSON 에 개수를 남기게 허용하고 판정은 여기서 한다
        r = subprocess.run(["kce", "--json", "-p", proj, "fab", "package", "--preset", "jlcpcb", "--allow-drc-errors", "-o", pkg],
                           capture_output=True, text=True, encoding="utf-8")
        res = kpaths.kce_json(r.stdout, r.stderr)
        if not isinstance(res, dict):
            print("kce 출력을 읽지 못함:\n%s\n%s" % (r.stdout[:600], r.stderr[:600]), file=sys.stderr)
            sys.exit(2)
        if "error" in res:
            print("kce 실패: %s" % res["error"], file=sys.stderr)
            sys.exit(2 if res.get("category") == "input" else 1)

        for line in summarize(res):
            print(line)
        if failed(res):
            print("DRC 오류 또는 미완성 — 주문 폴더를 만들지 않음. 고친 뒤 다시 실행")
            sys.exit(1)

        found = [(glob.glob(os.path.join(pkg, p)), p, why) for p, why in UPLOADS]
        if any(len(f) != 1 for f, _, _ in found):
            print("업로드 파일을 찾지 못함: %s" % [p for f, p, _ in found if len(f) != 1], file=sys.stderr)
            sys.exit(1)
        os.makedirs(out, exist_ok=True)
        for i, (f, _, why) in enumerate(found, 1):
            shutil.copy2(f[0], out)
            print("%d. %s — %s" % (i, os.path.basename(f[0]), why))
    print("주문 폴더: %s" % out)


main()
