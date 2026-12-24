"""부품 찾기·데이터시트·부품 DB(카드) 도구

사용: python parts.py <명령> ...
  lib   <검색어...>              KiCad 기본 심볼 라이브러리 검색(오프라인): 심볼 | 풋프린트 | 설명 | 데이터시트 URL
                                 예) parts.py lib ldo 3.3v    parts.py lib esp32-c3
  jlc   <검색어...>              JLCPCB 재고·단가·Basic/Preferred/Extended (공개 부품 목록 jlcparts 를 하루 한 번 받아 검색, 없으면 jlcsearch). 참고값
                                 예) parts.py jlc AP2112K-3.3TRG1    parts.py jlc C51118
  jlc --each <검색어> <검색어>...  인자 하나를 검색어 하나로 보고 동시에 조회(JLC_THREADS 개씩), "== 검색어" 아래 입력 순서대로 출력
                                 예) parts.py jlc --each "1N4007 DO-41" "16MHz HC-49US" L7805CV
  bomdata <bom.csv> -o <json>    BOM CSV(kce 형식, 열 "LCSC Part #")의 LCSC 번호별 품번·등급·재고·단가(USD)를 JSON 으로 저장
  ds    <품번 또는 C번호> [--out DIR]  데이터시트 PDF 다운로드: 라이브러리 URL → JLCPCB → DigiKey (기본 저장: 부품 DB의 datasheets/)
                                 예) parts.py ds TPS62130
  price <품번>                   Octopart 유통사별 재고·가격 요약 (Orca 브라우저 필요, 없으면 건너뜀)
  card  <품번> [--sym LIB:SYM]   부품 DB에 카드 생성(라이브러리·JLC·데이터시트 자동 채움). 이미 있으면 경로만 출력
                                 예) parts.py card AP2112K-3.3    parts.py card SHT40 --sym Sensor_Humidity:SHT4x
  find  <검색어...>              부품 DB 검색 (카드 본문에 모든 단어가 든 것)
  pages <pdf> [키워드...]        데이터시트에서 핀·절대최대정격·레이아웃·전기적 특성 등이 있는 쪽 번호
  text  <pdf> <쪽>               그 쪽의 글자만 출력 (예: 3,5-7). PDF를 직접 못 읽는 에이전트용, 표·그림은 png 로 봄
  png   <pdf> <쪽> [--out 폴더]   그 쪽을 그림(PNG)으로 저장하고 경로 출력 (기본 폴더: pdf 옆 pages/). 핀 배치 그림 읽기용
Orca 는 선택 사항이다. 없으면 브라우저가 필요한 경로(ds 의 DigiKey, price)는 "건너뜀(Orca 없음)"을 출력하고 계속한다.
부품 DB 위치: 환경변수 KICAD_PARTS_DB → 위 폴더 중 kicad-parts/ 가 있는 곳 → text2pcb 플러그인이 설치된 프로젝트 루트(.claude/settings.json) → 현재 폴더
"""
import sys, os, re, csv, json, glob, gzip, time, functools, tempfile, threading, subprocess, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import kpaths

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
TABS = Path(tempfile.gettempdir()) / "text2pcb_tabs"  # 지금 연 Orca 탭의 표시 파일
TAB_STALE = 300  # 이보다 오래된 표시는 버려진 탭으로 봄 [s] (정상 조회는 1분 안에 끝남)
DENIED = r"/^\s*Access Denied/.test(document.body.innerText)"  # 사이트가 자동 접속을 막은 화면
BLOCK_WAIT = 3600  # 막힌 사이트에 다시 요청하기까지 쉬는 시간 [s] (임의 값)
JLC_KEEP = 86400  # 받아 둔 JLC 부품 목록을 다시 쓰는 시간 [s]
JLC_FEW = 100  # 이보다 적은 재고는 주문 전에 동날 수 있어 목록 뒤로 보냄 (임의 값)
JLC_HITS = 40  # 목록에서 상세를 읽을 부품 수 (임의 값)
JLC_LOCK = threading.Lock()  # 동시 조회가 목록을 각자 받지 않게 함
JLC_THREADS = 3  # jlc --each 동시 조회 수


