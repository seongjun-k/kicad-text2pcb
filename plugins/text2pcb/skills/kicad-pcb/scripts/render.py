# 보드 → 이미지. 2D 레이어(PDF→PNG) 또는 3D 윗면
# 사용: python render.py <board> <out.png> [--layers F.Cu,F.Silkscreen,Edge.Cuts] [--3d] [--no-save]
#   KiCad 에 같은 이름의 보드가 열려 있으면 먼저 저장한다(kicad-cli 는 파일만 읽음). 다른 보드가 열려 있으면 건드리지 않는다.
#   종료 코드: 0 그림 / 1 kicad-cli 실패 / 2 실행 못 함(KiCad·pypdfium2·pillow 없음)
import sys, os, subprocess, argparse
import kpaths

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
CLI = kpaths.cli()
ap = argparse.ArgumentParser()
ap.add_argument("board"); ap.add_argument("out")
ap.add_argument("--layers", default="F.Cu,F.Silkscreen,F.Courtyard,Edge.Cuts")
ap.add_argument("--3d", dest="three", action="store_true")
ap.add_argument("--no-save", action="store_true")
a = ap.parse_args()
board = os.path.abspath(a.board)
if not os.path.isfile(board):
    sys.exit(print("실행 못 함: 보드 파일 없음 %s" % board, file=sys.stderr) or 2)

if not a.three:  # 3D 는 kicad-cli 가 PNG 를 바로 만들어 두 모듈이 필요 없음
    try:
        import pypdfium2
        from PIL import ImageOps
    except ImportError as e:
        sys.exit(print("실행 못 함: %s 없음 (pip install pypdfium2 pillow)" % e.name, file=sys.stderr) or 2)

if not a.no_save:
    try:
        from kipy import KiCad
        live = KiCad(timeout_ms=3000).get_board()
        if live.name == os.path.basename(board):  # kipy 는 파일 이름만 알려 줌(폴더는 비교 못 함)
            live.save()
        else:
            print("저장 건너뜀: 열린 보드는 %s" % live.name)
    except Exception as e:
        print("저장 건너뜀:", str(e)[:80])


def cli(*args):
    r = subprocess.run([CLI, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(print("kicad-cli 실패: %s" % (r.stderr.strip().splitlines() or ["출력 없음"])[-1][:200], file=sys.stderr) or 1)


if a.three:
    cli("pcb", "render", "--side", "top", "-w", "1600", "-h", "1240", "-o", a.out, board)
    print(a.out); sys.exit(0)

pdf = os.path.splitext(a.out)[0] + ".pdf"
cli("pcb", "export", "pdf", "--layers", a.layers, "--mode-single", "--drill-shape-opt=2", "-o", pdf, board)
img = pypdfium2.PdfDocument(pdf)[0].render(scale=300 / 72).to_pil().convert("RGB")
x0, y0, x1, y1 = ImageOps.invert(img).getbbox()  # 흰 여백을 뺀 그림 영역
m = 20  # [px] 여백 (300dpi 기준 약 1.7mm)
img.crop((max(x0 - m, 0), max(y0 - m, 0), min(x1 + m, img.width), min(y1 + m, img.height))).save(a.out)
print(a.out)
