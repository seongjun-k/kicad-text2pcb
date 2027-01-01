# 출고 판정 — ERC·DRC·미연결·몸체 겹침·외곽 밖·3D 모델·배치·배선 각도·차동쌍 길이차·임피던스·핀-패드 번호 검사를 한 명령으로 돌리고 한 화면으로 판정
# 사용: python gate.py <프로젝트 폴더 또는 .kicad_pro>      (python gate.py --selftest 로 자체 점검)
#   검사: 회로도 ERC, DRC 오류, DRC 미연결 (kicad-cli) / kce pcb connectivity, pcb score 겹침·외곽 밖, pcb models --missing /
#         layout.py check, boardcheck.py (배선 각도, 차동쌍, 바닥 패드 비아, 비아 자리, 나사 홀 접지 등. KiCad 내장 Python 은 kpaths 로 찾음) / 핀-패드 번호 (kce sch components 의 핀 번호가 풋프린트 패드에 있는지)
#   검사마다 상태 PASS / FAIL / NO_COVERAGE(검사한 대상 0) / SKIPPED(도구 없음·실행 실패). NO_COVERAGE·SKIPPED 는 통과가 아님
#   세부는 <프로젝트 폴더>/gate.json (검사마다 target·checked·excluded·violations 네 수와 위반 항목)
#   종료 코드: 0 통과, 1 위반 또는 통과 아님 항목 있음, 2 실행 못 함(입력 오류, 모든 검사가 SKIPPED)
#   전기·제조 검토(kicad-happy)는 review.py 가 맡아 여기서 부르지 않음
import sys, os, re, json, shutil, signal, tempfile, subprocess
from pathlib import Path
import kpaths, drc

PASS, FAIL, NOCOV, SKIP = "PASS", "FAIL", "NO_COVERAGE", "SKIPPED"
ITEMS_MAX = 20     # [개] gate.json 에 적는 위반 항목 수 상한
Z_FRAC_MIN = 0.8   # 팬아웃을 뺀 차동쌍 길이 중 목표 임피던스 안이어야 하는 비율
SCREEN_MAX = 30    # [줄] 화면 상한
MODEL_FIX = "라이브러리에 STEP 이 없으면 다른 풋프린트, 또는 KiCad demos 폴더의 같은 이름 STEP 을 프로젝트 3d/ 로 복사 후 kce pcb model set"
KCE = shutil.which("kce")  # 없으면 kce 검사는 SKIPPED
REPORT_LANG = "최종 보고는 사용자가 처음 요청한 언어로 작성 (이 파일들의 언어가 아님)"
RUN_TIMEOUT = 900  # [s] 외부 명령 하나의 제한 시간 (229부품 보드의 전류 경로 20개가 298초, 2026-12-24 측정)


# 1. 검사 결과 한 건을 만드는 함수. target 대상 / checked 검사함 / excluded 제외 / violations 위반, 셀 수 없는 검사는 None
def res(name, status, target=None, checked=None, excluded=None, violations=None, reason="", items=()):
    return dict(name=name, status=status, target=target, checked=checked, excluded=excluded,
                violations=violations, reason=reason, items=list(items)[:ITEMS_MAX])


# 2. 셀 수 있는 검사의 상태를 정하는 함수: 위반 있으면 FAIL, 검사한 것이 0이면 NO_COVERAGE, 아니면 PASS
def judge(name, target, checked, violations, reason="", items=()):
    st = FAIL if violations else NOCOV if not checked else PASS
    return res(name, st, target, checked, target - checked, violations, reason, items)


# 3. 판정 집계: (판정 문구, 종료 코드). 모든 검사가 SKIPPED 면 실행 못 함(2)
def verdict(checks, zones=()):
    st = [c["status"] for c in checks]
    if st and all(s == SKIP for s in st):
        return "실행 못 함", 2
    if FAIL in st:
        return "실패", 1
    if SKIP in st or NOCOV in st:
        return "미완료(통과 아님 항목 있음)", 1
    return ("통과(검사 없음 구간 있음)" if zones else "통과"), 0


# 4. 차동쌍 이름 판별 (gate, boardcheck, routegen 공용). 대소문자 무시, 앞의 / 무시.
#    끝 글자가 P/N(M) 또는 +/- 이고 그 앞이 D(맨 앞, _ 나 USB 뒤, 숫자 하나 붙어도 됨), TX, RX, CLK, _ 로 끝나는 이름만 봄:
#    USB_DP/DN(DM), D+/D-, ETH_TXP/TXN, RX+/RX-, CLK_P/CLK_N, MIPI_D0P/D0N.
#    BAT+/BAT-, VIN+/VIN-, VREF+/-, IN+/IN-, VOUTP/VOUTN 같은 전원, 아날로그 넷은 차동쌍이 아님
#    BAT_P/BAT_N, ISH1_P/ISH1_N(션트), SW_P/SW_N, IN1_P/IN1_N, CFLY_P/CFLY_N 처럼 전원, 전류 감지, 아날로그 이름 뒤의 _P/_N 도 뺌 (2026-12-23 과제 보드에서 확인)
ANALOG_RE = re.compile(r"(^|[_/.])(V?(BAT|IN|OUT|REF)|PV|SW|I?SH|I?SN?S|I?SENSE|SHUNT|CS|CSA|C?FLY|AIN|LC|SIG|AMP|MIC|SPK|TEMP)\d*_$")
DIFF_RE = re.compile(r"^(.*(?:(?:^|[_/.]|USB)D\d?|TX\d?|RX\d?|CLK|_))([PNM+-])$")


def diff_pair_nets(names):
    # 4-1. (기준 이름, P 넷, N 넷) 목록을 돌려주는 함수. 넷 이름은 받은 그대로
    up = {}
    for n in names:
        up.setdefault(n.lstrip("/").upper(), n)
    out = []
    for u, n in sorted(up.items()):
        m = DIFF_RE.match(u)
        if m and m.group(2) in "P+" and not ANALOG_RE.search(m.group(1)):
            mate = up.get(m.group(1) + "-") if m.group(2) == "+" else up.get(m.group(1) + "N") or up.get(m.group(1) + "M")
            if mate:
                out.append((n.lstrip("/")[:-1], n, mate))
    return out


def diff_pairs(names):
    # 4-2. 차동쌍 기준 이름 목록을 돌려주는 함수
    return sorted({base for base, _, _ in diff_pair_nets(names)})


