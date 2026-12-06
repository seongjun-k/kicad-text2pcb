# 기여 안내

이슈와 PR 모두 환영합니다. 한국어와 영어 모두 괜찮습니다.

## 라이선스

- 이 저장소는 MIT입니다. PR을 보내면 그 기여도 MIT로 공개하는 데 동의한 것으로 봅니다.
- 다른 프로젝트의 코드나 문서 문장을 복사·번역해 넣지 말아 주세요. 아이디어는 참고해도 되지만 코드와 문장은 새로 써 주세요.
- GPL·AGPL 라이브러리를 `import`하는 코드는 받지 않습니다. 필요하면 별도 프로그램으로 실행해 주세요(kce처럼).
- 새 의존성은 MIT·BSD·Apache 같은 허용 라이선스만 받고, README "감사" 절에 추가해 주세요.

## PR 전에 확인

1. `claude plugin validate .` 통과
2. 스크립트를 고쳤으면 `python tests/run.py`를 돌려 주세요. 스크립트의 `--selftest`를 모두 실행하고, KiCad 10과 kce가 있으면 KiCad 데모 보드로 실제 kicad-cli·pcbnew·kce 통합 테스트까지 돕니다(없는 도구의 항목은 건너뜀, 약 45초). 새 스크립트에 `--selftest`를 넣으면 자동으로 포함됩니다. 직접 만든 보드로 돌려 본 결과가 있으면 PR 설명에 적어 주세요.
3. 스킬 문서(SKILL.md)를 고쳤으면 왜 바꿨는지(어떤 실패를 막는지)를 적어 주세요. 규칙은 짧게, 근거가 있는 것만 넣습니다.
4. `plugins/text2pcb/.claude-plugin/plugin.json`과 `plugins/text2pcb/.codex-plugin/plugin.json`의 `version`을 같이 올려 주세요(설치된 사용자가 업데이트를 받는 기준).
5. 스킬 문서에는 특정 에이전트 전용 도구 이름만 쓰지 말아 주세요. Claude Code와 Codex 둘 다 할 수 있는 방법(스크립트, `curl` 등)을 함께 적습니다.

## 버그 보고

- KiCad·kce·Claude Code(또는 Codex) 버전, OS
- 입력한 요청, 나온 결과, 기대한 결과
- 가능하면 보드 파일이나 오류 출력
