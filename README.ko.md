# devenv

[English](README.md) | 한국어

**devenv는 메인 세션이 일을 발주하고 서브에이전트를 끊기지 않게 돌리는 밑바탕을 만든다. 큰 프로젝트는 이 밑바탕 위에 자기 하네스와 멀티에이전트 규칙을 세우고, 그것을 맨바닥에서 새로 깎지 않는다.**

devenv는 한 세션이 AI 서브에이전트에 일을 맡기고, 돌아온 결과를 확인하고, 끝나지 않은 일을 다음 세션에 넘기도록 돕는 Claude Code 플러그인이다.

[모듈](#모듈) · [빠른 시작](#빠른-시작) · [근거](#근거) · [청사진](docs/blueprint.ko.md) · [아티클](docs/article.ko.md)

## 문제와 해법
긴 작업에서 생기는 문제 넷에 장치를 하나씩 둔다.

| 긴 세션의 문제 | devenv의 답 |
|---|---|
| 메인 세션의 컨텍스트가 서브에이전트의 결과와 큰 출력으로 찬다 | 훅이 긴 반환을 되돌리고, 큰 출력을 머리 부분과 파일 경로로 바꾼다 |
| 글로 적은 지침은 놓칠 수 있다 | 훅이 검사하는 규칙을 어긴 호출을 거부한다 |
| 서브에이전트가 「끝났다」고 한 말을 확인할 방법이 없다 | 봉인한 발주문, 종결 검사, 회차가 기록되는 검토 |
| 세션이 바뀌면 결정과 하던 일이 사라진다 | 스크립트가 검사하는 핸드오프 파일과, 그것을 읽어 잇는 재개 |

2026-12-23까지의 7일 동안 저자의 PC에서 반환 게이트가 내린 판정 2,722건 가운데 666건이 되돌림이다. 일부는 길이 때문이고, 절반 넘게는 길이는 괜찮지만 결과를 어떻게 확인했는지 적지 않아서다(다시 낸 답도 한 건으로 센다).

## 모듈
devenv의 모듈은 열 개다.

| 모듈 | 하는 일 | 쓰는 법 | 상태 |
|---|---|---|---|
| 세션 이어 가기 | 도는 일을 끊지 않고 상태를 저장한다. 다음 세션은 확인해 브리핑하고 기다린다(`--c`면 바로 이어 간다) | `/devenv:handoff` · `/devenv:resume-handoff` | 된다 |
| 컨텍스트 아끼기(lean) | 긴 서브에이전트 반환, 큰 파일 읽기, 큰 명령 출력을 줄인다. 기본으로 켜져 있다 | `/devenv:lean` · `/devenv:lean-off` | 된다 |
| 발주 | 등급(변경의 위험에 따라 ①~④)에 맞는 발주문 틀, 형식 검사와 봉인, 종결 검사, 기록되는 병합 | `dispatch plan` · `dispatch order` · `dispatch close` · `dispatch merge` | 일부 |
| 에이전트 게이트 | 모델, effort, 이름, 발주문이 맞지 않는 서브에이전트 호출을 거부한다 | 자동. `/devenv:setup`에서 위임 묶음을 설치한 뒤 | 일부 |
| 검토 회차 | 판정을 장부에 적고 회차 상한을 지킨다(git 저장소에서 에이전트 게이트가 켜졌을 때, `Verdict file:` 줄이 있는 검토 호출). 심각 지적이 되풀이되면 구조 판정을 요구한다 | `review record` · `review status` | 된다 |
| 레인 장부 | 도는 일과 기다리는 일의 표, 막힌 까닭의 증거, 턴 끝의 검사 | `lanes add` · `lanes table` · `lanes done` | 일부 |
| 증거 봉인 | 늘 켜져 있다. 장부, 판정문 사본, 세션 기록에 쓰는 것 가운데 Write, Edit, Bash에서 알아본 것을 거부하고([놓치는 형식이 있다](#훅이-막지-못하는-것)), 다른 길로 바뀐 것도 턴이 끝날 때 상당 부분 찾아 알린다 | 자동 | 된다 |
| 교차 검증 | Claude와 Codex가 따로 판정하고, 서로 답해 한 글로 합의한다. Codex CLI가 필요하고, 검토 대상이 Codex로 전송된다 | `/devenv:cross-verify` | 된다 |
| 규칙 층과 기본 묶음 | 엔진 기본 위에 사용자와 프로젝트가 이름 붙은 지점에서 값을 바꾸고 항목을 더하며(장치를 바꿔 끼우는 지점은 아직 없다), 규칙 파일과 에이전트 정의를 동의 뒤에 설치한다 | `/devenv:setup` | 일부 |
| 점검과 공개 전 검사 | 훅을 재생해 설치를 점검하고, push 전에 개인 흔적을 찾는다 | `/devenv:doctor` · `publish-check` | 된다 |

여기서 쓰는 낱말은 이렇다. 훅은 Claude Code가 도구 호출 앞뒤에서 돌리는 스크립트다. 게이트는 호출이나 반환을 통과시키거나 거부하는 검사다. 레인은 도는 서브에이전트 하나다. 발주는 일을 서브에이전트에 맡기는 것이고, 발주문은 그 일을 적은 파일이다. 봉인은 그때의 파일 상태를 적어 두는 것이다. 장부는 엔진이 줄을 덧붙이는 기록 파일이다. 핸드오프는 한 세션을 다음 세션에 잇는 파일이다.

`/devenv:cycle <작업>`의 기본 작업 순서는 계획, 비판 검토 1회, 고침, 사용자 승인, 실행, 반박 검증 1회(막는 지적만 고침)다. `/`로 시작하지 않는 명령은 `/devenv:setup`이 놓는 진입 스크립트 `devenv_engine.py`로 부른다.

## 요청 하나가 흐르는 길
```mermaid
flowchart TD
    R["요청"] --> O["메인 세션이 등급과 함께 발주문을 쓴다"]
    O --> P["구현 전 목표 검토(등급 ③ · ④)"]
    P --> S["검사와 봉인: dispatch order"]
    S --> G["에이전트 게이트: 모델, effort, 이름, 발주문"]
    G --> L["자기 git 작업 트리의 서브에이전트"]
    L --> T["짧은 반환"]
    T --> V["등급에 따라 검토: ①은 없음, ④는 둘째 판정까지"]
    V -->|"심각 지적: 고치고 다시 봉인"| S
    V --> C["종결 검사: dispatch close"]
    C --> E["등록부에 적음: records"]
    E --> M["병합: dispatch merge"]
```

엔진은 스크립트가 확인할 수 있는 것을 판정한다. 발주문의 형식과 등급 하한, 호출의 모델과 effort, 반환 길이, 회차 수, 종결 명령, 발주문의 목록 밖에서 바뀐 파일이다.
모델은 나머지를 판단한다. 요청에 어떤 파일이 필요한지, 발주문의 목표와 결정, 지적이 맞는지, 병합할지다.

## 자동으로 막는 것
- 메인 세션이 32 KiB나 400줄(기본값)을 넘는 텍스트 파일을 한도 안의 줄 범위 없이 읽으면 → 읽기가 거부된다. 이진 파일과 `~/.claude/handoffs/`는 뺀다(lean 모드).
- 메인 세션의 Bash 도구 명령 출력이 16 KiB나 200줄(기본값)을 넘으면 → 첫 40줄과 파일 경로로 바뀐다(lean 모드).
- 서브에이전트의 반환이 30줄이나 2,500자(기본값. 정의에 핵심 반환 규칙이 있으면 글자 한도가 더 작을 수 있고, 기준 정의에는 모두 있다)를 넘으면 → 줄여 오라고 되돌린다. 서브에이전트가 일을 마칠 때마다 많아야 한 번이다(lean 모드).
- 80자를 넘는 할 일 제목으로 `TaskCreate`나 `TaskUpdate`를 부르면 → 호출이 거부된다. 서브에이전트도 같다(lean 모드).
- 할 일 목록이 12줄일 때 메인 스레드가 `TaskCreate`를 부르면 → 목록에서 줄을 뺄 때까지 호출이 거부된다(lean 모드). 제목도 80자를 넘으면 제목 때문에 먼저 거부된다.
- 모델이나 effort 없이 서브에이전트를 부르면 → 호출이 거부된다(에이전트 게이트).
- 에이전트 게이트가 켜진 git 저장소에서, 앞 판정이 기록되지 않았거나 사용자 승인 없이 회차 상한을 넘는데 `Verdict file:` 줄이 있는 검토를 부르면 → 호출이 거부된다.
- Write, Edit, Bash 호출이 세션 기록이나 장부에 쓰는 것으로 알아보이면 → 거부된다(늘 켜져 있다. [놓치는 형식이 있다](#훅이-막지-못하는-것)).
- Claude Code가 대화를 압축할 지점 가까이에서 턴을 끝내면 → 끝내기가 거부되고 핸드오프하라는 말을 듣는다. 기본 두 번까지다.
- 막는 것이 없는 대기 일을 남기고 턴을 끝내면 → 끝내기가 거부되고 그 일을 보내라는 말을 듣는다. 한 턴에 세 번까지다.

훅이 놓치는 것도 있다. [훅이 막지 못하는 것](#훅이-막지-못하는-것)과 [한계](#한계)를 본다.

## 근거
- 크기: 2026-12-23의 커밋 f8b7b7e에는 엔진 스크립트 34개(약 39,500줄)와 시험 파일 84개(약 76,000줄)가 있다. 시험 함수 4,500개 남짓은 파일에서 센 수다. 84개 파일은 내용이 같은 트리에서 두 번에 나눠 모두 돌렸고 실패 0이다.
- 실사용: 2026-12-23까지의 7일 동안 저자의 PC에서 반환 게이트가 내린 판정 2,722건 가운데 666건이 되돌림이다. 일부는 길이 때문이고, 절반 넘게는 길이는 괜찮지만 결과를 어떻게 확인했는지 적지 않아서다(다시 낸 답도 한 건으로 센다). 개발자 모드의 이벤트 기록에서 센 값이다.
- 설치 점검: `/devenv:doctor`는 등록된 훅마다 임시 상태에서 실제 명령을 돌려 정해진 동작(막기, 바꾸기, 통과, 기록만)을 하는지 본다.
- 자기 적용: 이 저장소의 변경은 devenv로 만든다. 발주문, 검토 회차, 종결 검사를 거친 병합이다.

## 빠른 시작
macOS나 Linux와 Python 3.10 이상이 필요하다. Windows는 지원하지 않는다.

```sh
claude plugin marketplace add ai-dev-methodologies/devenv
claude plugin install devenv@devenv --scope user --config python=/path/to/python3
```

1. 위의 `/path/to/python3`는 인터프리터의 절대 경로로 바꾼다.
2. 새 세션에서 `/devenv:doctor`를 실행한다. 마지막 줄이 `fail=0`이어야 하고, 건너뛴 항목(`SKIP`)은 이유를 읽어 본다. 개인 규칙 파일이 큰 PC에서는 `start-load` 항목이 실패할 수 있다. `start-load`만 실패했다면 설치는 된 것이니 계속해도 된다. 세션을 열 때 읽는 파일이 48 KiB를 넘는다는 뜻이다.
3. `/devenv:setup`을 실행한다. `~/.claude`에 놓을 것을 보여 주고, 동의한 뒤에만 쓴다.
4. git 저장소에서는 먼저 `.gitignore`에 `/.devenv-handoff/`를 넣는다(없으면 `/devenv:handoff`가 아무것도 쓰지 않고 까닭을 보이며 멈춘다). 그다음 `/devenv:handoff`를 써 본다. 다음 세션의 `/devenv:resume-handoff`는 브리핑하고 기다리며, `--c`를 붙이면 바로 이어 간다.

## 지금의 상태
세션 이어 가기는 된다. 발주, 서브에이전트 계속 돌리기, 프로젝트가 올라설 자리는 일부만 된다. 아직 만들지 않은 것은 스무 가지다. 그 가운데 넷은 이렇다.

- 요청만 보고 등급을 고르기.
- 구현이 아닌 단계의 발주문 틀.
- 메인 세션 없이 반환을 처리하기. 반환 글의 저장은 훅이 하지만, 검토 판정의 기록과 기록되지 않은 반환의 정리는 아직 메인 세션이 한다. 두 일은 한 명령(`lanes settle`)으로 한다.
- 값을 묻고 써 주는 프로젝트 설정.

목록은 [청사진 8절](docs/blueprint.ko.md#8-범위-밖과-앞으로-devenv가-하지-않는-것과-확인하지-않은-것)에 있다. 버전은 [plugin.json](.claude-plugin/plugin.json)에, 변경 기록은 [CHANGELOG.md](CHANGELOG.md)에 있다.

## 이 README를 읽는 법
devenv는 Claude Code 플러그인이다. 한 세션이 알던 것을 다음 세션에 넘기고, lean 모드로 메인 세션의 컨텍스트를 작게 유지한다. 이 README는 devenv를 쓰는 사람이 따라갈 순서를 소유한다.

```sh
claude plugin marketplace add ai-dev-methodologies/devenv
claude plugin install devenv@devenv --scope user --config python=/path/to/python3
```

`/path/to/python3`에는 Python 3.10 이상 인터프리터의 절대 경로를 넣는다. 설치한 뒤 새 세션에서 `/devenv:doctor`를 실행한다. 마지막 줄이 `fail=0`이어야 한다. 요구 사항과 다른 명령은 [설치](#설치)에 있다.

이 README는 무엇인지, 어떻게 설치하고 쓰고 점검하는지를 다룬다. 이 문서가 소유하는 사실은 다음 7가지다.

- devenv가 무엇인지와 전체 구조
- 설치·갱신·제거 방법
- 스킬과 훅이 하는 일, 훅이 막지 못하는 것
- 맥락 이월 원칙과 이력 파일의 위치
- 규칙 층(사용자 층과 프로젝트 층)
- 개발자 모드, 실행 기록, doctor 출력 읽는 법
- 옛 단독 handoff 설치본에서 옮기는 방법

핸드오프 파일의 양식과 단계별 절차는 `skills/handoff/SKILL.md`와 `skills/resume-handoff/SKILL.md`가 소유한다. 목표 문장, 네 가지 일, 목표에서 장치로 가는 표의 상태 값, 한 줄 원칙은 청사진이 소유하고, 이 README와 `CLAUDE.md`는 같은 글을 싣는다. `CLAUDE.md`는 상태 값을 아직 만들지 않은 것의 요약으로만 싣는다.

목차: [문제와 해법](#문제와-해법) · [모듈](#모듈) · [요청 하나가 흐르는 길](#요청-하나가-흐르는-길) · [자동으로 막는 것](#자동으로-막는-것) · [근거](#근거) · [빠른 시작](#빠른-시작) · [지금의 상태](#지금의-상태) · [이 README를 읽는 법](#이-readme를-읽는-법) · [devenv란](#devenv란) · [설치](#설치-1) · [스킬](#스킬) · [기본 묶음](#기본-묶음) · [서브에이전트와 지침](#서브에이전트와-지침) · [작업 순서](#작업-순서) · [훅이 강제하는 것](#훅이-강제하는-것) · [lean 모드 끄기](#lean-모드-끄기) · [규칙 층](#규칙-층) · [개발자 모드와 실행 기록](#개발자-모드와-실행-기록) · [doctor 출력 읽는 법](#doctor-출력-읽는-법) · [옛 단독 설치본에서 옮기기](#옛-단독-설치본에서-옮기기) · [한계](#한계) · [라이선스](#라이선스)

변경 기록은 [CHANGELOG.md](CHANGELOG.md)에 있다. devenv가 왜 이렇게 동작하는지는 [docs/article.ko.md](docs/article.ko.md)가 설명한다.

전체 설계는 청사진 [docs/blueprint.ko.md](docs/blueprint.ko.md)에 한데 모았다. 문제·원칙·다이어그램 7개·절차·가드별 한계를 담았다.

## devenv란
devenv는 스킬 8개와 훅 등록 12개를 담은 Claude Code 플러그인이다. 수단은 다음 4가지다. 괄호에는 그 수단이 맡는 일을 적었다.

- 한 세션이 알던 것을 다음 세션에 넘긴다(`handoff`·`resume-handoff`. 「세션 잇기」).
- 훅이 강제하는 lean 모드로 메인 세션의 컨텍스트를 작게 유지한다(「계속 돌리기」).
- 계획·검토·실행·검증의 기본 사이클을 돌리고(「발주」와 「계속 돌리기」), 자기 설치를 점검한다(`doctor`).
- 사용자가 동의하면 공용 규칙 파일·에이전트 정의·연결 명령 1개를 `~/.claude`에 놓고 최신으로 유지한다(`setup`. 「프로젝트가 올라설 자리」).

모든 훅과 스킬이 부르는 스크립트는 설치 때 지정한 Python 인터프리터로 실행한다.

### 목표와 청사진 요약
목표는 이 README의 첫 문단이다. 밑바탕은 네 가지 일을 하고, 표는 일마다 어느 장치가 맡고 어디까지 되어 있는지 보여 준다. 표는 [청사진](docs/blueprint.ko.md#1-요약-플러그인-하나가-어디서나-같은-claude-code-환경을-세우고-규칙을-장치로-지킨다)이 소유한다. 이 절은 그 표와 청사진의 아래 부분을 줄여 싣는다.

| 일 | 장치 | 상태 | 읽을 곳 |
|---|---|---|---|
| 1. 발주 | 발주문의 틀(`dispatch plan`), 발주문 검사와 봉인(`dispatch order`), Agent 게이트, 종결 검사(`dispatch close`), 병합(`dispatch merge`), 등록부(`records`) | 일부만 된다. 쓰기 목록에서 등급 안을 내고, 그 절차의 단계와 역할마다의 레인을 내고 역할 줄을 채운 구현 발주문의 틀을 쓰고, 등급이 요구하는 검토 구조를 검사하고, 닫힌 발주를 병합해 기록한다. 만들지 않은 것: 요청에서 등급을 정하는 것, 호출의 타입이 발주문의 역할 줄과 맞는지 견주는 것, 올린 등급의 근거를 요구하는 검사, 여러 단위가 기대는 결정의 기록 | [청사진 6.9절](docs/blueprint.ko.md#69-발주에서-종결까지), [발주문 검사](#발주문-검사) |
| 2. 계속 돌리기 | 레인 장부와 Stop 훅의 레인 검사, 검토 회차 장부와 구조 검토, 회신 길이 게이트 | 일부만 된다. 레인 검사·회차 장부·구조 검토·구현 레인과 검토 레인의 고리 시작(`pair start`, 상태는 `next`가 말한다)은 되고, 회신 길이 게이트는 lean 모드가 켜진 동안만 동작한다(기본은 켜짐). 만들지 않은 것: 메시지로 레인에 맡긴 일의 기록, 엔진의 반환 처리, 긴 실행을 기다리는 길 | [레인 장부](#레인-장부), [검토 회차](#검토-회차) |
| 3. 세션 잇기 | `/devenv:handoff`, `/devenv:resume-handoff`, 컨텍스트 정지 훅 | 된다. lean 모드와 상관없다 | [핸드오프와 재개](#핸드오프와-재개), [컨텍스트 정지 훅](#컨텍스트-정지-훅) |
| 4. 프로젝트가 올라설 자리 | 규칙 층과 덮어쓰기 지점, `/devenv:setup`이 놓는 기본 묶음, `## project-off`, 진입 스크립트 | 일부만 된다. 규칙 층·기본 묶음·기계 setup과 `points` 표(덮어쓰기 지점마다 지금 쓰이는 값과 그대로 두면 일어나는 일)는 된다. 만들지 않은 것: 값을 묻고 써 주는 프로젝트 setup, 더 많은 자리에 항목을 더하는 것, 장치를 프로젝트 자체 도구로 바꿔 끼우는 것 | [규칙 층](#규칙-층), [기본 묶음](#기본-묶음) |

메인이 고리로 띄운 단위에서는 지적과 수정을 두 레인이 직접 주고받고 메인은 마지막 반환 하나를 받아 회차를 기록한다. 기본 절차로 삼을지는 다섯 단위를 잰 뒤 정한다. 고리 밖의 바깥 판정 한 번은 남는다.

원칙([설계 원칙](docs/blueprint.ko.md#3-설계-원칙-규칙은-엔진이-갖고-값은-층이-갖는다)에 이유와 각 원칙을 지키는 코드가 있다):

- 하네스의 틀과 방향은 통제하고, 그 안에서 모델은 자율로 판단한다.
- 공통 동작은 엔진에 있고, 프로젝트는 엔진이 이름 붙인 자리에서만 값을 바꾸고 항목을 더하고 장치를 바꿔 끼운다.
- 층은 셋이고 뒤 층이 이긴다.
- 가드를 끄거나 약하게 하는 설정은 사용자 층에서만 읽는다. 예외는 하나다. `lean-limits`는 프로젝트 층이 기본값의 4배까지 올릴 수 있다.
- 사용자 층의 가드 설정은 손으로만 고친다.
- 증거는 엔진 명령만 쓴다.
- 판정할 수 없으면 그렇다고 알린다. 조용히 넘어가지 않는다.
- 엔진은 특정 프로젝트의 이름을 갖지 않는다.
- 엔진 기본은 외부 수단 없이 완결되고, 외부 수단은 그 안에 자리만 있다. 사용자나 프로젝트가 켜고, 기본값은 없음이다.

쓰는 순서([절차](docs/blueprint.ko.md#6-절차-명령을-실행-순서대로-적는다)): 설치하고 `/devenv:doctor`로 확인하고, `/devenv:setup`으로 기본 묶음을 고른 뒤, 날마다 일한다(lean 모드는 기본으로 켜져 있고, 게이트를 거쳐 발주하고, 컨텍스트가 차기 전에 넘긴다). 프로젝트에 맞추고 갱신한다. 일 하나가 발주에서 종결까지 가는 단계는 그 문서의 6.9절이다.

devenv가 하지 않는 것([범위 밖과 앞으로](docs/blueprint.ko.md#8-범위-밖과-앞으로-devenv가-하지-않는-것과-확인하지-않은-것)에 나머지와 아직 만들지 않은 것이 있다):

- 설정(권한·환경 변수)을 설치하지 않고, 놓은 파일을 지우지도 않는다.
- 판정문이나 답의 뜻을 읽지 않는다. 판정문은 `H n · M n · L n` 줄로만 센다.
- Windows에서 돌지 않는다.

### 한눈에 보기
#### 설치
```mermaid
flowchart TD
    subgraph REPO["이 저장소 (플러그인·마켓플레이스)"]
        M[".claude-plugin/<br/>plugin.json · marketplace.json"]
        SK["skills/<br/>handoff · resume-handoff · lean · lean-off · cycle · cross-verify · doctor · setup"]
        HK["hooks/hooks.json"]
        SC["scripts/ · bin/devenv-py"]
    end
    CLI["claude plugin marketplace add<br/>claude plugin install devenv@devenv"]
    PY["userConfig python<br/>(인터프리터 절대 경로)"]
    CC["Claude Code<br/>(/devenv:&lt;스킬&gt;, 훅)"]
    M --> CLI
    CLI --> CC
    PY --> CC
    SK --> CC
    HK --> CC
    SC --> CC
```

#### 실행(세션 A에서 세션 B로)
```mermaid
flowchart TD
    UL["~/.claude/devenv.local.md<br/>(사용자 층)"]
    PL["프로젝트 최상위/.claude/devenv.local.md<br/>(프로젝트 층)"]
    subgraph A["세션 A"]
        H["/devenv:handoff"]
    end
    subgraph OUT["~/.claude/handoffs/"]
        HF["핸드오프 파일<br/>YYYY-MM-DD-short-id-session.tmp"]
        HI["history/ 이력 파일"]
        ST[".state/ 상태 목록 파일 · runs.jsonl · events.jsonl"]
    end
    subgraph B["세션 B"]
        RH["/devenv:resume-handoff [--c]"]
    end
    LS["~/.claude/state/<br/>lean-mode.json · devenv-dev.json"]
    NEXT["다음 작업"]
    H --> HF
    H --> HI
    H --> ST
    HF --> RH
    RH -->|"브리핑 → 대기 또는 계속"| NEXT
    UL -.-> H
    PL -.-> H
    UL -.-> RH
    PL -.-> RH
    ST -.-> RH
    LS -.->|"lean 모드가 이어진다"| RH
    HI -.->|"열린 항목이 가리킬 때만"| RH
```

실선은 설치·실행·쓰기·재개의 주 흐름이다. 점선은 필요할 때 읽는 참조다.

### 구성 요소
| 경로 | 하는 일 |
|---|---|
| `.claude-plugin/plugin.json` | 플러그인 매니페스트다. 이름 `devenv`, 버전, 라이선스, 필수 userConfig 항목 `python`을 담는다 |
| `.claude-plugin/marketplace.json` | 저장소 최상위의 플러그인 1개를 담은 마켓플레이스 `devenv`다. 설치 id는 `devenv@devenv`다 |
| `skills/handoff/SKILL.md` | `/devenv:handoff` 스킬이다. 핸드오프 파일의 양식과 쓰는 단계를 정한다 |
| `skills/handoff/steps/*.md` | `/devenv:handoff` 스킬의 단계 파일 여섯 개다(collect, live, write, format, gates, fix). 스킬은 각 파일을 그 단계에서만 읽으므로 호출마다 실리는 글이 짧게 남는다. `gates.md`와 `fix.md`는 스크립트가 `read step:` 줄을 냈으면 그 줄이 가리킨 범위만 읽는다 |
| `skills/resume-handoff/SKILL.md` | `/devenv:resume-handoff` 스킬이다. 핸드오프 파일을 고르고 읽고 브리핑하는 단계를 정한다 |
| `skills/resume-handoff/steps/*.md` | `/devenv:resume-handoff` 스킬의 단계 파일 두 개다(brief-notes, exceptions). 스킬은 스크립트 출력이나 핸드오프 파일에 그 경우가 보일 때만 Step 4의 브리핑 직전에 하나를 읽으므로 경고가 없는 재개는 둘 다 읽지 않는다. `exceptions.md`는 스크립트의 `read step:` 줄이 가리킨 범위만 읽으므로 뜻을 스스로 말하는 경고는 파일을 열지 않는다 |
| `skills/lean/SKILL.md` · `skills/lean-off/SKILL.md` | lean 모드를 켜고, 상태를 읽고, 끈다. 끄기 스킬은 사용자가 입력한다 |
| `skills/cycle/SKILL.md` | 기본 작업 사이클과 덮어쓰기 지점 14개다 |
| `skills/cross-verify/SKILL.md` | `/devenv:cross-verify` 스킬이다. 두 검토자가 판정하고 합의하는 단계와 단계마다 쓰는 파일을 정한다 |
| `scripts/cross_verify_run.py` | 교차 검증 단계의 codex 호출 한 번을 기한 안에서 돌리고, JSON 이벤트와 stderr를 두 파일로 따로 받고, 단계마다 답을 검사해(빈 값 · 단계의 형식 · 맥락) 통과한 답만 단계 출력 파일로 쓰고, 시도의 끝을 결말 여섯 가운데 하나로 가려 해시 사슬 장부에 덧붙인다. 일시 장애 · 검사에 떨어진 답 · 원인을 모르는 실패는 스크립트가 수명 안에서 스스로 두 번까지 다시 부르고 더 긴 기다림은 다음 `call`에 넘기며, 그 밖의 끝은 결과 줄을 내고 장부에 썼으면 마지막 알림 줄을 더한다. `start` · `open` 명령이 run-start · stage-open 줄을 쓰고 `/devenv:cross-verify`가 세 명령을 부른다. `judge <발주문>` 명령은 레인이 `cross-critic`인 단위의 둘째 판정을 준비하고, 보낼 바이트를 모두 훑은 뒤 부른다(설정의 「바깥 검토 도구로 도는 둘째 판정」 참고) |
| `skills/doctor/SKILL.md` | `scripts/doctor.py`를 실행한다. 설치 점검, 개발자 모드, 프로젝트 규칙 파일 생성을 맡는다 |
| `skills/setup/SKILL.md` | `/devenv:setup` 스킬이다. 기본 묶음을 사용자와 함께 검토하고, 동의를 받은 뒤 반영한다 |
| `hooks/hooks.json` | 훅 스크립트 10개의 등록 12개를 `${user_config.python}` 명령으로 둔다. `hook_return.py`가 SubagentStop과 SubagentHandback을, `hook_usage.py`가 UserPromptExpansion과 Skill 도구를 함께 맡는다 |
| `bin/devenv-py` | `--py` 뒤에 준 인터프리터로 플러그인 스크립트를 실행한다. 스킬은 이 래퍼로 스크립트를 부른다 |
| `scripts/handoff_state.py` | 두 핸드오프 스킬의 Step 0에서 한 번 실행한다. git 상태, 규칙 파일 경로, 상태 목록 파일 경로를 낸 뒤, 작업 트리가 둘 이상이면 `worktrees:` 절(트리마다 브랜치, HEAD, 스테이지 · 미스테이지 · 미추적 수, write-tree id 한 줄씩, 읽기 전용, 2.6초 안, 시간 안에 못 읽은 트리는 캐시 값을 `stale` 또는 `not read`로 표시)과 이 세션이 저장한 반환 최근 10개의 이름 · 크기 · 시각을 보이는 `recent returns:` 절(내용은 싣지 않는다)을 낸다. 두 절은 합쳐 60줄 · 6000바이트 안이다(트리 줄은 `… and N more`로 끝난다). 한계: git이나 파일 시스템이 멈추면 블록이 2.6초 예산을 넘을 수 있고, 동시에 도는 두 실행은 한쪽 갱신을 잃을 수 있다(다음 실행에서 회복). `--resume`은 고른 핸드오프, `continue:` 줄, 서브에이전트 상태, 검사 결과도 낸다. `--resume`과 `--carry`는 경고에 필요한 단계 파일의 절마다 `read step:` 한 줄로 끝난다(필요한 절이 없으면 줄이 없다) |
| `scripts/check_handoff.py` | 핸드오프 파일이 양식을 지켰는지 검사한다. `/devenv:handoff` Step 6과 `handoff_state.py`가 부른다. 단계 파일이 필요한 실패나 경고가 있으면 `read step:` 줄로 끝난다 |
| `scripts/step_parts.py` | 경고 · 실패 줄에서 그것을 설명하는 단계 파일의 절로 가는 표다. offset과 limit은 실행할 때 제목에서 세고, 표에 없는 줄은 파일 전체를 가리킨다 |
| `scripts/run_log.py` · `scripts/run_report.py` | 핸드오프 스크립트 실행마다 `runs.jsonl`에 1줄을 쓰고(개발자 모드), 그 기록을 읽기 전용으로 요약한다 |
| `scripts/improve_find.py` | 세션 기록에서 훅이 세션을 멈춘 자리를 센다(「훅이 세션을 멈춘 자리 세기」 참고) |
| `scripts/devenv_state.py` | lean 모드와 개발자 모드 상태 파일을 쓰는 유일한 도구다 |
| `scripts/rules_layer.py` | 규칙 층을 읽고 프로젝트 규칙 파일을 만든다 |
| `scripts/review_exempt.py` | 검토 회차 면제를 기록하고 판정한다(「검토 회차 면제」 참고) |
| `scripts/agent_def.py` | 서브에이전트 타입이 어느 정의 파일로 풀리는지와 그 정의가 고정한 값을 찾는다(「에이전트 정의 조회」 참고) |
| `scripts/lane_ledger.py` | 레인 장부다. 명령, 차단 사유 판정, Stop 훅이 부르는 레인 검사를 맡는다(「레인 장부」 참고) |
| `scripts/hook_read.py` · `scripts/hook_bash.py` · `scripts/hook_return.py` · `scripts/hook_session_start.py` · `scripts/hook_context.py` · `scripts/hook_prompt.py` · `scripts/hook_subagent_start.py` · `scripts/hook_agent.py` · `scripts/hook_usage.py` · `scripts/hook_tasks.py` | 훅이다(「훅이 강제하는 것」·「Agent 게이트」·「컨텍스트 정지 훅」·「전체 응답 키워드」·「서브에이전트와 지침」·「개발자 모드와 실행 기록」 참고) |
| `scripts/events.py` | 개발자 모드가 켜져 있을 때 훅 판정마다 `events.jsonl`에 기록한다 |
| `scripts/lane_text.py` | 서브에이전트가 쓴 글을 맡는다. 목록, 판별, 메인 세션이 받는 핵심(「서브에이전트가 쓴 글」 참고) |
| `scripts/context_budget.py` · `scripts/context_budget_check.py` | 세션 시작 때 로드되는 지시 파일의 크기를 잰다 |
| `scripts/doctor.py` | 정적 점검, 등록된 훅 전부의 재생, 실제 훅 발화 확인을 한다 |
| `scripts/baseline_sync.py` | 기본 묶음 파일과 `CLAUDE.md` 블록을 분류하고 쓴다. 잠금·백업·되돌리기를 갖춘다 |
| `scripts/cross_critic.py` | 교차 비판 선택을 읽고 저장한다. 묶음의 한도 확인 스크립트도 실행한다(「교차 비판」 참고) |
| `scripts/test_runner.py` | 루트의 `tests/test_*.py`를 파일마다 별도 프로세스로 실행한다(`<python> <엔진>/scripts/test_runner.py --root <worktree> [--only <test_x.py> ...] [--jobs N \| --serial] [--timeout 초] [--log 파일]`. 기본은 `nice` 10으로 동시에 2개, 파일마다 1800초. `--only`는 `tests/`에서 이름을 준 파일만 실행하고, 맨 앞에 `only <k> of <n> files` 줄을 출력하며, 빠진 파일 확인을 고른 파일 기준으로 하고, 이름 하나라도 `tests/test_*.py` 파일이 아니면 아무것도 실행하기 전에 종료 코드 2로 멈춘다). 파일마다 로그 한 줄을 쓰고 요약 한 줄 `files <로그 줄>/<발견 파일> rc0 <n> ran <n> failed <n> timeout <n> skipped <n> log <경로> unstable <n>`을 출력한다(`skipped`는 모든 시험이 건너뛰어진 파일 수이고 실패가 아니다). 파일이 끝나면 그 파일의 프로세스 그룹을 멈춘다. 파일을 함께 돌리다가 1 ~ 3개가 떨어지면, 모든 파일이 끝난 뒤 그 파일들을 같은 명령과 제한 시간으로 하나씩 혼자 한 번 더 돌린다. 로그에는 `failed` 줄을 둔 채 `alone-ok` 또는 `alone-failed` 줄을 더하고, 출력은 `<log>.d/<파일>.alone.txt`에 남긴다. 혼자 통과하고, 돈 시험 수가 처음보다 적지 않고 건너뛴 수가 처음보다 많지 않으면 요약 줄 앞에 `unstable <파일>: failed beside other files, passed alone` 줄을 내며(끄는 옵션은 없다) `failed`에 세지 않는다. `timeout` 파일과 셋을 넘게 떨어진 실행은 다시 돌리지 않는다. 한계: 가끔 나는 진짜 결함과 부하 탓을 실행기가 가르지 못하므로 `unstable` 파일은 따로 살핀다. 시간 초과, 혼자서도 통과하지 못한 실패, 로그의 파일 이름이 실행 뒤 찾은 이름과 다르면 종료 코드 1이다. 사용법 오류, 시험 파일 없음, 이 실행기의 로그가 아닌 `--log` 경로는 2다. 그런 경로(다른 파일·폴더·파이프)는 그대로 두고, `<log>.d/`는 실행기 자신의 로그 옆에서만 비운다. `tests/` 하위 폴더의 `test_*.py`는 실행하지 않고 표준 오류에 나열한다 |
| `baseline/` · `baseline-candidates/` | 기본 묶음(`manifest`·`files/`·`CLAUDE.md` 블록 항목)과 검토용 후보다. 후보는 어느 도구도 읽지 않는다 |
| `tests/` · `docs/field-map.md` | 위 동작을 고정하는 시험과, 옛 핸드오프 양식의 필드가 어디로 갔는지 남긴 기록이다 |

`scripts/test_runner.py --root <worktree> --changed <기준 커밋>`은 그 커밋 뒤에 바뀐 것(커밋, 커밋하지 않은 변경, git이 무시하지 않는 새 파일)에 닿는 시험 파일만 실행한다. 바뀐 시험 파일, 바뀐 파일의 이름이나 바뀐 `.py`의 모듈 이름이 글에 나오는 시험 파일, 바뀐 스크립트를 불러 쓰는 `scripts/*.py`의 이름이 나오는 시험 파일(한 걸음), 그리고 `dispatch plan`이 늘 넣는 대로 `scripts` 폴더 아래 코드가 바뀌면 `test_crossplatform.py` · `test_docs.py` · `test_baseline.py`, `.md` 파일이 바뀌면 `test_docs.py`다. `test_docs.py`는 공개 파일 전부를 훑으므로 다른 어떤 변경에도 고른다. 고른 파일마다 까닭을 찍는다. 기준 커밋을 풀 수 없거나, git이 답하지 않거나, 루트가 작업 트리의 맨 위가 아니거나, 시험 도우미나 러너 자신이 바뀌었거나, `baseline/` 묶음의 파일이 바뀌었거나(시험이 폴더째 읽는다), 어느 시험 파일도 닿지 않는 코드 파일이 바뀌었거나, `test_docs.py` 말고는 고를 파일이 없으면 `whole:` 줄에 까닭을 적고 모든 파일을 실행한다. 바뀐 파일이 없으면 아무것도 실행하지 않고 종료 코드 3으로 끝난다. `--list`는 고른 결과만 출력하고 실행하지 않으며, `--only`와 함께 줄 수 없다. 고른 시험 파일을 import 하는 시험 파일(경로로 불러오거나 `tests/`의 도우미를 거치는 것 포함)도 끝까지 따라가며 고른다.

떨어진 파일이 있는 실행 뒤에는 `scripts/test_runner.py --root <worktree> --again <그 실행의 로그>`가 그 실행에서 통과하지 못한 파일(로그에 줄이 없는 파일도 통과하지 못한 것이다)과 그 커밋 뒤의 변경이 닿는 파일(`--changed`와 같은 고르기, 커밋하지 않은 변경 포함)만 돌리고, 나머지 통과는 이어받는다. 고르기가 `whole`이면 모든 파일을 돌린다. 실행 앞에 `again <로그>: kept <k> of <n> files that passed at <커밋>` 한 줄을 내고, 목록이 한정됐으면 요약 앞에 `only <k> of <n> files`(목록의 크기와 `tests/`의 파일 수) 줄을 낸다. 요약은 이번에 돌린 것을 세고, 이어받은 `alone-ok` 파일은 `unstable` 줄을 그대로 내며, 종료 코드 0은 이번에 돌린 것이 모두 통과하고 돌린 것과 이어받은 것의 합이 `tests/`의 파일 전부이거나 처음 실행이 고른 목록(`--only` 또는 `--changed`. 목록 밖에서 고른 파일은 이름만 알리고 돌리지 않는다)일 때만이다. 돌릴 파일이 없으면 종료 코드 3이다. `--again`을 이어 쓰는 동안 이어받은 파일은 마지막으로 돌아 통과한 커밋부터의 변경으로 고른다. 새 실행은 자기 로그를 쓰고 앞 로그는 읽기만 한다. 실행마다 여기에 필요한 것을 `<log>.d/run.json`에 적으며, 그 기록이 없거나 읽히지 않을 때, 그 실행이 끝나지 않았을 때, 로그가 그 기록을 쓴 로그가 아니거나 형식에 맞지 않는 줄이 있을 때, 그 실행이 커밋하지 않은 변경이 있는 트리에서 돌았거나(루트 안의 로그는 그런 변경이 되므로 git이 무시하는 자리에 둔다) 도는 동안 커밋이 움직였을 때, git이 답하지 않았을 때, 루트나 러너나 Python의 판이 다를 때, 그 커밋이 HEAD의 조상이 아닐 때 `--again`은 까닭과 전부 돌리는 명령(받은 선택지를 옮긴다. `--log`가 같은 파일이면 새 `--log`를 쓴 같은 `--again` 명령)을 대며 종료 코드 2로 거부한다. `--only`, `--changed`, 같은 파일을 가리키는 `--log`와는 함께 줄 수 없다. `--log`를 주지 않은 실행의 로그는 `<시스템 임시 폴더>/devenv-test-<날짜>-<시각>-<pid>.log`이고 요약 줄이 그 경로를 댄다. 가장 새 로그가 다른 실행의 것일 수 있으니 안의 파일 이름을 본다. 한계: 고르기는 이름으로 닿는 것만 본다. git이 무시하는 파일의 변경, 도는 동안 바꿨다가 되돌린 파일, 두 단계 너머로 불리는 스크립트의 변경은 이어받은 통과를 깨지 못하므로, 큰 변경 뒤에는 전체를 한 번 돌린다.

### 실행하면 생기는 파일
| 경로 | 쓰는 쪽 | 내용 |
|---|---|---|
| `<주 작업 트리>/.devenv-handoff/sessions/YYYY-MM-DD-<short-id>-session.tmp`(git 밖에서는 `~/.claude/handoffs/YYYY-MM-DD-<short-id>-session.tmp`) | `/devenv:handoff` | 핸드오프 본문 1개 |
| `<주 작업 트리>/.devenv-handoff/history.md`(git 밖에서는 `~/.claude/handoffs/history/<프로젝트 폴더>-<해시>.md`) | `/devenv:handoff`(덧붙이기만) | 끝났고 이후 단계가 쓰지 않는 항목 1줄씩 |
| `<주 작업 트리>/.devenv-handoff/results/<short-id>-<name>.md`(git 밖에서는 `~/.claude/handoffs/results/`) | `/devenv:handoff` | 진행 중 결과의 보존 사본 |
| `~/.claude/handoffs/.state/<최상위 폴더>-<해시>.status.txt` | `handoff_state.py` | 바뀐 파일 전체 목록(상태 목록 파일) |
| `~/.claude/handoffs/.state/runs.jsonl` | 두 핸드오프 스크립트, 개발자 모드일 때만 | 실행마다 출력·종료 코드·고른 파일 경로(본문 제외) |
| `~/.claude/handoffs/.state/events.jsonl` | 훅, 개발자 모드일 때만 | 훅 판정마다 1줄, 개수만 |
| `~/.claude/state/lean-mode.json` · `~/.claude/state/devenv-dev.json` | `devenv_state.py` | 프로젝트·세션별 lean 모드와 개발자 모드 |
| `~/.claude/state/usage/<YYYY-MM>.jsonl` | 엔진 스크립트(`improve_find.py`는 남기지 않는다)와 `hook_usage.py`·`hook_agent.py`·`hook_return.py`·`hook_context.py`, 개발자 모드일 때만 | 스크립트 실행, 스킬 호출, 뒤의 세 훅이 판정한 호출마다 1줄: 이름·시각·세션·폴더, 거부면 이유 코드. 인자와 글은 담지 않는다 |
| `~/.claude/logs/context-budget.log` | SessionStart 훅, 세션마다 | 지시 파일 시작 로드 1줄 |
| `<플러그인 데이터>/bash-out/` | Bash 훅 | 교체된 전체 출력, 최근 50개 |
| `<플러그인 데이터>/handback/<agent id>` | 반환 길이 훅 | 보고를 한 번 돌려보낸 서브에이전트마다 표지 하나. 표지에는 그 세션과 에이전트를 적는다 |
| `~/.claude/state/returns/<session id>/<agent id>-<n>.md` | 반환 길이 훅(모든 프로젝트, lean 모드가 켜져 있든 꺼져 있든) | 판정 전에 받은 서브에이전트 반환 전문을 그대로 저장하고 14일 뒤 지운다. 길이 때문에 되돌린 바로 다음에 저장한 답은 `<agent id>-<n>-rewrite.md`로 저장하고, 그 에이전트의 다음 저장까지 빈 `<agent id>.sent-back` 파일이 남으며 나이로는 지우지 않는다 |
| `~/.claude/state/lane-files/<YYYY-MM-DD>.txt` | `hook_read.py`(모든 프로젝트, lean 모드가 켜져 있든 꺼져 있든) | 그날(UTC) 서브에이전트의 Write나 Edit가 바꾼 `.md`·`.txt` 파일마다 경로 1줄. 하루치 파일은 14일 뒤 지운다 |
| `~/.claude/state/report-turn/<세션 id>.full.json` | `hook_prompt.py` | 사용자가 전문을 달라고 한 턴의 표지(「서브에이전트가 쓴 글」 참고) |
| `~/.claude/state/lanes/<프로젝트 폴더>-<해시>.jsonl` · `~/.claude/state/lanes/started/<세션 id>` · `~/.claude/state/lanes/stop/<세션 id>.json` | `lane_ledger.py`, SubagentStart 훅, Stop 훅, 반환 길이 훅 | 레인 장부 줄(반환 길이 훅의 반환 기록과 Stop의 보임 기록 포함), 시작한 서브에이전트마다 표지 1줄, 이번 턴의 레인 차단 횟수 |
| `<improve_root>/state/pair/<order>-impl.md` · `-review.md` | `pair start` | 고리의 두 레인이 따르는 글 |
| `~/.claude/state/devenv-baseline.json` | `baseline_sync.py` | 반영한 기본 묶음 버전, 사용자 동의, 고른 묶음과 블록 항목, 이 도구가 쓴 파일과 블록의 해시 |
| `~/.claude/backups/devenv-baseline/<UTC 시각>/` | `baseline_sync.py` | 기본 묶음 실행이 덮어쓴 파일의 사본 |

상태 목록 파일의 해시는 최상위 폴더 경로에서 만든다. 이력 파일의 해시는 `project key:` 값에서 만들므로 연결 작업 트리끼리 같은 이력 파일을 쓴다. `<플러그인 데이터>`는 Claude Code가 플러그인에 `${CLAUDE_PLUGIN_DATA}`로 주는 폴더다.

## 설치
Python 3.10 이상이 필요하다. 스킬은 POSIX 셸 스크립트인 `bin/devenv-py`로 스크립트를 부른다. 그래서 macOS와 Linux만 지원하고 Windows는 지원하지 않는다. 이 절의 명령은 Claude Code 2.1.321에서 확인했다.

1. 마켓플레이스를 더한다: `claude plugin marketplace add ai-dev-methodologies/devenv`. 출처로 URL `https://github.com/ai-dev-methodologies/devenv`나 로컬 경로를 줘도 된다. 마켓플레이스 이름은 `devenv`다.
2. 인터프리터를 지정해 플러그인을 설치한다: `claude plugin install devenv@devenv --scope user --config python=/path/to/python3`.
3. 새 세션을 열고 `/devenv:doctor`를 실행한다. 마지막 줄이 `fail=0`이어야 한다.

인터프리터를 나중에 정하거나 바꿀 때는 `claude plugin configure devenv@devenv`로 항목과 비어 있는 값을 본다. 값은 표준 입력으로 저장한다.

```
echo '{"python": "/path/to/python3"}' | claude plugin configure devenv@devenv --values-stdin
```

인터프리터는 바뀌지 않을 절대 경로로 준다. 가상환경 안의 인터프리터는 그 환경을 지우거나 다시 만들면 동작하지 않는다. 그러면 모든 훅이 비차단 오류로 끝난다. doctor의 `python-version` 줄이 인터프리터가 3.10 이상인지 확인한다.

스킬은 스크립트를 `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/<스크립트> … --py ${user_config.python}` 형식으로 부른다. 스킬마다 `allowed-tools`에 이 호출만 정확히 적혀 있다.

개발자 모드를 켜지 않으면 실행 기록(`runs.jsonl`)을 쓰지 않는다. 옛 설치본에서 옮겨 와 기록을 이어 가려면 설치 뒤 개발자 모드를 켠다. 예: `/devenv:doctor dev on`.

### 설치한 뒤 할 일
1. 새 세션에서 `/devenv:doctor`를 실행한다. 각 줄은 `DOCTOR <id> PASS|WARN|FAIL|SKIP <근거>` 형식이다. 마지막 줄이 `fail=0`이어야 한다. 줄마다 무엇을 증명하는지는 [doctor 출력 읽는 법](#doctor-출력-읽는-법)에 있다.
2. lean 모드는 모든 프로젝트에서 기본으로 켜져 있어 첫 세션부터 훅이 동작한다. 세션이 시작할 때마다 한도 값과 함께 `lean-mode: on (default)` 줄이 보인다. 한 프로젝트에서 끌 때는 `/devenv:lean-off`를 직접 입력한다. `/devenv:lean`은 이 프로젝트에 다시 켠다. `/devenv:lean session`은 이 세션에만 켠다. `/devenv:lean status`는 상태만 알리고 켜지 않는다.
3. 세션을 넘기기 전이나 컨텍스트가 차기 전에 `/devenv:handoff`를 실행한다. 다음 세션에서 `/devenv:resume-handoff`를 실행한다. 브리핑 뒤 바로 이어서 일하려면 `--c`를 붙인다.
4. 핸드오프 스킬은 `/devenv:handoff`·`/devenv:resume-handoff`로 부른다. 짧은 이름 `/lean`은 `/devenv:setup`이 [기본 묶음](#기본-묶음)과 함께 연결 명령으로 놓는다.

### 갱신과 제거
| 명령 | 하는 일 |
|---|---|
| `claude plugin marketplace update devenv` | 마켓플레이스를 출처에서 다시 받는다. `claude plugin update`보다 먼저 실행한다 |
| `claude plugin update devenv@devenv` | 플러그인을 갱신한다. 적용하려면 다시 시작해야 한다 |
| `claude plugin disable devenv@devenv` | 설치는 둔 채 플러그인을 끈다 |
| `claude plugin uninstall devenv@devenv --keep-data` | 데이터 폴더는 남기고 플러그인을 제거한다 |
| `claude plugin marketplace remove devenv` | 마켓플레이스를 제거한다 |

이 명령들은 다음 파일을 지우지 않는다.

- `~/.claude/state/` 아래 상태 파일
- `~/.claude/handoffs/` 아래 파일
- `~/.claude/` 아래에 놓인 기본 묶음 파일

## 스킬
devenv의 스킬은 8개다. 각각 `/devenv:<이름>`으로 부른다.

| 스킬 | 실행하는 쪽 | 하는 일 |
|---|---|---|
| `/devenv:handoff` | 사용자 또는 모델 | 핸드오프 파일 1개를 쓰고 경로와 `Resume: ready` 여부를 보고한다. 돌고 있는 작업은 멈추지 않는다 |
| `/devenv:resume-handoff [--c]` | 사용자 또는 모델 | 이 프로젝트의 가장 최근 핸드오프를 읽고, 적힌 작업을 확인하고, 브리핑한 뒤 기다린다(`--c`면 이어서 일한다) |
| `/devenv:lean` · `session` · `status` | 사용자 또는 모델 | lean 모드는 기본으로 켜져 있다. 인자가 없거나 `on`이면 이 프로젝트에 lean 모드를 켠다(사용자가 기록한 끔을 지운다). `session`은 꺼진 프로젝트에서 이 세션에만 켠다. `status`는 상태만 알리고 켜지 않는다 |
| `/devenv:lean-off` | 사용자만, 직접 입력 | 이 프로젝트의 lean 모드를 끄고 그 끔을 기록한다(`on: false`). 그 안의 「이 세션만」 항목도 지운다 |
| `/devenv:cycle <작업>` | 사용자만 | 기본 사이클을 돌린다. 계획 1회, critic 1레인, 재검토 없는 개정, 실행, H만 고치는 적대 검증 1회다 |
| `/devenv:cross-verify` · `--doc <경로>` · `--range <base>..<tip>` | 사용자 요청 때(말이나 직접 입력) | Claude 검토자와 codex 검토자가 설계 문서나 코드 범위를 각자 판정하고, 서로 답하고, 합의본 하나를 만든다. codex를 부르므로 대상이 이 컴퓨터 밖으로 나간다 |
| `/devenv:doctor` | 사용자만 | 설치를 점검하고, 개발자 모드를 바꾸고(`dev on`·`dev off`·`dev status`·`dev report`), 프로젝트 규칙 파일을 만든다(`init-project`) |
| `/devenv:setup` · `decline` | 사용자만 | 기본 묶음이 바꿀 것을 보여 주고, 충돌과 겹치는 줄을 하나씩 묻고, 동의를 받은 뒤 반영한다. `decline`은 이 버전을 거절했다고 기록한다 |

### 핸드오프와 재개
| 명령 | 언제 | 결과 |
|---|---|---|
| `/devenv:handoff` | 세션을 넘기기 전 또는 컨텍스트가 차기 전 | 핸드오프 파일 1개를 쓰고 경로와 `Resume: ready` 여부를 보고한다 |
| `/devenv:resume-handoff` | 새 세션을 시작할 때 | 이 프로젝트의 가장 최근 파일을 읽고 브리핑한 뒤 기다린다 |
| `/devenv:resume-handoff --c` 또는 `/devenv:resume-handoff --continue` | 브리핑 뒤 바로 이어서 일하려 할 때 | 브리핑 뒤 질문 없이 `Exact Next Step`을 실행한다 |

예전부터 받던 한국어 낱말 `계속`(CHANGELOG 2026.11.10-5에 적혀 있다)도 지원하는 입력 낱말이라 그대로 받는다. 계속 여부는 재개 스킬에 준 인자로만 정한다. 핸드오프 파일 본문의 문장은 근거가 아니다.

인자 없음·날짜·slug로 고르는 후보는 `handoff_state.py`가 `project key:` 줄로 알리는 현재 프로젝트의 파일뿐이고, 두 자리(프로젝트의 핸드오프 폴더(아래)와 `~/.claude/handoffs/`)를 함께 본다. 경로를 직접 주었는데 다른 프로젝트의 파일이면 `continue: no (project mismatch)`로 계속하지 않고 경고한다.

**스킬은 플러그인 이름으로 부른다.** `/devenv:handoff`와 `/devenv:resume-handoff`를 입력한다. After Handoff와 Before Handoff 게이트는 `/handoff` 입력을 찾듯 전사에서 `/devenv:handoff` 입력도 찾는다. 기본 묶음은 이 둘의 연결 명령을 더는 설치하지 않는다. 연결 명령은 `/lean` 하나만 남았고, 인자를 그대로 넘기는 `~/.claude/commands/lean.md`다. 이전 기본 묶음이 이미 놓은 `handoff.md`·`resume-handoff.md`는 `~/.claude/commands/`에 그대로 남으므로 직접 지운다.

```markdown
---
description: Invoke the devenv:lean skill, passing the arguments through unchanged.
---

Call the `devenv:lean` skill with the Skill tool.
Pass `$ARGUMENTS` through exactly as given.
```

`/devenv:resume-handoff`의 계속 여부는 여전히 인자로만 정한다. 플러그인 스킬은 `/devenv:handoff`·`/devenv:resume-handoff`로 부른다. `/devenv:lean-off`는 연결 명령으로 대신 부를 수 없다. 모델이 그 스킬을 부르지 못하기 때문이다. lean 모드는 `/devenv:lean-off`를 직접 입력해 끈다.

### 핸드오프 폴더
새 핸드오프는 프로젝트 안의 고정 폴더 하나 `<주 작업 트리>/.devenv-handoff/`에 놓인다(연결 작업 트리는 주 작업 트리의 폴더를 쓴다). git 저장소가 아닌 폴더에서는 무시할 것이 없으므로 핸드오프 폴더는 지금처럼 `~/.claude/handoffs/`다. 폴더에는 `sessions/`(핸드오프 파일), `history.md`(이력 파일), `results/`(진행 중 결과의 보존 사본)가 있다. 이 폴더는 git이 무시해야 한다: `.gitignore`(또는 `.git/info/exclude`)에 `/.devenv-handoff/` 한 줄을 넣는다. 두 핸드오프 스킬의 Step 0은 `ok`, `home`(git 밖), 또는 이유가 붙은 `refused`를 말하는 `handoff folder:` 줄을 출력한다. 폴더가 거부 상태인 동안(git이 무시하지 않음, git이 그 안의 파일을 추적함, 링크가 프로젝트 밖으로 나감, git에 물을 수 없음) `handoff_state.py --carry`와 `--append-history`는 아무것도 쓰지 않고 종료 2이며, 검사기는 그 안의 핸드오프 파일을 코드 `handoff-folder`로 실패시키고, 그 안의 파일을 재개하면 `continue: no (handoff folder refused: <이유>)`를 출력한다. `~/.claude/handoffs/` 아래 옛 자리의 파일은 옮기지 않는다: 계속 읽히고, 재개는 두 자리를 함께 보고 프로젝트의 가장 새 파일을 고른다. 프로젝트의 첫 이력 쓰기는 옛 이력 파일을 `history.md`로 처음 한 번 복사한다. 그래서 옛 핸드오프가 가리키는 이력 줄 번호가 그대로 맞다. 실행 기록, 이벤트 기록, 상태 목록 파일, 긴 줄 파일은 `~/.claude/handoffs/.state/` 아래에 그대로 둔다.

### 한 바퀴 흐름
`/devenv:handoff`(세션 A)

1. `handoff_state.py`를 한 번 실행해 상태를 받는다. git 요약은 1줄이고 파일 목록은 상태 목록 파일로 간다. 이전 핸드오프와 이력 파일 경로도 이때 받는다.
2. 규칙 파일(사용자 층·프로젝트 층, 최대 2개)을 읽는다.
3. 세션이 아는 것을 모은다. 이어받은 핸드오프가 있으면 `Goal (carried)`를 그대로 복사한다. 이전 핸드오프의 미해결 Live 항목은 이 핸드오프로 옮기거나 이력 파일로 닫는다.
4. 끝났고 이후 단계가 쓰지 않는 항목은 이력 파일에 1줄씩 덧붙이고 본문에서 뺀다.
5. 핸드오프 파일 1개를 쓴다.
6. `check_handoff.py`로 검사하고, 경로와 `Resume: ready` 여부를 보고한다.

`/devenv:resume-handoff`(세션 B)

1. `handoff_state.py --resume`을 한 번 실행한다. 이 스크립트가 다음을 정한다.
   - 인자가 없거나 날짜·slug이면 이 프로젝트의 핸드오프만 고른다(`**Toplevel:**` 기준). 프로젝트의 핸드오프 폴더와 `~/.claude/handoffs/`를 함께 본다.
   - 고른 파일이 거부 상태 핸드오프 폴더 안이면 `--c`가 있어도 `continue: no (handoff folder refused: <이유>)`를 낸다.
     - 경로를 직접 주면 그 파일을 쓴다. 다른 프로젝트의 파일이면 `continue: no (project mismatch)`를 낸다.
   - 인자에 `--c`·`--continue`·`계속`이 있을 때만 `continue: yes`를 낸다.
   - 고른 파일과 같거나 더 새로운 파일이 빠지면 `WARNING: newer handoff skipped (<reason>): <파일 이름>`과 `continue: no (newer handoff skipped)`를 낸다. `--c`가 있어도 계속하지 않는다. 이유는 `no usable Exact Next Step`·`empty file`·`project unknown`·`not valid UTF-8` 중 하나다. 다른 프로젝트로 확인된 파일은 올리지 않고, 경로 인자에는 영향이 없다.
   - 서브에이전트마다 `live subagent: … -> returned / running? / lost / unknown`을 최대 5줄 낸다. `lost` 줄 아래에는 핸드오프에 값이 있으면 그 항목의 `resume-from:` 값(작업 트리 · 반환 파일 또는 `none` · 남은 단계)을 낸다. 그 항목마다 `WARNING: lost subagent <name> has resume-from: …` 한 줄도 낸다(최대 3줄, 그 뒤는 `… and N more`). 끊긴 레인을 처음부터가 아니라 거기서 이어 맡기기 위해서다. `/devenv:handoff`는 쓸 때 `Live subagents` 항목마다 `resume-from`을 필수로 요구하고(`contract-resume-from`), 러너·예약 항목에는 이 칸이 없으며, 이 칸이 없는 옛 파일은 전과 같이 이어 읽는다.
2. 규칙 파일(0~2개)을 읽은 뒤 읽기 계획대로 핸드오프 파일을 읽는다. `read plan: <k>/<n> file=… offset=… limit=…` 범위를 순서대로 한 번씩 읽는다. 한 범위는 어림값으로 20,000토큰 이하이고, 되도록 `## ` 머리글에서 끝난다. 2,000자를 넘는 줄은 혼자 한 범위가 된다. 25,000토큰을 넘는 줄은 `~/.claude/handoffs/.state/<파일 이름>.long.txt`에 나눠 쓴 조각으로 읽는다.
3. 돌고 있는 작업의 상태를 읽기 전용으로 확인한다.
   - 서브에이전트: `ListAgents`와 `live subagent:` 줄로 정한다.
   - 러너: 읽기 전용 에이전트 1개가 `done-when`을 보고 정한다.
   - 예약 작업: 판정하지 않고 브리핑에 `fires-at`과 함께 싣는다.
4. 브리핑한다. 머리 줄 다음 첫 항목은 최초 목표(`Goal (carried)`)다.
5. `continue: yes`면 질문 없이 이어서 일한다. 그 밖에는 브리핑 뒤 기다린다.
   - 이어서 일할 때 순서: `returned` 항목의 `after-return` → `lost` 항목 다시 맡기기 → `Exact Next Step`.
6. 브리핑 뒤에 `devenv_engine.py next <영역 폴더>`가 열린 발주마다 다음 걸음을 댄다(「발주의 다음 한 걸음」 참고). 재개 스킬은 이 명령을 부르지 않는다.

### 핸드오프 파일 안의 구조
| 부분 | 들어 있는 것 | 이어 쓸 때 |
|---|---|---|
| 머리 줄 | `**Project:**` · `**Toplevel:**`(프로젝트 판별용) · `**Continues:**` · `**Session:**` · `**Topic:**` | `Continues`에 이어받은 파일 경로. 처음이면 `none`. `Session`에 이 세션의 id, 없으면 `none` |
| `## Confidence` | `high` · `medium` · `low` | 매번 새로 정한다 |
| `## Session State` | 브랜치 · HEAD · 바뀐 파일 · Live 3필드(`Live subagents`·`Live runners`·`Live scheduled`) | 미해결 Live 항목은 옮기거나 이력 파일로 닫는다 |
| `## Goal (carried)` | `Origin` · `Goal` · `Done-when` · `Constraints` · `Changes` | `Goal`과 `Done-when`은 그대로 복사한다. 사용자가 바꾸라고 했을 때만 고친다. `Constraints`와 `Changes`는 열린 일이 아직 기대는 것만 싣고, 항목마다 근거가 되는 결정이나 문서의 이름을 같은 줄에 적고 이력 줄 번호는 적지 않는다. 앞 항목은 이력 파일에 남는다. `none`은 항목 0개다 |
| 작업 기록 절 | 무엇을 만드는지 · 된 것 · 안 된 것 · 버린 가설 · 아직 안 해 본 것 · 파일 상태 · 결정(`What`·`Why`·`How` 표) · 막힌 것 | 끝났고 이후 단계가 쓰지 않는 것은 이력 파일로 옮긴다. 안 된 것과 버린 가설은 이 세션의 새 항목과 열린 일이 기대는 항목만 전문으로 남긴다. `--carry`가 앞 항목을 이력 파일에 한 번 보관하고 본문에 다시 쓰지 않는다 |
| `## Closed (pointers)` | 이력 파일 경로와 닫은 항목 키 | 닫은 항목이 있을 때만 |
| `## Reviews` | 세션의 검수 실행마다 1행(선택, 결정 바로 뒤) | 옮기지 않는다. 결론은 결정에 남긴다 |
| `## Exact Next Step` | 다음 세션이 처음 할 일 | 매번 새로 쓴다 |
| `## Before Handoff` | `/handoff` 직전 사용자 메시지와 그 인자마다 1줄(선택, `## After Handoff` 바로 앞) | 브리핑에서 읽는다. 본문에 다시 쓰지 않는다 |
| `## After Handoff` | `/handoff`가 시작된 뒤 사용자 메시지마다 1줄(선택, 항상 맨 끝) | 브리핑에서 먼저 읽는다. 본문에 다시 쓰지 않는다 |

결정 표의 `Why` 칸과 열린 항목의 why 줄에는 사용자 말을 원문 그대로 인용한다. 에이전트 자신의 판단인 이유는 `agent:`로 시작한다.

### 맥락 이월
최초 목표·목적과 진행 중 맥락은 체인 전체에서 유지한다. 끝났거나 필요 없는 맥락은 옮기지 않는다. 옮기지 않은 맥락은 이력 파일에 기록하고 잊는다.

| 대상 | 처리 | 위치 |
|---|---|---|
| 최초 목표와 종결 조건 | 이어 쓰는 핸드오프가 그대로 복사한다. 다시 요약하지 않는다 | 핸드오프의 `## Goal (carried)` 절 |
| 목표나 종결 조건의 변경 | 사용자가 바꾸라고 말했을 때만 고친다. 날짜와 인용을 남긴다 | `Goal (carried)`의 `Changes`와 `Requirement Changes` |
| 하지 않기로 한 것과 범위 밖 | 이어 쓰는 핸드오프는 열린 일이 아직 기대는 항목만 싣고, 항목마다 근거가 되는 결정이나 문서의 이름을 같은 줄에 적고 이력 줄 번호는 적지 않는다. 새 항목은 `; `로 이어 붙인다. 앞 항목은 이력 파일에 남는다. 실은 항목의 글을 바꾸려면 사용자 인용과 `Constraints:`를 적은 `Changes` 항목을 남긴다 | `Goal (carried)`의 `Constraints` |
| 이전 핸드오프 | 이 세션이 이어받은 파일의 경로를 적는다 | 머리 줄 `**Continues:**` |
| 끝났고 이후 단계가 쓰지 않는 항목 | 본문에서 빼고 1줄을 이력 파일에 덧붙인다 | 이력 파일, 핸드오프의 `## Closed (pointers)` |
| 실패한 방법과 버린 가설 | 이 세션의 새 항목과 열린 일이 기대는 항목만 본문에 전문으로 둔다. handoff_state.py --carry가 앞 항목을 이력 파일에 한 번 보관하고 본문에 다시 쓰지 않는다. 아무것도 지우지 않는다 | `What Did NOT Work`, `Discarded Hypotheses` |

#### 이력 파일
- 경로는 프로젝트 핸드오프 폴더의 `history.md`, 곧 `<주 작업 트리>/.devenv-handoff/history.md`다. git 밖에서는 `~/.claude/handoffs/history/<폴더 이름>-<project key의 해시 8자>.md`이고, 핸드오프 폴더의 첫 이력 쓰기가 이 옛 파일을 한 번 복사해 온다. `handoff_state.py`가 `history file: <경로> (exists)` 또는 `history file: <경로> (new)` 줄로 알린다. `(new)`면 파일이 아직 없으므로 새로 만든다. `(exists)`면 덧붙인다.
- 줄 형식은 `<날짜> · <키> · <무엇이 끝났나> · <결과 또는 증거 경로>`다.
- 핸드오프 스킬은 이력 파일에 줄을 덧붙이기만 한다. 기존 줄을 지우거나 고치지 않는다.
- 재개 스킬은 이력 파일을 기본으로 읽지 않는다. 열린 항목의 `how`가 이력 키를 가리킬 때만 읽는다. 압축 항목은 예외다: 제목과 비슷한 일을 하기 전에 그 이력 줄만 줄 범위로 읽는다(보고 턴에는 읽지 않는다). `Constraints` 항목에 적힌 결정이나 문서는 그 항목이 닿는 일을 하기 전에만 읽는다.
- 핸드오프가 이력 파일을 가리키는 방법은 `## Closed (pointers)` 절 1줄이다.
- `--carry`는 두 누적 절의 항목을 `<날짜> · <종류>-<해시 앞 8자> · <종류> · <항목 글>`로 쓴다(글에 ` · `가 들 수 있다). 검사기는 `Closed (pointers)`의 키를 이 파일 줄의 둘째 칸과 정확히 맞춘다.

#### After Handoff
`/handoff`가 시작된 뒤 사용자가 준 결정은 핸드오프 본문에 없다. 게이트 두 개가 이를 잃지 않게 한다.

- 핸드오프 파일에는 머리 줄 `**Session:** <id>`와 맨 끝 선택 절 `## After Handoff`가 있다. `<id>`는 Step 0에서 `handoff_state.py`가 출력하는 `session id:` 줄 값이고, 없으면 `none`이다. `/handoff`가 시작된 뒤 사용자 메시지는 입력했든 대기열에 있었든 질문 창 답이든 이 절에 1줄씩 적는다: `- 「<사용자 원문>」 → decision: <무엇을 어떻게 바꿨나>`. `→ decision: unchanged`도 1줄이다. 본문은 다시 쓰지 않으며, 본문과 어긋나면 이 절이 우선한다.
- 쓰는 쪽 게이트: `CLAUDE_CODE_SESSION_ID`가 UUID이면 `check_handoff.py`가 이 세션의 전사를 읽는다. 기준 `/handoff` 입력(아래) 뒤 사용자 메시지가 절에 실려 있지 않으면 `after-handoff`로 exit 1이고, 빠진 메시지를 원문 그대로 최대 5줄 출력한다. `**Session:**`이 없거나 이 세션의 id가 아니면 `contract-session`으로 exit 1이다. 기준 `/handoff` 입력 뒤의 일이 Live 항목의 name 값(`<name> (<id>)`)으로도, `## Work After Handoff`의 `- <kind> <key> → <결과>` 줄로도 적혀 있지 않으면 `after-handoff-work`로 exit 1이고, 빠진 줄을 출력한다. 양쪽에 id가 있으면 id로만 맞추고, Live 항목의 after-return 같은 다른 칸은 계획이라 기록으로 치지 않는다. 일은 반환·발주·쓰기·러너·예약이다. Bash 호출은 단순 명령 단위로 셸 예약어와 래퍼를 건너뛰고 읽으며, 핸드오프 스크립트를 실행하는 명령만 뺀다. teammate의 평문 메시지는 반환이 아니다. 핸드오프 파일(전체 경로)을 쓰고, 다른 쓰기가 절차 자신의 쓰기(이 홈의 `~/.claude/handoffs/` 아래나 파일의 `**Toplevel:**` 프로젝트의 핸드오프 폴더 아래, 경로 구성 요소 `tmp`, 핸드오프 스크립트 출력)뿐이며, git 상태를 바꾸지 않는 레인만 쓰기 레인으로 뺀다. 기준 입력은 핸드오프 파일을 통째로 쓴 호출(Write·`>` 리다이렉트·`-a` 없는 `tee`, 세션이든 세션이 띄운 레인이든)이 뒤따르는 마지막 `/handoff` 입력이다. Edit·덧붙이기·거부된 쓰기·결과가 없는 Write는 기준을 옮기지 않는다. 그런 호출이 없으면 파일 전체 경로가 처음 나온 호출 바로 앞의 입력이 기준이다. 그것도 없으면 마지막 입력이 기준이고, 입력이 둘 이상이었으면 `WARNING: after-handoff work: baseline not confirmed, last /handoff input used`를 출력한다. 입력한 `/handoff` 줄과 바로 뒤 Skill 호출은 입력 하나로 세고, 그 인자는 그 입력에 남는다. 그래서 파일을 쓰지 못한 뒤쪽 `/handoff`는 기준을 옮기지 않으며, 메시지 게이트도 같은 기준을 쓴다. 다른 세션에서 옛 파일을 손으로 검사할 때는 검사기 앞에 `env -u CLAUDE_CODE_SESSION_ID`를 붙인다.
- 재개 게이트: 파일의 `**Session:**`이 UUID이면 `handoff_state.py --resume`이 그 전사를 다시 읽는다. 절에 실리지 않은 메시지가 있으면 `continue: no (unrecorded messages after handoff)`가 된다(`--c` · `--continue`를 주면 `continue: yes (<token>)`이고, 재개가 그 메시지를 먼저 처리한다). 이때 `WARNING: N user message(s) after the last /handoff are not in the handoff file`를 출력한다. 브리핑은 `AFTER HANDOFF:` 블록으로 시작한다. 기준 `/handoff` 입력 뒤의 일이 적혀 있지 않으면 메시지 이유 다음 순위로 `continue: no (unrecorded work after handoff)`가 되며(계속 인자가 있으면 `yes`이고 그 일을 먼저 처리한다) `WARNING: N work item(s) after the last /handoff are not in the handoff file`를 출력한다. 레인은 `<name> (<id>)`로 보인다. 메시지와 다른 이유로 판정할 수 없으면 `WARNING: after-handoff work not checked: <이유>`를 출력한다. 줄은 5개까지 보이고 나머지는 `… and N more`이며, `--after-all`을 주면 메시지와 일 줄을 모두 출력한다.
- 판독 실패 때: 전사가 없거나 읽을 수 없거나 너무 크거나 형식을 모르거나 `/handoff` 입력이 없거나 전사 폴더(`CLAUDE_CONFIG_DIR`이 폴더를 가리키면 그 `projects/`, 거기에 사본이 하나도 없을 때만 `~/.claude/projects/`. 둘은 합치지 않는다)에 같은 세션 전사가 둘 이상이면(이유 `more than one transcript for the session`) 두 게이트 모두 `WARNING: after-handoff messages not checked: <이유>`를 출력한다. 종료 코드와 `continue:`는 바뀌지 않는다.
- 세션 변수가 있으면 `handoff_state.py` 기본 모드가 `session id: <uuid>`와 `transcript: <경로 | none (not found)>` 2줄을 더 출력한다.
- 받아들인 한계: 게이트는 사용자 메시지와 전사에 보이는 일(반환·발주·쓰기·git 상태 변경·러너·예약)을 비교한다. 입력되지 않은 결정과 검사기가 읽지 않는 일(handoff 스킬의 「세지 않음」 목록)은 잡지 못한다.

#### Before Handoff와 Reviews
선택 절 2개가 `/handoff` 직전에 세션이 알던 것을 남긴다.

- `## Before Handoff`(`## After Handoff` 바로 앞): 마지막 `/handoff` 입력 직전 사용자 메시지(마지막 5개)와 그 입력의 인자마다 1줄이다. 줄은 `- 「<사용자 본인 문장>」 → reflected: <절 제목>` 또는 `- 「…」 → unrelated`이다. `reflected:` 뒤에는 파일의 `## ` 절 제목을 정확히 적는다.
- `## Reviews`(`## Decisions Made` 바로 뒤): 세션의 검수 실행마다 1행이다: `- <에이전트 id | runId> · <타입> · <최종 판정 | running> · <채택 또는 기각, 1줄>`. 검수 실행은 타입의 마지막 `:` 뒤가 `review`·`critic`·`judge`를 담거나 `architect`·`verifier`와 같은 Agent, 그리고 모든 Workflow 실행이다.
- 쓰는 쪽 게이트: `CLAUDE_CODE_SESSION_ID`가 UUID이면 `check_handoff.py`가 빠진 줄이나 행마다 `before-handoff` 또는 `reviews`로 exit 1이다. `Exact Next Step`의 번호 단계 중 🔴 사용자 단계 뒤에 `(independent)`나 `(← n)`이 없는 단계가 있으면 `contract-next-step-deps`로 exit 1이다. 전사를 읽지 못하면 `WARNING: reviews not checked: <이유>`가 나오고 종료 코드는 바뀌지 않는다.
- 2026.11.10-5부터 표지의 정본은 영어이고, 옛 한글 표지도 그대로 받는다. 대응은 `결정` → `decision`·`변경 없음` → `unchanged`·`반영` → `reflected`·`무관` → `unrelated`·`독립` → `independent`·`채택/기각` → `adopted/rejected`이다. 계속 인자 `계속`도 그대로 받는다.
- 재개: `handoff_state.py --resume`이 `before handoff: N user message(s)`와 메시지(최대 6개)를 출력한다. 표시만 하므로 `continue:`는 바뀌지 않는다. 브리핑에는 `BEFORE HANDOFF:` 블록과 `REVIEWS:` 블록이 있다.
- 크기: 검사기는 24 KiB를 넘으면 경고한다(`WARNING: handoff file is <N> KiB (over 24 KiB)`).
- 긴 줄: 검사기는 2,000자를 넘는 줄을 경고한다(`WARNING: handoff line <n> is <N> characters (over 2000)`, 최대 5줄). 종료 코드는 바뀌지 않는다. `/devenv:handoff`는 그런 줄을 공백 하나에서 끊고 이어지는 줄을 두 칸 더 들여쓴다. 내용은 줄이지 않는다. 머리, 인용 줄, `## Before Handoff`·`## Work After Handoff`·`## After Handoff`는 줄바꿈하지 않는다. 읽는 쪽은 줄바꿈한 값을 공백 하나로 이어 붙이므로 같은 값을 읽는다.

### 종료 코드
`handoff_state.py`의 종료 코드다.

| 코드 | 뜻 |
|---|---|
| 0 | 정상 |
| 1 | `--resume`이 이 프로젝트의 핸드오프를 찾지 못함 |
| 2 | 사용법 오류 |
| 3 | 검사기가 없거나 비정상으로 끝남 |
| 4 | 내부 오류(예상 못 한 예외). stderr에 traceback의 마지막 5줄을 낸다 |

`check_handoff.py`의 종료 코드는 다음과 같다.

| 코드 | 뜻 |
|---|---|
| 0 | 통과 |
| 1 | 검사 실패. 문제 목록을 출력한다 |
| 2 | 사용법 오류, 파일 없음 또는 읽기 실패, 예상 못 한 오류 |

## 기본 묶음
devenv는 기본 묶음(baseline)을 담는다. `scripts/baseline_sync.py`가 이 묶음을 `~/.claude` 아래에 놓는다. `/devenv:setup`으로 한 번 동의하기 전에는 아무것도 쓰지 않는다.

setup은 엔진 기능이 전제하는 것은 묻지 않고 설치한다. 일하는 방식에 대한 주장만 묻는다.

| 분류 | 무엇 | 놓는 곳 |
|---|---|---|
| 항상 설치 | 연결 명령 1개: `/lean` | `~/.claude/commands/` |
| 항상 설치 | devenv Stop 훅이 컨텍스트 때문에 막을 때의 규칙 `context-stop-handoff.md` | `~/.claude/rules/` |
| 항상 설치 | 고정 진입 스크립트 `devenv_engine.py`(「고정 진입 스크립트」 참고) | `~/.claude/scripts/` |
| 항상 설치 | 핸드오프 추가 규칙과 `## doctor-settings`를 담은 사용자 규칙 파일. 없을 때만 놓는다 | `~/.claude/devenv.local.md` |
| 묻는 것 1. 위임 구조(묶음 `delegation`, 권장) | 에이전트 정의 10개, 규칙 `subagent-model-routing.md`·`main-session-scope.md`, 블록 항목 3개. 정의는 탐색 1·구현 3·검토 2·판정 4단계이고 각각 모델 계열 별칭과 effort를 고정한다. 블록 항목은 위임 구조·동시 실행 상한·실행 중 서브에이전트에 보낸 메시지다. 고르면 Agent 게이트(「Agent 게이트」 참고)도 켜진다. 모든 세션의 서브에이전트 호출은 model·effort를 적어야 하고 정의의 고정값과 맞아야 한다 | `~/.claude/agents/`, `~/.claude/rules/`, 블록 |
| 묻는 것 2. 메인 세션 운영 방식(묶음 `main-session`, 권장) | 규칙 `parallel-first-main-role.md`(작업 순서 포함)·`user-input-visibility.md` | `~/.claude/rules/` |
| 묻는 것 3. 블록 절 | `<!-- DEVENV:START version=… -->`와 `<!-- DEVENV:END -->` 사이 블록의 절. 10개 절에 항목 49개다. 권장은 Operating rules·Git hygiene·Coding guidelines다. 항목 id로 하나씩 더하거나 뺄 수 있다. 아무것도 고르지 않으면 `CLAUDE.md`를 열지 않는다 | `~/.claude/CLAUDE.md` |
| 묻는 것 4. 교차 비판 | 교차 비판 선택(「교차 비판」 참고). Codex를 고를 때만 한도 확인 스크립트 `codex_quota.py`를 놓는다(묶음 `codex`) | `## cross-critic`, `~/.claude/scripts/` |
| 묻는 것 5. 둘째 판정 레인 | 프로젝트가 돌릴 둘째 판정 레인. 엔진 기본(권장) 또는 토큰을 훨씬 많이 쓰는 모델의 레인이다. 다른 레인을 고르면 프로젝트의 `.claude/devenv.local.md`에 넣을 두 줄만 보여 주고, setup은 그 파일을 쓰지 않는다(레인 값은 재정의 지점 아래에 적혀 있다) | - |
| 상황이 있을 때만 묻는 것 | 이미 있는 같은 이름 파일, 블록 밖에서 고른 항목과 뜻이 같은 줄 | - |
| 묻지 않고 기본값 | 컨텍스트 가드 수준, lean 키워드·상한, `## paths`, `## priority`, `## worker-rules`. `devenv.local.md`의 해당 절에서 바꾼다 | - |
| 싣지 않음 | 개인 정책 3줄(AI 표기 금지, 자기 학습 기록, 진행 보고 형식). `baseline-candidates/claude-md-candidates.md`에 둔다 | - |

- 첫 반영: `/devenv:setup`은 다음 순서로 진행하고, 사용자가 동의한 뒤에만 쓴다. 이 동의는 `~/.claude/state/devenv-baseline.json`에 남는다.
  1. 질문 5개. 질문마다 권장과 이유 한 줄을 붙인다.
  2. 답을 넣은 dry-run(`baseline_sync.py --groups … --sections …`)
  3. 이미 있는 같은 이름 파일: 있을 때만 한 번에 묻는다. 선택지는 전부 묶음으로(권장, 백업 뒤), 골라서, 그대로다.
  4. `CLAUDE.md` 현행화: 블록 밖에 고른 항목과 뜻이 같은 줄이 있을 때만 묻는다. 그 줄을 「줄 번호·줄·항목 id」 표 하나로 보여 준다. 선택지는 전부 제거, 골라서 제거, 그대로 둠이다. 줄 목록은 `baseline_sync.py --outside-lines`가 낸다. 뜻이 같은지는 세션이 제안하고 사용자가 정한다.
  5. 적용 또는 거절. 이어서 교차 비판 답을 저장한다.
  6. 세 가지를 안내한다. 바뀐 파일은 다른 세션을 새로 시작해야 읽힌다. `/devenv:doctor`로 결과를 확인한다. 기본값은 `devenv.local.md`의 어느 절에 있는지 알린다.
- 묶음: manifest 줄 끝에 `[<group>]`이 있으면 그 묶음에 속한다. 표시가 없는 줄은 항상 설치한다.
  - 블록 항목에 `requires: <group>`이 있으면 그 묶음을 고른 동안에만 블록에 들어간다.
  - 고른 묶음은 항목 선택과 함께 저장되고 갱신마다 다시 쓰인다. 그래서 그 파일과 항목은 묶음 내용을 따라간다.
  - 고르지 않은 묶음의 파일은 쓰지 않는다. 전에 놓은 파일은 그대로 둔다. dry-run은 `unchosen … placed earlier, left as it is`로 알린다.
  - 묶음에 나중에 생긴 그룹은 자동으로 고르지 않는다. SessionStart 알림과 doctor가 `/devenv:setup`을 안내한다.
  - 묶음 도입 전에 쓴 상태(동의는 있고 `groups`가 없음)는 「고른 묶음 없음」으로 읽지 않는다. `/devenv:setup`에서 묶음을 고를 때까지 갱신은 아무것도 쓰지 않고 setup을 안내한다.
- 갱신: 동의 뒤에는 SessionStart 훅이 반영한 버전과 플러그인 버전을 비교한다. 버전이 다르면 충돌 없는 쓰기만 적용하고, 바뀐 것을 1줄로 알린다. 충돌이 하나라도 있으면 아무것도 쓰지 않고 `/devenv:setup`을 안내한다. 이 알림은 사용자에게도 보이고, 쓴 파일 이름을 담는다. 블록 밖 줄은 지우지 않는다. 플러그인이 설치된 플러그인의 폴더가 아닌 세션(`--plugin-dir`로 읽는 개발 판이면서 설치 기록 `~/.claude/plugins/installed_plugins.json`이 다른 devenv 폴더를 가리킬 때)은 거기에 아무것도 쓰지 않는다. 반영한 버전이 다르면 그 사실을 1줄로 알리고, 사용자가 `/devenv:setup`을 부르면 그때는 묶음을 놓는다. 설치 기록에 devenv 항목이 없으면 위처럼 반영한다. 설치 기록을 읽을 수 없거나 devenv 항목을 하나로 정할 수 없으면 다른 폴더처럼 다루고 그렇다고 알린다.
- 사용자 파일 우선: devenv가 쓴 뒤 사용자가 고친 파일은 충돌로 보고한다. 기록 없이 이미 있던 파일도 충돌이다. `/devenv:setup`에서 「기본 묶음으로 바꾸기」를 고를 때만 덮어쓴다. devenv가 놓은 뒤 사용자가 지운 파일은 `user-removed`로 보고하고 되살리지 않는다. `/devenv:setup`에서 다시 고르면 놓는다.
- 놓인 파일은 플러그인으로만 바꾼다: 설치 기록 `~/.claude/state/devenv-baseline.json`의 `files` 맵에 적힌 파일이나 플러그인 `baseline/files/`에 든 파일(`/devenv:setup`이 놓는 에이전트 정의·규칙·명령·스크립트)을 쓰거나 지우는 Write·Edit·Bash 호출, 그리고 `~/.claude/CLAUDE.md`의 블록을 바꾸는 호출은 Agent 게이트가 켜져 있든 꺼져 있든 메인 세션과 서브에이전트 모두에서 거부한다(카운터 `guard` 18). 블록을 그대로 두는 Write·Edit는 통과하고 `~/.claude/CLAUDE.md`를 대상으로 삼는 Bash 명령은 통째로 거부한다. 호출 때 거부하는 것은 Write·Edit와 증거 가드가 정확히 읽는 Bash 목표이고(「훅이 막지 못하는 것」 참고), 그 밖의 방법으로 바꾼 것은 메인 세션의 턴 종료에 설치 기록과 견주어 다른 동안 턴마다 한 번 막는다(「증거 보호」 참고). 다음 두 경우는 세션 봉인과 견주어 바뀔 때마다 한 번만 막는다. 기록 없이 묶음에만 있는 이름은 지운 것과 묶음 내용으로 되돌린 것을 변경으로 보지 않는다(묶음 에이전트 정의와 엔진 진입 스크립트는 예외). 사용자가 `## baseline-skip`에 적은 설치 기록의 파일은 지운 것과 설치 기록의 내용으로 되돌린 것까지 세션 중의 모든 변경을 센다. 놓인 파일은 플러그인의 `baseline/files/`에서 고쳐 `/devenv:setup`으로 놓고, 지우려면 세션 밖에서 한다. 고쳐 둔 놓인 파일(`/devenv:setup`의 「Keep mine」)을 `## baseline-skip`에 적지 않으면, `/devenv:setup`이 묶음 판을 다시 놓거나 사용자가 그 파일을 적기 전까지 메인 세션의 턴 종료를 매 턴 막는다(아래 「파일 빼기」 참고).
- 블록 대체: 쓸 때마다 저장된 선택으로 블록 전체를 다시 만든다. 블록 안을 손으로 고친 줄은 덮인다(백업에 남는다). 묶음에서 빠진 항목은 1줄로 알리고 뺀다. 묶음에 새로 생긴 항목은 자동으로 고르지 않는다. 손으로 지운 블록은 저장된 선택으로 다시 만든다. 블록을 아주 없애려면 `/devenv:setup`에서 항목을 하나도 고르지 않는다.
- 블록 밖 줄: 사용자가 `/devenv:setup`에서 고른 줄만 지운다. 고른 항목과 뜻이 같은 줄이 후보다.
- 파일 빼기: 사용자가 `~/.claude/devenv.local.md`를 직접 열어 `## baseline-skip` 절에 `- file: <~/.claude 아래 경로>`를 적는다. 이 절은 사용자가 손으로만 고친다. 세션이 이 절을 바꾸는 Write·Edit·Bash 호출은 거부하고, 세션이 열린 동안 사용자가 고치면 그 턴 종료를 한 번 막는다(`section changed`). 이 절을 지키는 판을 설치할 때 이미 이 절이 있었다면, 그때 열려 있던 세션도 한 번 막힐 수 있다. 적어 두면 setup과 갱신이 그 파일을 그대로 두고, 설치 기록과 다르다는 이유만으로는 턴 종료를 막지 않는다. 설치 기록에 있는 파일을 적었을 때, 그 파일이 세션 중에 바뀌거나 지워지거나 새로 생기면 새 내용이 무엇이든(설치 기록의 내용이어도) 그 턴 종료를 한 번 막고, 검사가 새 봉인을 쓴 뒤에는 새 내용을 기준으로 견준다. 이 목록은 `~/.claude/CLAUDE.md`의 devenv 블록, 다른 증거 파일, 위의 호출 때 거부에는 아무 영향이 없다. 봉인이 없는 정지에서는 적은 파일도 적지 않은 것처럼 설치 기록과 견준다. `devenv.local.md`를 읽을 수 없으면 설치 기록과도 지난 대조와도 견주고, 어느 쪽과든 다르면 막는다. 견주지 않는 턴(컨텍스트 block 수준 이상·사용자 중단·컨텍스트 한도 종료)에 바뀐 것과 마지막 턴 끝 뒤에 바뀐 것은 그 세션이 이어지지 않으면 알리지 않고, 다음 세션은 바뀐 내용을 기준으로 시작한다.
- `~/.claude/devenv.local.md`는 사용자 설정 파일이다. 없을 때만 한 번 놓고 그 뒤로는 사용자에게 맡긴다. 해시로 추적하지 않고, 덮어쓰지 않고, 충돌로 세지 않는다(dry-run에는 `kept-user-file`로 나온다). 그래서 이 파일에 적은 절이 갱신을 멈추지 않는다.
- 백업: 파일을 덮어쓰기 전에 `~/.claude/backups/devenv-baseline/<UTC 시각>/`에 복사한다. 백업이 실패하면 아무것도 쓰지 않는다. 쓰기가 실패하면 그 실행이 바꾼 것을 되돌린다. 읽기 전용 파일과 다른 하드 링크가 있는 파일은 거부하고 아무것도 쓰지 않는다.
- 옮긴 설정 폴더: `CLAUDE_CONFIG_DIR`이 있는 절대 폴더를 가리키고 그 폴더가 `~/.claude`가 아니면, `/devenv:setup`이 고른 묶음의 `agents/` · `rules/` · `commands/` 파일과 CLAUDE.md 블록의 복사본을 그 폴더에도 놓는다. 그 환경의 Claude Code가 고정 종류를 목록에서 보고 규칙을 읽게 하려는 것이다. 복사본은 `~/.claude` 배치가 끝난 뒤의 따로 된 단계다. 복사본에 문제가 있어도 `~/.claude`의 파일 · 판 · 백업은 멈추거나 거부되거나 되돌려지지 않는다. 복사본은 파일마다 따로 시도한다. 사용자가 고쳤거나 기록 없이 있던 파일, 링크, 읽을 수 없거나 보통 파일이 아닌 것, 표지가 깨졌거나 블록을 고친 설정 폴더의 CLAUDE.md, 쓰기 실패는 그대로 두고 `copy-note:` 한 줄을 낸다(setup은 복사본을 덮지 않고, `--take` · `--take-all`은 `~/.claude`에만 걸린다. 다시 묶음을 따르게 하려면 `~/.claude`의 파일을 그 위에 복사한다). 덮는 복사본은 먼저 백업한다. 폴더와 해시는 `~/.claude/state/devenv-baseline.json`에 적는다. setup은 상대 값을 받지 않는다(핸드오프 스크립트는 현재 폴더 기준으로 받는다). 링크도 받지 않는다. 복사본을 놓을 수 없는 값이면 `copy-note:` 한 줄을 낸다. 변수는 적용만 읽는다(`--home`이면 읽지 않는다). SessionStart 갱신 · dry-run · doctor는 기록된 폴더를 쓰고, doctor는 없거나 어긋나거나 묶음보다 옛 복사본과 건너뛴 복사본마다 한 줄씩, 기록된 폴더가 없어졌으면 한 줄(폴더를 되살리거나 `/devenv:setup`을 돌리면 setup이 기록을 거둔다), 복사본이나 블록이 남은 이전 폴더(지우지 않는다)도 한 줄로 경고한다. SessionStart 알림은 복사본 문제 수를 말한다. 엔진 · 스크립트 · 상태 · Agent 게이트는 `~/.claude`에 그대로 있다. 게이트는 `~/.claude/agents/`의 정의만 보므로 설정 폴더에만 둔 정의는 게이트에 정의 없음으로 보인다. 이 기능이 생기기 전에 setup한 환경은 `/devenv:setup`을 한 번 다시 돌린다.
- `rules/main-session-scope.md`는 강한 기본값이다. 설치하면 메인 세션이 파일을 직접 읽고 고치지 않고 서브에이전트에 위임한다. 메인 세션이 직접 일하게 하려면 `## baseline-skip`에 적는다.
- `rules/context-stop-handoff.md`는 devenv의 Stop 훅이 컨텍스트 사용량 때문에 턴 종료를 막을 때 할 일을 세션에 알린다(「컨텍스트 정지 훅」 참고).
- 아직 없는 경로: 다음 버전에서 묶음이 뺀 파일은 그대로 남는다. 플러그인을 제거해도 놓인 파일과 블록은 남는다. 직접 지우고, 이전 내용은 백업 폴더에서 찾는다.

### 교차 비판
교차 비판(cross critic)은 다른 도구나 모델로 계획을 한 번 더 검토하는 레인이다. `/devenv:cycle`의 비판 레인 옆에서 돈다. 부를지는 `external-critic` 재정의 지점이 정한다(기본은 끔). 이 지점은 사용자 층과 프로젝트 층 모두에 쓸 수 있고, 둘 다 쓰면 프로젝트 층이 이긴다. 두 이름은 한 일을 나눠 맡는다. `external-critic`은 레인을 켜고 부르기 전에 통과할 명령을 적는다. `cross-critic`은 도구·모델·effort를 담는다.

무엇을 쓸지는 사용자가 고른다. 한 번 묻고 `~/.claude/devenv.local.md`의 `## cross-critic` 절에 남긴다(사용자 층 전용).

- 묻는 때: `/devenv:setup` Step 1의 넷째 질문에서 묻고 Step 6에서 저장한다. 유효한 선택이 없는 채로 cycle이 교차 비판을 처음 부를 때도 묻는다. setup은 `cross_critic.py recommend`가 내는 줄(`/devenv:cross-verify`의 엔진 기본값)을 보여 주고 사용자가 고른다. Codex는 `astra`(Codex의 목록에 있는 가장 새 astra, 아래 참고)에 effort `medium`(권장) 또는 `high`, Claude 모델은 교차 비판으로 고를 때와 대신 쓸 때 모두 `opus`에 `xhigh`다. 사용자가 말하지 않은 값은 채우지 않고 묻는다. 답은 `## cross-critic`에만 저장된다. `/devenv:cross-verify`는 `## cross-verify`를 읽으므로 Codex effort는 `medium`에서 시작하고, 게이트·훅·상태 전이를 다루면 스킬의 사다리가 한 칸 올린다. 고정하려면 그 절에 `codex-effort`를 손으로 쓴다.
- 선택지:
  - `provider: codex`: Codex 모델과 effort를 적는다. 한도 확인이 실패할 때 쓸 Claude `fallback-model`과 `fallback-effort`도 적는다. 그때 레인을 두지 않으려면 `fallback-model: none`을 적는다.
  - `provider: claude`: 모델 별칭과 effort를 적는다. effort는 `low`·`medium`·`high`·`xhigh`·`max` 가운데 하나다.
  - `provider: none`: 교차 비판을 쓰지 않는다.
- Codex 모델 이름 `astra`는 계열 이름이다. 파일에는 적은 그대로 남고, 뜻은 Codex가 가진 모델 목록(`CODEX_HOME`의 `models_cache.json`, 없으면 `~/.codex`의 것)에 있는 가장 새 astra 판이다.
  - 쓰는 자리: `## cross-critic`의 `model:`, `## cross-verify`의 `codex-models:`, 호출의 `--codex-model`(풀린 판이 후보에 있을 때). `codex-models`가 없으면 `/devenv:cross-verify`도 이 이름을 쓴다.
  - 실행기나 Codex에 넘길 이름은 `astra`가 아니라 `cross_verify.py resolve` 또는 `cross_critic.py get`이 낸 판이다.
  - 목록에 보이는(`visibility`가 `list`) `…-<판>-astra` 항목만 보고, 판은 숫자로 견준다.
  - 목록에서 고르지 못하면(파일이 없거나 읽을 수 없거나 맞는 항목이 없으면) 엔진의 대체값인 astra 6.3 판을 쓰고 `WARNING:` 한 줄을 낸다.
  - 정확한 모델 이름으로 저장한 선택은 그 모델을 그대로 쓴다. 새 판을 따라가려면 그 줄을 `astra`로 바꾼다.
  - 한계: 목록은 Codex가 마지막으로 받아 둔 것이고 Codex가 문서로 약속한 파일이 아니다. 끊긴 실행을 나중에 이어 가면 그때의 최신 판을 쓴다.
- `scripts/cross_critic.py`의 명령은 다섯 가지다.
  - `get`: 한 줄을 낸다. 선택이 있으면 `provider=…`(exit 0)이다. 없거나 잘못됐으면 `unset: ask the user` 또는 `invalid: <reason>; ask the user`(exit 3)이다. 저장된 `astra`는 고른 판의 이름으로 낸다.
  - `set`: 값을 검사한 뒤 절을 쓴다(`astra`는 `astra`로 쓴다). 파일의 다른 줄은 그대로 둔다.
  - `detect`: PATH만 찾아 `codex=found` 또는 `codex=missing`을 낸다.
  - `recommend`: `/devenv:cross-verify`의 엔진 기본값에서 읽은 레인별 권장 모델과 effort를 내고(Codex 모델은 `astra`), 아무것도 쓰지 않는다.
  - `check`: 한도 확인 스크립트를 실행한다.
- 한도 확인 스크립트(`~/.claude/scripts/codex_quota.py`)는 `codex app-server`를 한 번 띄운다. `initialize`·`initialized`·`account/rateLimits/read`만 보낸다. 모델 턴을 보내지 않으므로 토큰을 쓰지 않는다.
- 종료 코드: 0은 모든 창이 100% 미만이고 한도 도달 표시가 없다는 뜻이다. 이때 호출할 수 있다. 2는 그 밖 전부다.
  - 한도 없음·Codex 없음·로그인 안 됨·20초 무응답·읽을 수 없는 응답이 모두 2다(fail-closed).
  - 사유는 stderr 한 줄이다.
  - exit 0일 때만 Codex를 부르고 재시도하지 않는다.
- 가림: `--json` 출력과 `--save <경로>` 파일은 다섯 키를 깊이와 관계없이 가린다. 키는 `accountId`·`email`·`token`·`accessToken`·`refreshToken`이다. `planType`·`credits.balance`와 다른 값은 Codex가 보낸 그대로 둔다. 리셋 시각은 시스템 로컬 시간대와 UTC 오프셋으로 적는다.
- 한계: 이 스크립트가 읽는 메서드는 Codex 문서에 없다. Codex CLI가 바뀌면 확인이 깨질 수 있다. 그러면 exit 2가 나고 대체 레인으로 넘어간다. devenv는 Codex를 직접 부르지 않는다. 부르는 명령은 프로젝트가 정한다.

### 교차 검증의 작업 폴더 밖 읽기
`/devenv:cross-verify`는 codex 검토자에게 그 실행의 파일만 든 작업 폴더를 준다. `~/.claude/devenv.local.md`의 `## cross-verify`에 적는 `codex-reads`는 그 폴더 밖에서 검토자가 읽어도 되는 파일의 목록이다(사용자 층만 읽고, 프로젝트 파일의 같은 절은 읽지 않는다).

- 엔진 기본값은 빈 목록이다(`scripts/cross_verify.py`의 `CODEX_READS_DEFAULT`). 작업 폴더 밖 읽기는 하나도 인정하지 않는다. 값을 적으면 기본값을 통째로 바꾸고, `none`은 빈 목록이다. 이 줄은 사용자가 편집기로 직접 적는다. 목록이 인정한 파일은 작업 폴더의 파일이 받는 검색을 거치지 않고 이 컴퓨터 밖으로 나가기 때문이다. 이 절을 쓰는 도구 호출은 훅이 거부한다(「훅이 막지 못하는 것」 참고).
- 문법: `none`, 또는 쉼표로 나눈 무늬 1~10개(예: `~/.codex/skills/*/SKILL.md`). 무늬는 `~/`로 시작하고, `~/` 뒤 첫 마디에는 글롭이 없고, 마디가 셋 이상이며, `..`·빈 마디·`**`가 없다. `*`는 한 마디 안에서만 맞는다. 틀린 값이면 `scripts/cross_verify.py resolve`가 exit 3(`invalid: codex-reads: ...`)으로 멈춘다.
- 무늬가 맞아도 출력 폴더 안, `~/.claude/` 아래, `<stem>-xv-`로 시작하는 이름, 홈 폴더 아래 도구의 세션 폴더와 보관 세션 폴더에는 효력이 없다(소문자로 바꿔 비교한다).
- 아직 쓰이지 않는다: `resolve`는 문법만 보고, 판정 함수 `judge_command_text`는 스크립트에 있지만 스킬의 어느 명령도 아직 부르지 않는다. 그 명령이 뒤 변경에서 들어오기 전까지 이 키는 아무것도 인정하지 않는다.

## 서브에이전트와 지침
기본 묶음의 tier 에이전트 정의 10개는 `omitClaudeMd: true`를 둔다. 이 타입의 서브에이전트는 지침 파일 없이 시작하고, 작업에 필요한 것만 받는다.

- 빠지는 것: 사용자의 `~/.claude/CLAUDE.md`, 프로젝트의 `CLAUDE.md`와 `CLAUDE.local.md`, 경로 한정이 없는 사용자 규칙 파일. 경로 한정 규칙 파일과 managed 정책 파일은 그대로 로드된다.
- 대신 받는 것: 정의 안의 `## Worker rules` 절과 발주문. 발주문에는 작업에 필요한 프로젝트 사실(경로·결정·형식·금지 사항)을 다 적는다.
- 검수·판정 정의는 발주문에 `Verdict file: <path>` 줄이 있을 때만 판정문 전체를 그 파일에 쓴다. 발주문의 다른 곳에 있는 경로(메인이 반환을 저장할 곳 등)는 촉발하지 않는다. 그 줄이 있으면 반환은 첫 줄들과 경로만 담고 그 뒤에 맺음 줄 두 줄을 두며, 없으면 반환에 지적을 담는다. 파일은 그 경로로 가는 heredoc Bash 명령 하나로 쓰고, 이 정의들은 `review record`를 실행하지 않는다(판정문은 메인이 기록한다). 검수 정의가 쓴 본문의 백틱·스크립트 이름·인용한 엔진 경로는 명령이 아니라 글이다. 다른 타입이 쓴 본문은 `~/.claude/` 같은 보호 대상을 함께 적으면 적힌 대로 판정한다. 훅이 heredoc을 거부하면 판정문 전체를 반환의 `--- verdict ---` 줄과 `--- end ---` 줄 사이에 싣고, 메인이 그 원문을 파일로 쓴다. `Verdict file:`의 key가 `-structure`로 끝나는 레인은 `review record`의 `next:` 줄이 내는 발주 글대로(이 정의들보다 앞선다) 그 파일을 쓰지 않고 판정문 전체를 마지막 메시지로 돌려주며, 메인이 `review record --from-file`로 기록한다(그때 판정문 파일이 아직 없어야 한다). 읽기 전용 탐색 정의는 파일을 쓰는 도구가 없어 파일을 쓰지 않으며 반환이 답 전부다. 정의 10개는 모두 반환의 맨 끝을 영어 고정 라벨 두 줄(`Key decision and why:`·`Order wrong or better way:`)로 맺으라고 작업자에게 지시한다. 발주문이 끝줄로 고정한 줄(경로 등)은 이 두 줄 앞에 둔다. 발주문이 같은 뜻의 줄을 요구하면 그 줄이 맺음 줄이다.
- 어느 작업자든 지켜야 하는 규칙은 `devenv.local.md`의 `## worker-rules` 절에 둔다. 사용자 층과 프로젝트 층 어느 쪽에든, 둘 다에도 둘 수 있다. SubagentStart 훅 `scripts/hook_subagent_start.py`가 서브에이전트의 첫 프롬프트 앞에 넣는다.
- 주입문은 `User layer (takes precedence):`와 `Project layer:`로 층을 나눈다. 그 앞에 「발주문과 에이전트 정의가 먼저이고, 프로젝트 층 줄은 사용자 층 줄이나 정의의 규칙을 취소하지 못한다」는 줄을 둔다.
- 절은 다음 `## ` 제목까지라서, 그 안의 `# ` 제목도 함께 들어간다.
- 프로젝트 층은 저장소에 커밋될 수 있고 모델이 고칠 수 있다. 신뢰하지 않는 저장소에서는 이 주입이 프롬프트 주입 경로가 된다. 끄려면 사용자 층의 `## worker-rules` 절에 `project: off`를 적는다. 이 스위치는 사용자 층에서만 읽는다.
- 이어 붙인 규칙은 4000자까지다. 넘으면 아무것도 넣지 않는다(잘린 규칙은 반쪽 규칙이다). 훅은 stderr에 1줄을 내고, doctor의 `worker-rules` 줄이 경고한다.
- 프로젝트 층은 모델이 고칠 수 있는 파일이다. 여기에는 지침만 두고, 강제는 훅과 검사기로 한다.

```
## worker-rules
- Run Python through uv, never a bare python3.
- Never write the word "simply" in a document.
```

- 적용되지 않는 것: 내장 타입과 플러그인이 정의한 타입은 지침 파일을 그대로 로드하고, 훅도 타입 이름으로는 아무것도 넣지 않는다. 훅은 에이전트 type이 프로젝트나 사용자 에이전트 정의의 이름이고 그 정의에 `omitClaudeMd: true`가 있는 서브에이전트에 동작하고, `name`을 붙여 띄운 레인에도 동작한다. Claude Code가 그 이름을 레인의 에이전트 type으로 알리고, Agent 게이트가 켜진 곳은 model과 effort를 고정한 타입에만 고정값을 담은 `<task>-<model>-<effort>` 이름을 허용하므로, 그 모양의 이름으로 뜬 레인은 `omitClaudeMd: true`가 있는 그 정의가 같은 model·effort를 고정했을 때 레인이 도는 타입과 관계없이 규칙을 받는다. 게이트가 허용하는 이름이어도 받지 못하는 경우가 둘 있다. 프로젝트 정의가 놓인 tier를 다른 고정값으로 가린 경우(게이트는 놓인 고정값의 이름을 요구한다)와 강제 모델 변수 `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`가 켜진 경우(게이트는 이름에 강제 모델을 요구한다)다. frontmatter를 읽을 수 없는 정의는 `name:` 줄이 아니라 파일 이름으로 맞춘다. 그래서 그 줄의 이름으로 뜬 타입은 둘이 다르면 규칙을 받지 못한다. 프로젝트 정의는 훅의 작업 디렉터리에서 git 최상위까지 찾으므로, 연결된 작업 트리는 `.claude/agents`가 추적될 때만 정의를 본다. 프로젝트 규칙 파일과 다르다. Agent 게이트가 꺼진 곳은 이름 모양을 따지지 않는다. 거기서는 이름이 우연히 그 모양이고 같은 값을 고정한 정의가 있을 때만 레인이 규칙을 받고, 다른 이름은 받지 않는다. 에이전트를 메인 세션으로 돌리면(`--agent`) `omitClaudeMd`는 무시된다. in-process 팀원이 이 설정을 따르는지는 확인하지 못했다.

## 작업 순서
기본 묶음 규칙 `rules/parallel-first-main-role.md`가 여러 요청이 열려 있을 때 메인 세션이 일을 고르는 순서를 정한다.

- 기본은 요청받은 순서대로 시작한다. 자리가 비면 요청 순서에서 가장 앞이면서 막는 것이 없는 작업을 채운다.
- 연관된 작업은 뿌리부터 한다.
  - 의존(B가 A의 결과를 쓴다): A가 먼저다.
  - 충돌(같은 파일·클론·브랜치): 순서대로 하나씩 돌린다.
  - 같은 원인: 원인을 푸는 작업을 먼저 세운다.
- 사용자 답을 기다리는 작업은 건너뛰고, 뒤 작업을 막지 않는다.
- 실행 중인 작업은 끊지 않는다. 더 앞서야 할 작업이 오면 실행 중 작업은 지금 단계를 끝내고 다음 단계를 시작하지 않는다.
- 순서를 바꿨으면 남은 작업 표에 이유를 1줄 적는다. 데이터 유실·비밀 유출·프로덕션 장애 가능성은 어떤 순서보다 앞이다.
- 남은 작업 표의 행 하나는 발주 하나다. 표는 `devenv_engine.py lanes table`의 출력이고, 손으로 옮겨 적지 않는다(「레인 장부」 참고).
- 대기 행은 차단 사유를 근거와 함께 적는다. 근거는 다섯 가지 가운데 하나다.
  - 기다리는 실행 중 레인의 이름
  - 그 레인과 겹치는 파일
  - 답을 기다리는 사용자 질문
  - 동시 실행 상한
  - 기계로 확인할 수 없는 외부 사유. 이때는 무엇을 기다리는지 문장으로 적는다.
- 메인 세션의 처리량이나 바쁨은 차단 사유가 아니다. 근거를 적을 수 없는 대기 행은 띄운다.
- 장부에 올린 부분은 Stop 훅이 강제한다(「턴 종료 레인 검사」 참고).
- `## project-off`가 레인 검사를 끈 저장소에서는 그 저장소의 장부가 남은 작업 표를 맡는다(레인 장부가 아니다).

`devenv.local.md`의 `## priority` 절은 등급을 더한다. 위에 적은 것이 높은 등급이다. 프로젝트 층의 절이 있으면 사용자 층 절을 통째로 이긴다. 같은 등급 안에서는 기본 순서를 따른다.

```
## priority
1. developer-release: what ships to developers and issues they reported
2. tooling: the improvement tools
```

- 한 줄은 `N. <id>: <설명>`이다. id는 영문 소문자·숫자·`-`이고 40자 이하다.
- 잘못된 줄, 중복 id, 빈 설명은 경고하고 버린다. 등급은 9개까지이고, 2,000자를 넘는 절은 쓰지 않는다.
- `rules_layer.py priority <dir> [--home <dir>]`가 적용 층과 등급을 출력한다. 절이 없으면 `none`이다.
- 절이 적용되면 SessionStart 훅이 세션 컨텍스트에 블록 하나를 넣고, doctor의 `priority` 줄이 보여 준다.
- 순서는 안전장치가 아니다. 모델이 고칠 수 있는 프로젝트 층이 정해도 된다. 이 규칙은 메인이 따르는 규약이고 훅이 강제하지 않는다.

## 훅이 강제하는 것
`hook_read.py`의 큰 Read 거부와 보고 턴 거부, Bash 출력 교체, 서브에이전트가 쓴 글의 핵심, 회신 길이 게이트, 할 일 게이트, 프롬프트 메모는 lean 모드가 켜진 프로젝트나 세션에서만 동작한다. 나머지는 lean 모드와 관계없다: `hook_read.py`의 그 밖의 거부(lean 끄기 보호와 증거 보호 포함), Agent 게이트의 거부와 통과(호출문 길이 안내만 lean 모드가 켜진 곳에서 붙는다. 「발주문 검사」 참고), Stop 훅(「컨텍스트 정지 훅」 참고), SubagentStart 훅, 서브에이전트 회신 저장, SessionStart의 묶음 갱신과 알림. lean 모드는 기본으로 켜져 있다. git 저장소 안이든 밖이든 모든 프로젝트와 폴더에서 켜져 있고, 사용자가 `/devenv:lean-off`로 끈 프로젝트만 꺼진다. 그 끔은 상태 파일에 `on: false`로 기록된다. `/devenv:lean`은 이 프로젝트와 그 안의 모든 폴더에 모든 세션에서 다시 켠다. `/devenv:lean session`은 이 세션에만 켠다. `/devenv:lean status`는 상태만 알리고 켜지 않는다. 꺼진 프로젝트의 위 폴더에서 연 세션은 따로 된 프로젝트라 켜진 채다. 예: 홈 폴더, 바깥 저장소.

| 훅 | 이벤트 | lean 모드가 켜져 있을 때 |
|---|---|---|
| `hook_read.py` | PreToolUse(Read, Write, Edit, Bash) | 32 KiB 또는 400줄을 넘는 텍스트 파일의 Read는 기준 안의 줄 범위를 지정하지 않으면 거부한다. 기준은 줄 수와 고른 줄의 바이트 수로 잰다. 보고 턴에는 `/devenv:resume-handoff` 읽기 계획 밖의 메인 스레드 Read를 거부한다(「전체 응답 키워드」 참고). lean 상태 파일의 Write·Edit와 상태 도구의 `lean off`를 실행하는 Bash 명령도 거부한다(「훅이 막지 못하는 것」 참고). lean 모드와 관계없이 서브에이전트까지, 세션 전사·검토 면제 파일·검토 회차 장부와 보관본·레인 장부 폴더를 바꾸는 호출과 서브에이전트의 장부 변경·회차 기록은 언제나 거부한다(「증거 보호」 참고). 또 ~/.claude 아래 기본 묶음이 놓은 파일과 ~/.claude/CLAUDE.md의 devenv 블록을 바꾸는 호출도 거부한다(「기본 묶음」 참고) |
| `hook_bash.py` | PostToolUse(Bash, Read) | 16 KiB 또는 200줄을 넘는 Bash 출력을 앞 40줄과 전체 출력 파일 경로로 바꾼다. 서브에이전트가 쓴 글을 통째로 열어 30줄이나 2,500자를 넘으면 줄 번호가 든 핵심으로 바꾸고, 그 일부를 열면 100줄이나 6,000자에서 자른다. 그런 글을 다른 명령과 묶어 연 Bash 출력이 4,000자를 넘으면 처음과 끝만 싣는다(「서브에이전트가 쓴 글」 참고) |
| `hook_return.py` | SubagentStop, PreToolUse(SubagentHandback) | 모든 프로젝트에서 lean 모드가 켜져 있든 꺼져 있든 서브에이전트 반환을 저장한다. lean 모드가 켜져 있을 때만 층 한도 `return_lines`와 `return_chars`(기본 30줄과 2,500자)를 넘거나 확인 방법 표기가 없는 반환과, 핵심 반환 규칙이 있는 타입이 SubagentStop에서 낸 가리킴도 상대 넘김 턴의 것도 아닌 반환 가운데 저장됐고 1,200자를 넘는 것과, 가리킴 규칙이 있는 타입이 `return file:` 줄을 달고 낸 반환 가운데 8줄이나 1,200자(층 한도가 더 작으면 그 값)를 넘거나 비어 있지 않은 파일을 가리키지 않는 것을 한 번 돌려보내 다시 쓰게 한다 |
| `hook_session_start.py` | SessionStart | lean 모드가 켜져 있음을 세션에 알리고, 시작 로드가 48 KiB를 넘으면 보고한다. 프로젝트에 항목이 없는 동안(기본 켜짐)은 한도 값과 `/devenv:lean-off`를 담은 `lean-mode: on (default)` 알림이 되고, 사용자에게도 보인다 |
| `hook_prompt.py` | UserPromptSubmit | 사용자 메시지에 전체 응답 키워드나 보고 구절이 있거나 질문이면 그 턴에 안내를 넣는다. 보고 구절이면 그 턴을 보고 턴으로 표시한다(「전체 응답 키워드」 참고). 사용자가 전문을 달라고 한 턴도 표시한다(「서브에이전트가 쓴 글」 참고) |
| `hook_context.py` | Stop | lean 모드와 관계없다. 컨텍스트 정지(「컨텍스트 정지 훅」 참고)와 레인 검사(「턴 종료 레인 검사」 참고)를 하고, 메인 스레드의 턴이 끝나면 보고 턴 표지를 지운다 |
| `hook_subagent_start.py` | SubagentStart | lean 모드와 관계없다. 정의에 `omitClaudeMd: true`가 있는 서브에이전트에 `## worker-rules`를 넘기고(「서브에이전트와 지침」 참고), 레인 표지 1줄을 남긴다. 둘 다 그 서브에이전트의 SubagentStart마다 일어나며 재개와 팀원에게 보낸 메시지도 포함한다 |
| `hook_agent.py` | PreToolUse(Agent, Task) | 거부와 통과는 lean 모드와 관계없고, 800자를 넘는 호출문의 길이 안내만 lean 모드가 켜진 곳에서 붙는다(「발주문 검사」 참고). 위임 구조 묶음을 설치한 곳에서 다음 서브에이전트 호출을 거부한다: `model`·`effort`가 없거나 정의가 고정한 값과 다른 호출, 규칙을 어긴 이름이나 fork, 판정문이 기록되지 않았거나 회차 상한을 넘었는데 면제가 없는 검토 호출(이때 `exempt-check`를 실행한다), `## dispatch-check` 명령이 실패한 발주문, 판정할 수 없는 호출(「Agent 게이트」 참고) |
| `hook_usage.py` | UserPromptExpansion, PreToolUse(Skill) | lean 모드와 관계없고, 아무것도 막거나 바꾸지 않는다. 개발자 모드가 켜져 있는 동안 devenv 스킬이 불릴 때마다 사용 기록 1줄을 남긴다(「개발자 모드와 실행 기록」 참고) |
| `hook_tasks.py` | PreToolUse(TaskCreate, TaskUpdate) | 할 일 제목이 80자를 넘는 호출을 거부한다. 80자는 바꿀 수 없는 값이다. 메인 스레드와 서브에이전트에 똑같이 걸고, 다른 칸이 함께 있어도 거부한다. 할 일 알림이 나갈 때마다 제목이 모델에 다시 실리기 때문이다. 거부된 호출은 아무것도 저장하지 않고, 제목만 80자 이하로 바꾼 같은 호출은 통과한다(글자 수는 잘못 세기 쉬우니 여유를 두고 줄인다). 다만 찬 목록에 더하는 새 할 일은 아래의 줄 수도 맞아야 한다. 거부 글이 그 호출을 다시 보내는 방법을 알린다(줄인 제목, 잘라 낸 글은 설명 끝에). 훅은 글을 옮기지 않고, 옮기는 것은 호출을 다시 보내는 쪽이다. 할 일 목록이 이미 12줄 이상이면 메인 스레드의 `TaskCreate`도 거부한다. 끝난 줄도 센다. 이 수는 `## lean-limits`의 `task_rows`이고 48까지 올릴 수 있다. 할 일 알림이 나갈 때마다 모든 줄이 모델에 다시 실리기 때문이다. 자기 세션을 가진 팀원은 줄 수로 거부하지 않고(그 전사 기록에 팀과 팀원의 이름이 있다), 긴 제목은 팀원에게도 거부한다. 줄 수는 메인 전사에서 마지막 할 일 알림과 그 뒤에 성공한 할 일 호출로 센다. 거부 글이 끝난 줄의 번호와 빼야 할 줄 수를 알린다. 줄을 빼는 호출의 답이 온 뒤 새 메시지에서 같은 호출을 다시 보내면 통과한다. 80자를 넘는 제목의 새 할 일은 줄 수를 세지 않고 제목만으로 거부한다. 줄 수는 제목을 줄여 다시 보낼 때 센다. 훅은 할 일을 지우거나 고치지 않고, `TaskUpdate`는 줄 수 때문에 거부하지 않는다. 할 일 목록으로 팀을 돌리는 프로젝트는 `task_rows`를 올린다 |

- Read와 Bash 훅은 메인 스레드에만 건다. 서브에이전트는 맡은 일에 필요한 것을 그대로 읽는다.
- 바이너리 파일과 `~/.claude/handoffs/` 아래 파일은 거부하지 않는다. 다른 큰 파일의 줄 범위는 400줄 이하이고 고른 줄이 32 KiB 이하일 때만 통과한다.
- 기준값은 규칙 층의 `## lean-limits` 절에서 온다(「규칙 층」 참고).
- 읽을 수 없는 lean 상태 파일은 `unknown`이고 off가 아니다. Read·Bash·회신 길이·할 일·프롬프트 훅은 켜짐처럼 판정하고 보이는 경고를 낸다(프롬프트 훅은 stderr 한 줄). 그래서 파일을 깨도 한도가 풀리지 않는다.
- 입력이 잘못되거나 내부 오류가 나면 훅은 exit 1로 끝난다. Claude Code는 이를 비차단 훅 오류로 보여 준다. `hook_usage.py`만 예외다. 언제나 아무것도 찍지 않고 exit 0으로 끝난다.

### 서브에이전트가 쓴 글
lean 모드가 켜져 있으면 메인 세션은 서브에이전트가 쓴 글을 전부가 아니라 핵심으로 받고, 필요한 줄만 연다.

| 메인 세션이 글을 여는 방법 | 받는 것 |
|---|---|
| 통째로: `offset`과 `limit`이 없는 Read, 또는 `cat <파일>` 하나뿐인 명령 | 30줄·2,500자까지는 원문. 넘으면 그 크기 안의 핵심 |
| 다른 명령과 묶어서: 그런 글의 이름이 든 그 밖의 Bash 명령(`cd … && cat`, 파이프, `sed -n`과 `ls`, 여러 파일) | stdout이 4,000자까지는 그대로. 넘으면 3,000자 안의 처음과 끝, 그리고 그 사이의 줄 번호와 전체 출력 저장본을 적은 한 줄 |
| 일부: `offset`이나 `limit`을 준 Read | 100줄·6,000자까지는 그 부분 그대로. 넘으면 앞부분과 다음 부분의 `offset` |
| 400줄이나 32 KiB를 넘는 글을 통째로 연 Read | 전처럼 거부한다. 거부 글은 여는 길로 시작한다. 핵심을 주는 `cat <파일>`이고, 28,000바이트를 넘으면 목차를 뽑는 `grep`과 글 끝의 범위다 |

- 서브에이전트가 쓴 글은 저장된 반환, 이름에 `-verdict`가 든 `.md` 파일, 교차 검증 실행기의 판정문(`<이름>-xv-codex-<n>.md`·
  `<이름>-xv-claude-<n>.md`), 오늘을 넣어 최근 14일 안에 어느 세션에서든 서브에이전트의 Write나 Edit가 바꾼 `.md`·`.txt` 파일이다.
- 다음은 언제나 전부 들어온다: git이 추적하는 파일, 다른 종류의 파일, `CLAUDE.md`·`CLAUDE.local.md`·`AGENTS.md`·`MEMORY.md`·
  `SKILL.md`·`requirements*.txt`, `.claude`나 `.devenv-handoff` 폴더 안의 파일(저장된 반환은 빼고). 링크로 열면 링크의 이름과
  폴더, 링크가 가리키는 파일의 이름과 폴더를 모두 본다. git이 2초 안에 답하지 않아도 전부 들어온다.
- 핵심은 뜻이 아니라 줄의 첫머리로 줄을 고르고, 파일의 순서대로 싣는다. 자리는 처음 세 글 줄과 끝 두 글 줄, 등급으로 시작하는 줄(`H1`·
  `- [M] …`·`| L2 |`, H·M·L의 순), 뒤에서부터 센 `C<n>` 행, 제목에 준다. 남은 자리에는 제목 바로 다음 줄을 넣는다.
- 싣는 줄은 모두 파일의 줄 번호로 시작한다(`line 17: …`). 긴 줄은 앞과 끝을 남기고, 그 사이에 빠진 글자 수를 적는다
  (`… [350 characters] …`). 이 표시가 없는 줄은 파일의 줄 그대로다.
- 끝줄은 싣지 않은 글 줄을 모두 번호로 댄다(`not shown: lines 7-10, 14 …`). 없으면 `not shown: no line`이다. 둘째 줄에는 그 줄을 여는 법
  둘이 있다. 일부를 여는 Read와 한 줄을 통째로 찍는 `sed` 명령이다.
- 그런 글을 `cat`으로 열었는데 stderr까지 합한 출력이 Bash의 일반 한도를 넘으면, stderr는 첫 10줄과 전체 출력 파일의 경로로 줄인다.
- 다른 명령과 묶어 연 셸 출력은 줄의 자리와 글자 수만 보고 줄인다. 처음(자리의 2/3)과 끝에서 온전한 줄을 싣고, 한쪽의 첫 줄이 들어가지
  않으면 위처럼 자른다. 사이의 한 줄(`[devenv] lines 21-52 of 60 not shown; full output: …`)은 저장본의 줄 번호를 대므로, 거기 적힌
  `offset`과 `limit`으로 Read 하면 빠진 곳이 열린다. stderr는 일반 한도에서와 같이 온다. 글은 명령에 든 `.md`·`.txt` 이름(앞의 8개)으로
  알아보고, 현재 폴더나 명령에 적힌 `cd` 폴더(앞의 3개)를 기준으로 찾는다. `python`이나 `uv`를 돌리는 명령은 전처럼 온다. 그래서 시험
  실행의 행은 빠지지 않는다.
- 글을 그대로 받으려면 그렇게 말한다: `full text`·`verbatim`·`전문 보여`·`전문을 보여`·`전문 그대로`·`원문 그대로`·`통째로 보여`.
  한국어 구절은 띄어쓰기가 달라도 맞고, 같은 문장 안에서 뒤 12자 안에 `지 마`·`지 말`·`지 않`이 오면 치지 않는다. 영어 구절은
  같은 문장 안에서 앞 20자 안에 `do not`·`don't`·`never`·`without`이 있으면 치지 않는다. 다음 메시지를 쓸 때까지, 길어야 60분 동안 일반
  한도만 적용한다(Read는 400줄이나 32 KiB, Bash는 200줄이나 16 KiB). 보고 턴의 Read는 보고 턴의 규칙을 따른다.
- 서브에이전트는 언제나 원문을 받는다.

### Agent 게이트
`hook_agent.py`는 서브에이전트 호출(`Agent` 도구와 옛 이름 `Task`)을 검사한다. `/devenv:setup`에서 위임 구조 묶음을 고른 설치에서만 동작한다. 그 선택은 `~/.claude/state/devenv-baseline.json`에서, 에이전트 정의가 속한 묶음은 묶음 manifest에서 실행 때 읽는다. 그 밖에서는 아무것도 하지 않는다. 거부와 통과는 lean 모드와 관계없고, 호출문 길이 안내(「발주문 검사」 참고)만 lean 모드가 켜진 곳에서 붙는다.

| 거부 | 사유에 보이는 것 |
|---|---|
| `model`이나 `effort`를 적지 않은 호출. `statusline-setup`과 `fork`는 이 줄과 고정값·이름 줄에서만 예외다. 검토 회차와 발주문 검사는 두 타입에도 적용한다. `subagent_type`이 없으면 `general-purpose`로 본다 | 빠진 인자와 타입 |
| 타입이 풀리는 정의(`agent-def`와 같은 방식)가 `model`이나 `effort`를 고정했는데 호출 값이 다름 | 고정값, 정의 경로, 호출 값 |
| 프롬프트에 `FORK_REASON: conversation-context` 줄이 없는 `fork` 호출 | 더할 줄 |
| `name`이 있는데 타입 정의가 `model`과 `effort`를 둘 다 고정하지 않은 호출(정의 없음, 하나만 고정, `model: inherit`). 이런 타입은 이름 없이 띄운다 | 이름과 타입 |
| `<task>-<model>-<effort>` 형식(소문자·숫자·하이픈 하나씩, 64자 이하)이 아니거나 model·effort 토큰이 고정값과 다른 `name` | 이름과 이름에 들어갈 값 |
| 프로젝트 층 `## naming`에 `description: required`가 있을 때, 정의가 `model`과 `effort`를 둘 다 고정한 타입을 `name` 없이(없거나 공백) 부르는 호출 가운데 `description`이 비었거나 공백뿐이거나 위 행의 이름 검사를 통과하지 못하는 호출(`CLAUDE_CODE_SUBAGENT_MODEL_FORCE`가 켜져 있으면 강제 모델의 토큰으로 대조하고, 켜져 있는데 `CLAUDE_CODE_SUBAGENT_MODEL`이 없으면 어떤 호출도 막지 않는다. 도는 모델이 `opus[1m]`이나 Bedrock id처럼 이름 토큰이 될 수 없을 때도 막지 않는다. 이때는 세션의 첫 그런 호출에서 `WARNING:` 한 줄로 그 모델과, description을 검사받는 길인 이름 토큰이 되는 모델 별칭을 알린다) | description의 무엇이 틀렸는지와 고치는 길: `name`을 넘기거나 description을 `<task>-<model>-<effort>`로 쓴다 |
| 정의에 `devenv-requires-line: <label>`이 있는 타입을 프롬프트 줄 `<label>: <번호>` 정확히 1개 없이 부른 호출. 기본 묶음은 상향 tier에 `Upgrade basis` 표지를 둔다 | 표지와 프롬프트에 있는 것 |
| 검토 호출(프롬프트 줄 `Verdict file: <경로>`)인데 그 경로의 판정문이 그 key로 기록되지 않았거나, 같은 key의 예약된 회차가 판정문을 쓰고 기록되지 않았거나, `## review-rounds` 상한을 넘었는데 그 회차의 면제가 없거나(상한에 닿은 회차가 H 1 이상이면 뒤따르는 확인 회차 1회는 넘은 것이 아니다), 같은 key의 앞 호출이 아직 실행 중임 | key, 회차, 실행할 명령(「검토 회차」 참고) |
| 프롬프트 줄 `Order file: <절대 경로>`가 있는 호출에서 `## dispatch-check` 명령이 0이 아닌 코드로 끝나거나 실행되지 못함 | 명령, 그 층, 종료 코드, 출력 앞 3줄(「발주문 검사」 참고) |
| 게이트가 `## dispatch-check` 명령을 읽는 호출(`Order file:` 줄이 있거나 그 줄을 요구하는 타입)인데, 프로젝트 층 파일에 `command:` 줄이 있고 그 파일이 사용자가 아니라 저장소에서 왔을 수 있음. 어느 층의 명령도 실행하지 않는다 | 파일, 사용자의 것으로 보지 않은 까닭, 사용자가 할 일. 명령의 글은 싣지 않는다(「발주문 검사」 참고) |
| 서브에이전트의 호출(입력에 `agent_id`가 있음)인데 프롬프트에 `Order file:` 줄이 있거나 그 줄을 요구하는 타입을 부르고, `## dispatch-check` 명령이 걸려 있음 | 발주는 메인 세션만 한다는 것 |
| 정의에 `devenv-requires-order-line: Order file`이 있는 타입을 프롬프트 줄 `Order file: <절대 경로>` 정확히 1개 없이 부른 호출. 호출 폴더에 `## dispatch-check` 명령이 걸려 있을 때만 해당한다. 기본 묶음은 구현 tier 셋에 이 키를 둔다 | 키와 프롬프트에 있는 것 |
| `Order file:` 줄의 값(감싼 백틱은 뺀다)에 대소문자와 관계없이 `-order.md`가 들어 있는데, 디스크에 있는 발주문 파일을 가리키지 않는 호출. 값을 경로로 풀어(`~`를 펴고, 상대 경로는 cwd 기준) 그 경로가 `-order.md`로 끝나고 읽을 수 있는 일반 파일(링크는 따라간다)이어야 하며, 링크를 따라간 경로의 이름마다 그 폴더의 나열에 적힌 그대로여야 한다(디스크가 분해형으로 둔 이름은 NFC로 맞춰 본다). 따옴표로 감싼 경로, 경로 앞에 붙은 글, 없는 파일, 디스크와 대소문자가 다른 이름은 거부하고, 공백이 든 경로는 받는다. 그런 줄은 모두 판정하고, 구조 관문·봉인·`## dispatch-check` 명령보다 먼저 본다. 명령이 있든 없든 같다. `-order.md`가 없는 값은 이 줄이 판정하지 않는다 | 그 줄과, 그 줄에는 발주문 파일의 경로만 이름마다 디스크에 적힌 그대로 적는다는 것 |
| git 저장소 안 폴더에서 부른 호출인데(`## dispatch-check` 명령이 있든 없든, 명령 뒤에 판정한다) `Order file:`이 records_root 영역 폴더에 바로 있는 발주문(`<records_root>/<영역>/<이름>-order.md`)을 가리키고 그 봉인 `<improve_root>/state/dispatch-seal/<이름>.json`이 없음. 다른 자리의 발주문과 records_root를 풀 수 없는 발주문은 판정하지 않는다 | 발주문, 봉인 경로, 먼저 돌릴 `dispatch order` 명령(`--dry-run`은 봉인하지 않는다) |
| 단위의 둘째 판정인데 타입이 프로젝트의 둘째 판정 레인(호출 폴더의 저장소에 대해 `devenv_engine.py second-judgment`가 내는 레인)이 아닌 호출: 라우팅 규칙이 적는 둘째 판정 에이전트 정의를 부른 호출, 또는 타입과 관계없이 `Verdict file:`이 key가 `-judge`로 끝나는 파일(`<name>-judge-verdict.md`와 그 회차 `.r<N>`, 또는 `<name>-judge.md`. key는 파일 이름에서 `.md`와 `-verdict` · `-verdict.r<N>`을 뺀 이름)을 가리키는 호출. 그 정의를 그런 줄 정확히 1개 없이 부른 호출. 그 명령이 레인을 내지 못하면(종료 3) 그런 호출은 모두 거부한다. 레인이 바깥 검토 도구 `cross-critic`이면 그런 호출은 타입과 관계없이 모두 거부하고, 교차 검증 실행기와 `review record`를 알려 주는 문장 하나를 붙이며, 회차를 예약하지 않는다. 다른 줄보다 먼저 판정하고 예외 타입과 서브에이전트 안의 호출에도 적용한다 | 레인과 그 출처, 레인을 읽을 수 없는 사유, 또는 더할 줄 |
| 게이트가 켜진 설치에서 판정할 수 없는 호출 | `the Agent gate cannot judge this call:`과 무엇이 깨졌는지 |

- 타입 이름은 Claude Code처럼 비교한다. 앞뒤 공백은 빼고 대소문자는 가리지 않는다(`Worker-A`는 `worker-a` 정의다). 플러그인 접두와 예외 타입도 같고, `agent-def`도 같은 방식으로 비교한다.
- 고정한 전체 모델 id(`claude-opus-5-5`)는 별칭(`opus`)과 맞는다. `model: inherit`는 아무것도 고정하지 않는다. 정의가 없거나 고정값이 없는 타입은 두 인자만 본다. 이름의 model 토큰은 별칭이다. `claude-opus-5-5`와 `high`를 고정한 타입의 이름은 `fix-auth-opus-high`다.
- 서브에이전트 안의 호출도 검사한다. 그때 훅 입력에는 `agent_id`가 들어 있다. Claude Code는 깊이 한도까지 서브에이전트가 서브에이전트를 띄우게 한다.
- 게이트가 켜진 설치에서 판정할 수 없는 호출은 거부하고, 사유에 무엇이 깨졌는지 적는다. 상태 파일을 읽을 수 없거나 형식이 틀린 경우, manifest(묶음의 것, 또는 있는데 읽을 수 없는 플러그인 `plugin.json`)·정의·설치 기록·규칙 파일·회차 장부·판정문을 읽을 수 없는 경우, 회차 장부 경로에 링크가 있는 경우, 입력이 틀린 경우, 모르는 인자, 훅 오류가 모두 해당한다. 판정 없이 진행하는 것은 게이트가 꺼진 설치와 상태 파일이 없는 설치뿐이다. doctor의 `replay-agent` 줄이 게이트를 확인한다. 원인을 고치는 동안 저장소 하나에서 계속 일하려면 `## project-off`에 그 저장소를 적는다.
- 상태 파일의 `consent`가 참·거짓이 아니거나 `groups`가 이름 목록이 아니어도 조용히 꺼지지 않고 위와 같이 거부한다. 상태 파일과 기본 묶음이 놓은 에이전트 정의를 바꾸는 도구 호출은 증거 보호가 거부한다(「증거 보호」 참고).
- 기본 묶음이 놓은 정의와 이름이 같은 다른 정의(프로젝트 `.claude/agents/`나 `~/.claude/agents/` 아래 다른 파일)가 고정값을 빼거나 바꿔도 게이트는 느슨해지지 않는다. 놓인 정의의 고정값과 `devenv-requires-line`·`devenv-requires-order-line`으로 판정하고, 고정값이 다르면 가린 파일을 적은 경고 1줄을 낸다. 손으로 고친 놓인 파일 자체는 기준이다.
- 사용자 층의 `## project-off`로 저장소 하나에서 끌 수 있다(「project-off」 참고). 그 저장소에서 세션이 처음 판정을 건너뛸 때 게이트가 꺼져 있다는 알림을 1번 보인다. `~/.claude/state/agent-gate-off/` 아래 표지 파일이 세션마다 그 사실을 기억한다. 세션 id가 없거나 표지 파일을 쓸 수 없으면 매 호출마다 알림을 보인다.
- 메시지: 게이트는 통과시킨 이름 있는 레인마다 `<improve_root>/state/lane-units.tsv`에 줄 하나(이름과 `Order file:`·`Verdict file:` 줄의 단위)를 덧붙이고, 그 파일에서 가장 새 줄이 구조 검토가 거부하는 단위를 가리키는 레인으로 가는 메인 세션의 SendMessage를 거부한다(「검토 회차」 참고). 한계: 레인의 줄은 이름으로만 찾고 세션이나 시각으로 거르지 않으므로, 같은 이름의 다른 세션으로 가는 메시지도 옛 단위로 판정될 수 있다. 발주 때와 다른 저장소의 폴더에서 보낸 메시지는 판정하지 않는다. 이 파일은 지우지 않고 계속 자란다. 이 게이트가 통과시킨 뒤 다른 훅이 거부한 발주의 줄도 남는다. 이름 없는 레인은 줄이 생기지 않으므로 이 메시지 검사와 구조 검토의 레인 짝 대상이 아니다.
- 게이트가 읽는 `## naming`의 줄은 `description: required` 하나이고, 프로젝트 층에서만 읽는다. 사용자 층에 둔 그 키나 다른 값은 `WARNING:` 한 줄을 내고 적용하지 않는다. 그 절의 다른 줄은 cycle 스킬이 읽는 글이라 경고하지 않는다. `CLAUDE_CONFIG_DIR` 폴더에만 둔 정의의 타입은 게이트에 정의가 없다(게이트는 `~/.claude`를 읽는다). 그래서 고정값 없는 타입으로 보여 이 검사가 걸리지 않는다. 게이트는 이 줄을 위해 규칙 파일을 이 검사가 잡을 수 있는 호출 가운데 description이 규칙을 지키지 못하는 호출(`name` 없음, 둘 다 고정한 타입, 모델 없는 `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`가 아님)에서만 읽는다. 그 밖의 호출은 규칙 파일 없이 판정한다. 그 호출에서 프로젝트 층을 읽지 못하면 그 파일 경로와 고치는 길(파일을 고치거나 `name`을 넘긴다)을 말하며 거부한다. 사용자 층을 읽지 못하면 `WARNING:` 한 줄만 낸다. 프로젝트 층 후보가 사용자 층 파일 자체이면(git 밖 HOME이 작업 폴더일 때, 링크를 따라간 것 포함) 프로젝트 층으로 읽지 않는다.
- 보지 않는 것: managed 설정과 `--agents` 플래그의 정의, 호출이 적은 모델이 실제로 돌았는지.

#### 검토 회차
프롬프트에 `Verdict file: <경로>` 줄이 1개 있는 호출은 검토 대상의 한 회차다. 이 줄은 검수 에이전트 정의가 판정문을 쓰는 필드이고, 상대 경로는 호출한 폴더 기준으로 읽는다. key는 파일 이름에서 `.md`와 끝의 `-verdict` 또는 `-verdict.r<N>`을 뗀 값이다. `plan-review-verdict.md`와 `plan-review-verdict.r2.md`의 key는 둘 다 `plan-review`다. `.r<N>` 끝은 같은 검토 레인의 다음 회차를 뜻한다. 둘째 레인은 자기 파일 이름(예: `<key>-second-verdict.md`. `-judge-verdict`는 단위의 둘째 판정 이름이고 Agent 게이트가 프로젝트 레인으로 묶는다)을 쓰므로 따로 센다.

```
<python> ~/.claude/scripts/devenv_engine.py review record <dir> <verdict file> [--key <key>]
<python> ~/.claude/scripts/devenv_engine.py review status <dir> [--key <key>]
```

- 같은 파일로 다음 검토를 부르기 전에 판정문을 기록한다. 그 경로의 판정문에 행이 없으면 게이트가 호출을 거부한다. 예약된 회차의 판정문 파일이 예약 때 바이트와 다른 동안에는, 그 회차를 기록할 때까지 같은 key의 다음 호출은 경로·시각과 관계없이 모두 거부한다. `review record`는 판정문 둘째 줄의 `H n · M n · L n`을 읽어 `<improve_root>/state/review-rounds.tsv`에 1행(key, 회차, H, M, L, sha256, UTC 시각, 보관본)을 쓰고, 판정문 사본을 `<improve_root>/state/review-archive/` 아래 보관하고, 다음 단계를 출력한다. H 지적은 증거 칸을 가진 `{H, …}` 한 줄로 쓴다(`{` 앞에는 `- `와 `[H new]` 같은 회차 표시만 붙고, 닫는 `}`가 줄을 끝낸다. 그 뒤에는 `(read)` 같은 표시 하나만 올 수 있다). 증거 칸은 `regress:`, `origin: <path:line>`과 함께 쓴 `class:`, `quote:` 가운데 하나다. 검토 레인의 반환이 판정문 파일을 가리키고 그 파일 둘째 줄의 H가 1 이상일 때, 그런 줄의 수가 둘째 줄의 H와 다르거나 칸 없는 줄이 있으면 반환 게이트가 레인을 한 번 돌려보낸다. 돌려보내는 글은 판정문의 글이 아니라 줄 번호를 댄다. 이 돌려보내기는 게이트가 다른 까닭으로 돌려보내지 않고 통과시킬 멈춤에서만 나간다. 돌려보낸 뒤 이어지는 멈춤은 통과하므로, 한 사슬에서 돌려보내기는 많아야 한 번이다. `review record`는 지적을 읽지 않는다. 둘째 줄을 그대로 적고 지적 때문에 판정문을 거부하지 않으므로, 레인이 칸 없이 남긴 H는 어떤 모양이든 H로 세어 종결을 막는다(칸이 없는 레인은 스스로 그 지적을 M이나 L로 내리고 둘째 줄을 고친다). H 0인 판정문과 구조 판정문은 게이트가 확인하지 않는다. 같은 바이트를 같은 key로 다시 기록하면 아무것도 쓰지 않는다. 다른 key로 기록하면 그 key의 회차가 된다. 보관본 이름은 key의 해시로 정한다. 999999보다 큰 개수는 거부한다. 장부를 읽고 쓸 때 저장소 최상위 폴더 아래의 링크는 따라가지 않는다. `review status`는 key마다 회차를 보인다. 둘째 판정 key(`-judge`로 끝나는 key)의 1회차는 Agent 게이트가 프로젝트 레인 호출에 그 1회차를 예약했을 때만 기록한다(「Agent 게이트」 참고). 그 key의 뒤 회차(확인 회차 등)는 새 예약이 필요 없고, 게이트가 꺼진 곳에서는 이 검사도 꺼진다. 프로젝트 레인이 `cross-critic`이면 예약을 만들지도 받지도 않는다. `-judge` key의 모든 회차는 게이트가 켜져 있든 꺼져 있든 교차 검증 실행기의 1단계 답으로만 기록한다(「바깥 검토 도구로 도는 둘째 판정」 참고).
- key마다 한 번에 한 회차만 돈다. 통과한 호출은 그 회차를 `<improve_root>/state/review-running.tsv`에 예약한다. 그 회차가 기록될 때까지 같은 key의 다른 호출은 거부한다. 상한 안의 예약은 판정문 파일이 그대로이면 1시간 뒤에도 풀린다. 다른 엔진 규칙이 거부한 호출은 예약하지 않는다. 이 게이트가 통과시킨 뒤 다른 훅이나 사용자가 거부한 호출은 레인을 띄우지 않았다. 세션 기록에 그 거부가 보이면 같은 key의 다음 호출이 그 예약을 놓고 그 회차를 새로 예약한다.
- 예약의 한계: 상한을 넘은 예약은 시간으로 풀리지 않고, 그 회차가 기록될 때 끝난다. 판정문을 잃었으면 다른 바이트로 새 판정문을 그 파일에 쓰고 기록하거나(회차로 센다), 사용자가 review-running.tsv를 손으로 지운다. 돌지 않았는데 세션 기록에 거부가 보이지 않는 회차는 사용자가 예약을 지워서만 푼다. 판정문을 직접 써서 풀지 않는다. 레인이 뜨지 않았다고 게이트가 가릴 수 없으면 예약은 남는다. 세션 기록을 읽지 못하거나, 그 호출의 결과가 아직 기록에 없거나, 그 호출의 레인이 있을 때다. 그 레인이 판정문 없이 끝났으면 레인에 메시지를 보내(이름으로, 이름이 없으면 agent id로) 회차를 마치게 한다. 이름 있는 호출의 결과가 기록되기 전에 세션이 끝났으면 레인 파일이 없어도 예약은 남는다. 분할 창에서 도는 레인은 그 자리에 파일을 남기지 않기 때문이다. 그 이름으로 메시지를 보내 레인이 답하는지 보고, 답이 없으면 예약은 다른 예약과 같은 때에 끝난다. 거부된 이름 있는 호출의 예약은 같은 이름의 앞선 레인이 예약 뒤에 파일을 써도 남는다. 한 메시지에서 나란히 부른 Agent 호출 둘, 서브에이전트 안의 호출, 배경 호출은 실제 세션에서 보지 못했다. 거부를 찾지 못하면 예약은 남는다. 상한 안에서는 기록 없는 회차가 1시간에 1번 다시 열린다. 판정문을 쓴 뒤 지우거나 예약 때 바이트로 되돌리면 쓰지 않은 회차로 보이기 때문이다. 파일을 지우면 막힌 key뿐 아니라 모든 key의 예약이 풀린다.
- 상한은 `## review-rounds`의 `rounds: <n>`이다(1~10, 엔진 기본값 1). 사용자 층이 모든 저장소의 값이나 저장소 하나의 값(다음 줄)을 정하고, 프로젝트 층은 낮추기만 한다. 상한에 닿은 회차가 H 1 이상으로 기록되면 면제 없이 확인 회차 1회가 뒤따른다. 확인 회차는 그 지적이 닫혔는지만 보고 상한에 세지 않으며, `review record`가 그 회차를 안내한다. 상한을 넘으면(회차가 상한보다 많거나, 상한과 같고 마지막 회차가 H 0) 게이트가 다음 회차 번호로 `exempt-check --require-key-in-question`을 실행하고 exit 0일 때만 호출을 통과시킨다(「검토 회차 면제」 참고).
- 저장소 하나의 상한은 사용자 층 `## review-rounds`의 `<절대 경로>: rounds <n>` 줄이다. 예: `/home/me/work/repo-a: rounds 3`. 순서는 엔진 기본값, 사용자 층의 `rounds:`, 지금 저장소의 줄, 프로젝트 층(낮추기만)이다. 다른 저장소의 줄은 이 저장소의 값을 바꾸지 않는다.
  - 경로의 규칙은 `## project-off`와 같다. main worktree의 절대 경로를 `~`와 `..` 없이 적고, 경로의 링크는 먼저 푼다. linked worktree와 하위 폴더에서 불러도 그 저장소로 본다. linked worktree 자신의 경로를 적은 줄은 어디에도 적용되지 않는다.
  - 틀린 줄은 버리고, `review record`와 `review status`가 stderr에 경고한다. 절대 경로가 아닌 줄, 값이 1~10 밖인 줄, 경로 뒤에 `rounds: <n>`이나 `round <n>`을 적은 줄이 틀린 줄이다. 프로젝트 파일에 적은 그런 줄은 읽지 않고 경고한다.
  - 한 저장소의 줄이 틀린 줄까지 세어 둘 이상이면 경고하고, 상한을 올리지 않는다. 이때 상한은 그 줄들의 맞는 값과 사용자 층의 `rounds:`(없으면 엔진 기본값) 가운데 가장 작은 값이다. 두 경로로 읽히는 줄(폴더 이름에 `: round`가 든 줄)도 경고하고, 상한을 낮추기만 한다.
  - 한계는 `## project-off`와 같다. bare 저장소의 worktree는 그 bare 저장소를 담은 폴더로 알아본다. 그래서 한 폴더에 있는 bare 저장소는 모두 한 줄을 함께 쓴다. submodule의 linked worktree도 그 submodule의 git 폴더를 담은 폴더(바깥 저장소의 `.git/modules`)로 알아본다. 그래서 그 폴더에 있는 submodule의 linked worktree는 모두 한 줄을 함께 쓴다.
- 거부 사유는 면제 절차를 직접 적는다. `/devenv:cycle`은 사용자만 부르는 스킬이라 모델이 부를 수 없기 때문이다.
  - 질문 창: 질문에 key와 회차를 적고, 첫 선택지 라벨은 정확히 `Run round <N> once`다. 그 질문 창에서 라벨과 똑같은 답만 인정하고, 대화에 직접 쓴 문장은 인정하지 않는다. 다른 길로 사용자가 사용자 층의 상한을 손으로 올릴 수 있다고도 적는다. 이 저장소의 줄을 먼저, `rounds:`를 다음에 말한다(프로젝트 층의 `rounds:`가 더 낮으면 그 값이 상한이고, 세션은 그 값을 고치지 않는다).
  - 기록 명령: 최상위 경로·key·회차·세션을 채운 `exempt-record` 명령이다.
- 장부는 면제 파일 옆에 있고, 면제 파일처럼 메인 워크트리에서 읽는다. git 밖 폴더에는 장부를 둘 곳이 없다. 그래서 그곳에서는 회차를 세지 않고, 검토 호출을 통과시키며 그 사실을 1줄로 알린다. model·effort·이름 규칙은 그곳에서도 적용한다.
- 장부와 보관본은 증거다. 그것을 쓰거나 지우거나 옮기는 도구 호출은 거부한다. 회차는 메인 세션만 기록하므로 서브에이전트의 `review record`도 거부한다(「증거 보호」 참고). 사용자 층의 `## review-rounds`는 `## project-off`처럼 보호한다. 그 절을 바꾸는 Write·Edit와, 사용자 층 파일(`~/.claude/devenv.local.md`)과 `review-rounds`·`rounds` 가운데 하나를 함께 적은 Bash 명령은 거부한다.
- 구조 검토: 한 단위(`-goal`·`-judge`·`-structure` 끝을 뗀 key)의 H 1 이상 판정문이 셋째가 되면 `review record`가 구조 검토를 안내하고, 게이트는 구조 판정문 `<단위>-structure-verdict.md`를 검수 레인의 저장본에서 기록하고(`review record --from-file`) 고른 안을 `main-<단위>.md`에 적을 때까지 그 단위의 발주와 검토 회차를 거부한다. 프로젝트 층 `## review-rounds`의 `user-open:`이 그 길을 끄지 않았으면, 질문 창으로 물은 사용자의 말이 단위를 연다. 한계:
  - 순서: 구조 검토 레인은 그 단위의 판정문을 모두 기록한 뒤에 띄운다. 단위의 판정문이 기록되기 전에 시작한 레인의 구조 판정문은 N check가 거부하고, 거부된 레인이 잡은 회차가 살아 있는 동안(cap 안에서는 최대 한 시간, cap을 넘으면 사용자가 풀 때까지) 게이트는 새 레인을 거부한다. 단위의 회차가 기록되지 않은 채로 구조 검토를 부르면 호출은 통과하고 사실 둘을 담은 맥락 줄 하나가 붙는다: 그 회차가 잡혀 있고 기록되지 않았다는 것, 그리고 N check는 단위의 모든 행보다 뒤에 시작하지 않은 레인의 구조 판정문을 거부한다는 것이다. 거부 글은 다음에 할 일을 적는다.
  - `-structure`는 예약된 key 끝이다. 보통 검토가 `<name>-structure-verdict.md`를 쓰는 프로젝트는 그것을 보통 회차로 기록할 수 없다.
  - `rounds:`는 호출한 worktree의 프로젝트 층에서, `user-open:`은 메인 worktree의 파일에서만 읽는다. 그래서 자기 프로젝트 층 파일이 있는 연결 worktree에서는 둘이 다른 파일에서 올 수 있다.
  - 그 파일 어디든(주석이나 예시 포함) user-open을 적은 줄이 둘 이상이면 `user-open: on` 줄이 있어도 사용자의 길이 꺼지고, 거부 사유가 그 까닭을 적는다.

| 종료 코드 | `review record`와 `review status` |
|---|---|
| 0 | 기록함, 이미 기록됨, 출력함 |
| 2 | 사용법 오류, 읽을 수 없거나 둘째 줄이 `H n · M n · L n`이 아닌 판정문, key가 아닌 값(글자·숫자·`._:/@+-`), Agent 게이트의 예약이 없는 `-judge` key의 1회차, `--key`로 다른 key를 준 `-judge` 판정문 |
| 3 | 경로를 풀 수 없음, git 밖 폴더 |
| 5 | 해석할 수 없는 장부 줄, 바이트가 다른 보관본이 이미 있음 |

#### 발주문의 틀 쓰기
`dispatch plan <area folder> <name> --tree <worktree | .> --paths <path>[,<path>...] [--raise <grade>] [--dry-run]`은 쓰기 목록의 등급 안을 내고, 그 등급의 절차를 내고, 구현 발주문의 틀 `<area folder>/<name>-order.md`를 쓴다. 메인 세션이 이것을 부르고, 목표·결정·맥락을 채운 뒤 `dispatch order`(아래)를 부른다.

- 영역 폴더는 records_root 바로 아래의 폴더이고 이름이 영역 이름(`[a-z][a-z0-9_-]`)이며 improve_root의 `state` 폴더가 아니어야 한다. 이름은 ASCII 글자·숫자·`.`·`_`·`-`만 받고 `..`과 맨 앞의 `.`을 받지 않으며, 발주 검사가 거부하듯 끝이 `-judge`·`-goal`·`-main`·`-structure`이거나 `main-`으로 시작하면 거부한다. `--tree`는 경로들이 속한 작업 트리이고 발주문이 자기 트리를 읽듯 저장소 최상위 기준으로 읽는다. 엔진 저장소면 `.`이다. `--paths`는 그 트리 기준의 쓰기 목록 경로다. 없는 사용자의 `~`가 들었거나 UTF-8로 쓸 수 없는 글자가 든 인자는 사용법 오류다. 다른 영역의 발주문이 가진, 또는 읽을 수 없는 같은 이름의 봉인이 있으면 그 이름을 거부한다. 봉인은 영역을 가리지 않고 이름 공간 하나를 쓴다.
- 등급: 쓰기 목록(트리의 조각에 경로들(트리의 폴더인 경로는 끝에 `/`를 붙임), 커밋 1개의 브랜치 항목, 트리가 아직 없으면 레인이 만들 작업 트리를 종결이 받도록 새 작업 트리 항목(`KO_WORDS` "new"), 엔진 저장소 조각에 반환 파일)을 만들고, `dispatch order`가 쓰는 함수로 틀의 바이트를 메모리에서 읽는다. 그래서 이 명령의 `grade:` 줄은 그 틀에 `dispatch order --dry-run`이 내는 줄과 같다. `--raise <grade>`(① ~ ④ 또는 1 ~ 4)가 등급 안보다 높으면 머리 등급이 되고, 낮으면 실패한다. `plan`은 등급을 낮추지 않는다(틀의 머리 등급을 낮추고 등급 내림 줄을 적는다). 풀 수 없는 경로나 잘못된 `## grade-gates` 줄은 실패하고 아무것도 쓰지 않는다.
- 절차: 단계마다 `procedure: <step>` 한 줄을 내고, 엔진의 역할 낱말만 싣는다. ` (+1 confirm)`은 확인 회차가 뒤따르는 단계다. ① `implement`. ② `implement`·`review (+1 confirm)`. ③ `plan`·`goal-review`·`implement`·`review (+1 confirm)`. ④ `design main`·`goal-review (+1 confirm)`·`implement`·`review (+1 confirm)`·`second-judgment (+1 confirm) <lane>`. 코드는 레인 타입 이름을 갖지 않는다. 둘째 판정 단계에는 실행 때 `## second-judgment`에서 읽은 레인을 붙이고, 읽지 못하면 그 자리에 `unavailable`을 적는다(확인 회차는 남고 `plan`은 실패하지 않는다). 절차 줄 뒤에는 역할마다 한 줄씩 `lanes:` 줄이 온다. 그 등급에 대한 `lanes-for`의 출력이다(「역할 레인」 참고). 외부 수단은 놓지 않는다. 그 단계와 행은 손으로 더한다.
- 틀: 머리 블록(영역·등급·구현 단계, 등급 사유, 역할 줄(그 등급의 `implement` 레인의 `<type> · <model> · <effort>`. 레인을 읽지 못하면 메인 세션이 채우는 자리 표시 세 칸으로 두고 까닭을 적은 `lanes:` 줄 하나를 내며, 종료 코드는 그대로다), 쓰기 목록, 트리가 `.`이 아니면 그 트리가 지금 있는 브랜치를 적은 작업 트리 줄, ③④면 `<name>-goal-verdict.md`를 적은 선행 줄, ④면 `- Upgrade basis: 1`), 맥락과 결정의 절, 종결 조건 행, 반환 형식(마지막 줄은 수정 패스가 커밋을 고쳐 쓰지 않고 새 커밋을 더한다는 글이다). 트리에 `scripts/test_runner.py`가 있으면 C1은 그 트리에서 `scripts/test_runner.py --only`를 돌린다. 넣는 파일은 경로들의 시험 파일(`tests/test_*.py` 경로, 그리고 이름이 시험 이름이 아닌 코드 경로 `<dir>/<name>.py`에 대해 트리에 있는 `tests/test_<name>.py`. `scripts/test_runner.py` 같은 경로는 이런 짝을 찾지 않고 이름을 다루는 시험으로만 든다)이 먼저이고, 그 뒤에 이름순으로 목록의 다른 경로(시험 파일이 아닌 것. 시험 파일은 시험 폴더 `tests` · `test` · `fixtures` · `__tests__` 아래에 있고 이름이 `test_*.py` 같은 시험 이름인 `.py`다. 그래서 `scripts/test_runner.py`, `tests/helper.py`, `tests/fixtures/` 아래 데이터 파일은 다룬다)를 본문에서 다루는 트리의 `tests/test_*.py`(`README.md`, `hooks.json` 같은 파일 이름과 `.py` 경로의 스템이 낱말로 나오는 파일. stat이나 읽기가 안 되는 파일도 넣고, 코드 경로의 `tests/test_<name>.py`도 그렇다. 시험 파일만 있는 목록이면 시험 파일을 읽지 않는다), 코드 경로가 어느 깊이에든 `scripts` 폴더 아래에 있으면 `test_crossplatform.py` · `test_docs.py` · `test_baseline.py`, `.md` 경로가 있으면 `test_docs.py`(각각 트리에 있을 때만)가 온다. 더한 까닭은 통과 줄 앞의 `plan: C1 adds …` 한 줄로 낸다. 더한 파일이 있고 그것까지 합쳐 C1이 다룰 파일이 트리 시험 파일의 절반을 넘거나(목록에 있지만 아직 없는 `tests/test_*.py`도 있는 것으로 세고, `--only`가 받지 못하는 이름도 센다), 더한 파일 이름을 `--only`가 받지 못하면 C1은 모든 시험 파일을 돌린다(`--only` 없음). 그 줄에 그렇게 적고 종결 때 넘길 `--timeout`(5400)도 알리며, 틀에도 C1 행 다음 줄에 같은 안내를 둔다. `scripts/test_runner.py`가 없으면 C1은 채울 run 행이다. 이어서 트리가 `.`이 아니면 브랜치 확인 행, 등급이 요구하는 판정문 행, 목록에 `## live-gate`가 건 경로가 있으면 그 브랜치의 `live` 행([실물 결과](#실물-결과) 참고)이 온다. run 행의 인자는 셸 없이 넘어가므로 `~`로 시작하는 `--tree`는 모든 자리(트리 머리, 작업 트리 줄, run 행)에 편 경로로 적는다.
- 자리 표시: 엔진이 채우지 못하는 곳은 고정 목록 `<<title>>`·`<<goal>>`·`<<clause>>`·`<<context>>`·`<<decisions>>`·`<<role-id>>`·`<<role-model>>`·`<<role-effort>>`·`<<branch>>`·`<<test-command>>`와 `live` 행의 수 자리 `<<live-scenarios>>` 가운데 하나이고, 저마다 그 줄의 문법이 받는 형식으로 놓인다. `dispatch order`와 종결의 검사는 이 가운데 하나라도 어느 줄에든 남은 발주문을 모든 단계에서 실패시킨다: `order: unfilled placeholder on line <n>`, 줄 번호만 싣는다. 코드 울타리 안의 줄과 백틱 안의 글도 세므로, 틀을 인용하는 발주문은 이 낱말을 통째로 담지 않는다. `<<live-scenarios>>`는 `live` 종결 조건 행에서만 센다. 그 밖의 `<<`·`>>` 글은 자리 표시가 아니다.
- 스스로 검사: 쓰기 전에 `plan`은 자리 표시마다 견본 값을 넣은 틀의 사본을 메모리의 바이트로 발주 검사에 넣는다. 목표 검토 판정문이 아직 없다는 줄이나, 그 최신 회차에 H가 남았다는 줄(다음 목표 검토에 발주문 파일이 필요하다) 말고는 실패가 없을 때만 틀을 쓴다. H가 남은 경우에는 `plan: note:` 한 줄로 판정문과 H 수, 그리고 무엇이 있어야 봉인되는지를 알린다. ④는 장부에 기록된 H 0 회차 뒤에만이고, ③은 그 회차 뒤이거나 메인 메모 `main-<name>.md`가 있고 회차 장부가 이 회차를 기록했을 때다. 그때까지 `dispatch order`는 봉인을 거부한다. 영역이나 설정 탓의 실패(git이 improve 층을 무시하지 않음, 회차 장부에서 그 키의 마지막 회차가 아닌 H 0 목표 검토 판정문, 빠진 등록부 행, 구조 검토 관문)는 발주 검사가 내는 그대로 내고, 그 밖의 실패는 `plan: engine defect: the template fails the order check: <line>`으로 낸다. 이어서 `plan: FAIL <n> (nothing written)`을 낸다.
- 덮어쓰지 않는다: 이미 있는 `<name>-order.md`(링크 포함)는 `--dry-run`에서도 거부한다. 다른 파일은 쓰지 않는다. `--dry-run`은 아무것도 쓰지 않고 `plan: DRY-RUN PASS <name> (nothing written)` 뒤에 틀을 낸다. 통과하면 `plan: PASS <name> (<path> written)`을 낸다.
- `dispatch plan <area folder> <name> --role review|judge|goal [--dry-run]`은 검토 레인의 발주 글에 붙여 넣을 두 줄을 찍고, `--dry-run`이 있든 없든 아무것도 쓰지 않는다. 첫 줄은 `Verdict file: <영역 폴더의 절대 경로>/<name>-verdict.md`(`-judge-verdict.md`, `-goal-verdict.md`)이고 회차는 엔진이 정한다(1회차는 회차 표기가 없고, 영역에 같은 키의 판정문 파일이 있으면 가장 큰 회차에 1을 더한 `.r<n>`). 둘째 줄은 고정 글 한 줄이다: 레인의 타입이 `Verdict file:` 줄을 읽으면 반환 형식은 그 레인의 에이전트 정의의 `## Return` 절이 정하고, 발주 글이 반환 규칙을 다시 적을 때는 둘째 줄 `H n · M n · L n`을 빼지 않는다. `--role`은 `--tree`·`--paths`·`--raise`와 함께 받지 않는다. 셋 밖의 역할, 없는 영역 폴더, 위 규칙이 거부하는 이름(그래서 `-judge`·`-goal`·`-structure`로 끝나는 이름), 이미 있는 대상 파일은 까닭과 함께 사용법 오류(exit 2)다. 찍힌 경로는 부른 쪽을 위해 잡아 둔 것이 아니다: 판정문이 쓰이기 전에 두 번 부르면 같은 경로를 찍는다. 구조 검토의 줄은 `review record`의 `next:` 줄이 찍고, 둘째 판정 레인의 타입은 Agent 관문이 본다.
- `dispatch_check.py plan <area folder> <unit> --role structure [--dry-run]`(메인 세션용)은 구조 검토가 필요한 단위에 쓰며 아무것도 쓰지 않는다. 먼저 `Verdict file: <영역 폴더의 절대 경로>/<unit>-structure-verdict.md`(단위의 두 번째 구조 검토부터는 `.r<n>`)를 찍는데, 이 이름은 영역의 파일이 아니라 구조 관문과 `review record`처럼 현재 폴더가 든 저장소의 회차 장부에서 읽으며, 영역 폴더가 어디에 있든 같다. 다음으로 구조 판정의 반환 규칙을 찍는다. 이 규칙은 `review_rounds.py`의 상수 하나이고, 구조 관문의 거부 글과 `review record`의 `next: structure review` 줄도 이 명령을 가리키는 문장 뒤에 같은 상수를 찍는다. 그 문장은 읽은 장부가 현재 폴더 저장소의 것이 아니면 그 장부의 저장소 최상위로 옮겨 가 실행하는 모양(`cd <toplevel> && ...`, 기록도 그곳에서)이고, 이 명령이 받지 않는 단위에는 상수 없이 그 이유와 장부 키를 고쳐야 한다는 말만 찍는다. 끝으로 채울 반환 틀을 찍는다: 두 갈래의 첫 줄, 둘째 줄, 세는 판정마다 H 수만큼의 지적 줄, 공통 원인, 구조 안 둘, 권하는 안이고, 셋째 줄부터의 줄 끝에는 방법 표지 자리가 있다. 이것들을 찍으면 exit 0이다. 발주문 이름 규칙 대신, `/`가 없고 `<unit>-structure`가 리뷰 키인 단위를 모두 받는다. 받지 않는 단위, 구조 검토가 필요하지 않은 단위(H 있는 판정 수를 그 줄이 말한다), 읽을 수 없는 회차 장부, 그 경로에 있는 항목은 한 줄과 함께 사용법 오류(exit 2)다.
- 종료 코드: 0 썼음 또는 통과한 dry run 또는 `--role`이 그 줄들을 찍음(아무것도 쓰지 않음), 2 사용법(이 규칙 밖의 옵션·이름·트리·경로 목록·영역 폴더), 3 설정이나 파일(records_root를 풀지 못함, 파일을 쓰지 못함), 6 거부하고 아무것도 쓰지 않음(발주문이 있음, 그 이름의 봉인이 다른 영역의 것이거나 읽을 수 없음, 등급 안을 낼 수 없음, 등급 안보다 낮은 `--raise`, 스스로 검사 실패).
- 서브에이전트의 Bash는 `--dry-run`으로만 부를 수 있다(「증거 보호」 참고).

#### 발주문 검사
`## dispatch-check`에는 `command: <명령 줄>` 줄을 적는다. 사용자 층, 프로젝트 층, 또는 둘 다에 둘 수 있다. 모든 층의 명령을 실행한다. 프로젝트 층은 검사를 더할 수만 있고 사용자 층의 검사를 뺄 수 없다.

- 프롬프트에 `Order file: <절대 경로>` 줄이 1개 있으면(앞의 `- `와 경로를 감싼 백틱은 허용) 게이트가 명령마다 셸 줄처럼 나눠(셸은 쓰지 않는다) 발주문 경로를 마지막 인자로 붙여 실행한다. 작업 폴더는 프로젝트 toplevel이고, 표준 입력은 없다. 모든 명령은 훅이 시작한 뒤 300초 안에 끝나야 한다. 이 훅은 `timeout` 360초로 등록한다. PreToolUse 훅 자체가 시간 초과로 끝나면 Claude Code가 호출을 진행시키므로, 게이트가 그보다 먼저 거부한다.
- 0이 아닌 종료 코드는 호출을 거부한다. 시작하지 못한 명령, 제한 시간 안에 끝나지 않은 명령, `Order file:` 줄 2개, 절대 경로가 아니거나 파일이 아닌 경로도 거부한다. 사유에는 출력 앞 3줄을 싣는다.
- 종료 코드 0으로 끝난 명령이 엔진의 등급 줄을 출력할 수 있다. 등급 줄은 아래의 등급 안 줄과 경고 W4를 `dispatch order`가 출력한 글자 그대로 적은 줄(등급 안 줄은 엔진의 고정 정규식에 통째로 맞을 때만)과 `WARNING: grade warnings skipped (<error class>)`다. 호출은 그대로 진행하고, 그 줄(최대 10줄, 줄마다 300자까지)을 PreToolUse `additionalContext`로 돌려준다.
  - `additionalContext`는 Claude Code가 도구 결과 옆에 붙여 모델 맥락에 넣는 문자열이다.
  - `permissionDecision`은 넣지 않으므로 권한 흐름은 그대로다.
  - `systemMessage`는 사용자에게만 보이고, 허용된 호출의 `permissionDecisionReason`은 디버그 로그로만 간다. 그래서 둘 다 쓰지 않는다.
  - 거부한 호출에는 이 맥락이 붙지 않는다. 거부 사유는 모델이 본다. 사유에는 출력을 3줄, 줄마다 200자까지 싣고, 제어·형식 문자가 든 줄은 뺀다.
  - 그 밖의 출력 줄은 넘기지 않는다. 다른 낱말이나 제어·형식 문자가 든 `WARNING:` 줄도 같다. 그래서 아래 작업 트리 브랜치 경고의 브랜치 이름 말고는 프로젝트 층 명령이나 발주문의 글이 이 길로 모델 맥락에 실리지 않는다.
  - 훅 문서는 Agent 도구에서 `additionalContext`가 모델에 닿는지 따로 적지 않았다. 설치한 뒤 실제 발주 한 번으로 확인한다.
- lean 모드가 켜진 곳에서 메인 세션의 호출이 `Order file:` 줄을 갖고 통과했는데 프롬프트가 800자를 넘으면, 같은 길로 한 줄이 더 붙는다. 다른 줄이 있으면 그 뒤에 온다. 그 줄은 프롬프트의 글자 수, 한도, 호출문에 적을 것(파일 줄, 에이전트 종류가 요구하는 줄, 발주문에 없는 것)을 알린다. 호출을 거부하거나 바꾸지 않고, `fork`와 `statusline-setup` 호출에는 붙지 않는다. 한계: 이미 쓴 호출문은 컨텍스트에 남는다. 다음 호출을 짧게 쓰는지는 강제하지 않는다. `SendMessage`와 `Order file:` 줄이 없는 호출은 재지 않는다.
- `dispatch order`의 줄 둘을 같은 길로 더 넘긴다: 아래의 작업 트리 브랜치 경고와 봉인 안내다. 엔진이 정한 글 밖의 낱말은 `A-Z a-z 0-9 . _ / -`로만 된 브랜치 이름과 숫자뿐이다.
- 그 줄이 없는 프롬프트는 검사하지 않는다. 게이트는 발주문과 다른 프롬프트를 구별하지 못한다. 무엇이 발주문인지는 설정한 검사가 정한다(엔진 자체 발주문 형식은 아래 `dispatch order`가 판정하고, 이 절에 둘 수 있는 명령 하나다). 검사를 돌리는 것은 발주문 줄이나 그 줄을 요구하는 정의다.
- 한계: 프로젝트 층 파일의 명령은 그 파일과 함께 바뀐다. 모델은 저장소의 다른 파일처럼 이 파일도 고칠 수 있으므로, 거기 적은 검사를 모든 것을 통과시키는 명령으로 바꾸거나 지울 수 있다. 사용자 층의 명령은 두 층의 명령을 모두 실행하므로 프로젝트 층이 뺄 수 없다. 사용자 층의 `## dispatch-check`는 `## project-off`처럼 보호한다. 그 절을 바꾸는 Write·Edit와, 사용자 층 파일(`~/.claude/devenv.local.md`)과 `dispatch-check`·`command` 가운데 하나를 함께 적은 Bash 명령은 거부한다. 반드시 지켜야 하는 검사는 사용자 층에 둔다.
- 프로젝트 층의 명령은 사용자의 자기 파일에 있을 때만 실행한다. 그 파일이 저장소와 함께 왔을 수 있고 `command:` 줄이 있으면, 게이트는 사용자 층의 것을 포함해 어떤 명령도 실행하기 전에 호출을 거부한다.
  - 사용자의 자기 파일: `.claude` 폴더 안, 그 옆, 그 위 어디에도 `.git`이 없는 파일. 또는 `.claude` 폴더 옆에 `.git`이 있고 `.claude` 안에는 `.git`이 없으며, 파일도 폴더도 링크가 아니고, 대소문자를 가리지 않고 git이 그 이름을 추적하지 않으며, 저장소가 같은 내용(그대로, 또는 CRLF를 LF로 바꾼 것)의 파일을 갖고 있지 않은 파일. 그 밖은 모두 저장소의 것으로 본다. git이 10초 안에 답하지 않은 때도 같다. 사용자 층의 파일은 언제나 사용자의 것이다.
  - 사용자가 할 일: 그 파일의 `## dispatch-check` 절을 읽고 지운다. 검사를 남기려면 자기 파일로 만든다. 곧 저장소 꼭대기의 `.claude`에 있고 git이 추적하지 않는 일반 파일로 두고, 읽은 뒤 한 줄 이상을 고친다. 까닭이 git이 답하지 않은 것이면 파일을 고쳐도 소용없다. git이 답하게 한 뒤 다시 부른다. 세션은 그 파일도, git이 추적하는 것도 바꾸지 않는다. 그런 파일에 명령이 있으면 doctor의 `dispatch-check` 줄이 경고한다. `rules-ignored` 줄은 git이 그 파일을 무시하는지만 말한다.
  - 한계(사용자의 파일인데 거부한다): 사용자가 저장소 안에 스스로 만든 링크. 대소문자를 가리는 파일 시스템에서 git이 대소문자만 다른 이름을 추적하는 파일. bare 저장소를 담은 폴더가 다른 저장소 안에 있고 `.git` 파일이 없을 때 그 폴더의 파일(그 폴더에 `.git` 파일을 두거나, 파일을 작업 트리의 `.claude`로 옮긴다). 저장소가 같은 내용을 갖고 있는 파일은 내용을 고칠 때까지 거부한다(한 번 `git add`했던 파일, `git stash -u`나 `-a` 뒤에 꺼낸 파일, 추적된 예시를 그대로 복사한 파일). 사용자가 `.claude` 폴더를 자기 git 저장소로 관리하면 그 파일(안쪽 `.git`을 치운다). 다른 계정이 소유한 저장소를 git이 `GIT_CONFIG_*` 변수로 준 `safe.directory`로만 믿는 환경의 파일.
  - 한계(저장소의 파일인데 알아보지 못한다): 복제본의 하위 폴더에서 사용자가 git init을 한 뒤 그 폴더에 있는 파일(git은 새 저장소만 보고 답한다), `ident` 속성이나 smudge 필터로 내용이 바뀐 채 온 파일, 줄 끝이 섞인 채 커밋되고 `text eol=crlf`로 받은 파일, git으로 오지 않은 파일(압축 파일·패치), 모델이 쓴 파일. 부분 복제에서 `GIT_NO_LAZY_FETCH`를 모르는 오래된 git은 없는 객체를 원격에 물을 수 있다.
- 두 층에 같은 발주문 검사가 있으면 사용자 층의 것만 실행한다. 진입 형식 `devenv_engine.py dispatch order`와 모듈 형식 `dispatch_check.py order`는 같은 검사로 본다. `dispatch order`는 발주문을 한 번만 봉인하기 때문이다.
- 한계: `Order file:` 줄이 없는 호출에는 프롬프트에 무엇이 있든 검사가 돌지 않는다.
- `Order file:` 값 판정의 한계: 경로 위의 폴더를 권한이 없어 나열하지 못하면 그 이름은 대조하지 않으므로 대소문자만 다른 이름을 가리지 못한다. 파일은 호출 때 판정하므로 그 뒤의 변경은 보지 않는다. `-order.md`가 없는 값은 판정하지 않으므로, `## dispatch-check` 명령이 없는 저장소에서는 그런 값이 구조 관문과 봉인 확인을 비켜 간다.
- doctor의 `dispatch-check` 줄은 두 층의 명령을 한 줄에 보이고, 프로그램과 인자로 나눌 수 없는 명령이나 `~` 인자가 든 명령(셸이 풀어 주지 않음)이 있으면 경고한다.
- 명령이 걸려 있으면 프롬프트에 `Order file:` 줄이 있거나 그 줄을 요구하는 타입을 부르는 서브에이전트의 호출을 명령 실행 전에 거부한다. 발주는 메인 세션만 한다.
- 정의는 별도 키 `devenv-requires-order-line: Order file`로 이 줄을 요구할 수 있다(값은 `Order file`만 받는다). 절대 경로를 적은 줄 1개를 요구하고, 호출 폴더에 `## dispatch-check` 명령이 걸려 있을 때만 요구한다. 그 밖에서는 요구하지 않는다. `devenv-requires-line`은 표지 하나를 그대로 받는다. 이 키보다 오래된 게이트는 키를 무시하므로, 옛 엔진으로 도는 세션이 이 키 때문에 거부되지 않는다. 기본 묶음은 구현 tier 셋에 이 키를 둔다.

엔진 자체 검사는 `dispatch order`(`dispatch_check.py order`)다. 게이트가 한 저장소의 발주문에 이 검사를 돌리게 하려면 그 저장소의 프로젝트 층 `.claude/devenv.local.md`에 다음 줄을 넣는다. 명령은 셸 없이 실행하므로 절대 경로로 적는다. `<python>`은 설치 때 지정한 인터프리터이고, `<home>`은 홈 폴더다.

```
## dispatch-check
command: <python> <home>/.claude/scripts/devenv_engine.py dispatch order
```

- 사용자 층에 두면 명령이 모든 저장소에 걸린다. 그러면 모든 저장소의 구현 tier 셋 호출에 그 저장소 기록 영역의 엔진 형식 발주문이 필요해진다. 모든 저장소가 이 형식을 쓸 때만 사용자 층에 둔다.
- 사용자 층 `~/.claude/devenv.local.md`의 `## review-rounds`에 적은 `judge-triage: on`은 `dispatch close --triage`를 연다([발주 종결](#발주-종결) 참고). 기본은 꺼짐이고, 사용자가 손으로 적는다. 계정의 홈에서만 읽고 `HOME`이나 `--home`이 가리키는 폴더에서는 읽지 않는다. 다른 값, 둘째 줄, 읽을 수 없는 파일, 옛 이름의 파일, 프로젝트 층의 줄은 모두 꺼짐이다. 이 옵션은 프로젝트의 `## second-judgment` 레인이 `cross-critic`일 때만 열린다. 사용자 층 파일의 이름과 `judge-triage`라는 낱말이 함께 든 명령은 Bash 가드가 거부하므로 세션이 그 줄을 스스로 쓰지 못하고, 가드가 거부하지 않는 곳에서는 이 옵션이 열리지 않는다.

- main worktree의 발주문 `<records_root>/<area>/<name>-order.md` 1개를 읽는다. records_root는 `paths`가 푸는 값이다.
- 실패한 검사마다 `order: <reason>` 1줄을 출력한다. 하나라도 실패하면 exit 6이고, 통과하면 `order: PASS <name>`을 출력한다.
- 발주문은 검사를 실행한 저장소의 것이어야 한다(게이트는 호출한 저장소의 toplevel에서 검사를 실행한다). 다른 저장소의 발주문이나 git 밖 실행은 실패한다. `--dry-run`에서는 `order: note:` 1줄만 낸다.
- `--dry-run` 없이 통과한 발주는 한 번만 봉인한다. `<improve_root>/state/dispatch-seal/<name>.json`에 영역 폴더 모든 파일의 지문(`__pycache__`와 점으로 시작하는 부분이 든 경로는 뺀다), 쓰기 목록 트리마다의 HEAD, 로컬 브랜치, worktree 목록을 둔다. 봉인이 있으면 두 번째 호출은 exit 6이다. 메인 세션이 Bash로 실행하는 `--reseal <reason>`은 항목을 하나 덧붙이고, 게이트의 다음 호출이 그 항목을 한 번 받아 통과한다. 사용자가 발주의 권한 창을 거부한 뒤가 그 예다. `--dry-run`은 같은 판정을 내고 아무것도 쓰지 않으며 봉인이 있어도 통과한다. `--reseal`과 함께 주면 사용법 오류(exit 2)다. 봉인에는 절대 경로·등록부와 발주문 글·worktree 목록이 들므로 git이 무시하는 자리에만 쓴다. git이 봉인 경로를 무시하지 않으면(추적되는 improve_root) `order`는 `improve_root must be git-ignored`와 함께 exit 3으로 끝나고 아무것도 쓰지 않는다. `--reseal` 사유는 제어·형식 문자가 없는 한 줄이다. 아니면 exit 2다. 봉인과 재봉인 항목은 검사가 읽은 발주문 바이트를 기록한다. 검사하는 사이에 발주문 파일이 바뀌었으면 `order`는 exit 6으로 끝나고 아무것도 쓰지 않으며 검사를 다시 돌리라고 말한다.
- `dispatch audit <area folder>`는 등록부 행 없이 종결된 발주와, 이 영역에 봉인된 발주인데 종결 표지가 없거나 버린 표지인 Completed 등록부 행을 나열한다(각각 exit 6). 봉인했지만 종결하지 않은 발주와, 종결한 적이 있으나 마지막 종결이 통과하지 못한 발주는 표시만 한다. 그 영역의 다음 `dispatch order`도 앞의 두 경우에 실패한다. `--dry-run`에서는 git이 무시하지 않는 improve_root를 `order: note:` 줄 하나로 알린다.
- 등급 안: 구현 단계 발주문이면 `order`가 쓰기 목록과 그 넓힘 줄(「쓰기 목록 확대」, `KO_LABELS` "widen")의 경로를 한 번씩, 아래에서 처음 맞는 규칙으로 가른다.
  - records_root 아래 경로(반환 파일 포함)는 세지 않는다.
  - 경로 항목은 종결이 읽는 대로 읽는다. 백틱 없는 넓힘 항목도 같다.
  - 경로나 그 트리 머리에 `<ROOT>` 같은 자리 표시가 남은 경로와, 읽다가 오류가 난 항목(없는 사용자의 `~` 등)은 미해결이고 실패 줄이 그 항목을 이름한다. 그 밖은 미해결이 아니다.
  - 발주문이 이름한 트리(엔진 저장소, 트리 머리, 작업 트리 줄, worktree 항목) 아래의 경로는 git에 묻기 전에 그 가운데 가장 깊은 트리를 기준으로 읽는다. 그래서 아직 없는 트리, `~`로 시작하는 트리 머리, 다른 저장소 안의 트리가 모두 같게 읽힌다. 이름한 트리 밖의 절대 경로나 `~` 경로는 글자로 가르고 게이트 경로가 되지 않는다.
  - 같은 경로의 두 철자(`pkg`와 `pkg/`)는 한 번만 세고, 하나라도 끝이 `/`면 폴더 항목이다.
  - 폴더 항목(끝이 `/`이거나 있는 폴더를 가리킴)은 tests 폴더 아래면 시험, docs 폴더나 rules 폴더 아래면 문서, 그 밖은 코드 경로 둘로 센다.
  - tests 폴더 아래 파일이나 이름이 `test_*.py`·`*_test.<확장자>`·`*.test.<확장자>`·`*.spec.<확장자>`인 파일은 시험이다.
  - 확장자로 코드가 아닌 문서·규칙 문서는 문서다. 그 밖은 모두 코드다(코드 확장자, 가를 수 없는 확장자, settings 파일).
  - 등급 안은 게이트 경로가 하나라도 있으면 ④, 아니면 코드 경로 둘 이상 ③, 코드 경로 하나나 시험만 ②, 그 밖은 ①이다.
  - 발주문이 이름한 작업 트리의 폴더가 아직 없으면 경로의 글자만으로 가르고, 폴더 항목인지는 끝의 `/`로만 본다. 경로만 읽고 파일 내용은 읽지 않는다.
- 게이트 경로: 프로젝트가 자기 프로젝트 층 `.claude/devenv.local.md`에, 또는 로컬 파일에 그 절이 없으면 주 작업 트리의 추적 프로젝트 파일 `.claude/devenv.md`에(「규칙 층」 참고) 한 줄에 glob 하나씩, 저장소 최상위 기준 상대 경로로 선언한다.
  ```
  ## grade-gates
  gate: scripts/dispatch_*.py
  gate: src/**/auth/*.py
  ```
  - `*`와 `?`는 경로 조각 하나 안에서만 맞고 `**`는 조각을 넘는다. 그래서 `gate: src/*.py`는 `src/sub/x.py`에 맞지 않는다.
  - 폴더 항목은 glob의 고정 앞머리(와일드카드가 든 조각 앞의 조각들)의 위나 아래에 있으면 게이트 경로다. `scripts/hook_*.py`의 고정 앞머리는 `scripts`이므로 `scripts/hooks_old/`는 게이트 경로다.
  - `/`로 끝나는 glob은 그 폴더 아래 전부다. `gate: scripts/`는 `scripts/**`로 읽는다.
  - 절 안의 다른 줄, 빈 glob, 절대 경로 glob, `..` 조각이 든 glob, 공백이 든 glob(덧붙인 설명 포함)은 구현 발주문을 실패시키고 그 줄 번호를 말한다.
  - 사용자 층의 같은 절은 읽지 않고, `order`가 그것을 알리는 `order: note:` 줄을 낸다. 절이 없으면 게이트 경로는 없고, 등급 ④는 메인 세션이 머리에 적을 때만 생긴다. 엔진은 자기 게이트 모듈 목록을 갖지 않는다.
- 머리 등급: 구현 발주문의 머리 등급이 등급 안보다 낮으면 실패한다. 첫 `##` 제목 위에 까닭을 적은 「등급 내림」 줄(`등급 내림: <까닭>`, `KO_LABELS` "lowered") 하나가 있으면 통과한다. 그 줄이 비었거나 두 번 나오면 실패한다.
  - 머리 등급이 등급 안보다 높으면 그대로 통과한다.
  - 미해결 경로는 발주문이 무엇을 적든(「등급 내림」 줄 포함) 실패한다.
  - 「등급 애매」 줄은 더 읽지 않고 필수 줄도 아니다. 예전의 경고 W1~W3도 없앴다. 이 실패와 프로젝트의 게이트 경로가 그 자리를 맡는다.
  - `close --order-amended`는 넓힘 줄과 지금의 게이트 경로로 등급 안을 다시 내고 같은 규칙으로 실패한다. 그 옵션이 없는 종결은 다시 내지 않는다. 종결은 「발주 뒤 변경」 제목 아래 덧붙인 글만 받으므로, 넓힘 때문에 등급 안이 올라갔으면 종결 전에 머리 등급을 올리거나 「등급 내림」 줄을 적고 `--reseal`한다.
- 등급 안 줄: 구현 발주문은 PASS 줄(실패면 마지막 실패 줄) 바로 다음에 `grade: proposed <등급> (<까닭>) · header <등급>` 줄 하나를 받는다. 등급 안이나 머리 등급을 읽지 못하면 그 자리에 `unavailable`을 적는다.
  - 까닭은 `docs only`·`tests only`·`no paths`·`1 code path`·`<k> code paths`·`1 gate path`·`<k> gate paths`·`1 unresolved path`·`<k> unresolved paths`·`grade-gates not read`·`path read error` 가운데 하나다. 엔진의 낱말과 숫자뿐이고 경로나 발주문의 글은 싣지 않는다.
  - exit 3에는 등급 안 줄을 내지 않는다.
- 경고 W4: 구현 단계 발주문이고 등급 ①~③인데 「상향 근거」 줄(영어 `Upgrade basis`)에 값 ① 또는 1이 있으면 `order`가 등급 안 줄 뒤에 `WARNING:` 줄 하나를 출력한다. 종료 코드는 `--dry-run`이 있든 없든 바꾸지 않는다. 값은 `·`·`,`·`/`로 나누고 괄호 안은 읽지 않으며, 값의 첫 토큰만 센다. 「1차」의 1은 세지 않는다.
  - 머리의 「등급」과 「상향 근거」는 같은 기호 ①~④를 쓰지만 척도가 다르다. 등급은 발주의 검수 구조를 정하고, 상향 근거는 구현자를 상향 tier로 띄운 이유를 적는다.
  - 경고를 판정하다 오류가 나면 `WARNING: grade warnings skipped (<오류 종류>)` 한 줄을 출력하고 종료 코드는 그대로 둔다.
- 작업 트리 브랜치 경고: 구현 발주문이 통과했는데 `작업 트리` 줄이 backtick으로 적은 브랜치(`A-Z a-z 0-9 . _ / -`로만 된 이름)가 쓰기 목록의 브랜치 항목에 없으면, `order`가 그 브랜치에 종결 전 커밋이나 합치기가 생기면 종결 검사가 실패한다는 `WARNING:` 줄을 하나 더 낸다. 발주문 글만 읽고(git은 부르지 않는다) 종료 코드는 바꾸지 않는다. 메인이 종결 뒤에 커밋하는 발주라면 브랜치를 빼 두는 것이 맞다.
- 봉인 안내: 구현 발주문의 봉인 단계가 통과하면(첫 봉인, 재봉인 항목, 그 항목을 쓰는 호출) `order: note:` 줄 하나를 낸다. 고정으로 봉인한 영역 파일 수, 그 뒤 종결을 실패하게 하는 것(발주문 변경, 쓰기 목록 밖 `<이름>-*` 파일 변경, `_registry.md`·`_tech-debt.md`의 줄 삭제나 수정, 출처 없는 새 파일), 바뀐 발주문을 푸는 길(「발주 뒤 변경」 절 제목 `KO_LABELS["after"]` 아래 덧붙인 글만 종결 때 `--order-amended`로, 그 밖의 변경은 `--reseal`로), 반환을 받으면 바로 `close --dry-run`을 돌리라는 것을 적는다. 이 줄은 게이트가 넘기는 300자 안에 든다.
- 발주문 형식의 줄 머리는 `dispatch_check.py`의 `KO_LABELS`·`KO_WORDS`에 든 한국어 낱말이다. 코드 펜스 안의 줄은 읽지 않는다.

| 검사 | 거부하는 경우 |
|---|---|
| 필수 줄 | 제목·머리·목표·등급 사유·역할·쓰기 목록 줄이 각각 1번이 아님(등급 애매 줄은 있어도 없어도 된다), 종결 조건 절에 `- C<n>` 행이 없음, 목표 줄에 조항 표시가 없음, 이름 끝이 `-judge`·`-goal`·`-main`이거나 이름이 `main-`으로 시작함 |
| 자리 표시 | `dispatch plan`이 쓰는 목록의 자리 표시가 어느 줄에든 남음. 모든 단계에서, 종결의 검사에서도 거부하고, 실패 줄은 줄 번호만 싣는다(「발주문의 틀 쓰기」 참고) |
| 영역 폴더 | `<records_root>/<area>/`가 폴더가 아니거나 발주문을 바로 아래에 두지 않음 |
| 머리와 역할 | 머리 줄이 영역·등급(①~④)·단계가 아님, 역할 줄이 `<id> · <model> · <effort>`가 아님 |
| 종결 조건 행 | 행이 `- C<n> · <kind>: <body> → <expectation>`이 아님, 번호가 겹침, 기대가 그 종류의 문법 밖임 |
| run 행 | 백틱 밖 글, 셸 연결자 토큰, 허용 밖 프로그램(`test`·`grep`·`python`·`git` 읽기 하위 명령·`uv run`만 허용), 트리 이름 빠짐, `discover -t`, 형제 모듈을 import하는 `tests.<module>` |
| verdict 행 | 등급 ①의 판단 행, 등급 요구보다 적은 구현 판정문 경로, `<name>-verdict.md`(등급 ④는 `<name>-judge-verdict.md`도)가 아닌 경로, `main-*.md` 메모 |
| live 행 | `live` 행이 백틱으로 적은 쓰기 목록의 브랜치 하나와 1 이상의 수를 적은 `green >= <n>`이 아니거나 둘째 `live` 행임, 구현 발주문에 `## live-gate`가 건 경로가 있는데 그 경로가 있는 브랜치의 `live` 행이 없음, `## live-gate`의 잘못된 줄([실물 결과](#실물-결과) 참고) |
| 선행 검토 | 등급 ③·④ 구현인데 목표 검토 판정문의 가장 늦은 `.r<N>` 파일 둘째 줄이 H 0이 아니거나, H 0이지만 그 파일의 sha256이 회차 장부에서 그 키의 마지막 회차와 다름(기록한 행이 없으면 까닭이 `review record`를 말하고, 다른 파일이 마지막 회차이면 그 회차를 말한다. 장부를 읽지 못해도 거부한다). 다른 단위의 기록된 판정문도 쓸 수 있다. 종결도 같은 것을 검사하되, H 0 판정문은 그 발주 자신의 봉인에서 기준 항목에 든 것과 바이트가 같으면 장부 없이 통과한다. 이어받는 발주는 이름만으로 적은 부모 발주로 보고, 검사하는 발주의 등급으로 판정한다. 판정문은 영역 폴더 바로 아래에 있고 이름이 `<order>-goal-verdict.md`나 `<order>-goal-verdict.r<N>.md`다. 등급 ③은 H가 0보다 커도 영역에 그 판정문 발주의 `main-<order>.md`가 있고(내용은 읽지 않는다) 회차 장부가 가장 늦은 파일을 그 키로 기록했으면 회차 상한 전에도 통과한다. 봉인과 종결이 같다. 등급 ④는 H가 0보다 크면 `order`를 통과하지 못한다. 등급 ④ 발주의 종결은 예전 규칙(그 메모, 그 장부 행, 상한 이상의 회차 수)을 지키므로, 그 규칙으로 봉인한 발주도 종결된다 |
| 머리 등급 | 구현 단계에서 「등급 내림」 줄 없이 머리 등급이 등급 안보다 낮음, 「등급 내림」 줄이 비었거나 두 번 나옴, 미해결 쓰기 목록 경로, 프로젝트 층 `## grade-gates`의 잘못된 줄 |
| 올린 계기 줄 | 선택 줄이다(첫 `##` 제목 위. 목록 표지·들여쓰기·`**` 굵게·전각 콜론·콜론 앞 공백은 같은 라벨로 읽는다). 줄이 2번 나옴, `<T1\|T2\|T3> · <근거 경로> · 더한 것: <값>` 형식이 아님(T1은 구현 뒤 검수 1, T2는 둘째 판정 1, T3는 계획부터 다시), 근거 경로(저장소 루트 기준 상대 경로, 적은 그대로 판정)가 영역 폴더 바로 아래 실재하는 `<name>-return.md`나 `<name>-verdict*.md` 파일이 아님, 또는 영역 폴더 밖 파일을 가리키는 링크임 |
| 쓰기 목록 | 문법 밖 항목이 있음, 읽을 수 없는 항목이나 트리 머리가 있음(없는 사용자의 `~` 등), 또는 반환 파일 `<name>-return.md`가 없음 |
| 반환 줄 머리 | 쓰기 목록에 반환 파일이 있는데 발주문 본문에 종결 검사가 반환에 요구하는 줄 머리 `주요 결정과 이유`·`더 나은 길` 가운데 하나라도 없음(`order`에서만 본다. `--reseal`도 이 검사를 받으므로, 이 검사 전에 봉인한 열린 발주문은 두 줄 머리를 더한 뒤에 재봉인한다. 종결 검사는 발주문의 이 낱말을 보지 않는다) |
| 개선 층 | improve_root 아래 발주문인데 git이 프로젝트 층 파일과 발주문을 무시하지 않음 |
| 등록부 | 같은 영역의 발주가 등록부 행 없이 종결됨 |

- 한계: run 행 검사는 셸 연결자만 막는다. `python`을 포함해 허용한 프로그램이 실행 중에 하는 일은 판정하지 않는다.
- 한계: run 행 검사는 토큰만 읽는다. 값을 받지만 목록에 없는 `uv run` 옵션(`--config-file`)은 플래그로 읽어 다음 낱말을 프로그램으로 본다. git 설정(`diff.external`·`core.fsmonitor`)은 허용한 읽기 하위 명령이 프로그램을 실행하게 만들 수 있다. 따옴표 안 값도 일반 토큰으로 판정한다. 그래서 `grep -n "<"`는 연결자로 거부하고, 트리 이름은 어느 인자에 있어도 트리를 적은 것으로 센다.
- `Order file:` 줄은 어느 호출에서든 검사를 돌리므로 봉인에 걸린다. 실행자 발주 호출에만 쓴다. 같은 줄을 받은 검수·재실행 레인은 거부된다(exit 6).
- 한계: Agent 게이트의 봉인 확인은 봉인 파일 `<이름>.json`이 있는지만 보고, 그 이름에는 영역이 없다. `## dispatch-check` 명령이 없는 저장소에서는 다른 영역에 봉인된 발주문과 이름이 같은 발주문이 게이트를 지나고, 그 종결 검사가 `seal of <name> belongs to <area>`로 실패한다.
- 서브에이전트가 Bash로 부른 `dispatch order`·`dispatch close`·`dispatch merge`·`dispatch live record`·`dispatch plan`은 `hook_read.py`가 거부한다. `--reseal` 없는 `dispatch order --dry-run`, `dispatch plan --dry-run`, `dispatch_check.py plan <area folder> <name> --role review|judge|goal`, `dispatch audit`은 통과한다(「증거 보호」 참고).

#### 발주 종결
`dispatch close <order file> [--judged C<n>,...] [--order-amended] [--timeout <seconds>] [--sorted <key>,... --reason <text>] [--triage r<round>:<commit | TD-n>=<H numbers>,...] [--dry-run]`는 종결 검사다. 메인 세션이 반환을 읽은 뒤, 등록부 행을 쓰기 전에 실행한다. 실패한 검사마다 1줄, 종결 조건 행마다 1줄(`C<n> · <kind> · PASS|FAIL|CONFIRMED · <detail>`)을 출력하고 끝에 `close: PASS`를 낸다. 실패하면 `close: FAIL <n>`과 exit 6이다. 통과하면 종결 표지 `<improve_root>/state/dispatch-seal/<name>.closed`를 쓰고 다음에 실행할 등록부 명령(`close: next:`)을 출력한다.

- 전체 시험을 돌리는 행은 도구 호출 1번의 제한 시간을 넘을 수 있다. `close`는 백그라운드로 실행하고 로그를 본다.
- `close --dry-run`은 run · grep0 · files0 행을 돌리지 않고 종결 표식과 종결 실패 기록을 쓰지 않으며, 나머지 검사가 모두 통과할 때만 종료 코드 0으로 끝난다.
  - `close`가 찍는 줄을 `close: next:` 없이 같은 순서로 찍고, 끝에 `close: DRY-RUN PASS (<k> rows not run)`(종료 코드 0) 또는 `close: DRY-RUN FAIL <f> (<k> rows not run)`(종료 코드 6)을 낸다. 돌리지 않은 행은 `<k>`에 들고 `<f>`에는 들지 않는다.
  - `--abandon`을 뺀 `close`의 모든 옵션을 받는다(`--abandon`과 함께 쓰면 사용법 오류다). 긴 행을 돌리기 전에 반환 · 봉인 · 검수 판정 검사를 먼저 본다.
  - 이 옵션이 없는 `close`도 행보다 앞선 검사(발주 · 봉인 · 영역 폴더 · 쓰기 목록 · 반환)가 실패하면 run 행을 스스로 돌리지 않는다(아래 run 행 참고). 판정 · live · 등록부 · 판단 행의 실패로는 멈추지 않으므로, 그것을 run 행보다 먼저 보여 주는 것은 `--dry-run`뿐이다.
- `--order-amended`가 있으면 발주문은 `## 발주 뒤 변경` 제목 뒤에 덧붙인 글로만 바뀔 수 있다. 그 절의 `쓰기 목록 확대:` 줄은 쓰기 목록에 더한다.
  - 확대 줄은 쓰기 목록과 같은 문법으로 읽는다. 항목은 트리 머리가 가리키는 트리에만 더한다.
  - 트리 머리가 없는 줄은 엔진 저장소만 넓힌다.
- 영역 폴더에서 `__pycache__`와 점으로 시작하는 부분이 든 경로(도구 상태 폴더, 점 파일)는 뺀다.
- `--sorted <key>,...`와 `--reason <text>`는 메인 세션이 가른 쓰기 목록 실패를 확인한다. 다른 레인의 커밋이나 메인 세션 자신의 합치기가 그 예다.
  - 키는 브랜치 이름·worktree 경로·`<tree>:<path>`·트리다. 트리는 그 트리의 경로 전부를 덮는다.
  - 확인한 줄은 `close: CONFIRMED (--sorted):`로 보이고, 키마다 `close: sorted key <key>: <n> lines` 줄이 나온다. 종결 표지에는 키·사유·확인한 줄을 남긴다.
  - 대조하지 못한 줄(쓰기 목록 트리·다른 worktree·브랜치 목록·worktree 목록·브랜치 커밋 수)은 확인할 수 없다.
- `--triage r<회차>:<갈 곳>=<H 번호>,...`는 바깥 검토 도구가 낸 둘째 판정에 H가 남은 발주를 닫는다. 메인 세션이 그 회차의 H가 저마다 어디로 갔는지 적으면 `<name>-judge-verdict.md`의 행이 `CONFIRMED`가 된다. 행은 H의 수를 그대로 보이고 H 0으로 적지 않는다. 예: `--triage 'r1:69afde1=H1-H4+H6,TD-118=H5/stall'`. 사용자가 열기 전에는 꺼져 있고(`judge-triage: on`, [발주문 검사](#발주문-검사) 참고), 이 옵션이 없는 종결의 출력은 전과 같다.
  - 갈 곳은 그 지적을 고친 커밋이거나 영역 `_tech-debt.md`의 `TD-<n>` 줄이다. 판정문이 번호를 붙인 H는 저마다 한 곳에 한 번만 간다. 번호 붙은 H 줄이 장부의 H 수와 다르면 가를 수 없다. 그 발주는 `--abandon`으로 버리고, 이미 닫힌 적이 있으면(`--abandon`이 거부한다) 둘째 판정의 다음 회차를 기록하거나 등록부 행을 Superseded로 적는다. 판정문은 `.xv`의 실행기 장부가 그 sha256으로 담은 답이어야 한다. 그래서 다른 판정 레인이 낸 판정문은 지금 프로젝트가 어느 레인을 적었든 가를 수 없다.
  - 커밋은 쓰기 목록의 브랜치에 있고, 판정을 기록한 뒤에 만들어졌고, 첫째 검수의 마지막 회차가 그 뒤에 H 0으로 기록되었을 때 받는다(같은 초는 뒤가 아니다). 회차 상한이 2 이상이면 첫째 검수 회차 하나를 둘째 판정 뒤로 남겨 둔다. 상한이 1이면 남길 회차가 없으므로, 회차는 그 거부 글이 대는 길(면제 질문, 사용자가 올리는 상한, 서 있는 구조 검토)로 연다.
  - 부채 줄은 `records debt`가 썼고, 열려 있고, 글에 그 H 번호가 있고 값이 있는 `Basis:`가 한 낱말로 서 있고, `Impact:`가 하나이고 그 값이 `medium`이나 `low`이고, source가 그 판정문의 파일 이름일 때 받는다.
  - 묻지 않고 부채 줄로 갈 수 있는 H는 둘뿐이다. 하나는 닫힌 형식 하나로 적힌 줄의 H다. 줄에 `class:`가 하나뿐이고, ` · ` 바로 뒤(`[H new]` 같은 회차 표시는 사이에 있어도 된다)이면서 인용이나 백틱 밖에 있고, 거기서 다음 `origin:`까지의 글이 끝의 쉼표 · 마침표 · ` ·`를 떼고 통째로 `stall`·`멈춤`·`doc mismatch`·`문서 어긋남` 가운데 하나여야 한다. 부류가 둘이거나, `origin:` 앞에 다른 글이 있거나, `origin:`이 없거나, 줄 어디에든 `regress:`나 `quote:`가 어떤 철자로든 있으면 이 형식이 아니다. 다른 하나는 `regress:` 칸이 있고 줄 어디에도 `class:`가 없으며 메인 세션이 번호 뒤에 `/stall`이나 `/doc`을 적은 H다. 그 밖의 H는 고치거나, 그 지적 하나에 대한 사용자의 답을 받는다. 지적마다 따로 띄운 질문 창이 그 지적을 고치지 않고 넘긴다고 말하고 `<name>-judge-open-H<n>`과 `round <회차>`를 적으며, `exempt-record`가 `Run round <회차> once`라는 답을 남긴다.
  - 행은 커밋마다 H의 수와 그 두 부류가 아닌 H(`heavy`)를, 부채 줄마다 H와 적은 부류와 사용자의 답을 보인다. 종결 표지는 이것을 `triage`에 남기고, `dispatch merge`와 Completed 행은 더 묻지 않는다. 종결을 다시 칠 때마다 옵션도 다시 준다. 표지를 건드리지 않는 `--dry-run`으로 먼저 돌려 본다. 옵션이 열려 있지 않으면 종결은 까닭을 말하고 아무것도 검사하지 않은 채 exit 6으로 끝나며, 이미 닫힌 발주는 닫힌 그대로다.
- `--sorted` 없이도 종결은 엔진 병합(`dispatch merge`, [닫힌 발주 병합](#닫힌-발주-병합) 참고)이 들여온 줄을 스스로 확인한다.
  - 봉인 옆 병합 기록 `merges.jsonl`을 읽고, git 공통 폴더가 이 저장소의 것이고 이 봉인 항목 뒤에 만들어졌으며 그 발주가 닫혀 있고 버려지지 않았고 맺음 줄이 바로 뒤에 붙은 기록만 쓴다. 두 줄 모두 줄바꿈으로 끝난 온전한 줄이어야 한다. 쓰기를 끝내지 못한 기록은 읽지 않는다.
  - 쓰기 목록의 트리는 다음일 때만 그런 병합으로 움직였다고 본다: 봉인 항목이 그 트리가 올라 있던 브랜치(`on`, 이름을 줄이지 않고 읽는다. 이 판 전에 쓴 봉인에는 없다)를 적었고, 봉인의 브랜치 목록이 그 브랜치를 그 트리의 봉인 때 HEAD로 적었고, 트리가 지금도 그 브랜치 위에 있고, 그 브랜치가 이 발주의 브랜치 항목이 아니며, HEAD에서 첫 부모를 따라 봉인 때 HEAD에 닿는 길의 커밋이 모두 기록이 적은 병합(두 부모가 정확히 그것, 그 브랜치, 이 트리)이다.
  - 그러면 그 브랜치가 봉인 때 커밋에서 HEAD로 움직였다는 줄을 확인하고, 그 트리의 경로 줄 가운데 경로가 그런 기록의 `paths`에 있고 서브모듈 포인터가 아니며 봉인 때와 지금 모두 `git status`에 없는 줄을 확인한다.
  - 봉인 뒤에 새로 생긴 작업 트리의 줄도, 그런 길 위의 기록이 가리키는 닫힌 발주의 종결 표지가 그 작업 트리 뿌리를 기록의 브랜치의 `tree`로 적었고, 그 HEAD가 기록의 `tip`이며, `git status`(서브모듈 설정이 변경을 숨기지 않게)가 비어 있고, git이 그 경로를 그 뿌리에 있는 이 저장소의 체크아웃으로 읽으면 확인한다. 이 봉인 뒤에 만든 병합한 발주의 레인 작업 트리가 그것이다. 그 줄은 그 기록이 든 길의 트리에 기대며, 종결 끝에 그 트리를 함께 다시 읽는다. 그 트리의 줄을 `--sorted`로 가렸어도 같다.
  - U+FFFD·제어 문자·형식 문자·백슬래시가 들었거나 앞뒤에 빈칸이 있는 브랜치나 경로 이름은 확인하지 않는다. git log가 이름을 온전히 주지 않는 커밋(끝에 줄바꿈이 있는 이름, 캐리지 리턴, UTF-8이 아닌 바이트)이 든 트리는 경로 줄을 하나도 확인하지 않는다. 생기거나 사라진 브랜치의 줄, 이 발주의 브랜치 항목의 줄, 사라진 작업 트리의 줄도 확인하지 않는다. 이름과 경로는 git에서 바이트로 읽고 git의 구분자로만 나누며, 실패 줄은 예전과 같게 읽힌다.
  - 확인한 줄은 `close: CONFIRMED (auto: engine merge <12자> of <발주>):`로 보인다. 종결 끝에(행을 돌린 뒤) 확인이 기댄 모든 트리와 확인한 모든 작업 트리를 다시 읽는다. `git status`를 모두 먼저 읽고, 그다음 HEAD·브랜치·체크아웃을, 맨 마지막에 정확한 ref로 브랜치의 끝을 읽은 뒤 표지만 쓴다. 하나라도 바뀌었거나 읽지 못하면 그것에 기댄 줄들은 실패로 남고, 확인한 경로가 지금 `git status`에 있으면 그 경로 줄이 실패로 남는다. 병합 기록이 있든 없든, 종결 처음에 HEAD를 읽은 쓰기 목록 트리는 모두 그때 다시 읽는다. 종결 도중 HEAD가 움직였거나(처음 HEAD로 읽은 log가 놓치는 다른 세션의 커밋) 읽지 못하면 `close: <tree>: HEAD moved during the close (<12자> to <12자>); close it again`이고, `--sorted`로 확인할 수 없는 실패다. 서브모듈인지 읽지 못한 경로는 확인하지 않고 그 경로를 적은 `close: main to sort: auto:` 줄을 낸다. 엔진의 git 호출은 교체 객체(`refs/replace`)를 읽지 않는다. `--sorted`를 먼저 적용한다.
  - 쓸 수 있는 기록이 있는데 실패 줄이 남은 트리가 그렇게 움직였다고 볼 수 없으면 `close: main to sort: auto:` 줄로 까닭을 낸다. 읽지 못한 기록 줄(너무 깊게 겹친 줄 포함)은 그런 줄 하나에 수로 센다. 쓸 수 있는 기록이 없으면 출력과 종료 코드는 이전과 같다.
- 행을 돌리는 동안 트리가 움직인 것 말고는 걸린 것이 없는 종결은 스스로 처음부터 한 번 더 읽는다. 규칙은 같으므로 그사이 `dispatch merge`가 한 병합은 확인되고 발주가 닫힌다. 기록해 둔 행은 다시 돌리지 않아(아래 「기록한 run 행」) 몇 초면 끝난다. 이때 출력은 `close: main to sort: <tree> moved during the close (<12자> to <12자>); everything was read again`으로 시작한다.
  - 한 번만, 그리고 다음이 모두 맞을 때만 그렇게 한다: 모든 행이 통과했고(`--judged`에 없는 판단 행은 통과한 것이 아니다), `python`을 부르는 run 행이 모두 기록되었고, `--sorted`를 주지 않았고, 움직인 트리가 작업 트리 줄의 트리가 아니며, 발주문의 글과 봉인의 마지막 항목이 처음 읽은 것과 같다. 아니면 `HEAD moved during the close`로 끝나고 까닭을 `close: main to sort: not read again: <까닭>` 한 줄로 낸다.
  - 두 번 읽는 사이에 그 트리는 엔진 병합으로만 움직였어야 한다. 손으로 한 병합은 실패하고, 그 경로와 브랜치를 함께 열린 다른 발주가 적었어도 그렇다. 움직였다가 처음 자리로 되돌아온 트리도, 두 번 읽는 사이에 바뀐 발주문이나 봉인도 실패다.
  - `--sorted`를 주었으면 무엇이 움직였는지 본 뒤 같은 명령을 다시 친다. 움직이기 전에 준 키로는 아무도 보지 않은 것을 확인하게 되기 때문이다.
- 통과한 종결은 종결 표지에 `common`(저장소의 git 공통 폴더), `branches`(브랜치 항목마다 `tip`: 검사가 읽은 커밋, 사라진 브랜치는 null. `tree`: 그 끝에서 그 브랜치에 올라 있던 쓰기 목록 트리가 `git worktree list`가 적는 작업 트리의 뿌리이고 그 자리에서 읽은 git 최상위와 공통 폴더가 그 뿌리와 이 저장소의 것일 때 그 경로, 아니면 null(작업 트리의 하위 폴더나, 낡은 등록 자리를 차지한 다른 체크아웃은 아니다). `paths`: 그 트리의 쓰기 목록 경로와 확대 줄. 그 트리는 행을 돌린 뒤 표지를 쓰기 직전에 다시 읽는다. 커밋하지 않은 추적 파일 변경이 있거나 `git status`를 읽지 못하면 `tip`은 null이고 `uncommitted`가 참이다. git이 추적하지도 무시하지도 않는 파일(행이 남긴 파일 포함)이 있거나 그 목록을 읽지 못하면 `tip`은 null이고 `untracked`가 참이다. 브랜치가 움직였거나 트리가 그 브랜치를 떠났으면 `tip`은 null이다. 그 발주는 그것을 정리하고 다시 닫기 전에는 엔진으로 병합하지 못한다), `list`(종결이 견준 발주문 글의 쓰기 목록, 조각 그대로), `auto`(스스로 확인한 줄마다 키·줄·병합 커밋), `first_closed`(그 발주가 처음 닫힌 시각, 다시 닫아도 그대로)도 쓴다. 닫힌 발주가 다른 발주의 봉인 뒤에 닫혔는지는 `first_closed`로(온전히 읽힌 표지에 그 키가 없으면 표지 파일의 시각으로) 판정하므로, 다시 닫았다고 그 사이에 봉인한 발주를 가리지 않는다. 온전히 읽지 못한 표지는 아무것도 가리지 않고, 종결이 `close: main to sort:` 줄로 그렇다고 말한다. 그 발주를 다시 닫으면 그런 줄과 함께 `first_closed`를 0으로 쓴다. 커밋이 있는 저장소에서 HEAD를 읽지 못한 쓰기 목록 트리는 `close: <tree>: cannot be checked (HEAD cannot be read)`다.
  - 닫힌 발주는 다른 발주의 줄을 그 `list`로 가린다. 그래서 닫힌 뒤의 재봉인은 가림을 넓히지 않는다. `list`가 없는 표지는 예전처럼 가린다.
- 재봉인한 발주의 기준선은 `--reseal`이 쓴 마지막 항목(비지 않은 사유가 있는 항목)이다. 첫 항목 뒤에 사유 없는 항목이 있으면 `close: seal entry without reason`으로 실패한다.
- 재봉인은 레인이 그 전에 바꾼 것에 쓰기 목록을 열어 주지 않는다. 쓰기 목록의 트리가 이 발주의 브랜치 항목 위에 있거나 이 저장소의 딸린 작업 트리(메인 worktree가 아님)이면, 종결은 그 트리를 처음 적은 봉인 항목과도 견준다. 커밋했든 안 했든 그 봉인 때와 다르게 남아 있는 목록 밖 경로는 `close: <tree>: <path> changed outside the write list before the last reseal`로 실패한다. 몇 번 재봉인했든 브랜치를 고쳐 썼든 같고, 되돌린 경로는 실패하지 않는다. git이 견주지 못하면(첫 봉인의 커밋이 사라짐) `close: <tree>: cannot be checked (git cannot compare it with the first seal)`이고 어떤 키로도 확인하지 못한다.
  - 푸는 길은 셋이고 그 줄이 댄다: 쓰기 목록에 그 경로를 넣고 재봉인, 되돌리는 커밋을 더하고 재봉인, `--sorted <tree>:<path>`로 확인. 재봉인한 뒤에는 브랜치 항목이 다음 커밋(또는 `--sorted <branch> --reason <text>`)을 요구하고, 레인이 반환을 다시 쓴다. 다시 해도 견줄 수 없는 트리의 줄은 손으로 끝내는 길을 댄다. 재봉인할 때 쓰기 목록에서 뺀 경로는 그 전의 변경도 실패하므로, 수정 패스의 발주는 목록을 좁히지 않고 더하기만 한다.
  - 트리는 쓰기 목록이 부르는 이름이 아니라 경로로 찾고, 옮긴 트리는 정체로 찾는다. 봉인은 작업 트리마다 git 폴더의 경로와 그 폴더의 inode를 적어 둔다. 첫 항목에 없는 트리가 이 발주의 브랜치 항목 위에 있으면(트리를 옮겼거나 재봉인에서 경로를 바로잡음) 첫 항목이 적은 그 브랜치의 커밋부터 견준다. 첫 봉인 때 이미 바뀌어 있던 파일은 어느 자리에 있었든 같은 트리의 기록에서만 읽는다. 지우고 다시 만든 트리나 옛 트리 옆에 베낀 트리는 그 기록을 받지 않는다. 이 판 전에 쓴 봉인에는 정체가 없고, 봉인이나 종결 때 git이 정체를 주지 못할 수도 있다. 그때는 경로와 브랜치로 읽는다. 이렇게 읽을 때, 옮기면서 브랜치까지 새것이 된 트리는 첫 항목의 트리 가운데 마지막 항목에 없고 작업 트리도 사라진 하나에서 읽으며, 둘 이상이면 읽지 않는다.
  - 다른 브랜치가 들여왔고 트리가 들여온 그대로 갖고 있는 것은 세지 않는다. 통합 브랜치처럼 첫 항목에 있고 이 발주의 브랜치 항목이 아니며 레인의 트리가 지금 서 있지 않고 이 발주의 어느 봉인 때도 서 있지 않았던(앞선 봉인에는 있고 마지막 봉인에는 없는 트리도 본다) 브랜치마다, 마지막 봉인 때의 커밋까지를 뺀다. 지역 브랜치보다 앞선 원격 브랜치(`origin/<브랜치>`)를 바로 합친 것은 실패하고, 그 줄이 다음 일을 댄다: 지역 브랜치를 그 커밋까지 옮기고, 재봉인하고, 다음 커밋을 더하고(또는 브랜치를 확인하고), 반환을 다시 쓰게 하거나, 그 경로를 키로 확인한다.
  - 첫 봉인 때 이미 고쳐져 있던 경로를 그대로 커밋한 것은 세지 않는다. 파일 모드가 바뀌었거나(봉인은 모드를 적지 않으므로 새 실행 파일도) 서브모듈 포인터이면 센다. 봉인된 발주문의 확대 줄은 `--order-amended` 없이도 세고, 첫 봉인 뒤로 함께 열린 발주가 적은 경로는 `close: other open order <name>:` 줄이다.
- 첫 항목과 기준선의 차이는 `close: main to sort: resealed:` 줄로 낸다. 트리 HEAD·트리마다의 `git status` 내용·브랜치·worktree·다른 worktree의 status 내용·영역 파일을 비교한다. 커밋은 HEAD 두 개로만 적고 경로 이름은 대지 않는다. 물음 파일이 있고 첫 봉인 항목이 인용 줄을 담은 발주를 재봉인했으면 종결은 기준선이 담은 규칙 파일 줄도 다시 읽어, 지금 다르게 읽히거나 읽지 못하는 줄을 메인이 가르도록 `close: main to sort: resealed: rules line <cite> ...`로 낸다. 줄만 보일 뿐이고 카드는 계속 봉인이 담은 줄로 판정하며 종료 코드는 바뀌지 않는다.
- `--order-amended`가 있으면 봉인한 발주문에 덧붙은 줄마다 `close: main to sort: amended: <line>`을, 넓어진 항목마다 `close: main to sort: amended: widened: <tree>: <item>`을 낸다.
- 봉인 때 이미 고쳐져 있던 경로를 같은 내용(HEAD와 작업 트리 모두)으로 커밋하면 다시 세지 않는다. 그런 경로마다 `close: main to sort: pre-seal: <tree>: <path>` 줄을 낸다.
- 합치기가 들여온 경로도 봉인 뒤 커밋의 다른 경로와 같이 센다. 쓰기 목록에 없고 엔진 병합으로 설명되지도 않으면(위) 실패하고, 메인 세션이 `--sorted <tree>:<path>`로 확인한다.
- 합치기 커밋이 두 부모를 합친 결과와 다르게 담은 내용(충돌 해결, 합치기에 넣은 변경)도 센다. `git merge-tree --write-tree`로 비교하므로 git 2.38 이상이 필요하다. 부모가 셋 이상인 합치기는 대조할 수 없다.
- 수정 패스는 커밋을 더하고 고쳐 쓰지 않는다. 고쳐 써서 마지막 봉인 때의 커밋을 더는 담지 않는 브랜치는 확인할 수 없어 종결이 실패하고, 어떤 키로도 확인하지 못한다. 재봉인하고, 그 위에 다음 커밋을 더하고(또는 `--sorted <branch> --reason <text>`로 브랜치를 확인하고), 레인이 반환을 다시 쓰면 이어 간다. 첫 봉인 뒤로 바뀐 목록 밖 경로는 그때도 실패한다. 확인할 수 없는 브랜치의 종결은 run 행을 돌리지 않으므로, 그런 브랜치를 손으로 병합하려면 먼저 그 행들을 돌려 보고 병합한 뒤 `--abandon`으로 발주를 버린다.
- git 명령이 실패하면 0이나 빈 목록으로 읽지 않는다. `close: branches: cannot be checked`·`close: worktrees: cannot be checked`·`close: branch <name>: cannot be checked`로 실패한다.
- 실패한 close는 봉인 옆 `<name>.close-fail`에 시각 한 줄을 덧붙인다. 발주가 종결되지 않았고 마지막 실패가 그 발주의 기준선보다 늦으면, 그 발주는 함께 열린 발주가 아니므로 다른 발주의 실패를 덮지 않는다.
  - 재봉인(수정 패스)은 그 전 실패를 풀어 준다. 종결된 발주는 지금처럼 종결 표지 시각으로 판정한다.
  - 그 발주는 고쳐서 close를 통과시키거나 `dispatch close <order file> --abandon --reason <text>`로 버린다.
  - `--abandon`은 `"abandoned": true`가 든 종결 표지를 쓰고, 상태가 Superseded인 등록부 명령을 출력한다.
  - `records add`는 이 영역에 봉인된 발주의 Completed 행을 종결 표지가 없거나 버린 표지일 때 거부한다.
  - 닫힌 발주를 다시 종결하면 close는 발주문을 읽기 전에 종결 표지에 `undone`(시각)을 먼저 적고, 통과한 종결만 그것이 없는 표지를 새로 쓴다. `undone`이 있는 동안 `dispatch merge`와 Completed 행을 거부하고, 그 발주를 등록부 행 없이 닫힌 발주로 세지 않으므로 재봉인할 수 있다. 다른 폴더에 둔 사본의 종결과 `--dry-run`은 표지를 바꾸지 않는다. 표지를 쓰지 못하면 아무것도 검사하지 않고 exit 3으로 멈춘다.
  - 한계: 강제로 끊긴 재종결도 실패로 친다. 다시 종결하면 풀린다.
- 물음 파일은 종결 때 읽는다. 쓰기 목록에서 영역 폴더의 `<발주 이름>-question.md` 항목이 물음 파일이다. 발주 검사는 발주문 글에서 `경로:줄`로 인용한 규칙 파일 줄(`rules` 폴더의 파일, `CLAUDE.md`, `premise` 절의 `rule-files`가 적은 파일, `~/.claude/rules/<name>.md`, `~/.claude/CLAUDE.md`)을 읽고 봉인 항목이 그 줄을 담는다. 종결은 카드를 봉인에 담긴 줄로만 판정하고, 재봉인한 발주의 종결은 그 줄을 다시 읽되 지금 다르게 읽히거나 읽지 못하는 줄을 메인이 가르도록 보이기만 한다. 물음 파일은 인용한 규칙 파일 줄마다 `` 규칙 문장: `<경로>:<줄>` 「<그 줄 전체>」 `` 줄로 그 줄 전체를 싣고, 규칙 줄이 지키는 것을 적는 `지키는 유형:` 줄과 동작이 닿는 것을 적는 `동작 유형:` 줄을 갖춰야 한다. 봉인에 없는 줄, 닫힌 목록 밖 경로, 줄 전체가 아닌 글은 exit 6과 `close: question:` 줄로 거부한다. 두 유형이 맞는지는 판정하지 않으며, 그 이름의 쓰기 목록 항목이 아닌 물음, `경로:줄` 없이 규칙 줄을 옮긴 글, 코드 블록 안의 인용은 보지 않는다. 이 검사 전에 봉인된 발주와 물음 파일이 없는 발주는 아무것도 요구받지 않는다.
- 물음 검사는 다음 표기를 읽지 않는다: 번호 뒤에 콜론이 오는 표기(`경로:4:`, `경로:4:7`), 백틱이 콜론 앞에서 닫히는 경로, `#L4`와 `:L4` 표기, 폴더나 파일 이름의 대소문자만 다른 경로, 한글 폴더 이름 바로 뒤에서 시작하는 경로(절대 경로로 읽혀 닫힌 목록 밖으로 거부된다). 여러 줄에 걸친 규칙은 인용한 한 줄로, `4-6` 같은 범위는 첫 줄로 판정한다. 물음 파일에서 줄을 끝내는 글자가 든 줄, 2 MiB를 넘는 파일, 한 발주의 100개를 넘는 인용은 읽지 않고, 물음 파일이 있는 발주는 그 때문에 거부된다. 재봉인은 규칙 파일이 그 뒤에 바뀌었어도 기준 항목이 담은 줄을 그대로 옮긴다. 저장소 밖(사용자 층은 `~/.claude` 밖)으로 가는 링크인 규칙 파일이나 폴더는 읽지 않는다: 그 파일을 그 자리 안의 보통 파일로 둔다(거부 글이 그렇게 말한다). 봉인이 인용한 줄을 읽지 못했으면 종결 거부 글은 봉인이 적은 이유를 싣는다. 한 발주의 봉인은 인용을 100개까지 읽으므로, 물음 파일은 그 밖의 인용을 싣지 않는다. 규칙 파일 맨 앞의 BOM은 첫 줄의 일부가 아니다: 첫 줄은 BOM만 뺀 같은 파일의 첫 줄과 똑같이 읽히고(길이, 앞 공백, 줄을 끝내는 공백류 글자 포함) 카드는 그 줄 전체를 실어야 통과하므로 빠진 BOM을 함께 실은 카드는 거부된다. 맨 앞의 BOM 하나만 줄 글에서 빠지고 그 뒤의 것은 줄 글에 남는다. BOM과 줄 바꿈뿐인 첫 줄은 빈 줄로 읽고, BOM뿐인 파일은 첫 줄이 없다. 이 판 전에 봉인한 발주는 봉인에 담긴 줄로 판정한다. 이 판보다 오래된 설치본은 새 필드 없이 봉인하므로, 검사는 설치본을 이 판으로 바꾼 뒤 봉인한 발주부터 선다.

| 검사 | 실패하는 경우 |
|---|---|
| 발주 검사 | O1~O11과 O14가 다시 실패함, run 행이 적은 시험 모듈이 그 트리에 없음 |
| 봉인 | 발주에 봉인이 없음, 봉인이 다른 영역의 같은 이름 발주의 것임, 첫 항목 뒤 항목에 재봉인 사유가 없음, 기준선 항목이 반환보다 앞서지 않음 |
| 영역 폴더 | 봉인 뒤에 이 발주 이름의 파일(링크 포함)이 바뀌거나 생기거나 사라졌는데 쓰기 목록 항목(어느 조각이든 절대 경로 항목 포함)도 이 발주의 판정문(`<name>-verdict*.md`·`<name>-judge-verdict*.md`·`<name>-structure-verdict.md`와 그 회차 `<name>-structure-verdict.r<N>.md`)도 아님, `--order-amended` 없이 발주문이 바뀜, 봉인 때 있던 이 발주의 판정문이 바뀌거나 사라짐(쓰기 목록 항목이 그 파일을 덮어도), 등록부 한 쌍의 파일에서 봉인 때 줄이 사라지거나 순서가 바뀜, 등록부 한 쌍의 파일이 봉인 뒤에 생김, 봉인이 있거나 봉인 때 영역에 있던 발주 어느 것의 이름도 아닌 경로인데 같은 영역에 함께 열린 발주가 없음. 다른 발주 이름의 파일(가장 긴 이름이 이긴다)과 메인 메모(`main-*.md`·`*-decision.md`), 등록부 한 쌍에 더해진 줄(`(+n lines)`)은 실패가 아니라 `close: main to sort:` 줄로 보인다 |
| 쓰기 목록 | 쓰기 목록 트리를 대조할 수 없음(트리가 사라졌거나 트리가 아님, 그곳에서 git이 실패함, HEAD가 봉인 때 커밋을 담지 않음. 봉인 뒤 rebase·amend·reset이나 다른 브랜치로 바꾼 경우이며, 실패 줄은 rebase 대신 merge를 쓰고 이미 다시 쓰였으면 `dispatch order <order> --reseal <reason>`으로 다시 봉인해 다음 커밋을 더하거나 손으로 병합하고 그 발주를 버리라고 적는다). 봉인 뒤에 생긴 트리는 첫 부모 줄이 봉인 때 브랜치에서 갈라진 커밋부터 대조하고, 그 커밋이 없으면 대조할 수 없다. 트리가 봉인 뒤에 바꾼 경로가 그 트리 항목 밖임. 바꾼 경로는 봉인 때 커밋이 닿지 않는 커밋의 경로와, 내용이 봉인 때와 다른 `git status` 경로다. 재봉인한 발주에서는 이 발주의 브랜치 항목 위의 트리나 딸린 작업 트리가 처음 적힌 봉인 때와 다르게 갖고 있는 경로도 센다(위). 같은 트리의 조각은 한 목록으로 읽고, 엔진 저장소에서 영역 폴더는 영역 폴더 검사가 맡는다. 봉인 때 있던 다른 worktree의 `git status` 경로가 바뀌거나 그 worktree가 사라짐. 브랜치 항목의 첫 부모 커밋·합치기 수가 적힌 동작과 다름, 다른 브랜치가 움직이거나 생기거나 사라짐, 새 worktree가 worktree 항목이 아님. 함께 열린 발주(봉인이 있고 이 봉인 전에 닫히지 않음)의 봉인된 쓰기 목록에 든 경로·브랜치·worktree는 실패가 아니라 `close: other open order <name>:` 줄로 보인다 |
| run 행 | run·grep0·files0 행을 다시 돌린 결과가 기대와 다름. 셸 없이 toplevel에서, 행마다 `--timeout`초(기본 900초) 안에 돌린다. 제한에 닿으면 그 행의 프로세스 그룹에 SIGTERM을 보내고 5초 뒤 SIGKILL을 보낸다. 봉인이 없거나 발주문이 바뀌었으면 행을 돌리지 않는다. 행보다 앞선 검사가 실패했으면 run 행도 돌리지 않는다. 그 행은 `FAIL · not run: another check failed first; repair it and close again`으로 보이고 `close: FAIL <n>`의 수에 들지 않으며, 그 실패를 고치거나 가른 뒤의 종결에서 돈다. grep0·files0 행은 그때도 돌린다. 맞는 줄이 없음을 물을 때는 grep0 행 ``- C<n> · grep0: `grep -rn -e <패턴> <경로>` → 0줄``을 쓴다. exit 1(맞는 줄 없음)일 때만 통과한다. 기대값이 `0`인 `grep -c` run 행도 찍은 수 하나가 0이면 그 exit 1에서 통과한다. 패턴은 `-e`로 적는다. 패턴을 빠뜨리면 grep이 경로를 패턴으로 읽어 아무것도 찾지 못한다. 기대값이 `0줄`인 run 행은 맞는 줄이 없는 grep에서 통과하지 못한다. `python`을 부르는 run 행이 통과하면 기록해 두고, 같은 커밋의 다음 종결은 그 답을 쓴다(아래) |
| 반환 | 반환 파일이 없음, `주요 결정과 이유`·`더 나은 길`로 시작하는 줄이나 run·grep0·files0 행마다 `C<n>`으로 시작하는 줄이 없음. 빠진 줄은 run 행을 돌리기 전에 드러난다. 레인이 돌리지 않은 행은 종결이 스스로 돌리므로 `- C<n> 레인이 돌리지 않음` 같은 줄이면 된다. 두 맺음 줄은 각각 한국어 머리말이나 에이전트 정의가 시키는 영어 머리말(`Key decision and why`·`Order wrong or better way`)로 시작하면 되고, 섞어 써도 된다. 실패 글은 한국어 머리말을 적는다 |
| verdict 행 | 그 레인의 가장 늦은 파일(`.r<N>`의 N이 가장 큰 것)의 sha256이 그 key로 회차 장부에 없음, 장부에서 그 key의 마지막 회차가 다른 파일임(늦은 회차를 지우거나 바꾼 경우), 그 마지막 회차의 H가 0이 아님(`--triage`가 둘째 판정의 H를 모두 가른 때는 빼고). 사용한 판정문은 `close: verdicts used:` 1줄에 적는다 |
| live 행 | 그 행의 브랜치 끝 커밋에 대해 이 발주의 실물 결과가 기록되지 않았거나, 그 커밋의 마지막 기록에 `red`나 `unrun`이 0보다 크거나, `green`이 행이 요구한 수보다 작거나, 보관한 사본이 바뀌었거나 없음. `close --dry-run`도 이 행을 판정한다. [실물 결과](#실물-결과) 참고 |
| 등록부·판단 행 | 행 머리로 시작하는 등록부 줄 수가 기대와 다름, 판단 행 번호가 `--judged`에 없음. 등록부 행은 그 줄 가운데 봉인 뒤에 더해진 수도 적는다 |

- 기록한 run 행: 통과한 행 `uv run … --directory <작업 트리 줄의 딸린 작업 트리> … python …`은 봉인 옆 `run-rows.jsonl`에 적는다. 24시간 안에 발주, 봉인 항목, 행의 글, 트리, HEAD, python · uv · git의 판이 모두 같은 종결은 그 행을 다시 돌리지 않고 `PASS · <결과> · passed at <12자> on <시각>, not run again`으로 보인다.
  - 새 커밋, 재봉인, 바뀐 행, 달라진 도구 판이 있거나 트리에 커밋하지 않은 변경이나 추적하지 않는 파일이 있으면 다시 돌린다. 기록한 결과를 쓰기 직전에 그 트리의 HEAD를, 이어서 `git status`를 한 번 더 읽는다. 결과를 받는 순간은 그 `git status`를 읽은 때이고, 그 뒤에 파일을 고친 것은 알지 못한다. 돌린 행이 파일을 이미 읽은 뒤에 고친 것과 같다. 실패했거나 제한 시간을 넘긴 실행은 기록하지 않는다.
  - 트리 밖의 자리를 이름한 명령(`--directory`의 값 말고 어느 낱말에든 `..`, 절대 경로, `~`가 있음)은 늘 다시 돌린다. `git` · `grep` · `test`를 부르는 행과 다른 형식의 `python` 행도 그렇다. `@`, `+`, `%` 바로 뒤에 붙은 절대 경로는 알아보지 못한다.
  - `close: kept: C<n>, …`는 방금 기록한 행을, `close: main to sort: C<n> is not kept for the next close (<까닭>)`은 통과했지만 기록하지 못한 `python` 행을 알린다. 다른 프로세스가 봉인 폴더의 잠금을 10초 넘게 쥐고 있으면 기록하지 않고, 종결의 결과는 그대로다.
- `python` run 행의 출력에 `unstable <파일>: …` 줄(다른 파일과 함께 돌 때는 떨어지고 혼자서는 통과한 시험 파일)이 있으면 그 행의 줄 끝에 붙인다. 파일마다 `close: main to sort: unstable: <파일>` 줄도 내고, 종결 표지는 그 이름들을 `unstable`에 남긴다. 기록에서 온 행도 셋을 똑같이 보인다.
- 한계: 다음이 바뀌어 기록한 행의 답이 달라질 것은 종결이 알지 못한다: git이 무시하는 파일, 환경 변수, 트리 바깥 상태(네트워크, 데이터베이스), 지웠다가 같은 경로와 커밋에 다시 만든 작업 트리, 받지 않은 서브모듈, 저장소의 다른 브랜치와 태그, 작업 트리가 서 있는 브랜치, git에 숨긴 변경(skip-worktree, assume-unchanged). 가끔 떨어지는 시험은 한 번 통과한 커밋에서 다시 재지 않는다. 새 커밋, 재봉인, 24시간이 지난 뒤에는 그 행을 다시 돌린다.
- 한계: 판단 행은 메인 세션의 `--judged` 표시만으로 통과한다. 무엇을 판단했는지는 읽지 않는다.
- 한계: 발주가 열려 있는 동안 다른 일이 만든 추적 변경은 함께 열린 발주가 적은 것도 엔진 병합으로 설명되는 것도 아니면 그 발주가 만든 것처럼 실패한다. 메인 worktree에서 손으로 한 합치기와 열린 발주가 없는 레인이 그 예다.
  - 실패 줄에 경로·브랜치·worktree를 적는다. 메인 세션이 가르고 `--sorted`로 확인한다.
  - 검사는 `--sorted`를 `--judged`처럼 믿는다.
- 한계: 마지막 재봉인 전에 레인의 트리 밖에서 바뀐 것은 `resealed:` 줄로 보일 뿐 실패하지 않는다. 새 브랜치나 worktree, 다른 worktree나 메인 worktree의 변경, 영역 파일이 그렇다. 메인 세션과 다른 단위도 쓰는 자리이고, 누가 바꿨는지 봉인은 말해 주지 않는다. 메인 worktree가 이 발주의 브랜치 항목 위에 있을 때는 표시가 아니라 대조 대상이고, 메인 세션이 거기서 한 변경은 `--sorted`로 확인한다.
- 한계: 마지막 재봉인 전에 레인의 브랜치로 합쳐 온 것 가운데 첫 봉인과의 대조가 잡는 것은 두 봉인 사이에 새로 생긴 브랜치에서 온 것뿐이다. 통합 브랜치나 첫 봉인 때 있던 다른 브랜치를 거쳐 온 것은 `resealed:` 줄로만 보인다. 그래서 첫 봉인 뒤에 생긴 다른 단위의 브랜치를 통합 브랜치에 들어가기 전에 합쳐 오면 실패한다.
- 한계: 마지막 재봉인 전의 정당한 합치기도, 합친 브랜치를 그 재봉인 전에 지웠거나, 끌어온 통합 커밋이 그 뒤에 amend됐거나, 합친 두 브랜치가 같은 파일을 고쳤으면 경로 이름을 대고 실패한다. `--sorted <tree>:<path>`로 확인한다.
- 한계: 브랜치 항목이 없는 트리를 재봉인이 다른 자리로 적으면(옮긴 worktree) 첫 봉인이 이 판 전에 쓴 것(정체가 없음)일 때 그 자리를 처음 적은 재봉인부터 견준다.
- 한계: 종결 검사가 막는 것과 세션에 맡기는 것(실패를 손으로 확인할 수 있는 세션이 일부러 하는 재배치)은 [청사진 7절](docs/blueprint.ko.md#7-가드-일람-언제-동작하고-무엇을-막고-무엇을-놓치는가)에서 정한다. 아래 한계와 병합의 한계는 그 범위 밖의 길이라 하나씩 막지 않고 적어 둔다.
- 한계: 브랜치 항목만 든 트리 조각은 경로가 없으므로 그 커밋의 경로가 실패한다. 봉인 때 고쳐져 있던 경로를 그대로 커밋한 것만 예외다. 그 조각에 경로도 적는다.
- 한계: 첫 봉인 항목과 사유가 있는 항목은 쓰인 그대로 믿는다. 메인 세션이 쓰지 않은 사유 있는 항목은 `close: resealed: <reason> (entry <n>, <time>)` 줄로만 보인다. 메인 세션은 이 줄을 자기 재봉인 횟수와 맞춘다.
- 한계: 증거 보호(`guard` 14)는 봉인 폴더 이름을 적은 명령만 거부한다. glob·`find`·`python -c`로 닿는 쓰기는 지나간다. 바뀌거나 지워진 봉인·종결 표지·close 실패 기록은 Stop 대조가 나중에 잡는다.
- 한계: `/devenv:doctor init-project`는 improve_root 무시 줄을 `.gitignore`에 넣지 않는다. 사용자가 넣기 전까지 그 저장소의 `dispatch order`는 exit 3이다.
- 한계: 함께 열린 발주는 그 봉인에 든 쓰기 목록으로 읽는다. 그 발주에 발주 뒤 덧붙인 확대 줄은 세지 않는다. 표지에 `list`가 있는 닫힌 발주는 그 목록으로 읽는다.
- 한계: verdict 행은 장부에 든 회차만 본다. 메인 세션이 기록하기 전에 지운 판정문은 흔적이 남지 않는다.
- 한계: Bash 가드는 `--triage`를 여는 줄을 `judge-triage`라는 낱말로만 알아본다. 사용자 층 파일을 바꿔치는 `cp`·`mv`, 실행 중에 만든 낱말, 그 줄을 쓰는 스크립트 파일은 거부하지 않는다.
- 한계: `--triage`에서 엔진은 커밋이 그 지적을 정말 고쳤는지, 메인 세션이 번호 뒤에 적은 부류가 맞는지 모른다. 커밋의 시각은 git이 가진 그대로 읽는다. 종결 뒤에 H가 있는 회차가 기록되어도 `dispatch merge`는 전처럼 그것을 보지 않는다.
- 한계: 줄에 `class: stall`과 `regress:`가 함께 있는 H는 판정자가 그 부류를 스스로 적었어도 고친 커밋이나 사용자의 답이 필요하다.
- 한계: `--triage`를 메인 세션만 쓰게 하는 것은 서브에이전트의 `dispatch close` 거부뿐이다. 스크립트 파일을 거친 실행은 막지 못한다.
- 메인 세션이 봉인 뒤에 쓰는 기록(처리 기록, 후속 목록)은 `main-<name>-followup.md`처럼 `main-<name>…` 이름으로 둔다. 쓰기 목록 밖에 있는 이 발주 이름의 새 파일 가운데 이 발주의 판정문도 아니고 이름으로 가르는 메인 메모(`main-*.md`·`*-main.md`·`*-decision.md`)도 아닌 것은 실패 줄이 된다.
- 한계: 메인 세션의 파일은 이름으로만 가른다. 구현 레인이 그 이름의 파일을 쓰는 것을 막는 가드는 없다.
- 한계: 발주문을 봉인 뒤에 고쳐 다시 봉인하면(개정 줄) 봉인이 커밋보다 늦어지므로 브랜치 순서의 확인이 필요한 것은 그대로다.
- 한계: 봉인 뒤에 돈 목표 검토의 회차 판정문과, 이 발주 이름이면서 이름이 `main-*.md`·`*-main.md`·`*-decision.md`의 어느 것도 아닌 메인 세션의 파일은 지금처럼 실패한다. 그런 파일은 `main-…` 이름으로 두거나 봉인 전에 만든다.
- 한계: 서브에이전트의 `dispatch order`·`close` 거부는 증거 보호처럼 명령 글을 판정한다.
  - 거부한다: 인터프리터 옵션을 붙인 실행, 스크립트를 프로그램으로 실행, `devenv-py`·`runpy`·`-m dispatch_check`·모듈 가져오기, 표준 입력 실행, 진입 스크립트 명령 자리의 변수.
  - 거부하지 못한다: 다른 이름의 복사본이나 링크, 실행 중에 만든 명령.

#### 실물 결과
실물 결과는 발주의 시나리오를 한 커밋에서 실제로 돌린 결과다. 초록, 빨강, 못 돌림이 몇 개인지를 말한다. 발주문은 종결 조건 행 ``- C<n> · live: `<branch>` → green >= <n>``으로 이것을 요구하고, `<n>`은 시나리오 전체의 수다. 그런 발주는 그 브랜치 끝 커밋의 초록 결과가 장부에 있을 때만 닫힌다.

```
<python> ~/.claude/scripts/devenv_engine.py dispatch live record <order file> <result file>
```

- 이 행을 요구하려면 프로젝트가 프로젝트 층에 경로를 건다. 규칙은 `## grade-gates`와 같다(한 줄에 glob 하나, 로컬 파일을 읽고 없으면 추적 파일을 읽음, 잘못된 줄은 줄 번호와 함께 발주문을 실패시킴. 들여쓴 머리처럼 절 머리로 보이기만 하는 줄과 역슬래시가 든 glob도 그렇다). 그러면 쓰기 목록에 그런 경로가 든 구현 발주문은 그 경로가 있는 브랜치의 `live` 행 없이는 거부되고, `dispatch plan`이 그 행을 써 준다. 절이 없으면 아무것도 요구하지 않는다. 그래도 적은 `live` 행은 판정한다. `live:` 줄이 없는 절은 아무것도 요구하지 않고 `order: note:` 줄 하나를 낸다.
  ```
  ## live-gate
  live: scripts/**
  live: skills/**
  ```
- 시나리오를 돌린 세션이나 레인이 결과 파일에 한 줄을 쓴다. 그 줄에는 이것만 두고, 파일의 다른 곳에는 쓰지 않는다: `Live result: order <name> · commit <commit> · green <n> · red <n> · unrun <n>`. 이름은 그 발주의 것이고, 커밋은 돌린 트리에서 `git rev-parse HEAD`가 내는 전체 id다(16진수 40자리, SHA-256 저장소면 64자리). 세 수는 시나리오 전체를 센 것이고 저마다 999999까지다. 다른 줄에 `Live result:`가 어디에든 있으면 둘째 줄로 센다. 그런 줄이 정확히 하나가 아니거나, 다른 발주의 이름이거나, 커밋이 지금 브랜치의 끝이 아니면 `live record`가 거부하고, 그 세션에 요청할 줄을 찍는다.
- `live record`(메인 세션이 돌린다)는 봉인 옆 `live.jsonl`에 한 줄을 덧붙이고 그 옆 `live` 폴더에 결과 파일의 사본을 둔다. 발주는 봉인되어 있고 그 뒤로 바뀌지 않았어야 한다(`## 발주 뒤 변경` 제목 아래 덧붙인 글은 괜찮다). 결과 파일 자체는 그 뒤로 필요 없다. 영역 폴더에 둔다면 이름을 `main-<name>-….md`로 한다. 그곳에 새로 생긴 `<name>-…` 파일은 종결을 실패시킨다.
- 같은 발주, 같은 커밋의 마지막 결과가 이긴다. 빨강 0, 못 돌림 0이고 초록이 행의 수 이상이면 초록이다. 아니면 그 수들과 사본의 자리를 적고 행이 실패한다. 장부의 줄과 사본이 말하는 것이 다를 때도 실패한다. 통과하면 `recorded as reported`라고 적고 앞 결과에 있던 빨강의 수를 말한다.
- 브랜치에 새 커밋이 생기면(고쳐 쓴 커밋 포함) 시나리오 전체를 다시 돌린 새 결과가 필요하다. 통합 브랜치를 가지에 합친 뒤에 실물을 돌린다.
- 같은 커밋의 결과인데 세 수의 합이 앞 결과보다 작으면 거부한다. 재봉인한 뒤에도 그렇다. 일부 시나리오만 다시 돌린 것은 결과가 아니다.
- 빨강이나 못 돌림을 사용자의 답으로 받아들이는 길은 없다. 돌릴 수 없는 시나리오를 빼려면 `live` 행의 수를 낮추고, `dispatch order --reseal <reason>`을 돌리고, 봉인된 끝 위에 새 커밋을 얹고(빈 커밋도 된다. 고쳐 쓴 커밋은 안 된다), 거기서 남은 시나리오를 모두 돌려 기록하고, 레인이 반환을 다시 쓰게 한다.
- 종결은 표지를 쓰기 직전에 브랜치와 마지막 결과를 다시 읽는다. 표지는 그 결과의 커밋을 담는다. 그것이 병합할 끝과 다르거나, 그 커밋의 마지막 결과가 이제 초록이 아니거나(브랜치를 옮기기 직전에 다시 읽는다), 그 뒤 재봉인한 `live` 행이 초록을 더 요구하면 `dispatch merge`가 거부한다.
- 절이 생기기 전에 봉인한 발주는 전처럼 닫힌다. `--order-amended`와 `--reseal`은 행을 요구한다.
- 한계: 엔진은 이 파일이 그 커밋의 결과라고 신고됐고 그 뒤로 바뀌지 않았다는 것까지만 안다. 세션이 시나리오를 실제로 돌렸는지는 모른다. 손으로 한 병합은 거부하지 않는다. 이 장치는 메인 세션 하나가 차례로 치는 명령을 지킨다. 두 세션이 같은 발주의 결과를 같은 순간에 기록하는 것은 가르지 못한다. `dispatch order`는 쓰기 목록을 적힌 대로 읽는다. 하위 폴더를 트리로 적거나, 발주문이 이름하지 않은 작업 트리의 경로를 적거나, 건 경로를 브랜치 항목이 없는 트리에 적으면 행을 요구하지 못하고, 종결이나 `dispatch merge`가 대신 막는다. 건 폴더 자체를 작업 트리 항목(``worktree `../wt/scripts` ``)으로도 적어도 그 바깥 트리의 건 경로는 가려지지 않는다. 추적 프로젝트 파일을 읽을 수 없는 동안에는 그 파일에만 있는 절이 아무것도 요구하지 않는다. 발주 하나는 `live` 행 하나만 받으므로, 건 경로가 두 브랜치에 있으면 발주를 둘로 나눈다. 프로젝트 층에서 절을 지우면 새 발주에는 요구가 꺼진다.

설치 문은 플러그인을 설치하는 복제본을 같은 장부로 지킨다. 기본은 꺼짐이다. 사용자가 사용자 층 `~/.claude/devenv.local.md`에 한 줄을 손으로 적어 켠다. 설치용 복제본의 절대 경로를 먼저, 실물 장부를 가진 저장소의 절대 경로를 그다음에 적는다(빈칸이 든 경로는 큰따옴표로 감싼다).

```
## live-install
install: <clone> <repository>
```

- 통과하는 것: 그 복제본의 읽기, 그 안의 `git fetch`, 그리고 단독으로 친 `git -C <clone> checkout --detach <commit>`. 마지막 것은 그 커밋의 결과가 있는 발주마다 마지막 실물 결과가 함께 기록된 수만큼 초록일 때만 통과한다. `FETCH_HEAD`, 브랜치, 짧은 id는 그 복제본에서 푼다. `-q`, 출력 돌리기, 앞에 둔 글자 값의 변수 대입(`I=<clone> && git -C $I checkout …`)은 함께 있어도 된다.
- 거부하는 것(메인 세션과 서브에이전트 모두, 카운터 `guard` 23): 초록 결과가 없는 커밋의 checkout, 다른 명령과 이은 checkout(`call it alone`), 그리고 복제본의 HEAD나 파일을 옮기는 그 밖의 git 명령(`only checkout --detach`)이다. `switch`·`reset`·`merge`·`pull`·`restore`·`rebase`·`cherry-pick`·`revert`·`am`·`apply`·`stash`·`read-tree`·`checkout-index`·`update-ref`·`symbolic-ref`·`bisect`와 다른 형식의 `checkout`이 여기에 든다. 거부 글은 커밋, 까닭, 다음 명령을 댄다.
- `claude plugin install`과 `update`에 적은 `<plugin>@<marketplace>`의 마켓이 그 복제본을 `directory` 원본으로 두었으면(`~/.claude/plugins/known_marketplaces.json`) 복제본의 HEAD로 판정한다.
- 장부를 읽지 못하면 옮기는 명령을 거부하고 장부의 자리를 댄다. 줄이 틀리면(경로가 하나, 상대 경로, 둘째 줄, 절 안의 다른 글) 그 줄이 뜻하는 복제본을 옮기는 명령을 모두 거부하고, `points`가 `invalid: <까닭>`을 보인다. 두 경우 모두 읽기와 `fetch`는 통과한다.
- 설치하려면 그 커밋을 판 올림 발주의 브랜치 끝으로 만들고, 거기서 시나리오를 모두 돌려 결과를 기록한다. 기록이 없는 판으로 되돌리는 것은 사용자의 몫이다. 도구 밖의 터미널에서 친다.
- 막지 못하는 것:
  - 사용자가 `!`로 친 명령과 `/plugin` 화면
  - 확실히 읽히지 않는 방법으로 가리킨 복제본(소괄호 안의 `cd`, `cd --`로 들어간 뒤의 명령, `pushd`, `GIT_DIR=`, 글자 값 하나가 아닌 변수, 빈칸이 든 경로를 따옴표로 넣은 변수, alias, 스크립트)
  - 복제본에서 친 `git commit`·`clean`·`rm`·`mv`와 파일의 직접 쓰기, 커밋하지 않은 변경(HEAD만 읽는다)
  - 마켓을 적지 않은 플러그인, git·github 원본, 읽지 못하는 마켓 목록
  - 기록 뒤에 시나리오 수를 올린 재봉인. 판 올림 발주가 아닌 다른 발주의 초록 끝 커밋도 통과한다.
  - `live-install`이라는 낱말 없이 `install:` 줄을 바꾸는 셸 명령. 이것은 턴 끝의 증거 검사가 찾는다.
- 무해한데 거부하는 것:
  - 복제본에서 친 `git pull --dry-run`
  - 복제본 안에 따로 있는 저장소를 옮기는 git 명령(대상은 경로로만 판정한다)
  - `live-install`이라는 낱말이 든 사용자 층 파일의 Bash 읽기(Read 도구로 읽으면 된다)

#### 닫힌 발주 병합
`dispatch merge <order file> [--dry-run]`은 닫힌 발주의 브랜치를 지금 트리(명령을 돌린 폴더의 최상위, 경로를 줄이지 않고 읽는다)의 브랜치에 `--no-ff`처럼 병합 커밋으로 병합하고 그 병합을 기록한다. 그래서 다른 발주의 종결이 그 병합이 들여온 것을 스스로 확인한다. `dispatch order`·`dispatch close`처럼 메인 세션이 돌린다. 충돌이 나는 병합, 브랜치가 둘 이상인 발주, 손으로 한 병합은 이 명령의 일이 아니다. 그런 것은 손으로 `--no-ff` 병합하고 다른 발주의 종결에서 `--sorted`로 가른다. 병합한 발주의 작업 트리는 다른 열린 발주가 모두 닫힌 뒤에 지운다. 그 전에 지우면 그 종결이 `worktree ... is gone` 줄로 본다.

- 다음이 아니면 아무것도 병합하지 않고 `merge: <까닭>` 줄 하나와 exit 6으로 거부한다.
  - 준 발주문이 그 영역 폴더의 그 파일이다(다른 폴더의 사본은 거부한다).
  - 발주가 닫혀 있고 버려지지 않았으며, 마지막 종결이 통과했다(종결 표지에 `undone`이 없다. 있으면 그 종결이 적은 것을 고치고 다시 닫는다). 종결 표지가 그 발주를 적었고, `common`이 이 저장소의 git 공통 폴더와 같고, `branches`에 브랜치가 정확히 하나이며 그 `tip`이 전체 커밋 id이고 `tree`가 null이 아니다. 이 판 전에 쓴 표지에는 둘 다 없다: 다시 닫거나 손으로 병합한다. 닫을 때 그 트리에 커밋하지 않은 변경이나 git이 추적하지 않는 파일이 있어 `tip`이 null이면 그렇다고 말한다: 커밋하거나 무시하게 하고 다시 닫는다.
  - `live` 행이 있는 발주면 종결 표지에 든 실물 결과가 그 끝의 것이고, 그 커밋의 마지막 결과가 아직 초록이다([실물 결과](#실물-결과) 참고).
  - 정확한 ref로 읽은 그 브랜치가 아직 그 끝에 있다(그 이름의 태그는 브랜치가 아니다).
  - 지금 트리가 그 브랜치가 아닌 다른 브랜치 위에 있고, 진행 중인 merge·rebase·cherry-pick·revert(여러 커밋의 cherry-pick·revert 포함)가 없으며, 추적하는 경로에 커밋하지 않은 변경이 없다.
  - `git merge-tree --write-tree`가 충돌 없이 트리를 내고, 그 트리가 바꾸는 경로(바이트로 읽는다)가 하나 이상이며, 모두 제어 문자·형식 문자와 U+FFFD가 없는 UTF-8이고, 표지의 그 브랜치 `paths`가 허용한다. 그 경로와 그 위 폴더 가운데 지금 트리에서 git이 추적하지 않는 파일이나 링크(병합이 덮어쓸 것)가 없고, 지금 트리가 메인 작업 트리이면 병합 기록이 있는 폴더나 그 위 폴더의 `.gitignore`도 없다(그런 병합 뒤에 git이 기록을 무시할지는 미리 읽을 수 없다. 손으로 병합한다). 지금의 쓰기 목록과 봉인은 읽지 않고, 발주문 글에서는 영역과 `live` 행만 읽는다.
  - `--dry-run`은 여기서 멈추고 `merge: DRY-RUN PASS <order> (<n> paths)`를 낸다.
- 그다음 그 트리로 병합 커밋을 엔진이 직접 만든다(`git commit-tree`, 부모는 브랜치의 끝과 병합할 끝, 메시지는 `Merge branch '<브랜치>' into <지금 트리의 브랜치>`). 트리가 아직 그 브랜치의 그 끝에 있고 끝나지 않은 일이 없으며 git이 색인을 새로 읽을 수 있을 때만, 브랜치를 그 끝에서만 그 커밋으로 옮기고(`git update-ref <ref> <새 커밋> <옛 끝>`, git의 비교 후 교체) 작업 트리가 따라온다(`git read-tree -m -u`). 따라오지 못하면 같은 방법으로 브랜치를 되돌리고, 색인과 작업 트리에 반쯤 바뀐 파일이 남았을 수 있다고 말한다. `git update-ref`가 실패하면 그 ref를 정확한 이름으로 다시 읽는다. 브랜치가 아직 그 끝에 있으면 병합하지 않은 것이다. 브랜치가 병합 커밋에 있으면 되돌리지 않는다: 같은 발주를 같은 초에 병합한 다른 `dispatch merge`가 같은 커밋을 만들므로, 그쪽의 ref·색인·기록은 건드리지 않는다. 그 커밋의 기록이 있으면 `merge: <order> is already merged and recorded (<12자>); nothing was done here`와 exit 0, 없으면 상태를 말하고 exit 6이다. 옮기거나 되돌리는 호출이 실패한 뒤 ref를 다시 읽지 못하면 결과를 알 수 없다고 말하고 그 ref 이름을 싣는다. 마지막 확인 뒤 트리가 같은 커밋의 다른 브랜치로 옮겨 갔으면 두 브랜치를 말하고, 색인과 작업 트리에 병합의 변경이 남았다고 말한다. 브랜치를 옮긴 뒤의 git 호출은 결과를 하나도 버리지 않고, 어느 git 호출도 교체 객체를 읽지 않는다. `git merge`를 돌리지 않으므로 브랜치의 병합 설정이나 병합 훅이 병합을 바꾸지 못한다. 아무것도 옮기지 못했으면 병합하지 않은 것이다: 만든 커밋은 닿지 않는 객체로 남는다. 끝난 뒤 트리가 그 브랜치를 떠났거나, 브랜치가 그 커밋에 있지 않거나, 트리의 병합 상태를 읽지 못하거나 끝나지 않은 merge·rebase·cherry-pick·revert가 있으면 병합 커밋이 기록 없이 남았다고 말하고 exit 6으로 끝난다. 되돌리기는 메인 세션의 일이다. 그사이 손으로 한 병합처럼 엔진이 만들지 않은 커밋은 기록하지 않는다.
- 마지막으로 git이 봉인 옆 `merges.jsonl`을 여전히 무시하는지 다시 읽고, 봉인 폴더 잠금 안에서 JSON 한 줄(`order`·`area`·`branch`·`tip`·`base`·`merge`·`into`·`tree`·`common`·`paths`·`made_ns`)과 맺음 줄을 더한 파일을(파일 끝의 온전하지 않은 조각은 기록으로 읽히지 않는 줄로 따로 떼어 둔다) 임시 파일에 써서 디스크에 쓰고 다시 읽어 확인한 뒤 한 번에 제자리에 놓는다(`os.replace`). 그런 뒤에야 `merge: PASS <order> <병합 커밋 12자>`와 `merge: next:` 줄을 낸다. 그 전에 실패하면 아무것도 제자리에 놓지 않는다. 기록을 쓰지 못하면 exit 3이고 병합 커밋은 기록 없이 남는다. 종결은 맺음 줄이 붙은 온전한 기록만 읽는다. 기록에는 절대 경로가 들어가므로 git이 무시해야 한다(아니면 exit 3이고 아무것도 병합하지 않는다).
- 종료 코드: 0 병합하고 기록함(또는 통과한 dry run, 또는 다른 실행이 같은 병합을 이미 하고 기록함), 2 사용법, 3 설정이나 파일(발주문을 읽지 못함, 기록 경로를 무시하지 않거나 쓰지 못함), 6 거부, 병합하지 않음, 또는 기록 없이 남은 병합 커밋.
- 한계: 증거 보호는 세션이 병합 기록에 쓰는 것을 막지만, 턴 종료의 Stop 대조는 봉인·종결 표지와 달리 `merges.jsonl`을 보지 않는다. 훅이 읽지 못하는 길(세션 밖, 또는 훅이 이름을 알 수 없는 명령)로 쓰거나 고친 기록은 나중에도 드러나지 않고 종결은 그 기록을 믿는다. `run-rows.jsonl`에 기록한 run 행도 같다.
- 한계: 저장소를 통째로 복사해 같은 경로에 놓으면 git 공통 폴더가 같으므로 한쪽의 기록이 다른 쪽에서도 쓰인다.
- 한계: 병합 뒤 병합 커밋을 고쳐 쓰면(amend·rebase) 커밋 id가 달라져 그 줄은 스스로 확인되지 않는다.
- 한계: 충돌이 나는 병합과 브랜치가 여럿인 발주는 `--sorted` 길로 간다.
- 한계: UTF-8이 아닌 바이트만 다른 두 ref, 줄 구분 문자가 든 ref·작업 트리 이름은 구별하지 못한다. 줄 구분 문자가 든 브랜치 이름이 있는 저장소에서 이 판 전에 만든 봉인은 다시 봉인한다.
- 한계: 서브모듈을 무시하게 설정된 저장소에서, 서브모듈이었다가 보통 파일이 된 경로는 봉인 때의 더러움을 보지 못한다.
- 한계: 등록된 작업 트리 경로에 다른 저장소의 체크아웃을 가져다 놓는 것은 막지 않는다. 표지의 `tree`와 종결의 읽기는 git 최상위와 공통 폴더를 맞춰 보는 데까지다.
- 한계: 종결 끝의 다시 읽기는 틈을 좁힐 뿐 닫지 못한다. 마지막 읽기와 표지를 쓰는 사이에 다른 세션이 대상 파일을 고치거나 커밋하면 잡지 못한다.
- 한계: 폴더가 파일로 바뀌는 병합, 브랜치와 태그의 이름이 같은 저장소에서는 `dispatch merge`가 거부할 수 있다. 그때는 손으로 병합한다.

#### 발주의 다음 한 걸음
`<python> ~/.claude/scripts/devenv_engine.py next <발주문 | 영역 폴더> [--home <dir>]`은 발주의 기록을 읽어 다음 한 걸음을 낸다. 읽기만 한다. 남기는 것은 개발자 모드의 사용 기록 한 줄뿐이고, 게이트와 훅은 이 답을 읽지 않는다. 첫 줄은 다섯 낱말 가운데 하나로 시작한다.

- `next:` 발주를 나아가게 하는 명령, 또는 레인 호출에 넣을 줄
- `wait:` 아직 밖에 있는 레인이나 바깥 검토 도구의 실행과 보낸 시각
- `main:` 메인 세션만 정할 것과 길들
- `done` 남은 것이 없음
- `cannot tell:` 읽을 수 없는 기록과 볼 파일

뒤에 `why:` 줄이 오고, 있으면 `note:` 줄이 온다. 영역 폴더를 주면 열린 발주(봉인하고 닫지 않은 것, 또는 기록한 회차나 레인 기록이 있는 초안)마다 한 줄을 내고, 발주문이 3일 넘게 바뀌지 않은 발주는 이름만 한 줄에 모으며(등록부가 `Completed`나 `Superseded`로 적은 초안은 그 줄에서 뺀다), `lanes table`을 가리키는 한 줄을 더한다. 출력은 고정 낱말, 이름, 경로, 시각뿐이고 발주문의 글을 싣지 않는다. 다른 발주를 기다리는 것은 선행 줄이 그 발주문을 적었을 때 안다. 그 발주는 닫혔거나 버려졌고 그 가지가 통합 브랜치(주 작업 트리가 선 가지)에 있을 때, 또는 병합 커밋이 그 가지를 들여왔을 때 끝난 것으로 본다. 가지 항목이 없으면 닫히거나 버려진 것으로 충분하다.

- 종료 코드: 0 답(`cannot tell` 포함), 2 사용법, 3 설정을 읽을 수 없음.
- 한계: 메시지로 보낸 수정은 그 레인이 이 세션에서 도는 동안에만 보인다.
- 한계: 발주문 없이 보낸 레인은 이 명령이 읽는 어느 기록에도 없다.
- 한계: 병합하지 않기로 한 결정은 어느 파일에도 없어, 닫혔고 가지가 병합되지 않은 발주는 `main: merge or hold`로 읽힌다.
- 한계: 다른 발주를 기다리는 발주는 선행 줄에 그 발주문이 있을 때만 안다.
- 한계: 레인을 기다리는 것과 아직 걷지 않은 걸음은 레인 기록과 이 세션의 전사로 가른다. 앞 세션의 레인은 도는지 볼 수 없다.
- 한계: 메인 세션의 명령이다. 증거 보호가 서브에이전트에게 허용하는 엔진 읽기의 닫힌 목록에 `next`가 없어, 서브에이전트가 진입 스크립트로 부르면 거부된다.

#### 두 레인의 고리
`<python> ~/.claude/scripts/devenv_engine.py pair start <order file> [--home <dir>]`는 봉인한 발주문 하나의 구현 레인과 검토 레인 사이에 고리를 준비한다. 「커밋 → 판정 → 수정」이 메인 세션을 거치지 않고 정해진 마지막 회차까지 되풀이된다. 두 레인이 따를 글을 `<improve_root>/state/pair/<order>-impl.md`와 `-review.md`에 쓰고, `call:` 두 줄(Agent 호출 둘의 인자, 저마다 800자 아래)과 `next:` 줄을 낸다. 두 글은 이의가 난 지적의 길도 정한다. 검토 레인은 입력을 다시 돌려 남음이나 거둠으로 답하고, H가 모두 거두어지면 구현 레인은 같은 커밋을 다음 회차로 넘기며 마지막 회차면 메인 세션에 반환한다. 작업 트리 폴더가 없으면 stderr에 경고 한 줄을 낸다. 메인 세션은 두 호출을 한 메시지에서 띄우고, 구현 레인의 마지막 반환 하나를 받은 뒤 `lanes settle <lane>` 하나로 모든 회차를 기록하고 두 레인을 표시한다. 첫 회차는 기록된 회차 수에 1을 더한 값이다. 마지막 회차는 상한에 확인 회차를 더한 값이고, 구조 검토가 먼저 오면 더 작다(「검토 회차」 참고). 게이트와 훅의 판정은 그대로다.

- 다음이면 아무것도 쓰지 않고 까닭과 다음 할 일을 대며 거부한다: 닫힌 발주문(종결을 되돌린 것은 제외), 봉인 없는 발주문, 구현이 아닌 단계, 등급 ①, 통합 브랜치 말고 브랜치가 꼭 하나가 아닌 쓰기 목록, 회차 장부에 없는 판정문 파일, Agent 게이트가 열지 않을 첫 회차(상한이나 구조 검토), 살아 있는 회차 예약, 호출이 적는 model과 effort를 고정하지 않은 타입의 레인.
- 종료 코드: 0 출력, 2 사용법이나 거부, 5 읽거나 쓸 수 없음.
- 고리의 한 레인이 도는 동안 다른 레인이 회차 사이에 쉬는 것은 반환이 아니다. 레인 장부는 그 쉼을 표시 없이 `pending`으로 읽는다. 그래서 대기 행이 두 레인 가운데 어느 쪽을 기다려도 되고, `lanes watch`는 고리의 끝이나 멈춤까지 기다리며, `lanes pending`은 아무것도 쓰지 않는다. 두 레인은 첫 프롬프트의 `Loop text:` 줄로 안다. 쪽마다 그 발주의 마지막 `pair start` 뒤에 시작한 레인 가운데 가장 늦은 것만 센다(그 명령이 쓴 구현 쪽 글의 시각으로 안다). 그래서 앞서 띄운 레인은 새 레인과 짝이 되지 않는다. 짝이 없는 레인은 여느 레인처럼 판정한다. 대기 검사는 이 쉼을 대기 기록으로 세지 않고, 이 쉼만으로 버티는 행은 고리의 짝이 도는 레인으로 세어질 때만 센다.
- 구현 레인의 마지막 글에 `return file:` 줄이 있으면 고리가 끝난 것이다. 그 글이 전사에 없으면(`SubagentHandback`으로 온 반환) 반환 기록의 앞부분을 읽는다. 기록이 없거나, 앞부분이 끝에서 잘렸거나, 가림이 실패했으면 끝난 것으로 읽는다.
- 두 레인이 모두 반환했는데 그 줄이 오지 않았으면 고리가 멈춘 것이다. Stop 훅이 `pair loop <order>`로 한 번 막고, 두 레인을 에이전트 id로 대며, 차례인 레인에 메시지를 보내거나, `lanes settle`로 고리를 끝내거나, 스스로 깨어날 레인(자기 백그라운드 실행이 도는 레인)이면 `lanes pending`으로 표시하라고 한다. 한 레인이라도 표시됐거나 `stale`이거나 메시지로 깨우는 중이면 막지 않고, 두 레인에 아직 보이지 않은 반환 기록이 없을 때도 막지 않는다. 그때는 여느 알림 줄이 나온다. 함께 멈춘 고리는 앞부분을 다 싣지 못해도 한 번의 막음에서 모두 알린 것으로 친다. 앞부분이 실리지 못한 반환은 보이지 않은 채로 남는다.
- `lanes settle <lane>`은 두 레인 가운데 어느 쪽을 대도 같다. `--verdict` 없이 치면 검토 레인의 글에 적힌 회차를 차례로 기록하고 두 레인에 `done`을 표시한다. 다음이면 아무것도 쓰지 않는다: 레인이 돌거나 `stale`이다(종료 5), 뒤 회차가 있는데 앞 회차의 판정문 파일이 없다(종료 2, 판정을 저장할 파일을 댄다), 목록을 읽을 수 없거나, 다른 열쇠를 대거나, 이번 고리의 회차가 빠졌다(종료 5, 그 줄을 댄다), 회차 장부에 있는 그 발주의 회차가 목록과 다르거나 고리의 첫 회차에 닿지 않는다(종료 2, `review status`와 두 레인의 `lanes done`을 댄다). `review record`가 거부한 회차에서는 거기서 멈춘다. 앞 회차의 기록은 남고 레인은 표시하지 않으며, 파일을 바로잡고 같은 명령을 치면 이어 간다. 끝쪽 회차는 파일이 없어도 된다(`r2: no file`). 그때 마지막으로 기록한 회차에 H가 남았으면 뒤 회차가 이미 돌았을 수 있으므로 `next:` 줄을 내지 않는다.
- 한계: 두 레인은 이름으로 메시지를 주고받는다. Agent 도구에 `name` 칸이 없으면(`claude -p` 세션에서 보았다) 두 레인이 이름 없이 뜨고, 구현 레인의 `SendMessage`가 `No agent named … is reachable`로 실패해 고리가 첫 넘김에서 끝난다. `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`을 넣은 `claude -p` 세션에서는 이름을 달고 떴다. 대화형 세션은 확인하지 않았다. 칸이 없으면 구현 레인 하나를 부르고, 반환 뒤에 메인 세션이 검토 레인을 부른다.
- 한계: 두 레인이 같은 원인의 H를 되풀이해도 마지막 회차까지는 돈다.
- 한계: 고리가 도는 동안 회차 장부는 비어 있고, 손으로 친 `review record`는 H가 있던 앞 회차를 빠뜨리고 뒤 회차만 기록해도 받는다. `lanes settle`은 이것을 검사한다. 손으로 기록할 때는 회차 차례로 한다.
- 한계: 영역이 다른 같은 이름의 발주 둘은 두 글을 함께 쓰므로 그 레인들이 한 고리로 읽힌다.
- 한계: 죽은 지 `stale-minutes`가 지나지 않은 레인은 도는 것으로 읽혀, 그동안 짝의 쉼이 `pending`으로 읽힌다. 앞 세션에서 띄운 고리의 레인은 이 세션의 폴더에 없다. 그때는 회차를 하나씩 `review record`로 기록한다.
- 한계: 메인 세션의 명령이다. 서브에이전트가 진입 스크립트로 부르면 거부된다. `scripts/pair_loop.py`를 경로로 직접 실행하는 것은 거부되지 않으며, 같은 글을 쓸 뿐이다.

### 증거 보호
검토 회차 면제 판정과 핸드오프 검사는 사용자가 쓴 말이 세션 전사에 있는지에 기댄다. 그래서 `hook_read.py`는 이 증거를 바꾸는 호출을 거부한다. lean 모드와 관계없고, 메인 세션과 서브에이전트 모두에 적용한다.

| 대상 | 거부 | 통과 |
|---|---|---|
| 세션 전사: `~/.claude/projects/` 아래 `.jsonl` 파일과 `.meta.json` 파일. 서브에이전트 전사와 서브에이전트 meta 파일(`agent-<id>.meta.json`)도 포함 | 그 파일의 Write·Edit. 그 폴더에 쓰는 Bash(경로의 `//`·`/./`는 접어서 본다): 리다이렉션(`>`·`>>`)과 `tee`, `sed -i`, 어느 쪽이든 그 폴더인 `mv`, 대상이 그 폴더인 `cp`·`install`·`ln`·`rsync`, `rm`, `truncate`, `shred`, `find … -delete`와 쓰기 명령을 부르는 `-exec`. 전사로 가는 링크를 거친 Write·Edit | 읽기(`cat`·`grep`·`tail`·`find -exec grep`·Read, 밖으로 복사). projects 폴더 아래 메모 파일(`.md`). 다른 곳의 `.jsonl`. 다른 홈 아래의 `.claude/projects` 폴더도 포함 |
| 검토 면제 파일 `<improve_root>/state/review-exemptions.tsv` | 그 파일의 Write·Edit. improve_root는 경로가 든 저장소의 `## paths`로 정한다. `review-exemptions.tsv` 이름의 경로에 위 방식으로 쓰거나, 그 이름의 파일을 `<improve_root>/state/`로 복사·이동하는 Bash | 진입 스크립트나 플러그인 스크립트로 부른 `exempt-record`. 명령 줄에 파일이 아니라 하위 명령 이름이 오기 때문이다. 읽기 |
| 플러그인 설치 기록 `~/.claude/plugins/installed_plugins.json`과 `~/.claude/plugins/cache/` 아래 설치된 플러그인 코드 | 그 파일의 Write·Edit. 그 안에 쓰거나 위 폴더를 지우거나 옮기는 Bash | `claude plugin install`·`update`·`uninstall`(명령 줄에 그 경로를 적지 않는다). 읽기 |
| 검토 회차 장부 `<improve_root>/state/review-rounds.tsv`, 실행 중 회차 `review-running.tsv`, `<improve_root>/state/review-archive/` 아래 보관본 | 그 파일의 Write·Edit. improve_root는 면제 파일과 같이 정한다. `review-rounds.tsv`·`review-running.tsv` 이름의 경로나 `review-archive` 폴더가 든 경로에 위 방식으로 쓰거나, 그 이름의 파일을 `<improve_root>/state/`로 복사·이동하는 Bash | 진입 스크립트나 플러그인 스크립트로 부른 `review record`·`review status`. 읽기 |
| 어느 폴더에 있든 교차 검증 실행기의 원장 `*-xv-ledger.jsonl`(바깥 검토 도구로 도는 둘째 판정을 `review record`가 견주는 파일) | 메인·서브에이전트 어느 세션에서든 그 파일의 Write·Edit. 마지막 부분이 그 이름이거나 `-xv-` 뒤가 `ledger.jsonl`에 맞을 수 있는 glob인 경로에 위 방식으로 쓰는 Bash | 실행기 자신. 읽기(밖으로 복사 포함). 실행기의 단계 출력 `*-xv-codex-<k>.md`(판정문은 해시로 견주고, 스킬은 받아들이지 않은 출력을 `.rej<k>.md`로 이름을 바꾼다). 이름만 비슷한 파일(`-xv-ledger.lock`) |
| `<improve_root>/state/dispatch-seal/` 아래 발주 봉인과 종결 표지, 병합 기록, 실물 결과 | 그 파일의 Write·Edit. improve_root는 면제 파일과 같이 정한다. `dispatch-seal` 폴더가 든 경로에 위 방식으로 쓰는 Bash(`state/` 뒤 부분의 glob 포함), 면제 파일처럼 위 폴더를 지우거나 옮기는 Bash, `cd`·`pushd`로 봉인 폴더·`state` 폴더·improve root에 들어가 쓰는 Bash | 진입 스크립트나 플러그인 스크립트로 부른 `dispatch order`·`close`·`merge`·`live record`·`audit`. 읽기 |
| 레인 장부 폴더 `~/.claude/state/lanes/`: 장부, SubagentStart 표지, 정지 횟수 파일 | 그 안 파일의 Write·Edit. 그 안에 쓰거나 그 폴더나 위 폴더를 지우거나 옮기는 Bash | 진입 스크립트로 부른 `lanes` 명령. 명령 줄에 그 안의 파일을 적지 않기 때문이다. 읽기 |
| 고정 진입 스크립트 `~/.claude/scripts/devenv_engine.py`와 훅의 상태: `~/.claude/state/context-guard/`·`~/.claude/state/agent-gate-off/`·`~/.claude/state/agent-naming-off/`·`~/.claude/state/returns/`·`~/.claude/state/lane-files/`·`<플러그인 데이터>/handback/` | 그 파일의 Write·Edit. 그곳에 쓰거나 그 폴더나 위 폴더를 지우거나 옮기는 Bash | 훅이 직접 쓰는 자기 파일, `/devenv:setup`이 놓는 진입 스크립트, 진입 스크립트 실행. 읽기 |
| Agent 게이트가 읽는 것: `~/.claude/state/devenv-baseline.json`, 게이트가 켜진 동안에는 기본 묶음이 `~/.claude/agents/`에 놓은 에이전트 정의 | 그 파일의 Write·Edit, 그 파일에 쓰거나 위 폴더를 지우거나 옮기는 Bash | `/devenv:setup`과 기본 묶음 스크립트(명령 줄에 그 파일을 적지 않는다). 읽기. 사용자의 다른 에이전트 정의 |

- 거부 사유는 대신 할 일을 적는다. 「Session transcripts are evidence; a tool call may not change them.」와 「Write exemption rows with the exempt-record command.」다.
- 더 거부하는 것: 스크립트를 받은 셸(`bash -c`·`sh -c`·`zsh -c`), `uv run`·`uvx`·`poetry run`·`pipenv run`으로 돌린 명령, `perl -i`·`ruby -i`, `tar -C`, `unzip -d`, `curl -o`, `wget -O`, `ditto`, `touch`, 쓰는 하위 명령을 단 `git -C`, 보호 파일 위 폴더를 지우거나 옮기는 명령(`rm -rf ~/.claude`·`mv ~/.claude …`·`rm -rf ~`).
- 보호 경로·그 위 폴더·사용자 규칙 파일의 권한이나 속성을 바꾸는 명령(`chmod`·`chown`·`chgrp`·`chflags`·`xattr`·`setfacl`·`chattr`)과 보호 경로에 폴더를 만드는 `mkdir`도 거부한다. 잠긴 파일은 지운 파일과 같이 검사를 끈다.
- 보호 파일로 가는 링크(`ln`, 하드·심볼릭)를 만드는 명령도 거부한다. 이미 있는 하드 링크로 기본 묶음 상태·놓인 에이전트 정의·플러그인 설치 기록·사용자 규칙 파일·레인 장부 파일에 쓰는 것도 거부한다. 이름이 아니라 파일 자체로 판정한다. 상대 이름은 호출의 작업 폴더를 기준으로 본다.
- 데이터는 판정하지 않는다. 단, 훅이 끝까지 따라 읽는 명령에서만 그렇다.
  - 그런 명령에서는 판정 전에 `#` 주석을 지운다. 주석은 bash가 낱말을 시작하는 자리(줄 처음, 공백·`;`·`&`·`|`·`)` 뒤)의 `#`이다.
  - 공백은 있고 구분자(`;`·`&`·`|`·줄바꿈)는 없는 따옴표 문자열은 따옴표 판독 명령이 받을 때만 지운다.
    - 따옴표 판독 명령: `echo`·`printf`·`grep`·`egrep`·`fgrep`·`--pre` 없는 `rg`·데이터 판독 명령
  - 보호 경로를 적었을 수 있는 따옴표 문자열은 언제나 판정한다. `/`·`~`·`$`·`.`로 시작하거나 `/`·보호 이름(`.claude`·`.improve`·`.jsonl`·`review-`)이 들고, `<`·`>`·구분자가 없는 문자열이다.
  - heredoc 본문과 here-string은 데이터 판독 명령이 받을 때만 지운다.
    - 데이터 판독 명령: `cat`·`tee`·python(`python3 -`·`uv run python`)
  - 따옴표 친 낱말(`<<'EOF'`)의 heredoc을 `cat`·`tee`가 받으면 그 본문은 어떤 명령에서든 데이터다. 본문의 백틱과 `$(`도 같다.
    - 보호 대상(`~/.claude/`·`$HOME/.claude`·`.claude/`·보호 파일 이름)을 적은 본문은 예외로 판정한다.
    - 그래서 `cat > <path> <<'DEVENV_VERDICT_EOF'`로 쓴 판정문은 대상 경로만 판정한다.
  - 두 판독 명령 모두 아래 조건을 지켜야 지운다.
    - 그 이름을 명령의 첫 낱말에 그대로 적어야 한다. 파이프는 같은 종류의 판독 명령으로만 이어야 한다.
    - 다른 디스크립터나 프로세스로 출력하면 지우지 않는다.
    - 입력에 복합 명령이 있으면 지우지 않는다. 복합 명령은 `(…)`·`{…}`·`if`·`for`·`while`·`case` 같은 구문이다. 그 출력은 다른 프로그램으로 이어질 수 있다.
    - 입력에 `alias`·함수·`exec`·`coproc`·`read`·`declare`·`hash`·`enable`·`disable`이 있어도 지우지 않는다. `PATH`를 바꾸는 명령(대입·`printf -v`·zsh의 `set -A`)도 같다.
    - python이 아닌 판독 명령이 있으면 다른 명령은 모두 PATH에 프로그램을 놓지 않는 명령이어야 한다. 그 명령도 파일로 출력하면 안 된다.
      - 그런 명령: `echo`·`printf`·`ls`·`cat`·`mkdir`·`cd`·`rm`·`grep`·`--pre` 없는 `rg`·`set` 등
      - 같은 호출에서 다른 프로그램을 판독 명령의 이름으로 PATH 폴더에 복사·링크·이동하거나 쓰면 그 프로그램이 데이터를 받는다.
    - 판독 명령이 파일에 쓰면 그 앞의 명령도 모두 단순 명령(`echo`·`printf`·`ls`·`cat`·`mkdir`·`cd`·`cp`·`mv`·`rm` 등)이어야 한다.
    - 그 뒤의 명령은 모두 셸 내장 명령(`echo`·`printf`·`cd`·`pwd`·`true`·`test`)이어야 한다. 같은 호출에서 그 파일을 실행하거나 PATH에서 찾지 못하게 하기 위해서다.
    - 어느 명령이든 백그라운드(`&`)로 돌면 판독 명령의 파이프 밖 명령이 모두 셸 내장 명령이어야 한다.
  - 판독 명령이 아닌 프로그램(`ssh`·`awk`·`sudo`·`xargs`·`make`·`git`·`gh`·이름을 바꾼 셸 등)이 받는 따옴표 문자열·본문·here-string은 적힌 그대로 판정한다.
  - 그 밖의 명령은 지금처럼 전체를 판정한다.
    - 명령 치환이나 따라 읽지 못하는 표기(`$(`·백틱·`${`·`$[`·`$'`·역슬래시 공백·`((`)가 든 명령
    - 셸·`.`·`source`·`eval`을 부르는 명령(따옴표·역슬래시를 붙인 이름, `csh`·`fish` 같은 다른 셸, 변수·glob·중괄호로 만든 프로그램 이름 포함)
    - 셸로 파이프하는 명령(파이프로 넘긴 글도 명령으로 판정)
    - heredoc이나 here-string이 있고, 어느 낱말에든 `$`·`*`·`?`·`[`·`{`나 대입·옵션 값이 아닌 `=`가 든 명령
    - `(`·`<`·`>` 바로 뒤에 `#`가 있는 명령
- 무해한 말 옆의 읽기는 계속 통과한다. 훅이 확실히 읽지 못하는 명령은 호출에 보호 경로가 적혀 있으면 쓰기로 본다. 대문자 대입·`printf`·`[`가 호출 어디에든 있으면 그렇게 된다. 그래서 거부된 호출은 무해한 말을 떼고 한 번 더 묻는다. 남은 글이 같은 규칙을 통과하고, 그 글의 모든 명령이 닫힌 목록에 있을 때만 통과시킨다.
  - 무해한 말: `TZ`·`LANG`·`LC_…` 대입, 한두 글자 대문자 이름의 홀로 선 대입(`F=<path>;`. 글자 그대로인 값은 `$F` 자리에 넣어 읽는다), `[`·`test`, 변수를 정하지 않는 `printf`
  - 닫힌 목록: 읽기(위 닫힌 목록의 판독 명령과 `date`·`uptime`·`fold`·`du`·`df`·`ps`), 파이썬 스크립트 파일 실행(`python3 x.py <보호 경로>`·`P=/usr/bin/python3; $P x.py <보호 경로>`)
  - 그 밖의 프로그램이 하나라도 있으면 거부가 남는다. 어떤 프로그램이든, 무엇을 받든 같다(`git commit`·`touch`·`sh`·`make`·`trash`·훅이 모르는 프로그램). 위 규칙은 이런 프로그램의 쓰기 일부를 놓치고, 지금까지는 그 의심이 막아 왔다.
  - 파일로 쓰는 읽기나 스크립트(`cat a > b`)는 아래에서 거부한다.
    - 호출 어디든 `cd`·`pushd`·`popd`가 보호 폴더나 훅이 모르는 곳으로 갈 때. 반복문이 쓰기보다 먼저 돌릴 수 있다.
    - 호출의 작업 폴더가 보호 폴더(`~/.claude` 아래나 기록 영역)일 때. 상대 이름이 그 폴더에 닿는다.
    - 대상 파일을 모르거나, 판정문 파일이거나, `.claude` 폴더 아래인데 메모리 노트(`…/memory/<이름>.md`)가 아닐 때
  - 그 밖에 거부하는 것: `python3 -c`·`-m`·표준 입력의 코드, 호출이 이름을 적어 쓰는 스크립트, 모르는 낱말을 받는 `devenv_state.py`, 그 밖의 대문자 이름(`PATH=`·`HOME=`·`GIT_…=`), 명령 바로 앞에 붙은 한두 글자 이름(`X=1 cat <path>`), 보호 경로가 든 따옴표 글이나 heredoc을 받는 명령 바로 앞의 모든 이름(`LC_ALL=C grep 'x > <path>' f`). 고정 진입 스크립트는 홀로 선 대입 뒤에서 거부하고, 파이썬을 변수에 담으면 통과한다(`P=…; $P ~/.claude/scripts/devenv_engine.py …`).
  - 닫힌 목록과 엔진 명령 가드는 서브에이전트의 호출을 적힌 그대로 읽으므로 전에 거부하던 것을 그대로 거부한다. 명령이 256개를 넘는 호출은 다시 묻지 않는다. 파이썬 스크립트가 안에서 무엇을 쓰는지는 보지 않는다.
- 메모에 저장만 하는 글은 데이터다. `cat > x.md <<'EOF'`의 본문과, 따옴표 친 글을 `.md` 파일 하나로 보내는(`>`·`>>`) `echo`·`printf`의 글은 위와 같은 방법으로 떼고 묻는다. 글에 보호 경로나 백틱이 있어도 같다. 대상 경로는 전과 같이 판정하고, 호출의 다른 명령은 모두 위의 읽기나 파이썬 스크립트여야 한다. 서브에이전트의 판정문 heredoc은 검토 등급의 호출에서만 메모로 본다. 사용자 규칙 파일에 저장하는 글에서는 보호하는 절을 전과 같이 찾는다.
  - 여전히 거부하는 것:
    - 읽기가 아닌 다른 명령이 그 메모의 이름이나 `*.md` 같은 glob을 적거나 파이프를 받는 호출, 다른 명령이 출력을 파일로 보내는(`cat a.md > b.sh`) 호출
    - `.md`가 아닌 파일(`.sh`·`.py`)에 저장하는 글, 낱말에 따옴표가 없는 heredoc, 셸이 실행하는 큰따옴표 안의 `$(…)`와 백틱
- 보호 파일 이름을 적지 않은 삭제도 거부한다. 주 세션과 서브에이전트에 같고, 닿는 파일의 사유와 카운터(`guard` 4·10·14)를 쓴다.
  - 쓰기·옮기기·속성 명령의 glob과 복사 명령의 대상 glob: 폴더가 `<improve_root>/state`이고 마지막 칸이 보호 이름에 맞는 것, 폴더가 improve root이고 마지막 칸이 `state`에 맞는 것이다. 예: `rm .improve/state/review-runn*`, `review-{a,b}*`. 상대 이름은 호출 폴더에서 푼다.
  - improve root 안·그 자리·그 위에서 시작하는 `find`의 `-delete`와 `-exec` 쓰기 명령이다. 시작 경로가 `.`·최상위·`..`·`~`·`/`이거나 없는 경우다.
  - 최상위에서 `find . -name '*.pyc' -delete`도 거부된다. `find src …`는 통과한다.
  - `-n` 없는 `git clean`: 그런 경로이거나 경로가 없을 때 `-x`·`-X`가 있거나 `<improve_root>/state`가 git 무시 대상이 아니면 거부한다. `git stash -a`도 거부하고, state 폴더가 무시 대상이 아니면 `-u`도 거부한다.
  - 그런 폴더에서 이름을 받아 쓰기 명령을 돌리는 `xargs`, 그런 폴더나 그 위로 가는 `rsync`, `--remove-source-files`로 그 폴더에서 빼 오는 `rsync`다.
- `..`가 든 경로는 적힌 그대로와 `.`·`..`를 접은 철자로 함께 판정한다. 링크는 따라가지 않는다(`~`나 `$HOME` 위로 올라가는 `..`는 홈을 벗어나므로 적힌 그대로만 판정한다). `cp`·`mv`·`install`·`ln`에 `-t DIR`, `-tDIR`, `-vt DIR`, `--target-directory[=]DIR`이나 그 줄임(`--targ=DIR`)으로 준 대상 폴더는 그 폴더와 `DIR/<원본마다의 이름>`으로 판정하고, 그런 `ln`의 원본은 그것이 가리키는 곳으로 가는 링크로 판정한다. 이 판정은 거부를 더하기만 한다. 마지막 낱말도 여전히 대상으로 보므로, 보호 자리에서 밖으로 하는 복사는 계속 거부된다. 옵션은 적힌 그대로의 낱말에서 읽는다(`-T`는 `-t`가 아니고, `-S`는 값을 받고 `-s`는 받지 않는다). 그래서 `-T`로 밖으로 하는 복사는 통과한다. 적힌 그대로의 낱말을 판정하는 낱말과 맞출 수 없는 명령은 두 가지 읽기로 모두 판정하고 모든 피연산자도 대상으로 본다. 따옴표 안에 공백이 든 이름은 한 이름으로 본다.
- 명령을 호출과 떼어 돌리는 `run_detached.py start --log LOG [--cwd DIR] [--name NAME] -- 명령`은 같은 뜻의 맨 호출 `>LOG && cd DIR && 명령`으로 판정한다. 모든 가드가 그 명령과 로그 파일과 폴더에 스크립트가 없을 때와 같은 답과 사유를 낸다. 그다음 적힌 그대로도 판정하므로 거부를 더하기만 한다. 호출에 그 스크립트의 이름이 있으면 `start`와 그 뒤의 `--`가 든 명령을 모두 본다. 스크립트를 무엇으로 부르든(python, `uv run`, 변수, 셸에 넘긴 글) 같다.
- 거부하지 않는 것: 실행 중에 만든 경로(변수, 명령 치환, 경로의 폴더 부분에 든 glob), 미리 놓은 링크를 거친 경로, `~`나 `$HOME` 위로 올라가는 `..`, 작업 폴더 기준의 상대 이름(다음 줄의 판정은 예외), `g`가 붙은 이름의 GNU 도구(`gcp`·`gmv`·`ginstall`·`gln`·`gtouch`), `--parents`를 준 복사(원본 경로를 대상 폴더 아래에 그대로 둔다), `-t` 없이 마지막 낱말로 준 폴더(`cp x ~/.claude/scripts/`: 그 안의 원본 이름은 판정하지 않는다. 다음 줄의 형식은 예외), 폴더를 옮긴 뒤 상대 이름으로 쓰는 셸, 셸 구문(`if`·`then`·`do`) 안의 명령, 앞붙이로 모르는 이름(`stdbuf`·`caffeinate`·`gtimeout`) 뒤의 삭제, 삭제 가드가 앞붙이를 벗겨 다시 읽지 않는 명령의 앞붙이 뒤 삭제(셸에 넘긴 글 안쪽의 앞붙이(`bash -c 'timeout 5 git clean -fdx'`), 셸 읽기가 전체를 모르는 호출, 폴더를 바꾸는 앞붙이(`env -C`·`sudo -D`), `env -S`, `doas -C`, 표 밖의 앞붙이 옵션이나 시간(`timeout --sig KILL 5`·`timeout 1m30s`), 뒤에 명령 자리가 없는 앞붙이, 벗길 앞붙이 낱말에 `$(`나 역따옴표가 든 명령(`sudo -u "$(whoami)x" find . -delete`), 8,192자나 명령 200개를 넘는 호출. 그 밖의 앞붙이 `timeout 5`·`sudo -u X`·`doas` 뒤의 삭제는 앞붙이 없는 삭제와 같게 판정한다. 한 호출 안에서는 state 폴더를 git이 무시하는지 폴더·대상마다 한 번만 묻고 그 첫 답으로 판정한다), 스크립트 파일의 쓰기, 경로를 적지 않고 작업 폴더에 쓰는 압축 해제(`-C` 없는 `tar -x`), Write·Edit·Bash 밖의 도구, 이 훅이 로드되지 않은 세션이다.
- 위의 규칙을 모두 통과한 호출에 한 가지를 더 묻는다. 확실히 읽히는 명령이 서 있는 폴더에서 보호 자리에 쓰는가다. 주 세션과 서브에이전트에 같고, 같은 가드가 같은 사유로 답한다. 확실히 읽히지 않으면 묻지 않는다. 그래서 모르는 선택지나 프로그램은 거부를 더하지 않는다.
  - 폴더가 확실한 때: 호출 폴더이거나, 글자 그대로 적은 폴더로 가는 단순한 `cd`로만 이어진 폴더다. 그 폴더가 실제로 있고, 같은 `&&` 목록에서 그 `cd`를 건너뛰게 할 명령이 앞에 없어야 한다. 하위 셸, 묶음, 조건, 반복문, 함수, `||`, `&`, `pushd`, `popd`, `env -C`, `cd -`, `cd -P`, 변수나 glob으로 가는 `cd`가 나오면 그 호출의 나머지는 묻지 않는다.
  - 그 폴더에서 판정하는 것: 글자 그대로인 이름으로 보내는 리다이렉션과 아래 프로그램이다. 프로그램은 낱말이 모두 글자 그대로이고 선택지가 괄호 안의 글자뿐일 때만 본다. `rm`(`rRfvd`), `mv`(`fv`), `cp`(`RrapPfvLH`), `tee`(`ai`), `touch`(`acm`), `trash`(`vF`), `sort`(`bdfgnruVMhs`와 `-o 파일`·`--output=파일`), `uniq`의 둘째 파일(`cdiu`), `zip`의 보관 파일(`qr`)과 `-m`이 담는 파일, `gzip`·`gunzip`·`bzip2`·`bunzip2`·`xz`·`unxz`(`fnNqv`와 `1` ~ `9`). 경로의 링크는 따라가고, 링크 자체를 지우거나 옮기는 것은 통과한다. 파일을 이미 있는 폴더로 `cp`·`mv`할 때, 링크를 따라간 그 폴더가 `~/.claude`이거나 그 안이거나 바로 `<improve_root>/state`이면 폴더에 파일마다의 이름을 붙인 경로로 판정한다. 그래서 메모리 폴더로 메모를 베끼는 것은 통과하고, `cd <improve_root>/state && cp <폴더>/review-rounds.tsv .`은 거부한다. 그 밖의 폴더면 폴더 자체로 판정한다. 그래서 놓인 파일을 `/tmp/`로 베끼는 것은 통과한다.
  - 디스크에 있는 폴더를 이미 있는 폴더로 `cp -R`·`cp -a`하면 내용이 떨어지는 자리로 판정한다. 보호 자리면 거부하고, 보호 자리의 윗폴더면(`cp -R x/. ~`·`cp -R x/. <improve_root>/state/`) 원본에 그 자리로 이어지는 이름이 있을 때 거부한다. 이 선택지로 파일을 `<improve_root>/state`에 복사하면 선택지가 없을 때처럼 파일의 이름으로 판정한다.
  - 그래도 거부하지 않는 것:
    - 확실하지 않은 폴더 이동 뒤의 상대 이름(`for i in 1 2; do echo x >> a.jsonl; cd <보호 폴더>; done`·`cd <보호 폴더> || cd /tmp; …`·`d=<보호 폴더>; cd $d; …`·`cd -`), `||`나 `&`로 끝나는 명령
    - 프로그램에 파이프나 파일로 넘긴 이름(`find <보호 폴더> -name '*.jsonl' | xargs rm`·`echo <경로> | zip -m x.zip -@`)
    - `rsync`·`ditto`로 하는 폴더째 복사, 원본이 아직 없거나 glob이거나 `/`로 끝나는 복사, `~/.claude` 안의 폴더로 옮겨 간 뒤 `cp -R`·`cp -a`로 하는 파일 복사(`cd <보호 폴더> && cp -a <폴더>/a.jsonl .`)
    - 위의 프로그램에 다른 선택지를 준 것(`xz -T0`·`sort -uo 파일`·`gzip -r`), 낱말이 글자 그대로가 아닌 것(`trash "$X"`·`trash $(…)`), 앞붙이(`sudo`·`nice`) 뒤의 것, `cd` 뒤의 다른 프로그램(`cd <보호 폴더> && truncate -s 0 a.jsonl`·`cd <improve_root>/state && rsync <폴더>/review-rounds.tsv .`, `install`도 같다)
    - 이름을 바꾼 `run_detached.py` 복사본이나 다르게 적은 이름(`RUN_DETACHED.py`, glob)으로 돌린 명령, 셸에 넘긴 글에 이스케이프한 따옴표가 있는 호출(`bash -c "… -- rm \"<경로>\""`·`bash -c 'echo '\''a'\''; … -- rm <경로>'`), `--`가 배열 안에 있거나(`"${A[@]}"`) 스크립트 파일 안에 있는 호출, 실행 중에 정해지는 `--cwd`(`--cwd "$D"`) 뒤의 상대 이름
    - 목록에 없는데 파일을 지우거나 덮어쓰는 프로그램(`sponge`·`ex`·`sqlite3`·`file -C`·`rg --pre`·이름을 바꾼 복사본)
    - 코드 글 안의 쓰기(`python -c`·`sed -n 'w <경로>'`·`awk '{print > "<경로>"}'`), 홈에 푸는 보관 파일(`tar -xf a.tar -C ~`)
    - 메인 세션의 `rm -r <기록 폴더>`. git이 무시하는 폴더라 지운 파일은 되돌릴 수 없다.
- 인터프리터나 다른 프로그램이 실행하는 코드는 판정하지 않는다. 예외는 아래의 닫힌 목록이다. 그래서 다음도 거부하지 않는다.
  - `python -c`·`node -e`·`ruby -e`·`uv run python -c`·python heredoc·python으로 파이프한 글(`cat <<EOF | python3`) 안의 쓰기
  - 서브에이전트가 python heredoc 안에서 `runpy.run_path`로 장부 스크립트를 부르는 것
  - 리다이렉션도 구분자도 없는 따옴표 문자열로 다른 프로그램(`find -exec`·`awk`·`ssh`·`osascript`·git 별칭 등 셸 코드를 실행하는 프로그램 전부)에 넘긴 셸 코드. 예: `ssh localhost 'rm …'`
  - 프로세스 치환(`cat <(…)`·`source <(…)`)
  - 공백이 든 따옴표 대입 뒤의 셸(`FOO='a b' bash -c …`)
  - 같은 명령 안에서 쓴 뒤 `.`·`source`로 읽는 스크립트 파일
  - 데이터 판독 명령이 heredoc이나 따옴표 문자열로 쓴 파일을 뒤의 호출이 실행하는 것(`echo '…' >> ~/.zshenv` 같은 셸 시작 파일, git 훅)
  - 이전 호출이 깔아 둔 git 훅이 커밋 메시지를 실행하는 것(호출 두 번)
- 겹으로 막으려면 settings의 `permissions.deny`에 같은 경로를 더한다. 예: `"Edit(~/.claude/projects/**/*.jsonl)"`, `"Write(~/.claude/projects/**/*.jsonl)"`. 폴더 전체에 걸면 메모 파일 쓰기도 막힌다.
- 그 폴더의 `.jsonl`을 `rm`처럼 쓰기 명령과 함께 적은 Bash는 실패할 명령이어도 거부한다.
- 보호 대상에 쓰지 않는데도 거부하는 명령이 있다.
  - `-C` 뒤 어디에든 쓰기 낱말이 있는 git 명령(`git -C … log --grep reset`)
  - 보호 폴더 밖으로 복사하는 `find -exec cp`, 보호 폴더를 백업하는 `tar -C`, `xattr -l`
  - 보호 이름을 품기만 한 이름(`review-rounds.tsv.bak`)과 다른 곳에 둔 회차 장부의 사본. 닫힌 표의 프로그램도 같다(`/tmp/review-rounds.tsv`에 쓰는 `sort -o`·`uniq`·`gzip`·`trash`).
  - `home/.claude`로 시작하는 상대 경로
  - `-i`로 읽히는 `ruby -I`
  - 판독 명령이 아닌 프로그램이 받는 heredoc 본문이나 따옴표 문자열에 보호 경로 쓰기가 글로만 든 명령(`git commit -F -` 메시지 포함)
  - 서브에이전트가 장부 명령을 따옴표 안에 적어 검색하는 명령(`rg 'devenv_engine.py lanes add' README.md`)
  - `run_detached.py start`로 돌린 명령. 맨 명령이 거부되는 것은 모두 그렇다. 예: 봉인 폴더가 있는 저장소에서 `--cwd`로 기록 폴더를 주고 그 안의 파일을 읽기만 하는 호출(`--cwd <improve_root>/state -- wc -l review-rounds.tsv`), 서브에이전트가 글로 넘기거나(`-- bash -c 'python3 scripts/test_runner.py …'`) `env A=1` 뒤에 적은 시험 실행. 다음 둘은 감쌌을 때만 거부된다.
    - `--cwd`를 준 호출 뒤에 `&&`로 이은 맨 명령. 그 상대 이름을 그 폴더에서도 읽는다(`… --cwd <보호 폴더> -- ls && echo a > n.jsonl`).
    - `--cwd`를 준 명령을 한 호출에 너무 많이 띄우는 서브에이전트의 호출. 판정할 시간이 다한다(서른 개 남짓부터이고, 컴퓨터가 바쁘면 더 적다). 여러 개는 호출을 나누어 띄운다.
- 설정 절 보호와 lean-off 보호는 명령 어디에 있든 낱말을 본다. 그래서 그 낱말이 함께 나오기만 한 명령도 거부한다.
- 사용자가 시킨 정리 명령도 거부한다. 예: `rm -rf ~/.claude/projects/<slug>`. 이런 명령은 사용자가 터미널에서 직접 실행한다.
- 서브에이전트는 레인 장부를 읽을 수만 있다. `lanes table`·`lanes check`는 통과한다.
- `agent_id`가 붙은 Bash 호출이 `lanes add`·`defer`·`done`·`drop`·`baseline`·`settle`을 부르면 거부한다. 진입 스크립트로 부르든 `lane_ledger.py`로 부르든 같다.
- 같은 단순 명령에서 `devenv_engine.py` 뒤 어디에 `lanes`가 있든, 그 뒤에는 글자 그대로의 `table`·`check`만 통과한다. 진입 스크립트 자신의 플래그(`--gate` 등)와 리다이렉션(`2>&1`·`>/dev/null`·`<<< x`·`3<&0` 등)은 건너뛰고 본다. 그 자리의 변수·명령 치환·xargs 자리표시는 거부한다.
- 인터프리터로 돌린 `lane_ledger.py`(`runpy` 포함)도 뒤에 `table`·`check`가 없으면 거부한다. 변수에 통째로 담은 명령과 스크립트 파일에 적은 명령은 잡지 못한다.
- 서브에이전트는 `review status`만 부를 수 있고 `review record`는 부를 수 없다. 회차는 메인 세션만 기록한다. `agent_id`가 붙은 Bash 호출이 `review` 뒤에 글자 그대로의 `status`가 아닌 것을 적거나 `review_rounds.py record`를 부르면 같은 방식으로 거부한다. 인터프리터 옵션을 앞에 둔 실행, `-m review_rounds`, 스크립트를 프로그램으로 실행한 것도 같다. 이름이 `test_`로 시작하는 파일은 스크립트로 보지 않는다.
- 서브에이전트는 `dispatch order --dry-run`·`dispatch plan --dry-run`·`dispatch_check.py plan --role`·`dispatch audit`만 부를 수 있고 `dispatch order`·`dispatch close`·`dispatch merge`·`dispatch live record`·`dispatch plan`은 부를 수 없다. 봉인·종결·병합·실물 결과의 기록과 발주문의 틀 쓰기는 메인 세션만 한다. `agent_id`가 붙은 Bash 호출이 `dispatch` 뒤에 글자 그대로의 `audit`이 아닌 것을 적거나 `dispatch_check.py order`·`close`를 부르면 같은 방식으로 거부한다. 예외는 단일 명령 하나뿐이다.
  - 연결자·줄바꿈·주석·`$`·백틱·`<`가 없어야 한다.
  - 스크립트가 읽는 방식으로 인자가 `order --dry-run <order file>`이거나 `plan --dry-run <area folder> <name>`이어야 한다. 값을 받는 옵션은 다음 낱말을 값으로 받으므로 `--home --dry-run`의 `--dry-run`은 home이고 `--tree --dry-run`의 `--dry-run`은 tree다.
  - 옵션은 `order`에는 `--home`만, `plan`에는 `--home`·`--tree`·`--paths`·`--raise`만 줄 수 있다.
  - 진입 스크립트가 아니라 `dispatch_check.py`로 부른 `plan <area folder> <name> --role review|judge|goal`도 통과한다. `--dry-run`은 한 번 있어도 없어도 되고, 그 밖의 옵션은 `--home <dir>`만 줄 수 있다. `--role`은 `plan`과 두 이름 뒤에 한 번, 셋 가운데 한 값과 함께 오고, 다른 옵션의 값으로 먹힌 것이면 안 된다.
  - `python -m dispatch_check`·`runpy.run_module`·모듈 가져오기·표준 입력 실행은 이때도 거부한다.
- 진입 스크립트의 명령 자리에 실행 중에 만든 낱말(`$X`·백틱·glob·중괄호)이 있으면 리다이렉션 뒤여도 거부한다.
- 닫힌 목록(카운터 `guard` 14): 서브에이전트 Bash 명령은 보호 이름이 작용하는 자리에 있을 때 `engine name in a subagent command outside the allowed forms` 사유로 거부한다. 글에 이름이 있는지가 아니라 자리를 본다.
  - 증거 이름: 봉인 폴더 `dispatch-seal`, `<improve_root>/state`와 그 안의 기록 파일, 판정문(`-verdict`)
  - 엔진 스크립트 이름: `devenv_engine`·`dispatch_check`·`review_rounds`·`lane_ledger`·`records.py`·`evidence_seal`·`publish_check`·`test_runner`
- 작용하는 자리는 다음이다.
  - 실행되는 것: 명령 낱말, 인터프리터가 돌리는 스크립트 낱말과 모듈 낱말, `-c`·`-e` 코드, 표준 입력의 코드(heredoc·here-string·파이프·`< <(...)`·`< 파일`), 셸·`eval`·`source`·`.`·`xargs`·`find -exec`가 실행하는 글. 두 종류의 이름을 모두 센다.
  - 쓰기 대상: 출력 리다이렉션, 읽기 명령이 아닌 프로그램의 낱말, 그런 프로그램 앞에 붙인 대입(`V=<판정문> python3 x.py`·`env V=...`)과 같은 호출에서 `export`한 대입의 값. 증거 이름을 센다. 엔진 스크립트 이름은 호출이 `~/.claude` 아래 경로(놓인 파일과 설치된 파일)를 적을 때만 센다.
  - 파이프·`< <(...)`·here-string·heredoc으로 읽기 명령이 아닌 프로그램에 넘어가는 글. 판정문은 `< 파일`의 이름도 센다. `xargs`·`parallel`과 그룹이나 `while read` 안의 명령도 받는 프로그램이다.
  - 보호 이름이 든 본문을 heredoc·here-string·`echo`·`printf`로 저장하고 같은 호출에 읽기가 아닌 명령이 있는 것. 보호 이름 없는 `cd`와 `mkdir`은 읽기로 본다. `git`은 설정에 적힌 프로그램을 실행하므로 이 자리에서는 읽기로 보지 않는다. 저장만 하면 통과한다. 파이프로 읽기 명령에만 넘어간 글은 저장이 아니다.
- 세지 않는 것: 읽기 명령의 낱말, git에 `-m`으로 준 메시지(`commit`·`merge`·`tag`·`stash push`), 새로 만드는 브랜치의 이름, `switch`·`merge`·`pull` 뒤의 브랜치 이름, 검색어, 줄 전체가 주석인 줄, 보호 대상에 닿지 않는 glob(`tests/*.py`, 파이썬의 `*`). 그래서 `cat <판정문>; echo $HOME`, `grep x tests/*.py`, `git add scripts/records.py`, `print(2 * 3)`이 든 heredoc은 통과한다.
- 읽기 명령은 닫힌 표 하나다(`hook_read.py`의 `READERS`). 맨 이름이나 시스템 폴더의 경로로 부른 것만 센다.
  - `cat`·`head`·`tail`·`wc`·`ls`·`jq`·`diff`·`cmp`·`stat`·`grep`·`cut`·`tr`·`nl`·`comm`·`paste`·`echo`·`printf`·`test`·`cd` 등
  - 쓰거나 실행하지 않는 때만: `-i`·`-f`와 `w`·`W`·`e` 명령이 없는 `sed`, `-delete`·`-ok`·`-fprint`·`-fls`와 다른 프로그램의 `-exec`가 없는 `find`, `--pre`·`--hostname-bin` 없는 `rg`, `-o`·`--compress-program` 없는 `sort`, 파일 하나를 받은 `uniq`, `-C` 없는 `file`, `--output`(줄인 이름 포함)과 `git grep -O`가 없는 `git diff`·`log`·`show`·`status`·`blame`·`grep`·`ls-files`·`rev-parse`
  - `awk`·`perl`·`less`·`more`·`mkdir`·`tee`는 표에 없다.
  - `xargs`·`gxargs`가 더하는 낱말은 옵션일 수 있다. 그래서 그 뒤의 `sort`·`git` 등은 명령이 `--`로 끝날 때만 읽기로 본다(`xargs git diff --`).
- 가드가 아는 인터프리터·셸·실행기로 돌리거나 제 경로로 바로 돌리는 엔진 스크립트는 다음으로만 실행할 수 있다. 앞에 붙일 수 있는 것은 `nice`와 맨이름 `timeout <number>`뿐이고, 대입은 붙일 수 없다.
  - 시험 실행: `python -m unittest`, `tests/test_*.py` 파일, `-m py_compile`, `-m json.tool`. 앞의 `uv run`·`nice`는 허용한다. 맨이름 `timeout <number>` 앞붙이도 허용한다(ASCII 숫자와 붙일 수 있는 `.` 소수 부분만, 옵션·접미사 없음. `nice`와 `timeout`은 어느 순서로든 각각 한 번. 나머지는 앞붙이가 없을 때와 같게 판정한다). 옵션은 닫힌 표로 읽는다. python은 스크립트 앞에 `-I`·`-B`·`-u`(묶음 `-IB` 포함)만 받고 그다음 `-m <module>`·`-c`·`-`다. `uv run`은 `python` 앞에 `--no-project`·`--frozen`·`--directory`·판 번호(`3.13`)를 붙인 `--python`이나 `-p`만 받는다(`--opt value`·`--opt=value`·`-p3.13`). 그 밖의 옵션은 `-X`·`-W`·`-O`·`--with`·`--project`·`--cache-dir`·`--index`·`--reinstall-package`·`uv run --`를 포함해 `option not in the table`으로 거부한다. `-m json.tool`에 둘째 파일 인자(쓰는 출력 파일)나 json.tool 자신의 옵션이 아닌 옵션이 있으면 거부한다. `uv run <engine script>.py`와 `uv run --no-project <engine script>.py`는 스크립트가 바로 다음 낱말이고 `-`로 시작하지 않을 때만 `python` 낱말이 있을 때와 같게 판정한다. 그 자리에 다른 낱말이나 옵션(`--cache-dir=<dir>/test_runner.py` 포함)이 있으면 전과 같은 판정이다.
  - 엔진 읽기: `dispatch order --dry-run`·`dispatch plan --dry-run`·`dispatch_check.py plan <area folder> <name> --role review|judge|goal`·`dispatch audit`·`review status`·`lanes table`·`check`·`doctor`·`paths`·`publish-check`, 그 자리에 `--log`를 두지 않은 `test_runner.py`
- 호출 어디에든 보호 이름이 있으면, 판정할 수 없는 것도 거부한다.
  - 셸 판독기가 따라가지 못하는 글
  - 작용하는 자리에 있는, 실행 때 만들어지는 낱말. 같은 호출에서 `=`로 글자 그대로 한 번 대입되고 반복문·`read`·`+=`·배열·첨자·`set --`·하위 셸로 다시 묶이지 않은 변수만 풀어서 본다.
  - 따라가지 못하는 폴더 이동과 함께 있는, 읽기가 아닌 프로그램
  - 뒤 명령의 뜻을 바꾸는 대입: `PATH`·`CDPATH`·`HOME`·`IFS`·`ENV`·`BASH_ENV`·`ZDOTDIR`·`PYTHON…`·`LD_…`·`DYLD_…`·`GIT_…`·`RIPGREP_CONFIG_PATH`·zsh 특수 이름·첨자, 함수와 별칭의 정의. `TZ`·`LC_ALL`·`LANG`은 괜찮다.
  - 판정문 이름처럼 보이기만 하는 낱말이 있으면 읽기도 잘못 거부할 수 있다(`for s in visual-verdict ...; do sed -n 1,200p $M/$s/SKILL.md; done`).
- 구현 tier가 아닌 타입의 판정문 heredoc(`cat > <path> <<'DEVENV_VERDICT_EOF'`)은 통과하고, 끝 줄 뒤에 이어지는 명령은 따로 부른 것처럼 판정한다. 구현 tier의 것은 거부한다.
- 판정문 이름은 위의 자리에서 폴더를 가리지 않고 센다. 읽기 명령이 아닌 프로그램의 제 낱말만은 다음 넷 가운데 하나일 때 센다. 기록 영역에 닿을 수 있는 경로, `이름=값` 낱말의 값(`--file=<판정문>`), 실행 때 만들어지는 낱말, 파일로 리다이렉트하거나 쓰거나 코드를 실행하는 것으로 알려진 프로그램(`cp`·`rm`·`tee`·`sed -i`·git의 쓰기 하위 명령·인터프리터)의 낱말이다. 그 밖의 낱말은 언급이다(`pgrep -fl 'review b-verdict'`·`gh pr create --body '...'`). 기록 영역은 `records_root`, 기본 `.claude/reports`, 설정한 improve root와 기본 `.improve`다. main worktree와 최상위 아래를 모두 보고, 규칙 파일을 바꿔도 줄지 않는다. 경로는 호출 폴더와 명령이 옮겨 가는 폴더 모두에서 푼다.
- 다음도 이름을 적은 것으로 센다.
  - python 코드가 상수 조각으로 만든 보호 이름·경로·판정문 이름이다. 예: `+`, 붙인 리터럴, f-string, `os.path.join`, `Path(...) / ...`, `%`, `.format`(목록·튜플을 넘긴 `''.join`은 접지 못한다).
  - 링크를 거쳐 상태 폴더로 닿는 경로 낱말, 원본이 그 폴더 안·그 자리·그 위인 `ln`이다.
  - 기록 영역에 닿는 glob이나 폴더다. 같은 호출에 보호 이름이 있거나, 엔진 스크립트나 봉인 폴더의 이름에 맞는 glob이 있을 때만 센다. `rm -r <improve_root>/engine`에는 둘 다 없어 아래의 `guard` 22가 판정한다.
  - 경로 낱말이 64개를 넘거나 한 낱말이 4096자를 넘는 경우다.
- 놓치는 것은 다음이다.
  - 저장한 파일을 다음 호출에서 실행하는 것
  - 프로그램의 출력을 파일에 받아 같은 호출에서 실행하는 것(`git show HEAD:scripts/records.py > x.py; python3 x.py`), 엔진 스크립트를 다른 이름으로 복사해 실행하는 것
  - 파일에 받은 출력을 `patch`처럼 입력에 따라 파일을 고치는 프로그램에 넘기는 것(`patch -p0 < x.diff`)
  - 스크립트를 돌린다고 가드가 알지 못하는 프로그램으로 엔진 스크립트를 실행하는 것(`coverage run scripts/records.py ...`)
  - 쓴다고 가드가 알지 못하는 프로그램에 기록 영역 밖의 판정문을 낱말로 주는 것(`uniq x docs/b-verdict.md`), 그런 프로그램이 실행하는 긴 글 속의 판정문 경로(`vim -c 'w <판정문>'`)
  - 저장소의 엔진 소스 파일을 바꾸는 것. git이 추적하는 파일이고, `~/.claude` 아래의 파일은 계속 거부한다.
  - 다른 인터프리터(`node -e`·`perl -e`·`ruby -e`)가 만든 조각, 실행 중 계산(`chr`·base64·환경 변수), 한 호출에서 만들고 다음 호출에서 쓰는 링크
- 기록 영역 밖의 판정문 이름 파일을 Write·Edit로 쓰는 것은 이 가드의 대상이 아니다.
- 이 거부 글은 고정 글 뒤에 `Refused here:`와 명령이 걸린 종류를 모두 적는다. 종류마다 한 번, 명령 안에서 처음 걸린 자리 순서다. 종류는 `variable assignment`·`$ character`·`backtick`·`heredoc or here-string`·`group or brace`·`background or case separator`·`unreadable command`·`verdict file written by an implementation tier`·`write into a guarded place`·`echo outside the accepted form`(저장한 글)·`option not in the table`·`known program in a form not on the list`·`segment not on the list`다.
  - `option not in the table`은 표에 없는 옵션을 셋까지 괄호에 싣는다. 긴 옵션은 `=` 앞까지, 짧은 옵션 묶음은 처음 걸린 글자 하나(`-s`)만이다. 옵션의 값은 싣지 않는다.
  - 마지막 두 종류만 프로그램 낱말(ASCII 영문자·숫자·`_`·`-`, 32자 이하, `-`로 시작하지 않음)을 셋까지 괄호에 싣는다. 그 밖의 명령 글은 싣지 않는다.
  - 종류를 찾지 못하면 `form the guard cannot classify`를 적는다. 종류를 찾는 동안 훅의 시간 한도가 지나면 `not explained: time limit`를 적고, 거부는 `guard` 14 그대로다.
- 적용 범위(카운터 `guard` 14): 위의 이름을 적지 않은 삭제, `dispatch-seal`을 적지 않은 봉인 쓰기, 닫힌 목록은 `<improve_root>/state/dispatch-seal`이 있는 저장소와 경로가 그런 저장소에 닿는 명령에서만 판정한다. 그 이름에 무엇이든 있거나 확인할 수 없으면 있는 것으로 본다.
- 판정문을 폴더째로나 glob으로 없애는 것(카운터 `guard` 22): 서브에이전트의 `rm`·`mv`가 기록 영역의 판정문을 지우거나 옮기면, 명령에 판정문 이름이 없어도 거부한다. 기록 영역은 위와 같고, 호출 폴더의 저장소와 그 main worktree의 것만 본다. 이 판정은 셸을 따라가지 않는다. 확실히 읽히는 형식만 판정하고 그 밖의 형식은 통과시킨다. 위의 줄에 든 형식의 `trash`(확실한 폴더, 선택지는 `-v`·`-F`만)는 `rm`처럼 센다.
  - 거부하는 것: 어느 깊이에든 판정문이 든 폴더, 기록 영역을 품은 폴더, 그런 파일이나 폴더로 펼쳐지는 glob. 사유는 `this removes or moves verdict files, or a folder that holds them or holds too many files to check`로 시작한다.
  - 폴더에서 기록 영역과 겹치는 부분만 훑고 링크는 따라가지 않는다. 영역 안에 있지도 영역을 품지도 않은 경로는 아예 열지 않는다. 한 명령에서 훑은 것과 glob이 영역에서 낸 경로를 합쳐 5,000개를 넘으면 거부한다.
  - 판정하는 낱말: 글자 그대로인 낱말(따옴표가 있어도 된다)과, 따옴표 없이 glob 글자가 `*`·`?`뿐인 낱말이다. `**`는 `*`로 읽는다. `rm`은 피연산자를 모두, `mv`는 원본만 본다. `mv`의 낱말이 여럿이면 마지막 낱말은 옮겨 갈 자리이므로 원본으로 판정하지 않는다. 여러 경로로 펼쳐지는 glob이어도 그렇다.
  - 판정하는 폴더: 절대 경로는 셸이 어디에 있든 판정한다. 상대 경로는 그 앞에 폴더를 바꾸는 명령(`cd`·`pushd`·`popd`·`chdir`·`env -C`)이 없으면 호출 폴더에서 읽는다.
    - 명령 글이 글자 그대로인 낱말 하나로 가는 `cd`로 시작하면, 폴더를 바꾸는 둘째 명령 전까지 그 폴더에서 읽는다. 옵션·`~`·`$`가 없고, 묶음 안이 아니며, 뒤가 `|`나 `&`가 아닌 `cd`만이다.
    - 그 낱말에 `..`이 있으면 적힌 대로 접은 폴더와 링크를 푼 폴더를 둘 다 판정하고, 하나라도 걸리면 거부한다.
    - 그 폴더가 없으면 호출 폴더에서 판정한다. 뒤가 `&&`여도 같다.
    - 위의 줄에서 확실하다고 한 폴더(`cd docs && cd .. && rm -r .improve/engine`)도 센다. 그 줄에 든 형식의 `rm`·`mv`만이다.
  - 확실하지 않아 통과시키는 것:
    - 확실하지 않은 방법으로 폴더를 바꾼 뒤의 상대 경로다. 건너뛸 수 있는 `cd`, 묶음·하위 셸·`bash -c` 안의 `cd`, `cd -P`, `pushd`, `env -C`가 그렇다.
    - 중괄호 목록과 범위(`{a,b}`·`engin{d..f}`), `[ ]`, 따옴표나 역슬래시가 섞인 glob, `~`나 `$`가 든 낱말, `**`가 한 폴더보다 깊이 닿는 자리다.
    - 판독기가 모르는 명령 글이다.
  - 적용 범위는 위의 `guard` 14와 같은 저장소다. 다른 거부가 먼저 걸리면 그 사유가 나간다.
  - 전과 같이 통과하는 것: 판정문이 없는 폴더, 기록 영역 밖의 저장소 사본과 다른 저장소, 이름을 적어 지우는, 판정문이 아닌 파일(이름을 적어 판정문을 지우는 명령은 통과하지 않는다. 전부터 위의 닫힌 목록이 거부한다), 링크 자체, 기록 영역으로 옮기거나 베끼는 명령, 메인 세션의 모든 호출.
  - 그래서 남는 틈:
    - 확실하지 않은 `cd` 뒤의 삭제는 이 저장소의 판정문을 지워도 놓친다(`cd docs; cd -; rm -r .improve/engine`). 묶음이나 하위 셸 안의 `cd` 뒤도 모두 같다. 그 묶음이 파이프나 백그라운드에 들었는지는 가리지 않는다(`{ cd x; }; rm ...`, `{ cd x; } | cat; rm ...`).
    - 맨 앞의 `cd`가 백그라운드로 보낸 목록에 들어 있으면(`cd x && y & rm ...`) 셸이 옮겨 간 것으로 읽는다.
    - 함수 안에 적은 삭제는 적힌 자리의 폴더에서 판정한다. 그래서 사본을 지우는 `f() { rm -rf .improve/engine; }; cd ../copy; f`도 거부한다.
  - 이름이 있는 `rm`·`mv`로 읽지 못하는 것: `xargs`에 준 이름, 폴더를 덮는 `ln -sfn`, `shutil.rmtree` 같은 코드, `git rm`·`git checkout`(기록은 git이 추적하지 않는다), 이름이 다른 같은 프로그램(`grm`), 판독기의 표에 없는 앞 낱말(`caffeinate`·`stdbuf`·`uv run`·`busybox`).
- 구현 tier는 기록 영역의 판정문(`<key>-verdict.md`·`<key>-verdict.r<N>.md`)을 Write·Edit로 쓸 수 없다(카운터 `guard` 16). 기록 영역은 위 닫힌 목록과 같고, 적힌 경로와 실제 경로를 둘 다 본다. Bash 쓰기는 닫힌 목록이 거부한다.
  - 구현 tier는 타입의 정의가 `devenv-requires-order-line`을 둔 서브에이전트다. 정의는 찾은 정의·놓인 파일·묶음 사본을 모두 본다.
  - 검수 tier(Write를 막은 정의)의 판정문 heredoc은 본문을 데이터로 본다. 본문에 엔진 경로나 봉인 폴더를 인용해도 같다.
- 서브에이전트 호출은 CPU 시간 5초(SIGPROF)와 벽시계 30초(SIGALRM) 안에 판정하고, 먼저 닿은 쪽이 제한이다. 그래서 컴퓨터가 바쁘거나 git이 느려 늦어진 호출은 30초를 넘을 때만 거부한다. Windows에는 제한 시간이 없다.
  - CPU 시간 5초를 넘는 것으로 아는 평범한 명령은 셋이다. `run_detached.py start`로 감싼 호출을 한 줄에 30개쯤 이은 것, 따옴표가 6,000개쯤(20 KB쯤의 한 줄 JSON) 든 낱말이 역슬래시 뒤 공백(줄 잇기 포함)이 있는 명령에 든 것, 그리고 쉼표 뒤에 공백이 없는 숫자 배열처럼, 쉼표를 빼면 숫자가 7,000자쯤 이어지는 낱말이다.
  - 판정이 부른 하위 프로세스(git)의 CPU 시간은 세지 않아 그쪽은 30초만 막는다. 그래서 멈춘 판정은 벽시계 5초로 재던 때보다 늦게 거부된다.
  - 판정이 예외로 끝나거나 제한 시간을 넘기면 「could not be judged」 사유로 거부한다(카운터 `guard` 17).
  - 읽을 수 없는 입력도 거부한다. 예: 객체가 아닌 `tool_input`, 문자열이 아닌 Bash 명령.
  - 메인 세션 호출은 전과 같이 판정한다.
- 서브에이전트는 Bash 명령을 백그라운드로 띄울 수 없다. `agent_id`가 붙은 Bash 호출이 `run_in_background`를 참 값(`true`, 또는 참으로 읽히는 다른 값)으로 두면 lean 모드가 켜져 있든 꺼져 있든 거부한다(카운터 `guard` 20).
  - 자기 백그라운드 명령이 도는 동안 턴을 끝낸 레인은 그 명령이 끝나도 깨어나지 않아 일이 멈춘다.
  - 거부 사유가 길을 알린다. 같은 명령을 앞에서 돌려 끝까지 기다린다. 한 번에 끝나지 않으면 호출마다 도구의 timeout 안에 끝나게 나눠 돌린다. 떠 있어야 하는 프로세스는 앞 실행 명령 안에서 띄우고 반환 전에 끝낸다.
  - 메인 세션 호출과 그 값이 없는 서브에이전트 호출은 전과 같이 판정한다.
  - Monitor 도구와 앞 실행 명령 안의 셸 `&`·`nohup`은 다루지 않는다. 도구의 timeout을 넘긴 앞 실행 호출을 하네스가 백그라운드로 옮기는 경우도 이 거부가 막지 않는다.
- 서브에이전트를 가리는 표시는 `agent_id`뿐이다. 세션 id 환경 값은 부모 세션과 같다.
- 보호 훅이 판정하지 못하면(훅 코드의 결함) 명령이나 경로가 보호 대상(사용자의 `~/.claude`를 `~/.claude`·`$HOME/.claude`·절대 경로로 적은 것, 따옴표가 섞여도 같다, `review-exemptions`·`review-rounds.tsv`·`review-archive`·`devenv-baseline`)을 적었을 때만 「could not be judged」 사유로 거부한다. 판정은 무작위로 깨뜨린 명령 수천 개로 시험하므로, 이런 실패는 보고할 결함이다. 프로젝트의 `.claude/` 쓰기를 포함한 그 밖의 호출은 stderr 1줄을 남기고 진행한다. 결함이 상관없는 작업을 멈추지 않게 하기 위해서다. 이 동작은 메인 세션 호출에만 해당한다. 서브에이전트 호출은 판정하지 못하면 무엇을 적었든 거부한다.

### 훅이 막지 못하는 것
- **출력 형식이 문서에 없는 도구의 큰 출력**은 막지 못한다. 에이전트 목록이 한 예다.
- lean 상태 파일 `~/.claude/state/lean-mode.json`은 훅 자신의 상태처럼 지킨다. lean 모드가 켜졌든 꺼졌든, 서브에이전트에서도 Write·Edit와 그 파일로 가는 Bash 리다이렉션·`rm`·`mv`·`cp`·`tee`·`truncate`·`chmod`를 거부한다. 상태 폴더 자체를 대상으로 한 복사·옮기기·설치·동기화·풀기(`cp`·`mv`·`install`·`rsync`·`ditto`·`tar -x -C`·`unzip -d`·`7z -o`)도 원본이 무엇이든 거부한다(`~/.claude/state/.`도 그 폴더로 본다). 대상 파일의 이름까지 적으면 그 이름으로 판정한다. `~/.claude/state/<다른 이름>`은 통과하고, `~/.claude/state/lean-mode.json`은 거부한다. 상태 폴더를 읽어 묶음을 만드는 만들기 모드의 tar(`tar -cf <파일> -C ~/.claude/state .`)는 통과한다. 상태 도구의 `lean on`은 그 경로를 적지 않으므로 통과한다. 거부하지 않는 것은 다른 보호 자리의 한계와 같다(「증거 보호」의 「거부하지 않는 것」 줄). 확실하지 않은 방법으로 그 폴더로 옮겨 간 뒤 상대 이름으로 쓰기, glob이 든 경로, 거기 적은 형식 밖에서 링크를 거친 경로, `~`나 `$HOME` 위로 올라가는 `..`, 쓰는 프로그램 목록에 없는 프로그램(`ex`), 코드를 그대로 적은 인터프리터 호출(`python -c`, python heredoc), 셸을 한 번 더 거쳐 실행 중에 만든 명령이다. 그렇게 읽을 수 없게 된 상태 파일은 `unknown`이고, 훅은 켜짐처럼 판정한다.
- 셸이나 다른 인터프리터를 한 번 더 거쳐 실행 중에 끄기 명령이나 파일 변경을 만드는 것은 거부하지 않는다.
- 증거 보호는 Write·Edit·Bash만 보고, Bash는 명령에 적힌 경로로 판정한다. 실행 중에 만든 경로, 확실히 읽히지 않는 `cd` 뒤 상대 이름으로 쓰기, 셸을 한 번 더 거치거나 스크립트 파일로 쓰기는 거부하지 않는다(「증거 보호」 참고).
- 증거 보호가 놓친 변경은 사후에 찾는다. 메인 세션이 멈추면 Stop 훅이 증거 파일을 기준과 대조한다. 기준은 세션 시작이나 직전 대조 때 쓴 지문이다(`scripts/evidence_seal.py`). 바뀐 것이 있으면 그 정지를 한 번 막고 변경을 하나씩 적는다.
  - 이 세션 프로젝트 폴더의 전사(서브에이전트 전사 포함)·레인 장부 파일·`review-rounds.tsv`·`review-exemptions.tsv`: 지움·갈아끼움·자름·읽을 수 없게 함, 처음이나 끝 4 KiB 다시 씀
  - 서브에이전트 `.meta.json`: 지움
  - 발주 봉인 `<improve_root>/state/dispatch-seal/<name>.json`: 지움, 머리나 항목을 바꾸거나 뺌, 쓴 재봉인 항목을 안 쓴 것으로 되돌림. 같은 폴더의 종결 표지: 지움. 같은 폴더의 close 실패 기록 `<name>.close-fail`과 실물 결과 `live.jsonl`: 지움·바꿔치기·잘라 냄, 처음이나 끝 4 KiB 고쳐 씀
  - 기본 묶음 상태 파일(`devenv-baseline.json`)·기본 묶음이 놓은 에이전트 정의·플러그인 설치 기록·진입 스크립트·판정문 사본(`review-archive/`)·설치된 devenv 플러그인 파일: 바꿈·지움·읽을 수 없게 함. 기본 묶음이 놓거나 싣는 파일과 ~/.claude/CLAUDE.md의 devenv 블록은 설치 기록에 없는 내용일 때만 세므로 /devenv:setup이 쓴 것은 알리지 않는다 (묶음 에이전트 정의와 엔진 진입 스크립트는 setup이 쓴 것도 지금처럼 바뀌면 한 번 알린다). 설치 기록에 있고 `## baseline-skip`에 적은 파일은 세션 중에 바뀔 때만 센다
  - `~/.claude/devenv.local.md`의 보호 절: 바꿈
  - 이 세션의 프로젝트 폴더: 옮김·링크로 바꿈·지움
  - 기준 자신(`~/.claude/state/evidence-seal/`): 지움·깨짐(빈 기준, 다른 세션이나 버전의 기준 포함)
- 사용량이 차단 수준 이상인 정지·사용자 중단·컨텍스트 한계 종료는 대조를 건너뛴다. 세션이 그렇게 끝나면 마지막 대조 뒤의 변경은 대조되지 않는다.
- 세션이 떠난 저장소의 장부도 계속 대조한다.
- 대조는 변경을 되돌리지 못한다. `/devenv:setup`·`claude plugin update`·사용자가 직접 고친 보호 절도 변경으로 알린다. 알림 문구에 이 원인들을 적는다.
- mtime이 `cleanupPeriodDays`(기본 30일) 가까이 오래된 전사·`.meta.json`의 삭제는 알림만 낸다. Claude Code의 정리로 보기 때문이다.
  - 기준에 적힌 뒤 되돌린 mtime은 세지 않는다.
  - 세션의 첫 기준 뒤에 줄인 정리 기간도 쓰지 않는다.
- 대조는 한 턴에 한 번만 막는다. 같은 턴에 이미 막은 뒤 찾은 변경은 알림만 내고, 다음 턴의 첫 정지가 막는다. 기준 자신을 잃은 것은 이 상한에 들지 않는다.
- `~/.claude/devenv.local.md`를 읽지 못하거나 그 파일이 UTF-8이 아닌 정지는 보호 절도 `## baseline-skip` 목록도 모른다.
  - 그런 정지마다 그렇다고 알리고, 그것만으로는 막지 않는다. 읽지 못하는 동안 이 알림은 턴마다 나온다.
  - 설치 기록에 있는 놓인 파일은 지난 대조와도, 설치 기록과도 견주고, 어느 쪽과든 다르면 막는다.
  - 다음에 읽힌 정지가 보호 절을 마지막으로 읽었던 내용과 견준다.
  - 세션 시작 때 읽지 못했으면, 처음 읽힌 정지는 막지 않고 알린다. 그 사이에 보호 절에 들어온 것은 `## baseline-skip` 목록이어도 그 알림뿐이고, 그때 읽은 내용이 그 뒤의 기준이 된다.
  - 옛 판이 이 파일을 읽지 못한 채 기준을 쓴 세션이 업데이트 때 열려 있었으면 한 번 막힌다.
- 대조가 보지 못하는 것은 다음과 같다.
  - 덧붙이기로 만든 위조 줄·새 이름으로 심은 파일·덧붙이기 파일 가운데의 같은 길이 변경
  - 다른 프로젝트 폴더의 전사·devenv 밖 플러그인 코드·`review-running.tsv`·훅 자신의 상태
  - 세션 밖이나 이 훅이 없는 세션에서 한 변경·서브에이전트 자신의 정지·전사가 `~/.claude/projects` 아래에 없는 세션
  - 바뀐 파일에 맞춰 다시 쓴 기준(증거 보호가 통과시키는 경로로 쓴 것)
  - 지난 대조 뒤 생긴 파일을 다음 대조 전에 지우거나 고친 것·지난 대조 뒤 덧붙은 줄을 다시 잘라 낸 것
  - `.meta.json` 내용 바꿈
  - 기준 폴더에 표지(`.sealed`·`.unsealed`·`.pruned`)를 쓰거나 지운 것
  - 세션의 첫 기준 전에 바꾼 정리 기간 설정(`cleanupPeriodDays`)
- 다음 호출이 실행하는 파일·이전 호출이 깔아 둔 git 훅·`~/.zshenv` 같은 셸 시작 파일도 감지하지 않는다.
- `## context-guard`·`## lane-ledger`·`## project-off`·`## dispatch-check`·`## review-rounds`·`## cross-verify`·`## baseline-skip`·`## live-install` 절은 Write·Edit·Bash로부터만 지킨다(`## review-rounds`의 Bash 낱말은 `review-rounds`·`rounds`·`judge-triage`이고, `## cross-verify`의 Bash 낱말은 `cross-verify`·`codex-reads`이고, `## baseline-skip`의 Bash 낱말은 그 이름과, 줄·인용 글·sed 무늬의 머리에 온 `- file:`이고, `## live-install`의 Bash 낱말은 그 이름이다). 그 절의 낱말 없이 `devenv.local.md`를 바꿔치는 셸 명령(`cp`·`mv`), 실행 중에 만든 파일 이름, 다른 도구는 거부하지 않는다. 사용자 층 파일의 이름과 그 낱말이 함께 든 Bash 명령은 읽기만 해도, 다른 파일에 적는 글이어도, 커밋 메시지여도 거부한다(여덟 절에 공통인 알려진 거짓 거부). 따옴표가 든 변수 기본값(`${X:-"y"}`)처럼 가드가 부분으로 나누지 못하는 명령은 통째로 판정한다. 그래서 그 명령의 다른 곳에 `sed`가 있으면 `/`·`|`·`^`·역따옴표 뒤의 `- file:`도 센다.
- 사용자 층 파일은 어떤 철자로 적어도 같다. `~/.claude/devenv.local.md`, `$HOME/.claude/…`, `..`·`.`·`//`가 든 경로, `~<user>/…`, 그 파일로 가는 링크, 같은 명령 앞쪽 `cd` 뒤의 상대 이름을 모두 사용자 층으로 본다. 옛 이름 `~/.claude/handoff-rules.local.md`는 Write·Edit에서만 사용자 층으로 본다. 그 파일에 Bash로 적은 것은 호출 때 통과하고, 그 파일이 읽히는 때라면(`devenv.local.md`가 없을 때) 보호 절이 바뀐 것을 그 턴 끝에서 한 번 막아 알린다.
- 프로젝트의 `.claude/devenv.local.md`는 보호 대상이 아니라 Bash로 어떤 낱말이든 쓸 수 있다. 한 호출 안에서 링크를 만들고 그 링크로 쓰는 것은 잡지 못한다.
- 메인 세션 자신의 보고 길이는 lean 스킬의 규약이고 훅이 아니다.
- 인터프리터가 없으면 모든 훅이 비차단 오류로 끝나고 도구 호출은 진행한다. doctor 재생이 이를 찾는다.

### 컨텍스트 정지 훅
`hook_context.py`는 lean 모드와 관계없이 Stop에서 실행한다. Claude Code가 세션을 압축하기 전에 핸드오프하게 한다.

| 컨텍스트 사용량 | 훅이 하는 일 |
|---|---|
| `warn`(70%) 미만 | 아무것도 하지 않는다 |
| `warn`부터 `block` 전까지 | 10% 단계마다 사용자에게 `context N%` 1줄을 보여 준다(70·80·90). 막지 않는다 |
| `block`(기본 94%. Claude Code가 더 일찍 자동 압축하면 더 낮아진다. 아래 참고) 이상 | 턴 종료를 막고 `/devenv:handoff`와 턴 종료를 요구한다. `/compact`는 사용자가 요청할 때만 쓴다. 채움 주기마다 `max-blocks`(2)번까지 막는다(아래 목록 참고) |

- 사용량은 전사의 마지막 메인 스레드 사용량 기록에서 읽는다. 입력·캐시 생성·캐시 읽기 토큰의 합을 컨텍스트 창 크기로 나눈다.
- Stop 입력에는 창 크기가 없다. 창 크기는 다음 순서로 정한다.
  1. 아래 절의 `window` 값
  2. 1,000,000토큰: `[1m]` 모델·200,000토큰을 넘은 사용량·5세대 이후 모델·4.6 이후 opus와 sonnet
  3. 그 밖에는 200,000토큰
- 모델 id의 공급자 접두와 꼬리(`us.anthropic.…-v1:0`·`@…`·날짜)는 먼저 뗀다.
- 차단은 Claude Code 자동 압축보다 앞선다. Claude Code는 창 크기에서 33,000토큰(`min(최대 출력, 20000) + 13000`)을 뺀 지점에서 압축한다. 훅은 설정한 `block`과 그 지점보다 2만큼 앞선 값 가운데 낮은 쪽에서 막는다. 1,000,000토큰 창은 94%, 200,000토큰 창은 81%다.
- `~/.claude/settings.json`의 `autoCompactWindow`(`modelSettings.<모델>.autoCompactWindow`, 없으면 최상위 값)가 압축 지점을 앞당긴다. 차단이 낮아지면 `warn`은 그보다 10 아래로 내린다. 차단 문구는 적용한 수준과 압축 지점을 적는다.
- 값은 `auto`, 정수, `500k`·`1m`·`200`(천 단위) 같은 단축 표기를 읽는다.
- `settings.json`을 읽을 수 없거나 값을 알아듣지 못하면 설정한 수준으로 돌아가지 않는다. 덮어쓰기 없는 창의 압축 지점을 쓴다(200,000토큰 창 81%, 1,000,000토큰 창 94%). stderr에 1줄을 내고 `/devenv:doctor`가 경고한다.
- 컨텍스트 검사는 다음 경우에 막지 않고 통과시킨다.
  - Stop 훅 때문에 턴이 이미 이어지는 중일 때(`stop_hook_active`). 레인 검사는 이때도 한다
  - 서브에이전트 안에서 멈출 때
  - 사용자 중단이나 컨텍스트 한계로 끝날 때
  - 이 세션의 핸드오프 파일을 첫 차단 전 최근 10분 안이나 마지막 차단 뒤에 썼을 때. 차단 뒤의 핸드오프는 사용량이 차단 때보다 5 이상 오르기 전까지만 인정한다. 차단 뒤에 그런 핸드오프로 통과하는 정지마다(차단으로 이어진 턴의 끝은 아니다) 다시 막는 사용량을 담은 1줄(`context N%: passed, a handoff was saved after the block; blocks again at M%`. 자동 압축이 먼저 올 수 있으면 그 말을, 더 막지 않으면 그 사실을 적는다)을 보여 주고, `max-blocks`에 닿아 통과할 때는 보여 주지 않는다
- 사용량을 읽을 수 없으면 종료를 막지 않는다. stderr에 `hook_context: context usage unknown` 1줄을 낸다. 예: 전사나 사용량 기록이 없을 때.
- `max-blocks`는 세션마다가 아니라 채움 주기마다 센다. 채움 주기는 사용량이 알림이 시작되는 수준(`warn`. 낮아진 `block`이 `warn` 이하이면 그 `block`보다 10 낮은 값) 미만으로 읽힌 정지에서 끝난다(`/compact`나 `/clear` 뒤). 훅은 그때 그 세션의 차단 횟수와 마지막 차단 기록을 지우므로, 긴 세션은 사용량이 다시 `block`에 닿으면 `max-blocks`번까지 다시 막힌다. 사용량이 그 수준 이상 `block` 미만일 때, 사용량을 읽을 수 없을 때, Stop 훅 때문에 턴이 이어질 때, 서브에이전트, 사용자 중단, 컨텍스트 한계 종료, `off: true`일 때는 횟수를 그대로 둔다.
- 기본 묶음의 `rules/context-stop-handoff.md`가 경고와 차단 때 할 일을 세션에 알린다.

기준값은 `~/.claude/devenv.local.md`의 `## context-guard` 절에 적는다.

```
## context-guard
warn: 70
block: 94
max-blocks: 2
window: 1000000
off: false
```

- `warn`과 `block`은 퍼센트다. `block`은 50~97이고, `warn`은 `block`보다 작아야 한다.
- `max-blocks`는 1~5이고, `window`는 100,000~2,000,000토큰이다.
- 잘못된 값은 경고와 함께 기본값을 쓴다. `/devenv:doctor`는 `context-guard` 줄에 WARN을 낸다.
- `warn`이 `block`보다 작지 않으면 둘 다 70과 94로 돌아간다.
- 이 절은 사용자 층에서만 읽는다. 프로젝트 파일은 모델이 매일 고치는 저장소 안에 있다. 거기 적은 값이 정지를 끌 수 있다.
- 프로젝트 파일의 `## context-guard` 절은 적용하지 않는다. doctor가 이를 경고한다.
- 이 절은 사용자만 고친다. 이 절을 만들거나 바꾸거나 지우는 Write·Edit와, 사용자 층 파일(`~/.claude/devenv.local.md`)과 그 낱말(`context-guard`·`block`·`warn`·`off`·`window`·`max-blocks`)을 함께 적은 Bash 명령은 거부한다. lean 모드가 켜져 있든 꺼져 있든, 서브에이전트에서도 같다. 이 절은 직접 편집하고, 파일의 다른 절은 그대로 고칠 수 있다.
- `off: true`는 훅을 끈다. doctor는 이를 WARN으로 보여 준다.
- 설계는 oh-my-claudecode의 Stop 훅(context-guard 스크립트)을 참고했다. 코드는 가져오지 않았다.

### 전체 응답 키워드
lean 모드가 켜져 있으면 `hook_prompt.py`가 사용자가 보낸 메시지를 읽는다. 다음 중 하나를 찾으면 그 턴에 안내를 넣는다.

| 찾은 것 | 그 턴의 안내 |
|---|---|
| 보고 구절 | 남은 작업 전체 표를 서브에이전트가 만들고, 메인은 받은 표를 그대로 출력한다. 그 턴은 보고 턴이 된다 |
| 전체 응답 키워드 | 남은 작업 전체 표를 서브에이전트가 만들고, 메인은 받은 표를 그대로 출력한다 |
| 질문 | 결론부터 짧고 완결되게 답한다. 전체 표가 필요하면 서브에이전트가 만든 표를 출력한다 |

- 기본 키워드는 영어 3개와 한국어 4개다.
  - 영어: `full report`·`full answer`·`status table`
  - 한국어: `전체 보고`·`전체 응답`·`자세히`·`진행 표`
- 대소문자는 가리지 않는다. 영어 키워드는 낱말 경계가 맞아야 한다. 한국어 키워드는 띄어쓰기가 달라도 맞는다.
- `in full`은 넣지 않았다. "paid in full" 같은 문장에도 걸리기 때문이다.
- 키워드를 더하려면 `~/.claude/devenv.local.md`의 `## lean-full-keywords` 절에 `- <키워드>` 줄을 적는다.
- 같은 절에 `defaults: off` 줄을 적으면 기본 키워드를 뺀다. 그러면 적은 목록이 기본 목록을 대신한다.
- 이 절은 사용자 층에서만 읽는다.
- 질문은 다음 중 하나에 해당하는 메시지다.
  - `?`로 끝난다.
  - 영어 낱말 `progress`·`status`·`remaining`·`what's left`·`what is left` 중 하나가 있다.
  - 한국어 낱말 `진행`·`상태`·`남은`·`어디까지`·`얼마나` 중 하나가 있다.
- 한국어 낱말 바로 뒤에 `해`·`하`·`시`·`합`이 오면 질문으로 치지 않는다. 예: `진행해`.
- 사용자가 붙여 넣은 글(`<pasted_content>` 줄 사이)은 읽지 않는다.
- 낱말 목록은 `scripts/hook_prompt.py` 한 곳에만 둔다.
- 보고 구절은 영어 `full table`·`full plan report`·`full plan table`·`full report`와 한국어 `전체 표`·`전체표`·`전체 계획 보고`·`전체 계획 표`·`전체 계획표`·`전체 보고`다.
  - 한국어 세 낱말 구절은 가운데 낱말 뒤에 `을`·`를`·`의` 한 글자가 붙어도 맞는다. 예: `전체 계획을 보고`.
  - 키워드와 별개라서 `## lean-full-keywords`로 바뀌지 않는다.
  - 영어 구절은 낱말 경계가 맞아야 한다.
  - 한국어 구절 바로 뒤에 한글이 오면 그 글자가 `를 은 는 이 가 도 만 로 좀 와 과 에 의 해 하 줘 주` 중 하나일 때만 맞는다. 그래서 `전체 표준`·`전체 계획 보고서`는 걸리지 않는다.
- 보고 턴: 보고 구절이 있으면 그 세션의 표지 `~/.claude/state/report-turn/<세션>.json`을 쓴다.
  - 그 턴이 끝날 때까지, 길어야 60분 동안 `hook_read.py`는 메인 스레드의 Read를 거부한다.
  - 메인 스레드의 턴이 끝나면 Stop 훅이 표지를 지운다. 다만 보고 턴에 띄우거나 깨운 서브에이전트가 아직 돌아오지 않았으면 그 반환 알림을 받은 턴이 끝날 때까지 표지를 남긴다. 판정할 수 없는 정지도 표지를 남긴다.
  - 예외는 그 세션 읽기 계획의 범위와 규칙 파일이다. 계획은 `CLAUDE_CODE_SESSION_ID`가 UUID일 때 `handoff_state.py --resume`이 `~/.claude/state/read-plan/<세션>.json`에 쓴다.
  - 계획의 범위는 `~/.claude/handoffs/` 아래 파일과 저장소의 `.devenv-handoff/sessions/` 바로 안의 파일에만 통한다. 둘째 폴더의 범위가 보통 턴의 크기 한도를 넘으면 보통 턴처럼 거부되므로 나눠 읽는다.
  - 거부 문구는 표를 서브에이전트에 맡기라고 안내한다.
  - 쓸 수 있는 계획이 없으면 `~/.claude/handoffs/` 아래 파일의 Read는 평소대로 판정한다. `.devenv-handoff/sessions/`의 파일은 세션의 폴더가 그 폴더를 가진 프로젝트 안이고 그 프로젝트의 `.git`이 폴더일 때만 평소대로 판정한다(연결된 작업 트리, submodule, 다른 저장소에서는 거부한다).
  - 서브에이전트의 Read에는 걸지 않는다.

## 레인 장부
레인 장부는 메인 세션의 남은 작업 표를 사실에 맞게 지킨다. 대기 행마다 아직 띄우지 않는 이유와 엔진이 확인할 근거를 적는다. 근거가 맞지 않는 동안 Stop 훅이 턴 종료를 막는다.

### 명령
모든 명령은 고정 진입 스크립트로 부르고, `CLAUDE_CODE_SESSION_ID`의 세션 몫으로 동작한다.

```
<python> ~/.claude/scripts/devenv_engine.py lanes add <name> --blocker <kind> --evidence <text> [--needs <path>] [--blocker ...] [--files <path>...] [--eta-min N]
<python> ~/.claude/scripts/devenv_engine.py lanes defer <name> --blocker <kind> --evidence <text> [...]
<python> ~/.claude/scripts/devenv_engine.py lanes done <lane> [--stopped --note <why>]
<python> ~/.claude/scripts/devenv_engine.py lanes settle <lane> [--verdict <path> [--from-file <saved return> --line2 '<second line>']]
<python> ~/.claude/scripts/devenv_engine.py lanes drop <name> --note <why>
<python> ~/.claude/scripts/devenv_engine.py lanes baseline
<python> ~/.claude/scripts/devenv_engine.py lanes table
<python> ~/.claude/scripts/devenv_engine.py lanes table --if-changed
<python> ~/.claude/scripts/devenv_engine.py lanes check
<python> ~/.claude/scripts/devenv_engine.py lanes watch [--timeout-min N]
<python> ~/.claude/scripts/devenv_engine.py lanes return <agent id or row name> [--lines A-B] [--page N]
```

| 명령 | 하는 일 |
|---|---|
| `add` | 대기 행을 더한다. 차단 사유 가운데 하나가 맞을 때만 기록한다. 이름에 `→`·`->`·`=>`가 있으면 거부한다. 행 하나는 발주 하나다 |
| `defer` | 대기 행의 차단 사유를 새로 적는다. 판정은 `add`와 같다 |
| `done` | 반환한 레인의 결과를 처리했다고 적는다. pending 레인과 반환 없이 stale이 된 레인도 닫는다. `--stopped --note <why>`를 붙이면, 이 세션의 메인 기록에 그 레인의 마지막 프롬프트 뒤 TaskStop이 있으면 반환하지 않은 실행 중 레인도 닫는다(호출은 에이전트 id나, 이 세션에서 그 레인만 가진 이름으로 겨눈다. 이름으로 겨눈 성공은 결과의 command가 레인 설명과 같을 때만 세고, No task found 답은 팀원의 이름일 때만 센다). 다른 세션 폴더의 레인, 반환한 레인, pending 레인은 거부하고, 이 세션의 메인 기록 파일이 둘 이상이면 --stopped는 모두 거부한다. 그 TaskStop 뒤에 레인에 프롬프트가 오면 다시 열리고, 그 뒤의 반환은 처리할 반환이며, 다음 Stop이 메모를 보인다 |
| `settle` | 돌아온 레인 하나를 한 명령으로 처리한다. `--verdict`가 있으면 `review record <판정문 파일의 폴더> <판정문 파일>`과 같이 판정을 기록하고(그 파일이 있는 저장소의 회차 장부에 적는다. 상대 경로는 명령을 친 폴더 기준), 그 레인의 `done` 표시를 쓰고, `lane`·`files` 차단 사유가 그 레인을 가리키는 대기 행의 이름을 낸다. 행은 바꾸지 않는다. `--verdict`가 없으면 판정문을 스스로 찾는다. 고리의 레인이면 고리 전체를 접수한다(「두 레인의 고리」 참고). 그 밖의 반환된 레인이면 프롬프트에 하나뿐인 `Verdict file:` 줄이 댄 파일을, 그것이 회차 장부에 있으면 같은 열쇠의 다음 파일을 기록한다. 그런 파일이 없거나, 열쇠가 `-structure`로 끝나거나, 고리의 짝 없는 레인이거나(다시 시작한 고리의 앞 레인도 그렇다), `stale` 레인이거나, 장부를 읽을 수 없거나, 그 열쇠를 댄 다른 레인이 아직 반환하지 않았거나, 다음 파일이 반환한 다른 레인의 것이면 레인만 표시한다(뒤의 셋은 한 줄로 까닭을 댄다). 앞 회차의 파일이 회차 장부에 없으면 아무것도 쓰지 않고 그 파일을 댄다(종료 2). 출력은 많아야 6줄이다: `settled: <lane>`, `<key> r<round>: H n · M n · L n`, `next:` 줄, `waiting on it: <rows>`, 까닭 한 줄, 층 설정 경고 한 줄. `next: structure review` 줄은 `review record`가 붙이는 반환 규칙 자리에 `dispatch plan <area> <unit> --role structure`를 적는다. `done`이나 `review record`가 거부하는 입력은 같은 까닭으로 거부한다. `done`을 먼저 판정하므로 도는 레인은 회차를 남기지 않는다. 쓰기가 실패하면 적은 것과 적지 못한 것을 한 줄씩 말한다. 같은 명령을 다시 돌려도 회차와 표시가 늘지 않는다. `--from-file`이 있어도 판정문 파일, 그 장부 행, 저장된 반환의 바이트가 같으면 그렇다. 바이트가 바뀐 판정문은 `review record`에서처럼 다음 회차이고, `--from-file`을 주었으면 거부된다 |
| `drop` | 행을 뺀다. 다음 Stop이 메모를 보여 준다 |
| `baseline` | 지금까지의 반환을 모두 처리한 것으로 적는다. 장부 없이 레인을 돌린 세션에 쓴다. 처리로 친 레인 이름을 출력하고, 다음 Stop이 사용자에게도 보인다 |
| `table` | 남은 작업 표와 끝 줄을 출력한다. Stop이 아직 보여 주지 않은 반환 기록이 있는 반환 레인은 `returned (N not shown)`으로 적는다 |
| `table --if-changed` | 표를 출력한다. 행이 이 세션의 앞 보고에 붙인 표(메인 전사 끝 4 MiB 안의 가장 최근 것)와 같으면 알림 줄과 끝 줄 한 줄 `<footer> · unchanged since HH:MM · rows R · ledger <hash>`만 출력한다. 앞 표가 없으면 전체 표를 출력한다. Stop은 그 줄을 장부와 앞 표에 맞대어 본다 |
| `check` | Stop의 행·반환 판정을 지금 돌린다. 반환 레인마다 Stop이 아직 보여 주지 않은 반환 수를 적고, Stop이 반환을 보여 준 레인은 `shown`으로 적는다. 여기 적힌 반환 레인만으로는 Stop이 막지 않는다 |
| `pending` | 끝이 아닌 반환을 적는다. 레인이 자기 백그라운드 작업을 기다리며 다시 깨워질 때다. 메모가 필요하다. 다시 반환할 때까지 근거로는 실행 중이고, 처리할 반환이 아니다. 도는 고리에서 쉬는 레인은 표시가 필요 없다. 명령은 그렇게 말하고 아무것도 쓰지 않으며 종료 0이다 |
| `watch` | 이 세션의 백그라운드 레인이 반환할 때까지 기다리고(기본 40분) `<label> (<agent id>)`로 출력한다. 백그라운드로 돌린다. 고리의 레인이면 고리가 끝나거나 멈출 때까지 기다린다 |
| `return` | 레인의 마지막 회차 글을 가리킴 포함 그대로 한 쪽에 30줄과 2,500자까지 출력한다. `--lines A-B`는 줄을, `--page N`은 쪽을 고른다. 잘린 쪽은 다음 쪽을 부르는 명령으로 끝난다. 레인이 돌아오지 않았거나 다시 깨워졌으면 종료 코드 5, 돌아온 레인의 글을 온전히 읽을 수 없으면 8이다 |

- 모든 명령은 어디서 부르든 세션의 작업 폴더(세션 전사의 마지막 `cwd`, Stop 훅이 판정하는 폴더)를 기준으로 동작한다. 그래서 `(cd <other> && …)`로 불러도 Stop이 읽는 장부에 쓴다.
- 실행 중인 레인과 반환한 레인은 손으로 더하지 않는다. 표는 세션 폴더의 `subagents/agent-<id>.meta.json`에서 읽고, agent id 하나에 행 하나를 낸다.
- 대기 행 이름과 같은 레인이 그 행을 더한 뒤에 발주되면, 그 행은 그 레인의 행이 된다. 이름 없는 레인은 description으로 맞춘다. 행을 더한 뒤 발주된 레인 가운데 description으로만 맞는 레인이 둘 이상이면 상태와 관계없이 모호함이다. 그 행은 대기로 남고, 그 행 때문에 막을 때 `ambiguous`와 레인들, 고치는 길을 말한다(도는 레인이면 그 agent id를 `lane` 근거로 `defer`. 이것은 그 레인이 도는 동안만 행을 잡는다. 돌아온 레인이면 레인은 `done <agent id>`, 행은 `drop`). 고치는 길은 행 이름을 셸 인용한, 바로 실행할 수 있는 명령으로 적는다. 여러 레인이 함께 쓰는 description을 가리키는 `lane`·`files` 차단 사유는 맞지 않고(대기 행 이름을 가리키는 `lane` 차단 사유는 그 행을 먼저 따르고, 그 행이 잡지 못하거나 따를 수 없으면(`--needs`, 순환, 너무 깊은 사슬) 거부 문구에 그 description을 쓰는 레인들의 agent id를 붙인다), 그 description으로 부른 `done`·`pending`은 한 줄을 내고 종료 코드 2로 끝난다. agent id를 쓴다. 정확한 agent id는 그와 같은 name, agent id 접두, description보다 먼저 자기 레인을 가리킨다. `return`처럼 모든 명령에서 그렇다. 대기 행을 레인에 묶을 때는 여전히 행 이름과 같은 name을 먼저 본다. `check`는 돌아온 레인마다 `done`·`pending`을 그 agent id로 권하고, 모호한 행의 `return <행>`은 모호함을 말하고 종료 코드 2로 끝난다.
- 명령은 세션 폴더를 `CLAUDE_CONFIG_DIR`이 폴더를 가리키면 그 `projects/`에서 찾고, 거기에 그 세션이 없을 때만 `~/.claude/projects/`에서 찾는다. 두 곳을 합치지 않는다. 주 전사는 파일만, subagents는 폴더만 센다. Stop 훅은 받은 전사 옆의 폴더를 읽는다. `done --stopped`는 읽은 주 전사(Stop 훅이 받은 것, 또는 명령이 찾은 것)가 그 `projects` 폴더에서 그 세션의 유일한 주 전사일 때만 믿는다.
- 레인은 meta에 `finished: true`가 있으면 반환이다. 그 키가 없으면 전사로 판정한다. 마지막 프롬프트 뒤에 `end_turn` 기록이 있으면 반환이고, 다시 깨우면 다시 실행 중이 된다. 예: 팀원, 그 키를 쓰지 않는 버전. `requestShape`가 없는 meta는 백그라운드 레인으로 센다.
- 이 세션 장부가 agent id로 적은 레인(`done`·`baseline`, 근거로 적은 agent id)은 같은 프로젝트의 다른 세션 폴더에서도 찾는다. 그래서 세션이 바뀐 뒤에도 도는 레인을 판정한다.
- 장부는 `~/.claude/state/lanes/<프로젝트 폴더>-<해시>.jsonl`이다. 한 저장소의 작업 트리는 모두 이 파일 하나를 쓴다.
- 줄마다 세션이 적혀 있고, 세션은 자기 행만 판정한다. 장부 위치를 바꾸는 설정은 없다.
- 종료 코드는 다음과 같다.
  - 0: 완료
  - 1: 장부를 쓰지 못함
  - 2: 사용법 오류. 여러 레인이 함께 쓰는 description으로 부른 `done`·`pending`과, 그 레인들 때문에 모호한 행의 `return`도 포함
  - 3: 세션 id 없음
  - 5: 그런 행이나 레인이 없음. 반환하지 않은 레인에 `done`을 부른 경우와 거부된 `done --stopped`도 포함
  - 6: 맞는 차단 사유가 없음. `check`가 문제를 찾은 경우와, 대기 행의 근거가 여러 레인이 함께 쓰는 description이라 `settle`이 그 행이 이 레인을 기다렸는지 판단하지 못한 경우(회차와 표시는 적혀 있다)도 포함
  - 7: `watch`가 시간 안에 반환을 보지 못함
  - 8: `return`이 돌아온 레인을 찾았으나 글을 온전히 출력하지 못함
  - `review record`가 판정문을 거부하면 `settle`은 그 명령의 코드(2, 3, 5)로 끝나고 레인을 표시하지 않는다.

### 차단 사유
| 종류 | 근거 | 유효한 동안 |
|---|---|---|
| `lane` | 레인이나 대기 행, 선택으로 `--needs <경로>` | 레인이 실행 중이고 stale이 아니다. 또는 대기 행의 차단 사유가 맞다(10단계까지, 순환과 자기 자신 제외). `--needs`를 주면 그 경로 자체(또는 그것을 담은 폴더)가 레인의 첫 프롬프트에 있어야 한다. `a.py.bak`처럼 더 긴 이름은 치지 않는다 |
| `files` | 레인과 행의 `--files` | 레인이 실행 중이고, 행의 파일이 레인의 파일과 겹친다. 레인의 파일은 첫 프롬프트의 경로와 Write·Edit 호출의 경로다. 폴더는 그 아래를 덮고, `shared-files`는 뺀다 |
| `user` | 질문 문장 | 질문(15자 이상)이 이번 턴 보고의 표 밖이나 AskUserQuestion 입력에 있다. 행을 더하거나 미룬 뒤 사용자가 답하지 않았다. 입력한 메시지, 대기열로 전달된 메시지, 질문 창의 답이 모두 답이다 |
| `busy` | `~/.claude` 밖이고 `CLAUDE_CONFIG_DIR`의 `projects/` 밖인 로그 파일. 그 안의 세션 전사는 늘 바뀌기 때문이다. 경로는 링크를 풀고, 대소문자를 구분하지 않는 시스템에서는 대소문자를 맞춰 비교한다 | 그 파일이 `busy-minutes`(10) 안에 바뀌었다 |
| `declared` | 15자 이상의 문장 | 마지막 `add`·`defer`부터 `declared-minutes`(60) 동안이다. 한 이름은 세션당 1 + `declared-renewals`(2)회까지 받는다. `drop`해도 횟수는 이어지고, 그 뒤에는 `user`만 행을 지킨다 |
| `capacity` | 필요 없음 | 실행 중인 백그라운드 레인 수가 `max-running`(10)에 닿았다. Stop 때는 입력 `background_tasks`에서 종류가 `subagent`이고 상태가 running인 항목을 센다. 백그라운드 셸은 레인이 아니다. `add`·`table`·`check`는 Stop 입력이 없어서 세션 폴더의 실행 중 레인을 센다 |
| `run` | 백그라운드 실행의 id(`background_tasks` 항목의 `id`). 비었거나 공백이 들면 무효다 | Stop에서만 판정한다. `background_tasks` 목록이 있으면 그 목록에 type이 `shell`이고 그 id이며 status가 `running`인 항목이 있는 동안 맞다. 만료도 횟수 상한도 없다. 같은 id라도 `subagent`·`teammate` 항목은 치지 않는다. 실행이 끝나면 그 행이 막으므로, 결과를 처리한 뒤 행을 띄우거나 `drop`한다. 목록이 없는 Stop 입력은 판정하지 않고 알림을 보인다. 그런 행을 `lane` 사유로 따르는 행도 알림을 받는다. 이것은 그 이름이 이 세션에서 처음 `run`으로 `add`된 때부터 `declared-minutes`(60) 동안이다. `defer`도, `drop` 뒤의 `add`도 그 시각을 다시 시작하지 않고, 그 뒤에는 무효다. `add`·`defer`·`table`·`check`는 Stop 입력이 없어서 판정하지 않는다. 표에서는 그 행이 unjudged로 보인다. `check`는 그 행(그 행을 `lane` 사유로 따르는 행도)을 `waiting row <name>: unjudged: …`로 적고, 맞는 행 수에서 빼 unjudged 수로 따로 세며, exit 0은 그대로다 |
| `none` | | 언제나 무효다 |

- 메인 세션이 바쁜 것은 차단 사유가 아니다. 사유가 맞지 않는 행은 띄우거나, 맞는 근거로 `defer`하거나, `drop`한다.
- 전사가 `stale-minutes`(30) 동안 바뀌지 않은 레인은 stale이다. Stop 때는 입력의 `background_tasks`에 없는 실행 중 백그라운드 레인도 stale이다.
- `add`와 `check`는 쓰는 중인 보고를 보지 못한다. 그래서 `user`는 길이와 그 뒤 답만 보고, 보고 안의 질문은 Stop이 본다.

### 턴 종료 레인 검사
`hook_context.py`는 메인 세션의 Stop마다 컨텍스트 검사 다음에 레인 검사를 한다.

- 다음 가운데 하나가 참일 때만 켜진다. 모두 거짓이면 더 읽지 않고 아무것도 쓰지 않는다.
  - 세션이 서브에이전트를 띄웠다.
  - 레인 meta 파일이나 이 세션의 장부 줄이 있다.
  - 마지막 메시지에 표 끝 줄이나 남은 작업 표가 있다.
- 남은 작업 표는 머리줄에 상태 열과 차단 사유 열이 서로 다른 칸으로 있는 표다. 머리줄은 표의 첫 줄이나 바로 아래가 구분 행인 줄이다. 바깥 파이프를 생략한 파이프 표와 `> `로 인용한 표도 표로 본다.
- 칸 이름은 공백·`*`·`_`·백틱·끝의 `:`를 지우고 대소문자를 무시해 비교한다. 칸 전체나 `()`·`（）`·`[]`·`/`로 나눈 조각 하나가 아래 이름과 같아야 한다.
  - 상태 열: `state`·`status`·`상태`, `label-state`로 바꾼 이름
  - 차단 사유 열: `blocker`·`blockers`·`blocked`·`blocked by`·`blocked on`·`blocking`·`waiting on`·`waiting for`·`대기 근거`·`대기 사유`·`대기 이유`·`차단 사유`·`막는 것`·`막힌 이유`·`블로커`, `label-blocker`로 바꾼 이름
- 그래서 `대기 근거 (blocker)`와 `**상태:**`는 열 이름이다. `exit status`처럼 낱말을 품은 칸과 데이터 행은 아무 열도 아니다.
- 그런 표 바로 아래에 장부 끝 줄이 없으면, 서브에이전트를 띄운 적 없는 세션에서도 막는다. 다른 표는 판정하지 않는다.
- 이때 사유는 나가는 길도 적는다. 남은 작업 표가 아니면 상태 열이나 차단 사유 열의 이름을 바꾸거나 표를 코드 블록에 넣는다.
- 레인 차단 뒤에는 그 차단 뒤에 쓴 표와 끝 줄만 판정한다. 차단의 피드백은 같은 턴을 잇기 때문이다.
  - 그래서 열 이름 바꾸기·코드 블록·표를 뺀 보고·`lanes table` 출력 붙이기가 모두 다음 Stop에서 풀린다.
  - 아직 레인 차단이 없는 턴은 그 턴의 모든 메시지를 판정한다.
- 보고의 표 밖에 없는 `user` 근거로 막을 때는 질문 원문을 인용한다. 기록한 언어 그대로 다시 물어야 풀린다.
- 표 줄은 코드 블록 안이어도 보고로 치지 않는다. 그래서 붙인 `lanes table` 출력의 근거 칸에 든 질문은 물은 질문이 아니다.
- 다음 가운데 하나면 턴 종료를 막는다. 사유는 문제마다 이름과 나가는 길을 적는다.
  - 이 세션의 대기 행에 맞는 차단 사유가 없다.
  - 마지막 표 끝 줄에 장부의 현재 확인값이 없다. 마지막 줄은 이번 턴에서, 레인 차단이 있었으면 그 차단 뒤에 쓴 본문에서 찾는다.
- 끝 줄 문제와 손으로 쓴 남은 작업 표 문제가 함께 있으면 한 Stop이 둘 다 적는다.
- 반환한 레인은 agent id로 적는다(`done <agent id>`). 끝이 아닌 반환은 `pending <agent id> --note "<why>"`로 적는다. pending 레인이 `stale-minutes` 안에 다시 깨어나지 않으면 막지 않고 알림을 보인다. 그 레인은 `done <agent id>`로 닫는다. 아직 다시 깨울 레인이면 `pending <agent id> --note "<why>"`를 한 번 더 실행해 갱신한다. 지금까지의 반환을 한 번에 처리하려면 `baseline`을 쓴다.
- 끝난 레인의 반환만으로는 막지 않는다. 문제가 백그라운드 레인이 마지막 `lanes done` 뒤에 반환했고 그 반환을 보여 준 Stop이 없다는 것뿐이고 증거 검사에도 막을 까닭이 없으면, Stop은 화면(`systemMessage`)에 한 줄을 내고 통과한다: ``[devenv] lane check: N finished lane(s) whose return was neither shown nor marked handled (no block): <name> (`lanes settle <agent id>`), …; `lanes` is `<python> <engine>/scripts/lane_ledger.py` ``. `settle`이 스스로 찾을 판정문이 있으면 명령 끝에 `--verdict <file>`이 붙는다. 레인은 열까지 적고 나머지는 ``and N more (`lanes check`)``로 센다. `check`는 레인마다 그 명령을 낸다. 이 줄은 사용자가 보는 줄이고 메인 세션은 받지 않는다. 이 줄에는 반환의 글이 없다. 그 Stop은 보임 기록을 쓰지 않고, 그 턴의 차단 횟수를 그대로 두며, 횟수를 읽거나 쓰지 못해도 말하지 않는다. 다른 문제나 증거 검사의 막음이 함께 있으면 그런 반환은 다음 항목대로 막는 글에 든다.
- 반환 길이 훅이 기록한 반환은 `lanes done`이 필요 없다. 그 훅은 받아들인 응답마다, 줄이기 모드가 켜졌든 꺼졌든 장부에 반환 기록을 쓴다: 엔진이 만든 id, 레인, 응답의 앞부분(처음 10줄 · 800자, 제어 · 형식 문자를 지우고 줄마다 `| `를 붙인 것), 저장한 응답의 경로. 훅은 모든 프로젝트에서 줄이기 모드가 켜졌든 꺼졌든 응답을 저장하므로, 경로가 빠지는 것은 응답을 저장하지 못했을 때뿐이다: 세션 id나 에이전트 id가 글자 · 숫자 · `_` · `-` 1~128자가 아닐 때, 응답이 1 MiB(UTF-8로 1,048,576바이트)를 넘을 때, 저장에 실패했을 때(`returns`나 세션 자리가 진짜 폴더가 아니거나 쓰기에 실패함). 다른 까닭으로 막는 Stop은 그런 반환이 있으면 그 레인 줄(`returned lane <name> (<agent id>): N return(s) not shown yet; a return shown here does not block the next stop`) 아래에 `return <id> · full text: <path>`와 앞부분을 싣는다. 한 번의 막음에 오래된 것부터(멈춘 고리의 것이 그보다 먼저다) 반환 셋까지 싣고, 남은 수는 다음 막음에서 보인다는 한 줄로 적는다. 고리의 레인이거나 판정문 파일을 알면 `handle it:` 줄이 접수 명령을 댄다. 고리의 레인은 마지막 프롬프트 뒤의 반환만 센다. Stop은 그 막는 글을 내보내기 직전에 실은 반환마다 보임 기록을 쓰고, 다음 Stop부터 그 반환은 처리된 것으로 본다. 턴당 세 번 상한이나 쓰지 못한 차단 횟수 때문에 통과하는 Stop은 보임 기록을 쓰지 않으므로, 뒤의 막음이 그 반환을 다시 보인다. 앞부분을 읽을 수 없는 기록은 막지 않고 `lane check: lane <name>: return <id> has no readable text, so it was not shown`을 한 번 보인다. 레인의 마지막 프롬프트 뒤에 쓴 기록이 없는 반환은 막는 글에 이름이 실려도 처리되지 않으므로 `lanes done`이 필요하다. `done`·`pending`·`baseline`은 어느 반환이든 그대로 처리한다. 앞부분이 글이면 내용과 상관없이 한 번 보인다. 읽을 수 있는 글이 없다는 알림을 내는 것은 앞부분이 없거나 글이 아닌 기록뿐이고, `check`와 표도 이 반환을 Stop과 같이 가른다(그런 기록만 남은 레인은 표에서 빠진다). 기록된 반환을 보여 주는 막는 글은 나가는 길 끝에 `A return with a record needs no mark: a return a block has shown does not block the next stop.`를 붙인다. 이 기록들은 장부 확인값을 바꾸지 않는다. 표의 상태 칸에는 레인마다 아직 보여 주지 않은 반환 수가 적히고(`returned (N not shown)`), 반환을 보여 준 레인은 표에서 빠진다. 기록만 있는 장부는 레인 검사를 켜지 않는다. 레인 검사를 끈 곳에서는 명령이 손 표시만 본다.
- 나가는 길은 그대로 실행되는 명령으로 적는다. 그 Stop을 판정한 엔진의 `<python> <engine>/scripts/lane_ledger.py …`를 훅이 쓰는 인터프리터로 적는다. 진입 스크립트는 적지 않는다. 설치 기록이 가리키는 엔진을 부르므로, 그 엔진이 없거나 버전이 다를 수 있기 때문이다.
- 그래서 `/devenv:setup`이 진입 스크립트를 놓지 않은 설치에서도 같은 규칙으로 막고, 실행되는 명령을 보인다. 그런 설치에서 끄려면 사용자 층의 `## lane-ledger` `off: true`나 `## project-off`를 쓴다.
- 장부 명령을 못 돌리는 프로젝트(Bash를 허용 목록으로 묶음)에서는 보고에 `lane-close: ` 머리와 명령 인자(`done <agent id>`·`pending <agent id> --note "<why>"`·`add <name> --blocker <kind> --evidence <text>`·`defer <name> ...`·`drop <name> --note "<why>"`)를 홀로 선 줄로 쓴다. 그러면 Stop이 이번 턴 메인 글에서 그 줄을 읽어 명령과 같은 검사를 거쳐 같은 사건(`via` `stop-text`)으로 장부에 쓴다. 에이전트 id는 전체여야 하고 이름이나 그 일부는 받지 않는다. `done`·`pending` 줄은 이번 턴 시작 뒤에 다시 깨워진 레인에는 적용하지 않는다(그 깨움 뒤에 반환했으면 사유와 함께 막고, 도는 중이면 알림만 보인다). `done <agent id> --stopped --note "<why>"` 줄은 그 깨움 뒤에 TaskStop이 있고 그 뒤로 반환하지 않았으면 적용한다. 깨움 뒤에 다른 종류의 턴 시작 기록(예: 다른 레인의 끝 알림)이 도착하면 이 검사가 견주는 턴 시작이 그 뒤로 옮겨 가므로 그 레인은 다른 레인처럼 상태로 판정한다. 깨움 직후에 쓴 `pending` 줄도 같다. 코드 블록·인용·백틱 안의 줄은 읽지 않고, 한 Stop에서 20줄까지 읽는다. 닫음 줄은 턴의 마지막 보고에 쓴다. 턴 가운데 도착한 작업 알림은 새 턴을 열어, 그 앞 글의 줄은 읽지 않기 때문이다. 거부한 줄은 사유와 함께 막고(`close line not applied (...)`), 적용한 줄은 `lane check: recorded from the report: ...`로 보인다. 마지막 글의 닫음 줄은 레인 검사를 켜는 신호이기도 하다. 반환 글을 보고에 옮길 때는 `> `로 인용해 그 줄이 읽히지 않게 한다. 표 끝 줄은 Stop이 쓰기 전의 장부로 대조한다.
- 대기 검사는 턴을 끝낼 때 백그라운드 실행이 돌고, 도는 레인이 없고, 장부에 이 세션의 기다리는 행이 없으면 막는다. 실행은 Stop 입력 `background_tasks`에서 type이 `shell`이고 status가 `running`인 항목이다. 팀원 항목은 실행이 아니고, 그 목록이 없는 Stop 입력은 판정하지 않는다. 도는 레인은 상태가 running인 레인(팀원은 목록에 그 description을 가진 running 팀원 항목이 하나 있고 그 description을 가진 다른 팀원 레인이 없을 때만), stale이 되었지만 기록이 `stale-minutes` 안에 바뀐 레인, 시작한 지 2분이 안 되어 meta가 아직 없는 레인이다(다른 세션 폴더에서 들여온 레인은 세지 않고, 멈춘 팀원은 running 항목이 보이는 동안 센다). 기록은 무효가 아닌 대기 행, 또는 stale이 아닌 pending 레인이다. 레인에 묶인 행과 다른 세션의 행은 기록이 아니다. 막는 글은 실행들과 나가는 길을 적는다. 결과가 필요 없는 일은 레인을 띄우고, 기다리는 것은 기록한다(`add`, 그 실행을 기다리는 행은 `add <name> --blocker run --evidence <run id>`, 고리에서 쉬는 레인이 없을 때의 `pending`, `lane-close: ` 줄). 이 막음도 턴당 세 번 상한에 함께 센다. `## project-off`에 `lane-idle`을 적으면 그 저장소에서 이 검사만 끄고, 조건이 참인 동안 Stop이 `lane check: idle: off for this repository`를 보인다.
- 인용 알림은 턴의 마지막 글이 코드 블록 밖에서 규칙 파일의 줄을 `경로:줄`로 인용하고 그 줄 전체를 담지 않을 때 선다. Stop이 그 인용과 함께 `lane check: cite:` 알림을 보인다(최대 셋). 이 알림은 막지 않고 막음 횟수에 들지 않으며, 레인 신호가 없는 세션에서도 서고, `## project-off`의 `lane-check`나 `## lane-ledger`의 `off`가 끈다. 물음 검사와 같은 파일과 같은 인용 표기를 읽으므로(발주 종결 참고) 줄 번호만 쓴 인용, 읽지 못하는 파일, 닫힌 목록 밖의 경로는 판정하지 않는다. 줄은 적힌 그대로 대조한다. 목록 표지 없이 옮긴 줄에는 알림이 서고, 글 안에 우연히 들어갈 만큼 짧은 줄에는 서지 않는다. Stop은 한 글의 인용을 앞 100개까지만 읽고, 더 있으면 그렇다고 알린다. 글 본문이 아니라 선택지 대화로 올린 물음은 보지 않고, 읽지 못하는 줄에는 알림이 서지 않는다(`~/.claude` 아래에서 그 밖으로 이어지는 링크인 규칙 파일, 2 MiB를 넘거나 CR로만 나눈 파일, 4000자를 넘는 줄, 줄을 끝내는 글자가 든 줄). 검사 자체가 실패하면 Stop은 오류 이름과 함께 `lane check: cite: not judged`를 보이고 계속한다. 경로는 작업 폴더가 아니라 세션의 git 맨 위 폴더 기준으로 읽는다. 하위 폴더 기준으로 쓴 인용은 맨 위 폴더에 같은 상대 경로의 파일이 있으면 그 파일의 줄로 판정하고 없으면 판정하지 않으며, git 저장소 밖 세션에서 저장소 파일을 가리킨 인용(그곳에서는 사용자 층의 닫힌 목록인 `~/.claude/rules/<이름>.md`와 `~/.claude/CLAUDE.md`를 `~/` 형식으로 쓴 인용만 읽는다)과 저장소 안 파일을 절대 경로로 쓴 인용은 판정하지 않는다. 저장소 경로가 가는 길에 `~/.claude`가 있으면 판정하지 않는다. 길의 폴더를 링크까지 모두 따라가 이름이 아니라 폴더의 정체로 `~/.claude`와 비교하므로 폴더 이름의 대소문자가 다른 표기, 그 폴더로 가는 링크, 그 폴더를 지나갔다 나오는 링크, 링크로 적은 git 맨 위 폴더도 걸리고, 비교할 수 없는 경로(없는 폴더, 링크 고리)는 읽지 않는다. `~/.claude` 폴더가 없는 홈에서는 비교할 대상이 없어 저장소 파일 인용을 하나도 판정하지 않는다. 홈 폴더가 git 저장소이면 그것도 다른 곳과 같은 맨 위 폴더라서 그 아래 다른 프로젝트의 파일도 저장소 파일로 읽힌다. `--path-format=absolute` 옵션을 모르는 옛 git에서는 git 맨 위 폴더를 얻지 못해 저장소 파일을 가리킨 인용을 읽지 않는다. 줄은 코드 블록 안을 포함해 글 어디에든 있으면 실은 것으로 본다. 연결된 작업 트리에서는 레인 설정이 읽는 같은 프로젝트 층 파일(주 작업 트리의 것)의 `rule-files`가 적용된다.
- 표 끝 줄은 `remaining N min · done by HH:MM · rows R · ledger <hash>`이고 시각은 현지 시각이다.
- `N`은 행의 `--eta-min`으로 구한다. 열린 행 어디에도 없으면 `remaining ? min · done by ?`로 적고, 일부에만 있으면 「적어도」라는 뜻으로 `N+`·`HH:MM+`를 적는다.
- 확인값은 세션 id, 이 세션의 장부 줄 수, 그 줄들을 섞어 만든다. 그래서 빈 장부도 세션마다 값이 다르다.
- Stop은 이번 턴의 마지막 끝 줄을 판정한다. 레인 차단 뒤에는 그 차단 뒤에 쓴 마지막 끝 줄을 판정한다. 확인값이 없거나 옛것이면 막는다. 바로 위 표의 행 수가 `rows R`와 다르면 손으로 더한 행으로 보고 막는다. 붙여 넣은 표는 행 내용을 비교하지 않는다. `lanes table --if-changed`의 한 줄(`unchanged since HH:MM`이 든 끝 줄)은 그 줄의 확인값과 `rows R`를 장부에 맞대고, 앞 보고 표의 행을 지금 표와 비교한다. 번호 · 시작 · eta · 완료 예상 칸과 판정 칸의 시각과 분은 비교에서 뺀다. 그 줄의 `HH:MM`은 앞 보고 기록의 시각이어야 한다. `unchanged since H:MM`과 `ledger <hash>`(대소문자 무관)가 한 줄에 있으면 끝 줄 글이 없어도 그 한 줄로 본다. 그 줄 바로 위에 표가 있으면 그 표도 행 수가 `rows R`와 같고 행이 지금 표와 같아야 한다.
- 끝 줄은 다음 가운데 하나다. 코드 블록 안의 줄은 판정하지 않는다. 펜스는 Markdown처럼 같은 문자(백틱이나 물결표)로, 여는 줄 이상의 길이로 닫는다.
  - 끝 줄 형식을 글자 그대로 쓴 줄
  - 설정의 `hand-footer` 문구가 든 줄
  - 표 바로 아래에서 끝 줄 형식에 느슨하게 맞는 줄. 같은 낱말이 같은 순서로 있으면 구분 기호·`mins`·`~30`·대소문자가 달라도 된다. 300자를 넘는 줄은 느슨하게 맞추지 않는다.
- 그래서 `remaining time 20 min, done by 15:10` 같은 산문 문장은 끝 줄이 아니다. 검사를 켜지도 막지도 않는다.
- 한 턴에 최대 3회 막는다. 4번째 Stop은 통과하고 `lane check blocked 3 times this turn; unresolved: <names>`를 사용자에게 보인다. 다음 턴에는 다시 막는다.
- 턴은 전사의 마지막 사용자 메시지·작업 알림 같은 턴 시작 기록부터 센다. 그래서 `stop_hook_active` 값과 관계없이 횟수가 지켜진다.
- 컨텍스트 차단이 먼저다. 사용률이 차단 수준이면 레인 검사를 하지 않는다. 컨텍스트 알림과 레인 차단은 한 출력으로 나간다.
- 서브에이전트(`agent_id`가 있는 입력, `…/subagents/agent-<id>.jsonl` 전사), 사용자 중단, 컨텍스트 한계 종료에서는 하지 않는다.
- 손상된 장부 줄, 읽을 수 없는 시작 표지, 막을 Stop에서 읽을 수 없는 차단 횟수는 알림으로 보인다. 빈 것으로 조용히 치지 않는다.
- 경로는 링크를 풀어 비교하고, macOS·Windows에서는 대소문자를 가리지 않는다. 따옴표나 백틱으로 감싼, 공백이 든 경로는 경로 하나로 본다.
- 레인 검사 안의 오류나, 막을 Stop에서 쓰지 못한 차단 횟수는 조용히 넘어가지 않는다. 끝없이 막는 것보다 나으므로 Stop은 통과시키되, 컨텍스트 출력은 그대로 두고 고칠 때까지 그런 Stop마다 `[devenv] lane check error …`나 `[devenv] lane check could not record its block count …`를 보인다.
- 사용자 층의 `## project-off`로 저장소 하나에서 끌 수 있다(「project-off」 참고).
- SubagentStart 훅은 시작한 서브에이전트마다 표지 1줄을 남긴다. 2분 안에 meta 파일이 생기지 않은 레인은 `lane check could not judge: <reason>`으로 알린다. 그 레인을 agent id로 적은 행은 막지 않는다. 워크플로가 띄운 에이전트(기록이 세션 폴더의 `subagents/workflows/<실행 id>/` 바로 아래에 있다)는 이 줄을 만들지 않고, 그 에이전트를 agent id로 적은 행도 막지 않는다. 어디에서도 찾지 못한 이름을 적은 행은 이때도 막는다. 다만 2분 안에 시작해 아직 meta가 없는 레인이 있으면 그 레인은 아직 이름이 없으므로 막지 않고 판정 불가로 알린다.

### lane-ledger 설정
값은 `devenv.local.md`의 `## lane-ledger` 절에 적는다. 기본값은 다음과 같다.

```
## lane-ledger
declared-minutes: 60
declared-renewals: 2
busy-minutes: 10
stale-minutes: 30
footer: remaining {N} min · done by {HH:MM}
off: false
```

| 키 | 사용자 층 | 프로젝트 층 |
|---|---|---|
| `declared-minutes` | 10~240 | 내리기만 한다. 10 아래로는 내리지 않는다 |
| `declared-renewals` | 0~5 | 내리기만 한다 |
| `busy-minutes` | 2~60 | 내리기만 한다. 2 아래로는 내리지 않는다 |
| `stale-minutes` | 10~120 | 내리기만 한다. 10 아래로는 내리지 않는다 |
| `max-running` | 1~40, 기본 10. `capacity`가 유효해지는 실행 중 백그라운드 레인 수다 | 올리기만 한다. 작은 값은 실행 레인 하나로 모든 대기 행을 유효로 만든다 |
| `shared-files: <glob>` | 모든 레인이 건드려도 되는 파일을 더한다. 예: 작업 기록, 변경 기록 | 더한다 |
| `footer` | 끝 줄을 바꾼다. `{N}`과 `{HH:MM}`이 한 번씩 있어야 하고, 낱말은 10개까지다 | Stop이 찾을 형식을 더한다 |
| `hand-footer: <phrase>` | 손으로 쓴 끝 줄로 볼 문구를 더한다. 예: 자기 보고 규칙이 쓰는 낱말 | 더한다 |
| `label-<열>` | 표 열 이름을 바꾼다 | 표 열 이름을 바꾼다 |
| `label-<값>` | 칸의 값을 바꾼다: `waiting`·`running`·`stale`·`returned`·`pending`·`ok`·`ok-until`·`no-blocker`·`not-done`·`unjudged`, 끝 줄의 `rows`·`ledger` 낱말. Stop은 엔진 낱말과 라벨을 둘 다 읽는다 | 같다 |
| `off: true` | 레인 검사를 끈다 | 적용하지 않는다 |

- 다음은 경고하고 적용하지 않는다. 프로젝트 파일은 모델이 매일 고치는 저장소 안에 있기 때문이다.
  - 검사를 느슨하게 하는 프로젝트 값
  - 프로젝트 파일의 `off`
  - 모르는 키
- `/devenv:doctor`의 `lane-ledger` 줄이 적용 중인 값을 보이고, `off: true`를 경고한다.
- 사용자 층의 이 절은 사용자만 고친다. 이 절을 바꾸는 Write·Edit와, 사용자 층 파일(`~/.claude/devenv.local.md`)과 이 절의 키를 함께 적은 Bash 명령은 서브에이전트에서도 거부한다. 프로젝트의 `.claude/devenv.local.md`는 그대로 쓸 수 있다.
- `## context-guard`의 `off: true`는 레인 검사를 끄지 않는다.

### 레인 검사가 잡지 못하는 것
- 어디에도 적히지 않은 일: 장부에도 표에도 올리지 않은 발주는 잡지 못한다.
- 핸드오프 뒤의 일: `/handoff` 뒤 반환 알림이 턴을 다시 열면, 그때 한 일이 핸드오프 파일에서 빠질 수 있다. 레인 검사는 이것을 잡지 못한다. 재개가 `continue: no (unrecorded work after handoff)`로 멈추고 그 일의 목록을 보인다. `--c`를 주면 목록을 보인 뒤 그 일을 먼저 처리하고 `Exact Next Step`을 이어 간다.
- 컨텍스트 차단 구간의 반환: 그 구간에서는 레인 검사를 하지 않으므로, 처리하지 않은 반환을 둔 채 핸드오프할 수 있다. 다음 세션은 그것을 판정하지 않는다.
- 거짓 외부 사유: `declared`는 사실과 관계없이 정한 시간 동안 유효하다. 막는 것은 갱신 횟수뿐이고, 다른 근거와 짝지어도 같다.
- 유효하지만 진짜 이유가 아닌 근거: `lane`은 관련 없는 레인이라도 실행 중이면 받는다. `--needs`를 줄 때만 그 레인의 일과 묶인다.
- `~/.claude` 밖의 로그 파일은 건드려서 바쁜 척할 수 있다. `--needs`는 레인 프롬프트의 아무 경로나 적을 수 있다. 이런 근거는 표의 근거 열에 그대로 보인다.
- 행 수를 그대로 두고 행 내용만 바꾼 손 표에 현재 끝 줄을 붙이면 잡지 못한다.
- 느슨한 형식에도 `hand-footer` 문구에도 맞지 않는 끝 줄은 잡지 못한다. 쓰는 문구를 `hand-footer`로 더한다.
- 끝 줄 형식을 코드 블록 밖에서 인용한 보고는 표로 읽혀 막힌다. 인용은 코드 블록에 넣거나 `lanes table` 출력을 붙인다.
- 바깥 파이프 없는 표 바로 아래에 빈 줄 없이 `|`가 든 줄이 오면 그 표의 행으로 읽힌다. 그 줄의 `user` 질문은 찾지 못한다. 질문은 표와 빈 줄로 떼어 쓴다.
- 상태 열(`status`·`상태`)과 내장 차단 낱말(`blocked`·`Blocked by`·`Blocking`·`waiting for` 등) 열을 함께 가진 보고 표는 남은 작업 표로 읽혀 한 번 막힌다. 열 이름 하나를 바꾸거나 표를 코드 블록에 넣으면 다음 Stop이 통과한다.
- 내장 목록 밖의 열 이름(`비고`·`사유`·`Depends on`·`current status`)을 쓴 머리줄은 남은 작업 표로 읽지 않는다. 쓰는 이름을 `label-state`나 `label-blocker`로 더한다.
- 구분 행 없는 표는 첫 줄을 머리줄로 읽는다. 그래서 두 열 이름을 품은 데이터 행이 맨 앞에 오면 머리줄로 판정된다.
- 서브에이전트가 시작한 뒤 2분 동안, meta 파일이 생기기 전에는 어디에서도 찾지 못한 이름을 적은 행이 판정 불가로 통과한다. 지어낸 이름도 마찬가지다. 알림은 시작 중인 레인을 적는다.
- 새 세션은 앞 세션의 행을 넘겨받지 않는다. 그 행은 판정하지도 막지도 않고, 표에는 `other sessions: N open rows` 한 줄로만 보인다. 이어 가려면 `lanes add`로 다시 올린다.
- 실행이 보이지 않는 대기: 사용자나 쉬는 팀원을 기다리는 턴은 도는 셸 항목이 없으면 대기 검사가 판정하지 않는다(done 뒤에 쉬는 팀원은 회수 검사의 몫이다). `background_tasks`가 없는 Stop 입력, 레인 신호가 없는 세션, `lane-idle`을 끈 저장소, 턴의 넷째 Stop도 통과하고, 사실이 아닌 declared 사유도 통과한다.
- 끝나지 않은 foreground 레인은 stale-minutes 동안 도는 레인으로 센다: 중단된 foreground 레인(finished 키도 턴 끝도 없음)은 그 기록이 그 시간 동안 멈춰 있을 때까지 대기 검사를 통과시킨다.
- 세션이 보지 못한 채 보인 것이 된 반환: Stop이 보임 기록을 쓴 뒤 하네스가 그 막는 글을 잃으면 그 반환은 보지 못한 채 처리된 것이 된다. 엔진은 그 유실을 보지 못한다. 저장한 응답은 남아 있고 그 경로가 반환 기록에 있다.
- 장부는 반환마다 앞부분만큼(반환 하나에 최대 약 2.4 KB) 커지고 지워지지 않으며, Stop과 명령은 매번 장부 전체를 읽는다.
- 다른 저장소에서 일하는 레인은 반환 기록을 그 저장소의 장부에 쓰고, 이 세션의 Stop은 그 장부를 읽지 않는다. 그래서 그 반환은 예전처럼 `lanes done`이 필요하다.
- 빈 답은 막는 글에 빈 인용으로 한 번 보인다. 처음 10줄이 빈 줄인 답도 같다: 앞부분은 그 답의 글을 보여 주지 못하고, 막는 글에 실린 저장한 응답의 경로로 읽는다.
- 보여 주지 않은 반환만 있는 Stop은 통과하고, 그 알림 줄은 메인 세션이 아니라 화면으로 간다. 그래서 하네스의 알림이 끝내 오지 않은 반환을 메인 세션이 보는 것은 다음에 출력한 남은 작업 표의 행이나 다른 까닭의 다음 막음에서다. 표 끝 줄의 확인값은 반환 기록을 세지 않으므로, 레인이 반환했다고 표가 낡았다고 하지 않는다.
- 레인 검사를 끈 곳에는 그 알림 줄도 없다.
- 그 줄은 레인을 열까지 적고 나머지는 수로 적으며, `lanes done`·`pending`·`baseline`이나 다른 까닭의 막음이 그 반환을 거둘 때까지 Stop마다 나온다.
- 막는 글의 `the other N return(s) are shown at the next stop`은 다음 Stop에 반환만 남으면 맞지 않는다. 그 Stop은 통과하고 앞부분을 보이지 않는다.
- 표시하지 않은 반환은 쌓이고, 다른 까닭의 다음 막음이 가장 오래된 셋의 앞부분을 싣는다. 그래서 메인 세션이 이미 처리한 반환의 앞부분이 다시 실릴 수 있다.
- 턴 종료 훅이 한 턴에 두 프로세스로 등록돼 돌면 뒤의 것이 앞의 것의 보임 기록을 셀 수 있다.
- 손 표시를 할 수 있는 세션이 반환 파일 · 장부 줄 · 레인 이름을 일부러 바꿔치기하는 것과, 세션 밖에서 손으로 고친 장부는 이 검사가 지키는 범위 밖이다.

### 자체 레인 도구에서 옮기기
자체 레인 도구와 자체 Stop 훅을 가진 프로젝트는 다음 순서로 옮긴다.

1. 새 버전을 설치하고 `/devenv:doctor`를 실행한다. `lane-ledger`·`replay-context`·`replay-read`가 PASS여야 한다.
2. 프로젝트의 공유 파일과 더 엄격한 값을 프로젝트 층 `## lane-ledger`에 적는다. 프로젝트 자체의 차단 사유 이름이 여덟 종류 가운데 무엇인지는 그 프로젝트 문서에 적는다.
3. 세션 경계에서 바꾼다. 옛 표는 남겨 두고, 새 세션에서 열린 대기 행을 근거와 함께 `lanes add`로 다시 올린다. 옛 반환을 이미 처리했으면 `lanes baseline`을 한 번 실행한다.
4. 같은 단계에서 같은 검사를 하던 자체 Stop 훅 줄을 지운다. 그래야 한 Stop을 두 번 막지 않는다.
5. 되돌리려면 그 훅 줄을 다시 넣고 장부 행을 `lanes drop`한다. 사용자 층에 `off: true`를 적어도 된다.

## project-off
`~/.claude/devenv.local.md`의 `## project-off` 절은 저장소 하나에서 장치 세 가지를 끈다. 자체 게이트나 레인 검사를 아직 쓰고 있어서 엔진 쪽으로 옮기기 전인 저장소에 쓴다.

```
## project-off
/home/me/work/repo-a: agent-gate, lane-check
/home/me/work/repo-b: lane-check
```

| 장치 | 그 저장소에서 꺼지는 것 |
|---|---|
| `agent-gate` | Agent 호출 게이트(`hook_agent.py`). 모든 Agent 호출이 통과한다 |
| `lane-check` | Stop 훅의 레인 검사. 대기 행, 반환, 표 끝 줄을 판정하지 않는다. `lanes` 명령과 SubagentStart 표지는 그대로 동작한다 |
| `lane-idle` | 레인 검사 안의 대기 검사. 레인도 기다리는 행도 없이 도는 백그라운드 실행을 막지 않는다. 대기 행, 반환, 표 끝 줄, 닫음 줄은 그대로 판정한다 |

- 한 줄에 저장소 하나를 적는다. main worktree의 절대 경로, `:`, 장치 하나 이상 순서다. 그 저장소의 linked worktree와 하위 폴더도 같은 저장소로 본다.
- 경로는 프로젝트 키와 같은 방식으로 비교한다. `/`로 구분하고, 끝 슬래시를 떼고, Windows 형식은 대소문자를 가리지 않는다. 경로의 링크는 먼저 푼다. 예: macOS의 `/tmp`와 `/private/tmp`는 같은 폴더다.
- 어떤 저장소의 main worktree와도 맞지 않는 줄은 `/devenv:doctor`가 경고한다.
- 다음 줄은 경고하고 통째로 버린다.
  - 절대 경로가 아닌 줄(상대 경로, `~`, `..`)
  - 장치가 없는 줄
  - 목록 밖 장치를 적은 줄
- 이 절로 끌 수 있는 것은 세 장치뿐이다. 증거 보호(전사, 면제 파일, 회차 장부, 설치 상태, 레인 장부 폴더)와 사용자 층의 보호 절은 그대로 켜져 있다.
- 사용자 층에서만 읽는다. 프로젝트 파일은 모델이 매일 고치는 저장소 안에 있어서, 거기 적은 목록이 게이트를 끌 수 있기 때문이다. 프로젝트 파일의 `## project-off`는 허용 밖 절 경고를 받고 적용하지 않는다.
- 이 절은 사용자만 고친다. 이 절을 바꾸는 Write·Edit와, 사용자 층 파일(`~/.claude/devenv.local.md`)과 `project-off`·`agent-gate`·`lane-check`·`lane-idle` 가운데 하나를 함께 적은 Bash 명령은 서브에이전트에서도 거부한다.
- 조용히 꺼지지 않는다. 세션 시작 때 `[devenv] project-off: <devices> off for this repository`를 사용자와 세션에 보인다. 레인 검사가 꺼진 저장소에서는 Stop마다 `[devenv] project-off: lane-check off for this repository …`를 보인다. 게이트가 세션에서 처음 건너뛴 Agent 호출은 알림을 보인다(「Agent 게이트」 참고). `/devenv:doctor`의 `project-off` 줄이 목록을 보이고, 현재 저장소가 목록에 있으면 WARN이다.
- lane-idle 같은 새 장치 이름은 그 이름을 아는 판을 설치한 뒤에만 적고, 그 전에는 다른 장치와 같은 줄에 적지 않는다: 그 이름을 모르는 판은 그 줄을 통째로 버려 같은 줄의 다른 장치도 꺼지지 않는다.
- 저장소를 엔진의 게이트와 레인 검사로 옮길 때는 그 줄을 지우고, 같은 단계에서 저장소 자체의 훅도 지운다.

## 긴 명령

`run_detached.py`는 도구 호출의 시간 한도를 넘는 명령을 돌린다. 명령을 부른 쪽에서 떼어 시작하므로 호출이나 세션이 끝나도 실행은 이어지고, 뒤에 명령 하나로 끝났는지, 종료 코드, 로그 끝을 안다.

```
<python> <플러그인 폴더>/scripts/run_detached.py start --log <파일> [--cwd <폴더>] [--name <이름>] -- <명령...>
<python> <플러그인 폴더>/scripts/run_detached.py status <표지 또는 로그>
<python> <플러그인 폴더>/scripts/run_detached.py wait <표지 또는 로그> [--timeout <초>]
```

- `start`는 곧바로 돌아오고 실행 id, 로그, 표지(`<로그>.run.json`)를 찍는다. 명령은 셸 글이 아니라 인자 배열이고 표준 출력과 표준 오류는 로그로 간다. 있는 로그나 표지는 덮어쓰지 않으므로 실행마다 새 로그 경로를 준다.
- 실행이 아직 도는 로그로 `start`를 다시 부르면 아무것도 띄우지 않는다. 명령과 폴더가 같으면 종료 코드 0으로 `already running`, 표지, 로그, 그 실행의 시작 시각, 감독 프로세스가 없어졌으면 `why:` 줄, `wait` 명령을 낸다. 코드를 고친 뒤의 새 실행이 필요하면 새 `--log`를 준다. 명령이나 폴더가 다르면 같은 `wait` 명령을 대며 거부한다(종료 코드 2). 끝났거나 끊겼거나 알 수 없는 실행이면 거부하면서 `status` 명령을 댄다.
- 명령은 `--` 뒤에 낱말로 넘기고 폴더는 `--cwd`로 준다. `bash -c "cd … && …"`로 감싸면 가드가 읽지 못하는 것이 있다.
- `status`는 한 번 답한다. `wait`는 실행이 「돌고 있음」이 아니게 되거나 `--timeout` 초(기본 540)가 지나면 돌아온다. 이 명령을 부르는 도구 호출의 시간 한도는 그보다 길게 잡는다.
- `<python>`과 `<플러그인 폴더>`는 「훅이 세션을 멈춘 자리 세기」와 같다.

| 답(`state:`) | 종료 코드 | 언제 |
|---|---|---|
| `finished`(끝남) | 0 | 표지에 끝이 있다. `exit:`가 명령의 종료 코드다 |
| `running`(돌고 있음) | 3 | 명령을 지켜보는 프로세스(감독)나 명령이 돌고 있다 |
| `cut`(끊김) | 4 | 표지에 끝이 없고 둘 다 돌지 않는다. 프로세스가 없거나 그 번호를 다른 프로세스가 쓴다(시작 시각까지 견준다) |
| `unknown`(알 수 없음) | 5 | 표지가 없거나 읽히지 않거나 프로세스를 볼 수 없거나, 감독이 명령의 프로세스를 적기 전에 없어졌다. `why:`가 까닭을 댄다 |

종료 코드 2는 사용 오류나 거부한 시작이다.

- 한계: macOS와 Linux에서만 돌고, 답은 실행을 시작한 기계에 관한 것이다. 감독과 명령만 보고 명령이 띄운 프로세스는 보지 않는다. 명령이 도는 중에 감독이 죽으면 종료 코드가 남지 않는다. 표지에는 인자 배열이 그대로 적히므로 비밀 값을 인자로 주지 않는다. macOS에서 `/bin/ps`를 돌릴 수 없으면 `start`는 거부하고 끝이 없는 실행은 `unknown`이다. 실행을 멈추는 명령은 없다.

## lean 모드 끄기
lean 모드는 기본으로 켜져 있다. 사용자가 `/devenv:lean-off`를 직접 입력하면 그 프로젝트가 꺼지고, 상태 파일에 그 프로젝트의 `on: false`가 기록된다. 모델은 이 스킬을 부를 수 없다. Read 훅은 lean 모드가 켜졌든 꺼졌든, 서브에이전트에서도 상태 파일의 Write·Edit, 그 파일을 바꾸는 셸 명령, 상태 도구의 `lean off` 명령을 거부한다. `/devenv:lean off`는 1줄로 답하고 아무것도 바꾸지 않는다. `/devenv:lean`은 기록된 끔을 지워 그 프로젝트를 다시 기본(켜짐)으로 돌린다.

이 프로젝트의 위 폴더에 lean 모드가 켜져 있으면 끄기 스킬은 그 폴더는 그대로 두고 이 프로젝트만 off로 기록한다.

끄기 스킬은 이 프로젝트 자신의 항목을 `on: false`로 바꾸고, 이 프로젝트에서 켠 세션 한정 항목을 지운다. 안쪽에 자기 항목을 둔 다른 프로젝트는 자기 상태를 그대로 둔다. 예: 중첩 저장소.

꺼진 프로젝트에서 `/devenv:lean session`은 이 세션에만 lean 모드를 켠다. 이미 켜져 있으면 아무것도 쓰지 않고 그렇다고 알린다. 세션 하나만 끄는 길은 없다.

옛 판의 플러그인은 `on: false` 항목을 형식 오류 없이 읽지만, 옛 판의 끄기는 그 항목을 지운다. 그래서 그 프로젝트는 이 판에서 다시 켜진다. 옛 판으로 끈 프로젝트는 항목이 없으므로(옛 판의 끄기가 지웠다) 이 판에서 켜진다. 그곳에서는 `/devenv:lean-off`를 한 번 더 입력한다.

## 규칙 층
엔진 기본값은 모든 사용자에게 같다. 사용자와 프로젝트가 다르게 하고 싶은 것은 규칙 파일 2개에 적는다. 층은 아래 순서로 적용한다.

1. 엔진 기본값(`scripts/rules_layer.py`와 스킬 문서)
2. 사용자 층
3. 프로젝트 층

뒤의 층이 앞의 층을 이긴다. 뒤의 층이 적지 않은 것은 앞의 층을 따른다. 파일은 명령이 실행될 때 읽으므로 시작 로드에 들지 않는다.

| 층 | 파일 | 범위 |
|---|---|---|
| 엔진 기본값 | `scripts/rules_layer.py`, 스킬 문서 | 모든 사용자와 프로젝트 |
| 사용자 층 | `~/.claude/devenv.local.md`(없으면 옛 이름 `~/.claude/handoff-rules.local.md`) | 이 사용자의 모든 프로젝트. 절 제한이 없다 |
| 프로젝트 층 | `<프로젝트 최상위>/.claude/devenv.local.md`(없으면 옛 이름 `.claude/handoff-rules.local.md`) | 그 프로젝트. 목록의 덮어쓰기 지점만 쓴다 |

프로젝트 층의 `## paths`, `## grade-gates`, `## live-gate`는 git이 추적하는 추적 프로젝트 파일 `.claude/devenv.md`에도 둘 수 있다. 그러면 모든 클론이 로컬 파일 없이 그 저장소의 기록 자리, 게이트 경로, 실물을 요구하는 경로를 얻는다. 이 파일은 주 작업 트리의 것을 읽는다. 연결된 작업 트리에서도 그렇다(한 브랜치가 이 파일을 고쳐도 그 브랜치의 기록 자리, 등급 안, `live` 행의 요구는 바뀌지 않는다). git 밖에서는 읽지 않는다. 세 절은 저마다 로컬 프로젝트 파일 `.claude/devenv.local.md`에 그 절이 없을 때만 이 파일에서 읽는다. 로컬 파일이 가진 절은 통째로 로컬 것이 이기고, `## paths` 안에서 사용자 층은 여전히 키마다 프로젝트 층 아래에 있다. 추적 파일의 다른 절은 읽지 않는다. 그 파일의 잘못된 줄은 로컬 파일에서와 같이 알리되 추적 파일의 이름을 찍는다. 두 파일이 모두 그 절을 가지면(로컬 절이 비어 있어도) 두 파일 이름을 찍고 추적 파일의 절은 읽지 않는다고 말하는 한 줄이 나온다. `## grade-gates`와 `## live-gate`는 `dispatch order`의 `order: note:` 줄로, `## paths`는 `paths`의 `WARNING:` 줄로 나온다.

`handoff_state.py`는 `user rules file:`와 `rules file:` 2줄로 두 규칙 파일의 경로를 알린다. 한 층에 두 이름이 모두 있으면 `WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; using devenv.local.md`를 낸다. 옛 이름의 파일은 핸드오프 지점 4개만 쓴다. 두 파일이 함께 있으면 `devenv.local.md`만 읽는다. 옛 파일의 내용을 새 파일로 옮기고 옛 파일을 지운다.

```mermaid
flowchart TD
    subgraph W["/devenv:handoff (핵심 단계)"]
        W0["Step 0 상태·규칙 읽기"] --> W1["Step 1 세션 정보 모으기"]
        W1 --> W2["Step 2 Session State 채우기"]
        W2 --> W3["Step 3 폴더 위치"]
        W3 --> W4["Step 4 파일 이름"]
        W4 --> W5["Step 5 파일 쓰기"]
        W5 --> W6["Step 6 검사·보고"]
    end
    subgraph R["/devenv:resume-handoff (핵심 단계)"]
        R0["Step 0 상태·규칙 읽기"] --> R1["Step 1 파일 찾기"]
        R1 --> R2["Step 2 파일 읽기"]
        R2 --> R3["Step 3 live 작업 확인"]
        R3 --> R4["Step 4 브리핑"]
        R4 --> R5["Step 5 계속 또는 대기"]
    end
    U["사용자 층 (절 제한 없음)"] -.-> W0
    U -.-> R0
    P1["state-files"] -.-> W1
    P1 -.-> R3
    P2["forbidden-writes"] -.-> W3
    P3["values"] -.-> W4
    P3 -.-> W5
    P4["runner-completion"] -.-> R3
    P5["lean-limits"] -.-> HK["훅"]
```

### 무엇을 적는 파일인가
- 사용자 층은 한 사람의 개인 운영 규칙을 적는다. 예: 작업을 어떻게 나눠 맡기는지, 어떤 도구를 쓰는지.
- 프로젝트 층은 그 프로젝트에서만 맞는 사실을 적는다. 예: 그 프로젝트 러너가 끝났음을 알리는 표지, 따로 읽을 설계 파일.

### 프로젝트 층이 덮어쓰는 지점
프로젝트 층은 아래 지점만 `## <식별자>` 절 제목으로 덮어쓴다. 식별자 뒤에 `:`과 설명을 붙여도 된다. 예: `## runner-completion: 러너 완료 판정`.

| 식별자 | 덮어쓰는 것 | 적용되는 곳 | 그대로 두면 |
|---|---|---|---|
| `runner-completion` | 진행 중인 러너의 완료 판정 방법 | `/devenv:resume-handoff` Step 3 | 러너 항목은 done-when이 가리키는 관찰이 완료를 보일 때 returned다 |
| `state-files` | 추가로 읽을 상태 파일과 설계 파일 경로 | `/devenv:handoff` Step 1 · `/devenv:resume-handoff` Step 3 | 따로 읽는 상태 파일이나 설계 파일이 없다 |
| `forbidden-writes` | 쓰기 금지 경로 | `/devenv:handoff` Step 3 | 핸드오프에 막힌 프로젝트 경로가 없다. 스킬 자체의 제한은 그대로다 |
| `values` | 항목 단위 이름 · 세션 파일 크기 상한 · short-id 형식 | `/devenv:handoff` Step 4 · Step 5 | 스킬의 항목 이름, 세션 파일 상한 24 KiB, 스킬의 short-id 규칙 |
| `plan-lane` | PLAN을 맡을 planner: planner 역할이나 `adapters`의 어댑터 | `/devenv:cycle` | planner 역할, 한 번 실행 |
| `approval-points` | 사용자가 승인하는 자리 | `/devenv:cycle` | 계획 승인만 |
| `critic-lanes` | critic 레인의 수와 그 model·effort | `/devenv:cycle` | 레인 1개, opus, high |
| `external-critic` | 이 도구 밖의 critic과, 부르기 전에 통과해야 하는 명령. [교차 비판](#교차-비판) 참고 | `/devenv:cycle` | 꺼짐 |
| `judge-conditions` | 독립된 둘째 verify 레인이 도는 조건 | `/devenv:cycle` | 돌지 않음 |
| `review-rounds` | 검토 대상마다의 회차, 막는 심각도, M과 L의 처리. 엔진은 `rounds: <n>`(사용자 층이 정하고 프로젝트 층은 낮추기만 한다)과 사용자 층의 저장소 하나를 위한 줄 `<절대 경로>: rounds <n>`을 읽는다. [검토 회차](#검토-회차) 참고 | `/devenv:cycle` · Agent 게이트 | 1회(상한에서 H가 나오면 확인 회차 1회 더), H가 막고, M과 L은 끝에 한 번 묻는다 |
| `grading` | 위험 등급, 등급마다의 VERIFY 레인, EXECUTE가 더 강한 모델로 옮기는 때 | `/devenv:cycle` | 등급 하나, verifier 레인 하나, 모델 이동 없음 |
| `ledger` | 작업 장부와 그 명령 | `/devenv:cycle` | 없음 |
| `dispatch-check` | 발주 전에 발주문을 검사하는 `command: <명령 줄>` 줄. 모든 층의 명령을 실행한다. [발주문 검사](#발주문-검사) 참고 | `/devenv:cycle` · Agent 게이트 | 없음 |
| `priority-queue` | 남은 작업 표의 우선순위 열에 쓰는 값 | `/devenv:cycle` | 없음 |
| `lane-ledger` | 레인 장부가 읽는 `key: value` 줄. 프로젝트 층은 더 엄격한 쪽으로만 바꾼다. [lane-ledger 설정](#lane-ledger-설정) 참고 | `lanes` 명령 · 레인 검사 · `/devenv:doctor`의 `lane-ledger` 줄 | 60, 2, 10, 30, 10, 없음 |
| `limits` | 동시 에이전트 수와, 나아지지 않은 채 멈추기 전까지의 반복 수 | `/devenv:cycle` | 10, 2 |
| `naming` | 에이전트 이름 규칙, 그리고 이름 없는 호출을 description으로 그 규칙에 묶는 `description: required` 줄(프로젝트 층만) | `/devenv:cycle` · 위임 구조 묶음이 설치된 곳의 Agent 게이트 | 이름은 그곳에서 Agent 게이트가 검사하고, 다른 곳에서는 검사하지 않는다. 이름 없는 호출은 description이 무엇이든 통과한다 |
| `adapters` | 프로젝트가 사이클에 끼우는 선택 도구 | `/devenv:cycle` | 없음 |
| `lean-limits` | `key: 숫자` 줄: `read_bytes`·`read_lines`·`bash_bytes`·`bash_lines`·`bash_head_lines`·`return_lines`·`return_chars`·`peer_return_lines`(5)·`peer_return_chars`(300)·`lane_file_lines`(30)·`lane_file_chars`(2500)·`lane_range_lines`(100)·`lane_range_chars`(6000)·`task_rows`(12) | 훅 | 엔진 상한: read_bytes 32768, read_lines 400, bash_bytes 16384, bash_lines 200, bash_head_lines 40, return_lines 30, return_chars 2500 |
| `paths` | 프로젝트 개선 폴더를 적는 `key: 상대 경로` 줄. [프로젝트 경로](#프로젝트-경로) 참고 | `rules_layer.py paths`를 읽는 도구 · `/devenv:doctor`의 `work-paths` 줄 | improve_root .improve, artifacts_root scratch, records_root .claude/reports |
| `worker-rules` | `CLAUDE.md`를 읽지 않는 서브에이전트마다 넘기는 규칙. 사용자 층 절의 `project: off`는 프로젝트 층의 것을 뺀다. [서브에이전트와 지침](#서브에이전트와-지침) 참고 | SubagentStart 훅 · `/devenv:doctor`의 `worker-rules` 줄 | CLAUDE.md를 읽지 않는 작업자는 규칙을 더 받지 않는다 |
| `priority` | `N. <id>: <설명>` 줄: 작업 순서의 우선순위 등급, 위가 높다. 프로젝트 층의 절이 통째로 이긴다. [작업 순서](#작업-순서) 참고 | `devenv_engine.py priority` · SessionStart 훅 · `/devenv:doctor`의 `priority` 줄 | 우선순위 등급이 없다. priority 명령은 none을 출력한다 |
| `premise` | 전제 검토가 읽는 줄: 규칙 파일을 더하는 `rule-files:` 줄(경로나 글롭). 프로젝트 층은 더하기만 한다 | 발주 검사 · 종결 검사 | 전제 검토는 엔진의 규칙 파일만 읽는다 |
| `second-judgment` | `lane:` 줄 하나: 라우팅 규칙이 적는 둘째 판정 에이전트 정의 가운데 구현 뒤 단위의 둘째 판정을 맡을 것, 또는 바깥 검토 도구 `cross-critic`. 프로젝트 층에서만 읽고(사용자 층의 절은 읽지 않고 경고한다), 그 가운데 하나가 아닌 값·둘째 줄·읽을 수 없는 파일은 기본값으로 가지 않고 둘째 판정을 멈춘다. `/devenv:cycle`의 verify 레인을 정하는 사이클 지점 `judge-conditions`·`grading`과는 다르다 | `devenv_engine.py second-judgment` · 라우팅 규칙 | 엔진 기본 둘째 판정 레인이 둘째 판정을 맡는다 |
| `grade-gates` | `gate: <glob>` 줄: 발주문 검사가 등급 ④를 내는 저장소의 게이트 경로. 프로젝트 층에서만 읽고(사용자 층의 절은 읽지 않고 알린다), 잘못된 줄은 구현 발주문을 실패시킨다. [발주문 검사](#발주문-검사) 참고 | `dispatch order` · `dispatch close --order-amended` | 게이트 경로가 없어서, 게이트 경로 때문에 등급 4를 받는 쓰기 목록이 없다 |
| `live-gate` | `live: <glob>` 줄: 구현 발주문이 `live` 종결 조건 행을 갖춰야만 쓸 수 있는 경로. 그런 발주는 초록인 실물 결과가 기록되어야 닫힌다. 프로젝트 층에서만 읽고(사용자 층의 절은 읽지 않고 알린다), 잘못된 줄은 구현 발주문을 실패시킨다. [실물 결과](#실물-결과) 참고 | `dispatch order` · `dispatch plan` · `dispatch close --order-amended` | `live` 행을 요구하는 경로가 없어서, 기록된 실물 결과 없이도 발주가 닫힌다 |
| `lanes` | `<role>[@<grade>]: <type name>` 줄: 등급 절차의 역할마다 쓸 에이전트 타입을 엔진 기본표 위에 덮는다. 적은 키만 바뀐다. 프로젝트 층에서만 읽고(사용자 층의 절은 읽지 않고 경고한다), 잘못된 줄이나 model과 effort를 둘 다 고정하지 않은 타입은 기본값으로 가지 않고 `lanes-for`를 멈춘다. `/devenv:cycle`의 레인은 여전히 사이클 지점 `plan-lane`·`critic-lanes`·`grading`이 정한다. [역할 레인](#역할-레인) 참고 | `devenv_engine.py lanes-for` · `dispatch plan`의 역할 줄 | 모든 역할이 엔진 기본 레인 표를 따른다 |

마지막 열은 엔진이 지점마다 가진 구절(`scripts/rules_layer.py`)을 한국어로 옮긴 것이다. `points`가 그 구절을 출력하고, `init-project`가 쓰는 예시 파일이 그 목록을 싣고, 사이클 지점의 구절은 `skills/cycle/SKILL.md`의 기본값 열과 같다.

#### 프로젝트의 모든 지점을 한 표로
`<python> ~/.claude/scripts/devenv_engine.py points <toplevel> [--home <dir>]`는 그 폴더를 담은 프로젝트에 대해 머리 줄, `set`의 뜻을 적은 줄, 덮어쓰기 지점마다 한 줄 `<지점> · <값> · project: <표시> · user: <표시> · <그대로 두면>`을 위 표의 순서대로 출력한다. 그 뒤에 사용자 층 자신의 줄 `<이름> · <값> · project: <표시> · user-only · <그대로 두면>`이 온다: `context-guard`·`lean-full-keywords`·`doctor-settings`·`project-off`·`cross-critic`·`cross-verify`·`live-install`·`lane-ledger (off)`·`worker-rules (project: off)`. 보여 주기만 하고 값을 쓰지 않는다. `/devenv:doctor init-project`는 파일을 만든 뒤 종료 코드 0인 모든 길에서 같은 표를 출력한다. 표를 만들 수 없거나 출력의 인코딩이 표의 글자를 받지 못하면 그 앞의 줄과 종료 코드는 그대로 두고 stderr에 한 줄을 낸다.
- 표시는 그 층에 그 지점의 절이 있는지와 그 지점이 그 층을 읽는지만 말한다: `none`, `set`, `set (not read here)`(사용자 층에 적은 프로젝트 전용 지점 `second-judgment`·`grade-gates`·`live-gate`·`lanes`, 프로젝트 파일에 적은 사용자 층 전용 절, 그 지점의 읽기가 건너뛰는 옛 이름 파일, 사용자 층의 `worker-rules`에 `project: off` 줄이 있을 때 프로젝트 층의 `worker-rules`, 프로젝트 층의 절이 먼저 답하는 `priority`의 사용자 층 절). 파일을 읽지 못한 층은 그 쪽만 `unreadable`이고, 그 줄은 `points: <n> invalid`에 센다. `set`은 그 절의 줄이 적용됐다는 뜻이 아니다. `lane-ledger`를 느슨하게 하거나 `rounds:`를 올리는 프로젝트 값도 `set`이고, 값 칸은 읽기가 남긴 값을 보인다. `review-rounds`의 값은 사용자 층의 이 저장소 줄(`<절대 경로>: rounds <n>`)까지 읽은 이 저장소의 상한이고, 다른 저장소의 경로는 보이지 않는다. 표는 값이 어느 층에서 왔는지 말하지 않는다.
- `paths`·`grade-gates`·`live-gate`는 추적 프로젝트 파일 `.claude/devenv.md`가 그 절을 갖고 그 지점이 그것을 읽으면 `project:` 칸에 `, tracked: set`을, 로컬 프로젝트 파일도 그 절을 가지면 `, tracked: set (not read here)`를 덧붙인다. 그때 줄 수는 추적 파일에서 읽은 줄도 센다. 추적 파일에 그 셋 밖의 절이 있으면 `set` 줄 뒤에 한 줄을 낸다: `tracked file .claude/devenv.md: <n> section(s) not read from this file; only paths, grade-gates and live-gate are read there`.
- 값은 그 지점의 기준 소비자가 쓰는 읽기의 답이다(`second-judgment`는 명령 자신의 판정을 돌린다). 답과 함께 층을 돌려주는 읽기(`second-judgment`·`lanes`·`priority`)는 그 층을 값 옆에 붙인다. 그 지점의 명령이 멈추는 경우에는 그 줄이 `invalid: <까닭>`이 된다. 파일과 줄은 그 명령을 돌려 확인한다. 읽기가 실패하면 그 줄만 `invalid: reader failed`다. 나머지 줄은 이어서 나오고, 마지막 줄은 언제나 `points: <n> invalid`이며(0일 때도 내서 잘린 출력과 구별한다), 종료 코드는 0이다. 스킬 글만 읽는 지점은 `set (<n> lines)`나 `(not set)`이다.
- 지점마다 그 기준 소비자가 읽는 프로젝트 파일을 읽는다. `grade-gates`·`live-gate`·`premise`는 발주문 검사처럼 main worktree의 파일을, 나머지는 그 worktree의 파일을, 없으면 main worktree의 파일을 읽는다. 연결된 worktree와 main worktree 둘 다에 파일이 있으면 머리 줄 하나가 그 worktree의 읽기가 고른 파일을 밝힌다(이 worktree의 파일이 옛 이름이면 main worktree의 파일). 고른 파일이 이 worktree의 것이면 main worktree의 파일에서 읽은 줄 끝에 `(read from the main worktree)`가 붙는다.
- 수와 참/거짓은 값 그대로 보이고, `project-off`는 이 저장소에서 꺼진 장치만 보인다. 경로·명령·자유 글이 올 수 있는 지점은 그 지점이 읽는 절을 읽기가 받아들이는 대로 센 줄 수 `set (<n> lines)`만 보이므로(`worker-rules`는 울타리 안 줄을 넣고 사용자 층의 `project: off`를 뺀다) 표에는 홈 경로와 다른 프로젝트의 경로가 실리지 않는다. `second-judgment`와 `lanes`는 그 명령이 출력하는 레인 타입 이름을 보인다.
- `points`는 메인 세션의 명령이다. 읽기 훅이 서브에이전트에게 허용하는 엔진 명령 목록에 들어 있지 않다.

- 핸드오프 지점 4개와 사이클 지점 14개는 스킬 문서를 읽는 모델이 적용한다. 코드는 그 내용을 검사하지 않는다. 예외는 엔진이 읽는다: `lane-ledger`, `review-rounds`의 `rounds:` 줄(프로젝트 층은 낮추기만 한다)과 사용자 층의 저장소 하나를 위한 줄(「검토 회차」 참고), `dispatch-check`의 `command:` 줄(모든 층의 명령을 실행한다. 「발주문 검사」 참고). `values`의 크기 상한은 검사기에 닿지 않는다. `check_handoff.py`는 24 KiB 고정값을 넘을 때 경고한다.
- `lean-limits` 값은 기준을 기본값의 4배까지만 올린다. 예: `read_lines` 1600, `return_lines` 120, `return_chars` 10000, `peer_return_lines` 20, `task_rows` 48. `lane_*` 값이 10줄이나 1,000자보다 작으면 그 값으로 올려 쓴다.
- 더 큰 값은 상한으로 잘라 쓴다. `/devenv:doctor`는 표의 마지막 칸에 있는 일곱 한도의 잘리거나 잘못된 값을 `rules-limits` 줄에 WARN으로 보고한다. 그 줄은 `peer_*`, `lane_*`, `task_rows` 값을 보지 않는다. 잘리거나 잘못된 `task_rows` 값은 훅도 알리지 않아 어디에도 보고되지 않는다.
- 상한을 두는 이유: lean 모드가 켜져 있어도 모델이 규칙 파일을 쓸 수 있다. 상한이 없으면 값 하나로 기준이 꺼진다.

둘째 판정 레인을 한 자리에 모으면 다음과 같다(라우팅 규칙이 에이전트 타입을 적고, 프로젝트는 아래처럼 하나를 고른다).
- 자리: 프로젝트 층 파일 `<저장소>/.claude/devenv.local.md`의 절 하나, 줄 하나. 사용자가 직접 쓴다.
  ```
  ## second-judgment
  lane: judge-med
  ```
- 값: 엔진 기본값 `judge-xhigh`는 opus로 extra-high effort에서 돈다. `judge-med`는 medium effort, `judge-unit-max`는 기본값과 같은 extra-high effort에서 돌고, 둘 다 기본값과 다른 모델, 곧 묶음 정의 파일(`agents/judge-med.md`·`agents/judge-unit-max.md`)이 고정한 모델로 돈다. 그래서 `judge-unit-max`와 기본값의 차이는 모델뿐이다. `cross-critic`은 바깥 검토 도구(Codex)다. Agent 호출이 아니라 교차 검증 실행기가 돌린다(아래).
- 절이나 프로젝트 파일이 없으면 엔진 기본값이 돈다. 사용자 층 `~/.claude/devenv.local.md`의 같은 절은 읽지 않고 경고만 한다.
- 목록에 없는 값·둘째 `lane:` 줄·다른 키·절처럼 보이지만 맞지 않는 제목·읽을 수 없는 파일은 둘째 판정을 멈춘다(종료 3). 기본값으로 가지 않는다.
- Agent 게이트는 레인이 아닌 타입의 둘째 판정을 거부하고(「Agent 게이트」 참고), 세션은 이 절을 고치지 않는다. 레인의 모델을 쓸 수 없으면 메인 세션이 그 사실과 설정을 바꾸는 방법을 보이고 멈춘다. 사용자가 `lane: judge-xhigh`로 바꾸거나 절을 지우면 엔진 기본값이 돈다.

바깥 검토 도구로 도는 둘째 판정(`lane: cross-critic`):
- Agent 게이트는 이 프로젝트의 둘째 판정 호출을 타입과 관계없이 모두 거부하고, 실행기와 그 영역, `review record`, 아래 두 검사를 알려 주는 고정 문장을 붙이며, 회차를 예약하지 않는다.
- 명령 하나가 준비하고 부른다: `cross_verify_run.py judge <발주문> [--also <경로>] [--leave-out <경로>] [--round <n>] [--model <m>] [--effort <e>] [--dry-run]`. 회차마다 한 번이고, 호출이 몇 분 걸리므로 메인 세션이 배경으로 돌린다. 이름, 회차(기록된 회차 수 + 1), 작업 트리, 두 커밋은 봉인된 발주문과 회차 장부와 git에서 읽고, 모델과 노력은 `cross_critic.py get`이 낸 줄에서 읽는다(인자가 이긴다).
  - 사람은 짧은 파일 `<verdict folder>/.xv/<name>-judge-ask.md` 하나만 쓴다: 단위의 뜻, 정해진 한계(없으면 `- none`), 그 단위만의 물음(셋까지이고 넷째부터 거부한다). 처음 돌리면 틀을 쓰고 멈추며, `<<...>>` 자리가 남아 있어도 멈춘다. 모든 회차가 같은 파일을 읽는다. 고정된 물음, 등급, 답의 형식은 엔진에 있다.
  - 보내는 것은 판정 글(brief), 단위가 스스로 바꾼 것의 patch, 바뀐 코드와 시험의 끝 커밋 전문이다. 바뀐 문서는 patch로만 가고, 프로젝트의 기록 폴더는 보내지 않는다. `--also`는 그 커밋의 파일을 더하고, `--leave-out`은 바뀐 파일을 patch에서도 빼고 글이 그 이름을 적는다. 시도의 파일은 `.xv/<name>-judge-files/<해시>/`에, 2회차부터는 `.xv/<name>-judge-r<N>-files/<해시>/`에 남는다. 해시는 내용의 해시라 뒤의 시도가 앞의 파일을 건드리지 않는다.
  - 그 바이트를 모두 훑어 홈 폴더 경로(도구가 폴더 이름으로 쓰는, `/`를 `-`로 바꾼 모양도), git 사용자 이름(낱말 단위), git 사용자 이메일(이 셋은 대소문자를 가리지 않는다), 비밀 형태, 개인 열쇠 블록, UTF-8 글이 아닌 바이트를 찾는다. 줄마다 글 앞에 붙은 표시를 뗀 글로 한 번 더 훑으므로, 지운 줄의 `-`나 들여쓰기나 인용 표시 뒤에 있는 비밀도 찾는다. 하나라도 나오거나, git 설정을 읽지 못하거나, 한도를 읽지 못하거나 한도가 없거나, 훑은 뒤 파일이 바뀌었으면 아무것도 보내지 않는다. 거부는 파일과 종류와 다음 일을 대고 값은 대지 않는다. git 이름이나 이메일이 설정되지 않은 것은 알리기만 한다. 다른 프로젝트의 이름, 사용자의 말, 세션 id는 훑기가 모르므로 짧은 파일에 쓰지 않는다.
  - 레인이 다른 프로젝트, codex가 아닌 `## cross-critic` 답, 봉인이 없는 발주, `review record`가 받지 않을 회차, 커밋하지 않은 변경, 빈 변경(프로젝트의 기록은 치지 않는다), 두 트리를 바꾼 단위도 거부하고, git 명령이 실패해도 거부한다. 준비하지 못하는 것에는 아래의 세 명령을 댄다.
  - 2회차부터는 확인 회차다. 앞 회차의 H 줄이 고정된 지적이 되고, 앞 회차가 판정한 커밋부터의 수정 patch를 단위 전체의 patch와 함께 보낸다. 그 커밋은 실행기 원장에서 완료된 호출의 `stage-open` 줄에서 읽는다. 손으로 연 줄에는 커밋이 없으므로 다음 회차도 손으로 부른다. 그 사이에 통합 브랜치를 합쳐 들어온 것은 수정 patch에서 빼고, 가르지 못하면 섞였다고 글에 적는다.
  - 출력은 `next:` 줄과 실행기의 결과 줄로 끝난다. 답이 완료되면 `next:`는 인자까지 채운 `review record` 명령이다. 상대가 작업 폴더 밖 파일을 읽었거나 events 파일이 없거나 비었거나 깨졌으면 `next:`는 그것을 사용자에게 보이라고 한다. 확인 회차의 답이 고정된 지적을 닫혔다고 하지도 않고 그 H 줄도 없을 때도 같다. 그 앞에 답의 자리, 답하지 않은 물음, 판단하지 못한 명령의 수가 나온다. 답이 이미 있는 회차는 다시 부르지 않는다. `--dry-run`은 파일의 이름과 크기와 판정 글 전문을 찍을 뿐, 아무것도 쓰지 않고 부르지 않는다.
- 손으로 부르거나 `judge`가 준비하지 못하는 단위에는 아래 두 항을 따른다.
- 메인 세션은 회차마다 교차 검증 실행기 `cross_verify_run.py`의 1단계를 한 번 돌린다. `--area`는 `<verdict folder>/.xv`(`.xv` 폴더가 없으면 먼저 만든다. 실행기는 없는 `--area` 폴더를 받지 않는다), `--name`은 `<name>-judge`(N회차는 `<name>-judge-r<N>`)다. `--model`과 `--effort`는 `cross_critic.py get`이 낸 줄의 값이다. 그다음 `review record <dir> <name>-judge-verdict.md`(N회차는 `<name>-judge-verdict.r<N>.md`)를 돌린다. 실행기 파일은 그 점 폴더에 남고, 종결 검사는 점 폴더를 도구 상태로 보고 건너뛰므로 발주 영역 폴더에 서지 않는다.
- `call` 전에 그 호출의 작업 폴더에 있는 모든 파일에서 홈 폴더 경로, git 사용자 이름, git 사용자 이메일, 비밀 형태를 찾고, 하나라도 나오면 아무것도 보내지 않는다. `record` 전에 completed 시도의 events 파일을 읽고, 작업 폴더 밖 파일을 읽었으면 기록하지 않는다. /devenv:cross-verify가 호출 둘레에서 하는 두 검사와 같다.
- `review record`는 `.xv`의 실행기 원장 `<stem>-xv-ledger.jsonl`에 1단계가 completed인 attempt-end 줄이 꼭 하나 있고, 판정문 파일의 sha256이 그 줄의 `answer_sha256`과 같을 때만 기록한다. 믿음의 닻은 원장 하나다. 한 이름에 완료된 답은 하나다. 둘인 원장은 거부하고 사용자에게 보이므로 H가 있는 답을 다시 뽑을 수 없다. 판정문 파일의 회차(`.r`이 없으면 1)는 그 키에 기록된 회차 수 + 1이어야 하므로 회차를 건너뛸 수 없고, 그 회차는 Agent 게이트가 판정 레인 호출 전에 하는 것과 같은 상한·면제·구조 검토 판정을 지난다. 같은 바이트를 다시 기록하면 `already recorded`로 남는다. 판정문 파일이 아직 없으면 실행기 출력 `<stem>-xv-codex-1.md`를 판정문 파일로 복사한 뒤 기록하되, 그 바이트도 같은 해시 확인을 지나야 한다(손으로 고친 출력은 거부한다). 이 확인은 Agent 게이트가 켜져 있든 꺼져 있든 모든 회차에 돌고, 어긋나면 거부하고 아무것도 쓰지 않는다. 판정문의 첫 줄은 `pass` 또는 `needs changes`이고, 개수는 둘째 줄 `H n · M n · L n`에서 읽는다.
- 실행기는 소문자·숫자·하이픈으로 된 이름만 받는다. 그래서 `cross-critic`을 쓰는 프로젝트의 단위 이름은 소문자·숫자·하이픈이고, `review record`는 다른 이름을 그 형식을 알려 주며 거부한다.
- 증거 가드는 어느 세션이든 `*-xv-ledger.jsonl` 파일의 Write·Edit·Bash 쓰기를 거부한다(「증거 보호」 참고). 이 파일은 실행기만 쓴다. 단계 출력은 지키지 않으므로 스킬이 받아들이지 않은 출력의 이름 바꾸기는 지금처럼 된다.
- 실행기가 답을 내지 못하면 엔진은 다른 레인으로 떨어지지 않는다. 메인 세션은 둘째 판정을 돌리지 않고 사용자에게 알린다. 사용자가 `lane:` 줄을 바꾸거나 절을 지우면 엔진 기본으로 돌아간다.

`project-off`도 `doctor-settings`처럼 사용자 층에서만 읽는다(「project-off」 참고).

`doctor-settings` 절에는 doctor가 찾을 settings 키 이름을 적는다(`/devenv:doctor`의 `settings-names` 줄). 이 절은 사용자 층에서만 읽는다. 프로젝트 파일에 두면 아래 경고가 나온다. 아래 형식으로 적는다.

- 목록 줄 하나에 점으로 이은 settings 키 이름 하나를 적고, 파일 이름은 붙이지 않는다. 예: `- enabledPlugins.devenv@devenv`.
- doctor는 `settings.json`과 `settings.local.json`을 합쳐 찾는다. 키 자체에 점이 든 이름도 찾는다. 예: `extraKnownMarketplaces.my.market`.
- 형식이 다른 목록 줄은 건너뛰고, `settings-names` 줄이 그 줄 수를 경고한다.

목록 밖의 `## ` 절이 있으면 `WARNING: rules file section outside override points: <제목>`을 낸다. 그 절은 적용되지 않는다. 경고는 종료 코드를 바꾸지 않는다.

#### 역할 레인
등급 절차의 역할마다 어느 에이전트 타입을 쓸지는 한 자리에서 읽는다. `dispatch plan`과 메인 세션이 같은 값을 읽는다.
- 엔진 기본표는 기본 묶음의 파일 `scripts/devenv_lanes.txt`이고, tier 에이전트 정의와 함께(`delegation` 묶음) `~/.claude` 아래에 놓인다. 엔진은 놓인 파일을 읽고, 놓인 것이 없으면 묶음 안의 원본을 읽는다. 값은 라우팅 규칙이 적은 것과 같고, 타입 이름은 묶음 안에만 적는다.
- 키는 역할 `implement`·`review`·`goal-review`·`plan` 가운데 하나이고, 등급 1~4를 붙일 수 있다(예: `implement@4`). 한 등급에서는 그 등급을 붙인 키가 붙이지 않은 키를 이긴다. 등급 없는 프로젝트 키는 기본표의 등급 키를 덮지 않는다. 그 등급을 바꾸려면 `<role>@<grade>`를 적는다. 둘째 판정은 키가 아니고(`## second-judgment`가 정한다), 메인 세션 자신의 설계 단계도 키가 아니다.
- 프로젝트는 프로젝트 층 파일 `<저장소>/.claude/devenv.local.md`에서 키를 덮는다. 적은 키만 바뀐다.
  ```
  ## lanes
  implement@4: <type name>
  review: <type name>
  ```
  정의가 model과 effort를 둘 다 고정한 타입만 받는다. Agent 게이트와 같은 규칙이고, model이든 effort든 `inherit`는 고정이 아니다. `#`가 하나인 줄은 주석이다. 다만 `#` 뒤의 글이 낱말 `lanes` 하나뿐인 줄(대소문자 무시, 끝의 `:` 하나 허용)은 주석이 아니다. `#`가 둘 이상이고 제목이 `lane`으로 시작하는 줄은 절 머리로 읽는다. `## lanes`(`: ` 뒤 제목 허용)가 아니면 멈추고, `## lane-ledger` 같은 다른 덮어쓰기 지점의 머리만 뺀다. 닫힌 목록은 없어서 프로젝트가 만든 타입도 쓸 수 있고, 엔진 기본보다 낮은 tier를 골라도 막지 않는다. 사용자 층의 같은 절은 읽지 않고 경고만 한다.
- `<python> ~/.claude/scripts/devenv_engine.py lanes-for <toplevel> [--grade <n>]`은 역할마다 한 줄 `<key>: <type> · <model> · <effort> · <default|project>`를 낸다. 키는 그 값을 정한 키다. 다음은 파일과 줄을 적은 stderr 한 줄 `lanes-for: <reason>`과 함께 종료 3으로 멈추고, 기본값으로 가지 않는다: 모르는 역할 키나 등급, 정의가 없는 타입(기본표의 것도 포함: `delegation` 묶음을 고르지 않았거나, 놓인 기본표가 엔진보다 낡아 역할이 빠진 경우), model과 effort를 둘 다 고정하지 않았거나 빈칸이나 `·`가 든 값을 고정한 타입, 같은 키 두 줄, 빈 줄이나 `#` 주석이 아닌 다른 줄, 둘째 판정 키, 절 머리 `## lanes`처럼 보이기만 하는 줄(위), 절에서 열고 닫지 않은 코드 펜스, 예전 파일 이름의 절, 읽을 수 없는 파일, 자리를 확인할 수 없는 놓인 기본표. 1~4 밖의 등급과 `~`를 펼 수 없는 경로는 사용법 오류다(종료 2).
- 놓인 기본표가 낡았는지는 등급 없는 역할 넷이 있는지만으로 본다.
- Agent 게이트는 아직 호출의 타입을 발주문의 역할 줄과 견주지 않는다.

### 프로젝트 파일을 git 밖에 두기
프로젝트 규칙 파일은 코드에 관한 사실이 아니라 한 사람이 그 저장소에서 일하는 방식을 적는다. 그래서 git 밖에 둔다. `.gitignore`에 `.claude/devenv.local.md`를 넣는다. 모든 클론에 필요한 저장소 자신의 사실, 곧 기록 자리와 게이트 경로는 대신 추적 프로젝트 파일 `.claude/devenv.md`에 둘 수 있다(「규칙 층」 참고). `/devenv:doctor init-project`는 모든 지점을 예시 제목으로 담은 파일을 만든다. git이 아직 그 파일을 무시하지 않으면 `.gitignore` 줄을 출력하고, 이어서 `points` 표를 출력한다(「프로젝트의 모든 지점을 한 표로」 참고). 파일이 무시되지 않는 동안 doctor의 `rules-ignored` 줄이 경고한다.

### 무엇은 적으면 안 되는가
- **엔진 규칙의 재진술.** 스킬 문서가 이미 정한 내용을 다시 적지 않는다. 엔진이 바뀔 때 두 곳이 어긋난다.
- **이력과 날짜.** 언제 왜 바뀌었는지는 커밋 메시지에 남긴다.
- **민감값.** 토큰·비밀번호·환경 변수의 값을 적지 않는다. 이름만 적는다.
- **목록 밖의 절(프로젝트 층).** 목록의 식별자가 아닌 절은 적용되지 않는다.

### 프로젝트 경로
`## paths` 절은 프로젝트가 개선 작업 파일을 두는 곳을 정한다. 도구는 경로를 코드에 박지 않고 이 절에서 읽는다. 두 층 모두 이 절을 둘 수 있고 프로젝트 층이 이긴다. 프로젝트 층의 절은 추적 프로젝트 파일 `.claude/devenv.md`에 대신 둘 수 있다(「규칙 층」 참고).

| 키 | 엔진 기본값 | 가리키는 것 |
|---|---|---|
| `improve_root` | `.improve` | 개선 규칙·게이트 도구·계획을 두는 폴더. git 밖에 둔다 |
| `artifacts_root` | `scratch` | 다시 만들 수 있는 파일: 로그·증거 |
| `records_root` | `.claude/reports` | 영역마다 폴더 하나로 두는 보고서·등록부. 기본값은 git이 추적하고, 층이 `.improve`처럼 무시되는 폴더로 바꿀 수 있다 |

- 프로젝트가 스스로 정하는 파일은 프로젝트가 자기 층에 키를 더해 적는다. 예: `ledger: .improve/state/ledger.tsv`, `backlog: docs/backlog.tsv`. 이 이름은 예시일 뿐이고 엔진은 이 이름을 모르며 기본값도 두지 않는다.
- 키 이름은 영문 소문자로 시작하고 영문 소문자·숫자·`_`로 이루어지며 40자를 넘지 않는다. 다른 이름은 경고하고 건너뛴다. 엔진이 모르는 키는 경고하지 않는다.
- 값은 프로젝트 toplevel 기준 상대 경로를 그대로 적는다. 값이 다른 키를 가리키지 않는다.
- 잘못된 값은 아래 층 값을 유지하고 경고한다. 빈 값·`/`나 `~`로 시작하는 값·`..`이 든 값이 잘못된 값이다.
- `improve_root`와 `artifacts_root`는 `.git`·`.claude`이거나 그 안의 폴더일 수 없다. git 자체 폴더와 Claude Code 폴더에는 작업 파일을 두지 않는다. 기본 모드는 경고하고 `--strict`는 exit 3으로 멈춘다. 프로젝트 자기 키는 이렇게 판정하지 않는다.
- `records_root`는 `.claude` 안에 둘 수 있다(기본값이 그 안이다). `.git`이거나 그 안이면 안 된다. `.claude` 자체여도 안 된다. `.claude` 바로 아래에서 Claude Code가 읽거나 관리하는 폴더(`agents`·`commands`·`skills`·`rules`·`hooks`·`output-styles`·`agent-memory`·`agent-memory-local`·`worktrees`·`workflows`·`routines`·`plugins`·`checkpoints`·`mailbox`)이거나 그 안이어도 안 된다. `artifacts_root`와 겹치거나 `<improve_root>/state`이거나 그 안이어도 안 된다. 이름은 대소문자를 가리지 않고 비교한다.
- `records_root`의 문제가 `--strict`를 멈추는 호출은 `--key records_root`가 있는 호출과 `--key`가 없는 호출뿐이다. `--key improve_root` 호출은 멈추지 않으므로 Agent 게이트가 계속 돈다.
- 사용자 층에 `records_root`를 적으면 그 층을 읽는 모든 프로젝트의 기록 자리가 옮겨 간다.
- 프로젝트 층에 엔진 기본값과 같은 값을 적으면 아무것도 적지 않았을 때와 같은 경로가 나온다.
- 옛 이름 `handoff-rules.local.md` 파일의 `## paths`는 적용되지 않는다.

경로는 플러그인 스크립트 `scripts/rules_layer.py`로 구한다. 설치 때 지정한 인터프리터로 실행한다.

```
rules_layer.py paths <dir> [--key <key> | --json] [--relative] [--strict] [--require <key>,<key>...] [--main-worktree] [--home <dir>]
```

| 인자 | 하는 일 |
|---|---|
| (없음) | `toplevel: <경로>`를 출력한다. git 밖이면 뒤에 ` (not a git repository)`를 붙인다. 이어서 엔진 키 3개와 층이 적은 키마다 `<key>: <절대 경로> (<층>)`를 출력한다 |
| `--key <key>` | 그 키의 절대 경로만 출력한다 |
| `--relative` | 위 두 형식에서 절대 경로 대신 루트 상대 값을 출력한다 |
| `--json` | 한 번에 전부 출력한다: `toplevel`·`git`·`main_worktree`·`linked_worktree`·`keys`(각각 `value`·`path`·`layer`)·`warnings`. `--key`·`--relative`와 함께 쓰지 않는다 |
| `--strict` | 묻는 범위의 문제를 멈춤(exit 3)으로 바꾼다. 대상은 잘못된 값, 틀리거나 중복된 키 이름, `key: value`가 아닌 줄, 읽을 수 없는 층 파일, 옛 이름 파일의 `## paths`, `improve_root`와 `artifacts_root`의 겹침, 둘 가운데 하나가 `.git`·`.claude`이거나 그 안인 경우다. 허용되지 않는 `records_root`도 문제다(위 참고). `--key`가 있으면 그 키만 판정하되, 파일 단위 문제는 언제나 세고 `improve_root`와 `artifacts_root`의 겹침도 언제나 센다. git 밖은 허용하고 표시만 한다 |
| `--require <keys>` | 나열한 키를 사용자 층이나 프로젝트 층이 정해야 한다. 엔진 기본값이나 값 없음이면 exit 3이다 |
| `--main-worktree` | 연결된 worktree에서 불러도 기준 폴더와 프로젝트 규칙 파일을 모두 main worktree의 것으로 쓴다. git 밖에서 `--strict`와 함께면 exit 3이다 |
| `--home <dir>` | 사용자 층의 홈 폴더를 바꾼다. `HOME`을 바꿀 수 없는 호출자용이고, 시험은 `HOME`을 바꾼다. 환경 변수로는 층을 바꿀 수 없다 |

| 종료 코드 | 뜻 |
|---|---|
| 0 | 끝남 |
| 1 | `--key`의 키를 어느 층도 정하지 않음 |
| 2 | 사용법 오류(모르는 인자, 틀린 키 이름, 없는 폴더) |
| 3 | `--strict`·`--require`·git 밖 `--strict --main-worktree`의 설정 오류. stderr에 층·파일·키를 적은 1줄을 내고 표준 출력은 비운다 |

- 기본 모드에서는 문제를 stderr 경고로만 내고, 잘못된 값은 아래 층 값을 유지한다. 텍스트 형식은 그대로 두어 기존 호출자가 깨지지 않는다. 루트 상대 값은 `--relative`와 `--json`이 낸다.
- `--json` 예:

```json
{
 "toplevel": "/work/project-x/repo",
 "git": true,
 "main_worktree": "/work/project-x/repo",
 "linked_worktree": false,
 "keys": {
  "improve_root": {
   "value": ".improve",
   "path": "/work/project-x/repo/.improve",
   "layer": "project"
  },
  "artifacts_root": {
   "value": "scratch",
   "path": "/work/project-x/repo/scratch",
   "layer": "engine"
  },
  "records_root": {
   "value": ".claude/reports",
   "path": "/work/project-x/repo/.claude/reports",
   "layer": "engine"
  },
  "ledger": {
   "value": ".improve/state/ledger.tsv",
   "path": "/work/project-x/repo/.improve/state/ledger.tsv",
   "layer": "project"
  }
 },
 "warnings": []
}
```
- toplevel은 `<dir>`의 git toplevel이고, git 밖이면 `<dir>` 자체다. 연결된 worktree는 자기 toplevel을 쓰고 프로젝트 파일은 다른 명령과 같은 순서로 찾는다.

doctor 줄 두 개가 결과를 검사한다.

- `work-paths`는 잘못된 키 이름과 값을 경고한다. `improve_root` 폴더가 있는데 git이 무시하지 않을 때도 경고한다. 기본값 `records_root` 폴더가 있는데 git이 무시할 때도 경고한다. 층이 적은 `records_root`는 판정하지 않는다.
- `project-hook-scripts`는 프로젝트 `.claude/settings.json`·`.claude/settings.local.json` 훅 명령의 스크립트 경로가 없으면 경고한다. 폴더를 옮긴 훅은 메시지 없이 멈추고, 이 줄이 그것을 드러낸다.

### 기록 등록부
영역마다 보고서와 기록 파일 두 개를 `<records_root>/<area>/`에 둔다. 두 파일은 보고서 등록부 `_registry.md`와 기술 부채 파일 `_tech-debt.md`다. 엔진 스크립트 `scripts/records.py`가 두 파일을 쓰므로 시각과 번호 규칙이 한 곳에 있다. 진입 명령 `records`로 부른다.

```
<python> ~/.claude/scripts/devenv_engine.py records <command> <dir> <area> [arguments...]
```

| 명령 | 하는 일 |
|---|---|
| `init <dir> <area> [--append-gitattributes]` | 영역 폴더와 빈 한 쌍을 만든다. 있는 파일은 덮어쓰지 않는다. 아래 `merge=union` 줄을 보여 주고, 플래그가 있으면 빠진 줄을 덧붙인다 |
| `add <dir> <area> <report> <status> <summary>` | 지역 시각을 넣은 등록부 행 하나를 덧붙인다. `<status>`는 `Active`·`Completed`·`Superseded` 가운데 하나다. 이 영역에 봉인된 발주의 `Completed` 행은 `dispatch close`가 종결 표지를 쓰기 전까지 거부한다(exit 6). 그 뒤에 다시 종결해 통과하지 못한 동안에도 거부한다. 버린 발주면 계속 거부한다(그 행은 `Superseded`). 이 영역 발주의 `Completed`·`Superseded` 행 뒤에는, 해당하는 부채가 있으면 `next:` 줄 하나가 따른다. 발주문이 이름한 열린 부채와 영향이 high인 열린 부채의 번호를 대고, 닫는 `resolve` 명령을 붙인다. 행과 종료 코드는 같고, 부채 파일을 못 읽어도 그렇다(그 줄이 그렇게 말한다) |
| `debt <dir> <area> <text> --impact <text> --source <text>` | 다음 번호의 열린 기술 부채 줄을 `## Resolved` 위에 넣는다 |
| `resolve <dir> <area> <TD-NNN> <note>` | 열린 번호의 닫힌 줄을 Resolved 절 끝에 넣는다 |
| `check <dir> <area> [--row <report>]` | 아무것도 쓰지 않는다. 영역 폴더와 두 파일이 있으면 exit 0, 없으면 5다. `--row`면 그 보고서 행이 없을 때 6이다 |
| `units <dir> <area> [--last <n>]` | 아무것도 쓰지 않는다. 영역의 닫힌 구현 발주마다 한 줄을 낸다(기본은 마지막 20개, 오래된 것부터). 봉인된 등급, 병합 기록에 든 파일의 등급(`same`·`over`·`under`·`lowered`, 병합 기록이 없거나 `## grade-gates` 줄이 틀렸으면 `unknown`), 첫 봉인부터 첫 종결까지의 시간(기다린 시간 포함), 검토 회차마다의 H, 검수와 둘째 판정의 마지막 회차에 남은 M과 L을 보인다. 이어서 모든 단위를 센 등급별 한 줄(H가 나온 단위 수 포함)과 싣지 않은 발주의 수(버림·종결 되돌림·못 읽음)를 낸다. 장부를 못 읽거나 영역 폴더가 없는 트리에서는 exit 5다 |

- 등록부 행은 `| <report> | <status> <YYYY-MM-DD HH:MM> | <summary> |`이다. 보고서의 가장 늦은 행이 그 상태다. 그래서 지금 시각이 같은 보고서 행의 시각보다 이르거나 같으면 `add`가 거부한다(exit 6). 같은 분의 둘째 상태는 다음 분에 쓴다.
- 발주 자신의 등록부 행은 `dispatch close` 뒤에 쓴다. 종결 행에 발주 자신의 이름으로 등록부 행을 세는 행을 두지 않는다.
- `add`의 Completed 검사는 main worktree의 봉인을 읽는다. 등록부 파일을 직접 고쳐 쓴 행은 거부하지 못하고, `dispatch audit`이 나열한다. 한계: 이미 적힌 Completed 행은 그 발주의 종결이 뒤에 통과하지 못해도 그대로 남고, `dispatch audit`에도 나오지 않는다.
- 기술 부채 줄은 `- [ ] **TD-NNN**: <text>`, em dash (U+2014), `Impact: <text> · Source: <text> · Created: <date>` 순서다. 번호는 파일 안 가장 큰 `TD-` 번호에 1을 더한 값이다. 연결된 worktree에서는 번호 대신 `TD-NEW`를 쓴다. 두 브랜치가 같은 번호를 가져가지 않게 하려는 것이다.
- 남은 지적은 실제로 돌다가 본 것이거나 데이터 유실·보안·게이트가 잘못 열리는 것인데 이 단위에서 고치지 않으면 부채 파일로 옮기고(판정문 하나에 한 줄), 고친 것·앞 회차의 되풀이·글과 시험의 다듬기·한 번도 일어나지 않은 지어낸 입력은 판정문에만 둔다.
- 빈칸이나 줄바꿈이 든 칸은 exit 2다. 등록부 칸의 `|`도 exit 2다.
- 영역 이름은 소문자로 시작하고 소문자·숫자·`_`·`-`로 이뤄진다. 영역 폴더가 `<improve_root>/state`와 겹치면 exit 2다. 그 폴더에 검토 회차 장부가 있다.
- 도구는 쓰기 전에 링크를 따라가 본다. 영역 폴더와 각 파일은 프로젝트 toplevel 안, `.git` 밖이어야 한다(exit 3). 연결된 worktree의 기록은 그 worktree의 toplevel에 쌓인다.
- 쓰는 쪽은 파일 잠금을 잡고, 잠근 파일이 아직 그 경로의 파일인지 확인한다. 기술 부채 파일은 임시 파일을 거쳐 바꿔 쓴다. 두 세션이 동시에 써도 줄을 잃지 않는다.
- 쓸 때마다 `wrote: <path> (tracked | ignored | not in git)`를 찍는다. `tracked`는 git이 무시하지 않는다는 뜻이다. 도구는 기록이 간 곳을 보여 주기만 하고 쓰기를 막지 않는다.
- 시각은 이 PC의 지역 시각이다. 시간대가 다른 PC에서 쓴 행끼리는 시각 비교가 맞지 않는다.
- 종료 코드: 0 완료, 1 `--append-gitattributes` 뒤에도 git이 `union`을 보고하지 않음, 2 사용법, 3 설정(`records_root`, 프로젝트 밖을 가리키는 링크), 5 파일이 없거나 읽을 수 없음·기록 파일이 링크임·`## Resolved` 머리글 없음, 6 거부.

두 브랜치가 같은 두 파일에 줄을 덧붙이므로 git은 `merge=union`으로 합친다. 기본 `records_root`라면 `init`은 프로젝트 `.gitattributes`에 넣을 아래 줄을 보여 준다.

```
.claude/reports/*/_registry.md merge=union
.claude/reports/*/_tech-debt.md merge=union
```

- git이 기록 폴더를 무시하면 `init`은 대신 `gitattributes: not applicable (ignored by git)`을 찍는다.
- `records_root`에 공백이나 `# ! \ * ? [` 가운데 하나가 있으면 이 줄이 다른 경로와 맞는다. 그때 `init`은 덧붙이지 않고 이유를 찍는다.

### worktree를 합칠 때 기록 옮기기
git이 `records_root`를 무시하면 연결된 worktree의 기록은 그 worktree에 남는다. `git merge`는 이 기록을 나르지 않는다. 엔진 스크립트 `scripts/records_move.py`가 브랜치를 합친 뒤 기록을 main worktree로 복사한다. 합치지 않은 브랜치의 기록은 worktree에 남고, worktree를 지울 때 함께 사라진다. 진입 명령은 아니다. main worktree에서 엔진의 Python으로 부른다.

```
<python> <engine>/scripts/records_move.py check <worktree>
<python> <engine>/scripts/records_move.py apply <worktree>
```

worktree 브랜치를 통합 브랜치에 합칠 때는 아래 순서를 따른다.

1. 두 worktree에서 `git status`와 `git branch -vv`를 돌린다.
2. `records_move.py check <worktree>`를 돌린다. exit 0일 때만 다음으로 간다. 5(충돌)나 3(설정)이면 합치지 않고 멈춘다.
3. `git merge --no-ff --no-edit <branch>`를 돌린다. 충돌이면 `git merge --abort`를 돌리고 멈춘다. 기록은 worktree에 그대로 남는다.
4. `records_move.py apply <worktree>`를 돌린다. exit 1이면 원인을 고치고 같은 명령을 다시 돌린다. exit 6이면 멈추고 이유 줄을 보고한다.
5. 전체 시험을 돌린다. 실패하면 다음 발주 전에 병합을 되돌린다.
6. worktree 삭제는 사용자가 확인하는 별도 단계다.

- `check`는 계획을 항목마다 한 줄로 찍고 아무것도 쓰지 않는다. 줄은 `copy`·`skip`·`append <area>/_registry.md <n> rows`·`number <area>/_tech-debt.md TD-NEW -> TD-031`·`add`·`conflict`·`stale`로 시작한다.
- `apply`는 브랜치가 합쳐졌을 때만 쓴다. 합쳐짐의 조건은 네 가지다. worktree에 커밋하지 않은 파일과 추적 밖 파일이 없어야 한다. main worktree에 진행 중인 합치기가 없어야 한다. main 브랜치의 first-parent 줄에 worktree HEAD를 둘째 부모로 둔 `--no-ff` 합친 커밋이 있어야 한다. 브랜치나 worktree의 reflog가 그 합치기 안의 자기 커밋을 가리켜야 한다. 자기 커밋으로 세는 항목은 `commit`·`revert`·fast-forward가 아닌 `cherry-pick`·`rebase`와 `pull --rebase`의 pick이다. fast-forward·squash·cherry-pick·main 브랜치 위 rebase, 자기 커밋이 없는 브랜치, detached HEAD, 합친 뒤 더 나아간 커밋은 exit 6이다.
- 복사는 덮어쓰지 않는다. main worktree에 없는 파일은 복사하고, 바이트가 같은 파일은 건너뛴다. 이 브랜치에서 전에 복사했고 main worktree에서만 바뀐 파일도 건너뛴다. 전에 복사한 뒤 main worktree에서 지우거나 archive로 옮긴 파일도 건너뛰고 되살리지 않는다. 그 밖의 차이는 충돌이고, 그때 `apply`는 아무것도 쓰지 않는다.
- main 등록부에 없는 등록부 행은 끝에 덧붙인다. 열린 `TD-NEW` 줄은 main 파일의 다음 번호를 받아 `## Resolved` 위에 들어간다. main worktree에 없는 영역은 한 쌍과 함께 복사한다. 그 영역의 열린 `TD-NEW` 줄은 그 파일의 가장 큰 TD 번호 다음 번호를 받는다. 번호가 없으면 1부터 받는다. 닫힌 `TD-NEW` 줄은 충돌이다. main 파일에 번호와 상태가 같고 글이 다른 줄이 있는 번호 줄도 충돌이다.
- `<improve_root>/state` 폴더는 옮기지 않는다. `records_root` 바로 아래의 다른 폴더는 등록부 한 쌍이 있어야 하고, 이름이 영역 이름(`[a-z][a-z0-9_-]`)이어야 한다. 아니면 exit 3이다. `.DS_Store`와 이 도구·`records.py`의 임시 파일은 `skip <path> (not a record)`로 건너뛴다.
- `records_root`는 main worktree와 worktree 브랜치 양쪽에서 폴더 전체가 무시되어야 한다. main worktree가 일부만 무시하거나(`/.improve/engine/`) 브랜치에 무시 규칙이 없으면 `check`와 `apply`가 exit 3으로 멈춘다.
- 복사한 파일과 바이트가 같아 건너뛴 파일마다 main worktree의 `<improve_root>/state/records-move.tsv`에 한 줄을 더한다. worktree의 파일은 읽기만 한다.
- 쓰기는 `records.py`와 같은 잠금을 잡고 임시 파일을 거친다. 쓰기가 실패해도 main 파일은 그대로이고, 같은 `apply`가 남은 것을 마저 쓴다.
- 종료 코드: 0 완료, 1 읽거나 쓰는 중 OS 오류, 2 사용법이나 연결된 worktree가 아님, 3 설정(전체가 무시되지 않은 `records_root`, 추적된 기록, 빠진 한 쌍, `records_root` 바로 아래 파일, 영역 이름이 아닌 폴더, 링크, 이름 안의 탭·줄바꿈, UTF-8이 아닌 한 쌍, `## Resolved` 없음, 하드 링크 없음), 5 충돌, 6 합쳐지지 않음이나 detached HEAD.
- 한계: 옮김 단위는 worktree다. 그래서 합친 뒤 버린 작업(reset·다른 브랜치로 전환)의 기록도 다음 `apply`가 옮긴다. 버릴 기록은 사용자 확인을 받아 worktree에서 지운 뒤 돌린다. reflog를 복사했거나(`git branch -c`) 손으로 쓴 브랜치는 통과한다. 90일이 지나 만료되었거나 꺼진 reflog, 자체 `GIT_REFLOG_ACTION`을 쓰는 도구의 커밋, 안쪽 합치기로만 들어온 브랜치는 exit 6이다. 합친 커밋을 revert해도 통과한다. TD 줄은 그 줄만 옮기고 이어지는 줄은 옮기지 않는다. 둘째 합치기에서 `TD-NEW` 줄은 main 파일의 번호 매긴 줄이 그대로일 때만 건너뛴다. 그 줄을 고쳤으면 새 번호를 다시 받는다.

### 고정 진입 스크립트
프로젝트 훅에는 `${CLAUDE_PLUGIN_ROOT}`가 없고, 세션이 플러그인을 로드하지 않았을 수도 있다. 그래서 기본 묶음이 고정 경로에 스크립트 하나를 놓고, 프로젝트 훅과 게이트 도구는 그 경로만 부른다.

```
<python> ~/.claude/scripts/devenv_engine.py <command> [arguments...]
```

- `~/.claude/plugins/installed_plugins.json`에서 엔진을 찾는다. `devenv@…` 항목이 하나면 그것을, 여럿이면 user 범위 항목 하나를 쓴다. 플러그인 캐시 폴더는 훑지 않는다.
- 같은 파이썬으로 엔진 스크립트를 실행하고 표준 입력·표준 출력·표준 오류·종료 코드를 그대로 넘긴다.
- 명령은 닫힌 목록이다. 다른 명령은 exit 2다.
  - `paths`: `rules_layer.py paths`
  - `second-judgment`: `rules_layer.py second-judgment`(「프로젝트 층이 덮어쓰는 지점」 참고)
  - `lanes-for`: `rules_layer.py lanes-for`(「역할 레인」 참고)
  - `priority`: `rules_layer.py priority`(「작업 순서」 참고)
  - `points`: `rules_layer.py points`(「프로젝트의 모든 지점을 한 표로」 참고)
  - `exempt-record`·`exempt-check`: `review_exempt.py record`·`check`(「검토 회차 면제」 참고)
  - `agent-def`: `agent_def.py`(「에이전트 정의 조회」 참고)
  - `records`: `records.py`(「기록 등록부」 참고)
  - `lanes`: `lane_ledger.py`(「레인 장부」 참고)
  - `review`: `review_rounds.py`(「검토 회차」 참고)
  - `dispatch`: `dispatch_check.py`(「발주문 검사」 참고)
  - `publish-check`: `publish_check.py`(「공개 push 전 검사」 참고)
  - `next`: `next_step.py`(「발주의 다음 한 걸음」 참고)
  - `pair`: `pair_loop.py`(「두 레인의 고리」 참고)
- 찾는 위치는 `HOME`만 정한다. 시험은 가짜 홈에 가짜 `installed_plugins.json`과 스텁 엔진을 둔다. 시험 전용 인자는 없다.
- 자체 규칙을 담지 않으므로 옛 사본도 설치된 엔진을 실행한다. 놓인 사본이 묶음보다 옛것이면 doctor의 `baseline-drift` 줄이 경고한다.

| 종료 코드 | 뜻 |
|---|---|
| 0~3, 5~8 | 엔진 스크립트의 종료 코드 그대로. 5는 면제 명령·`agent-def`·`records`·`lanes`·`review`가, 6은 면제 명령·`records`·`lanes`·`dispatch`·`publish-check`가, 7은 면제 명령과 `lanes watch`가, 8은 `lanes return`이 낸다 |
| 2 | 그 밖에: 목록 밖 명령, 명령 없음 |
| 4 | 엔진을 찾지 못함: 설치 기록 없음, 설치 기록을 읽을 수 없음, devenv 항목 없음, devenv 항목이 둘 이상, 항목의 `installPath`에 엔진 스크립트 없음, 경로를 확인할 수 없음(이름이 너무 길거나 읽을 수 없는 폴더 같은 OS 오류). stderr 1줄이 어느 경우인지 적는다. OS 오류일 때도 이 줄은 `devenv_engine: engine not found:`로 시작한다 |

### 훅에서 엔진 부르기
고정 진입 스크립트를 부르는 프로젝트 훅과 게이트 도구는 다음 규약을 따른다.

- PreToolUse 훅은 exit 2일 때만 도구 호출을 막는다. 1을 포함한 다른 코드는 호출을 진행시킨다. 그래서 게이트는 명령의 합격 코드가 아닌 모든 종료 코드를 차단으로 바꾼다.
- 게이트 호출에서 4(엔진을 찾지 못함)는 언제나 차단이다. 엔진이 없다고 게이트가 열리면 안 된다.
- `--gate`가 이 일을 대신한다. 진입 스크립트 자신의 오류도 차단으로 친다. `<python> ~/.claude/scripts/devenv_engine.py --gate <command> [arguments...]`는 exit 0을 그대로 두고, 그 밖의 종료 코드는 stderr 1줄 `devenv_engine: --gate: <command> exited N; refused`를 낸 뒤 2로 바꾼다. 엔진 자신의 stderr 줄이 먼저 나오므로 사유가 모델에 닿는다.

| 명령 | 합격 코드 | 게이트가 나머지를 다루는 방법 |
|---|---|---|
| `paths` | 0 | 차단 |
| `second-judgment` | 0 | 차단: 사용법(2), 쓸 수 없는 설정(3) |
| `lanes-for` | 0 | 차단: 사용법(2), 쓸 수 없는 레인(3) |
| `exempt-check` | 0 | 차단: 면제 없음(1), 설정·파일 오류(3·5), 전사(6·7) |
| `exempt-record` | 0 | 차단: 아무것도 쓰지 않았다 |
| `agent-def` | 0 | 차단. 1(정의 없음)을 자기 규칙으로 먼저 판정하려면 `--gate` 없이 부른다 |
| `records` | 0 | 차단: `--append-gitattributes` 뒤에도 `union`이 아님(1), 사용법이나 잘못된 칸(2), 설정이나 프로젝트 밖 링크(3), 파일 없음(5), 거부(6) |
| `lanes` | 0 | 차단: 장부를 쓰지 못함(1), 사용법(2), 세션 id 없음(3), 행이나 레인 없음(5), 맞는 차단 사유 없음이나 `check`가 찾은 문제(6), `watch` 시간 초과(7) |
| `review` | 0 | 차단: 사용법이나 둘째 줄이 없는 판정문(2), 설정(3), 장부 파일(5) |
| `dispatch` | 0 | 차단: 사용법(2), 설정이나 읽을 수 없는 발주문(3), 실패한 검사(6) |
| `publish-check` | 0 | 차단: 사용법(2), 읽을 수 없는 기준이나 금지 낱말 목록(3), 찾은 건(6) |
| `next` | 0 | 차단: 사용법(2), 설정(3). exit 0은 걸음을 읽었다는 뜻이지 발주가 괜찮다는 뜻이 아니다 |
| `pair` | 0 | 차단: 사용법이나 거부(2), 읽거나 쓸 수 없음(5) |
| 모든 명령, 엔진 없음 | - | exit 4: 차단 |

- Stop 훅은 엔진이 없다고 막지 않는다. 막으면 모든 턴 종료가 막힌다. 통과시키고 사유를 사용자에게 보인다. 예: `rc=$?; [ "$rc" -eq 4 ] && echo '{"systemMessage": "devenv engine not found"}'; exit 0`. 여기서는 `--gate`를 쓰지 않는다.
- `--gate`는 상태를 두지 않고 다른 일은 하지 않는다. 다른 합격 코드가 필요한 훅(`agent-def`의 1)은 `--gate` 없이 부르고 종료 코드를 직접 접는다.

### 공개 push 전 검사
`publish-check`는 push가 공개할 내용을 읽는다. 대상은 원격에 아직 없는 커밋·모든 태그·색인이다. 메인 세션은 사용자에게 push 확인을 묻기 전에 이 명령을 부르고, 출력 줄을 그대로 보고한다. 훅은 이 명령을 부르지 않는다.

```
<python> ~/.claude/scripts/devenv_engine.py publish-check --base origin/<branch> --email <address>
```

- `--base`는 원격 ref다. 범위는 현재 폴더 저장소의 `git rev-list <base>..HEAD`다. 기준이 `refs/remotes/` 밖이면 `publish: note base <ref> is not a remote ref` 줄을 낸다.
- `--email`은 공개 커밋과 태그에 쓰는 메일 주소다.
- `--forbidden <py 파일>`은 목록 파일을 toplevel 기준 경로로 가리킨다. 기본값은 `tests/test_docs.py`다.
- `--no-engine-repo`는 P2의 엔진 저장소 검사를 끈다.

| 검사 | 찾은 건 줄 |
|---|---|
| P0 기준 | `publish: base <ref> does not resolve`(exit 3). 범위 없이는 검사하지 않는다 |
| P1 금지 낱말 | `publish: <commit> message:<n>`, `<commit> <file>:<n>`, `<commit> path:<n>`, `<commit> author-name:<n>`, `committer-name:<n>`. 태그는 `publish: tag <name> name:<n>`, `tagger-name:<n>`, `message:<n>` |
| P2 개선 층 경로 | `publish: <commit or index> tracks <path>`. 대상은 층이 정한 improve_root(기본 `.improve/`)·`.claude/devenv.local.md`이고, 엔진 저장소면 `.claude/reports/`도 본다 |
| P3 메일 주소 | `publish: <commit> author <일부>…` 또는 `committer`, `publish: tag <name> tagger <일부>…`. 주소가 `--email`과 다를 때 낸다 |

- P1은 커밋마다 다음을 읽는다. 범위 안에서 더했다가 지운 줄도 찾는다.
  - 메시지 줄
  - 작성자와 커미터 이름
  - 그 커밋이 더한 줄. 합치기 커밋에서는 모든 부모에 대해 더한 줄만 센다
  - 더하거나 이름을 바꾼 경로 이름
- P1은 모든 태그 이름과 주석 태그의 tagger 이름·메시지도 읽는다. 태그 push는 태그를 모두 보내므로 범위 밖 태그도 센다.
- 목록은 기준과 HEAD 두 쪽 목록 파일의 `FORBIDDEN`을 합친 것이다. 그래서 범위가 목록을 줄일 수 없다. 라벨이 하나도 없으면 exit 3이다.
- 예외(`forbidden_exempt`)는 기준 쪽 것을 쓴다. 기준에 이 함수가 없을 때만 HEAD 쪽 것을 묻는다. 면제한 건은 모두 센다. 예: `publish: note exempt <n> <count> by base` 또는 `by HEAD`.
- 출력에는 금지 원문을 싣지 않는다.
  - 라벨은 원문 대신 합친 목록의 순서 번호(`F01`, 기준 라벨이 먼저)로 적는다
  - 경로와 태그 이름은 금지 낱말이 걸린 자리를 `***`로 가린다
  - 주소는 앞 3글자까지만, 그리고 전체의 3분의 1을 넘지 않게 보인다
  - 오류 줄에는 절대 경로를 적지 않는다
- 출력 줄을 커밋 메시지·PR·공개 문서에 옮기지 않는다. 출력은 세션 안에서만 쓴다.
- 엔진 저장소는 자동으로 판정한다. 조건은 `.claude-plugin/plugin.json`의 이름이 `devenv`이고 `baseline/manifest`가 있는 것이다. bare 저장소에는 색인이 없어서 색인 검사만 건너뛰고 note 줄을 낸다.
- exit 0이면 `publish: PASS <n> commits <base>..HEAD (base <id>, HEAD <id>), list <file> at base and HEAD, <count> labels`를 찍는다. 목록이 한쪽에 없으면 note 줄을 낸다. exit 6은 찾은 건이 하나 이상이라는 뜻이다. exit 3은 범위나 목록을 읽을 수 없다는 뜻이다.
- 이력에서 찾은 건은 배포 고쳐 쓰기로 없앤 뒤 다시 검사한다. 배포 고쳐 쓰기는 범위를 한 커밋으로 합친다.
- 순서: 커밋·트리·diff·태그·색인을 먼저 모두 읽는다. 그다음 목록 파일을 쪽마다 별도 인터프리터에서 실행한다. 목록 파일은 범위의 시험처럼 프로그램으로 실행되지만, 이미 읽은 내용은 바꾸지 못한다. 실행 중에 HEAD·기준·태그가 바뀌면 exit 3이다.
- git은 replace ref와 graft 없이 돈다. 그래서 push가 보내는 객체 그대로 읽는다. git이 바이너리로 분류한 파일도 텍스트로 읽는다.
- 한계: P2는 toplevel 바로 아래 폴더만 본다. P3는 주소만 비교하고, 이름은 금지 낱말만 훑는다.
- 한계: 내용은 UTF-8로 읽는다. 그래서 CP949·UTF-16 파일은 한글 라벨에 맞지 않는다. 합치기 커밋의 `mergetag` 머리말은 읽지 않는다.
- 한계: 목록에 그 형식의 패턴을 따로 적지 않았으면 전각 문자·NFD로 분해한 글자·URL 인코딩 글은 잡지 못한다.
- 한계: 태그는 태그 객체만 읽는다. 태그가 가리키는 범위 밖 커밋은 읽지 않는다.
- 한계: 목록 파일은 임시 폴더에 복사해 실행한다. 같은 폴더의 모듈을 import하거나 `__file__` 옆 파일을 읽는 목록은 읽히지 않아 exit 3이 된다.

### 에이전트 정의 조회
스폰 게이트는 서브에이전트 타입에 정의가 있는지와 정의가 고정한 model·effort를 알아야 한다. 게이트는 설치 기록을 직접 읽지 않고 엔진에 프로세스당 한 번 묻는다.

```
<python> ~/.claude/scripts/devenv_engine.py agent-def <type> [<type> ...] [--cwd <dir>]
<python> ~/.claude/scripts/devenv_engine.py agent-def --all [--cwd <dir>]
```

- Claude Code와 같은 순서로 찾는다. `--cwd`에서 git toplevel까지의 `.claude/agents/`(가까운 것 먼저), 그다음 `~/.claude/agents/`다.
  - 두 곳 모두 하위 폴더까지 훑는다. 정의는 frontmatter의 `name`으로 맞춘다.
  - frontmatter나 `name`이 없는 파일은 문서로 보고 건너뛴다. Claude Code도 건너뛴다.
  - `name`은 있는데 `description`이 없거나, `name`이 `-`로 시작하거나 `:`를 담거나 256자를 넘는 파일도 건너뛴다. Claude Code가 건너뛰는 파일이므로([Subagent files Claude Code skips](https://code.claude.com/docs/en/sub-agents#subagent-files-claude-code-skips)) 다른 정의를 가리지 않는다.
  - frontmatter는 정의가 쓰는 형식만 YAML로 읽는다. 일반·따옴표·여러 줄 값, 블록 값(`name: >-` 다음 줄에 들여 쓴 값), `[a, b]`와 `- a` 목록, 엔진이 읽지 않는 키(`hooks:`) 아래의 중첩 매핑이다. 그 밖의 것(앵커·별칭·태그, 흐름 매핑, 공백 없는 `key:value`, 탭 들여쓰기, 중첩 목록)이 있으면 그 파일은 「없음」이 아니라 「읽을 수 없음」이다. 읽을 수 없는 파일이 맞는 정의보다 우선하거나, 맞는 정의가 없을 때 그런 파일이 하나라도 있으면, 그 파일이 그 타입을 정의할 수 있으므로 exit 3으로 답한다.
  - 값 뒤의 YAML 주석(`model: opus # pinned`·`model: "opus" # pinned`)은 값에 넣지 않는다.
- `<plugin>:<name>` 타입은 `~/.claude/plugins/installed_plugins.json`에서 그 플러그인의 설치 경로를 찾아 본다.
  - 기본은 `agents/` 폴더다. 하위 폴더는 이름에 `:<folder>`를 더한다.
  - `plugin.json`의 `agents` 목록이 있으면 그 폴더 대신 목록을 쓴다.
  - 접두가 없는 이름은 플러그인 에이전트와 맞지 않는다.
- 물은 순서대로 타입마다 JSON 한 줄을 낸다. `--all`은 보이는 정의를 모두 내고, 더 가까운 같은 이름 정의에 가려진 것은 `"active": false`로 표시한다. 예:

```json
{"found": true, "type": "worker", "source": "project", "path": "/work/repo/.claude/agents/worker.md", "model": "opus", "effort": "high", "tools": "Read, Grep", "omitClaudeMd": true, "shadowed": [{"source": "user", "path": "/home/me/.claude/agents/worker.md"}], "reason": null}
```

- `source`는 `project`·`user`·`plugin`·`builtin-unknown` 가운데 하나다.
- `model`·`effort`·`tools`·`omitClaudeMd`는 frontmatter에서 읽고, 없으면 `null`이다.
- 파일이 없는 접두 없는 이름은 `builtin-unknown`이다. `general-purpose` 같은 내장 타입인지 모르는 이름인지는 엔진이 가리지 못한다.

| 종료 코드 | 뜻 |
|---|---|
| 0 | 물은 타입을 모두 찾았다 |
| 1 | 찾지 못한 타입이 있다. `reason`이 파일 없음·플러그인 미설치·플러그인 안에 그 에이전트 없음을 구분한다 |
| 2 | 사용법 오류 |
| 3 | 물은 타입에 답할 정의나 그보다 우선해 그 타입을 정의할 수 있는 파일의 frontmatter를 읽지 못한다 |
| 5 | 설치 기록을 읽지 못하거나, 한 플러그인에 설치 항목이 여럿이라 고를 수 없다 |

- 여럿이 겹치면 3이 5보다, 5가 1보다 앞선다. 4는 진입 스크립트의 「엔진을 찾지 못함」으로 남는다.
- 보지 않는 곳: managed 설정과 `--agents` 플래그(둘 다 프로젝트보다 우선한다), `--add-dir`로 더한 폴더, 플러그인이 켜져 있는지 여부.

### 검토 회차 면제
검토 대상 하나는 `review-rounds`가 정한 회차까지만 돈다. 사용자가 한 회차를 더 허용하면 그 승인을 게이트가 읽는 기록 한 행으로 남긴다. 게이트는 그 행이 정확히 맞을 때만 그 한 회차를 면제한다. 질문과 기록은 `/devenv:cycle`의 「Review rounds past the cap」 절이 한다.

```
<python> ~/.claude/scripts/devenv_engine.py exempt-record <dir> --key <key> --round <N> --quote "<사용자 답>" --session <session id> [--verify-transcript] [--require-key-in-question]
<python> ~/.claude/scripts/devenv_engine.py exempt-check <dir> --key <key> --round <N> [--verify-transcript] [--require-key-in-question]
```

- 파일은 `<improve_root>/state/review-exemptions.tsv`다.
- `improve_root`는 `paths`의 엄격 모드로 main worktree에서 읽는다. 그래서 연결된 worktree에서도 같은 파일을 읽고 쓴다.
- `#` 머리 줄 뒤에 면제 하나가 한 행이다. 칸은 탭으로 나눈다.
  - key
  - round
  - 사용자 답(JSON 문자열)
  - session id
  - UTC 시각
  - 근거: 전사 확인이 맞춘 전사 기록의 `uuid`. 전사 확인 없이 쓴 행은 `-`
- JSON 문자열이라 탭과 줄바꿈이 든 답도 한 행에 들어간다. 예:

```
plan-review-a	4	"Yes, run round 4 once"	00000000-0000-4000-8000-000000000001	2026-11-11T05:30:00Z	11111111-2222-4333-8444-555555555555
```

- key는 검토 대상 이름이다. 영문자·숫자·`._:/@+-`로 200자까지 쓴다.
- round는 그 행이 면제하는 회차 번호다. 1 이상이고 앞에 0을 붙이지 않는다.
- `exempt-record`는 세 경우를 거부한다.
  - 같은 key·round 행이 이미 있음
  - 빈 답
  - 1000자를 넘는 답
- `exempt-check`는 key와 round가 같은 행이 **정확히 1개**일 때만 그 회차를 면제한다. 다른 회차나 다른 key의 행은 아무것도 면제하지 않는다.
- 읽지 못하는 줄이 하나라도 있으면 파일 전체가 오류다. 물은 key·round의 행이 2개 이상이어도 오류다.
- `--verify-transcript`는 세션 전사(`~/.claude/projects/*/<session id>.jsonl`)의 사용자 메시지에서 답을 찾는다.
  - 찾는 곳은 입력한 메시지, 대기열 메시지, 질문 창 답이다. 모델이 쓴 글은 세지 않는다.
  - 인용은 메시지 전체나 답 전체와 같아야 한다. 일부만 같으면 세지 않는다. 연속 공백은 공백 하나로 본다.
  - 엔진이 승낙 답을 고정한다. 승낙 라벨은 `Run round <N> once`이고 N은 그 행의 회차다.
  - 전사 확인을 할 때 `--quote`는 그 라벨과 정확히 같아야 한다. 다르면 exit 2다. 그 라벨과 정확히 같은 메시지나 답만 맞는다.
  - 거절 답이나 다른 회차의 라벨은 어떤 행도 뒷받침하지 못한다. 엔진은 답의 뜻을 읽지 않는다.
  - 사용자가 질문 창의 직접 입력 칸에 라벨과 똑같이 적은 답도 받는다. 사용자가 쓴 말이고, 전사에서 직접 입력과 선택지를 구분할 수 없기 때문이다.
  - 전사 확인 없이 쓰면 `--quote`에 어떤 답이든 담을 수 있다. 옛 기록에서 옮긴 행을 위한 것이다(「옛 면제 근거에서 옮기기」 참고). 그런 행은 나중의 전사 확인으로 뒷받침되지 않는다.
  - 전사 기록 하나는 행 하나만 뒷받침한다. 이미 다른 행의 근거인 기록은 다시 쓰지 않는다. 기록은 세션과 근거를 함께 본다(한 세션의 `line3`과 다른 세션의 `line3`은 다른 기록이다). `exempt-record`는 파일 잠금 안에서 기록을 고르므로, 동시에 쓰는 두 기록은 답이 둘이면 서로 다른 답을 가져간다. 이 규칙은 면제 파일 하나 안에서만 지켜진다. 저장소마다 파일이 따로 있어 같은 답이 다른 저장소의 행을 뒷받침할 수 있다(알려진 한계, 저장소 간 대조에는 새 공유 상태가 필요하다). 전사 확인 없이 쓴 행(evidence `-`)은 나중에 전사 확인을 붙인 판정에서 뒷받침되지 않는다.
  - `exempt-record`는 답을 찾을 때만 쓴다. `exempt-check`는 그 행의 세션을 읽고, 맞춘 기록이 그 행의 근거여야 한다. Agent 게이트는 `review-rounds` 상한을 넘은 검토 호출(확인 회차가 있었다면 그 뒤)에서 `exempt-check --require-key-in-question`을 실행하고 exit 0일 때만 통과시킨다(「검토 회차」 참고). 이 확인이 필요한 프로젝트 게이트는 직접 부른다.
  - 게이트에서 필수로 할지는 호출자가 정한다.
- `--require-key-in-question`은 스스로 전사를 읽는다. 질문 글에 key가 낱말로 들어 있고 `round <N>`이 있는 질문 창의 답 전체만 받는다. 입력한 메시지는 세지 않는다.
  - `t-1`은 `t-12`·`pre-t-1`·`pre.t-1`·`t-1.2`·`t-1/x` 안에서 찾지 않는다. key 글자가 바로 붙으면 다른 key다. key 뒤의 문장 부호는 그 뒤에 key 글자가 이어지지 않을 때만 경계다.
  - 전사에서 질문 창 답은 `toolUseResult.answers`에 `{질문 글: 답}`으로 남는다.
- `--home <dir>`는 사용자 층의 홈 폴더만 바꾼다. 시험용이다. `--verify-transcript`·`--require-key-in-question`과 함께 주면 거부한다(exit 2). 그래서 전사는 실제 홈에서만 읽는다. 전사 확인은 `HOME` 변수가 계정의 실제 홈 폴더(계정 정보)와 다르면 실행하지 않는다(exit 7).

| 종료 코드 | `exempt-record` | `exempt-check` |
|---|---|---|
| 0 | 썼다 | 이 회차를 면제하는 행이 정확히 1개다. `--verify-transcript`면 답도 찾았다 |
| 1 | 같은 key·round 행이 이미 있다 | 면제 없음: 이 key·round의 행이 없다 |
| 2 | 사용법 오류: 인자 누락·모르는 인자, 잘못된 key·round·답·session id, 없는 폴더, 전사 확인과 함께 준 `--home` | 같다 |
| 3 | 설정 오류: 경로를 해석하지 못하거나 git 밖이다 | 같다 |
| 5 | 파일을 읽지 못하거나 읽지 못하는 줄이 있다 | 같다. 이 key·round의 행이 2개 이상일 때도 5다 |
| 6 | `--verify-transcript`: 인용과 같은 메시지 전체나 답 전체가 없다. `--require-key-in-question`이면 key와 회차를 담은 질문의 답 전체가 없다. 맞는 것이 모두 다른 행의 근거여도 6이다. 아무것도 쓰지 않는다 | 같다. 맞춘 기록이 그 행의 근거가 아니어도 6이다 |
| 7 | `--verify-transcript`: 확인하지 못했다. 전사가 없거나, `~/.claude/projects/` 아래에 같은 세션 전사가 둘 이상이거나(다른 폴더에 둔 사본이 근거가 되지 않게), 읽지 못하거나, 너무 크거나, 사용자 기록이 없다. 아무것도 쓰지 않는다 | 같다. 전사는 행의 근거보다 먼저 읽는다. 그래서 전사 확인 없이 쓴 행(근거 `-`)도 전사를 읽지 못하면 6이 아니라 7이다 |

0이 아니면 stderr에 `review_exempt: <사유>` 1줄을 낸다. 4는 쓰지 않는다. 고정 진입 스크립트가 「엔진을 찾지 못함」에 쓰기 때문이다.

- 한계: 이 파일은 모델이 쓸 수 있는 폴더에 있다. 증거 보호가 Write·Edit와 읽을 수 있는 Bash 쓰기를 거부한다(「증거 보호」 참고). 그래도 모델이 행을 직접 써서 스스로 면제하는 경로는 엔진이 완전히 막을 수 없다. `--verify-transcript`는 사용자가 실제로 입력하거나 고른 답으로 이 경로를 좁히고, 전사도 같은 보호를 받는다.

### 옛 면제 근거에서 옮기기
면제를 다른 방식으로 남겨 온 프로젝트는 다음 순서로 면제 파일로 옮긴다. 예를 들어 추적 파일의 결정 행을 게이트가 해시로 푸는 방식이다.

1. `exempt-record`가 든 엔진 버전을 설치할 때까지 옛 행을 그대로 둔다. 그 행을 가리키는 참조가 끊기지 않게 하기 위해서다.
2. 아직 쓰이는 옛 면제마다 같은 대상과 회차로 `exempt-record`를 쓴다. 답 인용은 옛 행의 문장을 쓴다.
   - 이 행에는 `--verify-transcript`를 붙이지 않는다. 답을 준 세션의 전사가 남아 있지 않을 수 있다.
   - 그래서 이 행의 근거는 전사가 아니라 옛 기록이다.
3. 하나씩 `exempt-check <dir> --key <key> --round <N>`으로 확인한다(exit 0).
4. 그다음에 게이트를 `exempt-check`로 바꾸고 옛 경로(해시 풀이)를 걷는다.
5. 옛 행은 이력으로 남긴다. 지우거나 옮기지 않는다.

4를 2보다 먼저 하면 그 사이의 면제가 모두 거부된다.

옮긴 행은 evidence가 `-`이고 답이 승낙 라벨이 아니다. 그래서 `--verify-transcript`나 `--require-key-in-question`을 붙인 판정은 이 행을 거부한다(exit 6). 게이트가 이런 행을 그 인자 없이 판정할지, 언제까지 그렇게 할지는 그 프로젝트가 정한다.

## 개발자 모드와 실행 기록
개발자 모드는 기본으로 꺼져 있다. 꺼져 있는 동안 devenv는 기본 경로에 실행 기록을 쓰지 않고 이벤트도 쓰지 않는다. `/devenv:doctor dev on`으로 켜고 `/devenv:doctor dev off`로 끈다. 상태는 `/devenv:doctor dev status`로 읽고, `~/.claude/state/devenv-dev.json`에 둔다.

- 두 핸드오프 스크립트는 실행마다 JSON 1줄을 `~/.claude/handoffs/.state/runs.jsonl`에 덧붙인다. 핸드오프 파일의 본문은 기록하지 않고 경로만 기록한다. 파일이 5 MB를 넘으면 `runs.jsonl.1`로 이름을 바꾸고 새로 시작한다.
- `HANDOFF_LOG`는 다른 실행 기록 경로를 정하고, 개발자 모드와 관계없이 기록한다. `HANDOFF_LOG=off`면 아무것도 쓰지 않는다.
- 훅 판정마다 `~/.claude/handoffs/.state/events.jsonl`에 1줄을 덧붙인다. 줄에는 버전, 종류(`read_deny`·`bash_replace`·`return_block`·`handback_deny`·`return_pass`·`session_start`·`lane_replace`), 정수 개수만 담는다.
- SessionStart 훅은 모드와 관계없이 세션마다 `~/.claude/logs/context-budget.log`에 시작 로드 1줄을 덧붙인다.
- 개발자 모드가 켜져 있으면 엔진 스크립트를 실행할 때마다(`improve_find.py`는 남기지 않는다), 그리고 devenv 스킬이 불릴 때마다(사용자가 친 것과 모델이 `devenv:<스킬>`이라는 온전한 이름으로 부른 것) `~/.claude/state/usage/<YYYY-MM>.jsonl`에 1줄을 덧붙인다. 담는 것은 이름, 부른 쪽(스킬은 `typed`나 `model`, 스크립트는 그것을 시작한 엔진 스크립트), 시각, 세션, 폴더이고, 스크립트는 하위 명령·종료 코드·걸린 시간도 담는다. Agent 게이트, 반환 게이트, Stop 훅이 판정한 호출도 1줄씩 남는다. 담는 것은 훅 이름, `pass`나 `block`, 막았을 때의 고정된 이유 코드, 시각, 세션, 폴더여서, 어느 훅이 몇 번 판정했고 무엇을 까닭으로 몇 번 막았는지를 그 줄만으로 셀 수 있다. 증거 파일 때문에 막은 정지는 종류를 코드로 가른다. 사용자의 `## baseline-skip` 목록에 있는 파일이 세션 중에 바뀌었으면 `placed-listed`, 그 밖의 놓인 파일이나 `~/.claude/CLAUDE.md`의 devenv 블록이면 `placed-record`, 나머지 증거 파일이면 `evidence`이고, 여럿이면 해당하는 것을 모두 적는다. 코드 `retry`는 막은 뒤에 온 것을 뜻하므로, 훅이 얼마나 자주 막는지는 `retry`가 없는 줄로 센다. `retry`가 붙는 것은 셋이다. Claude Code가 `stop_hook_active`를 참으로 준 정지, 곧 Stop 훅이 막아서 턴이 이어졌다고 알린 정지는 모두 붙는다(다시 막으면 이유 코드 뒤에 적는다). 그 표시 없이 같은 턴에 다시 온 정지는 새 판정으로 센다. 되돌림 뒤에 다시 와서 반환 게이트가 읽지 않고 통과시킨 서브에이전트의 답에도 붙는다(종류를 찾을 수 있을 때만 줄이 남는다). 그 세션에서 앞서 한 번 거부된 에이전트의 `handback`에는 다른 일의 보고여도 모두 붙는다(게이트는 에이전트마다 한 번만 거부한다). 어느 검사도 판정하지 않은 정지(컨텍스트 정지를 껐고, 레인 활동이 없고, 전사가 `~/.claude/projects` 밖에 있을 때)는 줄을 남기지 않는다. 인자·출력·대화 글은 담지 않는다. `DEVENV_USAGE_LOG=off`면 이 기록을 멈추고, 절대 경로면 그 폴더로 옮긴다. `UserPromptExpansion` 이벤트가 없는 Claude Code에서는 사용자가 친 스킬이 기록되지 않는다. 모델이 `devenv:` 접두사 없이 부른 호출은 남지 않는다(같은 이름의 사용자 명령이 같은 입력을 보낸다). 에이전트 정의의 `skills:`로 미리 실린 스킬은 부른 것으로 세지 않는다.

### 실행 기록의 키
기록 한 줄은 키 26개를 가진다. 아래 12개가 가장 새 키다. 값이 없는 키는 `null`이다. 옛 버전이 쓴 줄에는 이 키가 없고, 보고는 그런 줄을 Coverage에서 센다.

| 키 | 내용 |
|---|---|
| `session_id` | `CLAUDE_CODE_SESSION_ID` 값. UUID 형식(16진수 8-4-4-4-12자리)일 때만 남기고, 그 밖에는 `null`이다 |
| `caller` | `handoff_state.py`가 검사기를 실행했을 때 `HANDOFF_CALLER`로 전달한 `handoff_state.py`. 그 밖은 `null` |
| `project` | 프로젝트 키. 검사 실행은 검사한 파일의 `**Toplevel:**`이 존재하는 절대 경로 폴더일 때 그 값 |
| `fail_codes` | `check_handoff.py`만 쓴다. 고정된 실패 코드와 개수의 객체이고 통과하면 `{}`다. `handoff_state.py` 기록은 `null` |
| `handoff_bytes` | `check_handoff.py`만 쓴다. 줄바꿈을 LF로 맞춘 뒤 검사한 본문의 UTF-8 바이트 수 |
| `after_handoff_lines` | 쓰는 쪽 `check_handoff.py`만 쓴다. 마지막 `/handoff` 뒤 사용자 메시지 수다. 게이트가 돌지 않았으면 `null`이다 |
| `before_handoff_lines` | 같은 쪽이다. Before Handoff 대상 메시지 수(`/handoff` 인자 포함, 0~6)다 |
| `before_unrelated` | 같은 쪽이다. 맞춰진 Before Handoff 줄 중 `unrelated`(또는 옛 표지)로 끝나는 수다 |
| `attempt_n` | 같은 쪽이다. 이 세션이 이 핸드오프 파일을 검사한 시도 번호다 |
| `elapsed_ms` | 같은 쪽이다. 마지막 `/handoff` 입력부터 이 검사까지 밀리초다 |
| `reviews_found` | 같은 쪽이다. 전사에서 찾은 검수 실행 수다. 판독하지 못하면 `null`이다 |
| `reviews_recorded` | 같은 쪽이다. 그중 `## Reviews`에 유효한 행이 있는 수다 |

### 실행 기록 보고
`/devenv:doctor dev report`는 버전·종류별 이벤트 수와 실행 기록 보고를 출력한다. 실행 기록 보고는 `run_report.py`가 만든다. 이 스크립트는 실행 기록(`runs.jsonl.1`이 있으면 함께)을 읽어 무슨 일이 있었고 무엇을 고칠지 보여 준다. 기록에는 쓰지 않고, 기록의 `stdout`과 `args` 원문은 출력하지 않는다. 보고 출력에는 로컬 경로와 세션 id가 들어 있으므로 공개 저장소에 보고 출력을 붙여 넣지 않는다.

옵션을 주어 보고를 실행하려면 설정한 인터프리터로 스크립트를 부른다. `<plugin root>`는 Claude Code가 플러그인에 `${CLAUDE_PLUGIN_ROOT}`로 주는 폴더다.

```
<python> <plugin root>/scripts/run_report.py [--log PATH] [--since DATE] [--project PATH] [--version V] [--json]
```

| 옵션 | 뜻 |
|---|---|
| `--log PATH` | 읽을 기록 파일. 기본은 실행 기록 경로이고 `HANDOFF_LOG`를 따른다 |
| `--since DATE` | 그 날짜 이후 기록만. 형식은 `YYYY-MM-DD` 또는 `YYYY-MM-DDTHH:MM:SSZ` |
| `--project PATH` | 그 프로젝트의 기록만 |
| `--version V` | 그 버전의 기록만. `V`는 `V-<n>`과 `V.<n>`도 포함한다 |
| `--json` | 같은 내용을 고정 키 JSON으로 낸다 |

- 사용법만 출력한 실행은 Runs에서 `handoff_state.py/usage` 또는 `check_handoff.py/usage`로 센다.
- Check failures는 버전별 통과까지 시도 수(`attempts_by_version`)를 버전마다 1줄로 보인다.
- Handoff size는 `~/.claude/handoffs/` 바로 아래 파일의 마지막 직접 검사만 센다. 기준은 24 KiB(`over_24_kib`)다.
- 종료 코드 0은 보고를 출력했다는 뜻이고, 기록 파일이 없거나 비어 있을 때도 같다. 종료 코드 2는 사용법 오류, 읽을 수 없는 기록 경로, 내부 오류다.

### 환경 변수
| 이름 | 뜻 |
|---|---|
| `HANDOFF_LOG` | 실행 기록 파일의 경로. 값이 `off`면 기록하지 않는다 |
| `HANDOFF_CHECKER` | `handoff_state.py`가 부르는 검사기의 경로. 없으면 같은 폴더의 `check_handoff.py`를 쓴다 |
| `CLAUDE_CODE_SESSION_ID` | Claude Code가 정한다. UUID일 때만 실행 기록에 `session_id`로 남기고, 그 밖에는 `null`이다. 다른 변수는 기록하지 않는다 |
| `HANDOFF_CALLER` | `handoff_state.py`가 자신이 실행하는 검사기에 정한다. 값이 `handoff_state.py`일 때만 실행 기록에 `caller`로 남긴다 |

`handoff_state.py`는 자기 폴더의 `context_budget.py`(없으면 `~/.claude/scripts/`의 옛 사본)를 실행해 `context-budget:` 줄을 낸다. 또 `lean-mode:` 줄(`on (default)`·`on (since <UTC 시각>)`·`off (by the user, since <UTC 시각>)`·`unknown`) 하나를 낸다. 상태 파일이 없을 때도 `on (default)` 줄을 낸다. 재개한 세션은 이 줄로 lean 모드가 이어짐을 안다. `/devenv:doctor`의 `lean-state` 줄도 작업 폴더에 대해 같은 값을 적는다.

### 훅이 세션을 멈춘 자리 세기

`improve_find.py`는 한 구간의 세션 기록을 한 번 읽고 훅이 세션을 멈춘 자리를 보고한다. 거부, 턴 끝 막음, 반환 되돌림, 오류로 끝난 엔진 명령이다. `~/.claude` 아래에 아무것도 쓰지 않고(사용 기록도 없다), 기록의 명령을 실행하지 않으며, 기록의 글을 출력하지 않는다.

```
<python> <plugin root>/scripts/improve_find.py --days 3
```

`<plugin root>`는 `~/.claude/plugins/installed_plugins.json`의 `devenv@<marketplace>` 항목에 있는 `installPath`이고, `<python>`은 설정한 인터프리터다. 옵션은 `--days N`(기본 14) 또는 `--since 때 [--until 때]`(UTC, `YYYY-MM-DD`나 `YYYY-MM-DDTHH:MM:SS`, 양 끝 포함), `--top N`(표의 줄, 기본 12), `--pointers 파일`, `--no-ask`, `--skip 글`(여러 번 쓸 수 있다. 폴더 이름에 그 글이 든 기록 폴더를 뺀다. 임시 폴더는 원래 뺀다)이다. 끝값 0은 보고를 냈다는 뜻이고 셀 것이 없어도 같다. 끝값 2는 인자가 틀렸거나 기록 폴더를 읽을 수 없는 경우다.

- 읽는 법: 표는 메인 세션에 들어간 토큰의 어림이 큰 순서라 첫 줄이 가장 많이 잃은 자리다. `by design`이 붙은 줄은 맨 아래에 온다. `here`는 명령을 부른 저장소다(링크된 작업 트리와 하위 폴더는 others다). `passes now`는 지금 훅이 그 호출을 통과시킨다는 뜻일 뿐 나아졌다는 증거가 아니다.
- `--pointers 파일`은 신호마다의 자리(세션, 호출, 전사 경로, 줄 번호. 글은 없다)를 새 파일에 쓴다. 경로에 홈 폴더와 프로젝트 이름이 드니 git이 무시하는 폴더에 쓴다. 이미 있는 파일이나 `~/.claude` 아래의 파일은 거절한다.
- 한계: 다시 물은 답은 지금 상태의 답이다. 전사는 지워지므로 남은 구간만 센다. 거부 없이 잃은 시간은 보지 못한다. 직접 셸에서 부른 명령은 전사에 없다. 기록은 `~/.claude/projects`에서만 읽으므로 `CLAUDE_CONFIG_DIR`로 옮긴 사람에게는 0건으로 보인다.

## doctor 출력 읽는 법
`/devenv:doctor`는 점검마다 `DOCTOR <id> PASS|WARN|FAIL|SKIP <evidence>` 1줄을 내고 `DOCTOR summary pass=N warn=N fail=N skip=N`으로 끝난다. PASS 줄은 합계로 접히고, `/devenv:doctor verbose`는 PASS 줄도 낸다. doctor는 파일을 바꾸지 않는다. FAIL은 기계가 확인한 것에만 붙는다.

```
DOCTOR plugin-version PASS CHANGELOG.md=<version> plugin.json=<version> run_log.VERSION=<version>
DOCTOR replay-bash PASS replace large output, pass small output, pass large output with lean off, record bash_replace (proves: script, interpreter, registered command line)
DOCTOR live-bash SKIP (no live firing recorded) bash_replace in version <version>; developer mode off; …
DOCTOR summary pass=17 warn=0 fail=0 skip=8
```

| 줄 | PASS가 증명하는 것 | 증명하지 않는 것 |
|---|---|---|
| 정적 줄(`python-version`·`plugin-version`·`hook-scripts`·`skill-description`·`lean-state`·`dev-state`·`rules-*`·`paths`·`settings-names`·`legacy-*`·`start-load`·`hook-errors`·`context-guard`·`baseline-drift`·`worker-rules`·`priority`·`work-paths`·`project-hook-scripts`·`dispatch-check`) | doctor가 읽은 이 머신의 파일과 값 | 실행 중인 세션에 관한 것 |
| `replay-*` | 등록된 명령 줄, 인터프리터, 스크립트가 임시 폴더에서 시험 입력을 맞게 거부·교체·통과시킨다 | Claude Code가 그 훅을 부른다는 것 |
| `live-*` | 개발자 모드가 켜진 동안 이 버전에서 Claude Code가 그 훅을 실제로 발화했다 | Bash 교체의 형식이 맞았다는 것(틀린 형식은 하네스 디버그 파일에만 남는다) |

`replay`와 `live`는 다른 질문에 답한다. `replay` 줄은 등록된 훅 명령마다 위반 입력, 깨끗한 입력, lean off 입력을 임시 상태로 실행한다. 그래서 실제 상태 파일을 건드리지 않는다. `live` 줄은 `events.jsonl`을 읽는다. 개발자 모드가 켜지고 현재 버전에서 훅이 발화하기 전까지 `SKIP (no live firing recorded)`이다.

종료 코드 0은 FAIL과 replay SKIP이 없다는 뜻이다. 1은 FAIL이나 replay SKIP이 있다는 뜻이다. 2는 doctor 자체가 실패했다는 뜻이다. live SKIP은 종료 코드를 바꾸지 않는다. evidence는 키·경로·개수만 적고 settings 값은 적지 않는다.

## 옛 단독 설치본에서 옮기기
옛 단독 handoff 설치본은 `~/.claude/commands/`에 명령 파일 2개를, `~/.claude/scripts/`에 스크립트 4개(`handoff_state.py`·`check_handoff.py`·`run_log.py`·`run_report.py`)를 두었다. 옮기는 동안 둘 다 설치된 채로 두어도 된다.

옛 lean 스킬과 옛 스크립트를 남겨 둔 채 플러그인과 함께 쓰지 않는다. 옛 lean 스킬은 상태 파일을 통째로 덮어써 다른 프로젝트의 lean 항목이 사라진다. 정리 순서는 아래와 같다.

- 2단계부터 옛 lean 스킬을 쓰지 않는다.
- 5단계에서 옛 파일을 백업하고 지운다.
- 6단계로 확인한다.

1. 설치 전에 실행 중인 Claude Code 프로세스(`pgrep -fl claude`)와 남은 디스크 용량을 적어 둔다.
2. 플러그인을 설치하고(「설치」 참고) 새 세션에서 `/devenv:doctor`를 실행한다. 옛 파일이 남아 있는 동안 `legacy-install`과 `legacy-budget-hook`이 경고한다.
3. `/devenv:doctor dev on`을 실행한 뒤 `/devenv:handoff`를 한 번 실행한다. `runs.jsonl`의 마지막 줄에 플러그인 버전이 있으므로 옛 명령의 기록과 구분된다.
4. 시험용 프로젝트에서(lean 모드는 기본으로 켜져 있다) Read 거부, Bash 출력 교체, 서브에이전트 반환 돌려보내기를 각 1회 확인한다. 그러면 `/devenv:doctor`에 `live` PASS 줄이 나온다. 시험을 마치려면 `/devenv:lean-off`를 입력한다.
5. 백업한 뒤 옛 파일을 지운다. 스크립트 4개, `~/.claude/skills/` 아래에 직접 설치한 lean 스킬, `~/.claude/settings.json`을 `~/devenv-migration-backup/<날짜>/` 같은 백업 폴더에 복사한다. 그다음 스크립트 4개, 그 lean 스킬, `context_budget.py`를 실행하는 SessionStart 항목을 지운다. 명령 파일 2개도 지운다. 플러그인 스킬 `/devenv:handoff`·`/devenv:resume-handoff`가 대신한다(「핸드오프와 재개」 참고).
6. `/devenv:doctor`를 다시 실행한다. `legacy-install`과 `legacy-budget-hook`이 통과해야 한다.

### 되돌리기
1. `claude plugin disable devenv@devenv` 또는 `claude plugin uninstall devenv@devenv --keep-data`를 실행한다.
2. `claude plugin marketplace remove devenv`를 실행한다.
3. 5단계를 했으면 백업 폴더의 파일을 `~/.claude/` 아래 같은 경로로 복원한다.

## 한계
- devenv는 기본 묶음 파일(「기본 묶음」 참고)을 `/devenv:setup` 동의 뒤에만 놓는다.
- 사용자가 고친 파일과 기록 없이 있던 파일은 덮어쓰지 않는다.
- settings는 설치하지 않는다.
- 묶음에서 빠진 파일과 플러그인을 제거한 뒤의 파일은 지우지 않는다.
- 출력 형식이 문서에 없는 도구(예: 에이전트 목록)의 큰 출력은 막지 못한다.
- 할 일 게이트는 호출할 때만 판정한다. 이미 저장된 긴 제목은 고칠 때까지 그대로다. 이미 한도를 넘은 할 일 목록도 다음 `TaskCreate` 때까지 그대로다. 훅이 `timeout` 10초를 넘기면 긴 제목이 든 호출도 그대로 진행된다.
- 할 일 게이트는 메인 전사에 보이는 것만 센다. 한 메시지에서 함께 부른 `TaskCreate`는 서로를 세지 못해 그만큼 한도를 넘을 수 있다. 줄을 지우는 호출과 한 메시지에 보낸 `TaskCreate`는 다시 거부된다. 서브에이전트가 더하거나 지운 줄은 다음 할 일 알림 때 세어진다. 다음 때에는 세지 않고 호출이 통과한다: 이 세션에 할 일 알림이 아직 없을 때, 마지막 알림이 전사의 끝에서 1 MiB보다 앞에 있을 때, 할 일이 모두 끝난 뒤 다음 알림이 올 때까지. 전사를 읽을 수 없거나 마지막 알림의 모양이 다르면 stderr 한 줄을 남기고 호출이 통과한다(lean 모드가 꺼져 있으면 그 줄도 없다). 그때도 80자를 넘는 제목은 거부한다. 그런 제목이면 전사를 열지 않기 때문이다. 그래서 80자를 넘는 제목으로 찬 목록에 새 할 일을 더하면 두 번 거부된다. 처음은 제목 때문이고, 제목을 줄여 다시 보내면 줄 수 때문이다.
- 거부된 설명 없는 `TaskUpdate`를 다시 보낼 때는 `TaskGet` 호출이 한 번 더 들고, 제목을 여러 번 바꾸는 할 일은 설명에 옛 글이 쌓인다.
- 한 메시지에서 만든 할 일의 번호를 미리 짐작한 갱신은, 앞의 만들기가 거부되면 다른 할 일에 걸릴 수 있다.
- lean 상태 파일 보호는 「훅이 막지 못하는 것」에 적은 모양을 거부하지 않는다(확실하지 않은 폴더 이동 뒤의 상대 이름, `..`나 glob, 링크, 쓰는 프로그램 목록에 없는 프로그램, 코드를 그대로 적은 인터프리터 호출, 실행 중에 만든 명령). 명령에 적힌 리다이렉션·`rm`·`mv`·`cp`와 상태 폴더로 가는 복사는 거부한다.
- lean 상태 파일 보호는 전체 경로 쓰기와, 상태 폴더 자체를 대상으로 한 복사·옮기기·설치·동기화·풀기를 막는다(마지막 낱말이나 맨 앞의 `-C`·`-d`·`--directory`로 쓴 것). 풀기 명령의 묶은 선택지나 긴 별칭(`-xC`·`--cd`·`-od`), 목록 밖의 풀기 도구는 막지 못한다. 다른 훅 상태 보호의 한계와 같은 종류다. 그래서 꺼짐은 막기에 더해 드러낸다. 한 프로젝트에서 lean 모드가 꺼져 있으면 세션이 시작할 때마다 사용자 화면에 알림(`lean-mode: off (by the user, since …)`)이 나온다.
- 상태 도구는 `lean off`에 `--session`을 여전히 받는다(한 세션만 끄기). 세션 안에서는 낱말 가드가 그 호출을 거부한다.
- 상태 도구 이름과 `lean`·`off` 낱말이 함께 든 Bash 명령은 lean 모드가 켜졌든 꺼졌든 모든 프로젝트에서, 상태를 바꾸지 않아도 거부한다. 예: 상태 도구를 `grep`으로 읽는 명령.
- 세션 중 작업 폴더를 다른 프로젝트로 옮기면 lean 판정이 그 폴더를 따른다. 훅은 호출의 작업 폴더로 프로젝트를 정하므로, 꺼진 저장소 밖으로 `cd`한 호출은 그 폴더에서 판정되고 그곳은 기본으로 켜져 있다.
- 옛 판의 끄기는 `on: false` 항목을 지운다. 그래서 옛 판이 끈 프로젝트는 `/devenv:lean-off`를 다시 입력할 때까지 이 판에서 켜져 있다.
- 반환 게이트는 에이전트마다 한 번만 돌려보낸다(자동 모드에서는 보고를 한 번 거부한다). 그 한 번에 걸린 사유를 줄 수·글자 수·확인 방법 표기 없음까지 모두 적는다.
- 반환 게이트는 줄 구분으로 `\n`과 `\r`만 센다. U+2028·U+0085·`\x0b`로만 나눈 글은 한 줄로 센다. 줄 길이는 보지 않고, 그 반환에 걸리는 글자 한도(`return_chars`, 핵심 반환 규칙의 것, 상대 넘김 턴의 것)는 반환 전체를 센다.
- 저장된 반환(`~/.claude/state/returns/`, 14일 뒤 지운다)과 레인 장부의 반환 기록 앞부분은 모든 프로젝트에서 lean 모드가 켜져 있든 꺼져 있든 가린 글이다. 가리는 것은 공급자 토큰 형식, 개인 키의 BEGIN·END 표지, BEGIN 표지 뒤에서 대문자·소문자·숫자가 모두 든 40자 이상의 base64 조각이다. BEGIN 표지 없이 적은 키 본문, 40자 미만으로 쪼갠 본문, 그 밖의 비밀값(임의의 비밀번호 등)은 가리지 못한다. BEGIN 표지 뒤의 긴 해시나 경로 조각이 가려질 수 있다. 줄 번호가 붙은 발췌에서는 본문의 짧은 마지막 줄이 남는다.
- `--from-file`은 같은 에이전트의 앞 번호 저장본이 둘째 줄이 같고 바이트가 더 크면, 그 앞 번호 저장본이 이전 회차의 것이어도 복사를 거부한다. 그런 판정문은 `--from-file` 없이 기록한다.
- 이 게이트가 같은 에이전트를 길이 때문에 돌려보낸 바로 다음에 저장한 답은 `-rewrite`가 붙은 이름으로 저장되고 `--from-file`이 복사하지 않는다. 그런 판정문은 `--from-file` 없이 기록한다.
- 검수 타입의 판정문 파일 반환에서 경로 줄 뒤 두 줄은 읽지 않으므로, 그 자리의 지적 줄 두 개까지는 확인 방법 표기 없이 통과한다.
- 판정 타입의 판정문 파일 반환에서 판정 줄은 읽지 않으므로, 그 자리에 쓴 지적은 확인 방법 표기 없이 통과한다.
- 경로가 서브에이전트의 작업 폴더에서 `-verdict`가 든 일반 파일로 풀리지 않는 판정문 파일 반환은 확인 방법 표기를 위해 한 번 돌려보낸다.
- `--from-file`은 어느 줄이든 `full text:`로 시작하는 줄이 든 저장본을 거부한다. 그 문구를 줄 머리에 인용한 판정문 전문도 거부되므로 그런 판정문은 `--from-file` 없이 기록한다.
- 확인 방법 표기 검사는 반환 어디에든 표기가 하나 있는지만 본다. 결과 줄마다 보지 않는다.
- 설치된 에이전트 정의에 표기 문단이 들어가기 전에는 그 타입의 표기 검사가 꺼져 있다. `/devenv:setup`으로 기준 정의를 맞춘다.
- 가리킴 규칙이 있는 타입의 반환은 `return file:`로 시작하는 줄이 있을 때만 8줄과 1,200자로 제한되고, `return_lines`나 `return_chars`가 더 작으면 그 값을 받는다. 그 줄이 없는 반환은 `return_lines`와 `return_chars`(기본 30줄과 2,500자) 한도를 받고, 정의에 핵심 반환 규칙이 있으면 SubagentStop에서 상대 넘김 턴이 아닌 때 저장한 반환의 글자 한도가 1,200자(`return_chars`가 더 작으면 그 값)다.
- 핵심 반환 규칙은 정의의 frontmatter에 있는 `devenv-return-core: 1200` 줄이다. 기준 정의에는 모두 있고, 값은 `1200`만 뜻이 있다. `/devenv:setup`으로 설치된 정의를 맞춘 뒤에야 동작한다. 정의에 이 줄이 없거나, 값이 다르거나, 정의를 읽을 수 없는 타입은 `return_chars`를 그대로 받고, frontmatter 아래의 글은 한도를 바꾸지 않는다. `return_chars`를 1,200보다 크게 두어도 이 한도는 올라가지 않는다. 올리려면 정의에서 이 줄을 뺀다. 이 문서가 핵심 반환 규칙이 있는 타입의 한도를 1,200자로 적은 곳은 모두 게이트가 SubagentStop에서 저장한, 상대 넘김 턴이 아닌 반환을 말한다. 저장하지 못한 반환은 `return_chars`를 그대로 받고, 상대 넘김 턴은 `peer_return_chars`를 받는다.
- 다시 쓴 반환의 길이는 보지 않으므로 1,200자를 넘어도 통과한다. `lanes return`은 다시 쓴 핵심을 출력하고, 전문은 그 반환의 `full text:` 줄이 가리키는 파일에 있다.
- SubagentHandback 보고(auto 권한 모드)에는 핵심 반환 규칙의 한도가 걸리지 않는다. `return_lines`와 `return_chars`를 그대로 받고, 한 번 거부된 에이전트의 뒤 보고는 지금처럼 검사 없이 통과한다.
- 세션 시작 알림의 `30 lines/2500 characters`는 층의 값이다. 핵심 반환 규칙과 상대 넘김 턴의 한도는 더 작을 수 있고, 거기에 적히지 않는다.
- 게이트는 `return file:` 경로가 비어 있지 않은 일반 파일인지를 다른 사유와 같은 되돌림에서 보고, 그 파일이 이번 회차의 반환인지는 보지 않는다. 가리킴에는 `return file:`로 시작하는 줄이 정확히 하나만 있어야 하며 둘째 줄이 있으면 되돌린다. 그 줄에는 경로만 두는데, 경로 뒤의 확인 방법 표기(예: `(판독)`)는 검사 전에 떼어 낸다. 길이 때문에 돌려보낸 가리킴은 경로와 둘째 줄을 보지 않으므로 다시 쓴 가리킴은 그것들을 다시 검사받지 않는다. `return file:`을 줄 머리에 인용하기만 한 반환도 가리킴으로 읽힌다.
- 가리킴 반환에서는 전체 반환이 반환 파일에 있고 저장된 반환에는 가리킴만 있으며 14일 뒤 지워진다. 가리킴 규칙은 `/devenv:setup`으로 설치된 정의를 맞춘 뒤에야 동작한다.
- SubagentStop에서 `agent_type`이 빈 반환은 메타 파일의 `customAgentType`이 설치된 정의를 가리키면 그 타입으로 판정하고, 그렇지 않으면 검사 없이 통과한다. SubagentHandback은 `agent_type`이 비어도 통과시키지 않으므로, 설치된 정의를 찾지 못한 보고도 `return_lines`와 `return_chars`로 길이를 본다.
- 응답이 없는 마운트에 있는 경로는 훅을 붙잡는다. 게이트가 `return file:` 경로를 `stat`으로 볼 때 따로 시간 한도를 두지 않아서 훅이 자체 시한에 끝나고, 그 반환은 확인 방법 표기 검사 없이 통과한다.
- 보고 턴에 띄우거나 깨운 서브에이전트가 있으면 표와 무관해도 그 반환 알림을 받은 턴이 끝날 때까지 메인 스레드의 Read 제한이 이어진다(길어야 60분).
- 핵심과 일부의 한도는 Read 하나나 `cat <파일>` 하나에 건다. 같은 글을 다르게 읽는 Bash(`sed`·`head`·`grep`·파이프·묶은 명령)는
  stdout이 4,000자를 넘고 글의 이름을 알아보면 처음과 끝을 싣는다. Grep, 여러 번 나눠 연 합, `python`이나 `uv`를 돌리는 명령, 글의 이름을
  알아보지 못한 명령에는 일반 한도만 건다.
- 그런 명령에서 변수로 만든 이름과 빈칸이 든 이름은 알아보지 못한다. 같은 명령이 찍은 `git diff` 같은 다른 출력도 글과 함께 줄어든다.
  저장본은 새것 50개만 남는다.
- 서브에이전트가 셸 명령으로 쓴 글은 판정문의 이름(`-verdict`·`-xv-codex-<n>`·`-xv-claude-<n>`)일 때만 알아본다.
- 훅이 알아보지 못한 경로는 전처럼 통째로 온다. 대소문자를 가리지 않는 볼륨에서 다른 철자로 연 것과 변수가 든 `cat`(`cat "$PWD/memo.md"`)이
  그렇다.
- 이름만 보므로 이름에 `-verdict`가 든, git이 추적하지 않는 사용자의 글도 핵심으로 온다. `~/.claude/state/returns`가 다른 곳으로 가는 링크이면 그곳의 모든
  파일도 그렇다.
- 다른 저장소 안에 따로 `git init`한 폴더에서는 바깥 저장소가 추적하는 글도 핵심으로 올 수 있다. 안쪽 저장소에만 묻기 때문이다.
- 핵심은 줄의 첫머리로 고르고 뜻은 모른다. 닫힌 지적을 실을 수도 있고 중요한 줄을 뺄 수도 있다. 뺀 줄은 끝줄이 번호로 댄다. 잘린 곳에
  있던 내용(실패한 시험의 수 등)은 보이지 않을 수 있고 글자 수만 적힌다. 실패는 발주의 종결 검사(`dispatch close`)가 행을 다시 돌려
  잡는다.
- 아주 긴 한 줄을 이어 읽는 명령은 `cut -c`로 글자를 센다. GNU `cut`은 바이트로 세므로, Linux에서는 ASCII가 아닌 줄의 조각이 겹치고
  글자가 깨질 수 있다.
- 이름에 개행이 든 파일의 핵심은 한도보다 길어질 수 있다.
- 글의 경로는 판정의 시간 한도가 끝난 뒤에 적는다. 상태 폴더가 응답이 없는 마운트에 있으면 통과한 Write의 답이 늦는다. 상태 폴더 자체가
  링크이면 아무것도 적지 않는다.
- `.claude` 폴더 안의 글은 전부 들어온다. 그래서 기본값인 `.claude/reports`에 기록을 두는 프로젝트의 기록에는 핵심이 없다.
- 통째 Read가 거부되고 28,000바이트를 넘는 글에는 핵심이 없다. 거부 글이 목차와 끝을 여는 법을 준다.
- 전문을 달라고 한 턴의 표지는 사용자가 다시 쓸 때까지, 길어야 60분 이어진다. 서브에이전트의 알림이 연 턴에도 이어진다. 지워지지 않은
  표지는 60분이 찰 때까지 남는다.
- 핵심만 본 파일에도 Write와 Edit이 통과한다. 일부만 읽은 파일도 그렇다.
- 보고 턴 표지 폴더 `~/.claude/state/report-turn`이 링크이면 Stop 훅이 표지를 지우지 않아 60분까지 남는다.
- SubagentStop에서 팀원의 턴은 전사가 다음을 모두 보여 줄 때만 상대 넘김 턴이다: 그 턴에 받은 메시지가 모두 아는 상대(이 팀원이 보낸 적이 있는 이름 가운데 `main`과 `team-lead`가 아닌 것)의 `teammate-message` 태그로 왔고 태그 밖에 글이 없으며 태그마다 `teammate_id`가 꼭 하나이고, 그 턴에 보낸 메시지가 모두 `main`·`team-lead`가 아닌 수신자를 적었고 전달됐으며(오류 없는 도구 결과), 마지막 메시지 뒤에 아는 상대에게 보냈다. 그런 반환은 확인 방법 표기 검사와 가리킴 검사 없이 `peer_return_lines`와 `peer_return_chars`(기본 5줄과 300자, `return_lines`나 `return_chars`가 더 작으면 그 값)로 제한되고, 넘으면 누구에게 무엇을 넘겼는지만 쓰고 메인 세션이 알아야 할 것은 SendMessage로 보내라는 요청과 함께 한 번 돌려보낸다. `return file:` 줄이 있는 반환, 읽을 수 없는 lean 상태, 찾지 못하거나 읽지 못한 전사, 그 밖에 조금이라도 알 수 없는 경우는 지금의 한도를 받는다. SubagentHandback은 이 판정을 하지 않으므로 auto 권한 모드에서는 동작하지 않는다. `/devenv:doctor`는 잘리거나 잘못된 `peer_return_*` 값을 보고하지 않고, 훅의 stderr 줄이 알린다.
- 반환 게이트는 SubagentStop과 SubagentHandback에서만 동작한다. 같은 반환이 idle 알림의 `result`로 메인 스레드에 다시 들어올 수 있고(에이전트를 다시 깨우면 네 번까지 들어온 일이 있다), 게이트는 그 사본을 저장하지도 줄이지도 않는다.
- 프롬프트 기록은 누가 보냈든 레인의 활동으로 센다. 보고 턴이 시작된 뒤 다른 팀원이 보낸 메시지로 깨어난 팀원은 메인 스레드가 띄우거나 깨우지 않았어도 그 반환 알림을 받은 턴이 끝날 때까지 메인 스레드의 Read 제한을 붙잡는다(길어야 60분).
- 다른 플러그인의 Stop 훅이 같은 정지를 막으면 이 훅은 이미 보고 턴 표지를 지운 뒤다. 그래서 이어지는 턴에는 보고 턴의 Read 제한이 없다.
- lean 모드가 꺼져 있으면 반환 게이트는 아무것도 판정하지 않지만 이벤트에 글자 수(chars)가 그대로 남는다(개발자 모드에서만).
- 점이 든 에이전트 id(영문자·숫자·`_`·`-` 밖의 글자가 든 id)의 반환은 판정하지만 저장하지 않는다.
- 빈 반환은 빈 파일로 저장된다. 저장본이 모두 지워진 `returns/` 아래 세션 폴더는 빈 폴더로 남는다.
- 지적이 0건인 검수 타입의 보통 반환은 결과 줄이 없지만, 표기가 없으면 게이트가 한 번 돌려보낸다. 게이트는 `H n · M n · L n` 줄만 보고 면제하지 않는다.
- 세션 한정 항목은 최근 32개만 남는다. 가장 오래된 항목부터 지운다.
- 메인 세션 자신의 보고 길이는 규약으로 남는다.
- 플러그인 경로에 공백이 있으면 `allowed-tools` 일치가 실패할 수 있다.
- 대화형 세션에서 스킬의 스크립트 줄이 승인 창을 여는지는 확인하지 않았다. 헤드리스 실행에서만 확인했다.
- `bin/devenv-py`가 POSIX 셸 스크립트라 Windows는 지원하지 않는다.
- 강제가 컨텍스트를 얼마나 아끼는지는 재지 않았다. 개발자 모드는 강제가 동작한 횟수를 기록하고, 아낀 양은 기록하지 않는다.
- 릴리스 시험은 `CHANGELOG.md` 맨 위 버전, `plugin.json` 버전, `run_log.VERSION`이 같은지 확인한다. 내용이 바뀌었는데 버전이 그대로인 릴리스는 잡지 못한다.
- 컨텍스트 정지 훅은 `window`가 없으면 창 크기를 추정한다. Claude Code 2.1.321은 5세대 sonnet·haiku·opus와 최상위 모델의 창을 1,000,000토큰(`modelUsage.contextWindow`)으로 보고한다. 4.6 이후 규칙은 공개된 모델 표를 따른다. 창 크기가 다른 모델은 `## context-guard`에 `window:`를 적는다.
- 압축 지점은 `~/.claude/settings.json`에서만 읽는다. 다음은 읽지 않는다.
  - 프로젝트 settings
  - 환경 변수 `CLAUDE_CODE_AUTO_COMPACT_WINDOW`·`CLAUDE_CODE_MAX_CONTEXT_TOKENS`
  - Claude Code가 `auto`일 때 모델별로 조정해 캐시하는 창
  - 일부 모델의 실험 창
- 그런 이유로 창이 더 작아지면 `## context-guard`에 `window:`를 직접 적는다. 최대 출력이 20,000토큰보다 작은 모델은 훅의 가정보다 조금 늦게 압축한다.
- 가드는 턴 끝(Stop)에서만 잰다. 압축은 턴 중간에도 일어난다. 200,000토큰 창에서 여유 2는 약 6,000토큰이다. 한 턴에 그보다 많이 늘면 가드가 보기 전에 압축될 수 있다. 여유를 넓히려면 `block`을 낮춘다.
- Claude Code 2.1.321은 이번 턴의 마지막 assistant 기록을 전사에 쓰기 전에 Stop을 부른다(헤드리스 실측, 1.5초 안에 나타남).
- 훅은 전사의 마지막 assistant 글이 Stop 입력의 `last_assistant_message`와 같아질 때까지 0.1초 간격으로 최대 2초 다시 읽는다. 끝내 같아지지 않으면 읽은 값으로 판정하고(요청 하나만큼 늦음) stderr에 `transcript stale` 1줄을 낸다.
- 2.1.321 헤드리스 실측으로 확인한 것은 다음과 같다.
  - 두 훅이 불린다.
  - `context N%`는 `Stop says: context N%`로 보인다.
  - 차단을 받아들여 모델이 차단 문구를 `Stop hook feedback:`으로 받고 한 턴 더 돈다. 다음 Stop은 `stop_hook_active`다.
  - 서브에이전트 종료는 `SubagentStop`만 부른다.
  - lean 메모가 모델 컨텍스트에 들어간다.
- 아직 확인하지 못한 것은 다음과 같다.
  - 대화형 세션의 전사 쓰기 시점
  - 붙여 넣은 글 표지가 대화형 `UserPromptSubmit` 입력에 들어가는지
  - in-process 팀원의 Stop
  - 두 Stop 훅이 동시에 막을 때 Claude Code가 합치는 방식
- 다른 플러그인이 컨텍스트 사용량으로 턴 종료를 막는 Stop 훅을 함께 설치하면 둘 다 막을 수 있다. 다른 훅이 먼저 막은 턴의 다음 Stop은 `stop_hook_active`로 들어오므로 devenv 가드는 통과시킨다.
- `context N%` 알림은 사용자에게 보인다. 모델이 보는지는 재지 않았다.
- 보고 턴에도 Bash로 파일을 읽는 것은 거부하지 않는다. 보고 턴 판정은 Read 호출만 본다.
- 메시지 어디에든 보고 구절이 있으면 보고 턴이 된다. 일을 맡기는 메시지(예: 「발주를 끝까지 진행하고 마지막에 전체 보고 해줘」)도 같다. 그 턴에 띄우거나 깨운 서브에이전트가 있으면 그 반환 알림을 받은 턴이 끝날 때까지, 길어야 60분 동안 메인 스레드는 읽기 계획만 Read할 수 있다. 거부 문구가 이를 알린다.
- `claude -p`(Claude Code 2.1.321)로 한 번 쟀다. 서브에이전트가 메인에 보내는 SendMessage는 서브에이전트 안에서 PreToolUse를 발화하고, 메인에는 UserPromptSubmit 프롬프트(`<agent-message …>`)로 들어온다. 백그라운드 작업의 완료 알림도 UserPromptSubmit 프롬프트(`<task-notification>`)로 들어온다. 둘 다 길이를 막는 훅은 없다. idle 알림의 `result`에 훅이 발화하는지는 재지 못했다.
- 전체 응답 키워드와 질문 판정은 낱말 일치다. `status`나 `remaining`이 든 지시도 질문으로 친다. 목록의 낱말도 물음표도 없는 질문은 놓친다.
- `## context-guard` 절을 바꾸는 Write·Edit·Bash 호출은 거부된다. 그래도 `~/.claude/devenv.local.md`를 바꿔치는 `cp`·`mv`로는 `off: true`를 넣을 수 있다. doctor가 이를 보여 준다.
- 교차 검증의 읽기 판정(`judge_command_text`)은 닫힌 표의 명령·플래그·글자만 인정한다. ASCII 밖 글자(한글 이름 등)나 따옴표 안 탭이 든 이름의 파일을 읽으면 작업 폴더 안이어도 인정하지 않는다(받아들인 거짓 불인정). 글롭·변수·반복문·인터프리터·표 밖 명령도 인정하지 않는다. `rg`는 검색 경로 윗폴더들의 ignore 파일과 git 전역 제외 파일도 스스로 읽는다(그 내용은 출력에 나오지 않으므로 명령 표는 바꾸지 않았다).
- 증거 보호가 읽지 못하는 경로(실행 중에 만든 경로, 스크립트 파일)로는 면제 행·회차 장부 행·전사 줄을 여전히 쓸 수 있다. `--verify-transcript`와 settings의 deny 줄이 이 경로를 좁힌다(「증거 보호」 참고).
- 모델이 실행 중에 만든 경로, 폴더 부분의 glob, 스크립트 파일로 검토 회차 예약 파일을 여전히 지울 수 있다. 이름 glob, state 폴더에 대한 `find -delete`·`git clean`·`git stash -a`·`xargs`·`rsync`는 거부한다(「증거 보호」 참고).
- 훅이 읽는 파일이 정규 파일이 아니면 열지 않는다. 대상은 FIFO·장치·소켓·폴더와 그리로 가는 링크다. 그 파일은 읽을 수 없는 파일로 보므로 훅이 멈추지 않는다. 이런 증거 봉인은 손상된 봉인이라 `seal lost`로 종료를 막는다. lean 상태 파일은 경로로 검사한 뒤에 읽는다. 그래서 그 사이에 FIFO로 바뀌면 훅이 여전히 기다릴 수 있다. 검토 회차 장부 등 몇몇 파일은 아직 이렇게 검사하지 않는다.
- `lanes return`은 `return_lines`와 `return_chars` 값과 상관없이 한 쪽에 30줄과 2,500자까지만 출력한다. 서브에이전트가 부르면 서브에이전트는 레인 장부를 바꿀 수 없다는 문구로 거부된다.
- 메타 파일이 없거나 읽을 수 없는 팀원은 PreToolUse 가드가 타입을 알 수 없으므로, 구현 tier의 판정문 쓰기 거부가 닿지 않고 검수 팀원의 판정문 heredoc도 면제를 받지 못한다. 가드는 `agent_type`으로 정의를 찾지 못할 때만 그 파일을 읽는다. 팀원은 `agent_type`이 레인 이름이라 이 경우에 든다. 파일은 서브에이전트가 시작한 뒤 아주 짧은 시간 뒤에 쓰이므로 그 전의 호출도 타입을 알 수 없다.
- `dispatch close --triage`는 커밋이 지적을 고쳤다는 말과 메인 세션이 적은 부류를 그대로 믿는다([발주 종결](#발주-종결) 참고).
- `dispatch plan`은 시험 파일의 날 본문에서만 쓰기 목록 파일 이름을 맞춘다. 문자열 안의 이스케이프로 경로를 쓴 시험(`"lib\x2ffoo.py"`)은 C1에 들지 않는다.
- `dispatch plan`은 쓰기 목록에 준 경로의 이름으로만 맞춘다. 목록의 링크가 가리키는 파일 이름만 쓰고 링크 이름은 쓰지 않는 시험은 C1에 들지 않는다.
- `dispatch plan`은 이름을 맞추려고 시험 파일을 통째로 읽으므로, 수 GB짜리 시험 파일은 메모리를 다 써서 plan을 멈출 수 있다.
- `dispatch plan`의 C1 파일 집합은 틀의 제안일 뿐이다. `dispatch order`와 `dispatch close`는 그 집합을 다시 계산하지 않으므로, C1을 손으로 쓰거나 줄인 발주는 빠진 파일이 있어도 봉인되고 종결된다.
- `dispatch plan`은 쓰기 목록 파일 이름을 다루는 시험만 더한다. 바뀐 모듈을 import하는 스크립트를 실행하는 시험이나 `scripts` 밖 폴더를 glob으로 통째로 읽는 시험은 C1에 들지 않는다.

## 라이선스
MIT다. [LICENSE](LICENSE)를 본다.
