# 회로도 정리 그리기: intent.json(전체 넷리스트) + style.json(배치·전원 심볼·실선) → 빈 회로도에서 다시 그리고 검증
# 사용: python schstyle.py <프로젝트 폴더> <intent.json> <style.json>
#       python schstyle.py --selftest
#   style.json = {"paper":"A4",
#                 "place":{"U1":[152.4,88.9,0], ...},            # REF: [x, y, 각도], 2.54 배수
#                 "power":{"GND":"power:GND","+3V3":"power:+3V3"}, # 이 넷의 모든 핀에 짧은 선 + 전원 심볼
#                 "power_wires":[["U2:4","U2:1","vh"]],          # 같은 전원 넷 핀끼리 실선, 뒤 핀은 심볼 생략
#                 "stubs":{"J2:2":7.62},                           # 핀별 선 길이(심볼끼리 겹칠 때) [mm]
#                 "pwr_flags":["J1:A4"],                           # 이 핀의 전원 심볼 옆에 PWR_FLAG
#                 "wires":{"SW":{"pairs":[["U2:3","L1:1"]],"label":true}},  # 실선으로만 잇는 넷(쌍이 넷의 모든 핀을 이어야 함)
#                   label: true(첫 핀) | "REF:PIN" | [x, y, 각도] | false
#                 "fields":{"L1":{"Reference":[81.28,119.38],"Value":[81.28,121.92]}},  # 필드 위치 지정
#                 "texts":[["USB-C INPUT",25.4,30.48,2.0]],        # 블록 제목 [글자, x, y, 크기]
#                 "title":{"title":"...","date":"2026-12-05","rev":"1"}}
#   나머지 넷은 sch apply 가 넷 라벨로 잇는다. 끝에 sch verify(전체 intent)·ERC 를 돌려 하나라도 실패하면 종료 코드 1
#   wire·power 는 kce 넷 합침 검사 없이 그리고(약 3배 빠름), verify 가 어긋나면 검사를 켜고 한 번 더 그려 합친 단계를 kce 오류로 알림
#   덮어쓰기 전 기존 회로도를 <이름>.kicad_sch.bak 으로 남긴다
import sys, os, json, glob, shutil, subprocess, tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
STUB = 2.54  # [mm] 핀 끝 ~ 전원 심볼 사이 선 길이
FLAG_GAP = 7.62  # [mm] 전원 심볼 ~ PWR_FLAG 가로 간격 (5.08 은 두 이름 글자가 겹침)


# 1. 순수 계산 (자체 검사 대상)
def power_angle(lib_id, outward):
    """전원 심볼 회전: GND 는 아래, 전원 레일은 위를 향하게. 핀이 반대쪽을 보면 180"""
    gnd = "GND" in lib_id.upper()
    if outward == [0, -1]:
        return 180 if gnd else 0
    if outward == [0, 1]:
        return 0 if gnd else 180
    return 0


def label_angle(outward):
    return {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}[tuple(outward)]


def wired_ok(net_pins, pairs):
    """쌍이 넷의 모든 핀을 하나로 잇는지(다른 넷 핀이 섞이지 않았는지) 확인하는 함수"""
    parent = {p: p for p in net_pins}

    def find(p):
        while parent[p] != p:
            p = parent[p]
        return p
    for a, b, *_ in pairs:  # 세 번째 값은 배선 방향(hv/vh)
        if a not in parent or b not in parent:
            return False
        parent[find(a)] = find(b)
    return len({find(p) for p in net_pins}) == 1


def fast(step):
    """wire·power 단계에 --allow-merge 를 붙이는 함수. kce 의 단계별 넷 합침 검사(단계당 넷리스트 2회 내보내기, 약 1초)를 끄고 끝의 sch verify 로 대신함.
    connect 는 이 값으로 배선 경로를 바꾸므로(켜면 다른 넷 핀을 지나감) 그대로 둠"""
    return step + ["--allow-merge"] if step[:2] in (["sch", "wire"], ["sch", "power"]) else step


def nc_only(ver):
    """verify 불일치가 no_connect 에 빠진 핀뿐이면 그 핀 목록, 아니면 None 을 돌려주는 함수.
    빠진 핀은 KiCad 가 'unconnected-(...)' 이름의 한 핀 넷으로 내보내 extra_nets 에만 나타남"""
    extra = ver.get("extra_nets") or []
    if not extra or any(ver.get(k) for k in ("missing_nets", "missing_components")):
        return None
    if all(e["name"].startswith("unconnected-") and len(e["pins"]) == 1 for e in extra):
        return [e["pins"][0] for e in extra]
    return None


