# KiCad 설치 위치 탐색 — kicad-cli, KiCad 내장 Python, pcbnew·eeschema 실행 파일, 심볼·데모 폴더
# 사용: python kpaths.py [--selftest]   (인자 없으면 찾은 결과를 한 줄씩 출력, 하나라도 없으면 종료 코드 2)
# 다른 스크립트에서: import kpaths; kpaths.cli()  (못 찾으면 안내 한 줄을 출력하고 종료 코드 2)
#   탐색 순서: 환경 변수 → PATH → OS별 기본 설치 위치(설치된 버전 폴더 중 가장 높은 것)
#   환경 변수: KICAD10_BIN(실행 파일 폴더), KICAD10_PYTHON, KICAD10_SHARE(share/kicad 폴더), KICAD10_SYMBOL_DIR
import sys, os, json, shutil, tempfile
from pathlib import Path

MIN_MAJOR = 10  # 플러그인은 KiCad 10 이상 기준, 그보다 낮은 버전 폴더는 건너뜀
WIN, MAC = sys.platform.startswith("win"), sys.platform == "darwin"


# 0. 보드에 쓴 글꼴이 PC 에 없을 때 뜨는 KiCad 알림 창을 stderr 로 돌리는 함수. 창은 닫을 때까지 스크립트를 멈춤 (공개 보드 44장 중 4장)
def quiet():
    try:
        import wx
        wx.Log.SetActiveTarget(wx.LogStderr())
    except Exception:  # wx 가 없는 python 에서는 창도 뜨지 않음
        pass


# 1. base 아래의 숫자 버전 폴더를 높은 순으로 돌려주는 함수 ("10.10" > "10.9" 가 되게 정수 튜플로 비교)
def versions(base):
    out = []
    for d in Path(base).glob("*") if Path(base).is_dir() else []:
        try:
            v = tuple(int(x) for x in d.name.split("."))
        except ValueError:
            continue
        if d.is_dir() and v[0] >= MIN_MAJOR:
            out.append((v, d))
    return [d for _, d in sorted(out, reverse=True)]


