# 설치 점검: OS, KiCad 경로 탐색 결과·버전, 필수·선택 도구 유무, KiCad 데모 보드 DRC 결과를 한 화면에 출력
# 사용: python doctor.py [--install] [--selftest]
#   --install  빠진 도구(필수와 선택의 pip 패키지, kicad-happy)를 모두 설치하고 다시 점검한다. KiCad 와 Orca 는 안내만 한다
#   옵션 없이 실행하면 설치하지 않고 설치 명령만 보여 준다
#   DRC 상세는 임시 폴더의 text2pcb_doctor_drc.txt 에 저장
#   종료 코드: 0 필수 도구 모두 있고 DRC 실행됨, 1 필수 도구 없음·DRC 실행 실패
import sys, os, re, json, shutil, platform, subprocess, tempfile, importlib.util
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kpaths, review
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "kicad-restart"))
import restart

KCE_FIX_BELOW = (10, 0, 7)  # (임의 값, kce 문서가 측정한 버전일 뿐 근거 없음 — 풋프린트 교체 시험 후 조정 필요)
PIP = [sys.executable, "-m", "pip", "install"]
HAPPY = ["git", "clone", "https://github.com/aklofas/kicad-happy", str(Path.home() / "kicad-happy")]
OUT = Path(tempfile.gettempdir()) / "text2pcb_doctor_drc.txt"


# 1. "10.0.1" 같은 버전 문자열을 정수 튜플로 바꾸는 함수 (숫자가 아닌 꼬리는 버림)
def ver(s):
    m = re.match(r"\d+(?:\.\d+)*", s.strip())
    return tuple(int(x) for x in m.group().split("."))[:3] if m else ()


# 2. 명령 한 줄의 첫 출력 줄을 돌려주는 함수 (실행 실패면 None)
def first_line(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=60)
        return (r.stdout or r.stderr).strip().splitlines()[0] if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


# 3. 데모 폴더에서 가장 작은 .kicad_pcb 를 고르는 함수
def demo_board(demos):
    boards = [b for b in Path(demos).glob("*/*.kicad_pcb") if b.with_suffix(".kicad_pro").exists()]
    return min(boards, key=lambda b: b.stat().st_size) if boards else None


# 3-1. KiCad 사용자 설정 폴더(전역 라이브러리 표 위치). KiCad 를 처음 실행할 때 share/kicad/template 의 표가 여기 생김
def config_dir():
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Preferences"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "kicad" / "10.0"  # shortcut: KICAD_CONFIG_HOME 으로 옮긴 설정 폴더는 보지 않음, 그런 사용자가 나오면 추가


# 3-2. kicad_common.json 의 IPC API 서버 설정: True 켜짐 / False 꺼짐 / None 파일 없음·읽기 실패
def api_enabled(path):
    try:
        return bool(json.load(open(path, encoding="utf-8")).get("api", {}).get("enable_server"))
    except (OSError, ValueError, AttributeError):
        return None


# 3-3. IPC API 서버를 켜는 함수. KiCad 가 꺼져 있을 때만 부름(실행 중이면 종료 때 설정 파일을 다시 써서 덮을 수 있음)
def enable_api(path):
    d = json.load(open(path, encoding="utf-8"))
    d.setdefault("api", {})["enable_server"] = True
    Path(path).write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


# 4. 점검 한 줄을 출력하는 함수
def row(ok, name, detail=""):
    print(f"  [{'OK' if ok else '--'}] {name:14} {detail}")
    return ok