# 1. 부품 DB 위치
def db_root():
    if os.environ.get("KICAD_PARTS_DB"):
        return Path(os.environ["KICAD_PARTS_DB"])
    for d in [Path.cwd(), *Path.cwd().parents]:
        if d == Path.home():  # 홈의 .claude/settings.json 은 user 범위 설정이라 작업 공간이 아님
            break
        if (d / "kicad-parts").is_dir():
            return d / "kicad-parts"
        s = d / ".claude" / "settings.json"
        if s.exists() and "kicad-text2pcb" in s.read_text(encoding="utf-8", errors="ignore"):
            return d / "kicad-parts"
    print("경고: text2pcb 플러그인이 설치된 프로젝트 루트를 못 찾아 현재 폴더에 kicad-parts/ 를 쓴다", file=sys.stderr)
    return Path.cwd() / "kicad-parts"


def safe(mpn):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", mpn)


# 2. KiCad 심볼 라이브러리 색인 (라이브러리 폴더 수정 시각으로 캐시)
def sym_index():
    files = sorted(kpaths.symbols().glob("*.kicad_sym"))
    key = "%d_%d" % (len(files), max(int(f.stat().st_mtime) for f in files))
    cache = Path(tempfile.gettempdir()) / ("kicad_symidx_%s.json" % key)
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    idx = []
    prop = lambda blk, k: (re.search(r'\(property "%s" "((?:[^"\\]|\\.)*)"' % k, blk) or [None, ""])[1]
    for f in files:
        s = f.read_text(encoding="utf-8")
        heads = list(re.finditer(r'^\t\(symbol "([^"]+)"', s, re.M))
        for i, m in enumerate(heads):
            blk = s[m.end(): heads[i + 1].start() if i + 1 < len(heads) else len(s)]
            idx.append({"id": "%s:%s" % (f.stem, m.group(1)), "fp": prop(blk, "Footprint"), "ds": prop(blk, "Datasheet"),
                        "desc": prop(blk, "Description"), "kw": prop(blk, "ki_keywords")})
    cache.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    return idx


def lib_search(words, limit=20):
    ws = [w.lower().replace("_", "-") for w in words]
    hits = [e for e in sym_index() if all(w in ("%s %s %s" % (e["id"], e["desc"], e["kw"])).lower().replace("_", "-") for w in ws)]
    hits.sort(key=lambda e: (not any(w in e["id"].lower().replace("_", "-") for w in ws), len(e["id"])))
    return hits[:limit]


# 3. JLCPCB 부품 검색: 공개 목록 jlcparts 우선, 거기 없으면 jlcsearch(키 없음, 비공식).
#    jlcpcb.com 검색 화면은 읽지 않음 (자동 접속을 막고 재고 숫자를 가림, 2026-12-22 확인)
JLC_RANK = {"basic": 0, "preferred": 1, "extended": 2}  # 조립 시 추가 요금이 적은 순
JLC_NOTE = "참고값: 재고·단가는 jlcpcb.com 과 수 %% 다를 수 있음 (조회 경로: %s)"


def price_tiers(s):  # "1-49:0.1089,50-149:0.09,6000-:0.0833" → [(1, 0.1089), (50, 0.09), (6000, 0.0833)]
    return sorted((int(lo), float(p)) for lo, p in re.findall(r"(\d+)(?:-\d*)?:([\d.]+)", s or ""))


def jlc_sort_key(c):  # Basic > Preferred > Extended, 재고 JLC_FEW 이상 > 그 아래와 확인 못 함(null) > 0, 단가 낮은 순
    s = c["stock"]
    return (JLC_RANK[c["class"]], 0 if s and s >= JLC_FEW else 2 if s == 0 else 1, c["price"] if c["price"] is not None else float("inf"))


def stock_text(c):
    return "재고 %s" % c["stock"] if c["stock"] is not None else "재고 확인 못 함"


def price_text(c):
    return "$%s" % c["price"] if c["price"] is not None else "단가 없음"


def jlcsearch(q):  # 실패하면 None. limit 옵션이 듣지 않아 전체를 받음
    u = "https://jlcsearch.tscircuit.com/components/list.json?" + urllib.parse.urlencode({"search": q})
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20) as r:
            comps = json.load(r)["components"]
    except Exception as e:
        print("건너뜀(jlcsearch 요청 실패): %s" % e, file=sys.stderr)
        return None
    out = []
    for c in comps:
        t = price_tiers(c.get("price"))
        out.append({"mfr": c["mfr"], "lcsc": c["lcsc"], "stock": c.get("stock"), "price": t[0][1] if t else None,
                    "class": "basic" if c.get("is_basic") else "preferred" if c.get("is_preferred") else "extended",
                    "description": c.get("description") or "", "package": c.get("package") or ""})
    return out


