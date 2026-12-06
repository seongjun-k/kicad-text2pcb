# 사람이 보는 엑셀 BOM·견적 — kce BOM csv + parts.json(parts.py bomdata 결과)으로 <보드>_BOM.xlsx 를 만든다 (openpyxl 필요)
# 사용: python bom_xlsx.py <bom.csv> [--parts parts.json] [--qty 5] -o <보드>_BOM.xlsx
#       python bom_xlsx.py --selftest
# parts.json: {"C51118": {"mpn": "..", "class": "basic|preferred|extended", "stock": 정수|null, "price": 실수(USD)|null, "source": "..", "date": ".."}}
#   파일이 없거나 항목·값이 비면 그 칸에 "확인 못 함"을 쓴다.
# 종료 코드: 0 통과 / 2 실행 못 함(입력 오류·openpyxl 없음)
import sys, csv, json, argparse, tempfile, os
from urllib.parse import quote

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

UNKNOWN = "확인 못 함"
# 1. 요금 기본값 — 시트의 별도 칸에 들어가며 사용자가 고친다 (JLCPCB 조립 요금 페이지 2026-10-22 갱신본, 2026-12-05 조회, Economic 단면)
RATES = [("기본료(Economic 단면)", 8.18), ("스텐실", 1.53), ("Extended 추가 요금", 3.07), ("납땜 접점당 요금", 0.0016)]
NOTES = ["요금 기준: JLCPCB 조립 요금 페이지 2026-10-22 갱신본, 2026-12-05 조회",
         "Extended 추가 요금의 부과 단위는 확인 못 함 (위 계산은 Extended 부품 종류당으로 가정)",
         "재고·단가는 참고값",
         "배송비·관세 별도"]
CLASS_LABEL = {"basic": "Basic", "preferred": "Preferred", "extended": "Extended"}


# 2. 참조 묶음 "R1,R2" 을 풀어 개수를 세는 함수
def expand(designators):
    return [d.strip() for d in designators.split(",") if d.strip()]


# 3. 구매 링크 — LCSC 번호가 있으면 상품 페이지, 품번이 있으면 DigiKey 검색 (Mouser 는 동작 형식을 확인 못 해 넣지 않음)
def lcsc_link(lcsc):
    return "https://www.lcsc.com/product-detail/%s.html" % lcsc if lcsc else ""


def digikey_link(mpn):
    return "https://www.digikey.com/en/products/result?keywords=%s" % quote(mpn, safe="") if mpn else ""


# 4. BOM csv + parts.json 을 시트 1 한 줄씩의 dict 목록으로 바꾸는 함수
def rows(bom_rows, parts):
    out = []
    for r in bom_rows:
        lcsc = (r.get("LCSC Part #") or "").strip()
        p = parts.get(lcsc) or {}
        refs = expand(r.get("Designator", ""))
        out.append({"refs": ", ".join(refs), "value": r.get("Comment", ""), "qty": len(refs), "lcsc": lcsc,
                    "mpn": p.get("mpn") or (r.get("MPN") or "").strip(),
                    "class": CLASS_LABEL.get((p.get("class") or "").lower()) or UNKNOWN,
                    "stock": p.get("stock"), "price": p.get("price")})
    return out