def main(install=False):
    missing, extra, notes, tables = [], [], [], []  # 필수 설치 명령(인자 목록), 선택 설치 명령, 직접 설치할 수 없는 것의 안내, 복사할 라이브러리 표 (원본, 대상)
    print(f"OS: {platform.system()} {platform.release()} {platform.machine()} | Python {platform.python_version()}")

    print("\nKiCad")
    cli, why = kpaths.locate("cli")
    kv = first_line([str(cli), "version"]) if cli else None
    if not row(bool(kv), "kicad-cli", f"{cli} ({why}) 버전 {kv}" if kv else f"없음 (찾아본 곳: {why})"):
        notes.append("KiCad 10 은 설치 프로그램으로 직접 설치: https://www.kicad.org/download/")
    for k in ("python", "pcbnew", "eeschema", "symbols", "demos"):
        p, why = kpaths.locate(k)
        row(bool(p), k, f"{p} ({why})" if p else f"없음 ({why})")
    if kv and ver(kv) < KCE_FIX_BELOW:
        print(f"  경고: KiCad {kv} — `kce pcb update` 풋프린트 교체가 실패할 수 있음(10.0.1에서 확인)")
    cfg, (dm, _) = config_dir(), kpaths.locate("demos")
    for t in ("sym-lib-table", "fp-lib-table"):
        if not row((cfg / t).is_file(), t, str(cfg / t) if (cfg / t).is_file() else f"없음 ({cfg}) — KiCad 를 한 번도 실행하지 않은 PC, ERC 가 라이브러리 오류를 냄"):
            tables.append((Path(dm).parent / "template" / t if dm else None, cfg / t))

    print("\n필수")
    ke = first_line(["kce", "--version"]) if shutil.which("kce") else None
    if not row(bool(ke), "kce", ke or "없음"):
        missing.append(PIP + ["git+https://github.com/Hybirdss/kicad-cli-extended"])
        notes.append("kce 설치 뒤 `kce skill install --target claude` (Codex면 `--target codex`)")
    for mod, pkg in (("pypdfium2", "pypdfium2"), ("PIL", "pillow"), ("openpyxl", "openpyxl")):
        if not row(bool(importlib.util.find_spec(mod)), pkg):
            missing.append(PIP + [pkg])
    hd = review.happy_dir()
    if not row(bool(hd), "kicad-happy", str(hd) if hd else "없음 (review.py 주문 전 검토용)"):
        missing.append(HAPPY)

    print("\n선택")
    if not row(bool(importlib.util.find_spec("kipy")), "kicad-python", "" if importlib.util.find_spec("kipy") else "없음 (열린 보드 IPC 용)"):
        extra.append(PIP + ["kicad-python"])
    api = config_dir() / "kicad_common.json"
    on = api_enabled(api)
    apifix = None
    if not row(bool(on), "IPC API 서버", "켜짐" if on else "꺼짐 (열린 보드 편집용, KiCad 환경설정 > 플러그인)" if on is False else "설정 파일 없음 — KiCad 를 한 번 실행한 뒤 다시 점검"):
        apifix = api if on is False else None
    ee = shutil.which("easyeda2kicad")
    if not row(bool(ee), "easyeda2kicad", ee or "없음 (라이브러리에 없는 부품용)"):
        extra.append(PIP + ["easyeda2kicad"])
    orca = shutil.which("orca-ide" if sys.platform.startswith("linux") else "orca")  # Linux 의 orca 는 화면 낭독기
    row(bool(orca), "Orca", orca or "없음 — 부품 검색 편의 기능만 빠짐")

    print("\nDRC 시험 (KiCad 데모 보드)")
    demos, _ = kpaths.locate("demos")
    board = demo_board(demos) if demos else None
    drc_ok = False
    if not board:
        row(False, "데모 보드", "없음")
    else:
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("drc.py")), str(board)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        OUT.write_text(r.stdout + r.stderr, encoding="utf-8")
        head = next((l for l in r.stdout.splitlines() if l.startswith("DRC")), "")
        drc_ok = r.returncode in (0, 1) and bool(head)  # 1은 데모 보드에 위반이 있다는 뜻. 여기서는 DRC가 실행되는지만 봄
        row(drc_ok, board.name, head or f"실행 실패 ({(r.stderr.strip().splitlines() or ['출력 없음'])[-1][:100]})")
        print(f"  상세: {OUT}")

    for n in notes:
        print("  안내: " + n)
    if install and (missing or extra or tables or apifix):
        print("\n설치")
        for src, dst in tables:  # KiCad 첫 실행과 같은 결과. 참조형(Table) 표 대신 전체를 복사함(kce 라이브러리 검색이 참조형에서 빈 결과)
            ok = bool(src and src.is_file())
            if ok:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
            row(ok, "copy", f"{dst.name} ← {src}" if ok else f"{dst.name} — KiCad template 폴더를 찾지 못함, KiCad 를 한 번 실행해 주세요")
        if apifix:
            busy = restart.running()
            if not busy:
                enable_api(apifix)
            row(not busy, "IPC API 서버", "켬" if not busy else "KiCad 실행 중(%s) — 종료한 뒤 다시 --install, 또는 KiCad 환경설정 > 플러그인에서 켜기" % ", ".join(busy))
        for cmd in missing + extra:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=900)
                why = "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["출력 없음"])[-1][:120]
            except (OSError, subprocess.TimeoutExpired) as e:
                r, why = None, str(e)[:120]
            row(r is not None and r.returncode == 0, "git" if cmd is HAPPY else "pip", cmd[-1] + (" — " + why if why else ""))
        importlib.invalidate_caches()
        print("\n다시 점검")
        return main()
    if missing or extra or tables:
        print("\n빠진 도구 설치 명령 (python doctor.py --install 이 모두 실행):")
        for src, dst in tables:
            print(f"  copy {src or '<KiCad share/kicad/template>/' + dst.name} {dst}")
        for m in missing + extra:
            print("  " + subprocess.list2cmdline(m))
    return 1 if missing or tables or not kv or not drc_ok else 0


def selftest():
    assert ver("10.0.1") == (10, 0, 1) and ver("10.0.7-rc1") == (10, 0, 7) and ver("x") == ()
    assert ver("10.0.1") < KCE_FIX_BELOW <= ver("10.1.0") and not ver("10.0.7") < KCE_FIX_BELOW
    with tempfile.TemporaryDirectory() as t:
        for n, size in (("a", 30), ("b", 10), ("c", 5)):
            d = Path(t) / n
            d.mkdir()
            (d / f"{n}.kicad_pcb").write_text("x" * size)
            if n != "c":  # c 는 프로젝트 파일이 없어 제외됨
                (d / f"{n}.kicad_pro").write_text("")
        assert demo_board(t).name == "b.kicad_pcb"
        assert demo_board(Path(t) / "없음") is None
    assert config_dir().parts[-2:] == ("kicad", "10.0")
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "kicad_common.json"
        assert api_enabled(p) is None
        p.write_text('{"api": {"enable_server": false, "interpreter_path": "x"}, "a": 1}', encoding="utf-8")
        assert api_enabled(p) is False
        enable_api(p)
        d = json.load(open(p, encoding="utf-8"))
        assert api_enabled(p) is True and d["a"] == 1 and d["api"]["interpreter_path"] == "x"  # 다른 설정은 그대로
    print("doctor selftest 통과")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    sys.exit(main("--install" in sys.argv))