JLCPARTS = "https://yaqwsx.github.io/jlcparts/data/"  # JLC 부품 전체 목록 (MIT, 하루 세 번 갱신되는 정적 파일)
NOT_ASKED = "조회 못 함 (부품이 없다는 뜻이 아님)"


def jlcparts_text(name):  # 목록 파일 하나를 받아 풀어 주는 함수. 하루 동안 임시 폴더의 것을 다시 쓰고, 못 받으면 옛 것, 그것도 없으면 None
    f = TABS.with_name("text2pcb_jlcparts") / name
    old = lambda: not f.is_file() or time.time() - f.stat().st_mtime > JLC_KEEP
    if old():
        try:
            with urllib.request.urlopen(urllib.request.Request(JLCPARTS + name, headers=UA), timeout=60) as r:
                b = r.read()
            f.parent.mkdir(exist_ok=True)
            tmp = f.with_name("%s.%d.%d" % (name, os.getpid(), threading.get_ident()))
            tmp.write_bytes(b)
            os.replace(tmp, f)  # 동시에 도는 다른 실행이 반쯤 쓴 파일을 읽지 않게 함
        except OSError as e:
            if old():  # 다른 실행이 먼저 저장해 바꾸지 못한 것이면 그 파일을 씀
                print("jlcparts 목록을 새로 받지 못함: %s" % e, file=sys.stderr)
    for i in range(20):  # Windows 는 다른 실행이 파일을 바꾸는 순간 읽기를 거절함
        try:
            return gzip.decompress(f.read_bytes()).decode("utf-8") if f.is_file() else None
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.05)


@functools.lru_cache(None)
def jlcparts_base():  # (검색 색인 줄 목록, 속성 표) 또는 None
    idx, lut = jlcparts_text("search-index.tsv.gz"), jlcparts_text("attributes-lut.json.gz")
    return (idx.split("\n"), json.loads(lut)) if idx and lut else None


def jlcparts_row(row, lut):  # 목록 한 줄 → 항목
    at = {}
    for i in row[8]:
        name, v = lut[i]
        if name in ("Basic/Extended", "Package", "Manufacturer"):
            at[name] = next(iter(v["values"].values()))[0]
    return {"mfr": row[1], "lcsc": int(row[0][1:]), "stock": row[9], "price": min(((p["qFrom"], p["price"]) for p in row[5]), default=(0, None))[1],
            "class": at.get("Basic/Extended", "").lower() if at.get("Basic/Extended", "").lower() in JLC_RANK else "extended",
            "description": row[3] or "", "package": at.get("Package") or "", "maker": at.get("Manufacturer") or "", "ds": row[4] or ""}


def word_miss(ws, text):  # 통째로 맞지 않은 단어 수. 값은 단위를 뗀 것도 같게 봄 (10k = 10kω, 1% = ±1%). 110kω 가 10k 에 걸리는 것을 뒤로 보냄
    ts = set(text.split())
    return sum(not {w, w + "ω", "±" + w} & ts for w in ws)


def jlcparts(q):  # 모든 단어가 든 부품 JLC_HITS 개까지. 품번이 첫 단어로 시작하는 것, 단어가 통째로 맞는 것, 번호가 작은 것(Basic 이 몰려 있음) 순. 목록을 못 받으면 None
    with JLC_LOCK:
        base = jlcparts_base()
    if base is None:
        return None
    ws = q.lower().split()
    hits = []
    for l in base[0]:
        if ws[0] in l:
            num, shard, text = l.split("\t")
            if all(w in text for w in ws):
                part = not (re.search("[a-z]", ws[0]) and text.split(" ", 2)[1].startswith(ws[0]))
                hits.append((part, part and word_miss(ws, text), int(num[1:]), shard))
    hits = sorted(hits)[:JLC_HITS]
    want, out = {"C%d" % n: m for _, m, n, _ in hits}, []
    for shard in sorted({h[3] for h in hits}):
        for l in (jlcparts_text(shard) or "").split("\n")[1:]:
            if l and (num := l[2:l.index('"', 2)]) in want:
                out.append({**jlcparts_row(json.loads(l), base[1]), "miss": want[num]})
    return out


def lcsc_rows(nums):  # 번호 여러 개를 목록 한 번 훑어 {"C51118": 항목} 으로. 목록을 못 받으면 None
    with JLC_LOCK:
        base = jlcparts_base()
    if base is None:
        return None
    want, out = {}, {}
    for l in base[0]:
        num, _, rest = l.partition("\t")
        if num in nums:
            want.setdefault(rest.split("\t")[0], set()).add(num)
    for shard, ns in want.items():
        for l in (jlcparts_text(shard) or "").split("\n")[1:]:
            if l and l[2:l.index('"', 2)] in ns:
                out[l[2:l.index('"', 2)]] = jlcparts_row(json.loads(l), base[1])
    return out


