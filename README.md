# kicad-text2pcb

[![lang 한국어](https://img.shields.io/badge/lang-%ED%95%9C%EA%B5%AD%EC%96%B4-blue)](README.md) [![lang English](https://img.shields.io/badge/lang-English-red)](README.en.md)

[![License MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE) ![KiCad 10](https://img.shields.io/badge/KiCad-10-314CB0?logo=kicad&logoColor=white) ![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white) ![Claude Code plugin](https://img.shields.io/badge/Claude_Code-plugin-D97757?logo=claude&logoColor=white) ![tested on Windows](https://img.shields.io/badge/tested_on-Windows-0078D6)

KiCad 10으로 PCB를 설계하는 AI 에이전트(Claude Code, Codex)용 플러그인입니다.
"ESP32-C3 온습도 로거 만들어줘" 한 마디로 요구사항 정리 → 부품 선정 → 회로도 → 배치·배선 → 검사 → 제조 파일까지 에이전트가 끝까지 만듭니다.

**언어**: 한국어와 영어를 지원합니다. 에이전트는 사용자가 쓴 언어로 묻고 보고합니다. 스킬 문서는 영어이고, 스크립트 출력은 한국어입니다(에이전트가 읽어 사용자 언어로 요약합니다).

## 만든 이유

소프트웨어는 AI 에이전트와 함께 꽤 잘 만들어 왔지만, 회로와 PCB(EDA)는 공부할 것이 많고 경험 없이는 손대기 어려운 분야였습니다. 이 벽을 낮추고 싶어서 만들었습니다.
EDA를 처음 해 보는 분이나 바이브 코딩으로 무언가를 만들어 온 분이, 만들고 싶은 보드를 말로 설명하면 에이전트가 나머지를 끝까지 해 주는 것이 목표입니다. 에이전트용 KiCad 도구는 이미 여럿 나와 있지만 맡는 범위가 제각각이라, 이어 붙여 쓰는 일은 사람 몫이었습니다. 그 도구들을 직접 써 보고 묶어서, 요청 한 번에 처음부터 끝까지 돌아가는 도구로 만드는 것도 목표입니다. 같은 결과를 더 적은 토큰으로 얻는 것도 함께 다듬고 있습니다.

## 상태

- **실물 미검증**: 이 하네스로 만든 보드를 실제로 제작해 동작을 확인한 적은 아직 없습니다. 주문 전에 회로도와 마지막 보고의 "확인할 것"을 사람이 직접 확인해 주세요.
- **Claude Code**: ESP32 보드로 처음부터 끝까지 시험했습니다(ERC/DRC 0, 제조 파일 생성). 보드 크기에 따라 하나에 약 20~90분, 사용량은 약 $5~9입니다.
- **Codex**: 다른 사용자가 Windows의 독립 설치 Codex CLI로 ESP32-C3 보드를 한 번 만들어 봤습니다(약 21분, DRC 오류 0). 마지막 출고 검사(`gate.py`)는 배치 위반으로 통과하지 못했습니다. 직접 시험할 계획은 당분간 없습니다. 써 보셨다면 결과를 이슈로 알려 주세요. 큰 도움이 됩니다.
- **Windows에서만 시험했습니다**: Linux·Mac에서도 돌아가도록 KiCad 경로 탐색과 프로세스 제어 코드를 OS별로 넣어 두었지만, 아직 실행해 보지 못했고 당분간 직접 시험할 계획도 없습니다. 안 되는 곳을 이슈로 알려 주시면 고치겠습니다.

## 무엇을 하나

```
요청 한 줄
 └ 요구사항 정리 (design-spec.md, 모르는 항목은 AI가 정하고 근거를 적음)
 └ 부품 선정: KiCad 라이브러리 → JLCPCB 재고·Basic 여부 → 데이터시트 → 부품 카드(DB)
 └ 회로도: intent.json → kce sch apply → 블록별로 정리해 그리기 → ERC 0
 └ 배치: 커넥터와 버튼은 가장자리, 디커플링 3mm 안, 장착 구멍 여유 → layout.py check
 └ 배선: 자동 경로 초안(routegen.py) → 남은 연결 손배선 → 45° 와 간격 검사 후 일괄 삽입(route.py) → GND 존
 └ 실크: 참조 문자 자동 배치, 버튼·커넥터 역할 표시
 └ 검사: DRC 0, 미연결 0, 3D 모델, 주문 전 전기·제조 검토(review.py)
 └ 제조 파일(JLCPCB 거버·BOM·CPL), 엑셀 BOM·견적, 핀 맵(pins.md)과 보고 (판정: 주문 가능 / 조건부 / 아직)
```

## 빠른 시작

### 1. 준비물

필수:
1. KiCad 10 (기본 위치가 아니면 환경 변수 `KICAD10_BIN`에 실행 파일 폴더)
2. Python 3.10+, `pip install pypdfium2 pillow openpyxl` (Linux·Mac에서 `python` 명령이 없으면 문서의 `python`을 `python3`으로 읽어 주세요)
3. git
4. kce: `pip install git+https://github.com/Hybirdss/kicad-cli-extended` → `kce skill install --target claude` (Codex면 `--target codex`). kce 스킬은 프로젝트가 아니라 사용자 전체(`~/.claude/skills`)에 설치됩니다. 확인: `kce --json info doctor`
5. 주문 전 검토용 kicad-happy: `git clone https://github.com/aklofas/kicad-happy ~/kicad-happy` (다른 위치면 환경 변수 `KICAD_HAPPY_DIR`)

2·4·5번은 직접 하지 않아도 됩니다. 플러그인을 설치한 뒤 에이전트에게 "설치 점검해줘"라고 하면 KiCad 경로, 필수 도구, 데모 보드 DRC를 확인하고 빠진 것을 모두 설치합니다(`doctor.py --install`). 새 보드를 처음 만들 때도 같은 점검을 먼저 합니다. `claude -p` 같은 비대화형 실행에서는 명령 승인 창이 뜨지 않아 설치가 진행되지 않습니다. 그때는 대화형 세션에서 점검하거나, 플러그인 폴더의 `skills/kicad-pcb/scripts/doctor.py --install`을 직접 실행해 주세요.

선택:
- [Orca](https://github.com/stablyai/orca) 터미널에서 실행하면 DigiKey, Octopart 웹 검색까지 됩니다. 없어도 동작하며, 그때는 KiCad 라이브러리 검색과 공개 JLC 부품 목록([jlcparts](https://github.com/yaqwsx/jlcparts))을 씁니다.
- KiCad 창에 띄워 둔 보드를 에이전트가 바로 고치게 할 때(새 보드 만들기에는 필요 없음): KiCad의 IPC API 서버와 `kicad-python`이 필요합니다. 설치 점검(`doctor.py --install`)이 KiCad가 꺼져 있으면 둘 다 켜고 설치합니다. KiCad가 켜져 있으면 `환경설정 > 플러그인`에서 직접 켜 주세요.

### 2-A. Claude Code에 설치

보드 작업용 폴더(작업 공간)를 만들고 그 안에만 설치합니다.

```bash
mkdir my-boards && cd my-boards && git init
claude plugin marketplace add seongjun-k/kicad-text2pcb --scope project
claude plugin install text2pcb@kicad-text2pcb --scope project
```

설정이 `.claude/settings.json`에 들어가므로 이 폴더를 git으로 공유하면 받는 사람도 같은 플러그인을 씁니다.

### 2-B. Codex에 설치 (시험 1회)

```bash
codex plugin marketplace add seongjun-k/kicad-text2pcb
codex plugin add text2pcb@kicad-text2pcb
```

Codex 플러그인은 사용자 전체(`~/.codex`)에 설치됩니다.
Windows에서는 Codex 앱에 들어 있는 CLI가 셸 명령을 시작하지 못하는 경우가 있습니다(`app runtime provisioning service is unavailable`). 그때는 독립 설치한 Codex CLI를 일반 PowerShell에서 실행해 주세요.

### 3. 보드 만들기

작업 공간에서 에이전트를 열고 다음과 같이 입력합니다.

```
/text2pcb:new-board ESP32-C3 온습도 로거, USB-C 전원
```

Codex는 `new-board 스킬로 ESP32-C3 온습도 로거 만들어줘`처럼 요청합니다.

- 짧은 설명이면 크기·층수·전원·부품 크기를 한 번 묻습니다(모두 "AI 결정"이 기본).
- 아래처럼 아는 만큼 적으면 묻지 않고 바로 진행합니다. 빠진 항목은 AI가 정합니다.

```
/text2pcb:new-board
용도: 방 온습도를 1분마다 재서 Wi-Fi로 전송
주 IC: ESP32-C3 모듈, 센서 SHT40
전원: USB-C 5V, 배터리 없음
주변: 리셋·부트 버튼, 상태 LED, UART 디버그 헤더
보드: 50x40mm 이하, 2층, M3 구멍 2개
배치: USB-C 아래 변, 버튼 왼쪽 변, 센서는 모듈 열에서 멀리
제조: JLCPCB 조립, 0603, Basic 부품 우선
```

- 시작하면 요구사항 요약을 한 번 보여 주고 기다리지 않고 진행합니다. 고칠 것이 있으면 그때 끊고 말해 주세요.
- 결과: 작업 공간 아래 `<보드이름>/`에 KiCad 프로젝트, `design-spec.md`(요구사항과 AI 결정 근거), `fab/`(제조 파일), `review/`(검토 결과)가 생깁니다.

## 구성

| 스킬 | 하는 일 |
|---|---|
| `new-board` | 요청 한 줄에서 완성 보드까지 자율 진행. 회로 기본값·부품 선정·검토 체크리스트(`checklist.md`) 포함 |
| `kicad-pcb` | KiCad 작업 규칙·도구 분담·새 보드 절차·함정. 아래 스크립트 |
| `kicad-restart` | KiCad 저장·종료·재실행으로 IPC 연결 복구 |
| `setup` | 설치 점검. KiCad 경로·필수 도구·데모 DRC를 확인하고 빠진 것을 모두 설치 |

| 스크립트 (`kicad-pcb/scripts/`) | 하는 일 |
|---|---|
| `parts.py` | KiCad 라이브러리 검색, JLCPCB 재고·단가(키 없는 조회, 참고값), 데이터시트 받기, 쪽 찾기·글자 추출, 부품 카드 DB, BOM 조회 |
| `schplace.py`, `schstyle.py` | intent.json에서 회로도 배치(신호 사슬, 블록, 시트 나누기)와 그리기(자동 선, 블록 제목) |
| `schread.py`, `pcbnets.py` | 회로도가 읽기 쉬운지 수치 검사, 시트로 나눈 뒤 배선된 PCB의 넷 이름 맞추기 |
| `place.py` | 배치 초안: 외곽·장착 구멍·가장자리 부품·안테나 모듈·디커플링 자리를 규칙으로 정해 적용 |
| `layout.py` | 배치·실크 규칙 검사, 참조 문자 자동 배치 |
| `routegen.py` | 안 이어진 연결마다 45° 경로 초안(plan.json): 패턴 후보, 비아, 격자 탐색(A*), 막는 연결 걷어내고 다시 그리기, 존 넷 팬아웃, 신호 비아 옆 GND 이음 비아. 못 만든 연결은 막는 넷과 함께 목록으로 |
| `route.py` | 배선 계획(JSON)의 45°·간격 검사 후 트랙·비아 일괄 삽입, 넣은 뒤 넷별 미연결 확인 (열린 보드 또는 파일) |
| `zonestitch.py` | 존 채움 뒤 끊긴 존 넷 덩어리(섬)를 다른 층 본 채움과 겹치는 자리의 비아로 잇는 계획(stitch.json), 못 이은 패드 목록 |
| `current.py` | 대전류 경로(넷:출발:도착:전류)의 저항, 전류가 몰리는 자리, 비아당 전류, 온도 상승 어림값. 허용 온도를 넘거나 이어지지 않으면 실패 |
| `review.py` | kicad-happy 분석기로 주문 전 전기·제조 검토, 출고 판정 요약 |
| `gate.py` | 출고 판정 한 명령: ERC·DRC·미연결·몸체 겹침·외곽 밖·3D 모델·배치·배선 각도·차동쌍 길이차·임피던스·핀-패드 번호, GND 내층을 끊는 신호선. 검사하지 못한 구간은 "검사 없음"으로 표시 |
| `impedance.py`, `boardcheck.py` | 차동쌍 선폭·간격 계산, 완성 보드의 배선 각도·차동쌍 길이차·임피던스 측정 |
| `stackup.py` | 4층 보드 파일에 스택업(두께·유전율) 써넣기 |
| `order.py`, `bom_xlsx.py`, `pins.py` | JLCPCB 주문 폴더(거버 zip·BOM·CPL), 엑셀 BOM·견적, 펌웨어용 핀 맵 |
| `doctor.py`, `kpaths.py` | 설치 점검, KiCad 경로 탐색 |
| `drc.py`, `pads.py`, `area.py`, `render.py`, `kp.py` | DRC 요약, 패드 좌표, 상자 안 구리 목록, 2D/3D 렌더, 열린 보드 편집 묶음 |

### 부품 DB

작업 공간의 `kicad-parts/`에 부품별 카드(핵심 사양, 핀, 레이아웃 권장, 데이터시트 쪽번호, 실사용 메모)가 쌓입니다. 다음 설계부터는 데이터시트 대신 카드를 읽어 시간과 토큰을 아낍니다. 작업 공간 저장소에 같이 커밋하면 동료와 공유됩니다. 데이터시트 PDF(`kicad-parts/datasheets/`)는 재배포하지 않도록 git에서 빼 주세요.

### 기존 KiCad 프로젝트에서 쓰기

그 프로젝트의 CLAUDE.md(또는 AGENTS.md)에 한 줄 넣습니다.

```
KiCad 작업 전 `kicad-pcb` 스킬을 먼저 로드하고, KiCad 재시작은 `kicad-restart` 스킬.
```

## 업데이트

- Claude Code: `claude plugin marketplace update kicad-text2pcb` 후 세션 재시작
- Codex: `codex plugin marketplace upgrade kicad-text2pcb`

## 기여

이슈와 PR 모두 반갑습니다. 버그 제보나 사용 후기만으로도 큰 도움이 됩니다. 자세한 안내는 [CONTRIBUTING.md](CONTRIBUTING.md)에 있습니다.

## 라이선스

MIT입니다([LICENSE](LICENSE)).

### 만든 보드

이 플러그인으로 만든 회로도·PCB·제조 파일은 만든 분의 것입니다. 작성자는 그 결과물에 어떤 권리도 주장하지 않으며, 개인·상업 용도로 자유롭게 쓰고 팔고 공개하셔도 됩니다. 출처 표기도 필요 없습니다.

- 보드에 들어간 심볼·풋프린트·3D 모델은 각 라이브러리의 라이선스를 따릅니다. KiCad 기본 라이브러리는 그것을 쓴 설계와 생성 파일에는 라이브러리 라이선스와 출처 표기를 요구하지 않는다는 예외를 두고 있습니다([KiCad 라이브러리 라이선스](https://www.kicad.org/libraries/license/)). easyeda2kicad로 받은 부품은 그 출처의 조건을 확인해 주세요.
- 결과물은 보증 없이 제공됩니다(MIT 라이선스와 같음). 주문·제작 전에는 사람이 직접 확인해 주세요.

## 감사

아래 도구는 **별도로 설치해 실행**합니다. 이 저장소에 이들의 코드는 들어 있지 않으며, 각 도구는 자기 라이선스를 따릅니다.

| 도구 | 쓰는 곳 | 라이선스 |
|---|---|---|
| [KiCad](https://www.kicad.org/) | 회로도·PCB, `kicad-cli`, pcbnew python | GPL-3.0 |
| [kicad-cli-extended (kce)](https://github.com/Hybirdss/kicad-cli-extended) | 파일 기반 회로도·PCB 생성, ERC/DRC, 제조 파일 | GPL-3.0 |
| [kicad-happy](https://github.com/aklofas/kicad-happy) | `review.py`의 주문 전 분석기 | MIT |
| [kicad-python (kipy)](https://pypi.org/project/kicad-python/) | IPC로 열린 보드 편집(선택) | MIT |
| [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py) | 라이브러리에 없는 부품의 풋프린트·3D(필요할 때) | AGPL-3.0 |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | 데이터시트 쪽 찾기·글자 추출, PDF→PNG | Apache-2.0 / BSD-3-Clause |
| [Pillow](https://python-pillow.org/) | 렌더 이미지 자르기 | MIT-CMU |

제조 수치는 JLCPCB 능력표(jlcpcb.com)에서 확인했습니다.