# 2. OS별 기본 설치 위치 후보 (실행 파일 폴더, share/kicad 폴더, python 후보) 목록, 높은 버전 먼저
def roots():
    if WIN:
        pfs = {os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432")} - {None}
        return [(v / "bin", v / "share" / "kicad", [v / "bin" / "python.exe"])
                for pf in sorted(pfs) for v in versions(Path(pf) / "KiCad")]
    if MAC:  # (임의 값, Mac 확인 후 조정 필요)
        c = Path("/Applications/KiCad/KiCad.app/Contents")
        return [(c / "MacOS", c / "SharedSupport",
                 [c / "Frameworks/Python.framework/Versions/Current/bin/python3"])]
    # (임의 값, Linux 확인 후 조정 필요) — 배포판 패키지는 pcbnew 모듈을 시스템 python3 에 설치함
    return [(Path(p) / "bin", Path(p) / "share" / "kicad", [Path(p) / "bin" / "python3"])
            for p in ("/usr", "/usr/local")]


# 3. 항목 하나를 찾는 함수 → (경로 또는 None, 출처 또는 "찾아본 곳" 한 줄)
def locate(kind):
    tried = []
    bin_env = os.environ.get("KICAD10_BIN")
    if kind in ("cli", "pcbnew", "eeschema"):
        name = {"cli": "kicad-cli"}.get(kind, kind)
        if bin_env:
            p = shutil.which(name, path=bin_env)
            if p:
                return Path(p), "환경 변수 KICAD10_BIN"
        tried.append("KICAD10_BIN=" + (bin_env or "미설정"))
        p = shutil.which(name)
        if p:
            return Path(p), "PATH"
        tried.append("PATH")
        for b, _, _ in roots():
            p = shutil.which(name, path=str(b))
            if p:
                return Path(p), "기본 설치 위치"
        tried.append("기본 설치 위치 " + ", ".join(sorted({str(b) for b, _, _ in roots()}) or ["(없음)"]))
    elif kind == "python":
        env = os.environ.get("KICAD10_PYTHON")
        if env and Path(env).is_file():
            return Path(env), "환경 변수 KICAD10_PYTHON"
        tried.append("KICAD10_PYTHON=" + (env or "미설정"))
        cands = ([Path(bin_env) / n for n in ("python.exe", "python3")] if bin_env else [])
        for c in cands + [p for r in roots() for p in r[2]]:
            if c.is_file():
                return c, "환경 변수 KICAD10_BIN" if bin_env and c.parent == Path(bin_env) else "기본 설치 위치"
        tried.append("기본 설치 위치")
    else:  # symbols, demos
        sub = {"symbols": "symbols", "demos": "demos"}[kind]
        env = os.environ.get("KICAD10_SYMBOL_DIR") if kind == "symbols" else None
        if env and Path(env).is_dir():
            return Path(env), "환경 변수 KICAD10_SYMBOL_DIR"
        shares = [("환경 변수 KICAD10_SHARE", os.environ.get("KICAD10_SHARE"))]
        cli, _ = locate("cli")
        if cli:  # 실행 파일 옆 share (Windows·Linux 배치, 다른 배치는 아래 기본 위치가 받음)
            shares.append(("kicad-cli 옆", cli.resolve().parent.parent / "share" / "kicad"))
        shares += [("기본 설치 위치", s) for _, s, _ in roots()]
        for src, s in shares:
            if s and (Path(s) / sub).is_dir():
                return Path(s) / sub, src
        tried.append("share/kicad/" + sub)
    return None, " → ".join(tried)


# 4. 못 찾으면 안내 한 줄과 종료 코드 2, 찾으면 경로를 돌려주는 함수
def need(kind, label):
    p, why = locate(kind)
    if not p:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        print(f"{label} 를 찾지 못함 (찾아본 곳: {why}). KiCad 10 설치 후 다시 실행하거나 환경 변수를 지정", file=sys.stderr)
        sys.exit(2)
    return str(p)


def cli():      return need("cli", "kicad-cli")
def python():   return need("python", "KiCad python")
def pcbnew():   return need("pcbnew", "pcbnew")
def eeschema(): return need("eeschema", "eeschema")
def symbols():  return Path(need("symbols", "KiCad 심볼 폴더"))
def demos():    return Path(need("demos", "KiCad 데모 폴더"))


# 4-1. kce --json 출력에서 JSON 을 꺼내는 함수(못 읽으면 None). 실패하면 kce 는 오류 JSON 을 표준오류로 내고 뒤에 다른 줄이 붙기도 함
#      (표준출력만 읽거나 마지막 줄만 보이면 오류 문장 대신 "}" 가 보임)
def kce_json(out, err=""):
    for t in (out or "", err or ""):
        try:
            return json.loads(t)
        except ValueError:
            pass
        try:
            return json.JSONDecoder().raw_decode(t[t.index("{"):])[0]
        except ValueError:
            pass
    return None


def kce_error(out, err, rc=None):  # 실패한 kce 호출의 이유 한 줄: 오류 JSON 의 error(+ 실패 단계), 없으면 출력 마지막 줄
    js = kce_json(out, err)
    if isinstance(js, dict) and js.get("error"):
        d = js.get("details") or {}
        return str(js["error"]) + (" (단계 %s: %s)" % (d.get("step"), " ".join(d.get("args") or [])) if d.get("step") else "")
    return (((err or out) or "").strip().splitlines() or ["출력 없음%s" % ("" if rc is None else "(종료 코드 %s)" % rc)])[-1]


# 5. 자체 점검 — 임시 폴더로 버전 선택과 환경 변수 우선순위 확인
def selftest():
    err = '{\n "error": "막힘", "details": {"step": 3, "args": ["sch", "connect", "A:1", "B:1"]}\n}\n' + "x" * 2000
    assert kce_json("", err)["error"] == "막힘" and kce_json('[1, 2]') == [1, 2] and kce_json('{"a": 1}\nSaved') == {"a": 1} and kce_json("", "") is None
    assert kce_error("", err) == "막힘 (단계 3: sch connect A:1 B:1)" and kce_error("", "a\nb") == "b"
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        for v in ("9.0", "10.0", "10.9", "10.10", "latest"):
            (t / "KiCad" / v / "bin").mkdir(parents=True)
        assert [d.name for d in versions(t / "KiCad")] == ["10.10", "10.9", "10.0"], versions(t / "KiCad")
        assert versions(t / "없음") == []
        fake = t / "x" / ("kicad-cli.exe" if WIN else "kicad-cli")
        fake.parent.mkdir()
        fake.write_text("")
        fake.chmod(0o755)
        old = os.environ.get("KICAD10_BIN")
        os.environ["KICAD10_BIN"] = str(fake.parent)
        try:
            assert locate("cli") == (fake, "환경 변수 KICAD10_BIN"), locate("cli")
            assert locate("pcbnew")[0] != fake
        finally:
            os.environ.pop("KICAD10_BIN") if old is None else os.environ.update(KICAD10_BIN=old)
    print("kpaths selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    miss = 0
    for k in ("cli", "python", "pcbnew", "eeschema", "symbols", "demos"):
        p, why = locate(k)
        print(f"{k:9}", f"{p}  ({why})" if p else f"없음  (찾아본 곳: {why})")
        miss += p is None
    sys.exit(2 if miss else 0)