def lcsc_info(num):  # "C51118" → 항목 또는 None
    return next((x for f in (jlcparts, jlcsearch) for x in f(num) or [] if x["lcsc"] == int(num[1:])), None)


def jlc_search(q, limit=12):  # (정렬해 자른 목록, 조회 경로 이름)
    q = q.strip()
    if re.fullmatch(r"[Cc]\d+", q):
        c = lcsc_info(q.upper())
        return ([c] if c else []), "jlcparts"
    cs, src = jlcparts(q), "jlcparts"
    if not cs:
        api = jlcsearch(q)
        if cs is None and api is None:
            return [], NOT_ASKED
        if api:
            cs, src = api, "jlcsearch"
    # 품번이 검색어로 시작하는 것을 앞에: 단가순만 쓰면 호환품에 밀려 찾던 부품이 잘림
    return sorted(cs or [], key=lambda c: (not c["mfr"].upper().startswith(q.upper()), c.get("miss", 0), *jlc_sort_key(c)))[:limit], src


# 4. Orca 내장 브라우저 (선택). 없으면 browse 가 None 을 돌려주고 부르는 쪽은 건너뜀
def orca(*a):
    try:
        r = subprocess.run(["orca", *a, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    except FileNotFoundError:
        raise RuntimeError("orca 명령 없음")
    except subprocess.TimeoutExpired:
        raise RuntimeError("orca 응답 시간 초과")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError("orca 응답 없음: " + (r.stderr or r.stdout)[-300:])
    if not d.get("ok", True) or "error" in d:
        raise RuntimeError("orca 오류: " + json.dumps(d.get("error"), ensure_ascii=False)[:300])
    return d.get("result", {})


def close_tab(mark):  # 표시 파일 하나(이름 = 탭 번호)의 탭을 닫고 파일을 지우는 함수. 닫지 못하면 다음 정리 때 다시 시도
    try:
        orca("tab", "close", "--page", mark.name)
    except RuntimeError as e:
        if "시간 초과" in str(e):
            return
    mark.unlink(missing_ok=True)


def sweep_tabs(older=TAB_STALE):
    # 4-1. 강제로 끝난 실행이 못 닫은 탭을 닫는 함수 (탭 하나가 약 0.2GB 라 쌓이면 메모리가 모자라 다른 작업이 멈춤, 2026-12-22 45개 확인)
    for m in TABS.glob("*"):
        try:
            stale = time.time() - m.stat().st_mtime > older
        except OSError:  # 동시에 도는 다른 실행이 먼저 지움
            continue
        if stale:
            close_tab(m)


BLOCK_NOTE = "건너뜀(%s 가 이 PC 의 접속을 막음): 다시 시도하지 말 것. 부품은 웹 검색으로 LCSC 번호를 찾아 jlc C번호 로 조회"


def browse(url, wait=None, js=None, ms=30000):
    """주소를 탭으로 열어 페이지 글자(js 를 주면 그 평가 결과)를 돌려주고 탭을 닫음. wait 는 true 가 될 때까지 기다릴 JS 식.
    Orca 가 없거나 탭을 못 열면 None"""
    TABS.mkdir(exist_ok=True)
    sweep_tabs()
    host = urllib.parse.urlsplit(url).netloc
    block = TABS.with_name("text2pcb_blocked_" + host)
    if block.exists() and time.time() - block.stat().st_mtime < BLOCK_WAIT:
        print(BLOCK_NOTE % host, file=sys.stderr)
        return None
    try:
        pid = orca("tab", "create", "--url", url)["browserPageId"]
        (TABS / pid).touch()
    except (RuntimeError, KeyError):
        print("건너뜀(Orca 없음): %s" % url.split("?")[0], file=sys.stderr)
        return None
    try:
        if wait:
            try:
                orca("wait", "--page", pid, "--fn", "%s || (%s)" % (DENIED, wait), "--timeout", str(ms))
            except RuntimeError:  # 시간 초과여도 지금 화면을 읽음
                pass
        if js:
            got = orca("eval", "--page", pid, "--expression", "%s ? 'Access Denied' : (%s)" % (DENIED, js)).get("result")
        else:
            got = orca("exec", "--page", pid, "--command", "read").get("content", "")
        if re.match(r"[#\s]*Access Denied", str(got)):
            block.touch()
            print(BLOCK_NOTE % host, file=sys.stderr)
            return None
        return got
    except RuntimeError as e:
        print("건너뜀(브라우저 오류): %s" % e, file=sys.stderr)
        return None
    finally:
        close_tab(TABS / pid)


DS_JS = r"""(()=>{const a=[...document.querySelectorAll('a[href]')];
const bad=/pcn|pdn|rohs|reach|statement|eccn|declaration/i;
const t=a.filter(x=>/규격서|datasheet/i.test(x.textContent+' '+(x.getAttribute('aria-label')||''))).map(x=>x.href).filter(h=>/^http/.test(h)&&!bad.test(h));
const p=a.map(x=>x.href).filter(h=>/\.pdf(\?|#|$)/i.test(h)&&!bad.test(h));
const d=a.map(x=>x.href).filter(h=>/\/products\/detail\//.test(h));
return JSON.stringify({u:location.href,t:[...new Set(t)],p:[...new Set(p)],d:[...new Set(d)]})})()"""


def digikey_datasheet(mpn):  # 주문 품번이 정확할 때만 제품 페이지로 바로 감. 아니면 카테고리 요약 페이지라 링크 없음
    loaded = "location.href.includes('/products/detail/') ? /규격서|Datasheet/i.test(document.body.innerText) : /검색 결과|results/i.test(document.body.innerText)"
    r = browse("https://www.digikey.kr/ko/products/result?keywords=" + urllib.parse.quote(mpn), wait=loaded, js=DS_JS, ms=45000)  # Cloudflare 확인 화면이 몇 초 걸림
    if r is None:
        return None
    r = json.loads(r)
    return r["t"] + r["p"] if "/products/detail/" in r["u"] else []


def jlc_datasheets(mpn):  # JLC 부품 목록에 붙은 데이터시트 링크. 품번이 똑같은 것, 등급과 재고 순
    cs = [c for c in jlcparts(mpn) or [] if c["ds"] and c["mfr"].lower().startswith(mpn.lower())]
    return [c["ds"] for c in sorted(cs, key=lambda c: (c["mfr"].lower() != mpn.lower(), *jlc_sort_key(c)))]


def download(url, path):
    url = url.replace("ti.com/cn/lit/", "ti.com/lit/")  # 중국어판 대신 영문판
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        b = r.read()
    if not b.startswith(b"%PDF"):
        raise RuntimeError("PDF 아님 (%s)" % url)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b)
    return path


def get_datasheet(mpn, out, lib_url=""):
    # 순서: KiCad 라이브러리 URL → JLC 부품 목록의 데이터시트 링크 → DigiKey 제품 페이지 (DigiKey 검색은 다른 제품 문서를 줄 때가 있음, HR911105A 2026-12-22 확인)
    found, log = [], []
    sources = [("라이브러리", lambda: [lib_url] if lib_url.startswith("http") else []), ("JLCPCB", lambda: jlc_datasheets(mpn)),
               ("DigiKey", lambda: digikey_datasheet(mpn))]
    base = (re.match(r"[A-Za-z]+\d+", mpn) or [None])[0]
    if base and base != mpn:  # 주문 품번이 아니면 결과가 없으므로 기본 품번(MCP73831-2-OT → MCP73831)으로 한 번 더
        sources.append(("JLCPCB(%s)" % base, lambda: jlc_datasheets(base)))
    for name, get in sources:
        try:
            urls = get()
        except Exception as e:
            log.append("%s 검색 실패: %s" % (name, e))
            continue
        if urls is None:  # Orca 필요한 경로
            log.append("%s: 건너뜀(Orca 없음)" % name)
            continue
        for url in urls[:2]:
            found.append(url)
            try:
                return download(url, out / (safe(mpn) + ".pdf")), url
            except Exception as e:  # 제조사 서버가 스크립트 다운로드를 막는 경우가 있음
                log.append("%s 링크 다운로드 실패: %s" % (name, e))
        if not urls:
            log.append("%s: 링크 없음" % name)
    print("\n".join(log), file=sys.stderr)
    return None, (found[0] if found else "")  # URL만 찾았으면 WebFetch·브라우저로 받게 돌려줌


def octopart_summary(mpn):
    t = browse("https://octopart.com/search?q=" + urllib.parse.quote(mpn), wait="document.body.innerText.includes(%s)" % json.dumps(mpn), ms=45000)
    if t is None:
        return None
    i =t.find(mpn, t.find(mpn) + 1)  # 첫 번째는 검색어 표시
    lines = [l.strip() for l in t[max(i, 0):].splitlines() if l.strip()]
    return " | ".join(lines)[:2500]


# 5. 부품 DB 카드
CARD = """# {mpn}

- 제조사: {mfr}
- 설명: {desc}
- 패키지: {pkg}
- KiCad: 심볼 `{sym}`, 풋프린트 `{fp}`
- LCSC: {lcsc}
- 데이터시트: {ds}

## 핵심 사양
(데이터시트를 읽고 채움: 전압·전류 한계, 주요 특성값, 동작 온도)

## 핀
(핀 번호 · 이름 · 기능)

## 레이아웃 권장
(데이터시트 쪽번호와 함께: 디커플링, 배치, 열, 금지영역)

## 실사용 메모
(날짜 · 프로젝트 · 알게 된 점)

## 사용 프로젝트
"""


def card(mpn, sym=None):
    root = db_root()
    path = root / "parts" / (safe(mpn) + ".md")
    if path.exists():
        print("이미 있음:", path)
        return
    e = next((x for x in sym_index() if x["id"] == sym), None) if sym else \
        next((x for x in lib_search([mpn], 50) if x["id"].split(":")[1].lower() == mpn.lower()), None)
    j = None
    try:
        cs, src = jlc_search(mpn, 50)
        j = next((c for c in cs if c["mfr"].lower() == mpn.lower()), None) or \
            min((c for c in cs if c["mfr"].lower().startswith(mpn.lower())), key=lambda c: len(c["mfr"]), default=None)  # KiCad 심볼명(AP2112K-3.3) → 주문 품번(AP2112K-3.3TRG1), 접미사가 짧은 것(클론 표기 제외)
    except Exception as ex:
        print("JLC 검색 실패:", ex, file=sys.stderr)
    f, url = get_datasheet(mpn, root / "datasheets", e["ds"] if e else "")
    if "x-oss-" in url:  # JLCPCB 서명 링크는 30분 뒤 만료되므로 서명을 뺀 주소만 적음
        url = url.split("?")[0] + " (JLCPCB 임시 링크, 다시 받으려면 parts.py ds)"
    ds =("`%s` (원본 %s)" % (f.relative_to(root).as_posix(), url)) if f else (url or "(못 찾음: 웹 검색 필요)")
    lcsc = ("C%s (JLC %s, %s, 단가 %s, 참고값 %s %s)" % (j["lcsc"], j["class"], stock_text(j), price_text(j), src, date.today())) if j else "(없음)"
    desc = (e and e["desc"]) or (j and j["description"][:120]) or ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CARD.format(mpn=mpn, mfr=(j and j.get("maker")) or "",desc=desc, pkg=(j and j["package"]) or "", sym=e["id"] if e else "(라이브러리에 없음)",
                                fp=(e and e["fp"]) or "", lcsc=lcsc, ds=ds), encoding="utf-8")
    idx = root / "INDEX.md"
    if not idx.exists():
        idx.write_text("# 부품 DB\n\n품번 | 설명 | 패키지\n\n", encoding="utf-8")
    with idx.open("a", encoding="utf-8") as w:
        w.write("- [%s](parts/%s.md) | %s | %s\n" % (mpn, safe(mpn), desc[:80], (j and j["package"]) or ""))
    gi = root / ".gitignore"
    if not gi.exists():
        gi.write_text("datasheets/\n", encoding="utf-8")  # 데이터시트는 재배포하지 않고 카드의 원본 URL로 다시 받음
    print("카드 생성:", path)
    print("데이터시트:", ds)