# 5. 외부 명령을 돌려 (종료 코드, 표준출력, 표준오류) 를 돌려주는 함수, 실행 못 하면 OSError
#    제한 시간을 넘기면 손자 프로세스까지 끊음 (kce 가 띄운 KiCad python 이 남아 쌓이는 것을 막음)
def sh(cmd, cwd=None, limit=None):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                         cwd=cwd, start_new_session=os.name != "nt")
    try:
        out, err = p.communicate(timeout=limit or RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    return p.returncode, out, err


# 6. kce --json 호출: JSON 또는 RuntimeError(이유 한 줄)
def kce(pro, *args):
    try:
        rc, out, err = sh([KCE, "--json", "-p", str(pro), *args])
    except subprocess.TimeoutExpired:
        raise RuntimeError("kce %s 제한 시간(%ds) 초과" % (" ".join(args[:2]), RUN_TIMEOUT))
    js = kpaths.kce_json(out, err)
    if js is None or (rc and isinstance(js, dict) and js.get("error") and not out.strip()):
        raise RuntimeError("kce %s 실패(종료 코드 %d): %s" % (" ".join(args[:2]), rc, kpaths.kce_error(out, err)[:200]))
    return js


# 7. 보드 파일에서 구리 층 수, 풋프린트 수, 넷 이름을 세는 함수 (kce 없이도 쓰려고 파일을 직접 읽음)
def board_facts(pcb):
    t = Path(pcb).read_text(encoding="utf-8", errors="replace")
    layers = len(re.findall(r'^\s*\(\d+ "[^"]+" (?:signal|power|mixed|jumper)', t, re.M))
    return layers, len(re.findall(r"^\s*\(footprint ", t, re.M)), sorted(set(re.findall(r'\(net (?:\d+ )?"([^"]+)"\)', t)))  # KiCad 10 은 번호 없이 패드·트랙마다 적음


# 8. 회로도 ERC (kicad-cli). 대상은 하위 시트까지 배치된 심볼 수
def count_symbols(sch):
    # 8-1. 심볼 수를 세는 함수. 첫 시트에 하위 시트만 있는 회로도도 있어 연결된 시트 파일을 모두 읽음 (kicad-cli erc 도 전부 검사함)
    n, seen, todo = 0, set(), [Path(sch)]
    while todo:
        f = todo.pop().resolve()
        if f in seen or not f.is_file():
            continue
        seen.add(f)
        t = f.read_text(encoding="utf-8", errors="replace")
        n += len(re.findall(r'\(lib_id "', t))
        todo += [f.parent / s for s in re.findall(r'"Sheet ?file" "([^"]+)"', t)]
    return n


def check_erc(sch):
    cli, _ = kpaths.locate("cli")
    if not cli:
        return res("ERC", SKIP, reason="kicad-cli 를 찾지 못함")
    if not sch.is_file():
        return res("ERC", SKIP, reason="회로도 파일 없음")
    n = count_symbols(sch)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "erc.json")
            sh([str(cli), "sch", "erc", "--format", "json", "--severity-all", "-o", out, str(sch)])
            d = json.load(open(out, encoding="utf-8"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return res("ERC", SKIP, reason="kicad-cli ERC 실패: %s" % str(e)[:80])
    v = [x for s in d.get("sheets", []) for x in s.get("violations", [])]
    err = [x for x in v if x.get("severity") == "error"]
    return judge("ERC", n, n, len(err), "경고 %d" % (len(v) - len(err)),
                 ["%s | %s" % (x["type"], x["description"][:60]) for x in err])


# 8-2. DRC 경고 중 한쪽 끝이 떠 있는 전원 비아 ["+5V@70.60,65.80"]. 신호 비아는 DRC 경고로 충분하고, 전원은 비아를 여러 개 둔 뜻이 사라지므로 따로 알림
def loose_vias(v):
    out = []
    for x in v:
        m = re.search(r"\[([^\]]+)\]", x["items"][0]["description"]) if x["type"] == "via_dangling" and x.get("items") else None
        if m and POWER_NAME.match(m[1]):
            out.append("%s@%.2f,%.2f" % (m[1], x["items"][0]["pos"]["x"], x["items"][0]["pos"]["y"]))
    return out


# 9. DRC 오류와 DRC 미연결 (kicad-cli, drc.py 와 같은 기준). 두 검사를 한 번의 실행으로 만듦
def check_drc(pcb, nfp):
    try:
        v, un = drc.run(str(pcb))
    except (RuntimeError, SystemExit, subprocess.TimeoutExpired) as e:
        why = "kicad-cli 를 찾지 못함" if isinstance(e, SystemExit) else str(e)[:100]
        return res("DRC", SKIP, reason=why), res("미연결(DRC)", SKIP, reason=why), None
    err = [x for x in v if x.get("severity") == "error" and x["type"] not in drc.IGNORE]
    lone = loose_vias(v)
    a = judge("DRC", nfp, nfp, len(err), "경고 %d" % (len(v) - len(err)) + (", 한쪽만 이어진 전원 비아 %d개(전류가 옆 비아로 몰림, 잇거나 지울 것): %s" % (len(lone), " ".join(lone[:5])) if lone else ""),
              ["%s | %s" % (x["type"], " / ".join(i["description"][:30] for i in x["items"])) for x in err])
    b = judge("미연결(DRC)", nfp, nfp, len(un), "",
              [" / ".join(i["description"][:40] for i in u["items"]) for u in un])
    return a, b, len(un)


# 10. kce pcb connectivity (미연결 연결 수·미완성 넷) 와 DRC 미연결 수 대조. 대상은 패드 2개 이상인 넷
def check_conn(pro, drc_unconn):
    try:
        c = kce(pro, "pcb", "connectivity")
        nets = kce(pro, "pcb", "nets")
    except RuntimeError as e:
        return res("연결(kce)", SKIP, reason=str(e))
    multi = [n for n in nets if len(n.get("pads", [])) >= 2]
    bad = c["unrouted_connections"] or c["nets_incomplete"]
    items = ["%s 조각 %d개로 끊김" % (n.get("net"), len(n.get("clusters", []))) for n in c.get("nets", [])]
    note = "연결 %d, 미완성 넷 %d" % (c["unrouted_connections"], c["nets_incomplete"])
    if drc_unconn is not None and drc_unconn != c["unrouted_connections"]:
        bad += 1
        items.append("DRC 미연결 %d 와 kce 연결 %d 가 다름" % (drc_unconn, c["unrouted_connections"]))
        note += ", DRC 미연결 %d 와 불일치" % drc_unconn
    return judge("연결(kce)", len(nets), len(multi), bad, note, items)


# 11. kce pcb score: 몸체 겹침과 외곽 밖 부품은 위반, 연결선 총 길이(hpwl)는 기록만
#     back = 뒷면 부품 참조 집합. kce 는 면을 구분하지 않으므로 앞면 부품과 뒷면 부품이 위아래로 겹친 쌍은 뺌
def check_score(pro, nfp, back=(), body_out=None):
    try:
        s = kce(pro, "pcb", "score")
    except RuntimeError as e:
        return res("겹침", SKIP, reason=str(e)), res("외곽 밖", SKIP, reason=str(e)), None
    if s.get("error") or not s.get("outline", {}).get("closed"):
        why = "닫힌 보드 외곽 없음: %s" % (s.get("error") or "")[:60]
        return res("겹침", SKIP, reason=why), res("외곽 밖", SKIP, reason=why), None
    ov, out = s["courtyard_overlaps"], s["outside_outline"]
    fb = len(s.get("courtyard_fallback_refs", []))
    pairs = [p for p in ov["pairs"] if (p["a"] in back) == (p["b"] in back)]
    gone = len(ov["pairs"]) - len(pairs)
    note = ", ".join(x for x in ("몸체 폴백 %d" % fb if fb else "", "앞뒷면 쌍 %d개 제외" % gone if gone else "") if x)
    a = judge("겹침", nfp, nfp, ov["count"] - gone, note,
              ["%s-%s 면적 %.1f" % (p["a"], p["b"], p["area"]) for p in pairs])
    refs = [f["reference"] for f in out["footprints"]]
    if body_out is not None and refs:  # kce 는 코트야드와 금지영역까지 부품 크기로 봄. 몸체+패드(boardcheck)가 안에 있으면 위반 아님
        real = [r for r in refs if r in body_out]
        b = judge("외곽 밖", nfp, nfp, len(real), "코트야드만 나간 %d개 제외" % (len(refs) - len(real)) if len(real) < len(refs) else "", real)
    else:
        b = judge("외곽 밖", nfp, nfp, out["count"], "", refs)
    return a, b, s["hpwl"]["total"]


# 12. kce pcb models --missing: 대상은 풋프린트 수, 검사함은 3D 모델이 지정된 수
def check_models(pro, nfp):
    try:
        m = kce(pro, "pcb", "models", "--missing")
    except RuntimeError as e:
        return res("3D 모델", SKIP, reason=str(e))
    return judge("3D 모델", nfp, m["models"], m["missing"], MODEL_FIX if m["missing"] else "",
                 ["%s %s" % (x["reference"], x["file"].rsplit("/", 1)[-1]) for x in m["missing_models"]])


# 13. layout.py check (KiCad 내장 Python). "위반 N" 첫 줄과 위반 항목을 읽음
def check_layout(pcb, nfp):
    py, _ = kpaths.locate("python")
    if not py:
        return res("배치", SKIP, reason="KiCad 내장 Python 을 찾지 못함")
    try:
        rc, out, err = sh([str(py), str(Path(__file__).with_name("layout.py")), "check", str(pcb)])
    except (OSError, subprocess.TimeoutExpired) as e:
        return res("배치", SKIP, reason="layout.py 실행 실패: %s" % str(e)[:80])
    m = re.match(r"위반 (\d+)", out)
    if not m:
        return res("배치", SKIP, reason="layout.py 실패: %s" % ((err or out).strip().splitlines() or ["출력 없음"])[-1][:80])
    return layout_result(nfp, int(m.group(1)), out.splitlines()[1:])


def layout_result(nfp, bad, lines):  # "알림:" 줄(너무 빈 보드)은 위반 항목에서 빼고 이유 칸에 적음
    note = [x[3:].strip() for x in lines if x.startswith("알림:")]
    return judge("배치", nfp, nfp, bad, " / ".join(note), [x.strip() for x in lines if not x.startswith("알림:")])


# 14. boardcheck.py (KiCad 내장 Python) 결과 JSON, 실행 못 하면 (None, 이유)
def board_geom(pcb):
    py, _ = kpaths.locate("python")
    if not py:
        return None, "KiCad 내장 Python 을 찾지 못함"
    try:
        rc, out, err = sh([str(py), str(Path(__file__).with_name("boardcheck.py")), str(pcb)])
        return json.loads(out[out.index("{"):]), ""
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return None, "boardcheck.py 실패: %s" % str(e)[:80]


# 15. 배선 각도와 차동쌍 길이차·임피던스. 차동쌍이 없으면 차동쌍 검사는 넣지 않음
def check_geom(g, why):
    if g is None:
        return [res("배선 각도", SKIP, reason=why)]
    ko = g.get("keepout") or {"areas": 0}
    out = [judge("금지 영역", ko["areas"], ko["areas"], len(ko["inside"]), "안테나나 접점 밑, 영역 밖으로 옮길 것 (KiCad DRC 는 버전에 따라 못 잡음)" if ko["inside"] else "", ko["inside"])] if ko["areas"] else []
    ep = g.get("ep") or {"checked": 0}
    if ep["checked"]:
        out.append(judge("바닥 패드 열 비아", ep["checked"], ep["checked"], len(ep["few"]), "패드 안에 GND 비아를 넣어 열과 접지를 안쪽 면으로 뺄 것" if ep["few"] else "", ep["few"]))
    vi = g.get("vias") or {"checked": 0}
    if vi["checked"]:
        out.append(judge("비아 자리", vi["checked"], vi["checked"], len(vi["in_pad"]) + len(vi["overlap"]),
                         "패드 안 비아는 납이 빠지므로 패드 밖으로(메움 주문이면 design-rules.json via_in_pad_ok), 겹친 드릴은 하나로" if vi["in_pad"] or vi["overlap"] else "",
                         vi["in_pad"] + ["겹쳐 뚫림 " + x for x in vi["overlap"]]))
    sc = g.get("screws") or {"checked": 0}
    if sc["checked"]:
        note = ", ".join(x for x in ("비도금 %d개(절연이나 케이스 분리가 필요한 보드가 아니면 GND 패드 홀로, new-board.md 2단계)" % len(sc["npth"]) if sc["npth"] else "",
                                     "케이스 넷 " + " ".join(sc["chassis"]) if sc["chassis"] else "") if x)
        out.append(judge("나사 홀 접지", sc["checked"], sc["checked"], len(sc["bare"]), note, ["%s: 도금 나사 홀이 GND 에 붙어 있지 않음" % x for x in sc["bare"]]))
    out.append(judge("배선 각도", g["segments"], g["segments"], len(g["angle_bad"]), "", g["angle_bad"]))
    gp = g.get("gnd_plane")
    if gp and gp["layers"]:
        out.append(judge("GND 내층 신호선", len(gp["layers"]), len(gp["layers"]), len(gp["cross"]),
                         "기준면이 끊김, 바깥층으로 옮길 것 (packs/4layer.md)" if gp["cross"] else "", gp["cross"]))
    bus = g.get("bus") or {"groups": [], "dqs": []}
    if bus["groups"] or bus["dqs"]:
        items = ["%s: %s 기준(%.1fmm)보다 %+.2fmm, 허용 %+.2f~%+.2f" % (q["name"], n, q["ref"], d, q["lo"], q["hi"]) for q in bus["groups"] for n, d in q["bad"].items()]
        items += ["%s: 재지 못함(미배선, 중간 분기, 기준 넷 없음) %s" % (q["name"], " ".join(q["lost"][:8])) for q in bus["groups"] if q["lost"]]
        items += ["%s: 정규식에 맞는 넷이 없음" % q["name"] for q in bus["groups"] if not q["nets"]]
        if not bus["groups"]:
            items = ["DDR 메모리(%s)가 있는데 design-rules.json 에 length_groups 가 없음: 바이트마다 DQS 기준, 주소와 제어는 CLK 기준으로 칩 제조사 지침의 값을 적을 것 (packs/bga.md)" % bus["dqs"][0]]
        n = sum(q["nets"] for q in bus["groups"]) or len(bus["dqs"])
        out.append(judge("버스 길이", n, n, sum(len(q["bad"]) + len(q["lost"]) + (not q["nets"]) for q in bus["groups"]) or (not bus["groups"]) + 0,
                         " / ".join("%s %d개 기준 %smm" % (q["name"], q["nets"], q["ref"]) for q in bus["groups"]), items))
    ps = g["pairs"]
    if ps:
        sk = [p for p in ps if not p.get("chained")] + g.get("chains", [])  # 직렬 커패시터로 나뉜 쌍은 양쪽을 합친 길이로 봄
        done = [p for p in sk if p["measured"]]
        over = [p for p in done if p["skew"] > p["limit"]]
        note = " / ".join("%s %s~%s P %.2f N %.2f 차 %.2fmm(한도 %.2f)" % (p["pair"], p["ends"][0], p["ends"][1], p["lenP"], p["lenN"], p["skew"], p["limit"]) for p in done)
        items = ["%s: 패드-패드 경로 P %.3f N %.3f, 길이차 %.3fmm > 한도 %.2fmm (가지 P %.2f N %.2f 는 경로에 안 듦)" % (
            p["pair"], p["lenP"], p["lenN"], p["skew"], p["limit"], p["stubP"], p["stubN"]) for p in over]
        items += ["%s: 측정 못 함, %s" % (p["pair"], p["reason"]) for p in sk if not p["measured"]]
        out.append(judge("차동쌍 길이차", len(sk), len(done), len(over), note, items))
        zd = [p for p in ps if p["measured"] and p["z_measured"]]
        zbad = [p for p in zd if p["z_frac"] < Z_FRAC_MIN]
        note = " / ".join("%s 패드 사이 %.1fmm 로 짧아서 통과로 셈" % (p["pair"], max(p["lenP"], p["lenN"])) if p.get("z_short") else
                          "%s %.0f~%.0fΩ, 목표 %.0f±%.0f%% 안 %.0f%%" % (p["pair"], p["z_min"], p["z_max"], p["z_target"], 100 * p["z_tol"], 100 * p["z_frac"]) for p in zd)
        if any(p.get("z_stack_assumed") for p in zd):
            note += " (적층 정보 없어 2층 기본 1.6mm FR4 εr 4.5 로 가정)"
        items = ["%s: 목표 안인 길이 %.0f%% < %.0f%% (구간별 %.1f~%.1fΩ). 폭·간격은 impedance.py solve-diff 로 정하고, 길이 맞춤 굴곡으로 간격이 벌어진 곳을 확인" % (
            p["pair"], 100 * p["z_frac"], 100 * Z_FRAC_MIN, p["z_min"], p["z_max"]) for p in zbad]
        items += ["%s: 측정 못 함, %s" % (p["pair"], p.get("z_reason") or p.get("reason")) for p in ps if not p.get("z_measured")]
        out.append(judge("차동쌍 임피던스", len(ps), len(zd), len(zbad), note, items))
        rd = [p for p in ps if "ref_gap" in p]  # 4층 이상에서만 잼
        if rd:
            cut = [p for p in rd if p["ref_gap"] > p["ref_limit"]]
            pw = ["%s %s %.0fmm" % (p["pair"], k, v) for p in rd for k, v in p["ref_other"].items() if v > p["ref_limit"]]
            items = ["%s: (%.1f, %.1f) 까지 %.1fmm 가 기준면 구리 없는 곳을 지남(한도 %.1f). 면의 틈을 피해 옮길 것 (packs/diffpair-usb.md)" % (
                p["pair"], *p["ref_at"], p["ref_gap"], p["ref_limit"]) for p in cut]
            out.append(judge("차동쌍 기준면", len(rd), len(rd), len(cut), "GND 아닌 면 기준: " + ", ".join(pw) + " (USB3, PCIe, HDMI 는 GND 위로)" if pw else "", items))
    return out


# 15-1. 보드 내용으로 적용 규칙 팩(packs/ 파일 이름)을 판별하는 함수. 전력 팩은 전력 MOSFET 이 있을 때
MAINS_OK = re.compile(r"상용 교류\s*[:：]\s*허용")  # design-spec.md 에 사용자가 연 사실을 적는 줄


def applied_packs(layers, names, text):
    return [p for p, on in (("power-stage", bool(power_fets(text))), ("4layer", layers > 2), ("diffpair-usb", bool(diff_pairs(names))),
                            ("rf-module", bool(re.search(r'\(footprint "RF_Module:', text))), ("bga", bool(re.search(r'\(footprint "[^"]*BGA', text))), ("ethernet", bool(re.search(r'\(footprint "[^"]*RJ45', text)))) if on]


# 15-2. 핀-패드 번호 대조: comps = [(참조, 핀 번호 목록, 보드 제외 여부)], pads = {참조: 패드 번호 목록}
#       → (검사한 부품 수, 위반 부품 수, 항목). 핀이 없거나 보드 제외이거나 보드에 없는 부품은 검사 대상이 아님.
#       패드만 있고 핀이 없는 경우(방열·차폐·장착 패드)는 허용하며, 그 패드의 넷 대조는 하지 않음
def pinpad_mismatch(comps, pads):
    checked, items = 0, []
    for ref, pins, skip in comps:
        if skip or not pins or ref not in pads:
            continue
        checked += 1
        miss = sorted(set(pins) - set(pads[ref]), key=lambda s: (len(s), s))
        if miss:
            items.append("%s 핀 %s → 패드 없음" % (ref, ", ".join(miss)))
    return checked, len(items), items


# 15-3. 핀-패드 번호 검사. 핀 번호는 kce sch components, 패드 번호는 boardcheck.py 결과(pad_numbers)에서 읽음
def check_pinpad(pro, g, why):
    name = "핀-패드 번호"
    if g is None:
        return res(name, SKIP, reason=why)
    if not KCE:
        return res(name, SKIP, reason="kce 를 찾지 못함(PATH)")
    try:
        cs = kce(pro, "sch", "components")
    except RuntimeError as e:
        return res(name, SKIP, reason=str(e))
    comps = [(c["ref"], sorted({p for u in c["units"] for p in u["pins"]}), c.get("exclude_from_board", False)) for c in cs]
    checked, bad, items = pinpad_mismatch(comps, g["pad_numbers"])
    if bad:  # 심볼에서 연결 없음(no_connect) 형식인 핀은 실물에 패드가 없어도 됨 (이더넷 잭의 빈 핀 등). 형식은 부품마다 따로 물어야 해서 어긋난 부품만 봄
        nc = {}
        for ref in {i.split()[0] for i in items}:
            try:
                nc[ref] = {p["number"] for p in kce(pro, "sch", "pins", ref) if p.get("type") == "no_connect"}
            except RuntimeError:
                pass
        checked, bad, items = pinpad_mismatch([(r, [p for p in ps if p not in nc.get(r, ())], x) for r, ps, x in comps], g["pad_numbers"])
    return judge(name, len(comps), checked, bad, "", items)


# 15-4. JLC 부품 구멍 사용자 규칙(references/new-board.md 1단계와 같은 값)이 .kicad_dru 에 없는 항목 목록을 돌려주는 함수
JLC_HOLE_RULES = (("hole_to_hole", 0.45, "구멍 간 0.45mm"), ("hole_clearance", 0.28, "PTH-구리 0.28mm"))  # [mm]


def jlc_rules_missing(dru_text):
    have = {}
    dru_text = "".join(r for r in re.split(r'(?=\(rule ")', dru_text) if not r.startswith('(rule "Screw head"'))
    for k, v in re.findall(r"\(constraint\s+(hole_to_hole|hole_clearance)\s*\(min\s+([\d.]+)\s*mm\s*\)", dru_text):  # kce custom-remove 는 파일을 여러 줄 형식으로 다시 씀
        have[k] = max(have.get(k, 0.0), float(v))
    return [desc for k, mn, desc in JLC_HOLE_RULES if have.get(k, 0.0) < mn]


# 15-5. 보드 폴더에서 바꾼 검사 기준 목록을 돌려주는 함수: design-rules.json 에서 기본값과 다른 값, JLC 구멍 규칙 밖의 .kicad_dru 규칙
#       기준을 풀어 통과한 것이 판정 화면에서 안 보이면 사람이 놓치므로 이름을 그대로 보여 줌
def rule_changes(pro):
    out = []
    p = pro.parent / "design-rules.json"
    if p.is_file():
        try:
            over = json.loads(p.read_text(encoding="utf-8"))
            base = json.loads((Path(__file__).resolve().parent / "design-defaults.json").read_text(encoding="utf-8"))
            out += ["%s %s→%s" % (k, "추가" if k == "diffpair_rules" else base.get(k, "없음"), v) for k, v in over.items() if not k.startswith("_") and base.get(k) != v]
        except (ValueError, OSError, AttributeError) as e:
            out.append("design-rules.json 읽지 못함(%s)" % e)
    dru = pro.with_suffix(".kicad_dru")
    if dru.is_file():
        for name, body in re.findall(r'\(rule "([^"]+)"(.*?)(?=\(rule "|\Z)', dru.read_text(encoding="utf-8", errors="replace"), re.S):
            if set(re.findall(r"\(constraint (\w+)", body)) - {"hole_to_hole", "hole_clearance"}:
                out.append('.kicad_dru "%s"' % name)
    return out


# 15-6. 전력 MOSFET (참조 Q 로 시작, 방열 탭이 있는 패키지) 참조 목록을 보드 파일 글에서 찾는 함수
POWER_FET = re.compile(r"TDSON|TSDSON|PowerPAK|LFPAK|PQFN|PowerDI|PowerFLAT|DualPower|NexFET|VSONP|D2PAK|TO-(?:220|247|25[12]|263)")


def power_fets(text):
    out = []
    for b in re.split(r'\n\s*(?=\(footprint ")', text)[1:]:
        ref = re.search(r'\(property "Reference" "(Q[^"]*)"', b)
        if ref and POWER_FET.search(b.split('"', 2)[1]):
            out.append(ref.group(1))
    return sorted(out)


# 15-6-1. 스위칭 전원의 전원 쪽 넷: 인덕터(L) 한쪽이 전원 이름 넷이고 다른 쪽이 U 나 Q 에 닿은 이름 없는 넷.
#         둘 다 전원 이름이 아니면(/BUCK_OUT) uH 인덕터에서 접지로 가는 커패시터가 한쪽에만 있을 때 그쪽. 비드(FB)와 RF 인덕터는 해당 없음
POWER_NAME = re.compile(r"(?:.*/)?(?:\+|VCC|VDD|VBUS|VIN|VBAT|VSYS|\d+V\d*)", re.I)


def supplies(text):
    nets, caps, coils = set(), set(), []
    for b in re.split(r'\n\s*(?=\(footprint ")', text)[1:]:
        ref = re.search(r'\(property "Reference" "([^"]*)"', b)
        got = set(re.findall(r'\(net (?:\d+ )?"([^"]+)"\)', re.split(r"\n\t\)", b)[0]))  # 마지막 부품 뒤에 이어지는 배선과 존의 넷은 뺌
        ref = ref.group(1) if ref else ""
        if re.match(r"[UQ]\d", ref):
            nets |= got
        elif re.match(r"C\d", ref) and any("GND" in n.upper() for n in got):
            caps |= got
        elif re.match(r"L\d", ref) and len(got) == 2:
            coils.append((got, re.search(r'\(property "Value" "[^"]*\d\s*[uµμ]H?\b', b)))
    out = set()
    for got, micro in coils:
        a = [n for n in got if POWER_NAME.match(n)] or [n for n in got if micro and n in caps]
        if len(a) == 1 and (got - set(a)) <= nets:
            out.add(a[0])
    return sorted(out)


# 15-7. 전류 경로: 전력 MOSFET 이나 스위칭 전원이 있으면 current.json 의 경로로 current.py 를 다시 돌림. 경로에 안 든 MOSFET 과 전원 넷도 위반
#       (선 하나가 전력 존을 잘라 비아 하나에 24A 가 몰린 보드를 다른 검사가 모두 통과시킴)
def fets_left(fets, paths):
    used = {r.strip().partition(".")[0] for p in paths for side in p.rsplit(":", 3)[1:3] for r in side.split(",")}
    return [r for r in fets if r not in used]


def check_current(pcb, text):
    fets, rails, name = power_fets(text), supplies(text), "전류 경로"
    if not fets and not rails:
        return []
    n = len(fets) + len(rails)
    try:
        a = json.loads((pcb.parent / "current.json").read_text(encoding="utf-8"))
        left = fets_left(fets, a["path"]) + [r for r in rails if r.rsplit("/", 1)[-1] not in {p.rsplit(":", 3)[0].rsplit("/", 1)[-1] for p in a["path"]}]
    except (OSError, ValueError, KeyError, TypeError):
        return [judge(name, n, n, n, "", ["current.py 를 돌린 기록 없음: %s (packs/power.md, 모터 드라이버는 packs/power-stage.md 4절 6번)" % ", ".join(fets + rails)])]
    py, _ = kpaths.locate("python")
    if not py:
        return [res(name, SKIP, reason="KiCad 내장 Python 을 찾지 못함")]
    cmd = [str(py), str(Path(__file__).with_name("current.py")), str(pcb)] + [x for p in a["path"] for x in ("--path", p)]
    cmd += [x for k in ("oz", "rise", "drop", "grid") if a.get(k) is not None for x in ("--" + k, str(a[k]))]
    try:
        rc, out, err = sh(cmd)
    except (OSError, subprocess.TimeoutExpired) as e:
        return [res(name, SKIP, reason="current.py 실패: %s" % str(e)[:80])]
    if rc not in (0, 1):
        return [res(name, SKIP, reason="current.py 실패: %s" % ((err or out).strip().splitlines() or ["출력 없음"])[-1][:80])]
    last = [x.strip() for x in out.splitlines() if "FAIL" in x or x.startswith("PASS")]
    items = (["경로에 없는 MOSFET 이나 전원 넷: " + ", ".join(left)] if left else []) + (last if rc else [])
    return [judge(name, n, n - len(left), len(left) + rc, last[-1] if last and not rc else "", items)]


# 15-6. 넷 클래스 패턴이 Git Bash 경로 변환으로 'E:/Git/VIN' 처럼 바뀌었는지 보는 검사. 그런 패턴은 어떤 넷에도 안 맞아 배선 폭과 간격 규칙이 조용히 빠짐
def check_netclass(pro):
    try:
        pats = [x["pattern"] for x in json.loads(pro.read_text(encoding="utf-8")).get("net_settings", {}).get("netclass_patterns") or []]
    except (ValueError, OSError, KeyError) as e:
        return res("넷 클래스 이름", SKIP, reason="프로젝트 파일 읽지 못함(%s)" % e)
    bad = [p for p in pats if re.match(r"[A-Za-z]:[/\\]", p)]
    return res("넷 클래스 이름", FAIL if bad else PASS, len(pats), len(pats), 0, len(bad), "",
               ["'%s' 는 넷이 아니라 경로: .kicad_pro 의 netclass_patterns 에서 지우고 MSYS_NO_PATHCONV=1 로 다시 assign" % p for p in bad])


# 16. 전체 실행: 검사 목록, 검사 없음 구간, 지표를 (checks, zones, values) 로 돌려주는 함수
def run_all(pro):
    pcb, sch = pro.with_suffix(".kicad_pcb"), pro.with_suffix(".kicad_sch")
    layers, nfp, names = board_facts(pcb)
    checks, values = [check_erc(sch), check_netclass(pro)], {}
    g, why = board_geom(pcb)
    d, u, unconn = check_drc(pcb, nfp)
    checks += [d, u]
    if KCE:
        checks.append(check_conn(pro, unconn))
        ov, out, values["hpwl_total_mm"] = check_score(pro, nfp, set(g.get("back", ())) if g else (),
                                                       set(g["outside"]) if g is not None else None)
        md = check_models(pro, nfp)
        if g is not None and g.get("nomodel") and md["status"] != SKIP:  # kce 는 모델 파일이 없는 것만 봄. 모델 항목 자체가 없는 실장 부품을 더함
            md = judge("3D 모델", nfp, md["checked"] + len(g["nomodel"]), md["violations"] + len(g["nomodel"]), MODEL_FIX,
                       md["items"] + ["%s 모델 항목 없음" % r for r in g["nomodel"]])
        checks += [ov, out, md]
    else:
        checks += [res(n, SKIP, reason="kce 를 찾지 못함(PATH)") for n in ("연결(kce)", "겹침", "외곽 밖", "3D 모델")]
    checks.append(check_layout(pcb, nfp))
    checks += check_geom(g, why)
    checks.append(check_pinpad(pro, g, why))
    text = pcb.read_text(encoding="utf-8", errors="replace")
    checks += check_current(pcb, text)
    zones = []
    if layers > 2:
        zones.append("내층 전원 면·스택업 검사 없음 (구리 %d층, GND 내층과 차동쌍 기준면은 검사함)" % layers)
    if g is None and diff_pairs(names):
        zones.append("차동쌍 길이·임피던스 검사 없음 (%s)" % ", ".join(diff_pairs(names)[:3]))
    values["copper_layers"] = layers
    spec = pro.parent / "design-spec.md"
    values["packs"] = applied_packs(layers, names, text)
    if spec.is_file() and MAINS_OK.search(spec.read_text(encoding="utf-8", errors="replace")):
        zones.append("고전압 구간 검사 없음 (상용 교류 허용, 연면 거리·퓨즈는 사람이 확인)")
    dru = pro.with_suffix(".kicad_dru")
    miss = jlc_rules_missing(dru.read_text(encoding="utf-8", errors="replace") if dru.is_file() else "")
    if miss:
        zones.append("JLC 부품 구멍 규칙 없음 (%s, new-board.md 1단계 custom-add)" % ", ".join(miss))
    values["rule_changes"] = rule_changes(pro)
    return checks, zones, values


# 17. 화면 출력 (SCREEN_MAX 줄 이내)
def render(name, checks, zones, word, packs=(), changes=()):
    L = ["출고 판정: %s  (%s)" % (word, name), REPORT_LANG]  # head 로 앞만 읽어도 보이게 둘째 줄에도 둠
    for c in checks:
        n = "" if c["violations"] is None else "위반 %d/검사 %d" % (c["violations"], c["checked"])
        L.append("  %-12s %-11s %s" % (c["name"], c["status"], n + (" · " + c["reason"] if c["reason"] and c["status"] in (PASS, FAIL) else "")))
        for it in c["items"][:2] if c["status"] == FAIL else []:
            L.append("      " + it[:90])
    groups = {}
    for c in checks:
        if c["status"] in (SKIP, NOCOV):
            groups.setdefault((c["status"], c["reason"]), []).append(c["name"])
    if groups:
        L.append("통과로 치지 않음:")
        L += ["  %s %s%s" % (s, "·".join(ns), (": " + r) if r else ": 검사한 대상 0") for (s, r), ns in groups.items()]
    L += ["검사 없음: " + z for z in zones]
    if changes:
        L.append(("보드별 기준 변경(보고에 이유를 적을 것): " + ", ".join(changes))[:160])
    if packs:
        L.append("적용 규칙 팩: " + ", ".join(packs))
    L.append("전기·제조 검토는 review.py")
    L.append("세부: gate.json")
    return L[:SCREEN_MAX - 1] + [REPORT_LANG]  # 보고가 영어로 나오는 경우가 있어 마지막 줄은 잘리지 않게 둠


def selftest():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "a.kicad_pro"
        for pats, st in (([], PASS), (["/USB_*", "+5V"], PASS), (["/USB_*", "E:/Git/+5V"], FAIL)):
            f.write_text(json.dumps({"net_settings": {"netclass_patterns": [{"pattern": p, "netclass": "P"} for p in pats]}}), encoding="utf-8")
            assert check_netclass(f)["status"] == st
        f.write_text('{"net_settings": {"netclass_patterns": null}}', encoding="utf-8")
        assert check_netclass(f)["status"] == PASS
    mk = lambda *st: [res("x", s) for s in st]
    assert verdict(mk(PASS, PASS)) == ("통과", 0)
    assert verdict(mk(PASS, PASS), ["z"]) == ("통과(검사 없음 구간 있음)", 0)
    assert verdict(mk(PASS, FAIL, SKIP)) == ("실패", 1)
    assert verdict(mk(PASS, SKIP))[1] == 1 and verdict(mk(PASS, NOCOV))[1] == 1
    assert verdict(mk(SKIP, SKIP)) == ("실행 못 함", 2)
    assert judge("a", 5, 5, 0)["status"] == PASS and judge("a", 5, 5, 2)["status"] == FAIL
    assert judge("a", 5, 0, 0)["status"] == NOCOV and judge("a", 5, 3, 0)["excluded"] == 2
    assert diff_pairs(["/USB_DP", "USB_DN", "D+", "D-", "VBUS", "GND", "EN", "VIN", "CLK_P", "CLK_n", "+3V3", "RX+", "TX-"]) == ["CLK_", "D", "USB_D"]
    assert diff_pairs(["/ETH_TXP", "/ETH_TXN"]) == ["ETH_TX"]
    with tempfile.TemporaryDirectory() as d:
        Path(d, "a.kicad_sch").write_text('(sheet (property "Sheetfile" "b.kicad_sch"))(sheet (property "Sheetfile" "b.kicad_sch"))', encoding="utf-8")
        Path(d, "b.kicad_sch").write_text('(symbol (lib_id "Device:R"))(property "Sheetfile" "a.kicad_sch")', encoding="utf-8")
        assert count_symbols(Path(d, "a.kicad_sch")) == 1
    assert diff_pairs(["/BMS/SHUNT_P", "/BMS/SHUNT_N", "/Fan/TEMP_P", "/Fan/TEMP_N", "/port/D+", "/port/D-"]) == ["port/D"]
    try:
        sh([sys.executable, "-c", "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(30)'])"], limit=2)
        assert False, "제한 시간이 걸리지 않음"
    except subprocess.TimeoutExpired:
        pass
    assert diff_pairs(["SCL", "SDA", "Net-(U1A-K)", "unconnected-(P5-Pad1)", "P", "N"]) == []
    assert diff_pairs(["BAT+", "BAT-", "IN+", "IN-", "VOUTP", "VOUTN", "/LED_EN", "/LED_EP", "VREF+", "VREF-", "LED_RED+", "LED_RED-"]) == []
    assert diff_pairs(["SW_N", "SW_P", "MIPI_D0P", "MIPI_D0N", "/HDMI_CLK+", "/HDMI_CLK-", "CLK_P", "CLK_n"]) == ["CLK_", "HDMI_CLK", "MIPI_D0"]
    assert diff_pairs([n + s for n in ("BAT_", "/ISH1_", "IN3_", "CFLY_", "/ETH0_", "TMDS_CK_", "USBA_SSRX_", "USB2_", "MDI_A_") for s in "PN"]) == ["ETH0_", "MDI_A_", "TMDS_CK_", "USB2_", "USBA_SSRX_"]
    assert diff_pair_nets(["/USB_DN", "/USB_DP", "GND"]) == [("USB_D", "/USB_DP", "/USB_DN")]
    assert diff_pair_nets(["/USB_CONN_DP", "/USB_CONN_DM", "DM", "SW_M"]) == [("USB_CONN_D", "/USB_CONN_DP", "/USB_CONN_DM")]
    assert applied_packs(4, ["D+", "D-"], '(footprint "RF_Module:ESP32-S3-WROOM-1"') == ["4layer", "diffpair-usb", "rf-module"]
    assert applied_packs(2, [], '(footprint "Connector_RJ:RJ45_Hanrun_HR911105A_Horizontal"') == ["ethernet"]
    gp = dict(segments=1, angle_bad=[], pairs=[], gnd_plane=dict(layers=["In1.Cu"], cross=["In1.Cu /MDC 14.4mm"]))
    assert [(c["name"], c["status"]) for c in check_geom({**gp, "keepout": dict(areas=1, inside=["U1 풋프린트 안: 선 /EN @(1.00,2.00)"])}, "")][0] == ("금지 영역", FAIL)
    assert [(c["name"], c["status"]) for c in check_geom({**gp, "ep": dict(checked=2, few=["U2: 바닥 패드 안 비아 1개"])}, "")][0] == ("바닥 패드 열 비아", FAIL)
    names = lambda **k: {c["name"]: (c["status"], c["violations"]) for c in check_geom({**gp, **k}, "")}
    assert names(vias=dict(checked=9, in_pad=["C1.1"], overlap=["GND"]))["비아 자리"] == (FAIL, 2) and names(vias=dict(checked=9, in_pad=[], overlap=[]))["비아 자리"] == (PASS, 0)
    assert names(screws=dict(checked=2, bare=["H1 넷 없음"], npth=["H2"], chassis=[]))["나사 홀 접지"] == (FAIL, 1)
    assert names(screws=dict(checked=2, bare=[], npth=["H2"], chassis=["H1 /PE"]))["나사 홀 접지"] == (PASS, 0)
    half = dict(measured=True, chained=True, ends=["U1", "C1/C2"], limit=0.13, lenP=2, lenN=2, skew=0.0, stubP=0, stubN=0, z_measured=True, z_frac=1, z_short=True)
    pair = lambda skew: names(pairs=[dict(half, pair="TXM_"), dict(half, pair="TX_")], chains=[dict(half, pair="TXM_+TX_", skew=skew)])
    assert pair(0.45)["차동쌍 길이차"] == (FAIL, 1) and pair(0.05)["차동쌍 길이차"] == (PASS, 0) and pair(0.45)["차동쌍 임피던스"] == (PASS, 0)
    lr = layout_result(5, 0, ["알림: 부품 면적 사용률 14%"])
    assert (lr["status"], lr["reason"], lr["items"]) == (PASS, "부품 면적 사용률 14%", [])
    dv = lambda net, kind="via_dangling": dict(type=kind, items=[dict(description="비아 [%s] on F.Cu - B.Cu" % net, pos=dict(x=1, y=2))])
    assert loose_vias([dv("+5V"), dv("/SDA"), dv("GND"), dv("+3V3", "track_dangling")]) == ["+5V@1.00,2.00"]
    assert [c["status"] for c in check_geom(gp, "")] == [PASS, FAIL] and len(check_geom({**gp, "gnd_plane": dict(layers=[], cross=[])}, "")) == 1
    assert applied_packs(2, ["SCL"], "") == [] and MAINS_OK.search("- 상용 교류: 허용 [사용자]") and not MAINS_OK.search("상용 교류 없음")
    c = [("U3", ["1", "2", "7", "10"], False), ("R1", ["1", "2"], False), ("H1", [], False), ("U9", ["1"], False), ("J1", ["1"], True), ("U4", ["1", "2"], False)]
    p = {"U3": ["1", "2", "3", "7"], "R1": ["1", "2", "3"], "H1": [""], "J1": [], "U4": ["2", "1", "EP"]}
    assert pinpad_mismatch(c, p) == (3, 1, ["U3 핀 10 → 패드 없음"])           # U9 는 보드에 없음, H1 핀 없음, J1 보드 제외, R1 의 여분 패드 3 은 허용
    assert pinpad_mismatch([("U1", ["9", "10", "2"], False)], {"U1": ["1"]})[2] == ["U1 핀 2, 9, 10 → 패드 없음"]
    assert pinpad_mismatch([], {}) == (0, 0, [])
    fp = '\n\t(footprint "%s"\n\t\t(property "Reference" "%s"'
    t = fp % ("Package_TO_SOT_SMD:TDSON-8-1", "Q2") + fp % ("Package_TO_SOT_SMD:SOT-23", "Q9") + fp % ("Package_TO_SOT_THT:TO-220-3_Vertical", "U1")
    assert power_fets(t) == ["Q2"] and applied_packs(2, [], t) == ["power-stage"]
    part = lambda ref, *ns: '\n\t(footprint "L:X"\n\t\t(property "Reference" "%s")' % ref + "".join('\n\t\t(pad "1" smd rect (net "%s"))' % x for x in ns) + ")"
    psu = part("U1", "+12V", "/SW5", "GND") + part("L1", "/SW5", "+5V") + part("L2", "+3V3", "+3V3_A") + part("L3", "/RF_IN", "/RF_OUT") + part("FB1", "/SW5", "+1V8")
    buck = part("U1", "/SW") + part("C1", "/BUCK_OUT", "GND") + part("C2", "/SW", "/BST") + part("L1", "/SW", "/BUCK_OUT").replace('"L1")', '"L1")(property "Value" "15uH")')
    buck += part("C9", "+5V", "GND") + '\n\t)\n\t(segment (net "/SW"))'
    assert supplies(buck) == ["/BUCK_OUT"] and supplies(buck.replace("15uH", "47nH")) == []
    assert supplies(psu) == ["+5V"], supplies(psu)  # 전원 필터 인덕터, RF 정합, 비드는 스위칭 전원이 아님
    assert fets_left(["Q1", "Q2", "Q3"], ["/PH_A:Q1,Q2.5:J3:35"]) == ["Q3"]
    with tempfile.TemporaryDirectory() as d:
        assert check_current(Path(d) / "b.kicad_pcb", t)[0]["status"] == FAIL and check_current(Path(d) / "b.kicad_pcb", "") == []
    assert "적용 규칙 팩: 4layer" in render("x", [], [], "통과", ["4layer"])
    assert render("x", [res("c", FAIL, items=["i"] * 3)] * 20, [], "실패")[-1] == REPORT_LANG
    assert render("x", [], [], "통과")[1] == REPORT_LANG
    global kce
    k0, kce = kce, lambda *a: {"outline": {"closed": True}, "hpwl": {"total": 1.0}, "outside_outline": {"count": 0, "footprints": []},
                              "courtyard_overlaps": {"count": 2, "pairs": [{"a": "U1", "b": "C3", "area": 1.0}, {"a": "C3", "b": "C4", "area": 0.5}]}}
    ov = check_score(None, 5, {"C3", "C4"})[0]  # U1 앞면, C3 과 C4 뒷면: 앞뒷면 쌍은 빠지고 같은 면 쌍만 남음
    kce = k0
    assert ov["violations"] == 1 and ov["items"] == ["C3-C4 면적 0.5"] and "앞뒷면 쌍 1개 제외" in ov["reason"], ov
    assert any(l.startswith("보드별 기준 변경") and "decap_max_mm 2.0→3.0" in l for l in render("x", [], [], "통과", (), ["decap_max_mm 2.0→3.0"]))
    with tempfile.TemporaryDirectory() as d:
        pro = Path(d) / "b.kicad_pro"
        (Path(d) / "design-rules.json").write_text('{"decap_max_mm": 99}', encoding="utf-8")
        pro.with_suffix(".kicad_dru").write_text('(version 1)\n(rule "JLC a"\n\t(constraint hole_to_hole (min 0.45mm)))\n'
                                                 '(rule "GND spoke"\n\t(constraint min_resolved_spokes 1))\n', encoding="utf-8")
        ch = rule_changes(pro)
        assert len(ch) == 2 and ch[0].startswith("decap_max_mm ") and ch[0].endswith("→99") and ch[1] == '.kicad_dru "GND spoke"', ch
    dru = '(rule "a"\n\t(constraint hole_to_hole (min 0.45mm))\n\t(condition "A.Type == \'Pad\'"))\n(rule "b"\n\t(constraint hole_clearance (min 0.28mm)))'
    assert jlc_rules_missing(dru) == [] and len(jlc_rules_missing("")) == 2
    assert len(jlc_rules_missing('(rule "Screw head"\n\t(constraint hole_clearance (min 1.5mm)))')) == 2  # 나사 머리 규칙은 PTH 규칙을 대신하지 못함
    assert jlc_rules_missing("(constraint hole_to_hole (min 0.25mm))") == ["구멍 간 0.45mm", "PTH-구리 0.28mm"]
    assert jlc_rules_missing('(rule "a"\n\t(constraint hole_to_hole\n\t\t(min 0.45mm)\n\t)\n)\n(rule "b"\n\t(constraint hole_clearance\n\t\t(min 0.28mm)\n\t)\n)') == []  # kce 가 다시 쓴 여러 줄 형식
    print("gate selftest 통과")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit(0)
    if len(sys.argv) != 2:
        print("사용: python gate.py <프로젝트 폴더 또는 .kicad_pro>", file=sys.stderr)
        sys.exit(2)
    p = Path(sys.argv[1]).resolve()
    found = [p] if p.suffix == ".kicad_pro" else sorted(p.glob("*.kicad_pro"))
    if len(found) > 1:
        print("폴더에 .kicad_pro 가 여러 개: %s (.kicad_pro 경로로 지정)" % ", ".join(f.name for f in found), file=sys.stderr)
        sys.exit(2)
    pro = found[0] if found else None
    if not pro or not pro.is_file() or not pro.with_suffix(".kicad_pcb").is_file():
        print(".kicad_pro 또는 .kicad_pcb 없음: %s" % p, file=sys.stderr)
        sys.exit(2)
    checks, zones, values = run_all(pro)
    word, code = verdict(checks, zones)
    (pro.parent / "gate.json").write_text(json.dumps(
        dict(project=pro.stem, verdict=word, exit_code=code, checks=checks, no_check_zones=zones, values=values),
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(render(pro.stem, checks, zones, word, values.get("packs", ()), values.get("rule_changes", ()))))
    sys.exit(code)