def selftest():
    assert power_angle("power:GND", [0, 1]) == 0 and power_angle("power:GND", [0, -1]) == 180
    assert power_angle("power:+3V3", [0, -1]) == 0 and power_angle("power:+3V3", [0, 1]) == 180
    assert power_angle("power:+5V", [1, 0]) == 0
    assert label_angle([-1, 0]) == 180 and label_angle([0, 1]) == 270
    assert wired_ok(["A:1", "B:1", "C:1"], [["A:1", "B:1"], ["B:1", "C:1"]])
    assert not wired_ok(["A:1", "B:1", "C:1"], [["A:1", "B:1"]])
    assert not wired_ok(["A:1", "B:1"], [["A:1", "X:1"]])
    assert wired_ok(["A:1", "B:1"], [["A:1", "B:1", "vh"]])
    assert fast(["sch", "wire", "0,0;1,1"])[-1] == "--allow-merge" and fast(["sch", "power", "GND"])[-1] == "--allow-merge"
    assert fast(["sch", "connect", "A:1", "B:1"]) == ["sch", "connect", "A:1", "B:1"] and fast(["sch", "label", "X"]) == ["sch", "label", "X"]
    nc = {"name": "unconnected-(U1-IO1-Pad39)", "pins": ["U1:39"]}
    assert nc_only({"extra_nets": [nc]}) == ["U1:39"]
    assert nc_only({"extra_nets": [nc, {"name": "/SDA", "pins": ["U1:4", "R1:1"]}]}) is None
    assert nc_only({"extra_nets": [nc], "missing_nets": [{"name": "X", "pins": ["A:1", "B:1"]}]}) is None
    assert nc_only({"match": False}) is None
    print("selftest ok")


# 2. kce 호출
def kce(proj, *args):
    r = subprocess.run(["kce", "--json", "-p", proj, *args], capture_output=True, text=True, encoding="utf-8")
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        sys.exit("kce %s 실패:\n%s%s" % (" ".join(args), r.stdout[-800:], r.stderr[-800:]))


def blank_schematic(dst, name):
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["kce", "--json", "project", "new", "blank"], cwd=t, capture_output=True, check=True)
        s = open(os.path.join(t, "blank", "blank.kicad_sch"), encoding="utf-8").read()
    open(dst, "w", encoding="utf-8").write(s.replace("blank", name))


def main(proj, intent_path, style_path):
    intent = json.load(open(intent_path, encoding="utf-8"))
    style = json.load(open(style_path, encoding="utf-8"))
    pro = glob.glob(os.path.join(proj, "*.kicad_pro"))[0]
    name = os.path.splitext(os.path.basename(pro))[0]
    sch = os.path.join(proj, name + ".kicad_sch")
    nets = {n["name"]: n["pins"] for n in intent["nets"]}
    power, wires = style.get("power", {}), style.get("wires", {})
    pnet = {p: n for n in power for p in nets[n]}
    pwires = style.get("power_wires", [])
    for pr in pwires:
        if pnet.get(pr[0]) is None or pnet.get(pr[0]) != pnet.get(pr[1]):
            sys.exit("power_wires %s: 같은 전원 넷 핀이 아님" % pr[:2])
    skip = {pr[1] for pr in pwires}
    for n, w in wires.items():
        if not wired_ok(nets[n], w["pairs"]):
            sys.exit("wires.%s: 쌍이 넷의 모든 핀을 잇지 않음 %s" % (n, nets[n]))

    shutil.copy(sch, sch + ".bak")
    n = draw(proj, intent, style, sch, name, nets, power, wires, pwires, skip, guard=False)
    ver = kce(proj, "sch", "verify", "--expect", intent_path)
    nc = None if ver.get("match") else nc_only(ver)
    if nc:  # 다시 그려도 같은 결과라 느린 재작도(넷 합침 검사)를 건너뜀
        print("intent.json 의 no_connect 에 빠진 핀 %d개 (쓰지 않는 핀이면 no_connect 에 넣고 다시 실행): %s" % (len(nc), json.dumps(nc)))
    elif not ver.get("match"):  # 어느 단계가 넷을 합쳤는지 kce 가 단계 번호로 알려 주도록 검사를 켜고 다시 그림
        print("verify 불일치 → 단계별 넷 합침 검사를 켜고 다시 그림")
        n = draw(proj, intent, style, sch, name, nets, power, wires, pwires, skip, guard=True)
        ver = kce(proj, "sch", "verify", "--expect", intent_path)

    # 4) 검증
    erc = kce(proj, "check", "erc")
    ok = bool(ver.get("match")) and erc.get("errors", 1) == 0
    print("단계 %d · verify match=%s · ERC 오류 %s 경고 %s" % (n, ver.get("match"), erc.get("errors"), erc.get("warnings")))
    if not ver.get("match") and not nc:
        print({k: ver.get(k) for k in ("missing_nets", "extra_nets", "unconnected_pins", "missing_components") if ver.get(k)})
    for v in (erc.get("violations") or [])[:0 if nc else 15]:  # 빠진 no_connect 는 핀마다 ERC 오류라 위 목록으로 대신함
        print("  ERC", v.get("severity"), v.get("type"), [i.get("pos") for i in v.get("items", [])])
    sys.exit(0 if ok else 1)