# 5. 엑셀 작성 — 합계·견적은 모두 수식, 요금은 별도 칸 참조
def build(lines, qty, parts, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "부품 목록"
    head = ["참조", "값", "품번(MPN)", "LCSC", "Basic/Preferred/Extended", "재고", "단가(USD)", "수량(보드 1장)", "소계(USD)", "구매 링크(LCSC)", "구매 링크(DigiKey)"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    for i, l in enumerate(lines, 2):
        ws.append([l["refs"], l["value"], l["mpn"] or UNKNOWN, l["lcsc"] or UNKNOWN, l["class"],
                   UNKNOWN if l["stock"] is None else l["stock"], UNKNOWN if l["price"] is None else l["price"], l["qty"],
                   '=IF(ISNUMBER(G%d),G%d*H%d,"")' % (i, i, i)])
        for col, url in ((10, lcsc_link(l["lcsc"])), (11, digikey_link(l["mpn"]))):
            if url:
                c = ws.cell(row=i, column=col, value=url)
                c.hyperlink = url
                c.font = Font(color="0563C1", underline="single")
        ws.cell(row=i, column=7).number_format = "0.0000"
        ws.cell(row=i, column=9).number_format = "0.0000"
    last = len(lines) + 1
    for i, w in enumerate([18, 14, 24, 12, 24, 12, 12, 14, 12, 44, 44], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

    q = wb.create_sheet("견적")
    L = "'부품 목록'!"
    cells = [  # (행, 이름, 값, 입력칸 여부)
        (3, "보드 수량", qty, True),
        (4, "부품비 1장 합계(USD)", "=SUM(%sI2:I%d)" % (L, last), False),
        (5, "부품비(USD)", "=B4*B3", False),
        (6, "조립비(USD)", "=B11+B12+B13*B14+B15*B16*B3", False),
        (7, "기판비(USD) — JLCPCB 견적 페이지에서 본 값을 입력", None, True),
        (8, "예상 합계(USD)", "=B5+B6+B7", False),
        (10, "[조립비 계산 입력]", None, False),
        (11, RATES[0][0] + " (USD)", RATES[0][1], True),
        (12, RATES[1][0] + " (USD)", RATES[1][1], True),
        (13, "Extended 부품 종류 수", '=COUNTIF(%sE2:E%d,"Extended")' % (L, last), False),
        (14, RATES[2][0] + " (USD, 종류당)", RATES[2][1], True),
        (15, "납땜 접점 수 (보드 1장, 직접 입력)", None, True),
        (16, RATES[3][0] + " (USD)", RATES[3][1], True),
        (18, "단가 확인 못 한 줄 수 (부품비에서 빠짐)", "=SUMPRODUCT(--NOT(ISNUMBER(%sG2:G%d)))" % (L, last), False)]
    q["A1"] = "견적 (USD, 입력칸은 노란색)"
    q["A1"].font = Font(bold=True)
    from openpyxl.styles import PatternFill
    for r, name, val, inp in cells:
        q.cell(row=r, column=1, value=name)
        q.cell(row=r, column=2, value=val)
        if inp:
            q.cell(row=r, column=2).fill = PatternFill("solid", fgColor="FFF2CC")
    q["A10"].font = Font(bold=True)
    for r in (4, 5, 6, 7, 8, 11, 12, 14):
        q.cell(row=r, column=2).number_format = "0.00"
    q["B16"].number_format = "0.0000"
    q["A8"].font = Font(bold=True)
    q["B8"].font = Font(bold=True)
    src = sorted({"%s %s" % (p.get("source", ""), p.get("date", "")) for p in parts.values()} - {" "})
    for i, n in enumerate(NOTES + (["재고·단가 출처: " + ", ".join(src)] if src else ["재고·단가: parts.json 없음 — " + UNKNOWN]), 20):
        q.cell(row=i, column=1, value=n)
    q.column_dimensions["A"].width = 56
    q.column_dimensions["B"].width = 14
    wb.save(path)


def selftest():
    assert expand("R1,R2") == ["R1", "R2"] and expand(" C1 ") == ["C1"] and expand("") == []
    assert lcsc_link("C51118") == "https://www.lcsc.com/product-detail/C51118.html" and lcsc_link("") == ""
    assert digikey_link("AP2112K-3.3TRG1").endswith("keywords=AP2112K-3.3TRG1") and digikey_link("A B/C").endswith("A%20B%2FC")
    bom = [{"Comment": "100nF", "Designator": "C1,C2,C3", "Footprint": "x", "LCSC Part #": "C1"},
           {"Comment": "MCU", "Designator": "U1", "Footprint": "x", "LCSC Part #": "C2"},
           {"Comment": "R", "Designator": "R1", "Footprint": "x", "LCSC Part #": ""}]
    parts = {"C1": {"mpn": "M1", "class": "extended", "stock": 10, "price": 0.01, "source": "s", "date": "d"},
             "C2": {"mpn": "M2", "class": "Preferred", "stock": None, "price": None}}
    ls = rows(bom, parts)
    assert [l["qty"] for l in ls] == [3, 1, 1]
    assert [l["class"] for l in ls] == ["Extended", "Preferred", UNKNOWN]
    assert sum(l["class"] == "Extended" for l in ls) == 1
    from openpyxl import load_workbook
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "a.xlsx")
        build(ls, 5, parts, p)
        wb = load_workbook(p)
        assert wb.sheetnames == ["부품 목록", "견적"]
        assert wb["부품 목록"]["I2"].value.startswith("=IF(") and wb["견적"]["B6"].value == "=B11+B12+B13*B14+B15*B16*B3"
        assert wb["견적"]["B13"].value == "=COUNTIF('부품 목록'!E2:E4,\"Extended\")"
    print("selftest ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("bom")
    ap.add_argument("--parts")
    ap.add_argument("--qty", type=int, default=5)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        print("openpyxl 이 없음: pip install openpyxl", file=sys.stderr)
        sys.exit(2)
    try:
        with open(a.bom, encoding="utf-8-sig", newline="") as f:
            bom = list(csv.DictReader(f))
        parts = json.load(open(a.parts, encoding="utf-8")) if a.parts else {}
    except (OSError, ValueError) as e:
        print("입력을 읽지 못함: %s" % e, file=sys.stderr)
        sys.exit(2)
    if bom and "Designator" not in bom[0]:
        print("BOM csv 에 Designator 열이 없음", file=sys.stderr)
        sys.exit(2)
    lines = rows(bom, parts)
    build(lines, a.qty, parts, a.out)
    unk = sum(l["class"] == UNKNOWN for l in lines)
    print("%s: %d줄, 보드 %d장 기준, 등급 확인 못 한 줄 %d" % (a.out, len(lines), a.qty, unk))


main()