def find(words):
    root = db_root()
    ws = [w.lower() for w in words]
    if not (root / "parts").is_dir():
        print("부품 DB 없음 (%s). 첫 카드는 parts.py card <품번>" % root)
        return
    n = 0
    for p in sorted((root / "parts").glob("*.md")):
        t = p.read_text(encoding="utf-8").lower()
        if all(w in t for w in ws):
            n += 1
            print(p.relative_to(root).as_posix(), "|", p.read_text(encoding="utf-8").splitlines()[3][2:][:100])
    if not n:
        print("일치하는 카드 없음")

def bomdata(path, out):  # 종료 코드: 0 전부 조회됨, 1 일부 못 찾음, 2 입력 오류
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except OSError as e:
        print("BOM 못 읽음: %s" % e, file=sys.stderr)
        return 2
    if not rows or "LCSC Part #" not in rows[0]:
        print('BOM 에 "LCSC Part #" 열이 없음', file=sys.stderr)
        return 2
    nums = sorted({(r["LCSC Part #"] or "").strip().upper() for r in rows} - {""})
    data, miss = {}, []
    for n in nums:
        c = lcsc_info(n) if re.fullmatch(r"C\d+", n) else None
        if not c:
            miss.append(n)
        data[n] = {"mpn": c and c["mfr"], "class": c and c["class"], "stock": c and c["stock"], "price": c and c["price"],
                   "source": "jlcparts", "date": date.today().isoformat()}
    Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("%d개 조회, 못 찾음 %d개%s -> %s" % (len(nums), len(miss), " (%s)" % ", ".join(miss) if miss else "", out))
    print(JLC_NOTE % "jlcparts")
    return 1 if miss else 0