def draw(proj, intent, style, sch, name, nets, power, wires, pwires, skip, guard):
    """빈 회로도에서 다시 그리고 단계 수를 돌려주는 함수. guard=False 면 wire·power 의 넷 합침 검사를 끔"""
    # 1) 빈 회로도 → 배치 좌표 반영한 축소 intent 로 apply (전원·실선 넷 제외)
    blank_schematic(sch, name)
    red = dict(intent)
    red["components"] = []
    for c in intent["components"]:
        c = dict(c)
        if c["ref"] in style.get("place", {}):
            x, y, a = style["place"][c["ref"]]
            c["at"], c["angle"] = [x, y], a
        red["components"].append(c)
    red["nets"] = [n for n in intent["nets"] if n["name"] not in power and n["name"] not in wires]
    red.pop("power_flags", None)
    tmp = os.path.join(proj, ".schstyle-intent.json")
    json.dump(red, open(tmp, "w", encoding="utf-8"), indent=1)
    if style.get("paper"):
        kce(proj, "sch", "paper", style["paper"])
    kce(proj, "sch", "apply", tmp)
    os.remove(tmp)

    # 2) 핀 좌표 조회 (전원·실선 넷에 쓰이는 부품만)
    refs = {p.split(":")[0] for n in list(power) + list(wires) for p in nets[n]} | {p.split(":")[0] for p in style.get("pwr_flags", [])}
    pins = {}
    for ref in refs:
        for p in kce(proj, "sch", "pins", ref):
            pins["%s:%s" % (ref, p["number"])] = p
    xy = lambda x, y: "%g,%g" % (round(x, 3), round(y, 3))

    # 3) 전원 심볼(핀마다 짧은 선), PWR_FLAG, 실선, 실선 넷 이름표, 블록 제목, 표제란
    steps, done = [], set()
    flags = set(style.get("pwr_flags", []))
    for net, lib in power.items():
        for pin in nets[net]:
            if pin in skip:
                continue
            p = pins[pin]
            o = p["outward"]
            st = style.get("stubs", {}).get(pin, STUB)
            ex, ey = p["x"] + o[0] * st, p["y"] + o[1] * st
            if (round(ex, 3), round(ey, 3)) in done:  # 같은 자리 핀(USB-C VBUS·GND 묶음)은 한 번만
                continue
            done.add((round(ex, 3), round(ey, 3)))
            steps.append(["sch", "wire", xy(p["x"], p["y"]) + ";" + xy(ex, ey)])
            steps.append(["sch", "power", net, "--at", xy(ex, ey), "--lib-id", lib, "--angle", str(power_angle(lib, o))])
            if pin in flags:
                fx = ex + FLAG_GAP
                steps.append(["sch", "wire", xy(ex, ey) + ";" + xy(fx, ey)])
                fa = "180" if "GND" in lib.upper() else "0"  # GND 쪽 깃발은 아래로 (위로 세우면 부품 값 글자와 겹침)
                steps.append(["sch", "power", "PWR_FLAG", "--at", xy(fx, ey), "--lib-id", "power:PWR_FLAG", "--angle", fa])
    for pr in pwires:
        steps.append(["sch", "connect", pr[0], pr[1], "--mode", pr[2] if len(pr) > 2 else "hv"])
    for net, w in wires.items():
        for pr in w["pairs"]:
            steps.append(["sch", "connect", pr[0], pr[1], "--mode", pr[2] if len(pr) > 2 else "hv"])
        lab = w.get("label", True)  # 넷 이름을 PCB 와 같게 유지(없으면 KiCad 자동 이름으로 바뀜)
        if lab is True or isinstance(lab, str):
            pin = w["pairs"][0][0] if lab is True else lab
            steps.append(["sch", "label", net, "--at", pin, "--angle", str(label_angle(pins[pin]["outward"]))])
        elif isinstance(lab, list):  # [x, y, 각도]: 선 위 임의 지점
            steps.append(["sch", "label", net, "--at", xy(lab[0], lab[1]), "--angle", str(lab[2])])
    vals = {c["ref"]: c.get("value", "") for c in intent["components"]}
    for ref, fs in style.get("fields", {}).items():  # 라이브러리 기본 필드 위치가 선·심볼과 겹칠 때
        for fname, (fx, fy) in fs.items():
            steps.append(["sch", "set-field", ref, fname, ref if fname == "Reference" else vals[ref], "--at", xy(fx, fy)])
    for t, x, y, size in style.get("texts", []):
        steps.append(["sch", "text", t, "--at", xy(x, y), "--size", str(size)])
    if style.get("title"):
        t = style["title"]
        steps.append(["sch", "title"] + sum([["--" + k, str(v)] for k, v in t.items()], []))
    plan = os.path.join(proj, ".schstyle-plan.json")
    json.dump({"version": 1, "steps": [{"args": s if guard else fast(s)} for s in steps]}, open(plan, "w", encoding="utf-8"))
    res = kce(proj, "run", plan)
    os.remove(plan)
    if res.get("error"):
        sys.exit("kce run 실패: %s" % res["error"])
    return len(steps)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif len(sys.argv) == 4:
        main(*sys.argv[1:])
    else:
        print(open(__file__, encoding="utf-8").read().split("\nimport")[0])
        sys.exit(1)
