# KiCad 재시작: (열려 있으면) 보드 저장 → kicad/pcbnew/eeschema 종료 → 잠금 파일 삭제 → PCB 편집기 단독 실행 → IPC 응답 대기
# 사용: python restart.py <board.kicad_pcb> [--no-save] [--sch]
#   --sch  회로도 편집기(eeschema)도 같이 연다. 기본은 PCB 편집기만.
import sys, os, time, glob, subprocess

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "kicad-pcb", "scripts"))
import kpaths

WIN = sys.platform.startswith("win")
NAMES = ("kicad", "pcbnew", "eeschema")  # 프로세스 이름 (Windows 는 .exe 가 붙음)


# 1. 실행 중인 KiCad 프로세스 이름 목록을 돌려주는 함수
def running():
    if WIN:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace").stdout.lower()
        return [n for n in NAMES if n + ".exe" in out]
    return [n for n in NAMES if subprocess.run(["pgrep", "-x", n], capture_output=True).returncode == 0]


# 2. KiCad 프로세스를 강제 종료하는 함수
def kill_all():
    for n in NAMES:
        subprocess.run(["taskkill", "/F", "/IM", n + ".exe"] if WIN else ["pkill", "-9", "-x", n],
                       capture_output=True)


# 3. 편집기를 터미널과 분리해 실행하는 함수
def launch(exe, target):
    kw = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
          if WIN else {"start_new_session": True})
    subprocess.Popen([exe, target], close_fds=True, **kw)


def ipc_board():
    from kipy import KiCad
    return KiCad(timeout_ms=3000).get_board()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("사용: python restart.py <board.kicad_pcb> [--no-save] [--sch]", file=sys.stderr)
        sys.exit(2)
    board = os.path.abspath(args[0])
    proj_dir = os.path.dirname(board)
    pcbnew = kpaths.pcbnew()  # 종료 전에 확인 — 못 찾으면 KiCad 를 닫지 않고 끝냄
    eeschema = kpaths.eeschema() if "--sch" in sys.argv else None

    # 1) 저장 — 종료 전에 라이브 보드를 파일로 (응답이 없으면 건너뜀: 이미 멈춘 창)
    if "--no-save" not in sys.argv:
        try:
            b = ipc_board()
            b.save()
            print("저장:", b.name)
        except Exception as e:
            print("저장 건너뜀 (IPC 응답 없음):", str(e)[:100])

    # 2) 종료
    kill_all()
    for _ in range(20):
        if not running():
            break
        time.sleep(0.5)
    else:
        sys.exit("KiCad 프로세스가 종료되지 않음")
    print("종료 완료")

    # 3) 강제 종료로 남은 잠금 파일 삭제 (남아 있으면 다음 실행이 '다른 곳에서 열림' 경고를 띄운다)
    for f in glob.glob(os.path.join(proj_dir, "~*.lck")):
        os.remove(f)
        print("잠금 삭제:", os.path.basename(f))

    # 4) 실행 — 단독 pcbnew 도 IPC API 서버를 연다 (2026-09-25 Windows 확인, Linux·Mac 은 확인 못 함)
    launch(pcbnew, board)
    if eeschema:
        launch(eeschema, os.path.splitext(board)[0] + ".kicad_sch")

    # 5) IPC 응답 대기
    t0 = time.time()
    while time.time() - t0 < 90:
        try:
            name = ipc_board().name
            print("IPC 연결: %s (%.0f s)" % (name, time.time() - t0))
            sys.exit(0)
        except Exception:
            time.sleep(2)
    sys.exit("90 s 안에 IPC 응답 없음 — KiCad 설정 > 플러그인 > API 서버 활성화 확인")