def selftest():  # 네트워크 없이 파서·정렬·null 처리 점검
    assert price_tiers("1-49:0.1089,50-149:0.0900,6000-:0.0833") == [(1, 0.1089), (50, 0.09), (6000, 0.0833)]
    assert price_tiers("6000-:0.0833,1-49:0.1") == [(1, 0.1), (6000, 0.0833)] and price_tiers(None) == [] and price_tiers("") == []
    mk = lambda cl, st, pr: {"class": cl, "stock": st, "price": pr}
    cs = [mk("extended", 100, 0.01), mk("basic", 0, 0.5), mk("preferred", 500, 0.2), mk("basic", 9, 0.3), mk("basic", 900, 0.4),
          mk("basic", 900, None), mk("basic", 900, 0.1)]
    got = [(c["class"], c["stock"], c["price"]) for c in sorted(cs, key=jlc_sort_key)]
    assert got == [("basic", 900, 0.1), ("basic", 900, 0.4), ("basic", 900, None), ("basic", 9, 0.3), ("basic", 0, 0.5),
                   ("preferred", 500, 0.2), ("extended", 100, 0.01)], got
    assert stock_text(mk("basic", None, None)) == "재고 확인 못 함" and stock_text(mk("basic", 0, None)) == "재고 0"
    assert price_text(mk("basic", 1, None)) == "단가 없음" and price_text(mk("basic", 1, 0.1577)) == "$0.1577"
    assert word_miss(["0603", "10k", "1%"], "c1 x ±1% 10kω 0603") == 0 and word_miss(["0603", "10k"], "c2 y 110kω 0603") == 1
    lut = [["Basic/Extended", {"values": {"x": ["Basic", "identifier"]}}], ["Package", {"values": {"identifier": ["SOT-23", "identifier"]}}]]
    row = jlcparts_row(["C15127", "AO3401A", 3, "P", "http://x", [{"qFrom": 50, "price": 0.08}, {"qFrom": 1, "price": 0.1}], None, None, [0, 1], 7, 1], lut)
    assert (row["lcsc"], row["class"], row["package"], row["price"], row["stock"]) == (15127, "basic", "SOT-23", 0.1, 7), row
    global orca, TABS
    keep, closed = (orca, TABS), []
    with tempfile.TemporaryDirectory() as d:  # 오래된 표시의 탭만 닫고, 시간 초과면 표시를 남겨 다음에 다시 시도
        TABS = Path(d)
        for n in ("old", "new"):
            (TABS / n).touch()
        os.utime(TABS / "old", (0, 0))

        def orca(*a):
            closed.append(a[-1])
            if len(closed) == 1:
                raise RuntimeError("orca 응답 시간 초과")
        sweep_tabs()
        assert (TABS / "old").exists()
        sweep_tabs()
        assert closed == ["old", "old"] and [m.name for m in TABS.glob("*")] == ["new"]
    orca, TABS = keep
    print("selftest 통과")


PAGE_KEYS = {"핀": r"pin (description|configuration|function|definition|assignment)s?|pinout|pin out",
             "절대최대정격": r"absolute maximum",
             "권장동작": r"recommended operating",
             "전기적특성": r"electrical characteristics",
             "레이아웃": r"layout|pcb design|land pattern|footprint|keep-?out|placement guide",
             "응용회로": r"typical application|application circuit|reference design|schematic",
             "패키지": r"package (outline|dimension|information)|mechanical (data|drawing)"}


def pages(pdf, extra):
    import pypdfium2
    d = pypdfium2.PdfDocument(pdf)
    texts = [pg.get_textpage().get_text_range().lower() for pg in d]
    keys = {w: re.escape(w) for w in extra} if extra else PAGE_KEYS
    print("%s: %d쪽" % (pdf, len(texts)))
    for name, rx in keys.items():
        hits = []
        for i, t in enumerate(texts):
            n = len(re.findall(rx, t, re.I))
            if n:
                head = any(re.search(rx, l, re.I) for l in t.splitlines()[:12])  # 쪽 머리에 있으면 그 절의 본문일 가능성이 큼
                hits.append((not head, -n, i + 1))
        print("  %s: %s" % (name, ", ".join(str(h[2]) for h in sorted(hits)[:4]) or "-"))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--selftest"]:
        selftest()
        sys.exit(0)
    need = {"lib": 1, "jlc": 1, "bomdata": 1, "ds": 1, "price": 1, "card": 1, "find": 1, "pages": 1, "text": 2, "png": 2}
    if not a or a[0] not in need or len(a) - 1 < need[a[0]]:
        sys.exit(__doc__)
    cmd, rest = a[0], a[1:]
    if cmd == "lib":
        for e in lib_search(rest):
            print("%s | %s | %s | %s" % (e["id"], e["fp"] or "-", e["desc"][:90], e["ds"] if e["ds"] not in ("", "~") else "-"))
    elif cmd == "jlc":
        qs = [q for q in rest if q != "--each"] if "--each" in rest else [" ".join(rest)]
        with ThreadPoolExecutor(JLC_THREADS) as ex:
            res = list(ex.map(jlc_search, qs))
        for q, (cs, src) in zip(qs, res):
            if len(qs) > 1:
                print("== %s" % q)
            for c in cs:
                print("C%s | %s | %s | %s | %s | %s" % (c["lcsc"], c["mfr"], c["class"], stock_text(c), price_text(c), (c.get("maker") or "제조사 표시 없음") + " | " + c["description"][:110]))
            print(JLC_NOTE % src if cs else src if src == NOT_ASKED else "검색 결과 없음 (조회 경로: %s). 품번 일부로 다시 검색하거나 웹 검색 필요" % src)
    elif cmd == "bomdata":
        if "-o" not in rest[1:] or rest.index("-o") + 1 >= len(rest):
            print("사용: parts.py bomdata <bom.csv> -o <parts.json>", file=sys.stderr)
            sys.exit(2)
        sys.exit(bomdata(rest[0], rest[rest.index("-o") + 1]))
    elif cmd == "ds":
        out = Path(rest[rest.index("--out") + 1]) if "--out" in rest else db_root() / "datasheets"
        mpn, link = rest[0], ""
        if re.fullmatch(r"C\d+", mpn):  # 그 번호에 붙은 문서를 먼저 받음. 품번으로만 찾으면 같은 이름의 다른 회사 문서가 옴 (SM712 등)
            c = lcsc_info(mpn)
            if c:
                mpn, link = c["mfr"], c.get("ds", "")
                print("%s = %s" % (rest[0], mpn))
        f, url = get_datasheet(mpn, out, link)
        print(f if f else "다운로드 실패", url)
    elif cmd == "price":
        print(octopart_summary(rest[0]) or "건너뜀(Orca 없음): Octopart 가격 비교")
    elif cmd == "card":
        card(rest[0], rest[rest.index("--sym") + 1] if "--sym" in rest else None)
    elif cmd == "find":
        find(rest)
    elif cmd == "pages":
        pages(rest[0], rest[1:])
    elif cmd == "png":
        import pypdfium2
        d = pypdfium2.PdfDocument(rest[0])
        out = Path(rest[rest.index("--out") + 1]) if "--out" in rest else Path(rest[0]).parent / "pages"
        out.mkdir(parents=True, exist_ok=True)
        for part in rest[1].split(","):
            lo, _, hi = part.partition("-")
            for n in range(int(lo), int(hi or lo) + 1):
                if 1 <= n <= len(d):
                    f = out / ("%s-p%d.png" % (Path(rest[0]).stem, n))
                    d[n - 1].render(scale=2).to_pil().save(f)  # 2배: 0.4mm 피치 핀 번호까지 읽히는 크기
                    print(f)
    elif cmd == "text":
        import pypdfium2
        d = pypdfium2.PdfDocument(rest[0])
        for part in rest[1].split(","):
            lo, _, hi = part.partition("-")
            for n in range(int(lo), int(hi or lo) + 1):
                if 1 <= n <= len(d):
                    print(f"=== {n}쪽 ===\n" + d[n - 1].get_textpage().get_text_range())
