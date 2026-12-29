# devenv 청사진

[English](blueprint.md) | 한국어

이 문서는 devenv의 전체 설계를 소유한다. 무엇을 위한 것인지, 부품이 어떻게 맞물리는지, 어떤 순서로 쓰는지를 다룬다. 인자·종료 코드·설정 범위는 [README](../README.ko.md)에 두고, 이 문서는 되풀이하지 않고 링크로 가리킨다. 되풀이를 허용하는 것은 넷이다. 목표 문장, 네 가지 일, 1절 표의 상태 값, 3절의 한 줄 원칙이다. 이 문서가 그 넷을 소유하고, README와 `CLAUDE.md`는 같은 글을 싣는다. `CLAUDE.md`는 상태 값을 아직 만들지 않은 것의 요약으로만 싣는다. 왜 이렇게 동작하는지는 [docs/article.ko.md](article.ko.md)가 설명한다.

## 1. 요약: 플러그인 하나가 어디서나 같은 Claude Code 환경을 세우고 규칙을 장치로 지킨다

**devenv는 메인 세션이 일을 발주하고 서브에이전트를 끊기지 않게 돌리는 밑바탕을 만든다. 큰 프로젝트는 이 밑바탕 위에 자기 하네스와 멀티에이전트 규칙을 세우고, 그것을 맨바닥에서 새로 깎지 않는다.**

밑바탕은 네 가지 일을 한다.

1. **발주**: 요청에 등급을 매기고, 그 등급의 절차가 일을 맡기는 발주문을 만든다.
2. **계속 돌리기**: 서브에이전트가 병렬로 돌고, 막다른 길을 만나지 않으며, 메인 세션이 붙들어 줄 필요가 없다. 반환·검토·종결은 기계 검사로 매듭짓는다. 메인이 고리로 띄운 단위에서는 지적과 수정을 두 레인이 직접 주고받고 메인은 마지막 반환 하나를 받아 회차를 기록한다. 기본 절차로 삼을지는 다섯 단위를 잰 뒤 정한다. 고리 밖의 바깥 판정 한 번은 남는다.
3. **세션 잇기**: 컨텍스트가 차면 핸드오프가 같은 일을 다음 세션에 넘긴다.
4. **프로젝트가 올라설 자리**: 공통은 엔진 기본값이고, 프로젝트는 값을 바꾸고, 엔진이 이름 붙인 자리에 항목을 더하고, 장치 하나를 같은 계약의 자기 도구로 바꿔 끼운다.

이 절은 목표 문장과 아래 표의 상태 값을 소유한다. `README.ko.md`와 `CLAUDE.md`는 같은 글을 싣는다.

| 일 | 장치 | 상태 | 읽을 곳 |
|---|---|---|---|
| 1. 발주 | 발주문의 틀(`dispatch plan`), 발주문 검사와 봉인(`dispatch order`), Agent 게이트, 종결 검사(`dispatch close`), 병합(`dispatch merge`), 등록부(`records`) | 일부만 된다. 쓰기 목록에서 등급 안을 내고, 그 절차의 단계와 역할마다의 레인을 내고 역할 줄을 채운 구현 발주문의 틀을 쓰고, 등급이 요구하는 검토 구조를 검사하고, 닫힌 발주를 병합해 기록한다. 만들지 않은 것: 요청에서 등급을 정하는 것, 호출의 타입이 발주문의 역할 줄과 맞는지 견주는 것, 올린 등급의 근거를 요구하는 검사, 여러 단위가 기대는 결정의 기록 | 6.9절과 8절(「아직 만들지 않은 것」), [발주문 검사](../README.ko.md#발주문-검사) |
| 2. 계속 돌리기 | 레인 장부와 Stop 훅의 레인 검사, 검토 회차 장부와 구조 검토, 회신 길이 게이트 | 일부만 된다. 레인 검사·회차 장부·구조 검토·구현 레인과 검토 레인의 고리 시작(`pair start`, 상태는 `next`가 말한다)은 되고, 회신 길이 게이트는 lean 모드가 켜진 동안만 동작한다. 만들지 않은 것: 메시지로 레인에 맡긴 일의 기록, 엔진의 반환 처리, 긴 실행을 기다리는 길 | 4.5절과 4.7절, [레인 장부](../README.ko.md#레인-장부), [검토 회차](../README.ko.md#검토-회차) |
| 3. 세션 잇기 | `/devenv:handoff`, `/devenv:resume-handoff`, 컨텍스트 정지 훅 | 된다. lean 모드와 상관없다 | 4.4절과 6.4절, [핸드오프와 재개](../README.ko.md#핸드오프와-재개) |
| 4. 프로젝트가 올라설 자리 | 규칙 층과 덮어쓰기 지점, `/devenv:setup`이 놓는 기본 묶음, `## project-off`, 진입 스크립트 | 일부만 된다. 규칙 층·기본 묶음·기계 setup과 `points` 표(덮어쓰기 지점마다 지금 쓰이는 값과 그대로 두면 일어나는 일)는 된다. 만들지 않은 것: 값을 묻고 써 주는 프로젝트 setup, 더 많은 자리에 항목을 더하는 것, 장치를 프로젝트 자체 도구로 바꿔 끼우는 것 | 3절, 6.2절, 6.5절, 6.6절, [규칙 층](../README.ko.md#규칙-층), [기본 묶음](../README.ko.md#기본-묶음) |

요청 하나는 한 줄을 따라 흐른다. 요청, 등급, 절차, 발주, 실행, 반환, 검증, 기록, 병합의 순서다. 줄 옆에서 셋이 줄을 받친다. 핸드오프가 세션을 넘기고, lean 모드가 메인 세션의 컨텍스트를 작게 유지하고(기본으로 켜져 있고, 사용자가 끈 곳에서만 멈춘다), 레인 장부가 레인이 잊히지 않게 한다. 6.9절은 단계마다 엔진이 만들거나 검사하는 것, 메인 세션이 판단하는 것, 지금 만들어진 것을 적는다. 메인 세션은 계획하고 판단하고 발주문을 쓴다. 길거나 토큰이 많이 드는 일은 그 일에 맞는 model·effort의 레인에 맡기고, 실패한 레인은 한 단계씩 올린다. 이것은 라우팅 규칙의 문장이다. 메인 세션이 일을 직접 하는 것을 막는 훅은 없다.

엔진 기본은 바깥 것 없이도 완결된 틀이다. 메인 세션이 발주하고 등록부에 기록하고, 회차 장부가 피드백 루프를 세고, 스크립트가 기계로 검사하고 검증하고, 등급에 따라 둘째 레인이 올라간다. 다른 벤더의 검토자나 외부 오케스트레이션 도구 같은 외부 수단은 그 틀 안에 자리와 가이드만 있다. 엔진 기본이 아니다. 사용자나 프로젝트가 setup에서 하나씩 고르고, 기본값은 모두 「선택 안 함」이다. 프로젝트가 세우는 것은 이 기본 위에 서고, 기본의 빈 곳을 메우지 않는다.

devenv는 스킬 8개와 훅 등록 12개를 담은 Claude Code 플러그인이다. 여러 머신·여러 프로젝트에서 Claude Code를 쓰며 어디서나 같은 작업 환경을 원하는 사람을 위한 것이다. 네 가지 일은 세 가지 수단으로 이룬다.

- 공용 기본 묶음을 `~/.claude`에 놓고 플러그인 버전마다 최신으로 유지한다. 묶음은 규칙 파일·에이전트 정의·연결 명령 1개·진입 스크립트·`CLAUDE.md` 표시 블록이다. 사용자가 동의한 뒤에만 놓는다. 넷째 일의 수단이다.
- 작업 규칙을 장치로 바꾼다. 장치는 거부하거나 막는 훅과 검사하는 스크립트다. 지침 파일에 문장으로만 있는 규칙에는 기대지 않는다. 첫째와 둘째 일의 수단이다.
- 한 세션이 알던 것을 핸드오프 파일로 다음 세션에 넘긴다. 세션이 끝나도 결정이 사라지지 않는다. 셋째 일의 수단이다.

프로젝트는 엔진이 아니라 자기 층을 바꾼다. 사용자 층과 프로젝트 층이 엔진 기본값의 이름 붙은 지점을 덮어쓰고, 그 가운데 몇 지점은 항목을 더할 수 있다. 다른 자리에 더하는 것과 장치를 프로젝트 자체 도구로 바꿔 끼우는 것은 아직 만들지 않았다(8절).

## 2. 풀려는 문제: 문장으로만 있는 규칙은 지켜지지 않으므로 문제마다 장치를 둔다

| 문제 | 무엇이 잘못되는가 | 장치 |
|---|---|---|
| 문장으로만 적은 규칙은 지켜지지 않는다 | 「필요한 줄만 읽는다」 같은 규칙이 대체로 지켜지다가, 비용이 가장 클 때 깨진다 | 거부하거나 바꾸는 훅(큰 Read, 큰 Bash 출력, 긴 서브에이전트 회신). lean 모드가 켠다 |
| 세션이 끝나면 맥락이 사라진다 | 결정과 이유, 버린 방법, 실행 중인 일의 상태가 다음 세션에서 빠진다 | `/devenv:handoff`가 검사를 통과한 핸드오프 파일 하나를 쓴다. `/devenv:resume-handoff`가 그 파일을 읽고 실행 중인 일을 확인해 브리핑한다 |
| 핸드오프보다 압축이 먼저 온다 | 컨텍스트가 차면 Claude Code가 대화를 압축하고, 세션은 넘기기 전에 세부를 잃는다 | 컨텍스트 정지 훅이 압축 지점 전에 턴 종료를 막고 `/devenv:handoff`를 요구한다 |
| 메인 세션이 직접 일해 컨텍스트가 찬다 | 파일 내용과 긴 보고가 세션이 끝날 때까지 메인 대화에 남는다 | 지침 파일 없이 시작하는 tier 에이전트 정의, 모든 서브에이전트 호출에 model·effort(그 값을 담은 이름도)를 요구하는 Agent 게이트, 회신 길이 게이트 |
| 검토가 합의한 회차를 넘어 돈다 | 수정과 재검토가 되풀이되는데, 몇 회차가 돌았고 무엇이 나왔는지 아무도 기록하지 않는다 | 검토 회차 장부. `review record`가 판정문마다 회차를 센다. 판정문이 기록되지 않았거나, 상한을 넘었는데 사용자의 「예」 기록이 없으면 Agent 게이트가 다음 검토 호출을 거부한다 |
| 발주문이 검사 없이 나간다 | 호출하는 순간에 검사를 돌리는 장치가 없어 발주문이 프로젝트 자체 검사를 건너뛴다 | 발주문 검사. 프롬프트가 발주문 파일을 적은 호출에서 Agent 게이트가 `## dispatch-check` 명령을 실행하고, 0이 아닌 종료 코드면 거부한다 |
| 대기 중인 일이 근거 없이 서 있다 | 남은 작업 표의 행이 뒤에 아무것도 없이 「나중에」로 기다린다 | 레인 장부. 대기 행마다 엔진이 확인하는 근거와 차단 사유를 적고, 근거가 맞지 않는 동안 Stop 훅이 막는다 |
| 손으로 쓴 표가 장부와 어긋난다 | 손으로 옮긴 표가 끝난 행을 남기거나 아직 기다리는 행을 빠뜨린다 | 장부의 현재 끝 줄로 끝나지 않거나 행 수가 끝 줄과 다른 남은 작업 표를 Stop 훅이 막는다 |
| 머신마다 설정이 달라진다 | 규칙 파일·에이전트 정의·명령이 머신마다 다르다 | `/devenv:setup`이 적용하고 세션 시작 때 최신으로 유지하는 기본 묶음. `/devenv:doctor`가 설치를 점검한다 |
| 증거를 그 증거의 대상인 모델이 고칠 수 있다 | 도구 호출로 바뀐 전사·면제 행·회차 장부 행·레인 장부 줄·설치된 플러그인 코드는 거짓 근거로 검사를 통과시킨다 | 증거 보호가 그것을 바꾸는 도구 호출을 거부한다. 링크와 권한 변경도 포함한다. 행과 줄은 엔진 명령이 쓰고, 장부를 바꾸는 명령은 메인 세션만 실행한다 |
| 자체 게이트가 있는 저장소가 두 번 판정받는다 | 자체 Agent 게이트나 레인 검사를 아직 쓰는 저장소에서 호출 하나, 턴 종료 하나에 판정이 둘 나온다 | 사용자 층의 `## project-off`가 그 저장소에서만 엔진의 Agent 게이트나 레인 검사를 끈다. 장치가 동작했을 자리마다 꺼졌다고 알린다 |

## 3. 설계 원칙: 규칙은 엔진이 갖고 값은 층이 갖는다

**하네스의 틀과 방향은 통제하고, 그 안에서 모델은 자율로 판단한다.** 전부를 통제하지 않고 조이지 않는다. 통제 장치는 그것이 지키는 일보다 커지지 않아야 한다. 통제는 문장이 아니라 기계로 검증하는 체크리스트와 스크립트로 세운다.

아래 원칙은 모두 이 저장소의 코드가 지킨다.

- **공통 동작은 엔진에 있고, 프로젝트는 엔진이 이름 붙인 자리에서만 값을 바꾸고 항목을 더하고 장치를 바꿔 끼운다.** 프로젝트 층에는 목록에 있는 덮어쓰기 지점만 둘 수 있다. 목록은 `scripts/rules_layer.py`에 있다. 핸드오프 지점 4개·cycle 지점 14개·`lean-limits`·`paths`·`worker-rules`·`priority`·`premise`·`second-judgment`·`grade-gates`·`live-gate`·`lanes`다. 그 밖의 `## ` 절은 `WARNING: rules file section outside override points`를 출력하고 적용하지 않는다. 몇 지점은 항목을 더할 수 있다. `dispatch-check`의 명령, `worker-rules`의 규칙, `premise`의 `rule-files:` 줄, `grade-gates`와 `live-gate`의 경로다. 조이거나 판정에 닿지 않는 더하기는 프로젝트 층, 막던 것을 지나가게 하는 더하기와 교체는 사용자 층이다. 이 경계는 앞으로 만들 자리의 규칙이고 지키는 코드는 아직 없다. 역할의 레인을 고르는 것(`second-judgment`, `lanes`)은 교체가 아니라 값이다. 장치를 프로젝트 자체 도구로 바꿔 끼우는 이름 붙은 자리는 아직 없다(8절).
- **층은 셋이고 뒤 층이 이긴다.** 순서는 엔진 기본값, 사용자 층 `~/.claude/devenv.local.md`, 프로젝트 층 `<toplevel>/.claude/devenv.local.md`다. 뒤 층이 적지 않은 것은 앞 층을 따른다. 몇 지점은 다르게 합쳐지고, 지점마다 그렇게 적혀 있다.

| 지점 | 층을 합치는 방식 |
|---|---|
| `worker-rules` | 두 층을 잇는다. 사용자 층이 앞이고 우선한다고 표시한다 |
| `priority` | 프로젝트 층의 절이 통째로 이긴다 |
| `lane-ledger` | 프로젝트 층은 값을 더 엄격하게만 바꾼다 |
| `review-rounds` | 회차 상한(`rounds:`, 저장소 하나는 `<절대 경로>: rounds <n>`)은 사용자 층이 정하고, 프로젝트 층은 낮추기만 한다. `dispatch close --triage`를 여는 `judge-triage: on`은 사용자 층에서만 읽는다 |
| `dispatch-check` | 모든 층의 `command:` 줄을 실행한다. 프로젝트 층은 검사를 더할 수만 있고 사용자 층의 검사를 뺄 수 없다 |
| `lean-limits` | 값은 기본값의 4배까지만 올릴 수 있다 |
| `premise` | 프로젝트 층은 `rule-files:` 줄을 더하기만 할 수 있다 |
| `second-judgment` | 프로젝트 층에서만 읽는다. 사용자 층의 절은 읽지 않고 경고한다 |
| `grade-gates`·`live-gate` | 프로젝트 층에서만 읽는다. 사용자 층의 절은 읽지 않고 알림 줄을 낸다 |
| `lanes` | 프로젝트 층에서만 읽고, 기본 묶음에 든 엔진 기본표 위에 덮는다. 사용자 층의 절은 읽지 않고 경고한다 |
| `live-install` | 사용자 층에서만 읽는다. 프로젝트 층의 절은 읽지 않는다 |

- **프로젝트 층의 세 절은 추적 파일에 둘 수 있다.** 프로젝트 층의 `## paths`, `## grade-gates`, `## live-gate`는 git이 추적하는 `.claude/devenv.md`에도 둘 수 있어서, 모든 클론이 그 저장소의 기록 자리, 게이트 경로, 실물을 요구하는 경로를 얻는다. 이 파일은 주 작업 트리의 것을 읽고(연결된 작업 트리에서도 그렇다), git 밖에서는 읽지 않는다. 세 절은 저마다 로컬 `.claude/devenv.local.md`에 그 절이 없을 때만 이 파일에서 읽는다. 이 파일의 다른 절은 읽지 않는다.
- **가드를 끄거나 약하게 하는 설정은 사용자 층에서만 읽는다.** 해당하는 설정은 다음과 같다. 프로젝트 파일에서는 읽지 않는다. 프로젝트 파일은 모델이 날마다 고치는 저장소에 있기 때문이다. 예외는 하나다. `lean-limits`는 프로젝트 층이 기본값의 4배까지 올릴 수 있다.
  - `## context-guard`·`## project-off`·`## lean-full-keywords`·`## doctor-settings`·`## cross-critic`
  - `## lane-ledger`의 `off: true`, `## worker-rules`의 `project: off`
- **사용자 층의 가드 설정은 손으로만 고친다.** 여덟 절(`context-guard`·`lane-ledger`·`project-off`·`dispatch-check`·`review-rounds`·`cross-verify`·`baseline-skip`·`live-install`)이 대상이다.
  - 그 절을 바꾸는 모델의 Write·Edit 호출을 거부한다.
  - 사용자 층 파일과 그 절의 낱말을 함께 적은 Bash 명령도 거부한다. 서브에이전트에도 같다.
  - 프로젝트의 `.claude/devenv.local.md`는 계속 쓸 수 있다.
- **증거는 엔진 명령만 쓴다.** 검토 회차 면제 행은 `exempt-record`가 쓴다. 회차 장부 행과 판정문 보관본은 `review record`가 쓴다. 레인 장부 줄은 `lanes` 명령, 반환 길이 훅, Stop 훅이 쓴다. 기본 묶음 상태는 묶음 스크립트가 쓴다. 세션 전사는 Claude Code가 쓴다. 증거 보호는 이것을 바꾸는 도구 호출을 모두 거부한다.
  - 서브에이전트는 장부를 읽을 수만 있다. 회차 기록과 레인 장부 변경은 메인 세션만 한다.
- **판정할 수 없으면 그렇다고 알린다. 조용히 넘어가지 않는다.** 무엇을 하는지는 잘못 통과시켰을 때의 비용에 따라 다르다.

| 장치 | 판정할 수 없을 때 |
|---|---|
| 증거 보호 | 보호 대상(사용자의 `~/.claude`, 면제 파일, 회차 장부와 보관본, 묶음 상태)을 적은 호출은 거부한다. 다른 호출은 stderr 한 줄과 함께 진행한다. 훅이 다른 곳에서 실패하거나 시간이 다한 서브에이전트 호출은 무엇을 적었든 거부한다 |
| Agent 게이트 | `the Agent gate cannot judge this call:`과 무엇이 깨졌는지를 적고 호출을 거부한다. 판정 없이 진행하는 것은 게이트가 꺼진 곳과 묶음 상태 파일이 없는 곳뿐이다 |
| 검토 회차 세기(Agent 게이트의 일부) | 읽을 수 없는 회차 장부나 판정문은 거부다. git 저장소 밖에는 장부를 둘 곳이 없어 회차를 세지 않고, 알림 한 줄과 함께 호출을 진행시킨다 |
| 발주문 검사(Agent 게이트의 일부) | 시작하지 못하거나 훅 시작 뒤 300초 안에 끝나지 않은 명령은 거부다. 훅은 `timeout` 360초로 등록한다. PreToolUse 훅 자체가 시간 초과로 끝나면 Claude Code가 호출을 진행시키기 때문이다 |
| 컨텍스트 정지 훅 | stderr 한 줄과 함께 턴 종료를 진행시킨다 |
| 레인 검사 | 턴 종료를 진행시키고, 고칠 때까지 매 종료마다 `[devenv] lane check error …`를 보여 준다. 깨진 장부 줄이나 읽을 수 없는 표지는 알림에 적고, 빈 것으로 읽지 않는다 |
| lean 훅 | 읽을 수 없는 lean 상태 파일은 꺼짐이 아니라 `unknown`이다. 훅은 켜짐처럼 판정하고 보이는 경고를 낸다. 회신 길이 게이트는 정의를 읽을 수 없는 에이전트를 파일을 쓸 수 있는 쪽으로 친다 |
| 게이트 안의 진입 스크립트 | 종료 코드 4(엔진 없음)는 차단이다. `--gate`는 0이 아닌 종료 코드를 모두 2로 바꾼다. PreToolUse 훅은 2에서 막는다 |

- **엔진은 특정 프로젝트의 이름을 갖지 않는다.** 엔진이 아는 경로 키는 `improve_root`·`artifacts_root`·`records_root` 세 개다. 프로젝트의 다른 파일 이름은 그 프로젝트 층이 정한다. tier 에이전트 파일은 실행할 때 묶음 manifest에서 읽는다. 엔진 코드에 적힌 tier 이름은 둘째 판정 레인(`judge-xhigh`·`judge-med`·`judge-unit-max`)이다. 공개될 모든 파일에서 한 사람이나 한 프로젝트에 속한 이름·경로를 찾는 시험이 있다.
- **엔진 기본은 외부 수단 없이 완결되고, 외부 수단은 그 안에 자리만 있다. 사용자나 프로젝트가 켜고, 기본값은 없음이다.** `## cross-critic`에는 기본값이 없어 설정이 비어 있으면 엔진이 묻는다. cycle의 `external-critic` 지점은 어느 층이 켜기 전까지 꺼져 있다. `/devenv:cross-verify`는 사용자가 요청할 때만 돈다. 프로젝트는 둘째 판정을 바깥 검토 도구로 고를 수 있다(`## second-judgment`의 `lane: cross-critic`). 그러면 회차마다 교차 검증 실행기의 1단계가 답하고(`--area <verdict folder>/.xv`, `--name <name>-judge`, 뒤 회차 `<name>-judge-r<N>`), `review record`는 그 답을 실행기 원장에 남은 그대로일 때만, 판정 레인 회차와 같은 상한·면제·구조 검토 판정 아래에서 받으며, 실행기가 답을 내지 못하면 엔진은 다른 레인으로 떨어지지 않는다.

## 4. 다이어그램: 같은 시스템을 일곱 방향에서 본다

### 4.1 층 구조와 파일 위치

```mermaid
flowchart TD
    subgraph PLUG["플러그인 폴더 (CLAUDE_PLUGIN_ROOT)"]
        ENG["엔진 기본값<br/>scripts/rules_layer.py · skills/*/SKILL.md"]
        BUN["기본 묶음<br/>baseline/manifest · baseline/files/ · claude-md-block.md"]
        HKS["hooks/hooks.json · scripts/ · bin/devenv-py"]
    end
    subgraph HOME["사용자 폴더 ~/.claude"]
        UL["사용자 층<br/>devenv.local.md"]
        PLACED["기본 묶음이 놓은 것<br/>rules/ · agents/ · commands/ · scripts/devenv_engine.py<br/>CLAUDE.md 블록"]
        STATE["state/ · handoffs/ · backups/ · logs/"]
    end
    subgraph PROJ["프로젝트 toplevel"]
        PL["프로젝트 층<br/>.claude/devenv.local.md"]
        PH["프로젝트 훅과 게이트 도구<br/>.claude/settings.json"]
    end
    ENG -->|"덮어쓰는 쪽"| UL
    UL -->|"덮어쓰는 쪽"| PL
    BUN -->|"/devenv:setup, 그 뒤 SessionStart"| PLACED
    HKS -->|"쓴다"| STATE
    PH -->|"부른다"| PLACED
```

- 「덮어쓰는 쪽」 실선은 층 순서다. 값을 적은 곳에서는 뒤 층이 이긴다.
- 기본 묶음은 동의한 뒤에만 `~/.claude`에 복사한다. 그 뒤 사용자가 고친 파일은 사용자 것으로 남는다.
- 프로젝트 훅은 기본 묶음이 놓은 진입 스크립트 `devenv_engine.py`로만 엔진에 닿는다.

### 4.2 구성 요소 지도

```mermaid
flowchart LR
    subgraph SKILLS["스킬 (8)"]
        SH["handoff · resume-handoff"]
        SL["lean · lean-off"]
        SC["cycle · cross-verify"]
        SD["doctor"]
        SS["setup"]
    end
    subgraph HOOKS["훅 스크립트 (10)"]
        HR["hook_read"]
        HB["hook_bash"]
        HRT["hook_return"]
        HSS["hook_session_start"]
        HP["hook_prompt"]
        HC["hook_context"]
        HSA["hook_subagent_start"]
        HA["hook_agent"]
        HU["hook_usage"]
        HT["hook_tasks"]
    end
    subgraph SCRIPTS["엔진 스크립트"]
        ST["handoff_state · check_handoff · run_log"]
        DS["devenv_state"]
        RL["rules_layer"]
        LL["lane_ledger"]
        RE["review_exempt"]
        RR["review_rounds"]
        AD["agent_def"]
        BS["baseline_sync"]
        DR["doctor"]
        CC["cross_critic"]
        DC["dispatch_check"]
    end
    subgraph FILES["상태 파일"]
        F1["handoffs/ 파일"]
        F2["state/lean-mode.json"]
        F3["state/lanes/"]
        F4["state/devenv-baseline.json"]
    end
    SH --> ST
    SL --> DS
    SC --> CC
    SC --> RE
    SD --> DR
    SS --> BS
    SS --> CC
    ST --> F1
    DS --> F2
    LL --> F3
    BS --> F4
    HSS --> BS
    HC --> LL
    HA --> AD
    HA --> RR
    HA --> RE
    HA --> DC
    DC --> RR
    DC --> RL
    SC --> RR
    HOOKS --> RL
```

- 스킬은 설치 때 지정한 인터프리터로 `bin/devenv-py`를 거쳐 엔진 스크립트를 부른다.
- 모든 훅은 `rules_layer`로 설정을 읽는다. 예외로 `hook_usage`는 설정을 읽지 않는다. `hook_tasks`는 `## lean-limits`의 `task_rows`만 읽는다. Stop 훅은 `lane_ledger`의 레인 검사를 돌린다.
- 상태 파일마다 쓰는 스크립트가 정해져 있다. 보호 대상 파일을 바꾸는 도구 호출은 증거 보호와 lean 끄기 보호가 거부한다.
- `dispatch_check`는 `dispatch order`·`close`·`merge`·`live record`·`audit`를 담는다. 회차 장부와 층(`## grade-gates`와 `## live-gate` 줄 포함)을 읽는다. Agent 게이트는 층이 적은 `## dispatch-check` 명령(`dispatch order`가 그 하나다)으로 이 스크립트를 돌리고, 봉인 확인(규칙 5b)과 넘기는 경고 줄을 위해 스스로도 불러 읽는다.

### 4.3 한 턴: 어느 훅이 무엇을 보는가

```mermaid
flowchart TD
    IN["사용자 메시지"] --> P["UserPromptSubmit: hook_prompt<br/>lean 켜짐: 전체 응답 키워드나 질문이면 줄 상한을 푼다<br/>반환 알림과 다른 에이전트의 메시지는 읽지 않는다"]
    P --> T{"도구 호출"}
    T -->|"Read, Write, Edit, Bash"| R["PreToolUse: hook_read<br/>lean: 큰 Read<br/>항상: lean 끄기 보호, 증거 보호, 보호 절 일곱, 서브에이전트의 장부 변경"]
    R --> B["PostToolUse Bash, Read: hook_bash<br/>lean: 큰 출력을 앞부분과 파일 경로로,<br/>서브에이전트가 쓴 글을 핵심으로 바꾼다"]
    T -->|"TaskCreate, TaskUpdate"| TK["PreToolUse: hook_tasks<br/>lean: 80자를 넘는 할 일 제목과<br/>12줄일 때의 새 할 일을 거부한다"]
    TK --> T
    T -->|"Agent, Task"| A["PreToolUse: hook_agent<br/>위임 구조 선택 시: model, effort, 이름, fork 줄, 상향 근거 줄"]
    A --> RV["같은 훅: 검토 회차<br/>Verdict file 줄: 판정문 기록, 상한 안이거나 면제"]
    RV --> OC["같은 훅: 발주문 검사<br/>Order file 줄: dispatch-check 명령이 모두 0으로 끝남"]
    OC --> S["SubagentStart: hook_subagent_start<br/>레인 표지, CLAUDE.md를 안 읽는 에이전트에 worker-rules"]
    S --> E["SubagentStop 또는 SubagentHandback: hook_return<br/>lean: 줄이나 글자 한도를 넘는 회신을 한 번 돌려보낸다"]
    B --> T
    E --> T
    T -->|"턴 종료"| ST["Stop: hook_context"]
    ST --> CX["컨텍스트 검사<br/>70퍼센트부터 알림, block 수준에서 차단"]
    CX --> LC["block 수준 미만: 증거 검사와 레인 검사<br/>대기 행, 처리 안 된 반환(이것만이면 알림만), 유휴 백그라운드 실행, 끝 줄의 해시와 행 수, 손으로 쓴 표"]
    LC --> DONE["턴이 끝나거나 사유와 함께 막힌다"]
```

- 마름모는 갈림길이다. 상자마다 이벤트·스크립트·대상을 적었다.
- 「lean」은 lean 모드가 켜진 곳에서만 동작한다는 뜻이다. 증거 보호·Agent 게이트의 거부와 통과·worker-rules·Stop 훅은 lean 모드와 관계없다. Agent 게이트의 호출문 길이 안내만 lean 모드가 켜진 곳에서 붙는다.
- fork 줄은 `fork` 호출이 프롬프트에 넣어야 하는 줄이다. `fork`는 세션의 대화를 물려받는 서브에이전트다. 상향 근거 줄은 상향 tier의 정의가 요구하는 줄이다.
- `hook_agent` 상자 셋은 훅 한 번의 실행이다. 어느 단계에서 거부하든 서브에이전트가 시작하기 전에 호출이 멈춘다.
- 검토 회차 단계는 `Verdict file: <path>` 줄이 있는 프롬프트에만 동작한다. 발주문 검사는 `Order file: <absolute path>` 줄이 있는 프롬프트에만 동작한다.
- 턴을 다시 여는 반환 알림이나 다른 에이전트의 메시지는 사용자 입력이 아니다. 그래서 줄 상한을 풀지 않는다.
- SessionStart 훅은 첫 턴 전에 한 번 돈다. 4.6에 있다.

### 4.4 세션 수명: 압축 전에 넘긴다

```mermaid
flowchart TD
    W["세션 A가 일한다"] --> U{"Stop 때 컨텍스트 사용량"}
    U -->|"warn 미만"| W
    U -->|"warn 이상 block 미만"| N["context N% 알림, 10포인트마다 한 번"]
    N --> W
    U -->|"block 수준"| BL["Stop 차단: /devenv:handoff 실행"]
    BL --> H["/devenv:handoff<br/>handoff_state.py, 파일 쓰기, check_handoff.py"]
    W -->|"사용자가 넘긴다"| H
    H --> F["핸드오프 파일, 이력 줄, 상태 파일"]
    F --> RS["세션 B: /devenv:resume-handoff"]
    RS --> HS["handoff_state.py --resume<br/>이 프로젝트의 최신 파일을 고르고 continue를 출력한다"]
    HS --> C{"continue"}
    C -->|"yes: --c 있음, 기록 안 된 줄이 있어도"| GO["브리핑 뒤 Exact Next Step 실행"]
    C -->|"no"| WAIT["브리핑 뒤 사용자를 기다린다"]
```

- block 수준의 기본값은 94%다. Claude Code의 자동 압축 지점이 더 이르면 그 2포인트 앞으로 낮아진다. 채움 주기마다 2번까지 막는다. 채움 주기는 사용량이 `warn` 수준 미만으로 읽힌 정지에서 끝난다(`/compact`나 `/clear` 뒤).
- `continue: yes`는 인자(`--c`·`--continue`)만 만든다. 핸드오프 본문의 문장은 근거가 아니다.
- `/handoff` 시작 뒤 사용자가 보낸 메시지를 파일이 인용하지 않거나, 그 뒤에 한 일을 파일이 담지 않으면, 계속 인자가 없을 때만 `continue`가 no가 된다. 계속 인자가 있으면 `continue`는 `yes (<token>)`이고 재개가 그 줄을 먼저 처리한다.

### 4.5 레인 수명: 대기 행마다 근거가 있다

```mermaid
flowchart TD
    REQ["띄울 일"] --> Q{"지금 띄우는가"}
    Q -->|"예"| AG["Agent 호출이 Agent 게이트를 통과한다"]
    AG --> RUN["실행 중인 레인<br/>SubagentStart 표지, 세션 폴더의 meta 파일"]
    RUN -->|"백그라운드 레인"| WA["lanes watch<br/>반환을 기다린다"]
    WA --> RET
    RUN --> RET["반환<br/>회신 길이 안의 회신"]
    RET --> HAN["lanes done: 반환 처리"]
    RET -->|"끝이 아님, 다시 깨어남"| PEN["lanes pending, 메모 필수<br/>다시 실행 중으로 친다"]
    PEN --> RUN
    Q -->|"아직"| ADD["lanes add, 차단 사유와 근거"]
    ADD --> J{"Stop 때 차단 사유가 맞는가"}
    J -->|"예"| TAB["행이 lanes table에 남는다"]
    TAB --> J
    J -->|"아니오"| BLK["Stop 차단: 띄우기, 새 근거로 defer, drop"]
    BLK --> Q
    RET -->|"미처리, Stop 때 문제가 이것뿐"| ALONE["Stop 통과<br/>사용자의 화면에 알림 한 줄"]
    RET -->|"미처리, 기록 없음, Stop 때 다른 문제가 함께 있음"| BLK2["Stop 차단: lanes done 또는 lanes baseline"]
    BLK2 --> HAN
    RET -->|"반환 길이 훅이 기록함, Stop 때 다른 문제가 함께 있음"| SHW["Stop 차단: 막는 글이 앞부분을 한 번 보여 주고<br/>보임 기록을 쓴다"]
    SHW --> PASS["손 표시 없이 반환 처리<br/>그 반환은 다음 Stop을 막지 않는다"]
    TAB --> FT["보고에 lanes table 출력을 싣는다<br/>끝 줄에 rows R과 장부 해시"]
    FT --> K{"Stop 때 마지막 끝 줄이 현재 값인가"}
    K -->|"예"| FIN["턴을 끝낼 수 있다"]
    K -->|"아니오, 또는 끝 줄 없는 표"| BLK3["Stop 차단: 현재 lanes table을 싣는다"]
```

- 차단 사유는 여덟 종류다. `lane`·`files`·`user`·`busy`·`declared`·`capacity`·`run`·`none`이다. 메인 세션이 바쁘다는 것은 차단 사유가 아니다.
- `capacity`는 실행 중인 백그라운드 레인 수가 `max-running`(10)에 닿은 동안 맞다. Stop 때는 Stop 입력 `background_tasks`에서 실행 중인 `subagent` 항목을 센다.
- 실행 중인 레인과 반환된 레인은 세션 폴더에서 읽는다. 손으로 더하는 것은 대기 행뿐이다.
- 이 세션의 장부가 agent id로 적은 레인은 프로젝트의 다른 세션 폴더에서도 읽는다. 그래서 세션이 바뀐 뒤에도 살아 있는 레인을 판정한다.
- `lanes pending`은 끝이 아닌 반환을 표시한다. 그 레인은 자기 백그라운드 작업을 기다리며 다시 깨어난다. 다시 반환할 때까지 실행 중인 레인처럼 차단 사유를 받치고, 처리할 반환으로 치지 않는다. 고리의 짝이 도는 동안 쉬는 레인(4.7절)은 표시가 없어도 똑같이 읽는다.
- `lanes watch`는 백그라운드 레인의 반환을 기다린다. 고리의 레인이면 고리가 끝나거나 멈출 때까지 기다린다. 백그라운드로 실행한다.
- 끝 줄은 `remaining N min · done by HH:MM · rows R · ledger <hash>`다. 열린 행에 예상 소요가 하나도 없으면 `remaining ? min · done by ?`로 적는다.
- 남은 작업 표는 머리줄에 상태 열과 차단 사유 열이 함께 있는 표다. 바로 아래 장부의 끝 줄이 없으면 서브에이전트를 띄운 적 없는 세션에서도 막는다. 끝 줄의 `rows R`이 위 표의 행 수와 달라도 막는다.
- `hand-footer` 문구는 자기 보고 규칙이 쓰는 낱말을 끝 줄로 인정하게 한다. `label-<column>`과 `label-<value>`는 표의 열 이름과 값을 바꾼다. Stop은 엔진 낱말과 라벨을 모두 읽는다.
- Stop 훅은 한 턴에 세 번까지 막는다. 그 뒤에는 해결되지 않은 이름을 보여 주고 턴을 끝낸다.

### 4.6 설치와 갱신: 동의 없이는 아무것도 쓰지 않는다

```mermaid
flowchart TD
    I1["claude plugin marketplace add"] --> I2["python 옵션과 함께 claude plugin install"]
    I2 --> I3["새 세션: /devenv:doctor, 마지막 줄 fail=0"]
    I3 --> S1["/devenv:setup: 질문 다섯 개"]
    S1 --> S2["답에 따른 dry-run"]
    S2 --> S3{"같은 이름 파일이나 겹치는 줄이 있는가"}
    S3 -->|"있다"| S4["각각 한 번 묻는다: 받기, 고르기, 유지"]
    S3 -->|"없다"| S5["예라고 답한 뒤 적용, 동의 기록"]
    S4 --> S5
    S5 --> U1["나중에: marketplace update, plugin update, 재시작"]
    U1 --> U2{"SessionStart: 버전이 바뀌었는가"}
    U2 -->|"충돌 없음"| U3["백업, 쓰기, 쓴 파일을 한 줄로 알림"]
    U2 -->|"열린 충돌 있음"| U4["쓰지 않음, /devenv:setup 안내 한 줄"]
    U3 --> I3
    U4 --> S1
```

- 질문 다섯 개는 위임 구조 묶음, 메인 세션 묶음, `CLAUDE.md` 블록 절, 교차 비판, 둘째 판정 레인이다.
- 엔진이 기대는 것은 동의하면 묻지 않고 설치한다. 연결 명령 `/lean`·컨텍스트 정지 규칙·진입 스크립트·사용자 규칙 파일(없을 때만)이 그것이다.
- 사용자가 고친 파일이나 기록 없이 원래 있던 파일은 충돌이다. `/devenv:setup`에서 고를 때만 덮어쓴다.

### 4.7 검토 회차: 다음 검토 전에 판정문마다 센다

```mermaid
flowchart TD
    D["Verdict file 줄이 있는 검토 호출"] --> G1{"그 경로에 장부 행 없는 판정문이 있는가"}
    G1 -->|"있다"| R1["거부: 그 판정문을 먼저 기록한다"]
    R1 --> REC
    G1 -->|"없다"| G2{"다음 회차가 상한 안이거나 그 확인 회차 하나인가"}
    G2 -->|"예"| RUN["검토자가 돌고 판정문 파일을 쓴다"]
    G2 -->|"아니오"| X{"exempt-check: 이 회차에 사용자의 예가 있는가"}
    X -->|"종료 코드 0"| RUN
    X -->|"그 밖의 종료 코드"| R2["거부: 사용자에게 묻고 답을 exempt-record로 기록한다"]
    R2 --> D
    RUN --> REC["review record<br/>H n · M n · L n을 읽고 1행을 쓰고 사본을 보관한다"]
    REC --> NX{"출력된 다음 단계"}
    NX -->|"H 0"| P["진행"]
    NX -->|"H 1 이상, 회차 남음"| FIX["수정 패스 뒤 다음 회차"]
    FIX --> D
    NX -->|"H 1 이상, 상한에 닿은 회차"| CONF["확인 회차 하나: 지적이 닫혔는지만 본다"]
    CONF --> D
    NX -->|"H 1 이상, 상한을 넘음"| ASK["닫지 않음: 한 회차 더 돌려면 사용자의 예가 필요하다"]
    ASK --> R2
```

- 회차 key는 판정문 파일 이름에서 `.md`와 끝의 `-verdict`를 뗀 값이다. `plan-review-verdict.md`의 key는 `plan-review`다. 회차 번호는 그 key의 행 수에 1을 더한 값이다.
- `review record`는 판정문 둘째 줄의 `H n · M n · L n`을 읽는다. 등급별 지적 수이고, H 지적은 다음 단계를 막는다. H 지적은 증거 칸(`regress:`, `origin:`과 함께 쓴 `class:`, `quote:`)이 있는 지적이다. H 지적은 `{H, …}` 한 줄로 쓴다. 판정문 파일의 H 줄에 칸이 없거나 그 수가 둘째 줄의 H와 다르면 반환 게이트가 줄 번호를 대며 검토 레인을 한 번 돌려보낼 수 있다. `review record`는 둘째 줄을 그대로 적으므로 칸 없이 남은 H는 H로 남는다. 확인 회차는 앞 회차의 고정된 H 목록이 닫혔는지 답한다.
- 기록은 `<improve_root>/state/review-rounds.tsv`에 1행을 쓰고 `<improve_root>/state/review-archive/` 아래 사본을 보관한다. 같은 판정문을 두 번 기록해도 한 회차다.
- 상한은 `## review-rounds`의 `rounds:`다. 범위는 1~10이고 기본값은 1이다. 사용자 층은 `<절대 경로>: rounds <n>` 줄로 저장소 하나의 상한을 따로 정할 수 있고, 다른 저장소의 상한은 그대로다. 상한에 닿는 회차를 H 1 이상으로 기록하면 다음 회차는 그 확인 회차 하나다. 확인 회차는 그 지적이 닫혔는지만 보고, 상한에 세지 않고, 면제가 필요 없다. 그 뒤에도 H가 남으면 그 단위는 닫히지 않고(`verdict` 종결 행은 H 0을 기대한다), 한 회차를 더 돌리려면 사용자의 예가 필요하다.
- 상한을 넘으면 Agent 게이트가 다음 회차 번호로 `exempt-check --require-key-in-question`을 실행한다. key와 회차를 적은 질문 창의 답만 인정하고, 「예」는 고정 라벨 `Run round <N> once`다. 그 질문과 행 기록은 `/devenv:cycle`이 한다.
- 회차는 메인 세션만 기록한다. 서브에이전트의 `review record`는 거부하고, 장부와 보관본은 증거다. git 저장소 밖에서는 회차를 세지 않는다.
- 메인이 고리로 띄운 단위에서는 지적과 수정을 두 레인이 직접 주고받고 메인은 마지막 반환 하나를 받아 회차를 기록한다. 기본 절차로 삼을지는 다섯 단위를 잰 뒤 정한다. 짝이 도는 동안 쉬는 레인은 끝난 것이 아니고, 엔진은 그 쉼을 반환이 아니라 `pending`으로 읽는다. 두 레인이 모두 쉬는데 마지막 반환이 오지 않았으면 고리를 다시 깨울 것이 없으므로, Stop 훅이 두 레인의 에이전트 id를 대며 메인 세션을 한 번 막는다. 마지막 반환 뒤에는 `lanes settle`이 모든 회차를 차례로 기록하고 두 레인을 표시한다. 고리 밖의 바깥 판정 한 번은 남는다. 이것은 등급이 요구하는 판정문 경로 말고는 엔진이 검사하지 않는다. SendMessage로 다시 깨운 검토자에게는 회차 상한이 걸리지 않는다(7절). 고리의 두 글과 두 호출은 `pair start`가 만들고, 단위가 어디 있는지는 `next`가 말한다(README의 「두 레인의 고리」).
- 한 단위(`-goal`·`-judge`·`-structure` 끝을 뗀 key)에 마지막 구조 판정 뒤 H 1 이상 판정이 셋이면 구조 검토를 받아야 한다. 그 판정을 기록하고 고른 선택지를 `main-<unit>.md`에 적기 전에는(두 번째 구조 검토부터는 사용자의 결정도 받기 전에는) 그 단위의 발주·검토 회차·면제가 나가지 않는다. 질문 창의 사용자 답으로 그 단위를 열 수 있고, 프로젝트 층이 그 길을 끌 수 있다.

## 5. 구성 요소: 스킬 8개, 훅 등록 12개, 기본 묶음 하나, 상태 파일

### 5.1 스킬

| 스킬 | 실행하는 쪽 | 목적 | 언제 쓰는가 |
|---|---|---|---|
| `/devenv:handoff` | 사용자 또는 모델 | 검사를 통과한 핸드오프 파일 하나를 쓴다. 실행 중인 일은 멈추지 않는다 | 세션을 넘기기 전, 또는 컨텍스트 정지 훅이 요구할 때 |
| `/devenv:resume-handoff [--c]` | 사용자 또는 모델 | 이 프로젝트의 최신 핸드오프를 읽고 실행 중인 일을 확인해 브리핑한 뒤 기다리거나 이어 간다 | 다음 세션을 시작할 때 |
| `/devenv:lean` · `session` · `status` | 사용자 또는 모델 | 기본으로 켜진 lean 모드를 이 프로젝트에 다시 켜거나, 꺼진 프로젝트에서 이 세션에만 켜거나, 상태를 알린다 | 사용자가 lean 모드를 끈 곳에서 다시 켤 때 |
| `/devenv:lean-off` | 사용자만, 직접 입력 | 이 프로젝트의 lean 모드를 끄고 그 끔을 기록한다(`on: false`) | lean 모드를 멈출 때. 모델은 부를 수 없다 |
| `/devenv:cycle <task>` | 사용자만 | 기본 사이클을 돈다. 계획, critic 레인 1개, 개정, 실행, 적대 검증 1회다. `grading`과 `external-critic`을 포함한 지점은 사이클 자신의 것이다. 사이클의 `grading`은 발주문의 등급 ① ~ ④가 아니고, `external-critic`은 사이클이 외부 critic에게 둔 자리다 | 계획·검토·검증을 거쳐야 하는 작업 |
| `/devenv:cross-verify` | 사용자 요청 때 | 서로 다른 도구의 검토자 둘이 대상을 각자 판정하고, 서로 답하고, 합의본 하나를 만든다 | 설계 문서나 코드 변경에 독립된 판정 둘이 필요할 때 |
| `/devenv:doctor` | 사용자만 | 설치를 점검하거나 개발자 모드를 바꾸거나 프로젝트 규칙 파일을 만든다 | 설치 뒤, 갱신 뒤, 무언가 동작하지 않을 때 |
| `/devenv:setup` · `decline` | 사용자만 | 이 머신의 `~/.claude`를 setup한다. 동의를 받아 기본 묶음을 검토·적용하거나, 이 버전을 거절했다고 기록한다. 프로젝트에 관해서는 묻지 않는다 | 설치 뒤 한 번, 그리고 충돌이나 새 묶음에 답이 필요할 때 |

전체 표: [스킬](../README.ko.md#스킬).

### 5.2 훅

| 이벤트(matcher) | 스크립트 | 보는 것 | 막거나 바꾸는 것 | 끄는 곳 |
|---|---|---|---|---|
| UserPromptSubmit | `hook_prompt.py` | 사용자 메시지(붙여 넣은 글 제외). 턴을 다시 여는 반환 알림과 다른 에이전트의 메시지는 읽지 않는다 | 그 턴의 보고 줄 상한을 푸는 메모를 더한다. 전문을 달라고 한 턴을 표시한다 | lean 모드 끄기 |
| SessionStart | `hook_session_start.py` | 지침 파일의 시작 부하, lean 상태, 묶음 버전, `## priority`, `## project-off` | 충돌 없는 묶음 갱신을 쓰고 알림을 더한다 | 끄지 않는다. 막는 것이 없다 |
| PreToolUse(Read, Write, Edit, Bash) | `hook_read.py` | 파일 경로와 명령 문자열 | 큰 Read(lean). 항상: 모델의 lean 끄기, 증거 변경(링크와 권한 변경 포함), 사용자 층 보호 절 일곱의 변경, 서브에이전트의 `lanes` 변경 명령과 `review record`, 7절의 그 밖의 거부 | lean 부분은 lean 모드 끄기. 항상 부분은 끌 수 없다 |
| PreToolUse(Agent, Task, SendMessage), `timeout` 360초 | `hook_agent.py` | `subagent_type`·`model`·`effort`·`name`, 정의의 고정값, 프롬프트의 `Verdict file:`·`Order file:` 줄, 메시지의 받는 쪽 | `model`이나 `effort`가 없거나 고정값과 다른 호출, 규칙을 어긴 이름이나 fork, 빠진 상향 근거 줄, 기록 안 된 판정문, 면제 없이 상한을 넘은 회차, 검사에 실패한 발주문, 다른 레인으로 보낸 둘째 판정, 판정할 수 없는 호출, 구조 검토가 필요한 단위의 레인에 메인 세션이 보내는 메시지 | `## project-off` `agent-gate`, 또는 위임 구조 묶음을 고르지 않음 |
| PreToolUse(SubagentHandback) | `hook_return.py handback` | 서브에이전트의 보고, 그 type의 정의에 파일을 쓰는 도구가 있는지 | `return_lines`(30)나 `return_chars`(2,500)를 넘는 보고, 정의가 확인 표시를 요구하는데 없는 보고, 8줄이나 1,200자를 넘거나 파일을 가리키지 않는 포인터 회신. 에이전트마다 한 번 | lean 모드 끄기 |
| PostToolUse(Bash, Read) | `hook_bash.py` | Bash 출력 크기. Read나 `cat`으로 연, 서브에이전트가 쓴 글의 크기. 그런 글의 이름이 든 Bash 명령의 출력 크기 | 16 KiB나 200줄을 넘는 출력을 앞 40줄과 파일 경로로 바꾸고, 30줄이나 2,500자를 넘는 그런 글을 줄 번호가 든 핵심으로 바꾼다(일부를 열면 100줄이나 6,000자에서 자른다). 그런 글을 다른 명령과 묶어 연 stdout이 4,000자를 넘으면 3,000자 안의 처음과 끝을 싣고 사이의 줄 번호를 댄다 | lean 모드 끄기 |
| Stop | `hook_context.py` | 컨텍스트 사용량, 레인 장부, 세션 폴더, Stop 입력의 `background_tasks`, 그 턴의 남은 작업 표와 끝 줄, 증거 파일 | block 수준의 턴 종료. 그 미만에서는 레인 문제(처리 안 된 반환만인 것은 빼고)나 유휴 백그라운드 실행이 남은 동안의 턴 종료, 증거 파일이 바뀐 뒤 턴마다 한 번 | `## context-guard` `off: true`. `## lane-ledger` `off: true`나 `## project-off` `lane-check`·`lane-idle`(사용자 층). 증거 검사는 끄는 곳이 없다 |
| SubagentStop | `hook_return.py stop` | 서브에이전트의 마지막 회신, 그 판정문 파일, 그 type이 파일을 쓸 수 있는지 | handback 행과 같은 회신, 정의에 `devenv-return-core: 1200`이 있는 type의 저장된 회신 가운데 포인터도 상대 넘김 턴의 것도 아니고 1,200자를 넘는 것, H 줄에 증거 칸이 없거나 그 수가 H 수와 다른 판정문 회신. 한 번 돌려보낸다. 파일을 쓰는 도구가 없는 type에는 줄이라고만 요청한다 | lean 모드 끄기 |
| SubagentStart | `hook_subagent_start.py` | 에이전트 type과 두 층의 `## worker-rules` | 막지 않는다. 정의에 omitClaudeMd가 있는 에이전트에 worker-rules를 더하고 레인 표지를 남긴다 | 사용자 층의 `project: off`가 프로젝트 몫을 뺀다 |
| UserPromptExpansion, PreToolUse(Skill) | `hook_usage.py` | 사용자가 치거나 모델이 부른 스킬의 이름 | 아무것도 막거나 바꾸지 않는다. 개발자 모드에서 devenv 스킬 호출마다 사용 기록 1줄을 남긴다 | 개발자 모드 끄기, `DEVENV_USAGE_LOG=off` |
| PreToolUse(TaskCreate, TaskUpdate), `timeout` 10초 | `hook_tasks.py` | 할 일의 `subject` 길이. 메인 세션의 `TaskCreate`는 메인 전사에서 센 할 일 목록의 줄 수도 | 제목이 80자를 넘는 호출. 메인 세션과 서브에이전트 모두 거부한다. 제목만 줄인 같은 호출은 통과한다. 목록이 `task_rows`(12)줄 이상일 때 메인 세션의 `TaskCreate`. 줄을 뺀 뒤 같은 호출은 통과한다 | lean 모드 끄기. `task_rows`는 48까지 |

자세한 내용: [훅이 강제하는 것](../README.ko.md#훅이-강제하는-것).

### 5.3 기본 묶음이 놓는 것

| 종류 | 항목 | 놓는 곳 | 설치 |
|---|---|---|---|
| 연결 명령 | `/lean` | `~/.claude/commands/` | 항상 |
| 컨텍스트 정지 규칙 | `context-stop-handoff.md` | `~/.claude/rules/` | 항상 |
| 고정 진입 스크립트 | `devenv_engine.py` | `~/.claude/scripts/` | 항상 |
| 사용자 규칙 파일 | 핸드오프 추가 규칙과 `## doctor-settings`를 담은 `devenv.local.md` | `~/.claude/` | 항상. 없을 때만 놓고 추적하지 않는다 |
| 위임 구조 묶음 | tier 에이전트 정의 10개(탐색 1·구현 3·검토 2·판정 4단계), `subagent-model-routing.md`, `main-session-scope.md`, 레인 기본표 `devenv_lanes.txt`, 블록 항목 3개 | `~/.claude/agents/`·`~/.claude/rules/`·`~/.claude/scripts/`·블록 | 고를 때. Agent 게이트도 켜진다 |
| 메인 세션 묶음 | `parallel-first-main-role.md`·`user-input-visibility.md` | `~/.claude/rules/` | 고를 때 |
| `CLAUDE.md` 블록 | `DEVENV:START`와 `DEVENV:END` 표지 사이의 항목 49개(절 10개) | `~/.claude/CLAUDE.md` | 고른 절과 항목만 |
| 교차 비판 한도 확인 스크립트 | 교차 비판이 지정할 수 있는 외부 검토 도구용 스크립트 하나 | `~/.claude/scripts/` | 그 도구를 고를 때만 |

자세한 내용: [기본 묶음](../README.ko.md#기본-묶음).

### 5.4 상태 파일

| 위치 | 내용 | 쓰는 쪽 |
|---|---|---|
| `<main worktree>/.devenv-handoff/`(git 밖에서는 `~/.claude/handoffs/`) | 핸드오프 파일, 이력 줄, 저장한 결과 | `/devenv:handoff` |
| `~/.claude/handoffs/.state/` | 상태 파일과 개발자 모드 기록 | `handoff_state.py`·실행 기록과 사건 기록 스크립트 |
| `~/.claude/state/lean-mode.json` · `devenv-dev.json` | 프로젝트·세션별 lean 모드, 개발자 모드 | `devenv_state.py` |
| `~/.claude/state/usage/<YYYY-MM>.jsonl` | 개발자 모드의 사용 기록. 엔진 스크립트 실행(`improve_find.py`는 남기지 않는다), devenv 스킬 호출, Agent 게이트·반환 게이트·Stop 훅이 판정한 호출마다 1줄. 거부한 줄에는 이유 코드가 있다 | `usage_log.py`·`hook_usage.py`·`hook_agent.py`·`hook_return.py`·`hook_context.py` |
| `~/.claude/state/lanes/` | 레인 장부, 서브에이전트 시작 표지, 차단 횟수 | `lane_ledger.py`·SubagentStart 훅·Stop 훅·반환 길이 훅 |
| `~/.claude/state/returns/` | 서브에이전트 반환 전문(비밀 값은 가린다) | `hook_return.py` |
| `~/.claude/state/evidence-seal/` | 세션 증거 파일의 지문 | SessionStart 훅·Stop 훅 |
| `~/.claude/state/context-guard/` | 컨텍스트 정지의 차단 횟수 | `hook_context.py` |
| `~/.claude/state/lane-files/` | 서브에이전트가 쓴 `.md`·`.txt` 파일의 경로. 하루에 파일 하나이고 14일 동안 둔다 | `hook_read.py` |
| `~/.claude/state/report-turn/` · `read-plan/` | 보고 턴과 전문 턴의 표지, 재개 읽기 계획 | `hook_prompt.py` · `handoff_state.py` |
| `~/.claude/state/agent-naming-off/` | 이름 규칙이 걸리는 호출이 없다는 알림을 본 세션마다 표지 하나 | `hook_agent.py` |
| `<improve_root>/state/dispatch-seal/` | 발주 봉인, 종결 표지, 실패한 종결 기록, 종결이 기록한 run 행, 병합 기록, 실물 결과와 결과 파일마다의 사본 | `dispatch order`·`dispatch close`·`dispatch merge`·`dispatch live record` |
| `<improve_root>/state/review-running.tsv` · `lane-units.tsv` | 잡아 둔 검토 회차, 이름 붙은 레인마다의 단위 | Agent 게이트 |
| `~/.claude/state/devenv-baseline.json` | 적용한 버전, 동의, 고른 묶음과 항목, 파일 해시. `CLAUDE_CONFIG_DIR`로 설정 폴더를 옮긴 환경에서는 복사본 폴더와 복사본의 해시(`copies`, 폴더가 바뀐 뒤에는 `old_copies`) | `baseline_sync.py` |
| `~/.claude/backups/devenv-baseline/` | 묶음 적용이 덮어쓴 파일의 사본 | `baseline_sync.py` |
| `<improve_root>/state/review-exemptions.tsv` | 검토 회차 면제 행 | `exempt-record` |
| `<improve_root>/state/review-rounds.tsv` · `review-archive/` | 검토 회차 장부(기록한 판정문마다 1행)와 판정문 보관본 | `review record` |
| `~/.claude/state/agent-gate-off/` | 저장소에서 Agent 게이트가 꺼졌다는 알림을 본 세션마다 표지 하나 | `hook_agent.py` |
| `<plugin data>/bash-out/` | 바꿔 넣은 Bash 출력의 전문 | `hook_bash.py` |
| `<plugin data>/handback/` | 보고를 한 번 돌려보낸 서브에이전트마다 빈 표지 하나 | `hook_return.py` |

자세한 내용: [실행하면 생기는 파일](../README.ko.md#실행하면-생기는-파일).

## 6. 절차: 명령을 실행 순서대로 적는다

### 6.1 처음 설치

1. 마켓플레이스를 더한다.

   ```sh
   claude plugin marketplace add ai-dev-methodologies/devenv
   ```

2. Python 3.10 이상 인터프리터의 바뀌지 않는 절대 경로로 설치한다. 가상 환경 안의 인터프리터는 그 환경을 다시 만들면 동작하지 않는다.

   ```sh
   claude plugin install devenv@devenv --scope user --config python=/path/to/python3
   ```

3. 새 세션을 열고 `/devenv:doctor`를 실행한다. 마지막 줄이 `fail=0`이어야 한다.

macOS와 Linux를 지원한다. `bin/devenv-py`가 POSIX 셸 스크립트라 Windows는 지원하지 않는다. 자세한 내용: [설치](../README.ko.md#설치).

### 6.2 setup: 무엇을 고르고 무엇이 바뀌는가

setup은 두 부분이다. `/devenv:setup`은 이 머신을 한 번 setup하고, 프로젝트가 스스로 고르는 것은 아래 여섯 묶음이다. 세션에서 `/devenv:setup`을 실행한다. 질문 다섯 개를 권장안과 함께 묻는다.

| 질문 | 권장 | 「예」가 바꾸는 것 |
|---|---|---|
| 1. 위임 구조 | 예 | tier 에이전트 정의 10개와 라우팅 규칙을 놓고, 블록 항목 3개를 더하고, 모든 세션에 Agent 게이트를 켠다 |
| 2. 메인 세션 | 예 | 작업 순서 규칙과 사용자 입력 표시 규칙을 놓는다 |
| 3. 블록 절 | Operating rules·Git hygiene·Coding guidelines | 고른 항목을 `~/.claude/CLAUDE.md`의 표시 블록에 쓴다. 아무것도 고르지 않으면 `CLAUDE.md`를 열지 않는다 |
| 4. 교차 비판 | 이미 쓰는 것. 없으면 none | 도구·model·effort를 사용자 층의 `## cross-critic`에 저장한다. `none`이면 교차 비판이 없다 |
| 5. 둘째 판정 레인 | 엔진 기본 레인 | 아무것도 쓰지 않는다. 다른 레인은 프로젝트의 `.claude/devenv.local.md`에 넣을 두 줄로 보여 주고, setup은 그 파일을 고치지 않는다 |

그다음 dry-run이 쓸 내용을 보여 준다. 같은 이름의 기존 파일과 고른 항목과 같은 말을 하는 블록 밖 줄은 있을 때만 묻는다. 「예」라고 답하기 전에는 아무것도 쓰지 않는다. `/devenv:setup decline`은 이 버전을 거절했다고 기록한다.

프로젝트는 여섯 묶음으로 고른다. 지점마다 고르지 않으면 어떻게 도는지를 적는다. 등급표 자체는 엔진이 정한 것이라 고르는 지점이 아니다.

| 묶음 | 지금 고르는 곳 | 고르지 않으면 |
|---|---|---|
| 1. 등급 | 프로젝트 층 `## grade-gates`: 게이트인 경로. 그 경로를 쓰는 발주문은 ④로 올라간다 | 게이트인 경로가 없다. 그래서 ④는 메인 세션이 등급을 올릴 때만 생긴다 |
| 2. 레인 | 역할마다의 에이전트 타입은 프로젝트 층 `## lanes`(엔진 기본표 위에 덮는다). 둘째 판정 레인은 프로젝트 층 `## second-judgment`. 회차 상한은 `## review-rounds`의 `rounds:`(사용자 층이 모든 저장소의 값이나, `<절대 경로>: rounds <n>`으로 저장소 하나의 값을 정하고, 프로젝트 층은 낮추기만 한다) | 엔진 기본표의 역할 레인과 엔진 기본 둘째 판정 레인. 검토 1회와 확인 1회 |
| 3. 외부 수단 | `## cross-critic`(사용자 층, 질문 4), 사이클의 `external-critic`, `## cross-verify`(사용자 층), `## second-judgment`의 `lane: cross-critic`(프로젝트 층) | 없음. 어느 절차에서도 외부 수단이 돌지 않는다 |
| 4. 검증 | 어느 층이든 `## dispatch-check` 명령. 발주문 파일을 적은 호출마다 검사를 더한다. 프로젝트 자체 시험은 발주문의 `run` 행. 프로젝트 층 `## live-gate`: 초록인 실물 결과가 있어야만 발주가 닫히는 경로 | 엔진의 종결 조건 행 밖에 더한 검사 없음 |
| 5. 기록 | `## paths`(`records_root`, 기본값 `.claude/reports`)와 `/devenv:lean`과 그 `## lean-limits`. 핸드오프 폴더는 설정이 없다 | `.claude/reports` 아래 기록, 고정 핸드오프 폴더, lean 모드 켜짐 |
| 6. 끄기 | 사용자 층 `## project-off`. 자체 게이트가 있는 저장소를 저장소별로 | 아무것도 끄지 않는다 |

이 묶음들을 한꺼번에 보여 주며 묻는 명령은 없다. 프로젝트 층은 `/devenv:doctor init-project`가 만드는 견본을 보고 손으로 쓰고(6.5), 가드를 느슨하게 하는 것(더 높은 회차 상한, `## project-off`)은 사용자 층에만 쓴다. `devenv_engine.py points <toplevel>`가 덮어쓰기 지점마다 그 읽기가 내는 답, 층마다 그 지점이 읽는 절이 있는지, 그대로 두면 일어나는 일을 보인다. 값이 어느 층에서 왔는지는 말하지 않고, 값을 묻거나 써 주지도 않는다.

### 6.3 일상 사용

1. lean 모드는 기본으로 켜져 있다. 세션이 시작할 때마다 한도 값과 함께 `lean-mode: on (default)`가 보인다. 한 프로젝트에서 끌 때는 `/devenv:lean-off`, 다시 켤 때는 `/devenv:lean`(이 프로젝트)이나 `/devenv:lean session`(이 세션)이다. `/devenv:lean status`로 확인한다.
2. 일을 서브에이전트에 맡긴다. 위임 구조 묶음이 있으면 모든 Agent 호출이 게이트 규칙을 따른다.
   - type의 고정값과 같은 `model`·`effort`를 적는다.
   - `name`은 둘 다 고정한 type에만 붙인다. 형식은 고정값을 담은 `<task>-<model>-<effort>`다.
   - `fork` 호출에는 프롬프트 줄 `FORK_REASON: conversation-context`를 넣는다.
   - 정의에 `devenv-requires-line: <label>`이 있는 type에는 프롬프트 줄 `<label>: <번호>`를 1개 넣는다. 기본 묶음은 상향 tier에 `Upgrade basis` 라벨을 둔다. 발주문 줄은 별도 키 `devenv-requires-order-line`이 요구한다(3번).
3. 어느 층에 `## dispatch-check` 명령이 있으면 프롬프트에 `Order file: <absolute path>` 줄을 1개 넣는다. 그곳에서는 정의에 `devenv-requires-order-line: Order file`이 있는 type(기본 묶음의 구현 tier 셋)을 이 줄 없이 부르면 거부하고, 이 줄을 단 서브에이전트의 호출도 거부한다. 게이트는 그 경로를 마지막 인자로 붙여 명령을 모두 실행하고, 0이 아닌 종료 코드면 호출을 거부한다. 발주문을 고친 뒤 다시 부른다.
4. 검토 호출마다 `Verdict file: <path>` 줄을 1개 넣는다. 판정문이 돌아오면 같은 파일로 다음 검토를 부르기 전에 기록한다. `<python>`은 설치 때 지정한 인터프리터다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>
   ```

   다음 단계가 출력된다. 진행, 수정 패스 뒤 다음 회차, 상한 도달 가운데 하나다. 상한을 넘어 한 회차 더 돌리려면 사용자의 「예」가 필요하다. `/devenv:cycle`이 묻고 `exempt-record`로 기록한다.
5. 대기 행은 차단 사유와 근거를 붙여 레인 장부에 넣는다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes add <name> --blocker <kind> --evidence <text>
   ```

6. 남은 작업 표는 손으로 쓰지 않고 장부에서 출력한다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes table
   ```

7. 반환된 레인을 처리한 뒤 처리했다고 표시한다. `lanes settle`은 검토 판정의 기록(4번), 레인 표시, 그 레인을 기다리던 대기 행의 이름 알림을 한 명령으로 한다. `--verdict`가 없으면 레인의 프롬프트가 댄 판정문 파일이 있을 때 그것을 기록하고, 고리의 레인이면 고리 전체를 접수한다. 끝이 아닌 반환은 메모와 함께 `pending`으로 표시한다. 그 레인은 자기 백그라운드 작업을 기다린다. 백그라운드 레인을 기다리려면 `lanes watch`를 백그라운드로 실행한다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes settle <agent id> [--verdict <verdict file>]
   <python> ~/.claude/scripts/devenv_engine.py lanes done <agent id>
   <python> ~/.claude/scripts/devenv_engine.py lanes pending <agent id> --note <why>
   <python> ~/.claude/scripts/devenv_engine.py lanes watch
   ```

8. Stop 훅이 턴 종료를 막으면 사유를 읽는다. 사유는 문제마다 그대로 실행되는 명령을 적는다. 행을 띄우거나, 맞는 근거로 `lanes defer`하거나, `lanes drop`하거나, 반환을 `lanes done`한다. 반환만으로는 막지 않고, 다른 문제와 함께 있을 때 사유에 적힌다. 반환 길이 훅이 기록한 반환은 손 표시가 필요 없다: 막는 글이 앞부분을 보여 준 반환은 다음 Stop부터 처리된 것으로 본다. 기록이 없는 반환은 여전히 `lanes done`이 필요하다. 컨텍스트 때문에 막혔으면 `/devenv:handoff`를 실행한다.

손으로 쓴 표를 Stop 훅이 막았을 때는 다음과 같이 한다.

- 표를 `lanes table` 출력으로 바꾼다. 머리줄에 상태 열과 차단 사유 열이 함께 있는 표는 바로 아래에 장부의 현재 끝 줄이 있어야 하고, 행 수도 같아야 한다.
- 자기 보고 규칙이 끝 줄에 다른 낱말을 쓰면 `## lane-ledger`에 `hand-footer: <phrase>`로 더한다.
- 코드 블록 밖에서 인용한 끝 줄은 표로 읽는다. 인용은 코드 블록에 넣는다.
- `remaining time 20 min, done by 15:10` 같은 산문 문장은 끝 줄이 아니라서 판정하지 않는다.

자세한 내용: [레인 장부](../README.ko.md#레인-장부), [검토 회차](../README.ko.md#검토-회차), [발주문 검사](../README.ko.md#발주문-검사), [작업 순서](../README.ko.md#작업-순서).

### 6.4 세션 넘기기

1. 세션 A에서 `/devenv:handoff`를 실행한다. 파일 경로와 `Resume: ready` 여부를 알린다. git 저장소에서는 `<main worktree>/.devenv-handoff/`에 쓴다. 이 폴더는 git이 무시해야 하고(`.gitignore`에 `.devenv-handoff/`를 넣는다), 무시하지 않는 동안은 아무것도 쓰지 않는다. git 밖에서는 `~/.claude/handoffs/`에 쓴다.
2. 쓰는 동안 세션이 묻는 것에 답한다. `/handoff` 시작 뒤 보낸 메시지는 파일의 `## After Handoff`에 모두 인용해야 한다. 이 세션의 전사를 읽을 수 있으면 검사기는 빠진 파일을 실패시킨다.
3. 같은 프로젝트의 세션 B에서 `/devenv:resume-handoff`를 실행하면 브리핑한 뒤 기다린다. `/devenv:resume-handoff --c`는 브리핑 뒤 `Exact Next Step`을 이어 간다.

스킬은 플러그인 이름 `/devenv:handoff`·`/devenv:resume-handoff`로 부른다. After Handoff·Before Handoff 게이트는 전사에서 `/handoff`와 `/devenv:handoff` 입력을 모두 핸드오프 호출로 본다. 연결 명령은 `/lean` 하나다. 자세한 내용: [핸드오프와 재개](../README.ko.md#핸드오프와-재개).

### 6.5 프로젝트에 맞추기

프로젝트의 setup은 6.2절의 여섯 묶음이고, `## <id>` 절로 손으로 적는다. 목록의 지점만 효력이 있고, 프로젝트 층은 아래 표가 말하는 만큼만 바꿀 수 있다.

1. 프로젝트 규칙 파일을 만든다. `/devenv:doctor init-project`가 모든 지점을 예시 제목으로 담아 파일을 쓴다.
2. `.claude/devenv.local.md`를 `.gitignore`에 넣는다. git이 무시할 때까지 doctor 줄 `rules-ignored`가 경고한다.
3. 프로젝트에 필요한 덮어쓰기 지점만 `## <id>` 절로 적는다.

| 프로젝트 층이 바꿀 수 있는 것 | 프로젝트 층이 바꿀 수 없는 것 |
|---|---|
| 핸드오프 지점 4개(`runner-completion`·`state-files`·`forbidden-writes`·`values`) | `## context-guard`·`## project-off`·`## lean-full-keywords`·`## doctor-settings`·`## cross-critic` |
| cycle 지점 14개. `lane-ledger`는 더 엄격하게만 | `## lane-ledger`의 `off: true`나 검사를 느슨하게 하는 값 |
| `lean-limits`. 기본값의 4배까지 | 목록 밖의 모든 절 |
| `paths`·`worker-rules`·`priority`·`premise`·`second-judgment`·`grade-gates`·`live-gate`·`lanes` | 모든 Agent 호출에 model·effort를 적는 규칙 |
| `review-rounds`의 `rounds:`(낮추기만)와 `dispatch-check`(명령 더하기만) | 더 높은 회차 상한, 사용자 층 `dispatch-check` 명령 빼기 |

자세한 내용: [프로젝트 층이 덮어쓰는 지점](../README.ko.md#프로젝트-층이-덮어쓰는-지점).

### 6.6 자체 게이트가 있는 저장소에서 쓰기

자체 Agent 게이트나 레인 검사를 아직 쓰는 저장소는 사용자 층에서 그 저장소만 엔진 장치를 끈다.

```
## project-off
/abs/path/of/main-worktree: agent-gate, lane-check
```

- `agent-gate`는 그 저장소에서 Agent 게이트의 검사를 모두 끈다. 검토 회차 세기와 발주문 검사도 꺼진다.
- `lane-check`는 Stop 훅의 레인 검사를 끈다. `lanes` 명령과 SubagentStart 표지는 계속 동작한다.
- `lane-idle`은 레인 검사 안의 유휴 검사만 끈다.
- 증거 보호와 보호 절 일곱은 켜진 채로 남는다. 여기서 끌 수 있는 것은 이 세 장치뿐이다.
- 꺼진 장치는 조용히 꺼지지 않는다.
  - 세션 시작 때 `[devenv] project-off: <devices> off for this repository`가 보인다.
  - 레인 검사가 꺼진 동안 그 저장소의 매 Stop이 레인 검사 알림을 보인다.
  - 게이트가 세션에서 처음 건너뛴 Agent 호출은 알림을 1번 보인다. `~/.claude/state/agent-gate-off/` 아래 표지가 세션 동안 그 사실을 기억한다.
  - `/devenv:doctor`의 `project-off` 줄이 그 저장소들을 적는다.

프로젝트 훅이나 게이트 도구는 플러그인 폴더가 아니라 고정 진입 스크립트로 엔진을 부른다.

```sh
<python> ~/.claude/scripts/devenv_engine.py --gate <command> [arguments...]
```

- 명령은 닫힌 목록이다. `paths`·`second-judgment`·`lanes-for`·`priority`·`points`·`exempt-record`·`exempt-check`·`agent-def`·`records`·`lanes`·`review`·`dispatch`·`publish-check`·`next`·`pair`다.
- `--gate`는 종료 코드 0을 그대로 두고 나머지를 모두 2로 바꾼다. PreToolUse 훅은 2를 차단으로 읽는다. 게이트에서 종료 코드 4(엔진 없음)는 언제나 차단이다.
- 다른 통과 코드가 필요한 훅은 `--gate` 없이 불러 코드를 직접 나눈다. 예: `agent-def`의 종료 코드 1(정의 없음).
- Stop 훅은 `--gate`를 쓰지 않는다. 종료 코드 4에서는 사용자에게 알리고 통과시킨다. 거기서 막으면 모든 턴 종료가 막힌다.

자체 게이트를 두고 엔진 장치도 켠 채로 함께 돌려도 된다. 그때는 호출마다 두 게이트가 모두 판정한다. 엔진은 다른 게이트의 답과 상관없이 자기 게이트가 통과하는 때에 회차를 예약한다. 다른 게이트나 사용자가 거부한 호출이 남긴 예약은, 세션 기록이 그 호출의 실패를 보이고 그 호출의 레인이 없으면 같은 회차의 다음 호출을 막지 않는다. 그 키의 다음 호출이 예약을 놓는다. 기록으로 그것을 보일 수 없으면 판정문이 쓰이지 않는 동안 예약이 그 키를 계속 붙잡는다. 한 시간 동안이며, 회차 상한을 넘은 예약은 사용자가 진행 중 회차 파일을 지울 때까지다.

엔진 장치로 옮길 때는 `## project-off`의 그 저장소 줄과 저장소 자체 훅을 같은 단계에서 지운다. 자세한 내용: [project-off](../README.ko.md#project-off), [훅에서 엔진 부르기](../README.ko.md#훅에서-엔진-부르기), [자체 레인 도구에서 옮기기](../README.ko.md#자체-레인-도구에서-옮기기).

### 6.7 갱신과 문제 진단

1. 마켓플레이스를 다시 받은 뒤 플러그인을 갱신한다.

   ```sh
   claude plugin marketplace update devenv
   claude plugin update devenv@devenv
   ```

2. Claude Code를 다시 시작한다. 첫 세션 시작이 충돌 없는 묶음 쓰기를 적용하고 한 줄로 알린다. 열린 충돌이 있으면 `/devenv:setup`을 안내한다.
3. `/devenv:doctor`를 실행한다. 각 줄은 `DOCTOR <id> PASS|WARN|FAIL|SKIP <evidence>` 형식이고, 마지막 줄이 `fail=0`이어야 한다.

| doctor 줄 | PASS가 증명하는 것 |
|---|---|
| 정적 줄 | doctor가 읽은 이 머신의 파일과 값 |
| `replay-*` | 등록된 명령 줄·인터프리터·스크립트가 임시 폴더에서 시험 입력을 맞게 처리한다 |
| `live-*` | 개발자 모드가 켜진 동안 기록된, 이 버전에서 Claude Code가 그 훅을 실제로 부른 사실 |

자세한 내용: [doctor 출력 읽는 법](../README.ko.md#doctor-출력-읽는-법).

`improve_find.py`는 한 구간의 세션 기록에서 훅이 세션을 멈춘 자리를 세고, 거부된 호출을 지금의 훅에 다시 묻는다. 부류와 수만 출력하고 기록의 글은 출력하지 않는다([훅이 세션을 멈춘 자리 세기](../README.ko.md#훅이-세션을-멈춘-자리-세기)). 한계: 다시 물은 답은 지금 상태의 답이므로, 지금 통과한다는 것은 나아졌다는 증거가 아니다.

### 6.8 끄기와 제거

| 끌 대상 | 방법 |
|---|---|
| lean 모드 | `/devenv:lean-off`를 직접 입력한다 |
| 컨텍스트 정지 | 사용자 층 `## context-guard`에 `off: true`를 손으로 적는다 |
| 레인 검사 | 사용자 층 `## lane-ledger`의 `off: true`, 또는 한 저장소만 `## project-off`의 `lane-check` |
| Agent 게이트(검토 회차 세기와 발주문 검사 포함) | 한 저장소만 `## project-off`의 `agent-gate` |
| 프로젝트의 worker-rules | 사용자 층 `## worker-rules`의 `project: off` |
| 기본 묶음 파일 하나 | 사용자 층 `## baseline-skip` 아래 `- file: <path under ~/.claude>`. 그러면 증거 검사는 그 파일이 세션 중에 바뀔 때만 막는다 |

플러그인을 지우려면 다음을 순서대로 실행한다.

```sh
claude plugin disable devenv@devenv
claude plugin uninstall devenv@devenv --keep-data
claude plugin marketplace remove devenv
```

`~/.claude/state/`와 `~/.claude/handoffs/` 아래 파일, `~/.claude/`에 놓인 묶음 파일과 블록은 남는다. 손으로 지운다. 이전 내용은 백업 폴더에 있다. 자세한 내용: [갱신과 제거](../README.ko.md#갱신과-제거).

### 6.9 발주에서 종결까지

일 하나를 맡기는 과정은 아래 단계 순서로 흐르고, 단계마다 다른 스크립트가 판정한다. 이 절은 단계의 순서와 단계마다 누가 무엇을 하는지를 적는다. 인자·종료 코드·검사 하나하나는 링크한 README 절에 있다. 줄은 사용자의 요청에서 시작하고, 요청을 쓰기 목록으로 바꾸는 것은 메인 세션이 손으로 한다.

| 단계 | 엔진이 만들거나 검사하는 것 | 메인 세션이 판단하는 것 | 지금 만들어진 것 |
|---|---|---|---|
| 등급 | 쓰기 목록의 경로에서 낸 등급 안과 그 까닭 | 올릴지. 내리려면 까닭 줄 | `dispatch order`가 안을 내고, 까닭 없이 낮춘 머리 등급을 거부한다. 만들지 않은 것: 요청 자체에서 등급을 정하는 것 |
| 절차 | 그 등급의 레인 구성(type·model·effort), 검토 횟수, 둘째 레인, 고른 외부 수단의 자리, 종결 조건 행 | 그 구성을 바꿀 까닭이 있는지 | `dispatch plan`이 구현 발주문 등급의 단계(역할 낱말, 확인 회차, 프로젝트가 정한 둘째 판정 레인)와, `lanes-for`가 기본 묶음의 기본표와 프로젝트의 `## lanes`에서 읽은 역할마다의 레인을 낸다. tier 에이전트 정의가 레인마다 model과 effort를 고정하고, 엔진은 등급이 요구하는 판정문 경로와 ③ · ④ 구현 앞의 목표 검토를 검사한다. 둘째 판정을 바깥 검토 도구로 고른 프로젝트는 ④에서 그것을 쓴다(실행기 1단계, 실행기 원장으로 기록). 만들지 않은 것: 그 밖의 단계에서 고른 외부 수단의 자리 |
| 발주 | 발주문의 틀(머리 줄, 쓰기 목록 틀, 종결 조건 행, 반환 형식)과 봉인 | 목표, 결정, 맥락(등록부에서 고른 결과 셋) | `dispatch plan`이 구현 발주문의 틀을 쓰기 전에 검사하고 쓴다. `dispatch order`가 형식을 검사하고, 남은 자리 표시를 거부하고, 봉인한다. 만들지 않은 것: 다른 단계 발주문의 틀 |
| 실행 | 레인 호출마다의 검사(model·effort·이름·발주문 줄·봉인)와 끊긴 레인을 잇는 안내 | 레인을 한 단계 올릴지 | setup에서 위임 구조 묶음을 고른 뒤의 Agent 게이트. 상향 근거 줄은 그 줄을 요구하는 type의 호출에서 검사한다. `next`가 발주가 아직 기다리는 레인과 깨우는 길을 댄다. 만들지 않은 것: 메시지로 레인에 맡긴 일의 기록. 그래서 그렇게 보낸 수정은 그 레인이 이 세션에서 도는 동안에만 보인다. 한 단계씩 올리는 것은 라우팅 규칙의 문장이다 |
| 반환 | 반환 저장, 판정문을 회차 장부에 회차와 함께 옮기는 것, 돌아온 레인의 처리 표시 | 반환을 읽고 원인을 판단하는 것 | 모든 프로젝트에서 반환을 저장하고(길이 검사는 lean 모드가 켜진 동안만 한다), 저장본은 공급자 토큰 형식과 개인 키의 표지·본문 조각을 가린 글이다. `review record --from-file`이 저장된 반환을 옮긴다. 반환 길이 훅이 받아들인 반환마다 기록하고, Stop 훅이 다른 까닭으로 막을 때 그 앞부분을 한 번 보여 준 뒤 처리된 것으로 본다. 손으로 하는 것: 메인 세션이 판정(고리면 모든 회차) 기록과 레인 표시를 한 번에 하는 `lanes settle`을 치거나(Stop 훅의 알림과 `lanes check`가 그 명령을 채워 낸다), `review record`를 직접 치고 기록이 없는 반환은 `lanes done`을 친다 |
| 검증 | 닿는 시험, 변경과 쓰기 목록의 대조, 변이 표본, 고른 외부 판정의 호출 | H를 받아들일지, 다음 단계로 갈지 | 작업 트리에 `scripts/test_runner.py`가 있으면 `dispatch plan`이 쓰기 목록을 보고 C1의 시험 파일을 고른다. `dispatch close`가 `run`·`grep0`·`files0` 행을 다시 돌리고 봉인 뒤 바뀐 것을 대조한다. `scripts/test_runner.py --only`가 이름 붙인 시험 파일을 돌리고, 손으로 돌리는 `--changed <기준 커밋>`은 그 커밋 뒤에 바뀐 것에 닿는 파일을 돌린다. `/devenv:cross-verify`는 사용자가 요청하면 Claude 검토자와 외부 검토자 하나가 따로 판정하게 한다. 만들지 않은 것: 실제 변경을 보고 시험을 고르는 엔진 단계, 변이 표본, 외부 판정 브리프 |
| 기록 | 등록부 행과 닫힘 표지 | 한 줄 요약 | `records add`와 `records debt`. 봉인한 발주문의 Completed 행은 닫힘 표지가 생길 때까지, 그리고 그 뒤의 종결이 통과하지 못한 동안 거부된다 |
| 병합 | 병합과 병합 기록 | 병합할지 | 브랜치가 하나이고 충돌 없는 닫힌 발주의 `dispatch merge`. 나머지는 `--sorted`로 간다 |

아래 단계 번호는 만들어진 단계의 명령을 실행 순서대로 적은 것이다.

1. **등급과 발주.** 구현 발주문이면 `dispatch plan <area folder> <name> --tree <worktree> --paths <paths>`가 등급 안과 그 절차의 단계를 내고, 목표·결정·맥락 자리에 자리 표시를 남긴 발주문의 틀을 쓴다([발주문의 틀 쓰기](../README.ko.md#발주문의-틀-쓰기) 참고). 메인 세션이 발주문 파일 `<records_root>/<area>/<name>-order.md`를 쓰거나 채운다. 머리 줄에 영역·등급(① ~ ④)·단계를 적는다. 구현 발주문이면 `dispatch order`가 쓰기 목록과 그 넓힘 줄의 경로 종류에서 등급 안을 낸다(문서 ①, 코드 경로 하나나 시험만 ②, 코드 경로 둘 이상 ③, 프로젝트가 `## grade-gates`에 선언한 게이트 경로 ④). 머리 등급이 그보다 낮으면 머리 블록에 까닭을 적은 「등급 내림」 줄이 없는 한 거부한다. 머리 줄의 이름은 `scripts/dispatch_check.py`의 `KO_LABELS`에 있는 한국어 낱말이다.
2. **발주.** `dispatch order <order>`가 형식과 등급이 요구하는 검토 구조를 검사하고 발주문을 봉인한다. 봉인은 영역 폴더의 파일, 쓰기 목록의 작업 트리, 로컬 브랜치, worktree의 상태를 기록한다. `--dry-run`은 같은 판정을 내고 봉인은 쓰지 않는다. [발주문 검사](../README.ko.md#발주문-검사)를 본다.
3. **실행.** 메인 세션이 프롬프트에 `Order file: <절대 경로>` 줄을 하나 적어 레인을 보낸다. Agent 게이트는 호출마다 `model`·`effort`·이름, 그 발주문 줄, 봉인이 있는지, 그 단위가 구조 검토를 받아야 하는지를 본다. [Agent 게이트](../README.ko.md#agent-게이트)를 본다.
4. **반환.** 레인이 반환 파일 `<name>-return.md`를 쓰고, 검토 레인이 판정문 `<name>-verdict.md`를 쓴다. 구현 발주문은 등급이 요구하는 수만큼 판정문 경로를 적는다. ②와 ③은 하나, ④는 둘이다. ③과 ④의 구현은 그 발주문의 목표 검토가 H 0이고 회차 장부가 그 판정문을 그 키의 마지막 회차로 기록한 뒤에야 시작한다. ③은 H가 남은 검토라도 그 검토의 메인 메모 `main-<order>.md`가 있고 회차 장부가 가장 늦은 회차를 기록했으면 시작할 수 있다. H가 남은 동안에도 `dispatch plan`은 발주문의 틀을 쓰고(다음 목표 검토에 필요하다), 무엇이 있어야 봉인되는지를 알린다.
5. **반환.** `review record <dir> <verdict file>`이 판정문을 회차 장부에 쓴다. 종결 검사는 장부에 없는 판정문을 받아들이지 않는다. H가 있는 판정문이 쌓이면 그 단위는 구조 검토를 받아야 하고, 그 단위의 판정문을 쓴 적 없는 새 레인만 구조 판정문을 기록할 수 있다. [검토 회차](../README.ko.md#검토-회차)를 본다.
6. **검증.** `dispatch close <order>`가 종결 조건 행(`run`·`verdict` 등)과 봉인 뒤에 바뀐 것(쓰기 목록 밖의 파일과 브랜치)을 검사한다. `live` 행은 프로젝트가 `## live-gate`에 건 경로를 고치는 구현 발주문에 필요하고, `dispatch live record`가 그 브랜치 끝에 대해 시나리오 전체의 초록 결과를 기록했을 때만 통과한다. 빨강이나 못 돌림을 답으로 받아들이는 길은 없다. [실물 결과](../README.ko.md#실물-결과)를 본다. 바깥 검토 도구가 낸 둘째 판정에 H가 남으면, 사용자가 연 뒤의 `close --triage`가 H마다 고친 커밋(첫째 검수의 마지막 회차가 그 뒤에 H 0으로 기록된 것)이나 열린 부채 줄로 받는다. 멈춤이나 문서 어긋남이 아닌 H는 사용자의 답이 있어야 부채로 간다. `close --dry-run`은 긴 행을 돌리기 전에 반환·봉인·판정문 검사를 먼저 보여 준다. `close: PASS` 뒤에 종결 표지가 생긴다. [발주 종결](../README.ko.md#발주-종결)을 본다.
7. **기록.** `records add <dir> <area> <report> <status> <summary>`가 결과를 등록부에 쓴다. 봉인한 발주문의 Completed 행은 종결 표지가 생길 때까지 거부되고, 그 뒤의 종결이 통과하지 못한 동안에도 거부된다. 이미 적힌 행은 그대로 남는다. 닫힌 발주의 재종결은 표지를 먼저 무효로 하고 통과해야만 새로 쓰므로, 강제로 끊긴 재종결도 실패로 친다. 다시 종결하면 풀린다. [기록 등록부](../README.ko.md#기록-등록부)를 본다.
8. **병합.** `dispatch merge <order>`가 닫힌 발주의 브랜치 하나를 종결 표지가 적은 끝과 경로에 견주어, 엔진이 직접 만든 병합 커밋으로, 미리 본 끝에서만 브랜치를 옮겨 병합하고 병합 기록을 쓴다. 그 표지를 쓴 뒤 마지막 종결이 통과하지 못한 발주는 거부한다. 한계: 이 명령들은 메인 세션이 차례로 부르므로, 봉인하는 순간에 목표 판정문이 바뀌거나 병합 · 등록부 쓰기와 같은 순간에 종결이 실패하면 잡지 못한다. 그 병합 전부터 열려 있던 발주의 종결은 병합이 들여온 브랜치 줄과 경로 줄, 병합한 발주의 레인 작업 트리 줄을 스스로 확인한다. 충돌이 나는 병합, 브랜치가 여럿인 발주, 손으로 한 병합은 지금처럼 `--sorted`로 간다. [닫힌 발주 병합](../README.ko.md#닫힌-발주-병합)을 본다.

고리로 띄운 단위(4.7절)에서는 4단계가 두 레인 사이에서 되풀이되고, 메인 세션은 마지막 반환을 받은 때에 모든 판정문의 5단계를 `lanes settle <lane>` 한 번으로 한다.

등급은 ①에서 ④까지 엔진이 정한 것이다. 프로젝트는 표를 바꾸지 않고 어느 경로가 게이트인지만 선언한다. 표는 등급마다 구현 앞과 뒤에 무엇을 요구하는지를, 마지막 칸은 지금 엔진이 검사하는 것을 적는다.

| 등급 | 무엇이 그 등급인가 | 구현 앞 | 구현과 검토 | 지금 엔진이 검사하는 것 |
|---|---|---|---|---|
| ① | 동작이 바뀌지 않는 고침(문서·주석·형식). 엔진은 문서 경로만 있을 때 ①을 안으로 내고, 코드를 고치되 동작이 바뀌지 않는 변경은 더 높은 등급이 안으로 나오므로, 메인 세션이 ①로 판단하고 까닭을 적은 등급 내림 줄을 쓴다 | 없음 | 실행 레인 1. 종결 조건 행이 정한다 | 판단 행(사람이 판단하는 종결 행)을 허용하지 않는다 |
| ② | 코드 경로 하나의 동작 변경, 또는 시험만 | 없음. 발주문이 곧 계획이다 | 실행 레인 1, 검수 1 | 판정문 경로 하나 |
| ③ | 코드 경로 둘 이상의 동작 변경 | 계획 레인 1과 목표 검토 1(H는 계획에 반영하고 재검토는 없다) | 실행 레인 1, 검수 1 | 판정문 경로 하나와, H 0인 목표 검토 또는 그 메인 메모와 회차 장부의 가장 늦은 회차 |
| ④ | 게이트·훅·상태 전이: 프로젝트가 `## grade-gates`에 선언한 경로, 또는 메인 세션이 올린 등급 | 메인 세션이 쓰는 설계 메모와 목표 검토 1(1회 + 확인 1회. 그 뒤에도 H가 남으면 구현하지 않는다) | 상향된 실행 레인, 검수 1, 둘째 판정 1 | 판정문 경로 둘과 H 0인 목표 검토. 둘째 판정 레인 type과 상향 근거 줄은 둘째 판정인 호출과 그 줄을 요구하는 type의 호출에서만 |

③의 계획 레인과 ④의 설계 메모는 라우팅 문장의 규칙이고 검사가 아니다. 등급마다의 비용 상한(메인 턴 수, 레인 수, 검토 회차)은 정하지 않았고 재는 것도 없다.

## 7. 가드 일람: 언제 동작하고, 무엇을 막고, 무엇을 놓치는가

종결 검사와 레인 검사가 막는 것은 실수, 다른 레인이나 세션이 같은 때 하는 일, 엔진이 판정할 수 없는 상태다. 실패를 이미 손으로 확인할 수 있는 세션(`--sorted`, 손 표시)이 일부러 하는 재배치는 이들이 막는 범위 밖이다. 다른 것으로 보이도록 일부러 만든 파일·ref·링크·이름이 그것이다. 그런 길은 한계로 적고 하나씩 막지 않는다.

| 장치 | 켜지는 조건 | 막는 것 | 판정할 수 없을 때 | 끄는 방법 | 알려진 한계 |
|---|---|---|---|---|---|
| 큰 Read 거부(`hook_read.py`) | lean 모드 켜짐, 메인 스레드 | 기준 안의 줄 범위 없이 32 KiB나 400줄을 넘는 텍스트 파일 Read | 읽을 수 없는 lean 상태는 `unknown`이다. 켜짐처럼 판정하고 경고한다 | `/devenv:lean-off` | 바이너리 파일과 `~/.claude/handoffs/`는 거부하지 않는다. 서브에이전트는 제한 없이 읽는다. 출력 형식이 문서화되지 않은 도구의 큰 출력은 막지 않는다 |
| Bash 출력 교체(`hook_bash.py`) | lean 모드 켜짐, 메인 스레드 | 16 KiB나 200줄을 넘는 출력을 앞 40줄과 파일 경로로 바꾼다 | 읽을 수 없는 lean 상태면 켜짐처럼 판정해 바꾸고 경고한다 | `/devenv:lean-off` | 형식이 틀린 교체는 Claude Code가 무시하고 디버그 파일에만 남긴다 |
| 서브에이전트가 쓴 글의 핵심(`hook_bash.py`·`lane_text.py`) | lean 모드 켜짐, 메인 스레드. 저장된 반환, `-verdict` 파일, 교차 검증 판정문, 목록에 있는 `.md`·`.txt` 가운데 git이 추적하지 않는 것을 Read 하나나 `cat <파일>` 하나로 열 때, 또는 다른 명령과 묶은 Bash 명령에 그 이름이 들 때(`python`이나 `uv`를 돌리는 명령은 뺌) | 묶은 명령은 stdout이 4,000자를 넘으면 3,000자 안의 처음과 끝, 사이의 줄 번호와 전체 출력 저장본. Read 하나나 `cat` 하나는 30줄이나 2,500자를 넘으면 첫머리로 고른 줄에 줄 번호를 단 핵심. 싣지 않은 줄은 늘 번호로 모두 댄다. 일부가 100줄이나 6,000자를 넘으면 자르고 다음 `offset`을 적는다 | 읽을 수 없는 lean 상태면 켜짐처럼 판정하고 경고한다. git이 2초 안에 답하지 않거나 핵심을 만들지 못하면 일반 한도 | `/devenv:lean-off` 또는 `전문 보여`처럼 전문을 달라는 메시지 | Grep, 여러 번 나눠 연 합, 글을 다르게 읽는 Bash 가운데 `python`이나 `uv`를 돌리는 것과 이름을 알아보지 못한 것(변수, 빈칸, 아홉째 이름이나 넷째 `cd` 뒤), 같은 명령이 찍은 diff도 함께 줄어든다, 셸 명령으로 쓴 글, `.claude` 폴더 안의 글. 줄의 뜻은 모르고, 잘린 곳의 내용(실패한 시험의 수 등)은 보이지 않을 수 있다. 실패는 발주의 종결 검사가 잡는다. 알아보지 못한 경로(대소문자를 가리지 않는 볼륨의 다른 철자, 변수가 든 `cat`)는 통째로 온다. 이름에 `-verdict`가 든 추적하지 않는 사용자의 글, 링크인 `returns/` 폴더 뒤의 모든 파일, 다른 저장소 안의 저장소에서 바깥 저장소가 추적하는 글은 핵심으로 올 수 있다. 긴 한 줄을 이어 읽는 명령의 GNU `cut -c`는 바이트로 센다. 이름에 개행이 든 파일의 핵심은 한도보다 길어질 수 있다. 경로 적기는 판정의 시간 한도 밖이라 응답이 없는 마운트가 Write의 답을 늦춘다. 지워지지 않은 전문 턴의 표지는 60분까지 남는다 |
| 회신 길이 게이트(`hook_return.py`) | lean 모드 켜짐 | 30줄이나 2,500자를 넘는 서브에이전트 회신이나 handback 보고, SubagentStop에서 정의에 `devenv-return-core: 1200`이 있는 type의 저장된 회신 가운데 포인터도 상대 넘김 턴의 것도 아니고 1,200자를 넘는 것, 정의가 확인 표시를 요구하는데 없는 것, 8줄이나 1,200자를 넘거나 비어 있지 않은 파일을 가리키지 않는 포인터 회신, SubagentStop에서는 H 줄에 증거 칸이 없거나 그 수가 H 수와 다른 판정문 회신을 한 번 돌려보낸다. 정의에 파일을 쓰는 도구가 없는 type에는 나머지를 파일에 두라고 하지 않고 줄이라고만 한다 | 읽을 수 없는 lean 상태는 켜짐처럼 판정하고 경고한다. 표지를 쓰지 못하면 거부하지 않는다. 읽을 수 없는 정의는 쓸 수 있는 쪽으로 친다. 저장하지 못한 회신은 `return_chars`를 그대로 받는다 | `/devenv:lean-off`. `return_lines`와 `return_chars`는 4배까지 올린다 | 한 번만 돌려보낸다. auto 모드에서는 에이전트마다 긴 보고를 한 번 거부한다. 팀원의 상대 넘김 턴(받은 메시지가 모두 아는 상대의 것이고, 보낸 것이 모두 전달됐고 메인 세션에게 보낸 것이 없으며, 마지막 메시지 뒤에 아는 상대에게 보낸 턴)은 전사가 그것을 보여 줄 때만 SubagentStop에서 5줄과 300자를 받는다. 조금이라도 알 수 없으면 지금 한도를 받는다 |
| 할 일 게이트(`hook_tasks.py`) | lean 모드 켜짐. 제목은 서브에이전트 포함, 줄 수는 메인 세션만 | 제목이 80자를 넘는 `TaskCreate`·`TaskUpdate` 호출. 다른 칸이 함께 있어도 거부한다. 그 호출은 아무것도 저장하지 않고, 거부 사유가 다시 보내는 길을 알린다. 할 일 목록이 끝난 줄까지 12줄 이상일 때의 `TaskCreate`. 거부 사유가 몇 줄을 뺄지 알리고, `TaskUpdate`는 줄 수 때문에 거부하지 않는다 | 읽을 수 없는 lean 상태는 켜짐처럼 판정하고 경고한다. 읽을 수 없는 입력이나 전사, 내부 오류는 막지 않는 오류이고 호출은 진행된다. 긴 제목은 줄 수를 세기 전에 거부하고, lean 모드가 꺼져 있으면 세지 못한 것을 알리지 않는다 | `/devenv:lean-off`. `## lean-limits`의 `task_rows`는 48까지 | 이미 저장된 긴 제목은 그대로다. 이미 긴 목록은 다음 `TaskCreate` 때까지 그대로다. 한 메시지에서 함께 부른 `TaskCreate`는 서로를 세지 못하고, 지우기와 함께 보낸 것은 다시 거부된다. 세션의 첫 할 일 알림 전과, 할 일이 모두 끝난 뒤 다음 알림까지는 줄 수를 세지 않는다. 서브에이전트가 바꾼 줄은 다음 알림 때 세어진다. 훅이 `timeout` 10초를 넘기면 호출이 진행된다 |
| lean 끄기 보호(`hook_read.py`, 스킬 설정) | 늘, 서브에이전트에서도(lean 모드 켜짐·꺼짐 모두) | lean 상태 파일의 Write·Edit, 그 파일로 가는 Bash 리디렉션·`rm`·`mv`·`cp`, 상태 폴더 자체를 대상으로 한 복사·옮기기·설치·동기화·풀기(훅 상태 보호), 상태 도구의 `lean off`를 실행하는 Bash. 모델은 `/devenv:lean-off`를 부를 수 없다. 상태 도구의 `lean on`은 통과한다. 꺼져 있는 동안은 세션이 시작할 때마다 사용자에게도 알린다 | 거부한다 | 끄지 않는다 | 인터프리터나 셸을 한 겹 더 거쳐 실행 중에 만든 명령은 거부하지 않는다. 풀기 명령의 묶은 선택지나 긴 별칭(`-xC`·`--cd`·`-od`), 목록 밖의 풀기 도구도 거부하지 않는다(그래서 알림을 둔다). 상태 도구와 `lean`·`off`를 함께 적은 무해한 Bash는 모든 프로젝트에서 거부한다. 훅은 호출의 작업 폴더로 프로젝트를 정하므로, 꺼진 저장소 밖으로 폴더를 옮긴 호출은 그 끔을 따르지 않는다 |
| 증거 보호(`hook_read.py`) | 언제나. 서브에이전트 포함 | 세션 전사와 서브에이전트 meta 파일, 검토 면제 파일, 검토 회차 장부와 보관본, 레인 장부 폴더, 플러그인 설치 기록 `installed_plugins.json`과 설치된 플러그인 코드, 묶음 상태의 변경. Agent 게이트가 켜진 동안 놓인 에이전트 정의의 변경. 이들의 권한·속성 변경(`chmod` 등), `mkdir`, 링크(`ln`)도 변경으로 친다. 규칙을 통과한 호출은 확실히 읽히는 명령만 한 번 더 묻는다. 확실히 선 폴더에서 하는 리다이렉션과 닫힌 표의 프로그램 15개(`rm`·`mv`·`cp`와 `trash`·`sort -o`·`gzip` 등) 및 그 선택지, 내용이 떨어지는 자리로 보는 `cp -R`이다(`<improve_root>/state`도 본다). 표 밖이면 묻지 않는다. `run_detached.py start … -- <명령>`으로 돌린 명령은 맨 명령으로 판정하고(`--log`는 쓰기, `--cwd`는 `cd`로 본다), 적힌 그대로도 판정한다. 서브에이전트(`agent_id`가 붙은 호출)의 `lanes` 변경 명령과 `review record` | 보호 대상을 적은 호출은 거부한다. 다른 호출은 stderr 한 줄과 함께 진행한다. 훅이 다른 곳에서 실패하거나 시간이 다한 서브에이전트 호출은 무엇을 적었든 거부한다 | 끄지 않는다 | 실행 중에 만든 경로, 확실하지 않은 `cd`(반복문·`||`·변수) 뒤의 상대 이름, 파이프로 넘긴 이름(`xargs rm`), `rsync`·`ditto`로 하는 폴더째 복사, 표 밖의 프로그램과 선택지, 스크립트 파일, 변수에 통째로 담은 명령, 다른 인터프리터와 도구, 이 훅이 로드되지 않은 세션. 사용자가 요청한 정리도 거부한다 |
| 사용자 층 보호 절(`hook_read.py`) | 언제나. 서브에이전트 포함 | `## context-guard`·`## lane-ledger`·`## project-off`·`## dispatch-check`·`## review-rounds`·`## cross-verify`·`## baseline-skip`·`## live-install`을 바꾸는 Write·Edit, 사용자 층 파일을 그 절의 낱말과 함께 적은 Bash | 증거 보호와 같다 | 끄지 않는다. 사용자가 손으로 고친다 | 파일을 바꿔치는 `cp`·`mv`, 실행 중에 만든 이름, 다른 도구는 거부하지 않는다. 그런 낱말을 적은 읽기용 Bash도 거부한다(받아들인 오판). 프로젝트의 `.claude/devenv.local.md`는 보호하지 않는다 |
| 설치 문(`hook_read.py`) | 사용자 층에 `## live-install`이 있는 동안의 Bash 명령. 메인 세션과 서브에이전트 모두 | 설치용 복제본을 옮기는 git 명령과 그 복제본에서 설치하는 플러그인 명령(카운터 `guard` 23). 단독으로 친 `checkout --detach <commit>`(플러그인 명령은 복제본의 HEAD)이고 실물 장부에 그 커밋의 초록 결과가 있을 때만 통과한다. 읽기와 `fetch`는 통과한다 | 장부를 읽지 못하거나 `install:` 줄이 틀리면 까닭을 대고 옮기는 명령을 거부한다. 읽기는 통과한다. 복제본을 대상으로 하는지 모르는 명령은 그대로 둔다 | 절을 손으로 지운다 | `!`로 친 명령, `/plugin` 화면, 소괄호 안의 `cd`·`pushd`·`GIT_DIR=`·실행 중에 만든 값으로 가리킨 복제본, 복제본 파일의 직접 쓰기, 커밋하지 않은 변경, git·github 마켓 |
| 서브에이전트 백그라운드 Bash 거부(`hook_read.py`) | 서브에이전트(`agent_id`가 붙은 호출)에서 늘. lean 모드 켜짐·꺼짐 모두 | `run_in_background`를 참 값(`true`나 참으로 읽히는 다른 값)으로 둔 Bash 호출(카운터 `guard` 20). 자기 백그라운드 명령이 도는 동안 턴을 끝낸 레인은 그 명령이 끝나도 깨어나지 않는다. 거부 사유는 같은 명령을 앞에서 돌려 기다리고, 호출마다 도구의 timeout 안에 끝나게 나눠 돌리고, 떠 있어야 하는 프로세스는 앞 실행 명령 안에서 띄워 반환 전에 끝내라고 알린다 | 그 서브에이전트 호출을 「could not be judged」 사유로 거부한다(카운터 `guard` 17) | 끄지 않는다 | Monitor 도구와 앞 실행 명령 안의 셸 `&`·`nohup`은 거부하지 않는다. 도구의 timeout을 넘긴 앞 실행 호출을 하네스가 백그라운드로 옮기는 경우도 이 거부가 막지 않는다. 메인 세션 호출은 판정하지 않는다 |
| 서브에이전트 닫힌 목록(`hook_read.py`) | 서브에이전트에서 늘. 발주 봉인 폴더가 있는 저장소에서, 또는 그런 저장소에 닿는 경로를 적은 때에, 보호 이름을 실행하거나 쓰는 Bash 명령. 보호 이름은 증거 이름(발주 봉인 폴더·`<improve_root>/state`·판정문 파일)과 엔진 스크립트 이름이다 | 보호 이름이 실행되는 것(명령 낱말, 인터프리터가 돌리는 스크립트와 모듈, 코드, 읽기가 아닌 명령과 함께 저장한 본문), 쓰기 대상(리다이렉션, 읽기 표 밖 프로그램의 낱말, 그 프로그램에 넘기는 대입), 파이프·`< <(...)`·here-string·heredoc으로 그런 프로그램에 넘어가는 글에 있는 것. 프로그램의 제 낱말에 든 판정문 이름은 기록 자리에 닿을 수 있는 경로이거나, `이름=값` 낱말의 값이거나, 실행 때 만들어지거나, 파일로 리다이렉트하거나 쓰거나 코드를 실행하는 것으로 알려진 프로그램의 것일 때만 센다. 엔진 스크립트는 시험 실행과 엔진 읽기로만 실행할 수 있고, 쓰기 대상에서는 호출이 `~/.claude` 아래 경로를 적을 때만 이름을 센다. 보호 이름을 적은 호출에서 판정할 수 없는 것도 거부한다. 구현 tier의 판정문 heredoc은 어느 저장소에서나 거부한다 | 거부한다 | 끄지 않는다 | 세지 않는 것: 읽기 명령의 낱말, 커밋 메시지, 검색어, 주석, 보호 대상에 닿지 않는 glob. 놓치는 것: 저장한 파일을 다음 호출에서 실행하는 것, 프로그램의 출력을 파일에 받아 같은 호출에서 실행하는 것, 저장소의 엔진 소스를 바꾸는 것. 잘못 막는 것: 보호 이름을 적은 호출에서 실행 때 만들어지는 낱말, 증거 파일을 읽는 `awk` 같은 표 밖 프로그램, 증거 파일을 읽기만 하는 파이썬 코드 |
| 판정문 삭제 거부(`hook_read.py`) | 서브에이전트에서 늘. 닫힌 목록과 같은 저장소에서, 다른 거부가 먼저 걸리지 않은 `rm`·`mv`나 단순한 `trash`가 든 Bash 명령 | 호출 폴더의 저장소와 그 main worktree의 기록 영역에 있는 판정문을, 이름을 적지 않고 지우거나 옮기는 것(카운터 `guard` 22). 판정문이 든 폴더, 기록 영역을 품은 폴더, 그런 것으로 펼쳐지는 `*`·`?` glob을 본다. 확실히 읽히는 형식만 판정한다. 폴더를 바꾸는 첫 명령 앞이나 글자 그대로인 폴더로 가는 맨 앞 `cd` 뒤의 상대 경로, 확실히 선 폴더에서 읽은 상대 경로, 그리고 절대 경로다. 폴더에서 기록 영역과 겹치는 부분만 훑고, 5,000개를 넘으면 거부한다 | 거부한다 | 끄지 않는다 | 세지 않는 것: 판정문이 없는 폴더, 저장소의 사본, 다른 저장소, 기록 영역으로 옮기는 명령. 확실하지 않아 통과시키는 것: 확실하지 않은 방법으로 폴더를 바꾼 뒤의 상대 경로, 중괄호, `[ ]`, 따옴표가 섞인 glob, `~`나 `$`가 든 낱말. 놓치는 것: `xargs`에 준 이름, `ln -sfn`, 코드(`shutil.rmtree`), `git rm`·`git checkout`, 이름이 다른 같은 프로그램 |
| 서브에이전트 dispatch 거부(`hook_read.py`) | 서브에이전트에서 늘 | `dispatch order`·`close`·`merge`·`plan`. `--reseal` 없는 `order --dry-run`, `plan --dry-run`, `audit`은 통과한다 | 거부한다 | 끄지 않는다 | 변수에 통째로 담았거나 스크립트 파일에 만든 명령은 잡지 못한다 |
| 판정문 쓰기 거부(`hook_read.py`) | 늘, 구현 tier(정의가 발주문 줄을 요구함)의 서브에이전트 | 기록 영역(설정된 records root와 improve root, 그리고 각각의 기본값) 안 판정문 파일의 Write·Edit. Bash에서는 닫힌 목록이 거부한다 | 거부한다 | 끄지 않는다 | 기록 영역 밖의 판정문은 거부하지 않는다. meta 파일을 읽을 수 없는 팀원은 type을 알 수 없다 |
| 놓인 파일 보호(`hook_read.py`) | 늘, 메인 세션과 서브에이전트 | `/devenv:setup`이 `~/.claude` 아래 놓은 파일의 Write·Edit·Bash 쓰기, `~/.claude/CLAUDE.md`의 devenv 블록 변경 | 증거 보호와 같다 | 끄지 않는다. 묶음 파일을 고치고 `/devenv:setup`을 실행한다 | `CLAUDE.md`를 쓰는 Bash 명령은 통째로 거부한다. 호출에서 드러나지 않는 변경은 증거 검사만 찾는다 |
| 진입 스크립트 보호(`hook_read.py`) | 늘, 메인 세션과 서브에이전트 | `~/.claude/scripts/devenv_engine.py`를 바꾸는 도구 호출 | 증거 보호와 같다 | 끄지 않는다. `/devenv:setup`이 놓는다 | 그 스크립트를 적었는데 정확히 읽을 수 없는 명령(명령 낱말 앞의 변수, `find -exec`)은 무해해도 거부한다 |
| 교차 검증 장부 보호(`hook_read.py`) | 늘, 메인 세션과 서브에이전트 | 어느 폴더든 `*-xv-ledger.jsonl` 파일의 Write·Edit·Bash 쓰기 | 증거 보호와 같다 | 끄지 않는다 | 실행기의 단계 출력 파일은 보호하지 않는다 |
| 보고 턴의 Read 거부(`hook_read.py`) | lean 모드 켜짐, 메인 스레드, 입력한 메시지에 보고 문구가 있는 턴 | `/devenv:resume-handoff`의 읽기 계획 밖의 Read(쓸 수 있는 계획이 없으면 `~/.claude/handoffs/`와 세션의 폴더가 든 프로젝트의 `.devenv-handoff/sessions/` 밖의 Read). 턴이 끝날 때까지(그 턴에 띄우거나 깨운 서브에이전트가 있으면 그 반환 알림을 받는 턴까지), 길어도 60분 | 읽을 수 없는 lean 상태는 켜짐처럼 판정한다 | `/devenv:lean-off`. 다음 메시지를 보내면 끝난다 | Bash로 읽는 것은 거부하지 않는다. 메시지 어디에 있든 보고 문구가 보고 턴을 연다 |
| Agent 게이트(`hook_agent.py`) | `/devenv:setup`에서 위임 구조 묶음을 고름. 메인 세션과 서브에이전트의 호출 | `model`이나 `effort`가 없거나 정의의 고정값과 다른 호출. 둘 다 고정하지 않은 type의 `name`, 고정값을 담은 `<task>-<model>-<effort>`가 아닌 이름. `FORK_REASON: conversation-context`가 없는 `fork`. 빠진 `devenv-requires-line: <label>` 줄 | `the Agent gate cannot judge this call:`과 무엇이 깨졌는지 적고 거부한다. 묶음 상태 파일이 없을 때만 판정 없이 진행한다 | `## project-off` `agent-gate`(저장소 하나) | managed settings와 `--agents` 플래그는 읽지 않는다. 적은 모델이 실제로 돌았는지는 확인하지 않는다. 인터프리터가 없으면 모든 훅(이 게이트 포함)이 막지 않는 오류로 끝나 호출이 진행된다 |
| 둘째 판정 레인 검사(`hook_agent.py`) | Agent 게이트가 동작하는 곳의 둘째 판정 호출: 둘째 판정 목록의 type이거나, `Verdict file:`의 key가 `-judge`로 끝남 | 프로젝트의 레인이 아닌 type, 레인이 외부 검토 도구일 때는 그런 호출 전부, 목록 type의 호출에 그 줄이 정확히 1개가 아닌 것 | 거부한다. 기본 레인으로 떨어지지 않는다 | `## project-off` `agent-gate` | 다른 type이 `-judge` 없는 판정문 이름으로 한 둘째 판정은 알아보지 못한다 |
| 검토 회차 세기(`hook_agent.py`·`review_rounds.py`) | Agent 게이트가 동작하는 곳에서, git 저장소 안의 `Verdict file: <path>` 줄 1개가 있는 호출 | 장부 행이 없는 판정문이 그 경로에 있음. `exempt-check --require-key-in-question`을 통과하지 못한 채 `## review-rounds`의 상한을 넘은 회차(상한 회차가 H 1 이상을 남긴 뒤의 확인 회차 하나는 넘은 것이 아니다). 구조 검토가 필요한 단위 | 읽을 수 없는 장부나 판정문은 거부다. git 밖에서는 회차를 세지 않고 알림 한 줄과 함께 진행한다 | `## project-off` `agent-gate` | 그 줄이 없는 검토 호출은 세지 않는다. 증거 보호가 읽지 못하는 경로로는 장부 행을 쓸 수 있다. 지적 수는 판정문 둘째 줄이 적은 그대로다. SendMessage로 다시 부른 검수는 회차 상한에 걸리지 않고, 회차 장부를 판정할 수 없을 때 메시지는 알림 없이 통과한다 |
| 발주문 검사(`hook_agent.py`·`## dispatch-check`) | Agent 게이트가 동작하는 곳에서 `Order file: <absolute path>` 줄이 있는 호출. 명령은 어느 층에 `command:` 줄이 있을 때 돌고, 경로·구조·봉인 검사는 명령이 없어도 돈다 | 명령이 있을 때: 0이 아닌 종료 코드, 시작하지 못하거나 300초 안에 끝나지 않은 명령, 발주문 줄 2개, 절대 경로가 아니거나 파일이 아닌 경로, 명령이 있는 프로젝트 층 파일이 사용자가 아니라 저장소에서 왔을 수 있는 경우(어떤 명령도 실행하지 않는다). 명령이 없어도: 읽을 파일을 가리키지 않는 `-order.md` 값, 구조 검토가 필요한 단위의 발주문, records root의 영역 폴더에 있는데 봉인이 없는 발주문 | 거부한다. 훅 자체의 360초 제한 시간보다 먼저 거부한다. lean 모드가 켜진 곳에서 통과한 메인 세션의 호출문이 800자를 넘으면 거부하지 않고 다음 호출을 줄이라는 안내를 붙인다 | `command:` 줄을 지운다(세 검사는 남는다). `## project-off` `agent-gate` | 그 줄이 없는 호출은 검사하지 않는다. 프로젝트 층 파일의 명령은 모델이 바꾸거나 지울 수 있다. 반드시 지켜야 하는 검사는 사용자 층에 둔다. git으로 오지 않은 파일과, 오는 길에 필터가 내용을 바꾼 파일은 사용자의 것으로 본다 |
| 컨텍스트 정지(`hook_context.py`) | 메인 세션의 모든 Stop. lean 모드와 관계없다 | block 수준의 턴 종료. 채움 주기마다 `max-blocks`(2)번까지(사용량이 `warn` 미만으로 읽힌 정지에서 새 주기가 시작된다) | 사용량을 모르면 stderr 한 줄과 함께 종료를 진행한다. 설정을 읽지 못하면 창 크기의 자체 압축 지점을 쓰고 doctor가 경고한다 | 사용자 층 `## context-guard` `off: true` | 턴 끝에 재지만 Claude Code는 턴 중간에도 압축할 수 있다. `window`를 적지 않으면 창 크기를 추정한다. 사용자 층 파일을 `cp`·`mv`로 바꾸면 `off: true`를 넣을 수 있다(doctor가 보여 준다) |
| 레인 검사(`hook_context.py`) | 서브에이전트를 시작했거나, 레인 meta 파일·장부 줄이 있거나, 표 끝 줄이나 남은 작업 표로 끝나는 세션의 메인 Stop | 맞는 차단 사유가 없는 대기 행, 현재 해시가 없거나 행 수가 다른 표 끝 줄, 끝 줄 없는 남은 작업 표. 한 턴에 세 번까지. 처리 표시도 없고 아직 보여 주지도 않은 반환은 그것만으로는 막지 않는다: 그 종료는 사용자의 화면에 알림 한 줄을 내고 통과하고, 다른 까닭의 막는 글이 기록된 반환의 앞부분을 한 번 보여 준다(기록이 없는 반환은 손 표시가 필요하다) | 오류가 나면 종료를 진행하고 매 종료마다 `[devenv] lane check error …`를 보여 준다. 깨진 장부 줄은 알림에 적는다. 2분 안에 meta 파일이 없는 레인은 판정하지 못했다고 알린다. 앞부분을 읽을 수 없는 기록된 반환은 막지 않고 알림 한 줄을 낸다 | 사용자 층 `## lane-ledger` `off: true`나 `## project-off` `lane-check` | 어디에도 적지 않은 일, 거짓 `declared` 사유는 정한 시간 동안 맞는 것으로 친다, 실제 이유가 아닌데 맞는 근거, 행 수를 맞춘 손 표, 앞 세션의 행은 넘어오지 않는다, 보임 기록을 쓴 뒤 하네스가 잃은 막는 글의 반환은 보지 못한 채 처리된 것이 된다. 반환만 있는 종료의 알림 줄은 메인 세션이 아니라 사용자에게 간다. 컨텍스트 block 수준 이상에서는 검사가 돌지 않아, `max-blocks`를 다 썼거나 핸드오프를 쓴 뒤의 그런 종료는 알림 없이 통과한다 |
| 유휴 검사(`hook_context.py`) | 백그라운드 셸 명령이 도는 동안, 레인 검사가 판정하는 메인 세션 Stop | 실행 중인 레인도 대기 행도 없는 턴 종료. 레인 검사의 세 번에 함께 센다 | 백그라운드 작업 목록이 없는 Stop 입력은 판정하지 않는다 | `## project-off` `lane-idle`·`lane-check`, 또는 `## lane-ledger` `off: true`(사용자 층) | `shell` 항목만 실행으로 센다. 기록이 계속 바뀌는 stale 레인은 실행 중으로 친다 |
| 증거 검사(`hook_context.py`) | 컨텍스트 block 수준 미만의 메인 세션 Stop | 마지막 비교 뒤 바뀌었거나 줄었거나 지워진 증거 파일, 설치 기록과 다른 놓인 파일(`## baseline-skip`에 적은 것은 세션 중에 바뀌었을 때만). 턴마다 한 번까지 막는다 | 오류가 나거나 지문을 쓰지 못하면 알리고 막지 않는다 | 끄지 않는다 | block 수준 이상의 종료(`max-blocks`를 다 쓰면 알림도 없다), 사용자 중단, 컨텍스트 한도 종료는 비교하지 않는다. 덧붙인 위조 줄, 새 파일, 파일 가운데의 같은 길이 변경은 보지 못한다 |
| worker-rules(`hook_subagent_start.py`) | 정의에 `omitClaudeMd: true`가 있는 에이전트, 또는 그 정의의 고정값으로 이름 붙인 레인(`<task>-<model>-<effort>`)이 시작함 | 막지 않는다. 사용자 층과 프로젝트 층의 `## worker-rules`를 더한다 | 4000자를 넘으면 아무것도 더하지 않고 stderr 한 줄을 남긴다. doctor가 경고한다 | 사용자 층의 `project: off`가 프로젝트 몫을 뺀다 | 내장 type과 플러그인 type에는 type 이름으로는 더하지 않는다. 이름 붙은 레인은 type과 관계없이 이름의 토큰으로 판정한다. 다른 모양의 이름을 붙인 레인에는 더하지 않는다. 메인 세션으로 돌린 에이전트에서는 `omitClaudeMd`가 무시된다 |
| 핸드오프 게이트(`check_handoff.py`·`handoff_state.py --resume`) | `CLAUDE_CODE_SESSION_ID`나 파일의 `**Session:**`이 UUID | `/handoff` 뒤 사용자 메시지·Before Handoff 줄·검토 행을 빠뜨린 핸드오프 파일. 기록 안 된 메시지가 있는 동안의 `continue: yes`(계속 인자가 없을 때) | `WARNING: … not checked: <reason>`. 종료 코드와 `continue:`는 바뀌지 않는다 | 스위치가 없다 | 결정했지만 입력하지 않은 것은 잡지 못한다 |
| 검토 회차 면제(`exempt-check`) | 상한을 넘은 검토 호출에서 Agent 게이트가 부른다. 프로젝트 게이트나 메인 세션도 부를 수 있다 | 정확히 맞는 행이 없는 회차(상한 회차가 H 1 이상을 남긴 뒤의 확인 회차 하나에는 Agent 게이트가 행을 요구하지 않는다). 게이트의 `--require-key-in-question`에서는 key와 회차를 적은 질문에 `Run round <N> once`로 답한 기록이 없는 회차 | 종료 코드 3·5·7. Agent 게이트는 거부하고, 프로젝트 게이트는 차단으로 바꾼다 | Agent 게이트의 호출은 `## project-off` `agent-gate`. 프로젝트 게이트는 스스로 정한다 | 파일이 모델이 쓸 수 있는 폴더에 있다. 증거 보호가 읽지 못하는 경로로는 행을 더할 수 있다. 같은 답이 다른 저장소의 행을 뒷받침할 수 있다 |

각 행의 한계는 [훅이 막지 못하는 것](../README.ko.md#훅이-막지-못하는-것)·[레인 검사가 잡지 못하는 것](../README.ko.md#레인-검사가-잡지-못하는-것)·[Agent 게이트](../README.ko.md#agent-게이트)·[발주문 검사](../README.ko.md#발주문-검사)·[한계](../README.ko.md#한계)에서 왔다. 전체 문장은 그 절에 있다.

## 8. 범위 밖과 앞으로: devenv가 하지 않는 것과 확인하지 않은 것

devenv가 하지 않는 것:

- 설정(권한·환경 변수)을 설치하지 않는다. doctor는 `## doctor-settings`에 적은 설정 키 이름의 유무만 알린다.
- 놓은 파일이 묶음에서 빠지거나 플러그인을 지워도 그 파일을 지우지 않는다.
- 교차 비판의 외부 도구·model·effort를 고르지 않는다. 답은 사용자의 것이고 기본값은 없음이다. 프로젝트가 둘째 판정으로 고르지 않는 한 등급의 어느 절차도 외부 검토 도구를 부르지 않는다. `/devenv:cross-verify`는 사용자가 요청할 때만 부른다.
- Windows에서 돌지 않는다.
- 엔진은 세션을 여는 본인의 홈에서 받치고, 저장소를 받은 다른 사람에게는 닿지 않는다. 저장소와 함께 가는 것은 저장소가 담은 파일뿐이고, 그 사람이 플러그인을 설치하지 않으면 엔진의 어떤 장치도 그 사람에게 동작하지 않는다.
- 강제가 컨텍스트를 얼마나 아끼는지 재지 않는다. 개발자 모드는 강제가 동작한 횟수를 센다.
- 게이트는 발주문 내용을 판정하지 않는다. 무엇이 발주문이고 무엇을 담아야 하는지는 층이 `## dispatch-check`에 둔 명령이 정한다(엔진 자체 형식은 그런 명령 하나인 `dispatch order`가 판정한다). `Order file:` 줄이 없는 호출은 검사하지 않는다. `-order.md`로 끝나는 값은 명령이 없어도 검사한다(파일, 그 단위의 구조 검토, records root의 영역 폴더에 있으면 봉인). 그래서 그곳에 둔 프로젝트 자체 발주문에는 엔진 봉인이 필요하다.
- 판정문이나 답의 뜻을 읽지 않는다. 판정문은 `H n · M n · L n` 줄로만 센다. 검토 한 회차를 더 돌리는 「예」는 고정 라벨 `Run round <N> once`뿐이다.
- 앞 세션의 대기 행을 새 세션으로 넘기지 않는다. 새 표는 `other sessions: N open rows`만 보인다. 넘기려면 `lanes add`로 다시 더한다.

아직 만들지 않은 것(1절의 목표가 이것을 모두 포함한다. 그 절의 표는 첫째·둘째·넷째 일을 일부만 된다고 적고 항목 일부만 이름 붙인다. 이 목록은 이 판에서 아는 항목을 담는다). 목록은 6.9절의 단계 순서대로 앞에서 뒤로 적고, 마지막에 프로젝트 쪽을 적는다.

- 요청에서 등급을 정하는 것. 쓰기 목록과 머리 줄의 등급은 메인 세션이 적는다. `dispatch order`는 구현 발주문의 쓰기 목록 경로에서 등급 안을 내고 까닭 없이 낮춘 머리 등급을 거부하지만, 요청을 쓰기 목록으로 바꾸는 것은 없다. `/devenv:cycle`의 `grading` 지점은 다른 척도다. 프로젝트의 위험 등급과 검증 레인을 적는 자리이고, 발주문의 등급 ① ~ ④가 아니다.
- 올린 등급의 근거를 요구하는 검사. `dispatch order`는 까닭 없이 낮춘 머리 등급은 거부하지만 안보다 높은 등급은 필수인 등급 사유 줄이 올린 까닭을 말하는지 보지 않고 받는다.
- 구현이 아닌 단계의 절차와 발주문의 틀. `dispatch plan`은 구현 발주문 등급의 단계를 내고 그 틀(역할 줄을 채운 머리 줄, 쓰기 목록, 종결 조건 행, 반환 형식)을 쓰며 목표·결정·맥락은 메인 세션에 남긴다. `--role review|judge|goal`을 주면 검토 레인 발주 글의 `Verdict file:` 줄(회차는 엔진이 정한다)과 반환에 대한 고정 글 한 줄을 찍는다. 검토 레인 발주 글의 나머지는 메인 세션이 쓰고, 탐색·계획·검증·운영 단계의 발주문은 여전히 메인 세션이 전부 쓴다. `--role structure`(메인 세션 전용)를 주면 구조 검토가 필요한 단위에 대해 회차 장부에서 읽은 `Verdict file:` 줄, 구조 판정의 반환 규칙(한 곳에 두며 구조 관문의 거부 글과 `next: structure review` 줄도 같은 것을 찍는다), 세는 판정마다 H 수만큼의 지적 줄을 둔 반환 틀을 찍는다.
- 여러 단위가 기대는 결정의 기록. 등록부에는 보고와 부채의 행이 있고, 결정 하나를 거기 기대는 단위들에 묶는 것은 없다. 짓지 않는다. 이 저장소의 기록에는 결정을 못 찾아 시간을 잃은 일이 없고, 결정의 자리는 이미 셋이다(단위의 메인 메모, 핸드오프, 검토 모음). 그렇게 시간을 잃은 기록이 둘 생기면 다시 연다.
- 호출의 타입이 발주문의 역할 줄과 맞는지 견주는 것. `lanes-for`는 기본 묶음의 기본표와 프로젝트의 `## lanes`에서 역할마다의 레인(타입·model·effort)을 내고, `dispatch plan`은 그 등급의 구현 레인을 역할 줄에 쓰지만, Agent 게이트는 호출을 그 줄과 견주지 않는다.
- 긴 실행을 기다리는 길(짓는 중). 서브에이전트의 백그라운드 명령은 거부되고(7절), 도구의 시간 한도를 넘긴 앞 실행은 하네스가 백그라운드로 옮기며 그때 턴을 끝낸 레인은 그것이 끝나도 깨어나지 않고, 긴 실행을 떼어 시작하고 기다리는 엔진 명령은 없다.
- 엔진이 반환을 처리하는 것. 시작은 메인 세션이 직접 한다. `lanes settle`이 판정 기록(저장된 반환이면 `--from-file`, 고리면 모든 회차), 레인 표시, 그 레인을 기다리던 행의 이름 알림을 한 명령으로 하고, 그 행을 바꾸는 명령은 따로 친다. `review record`와 `lanes done`은 두 쓰기를 따로 하며, `lanes done`은 반환 길이 훅이 기록하지 않은 반환에 필요하다(기록된 반환은 Stop 훅이 앞부분을 보여 준 뒤 처리된 것으로 본다). `next`가 발주가 아직 기다리는 레인을 대지만, 메시지로 레인에 맡긴 일은 어느 기록에도 없어 그 레인이 이 세션에서 도는 동안에만 보인다.
- 남은 지적(M과 L, 재현되지 않은 것)을 엔진이 미룬 일로 올리는 것. 짓지 않는다. 열 단위에 대면 94줄이 생겼을 것인데 메인 세션이 옮긴 것은 8줄이고 그 가운데 일이 된 것은 없다. 실제로 본 손실은 닫히지 않는 줄이고, 그 번호는 이제 `records add`가 댄다(어떤 지적을 옮기는지는 README의 「기록 등록부」에 있다). 메인 세션이 부채 파일에 옮기지 않은 지적이 결함이 되면 다시 연다.
- 종결 검사를 넘어선 엔진의 검증: 실제 변경을 보고 시험 고르기(손으로 돌리는 `scripts/test_runner.py --changed`는 고르지만 그것을 돌리는 엔진 단계는 없다. `dispatch plan`은 작업 트리에 `scripts/test_runner.py`가 있을 때 쓰기 목록만 보고 C1의 시험 파일을 고른다), 변이 표본, 외부 판정의 브리프와 호출. 외부 판정의 멈춤 규칙도 포함한다(자리마다 1회 + 확인 1회. 그 뒤 남는 것은 후속 목록으로 옮기고, 종결 조건은 그 목록에 실렸는가이다).
- 병합된 트리에서, 병합이 바꾼 것으로 고른 시험을 돌리는 엔진 단계.
- 뒤에 드러난 결함의 원인 단위와 등급을 적는 칸.
- 거부한 호출이 곧 다른 모양으로 통과했는지를 세는 것. 새로 거부하는 규칙이 답해야 하는 물음이다(`CLAUDE.md` Goal). 지금 낱말을 읽는 거부의 한 예는 사용자 층 파일의 이름과 보호 절 낱말이 함께 든 Bash 읽기의 거부다.
- 초록인 실물 결과가 없는 커밋을 손으로 병합하는 것과, 사용자가 `## live-install`에 적은 복제본 밖의 설치를 막는 것. `live` 종결 조건 행은 종결과 `dispatch merge`만 막고, 설치 문은 그 복제본만 지킨다. 엔진은 시나리오를 돌리지도 않고, 세션이 돌렸는지 확인하지도 않는다. 신고된 것을 기록할 뿐이다.
- 단위가 도는 동안 사람이 손으로 커밋하는 저장소. 종결 검사는 작업 트리와 브랜치를 봉인 때와 견주고 누가 바꿨는지는 가리지 않으므로, 사람의 커밋이 손으로 가를 변경(`--sorted`)으로 나올 수 있다.
- 둘째 판정 밖에서 등급마다 절차에 외부 수단을 끼울 자리. 사이클의 `external-critic` 지점, `## cross-critic` 답, `/devenv:cross-verify`는 있다. 어느 등급의 절차도 그것들을 부르지 않고, 바깥 검토 도구로 돌 수 있는 것은 둘째 판정뿐이다(`lane: cross-critic`).
- 등급마다의 비용 상한(메인 턴 수, 레인 수, 검토 회차)과 그것을 재는 것.
- 값을 묻고 써 주는 프로젝트 setup. `points`(와 견본 뒤의 `init-project`)는 덮어쓰기 지점마다 그 읽기가 내는 답, 층마다 그 지점의 절이 있는지, 그대로 두면 일어나는 일을 보이고, 값이 어느 층에서 왔는지는 말하지 않는다. 6.2절의 여섯 묶음을 묶음으로 보이지는 않고, 묻지도 쓰지도 않는다.
- 지금 항목을 받는 지점(3절)보다 더 많은 자리에 항목을 더하는 것, 그리고 장치를 같은 계약의 프로젝트 자체 도구로 바꿔 끼우는 것.
- 어떤 도구든 다시 돌려도 안전하고 같은 답을 내는 것. 다음 한 걸음은 `next`가 대지만(README의 「발주의 다음 한 걸음」), 봉인한 발주문에 `dispatch order`를 다시 부르면 exit 6이다.
- 메인 세션이 일을 직접 하는 것을 막는 훅. 메인 세션 규칙 파일에 문장으로만 있다. Agent 게이트는 위임 구조 묶음을 고른 곳에서만 동작한다.

확인하지 않은 것(README에 적힌 것):

- 대화형 세션에서 스킬의 스크립트 줄이 승인 창을 여는지. headless 실행은 확인했다.
- 대화형 세션이 전사를 언제 쓰는지, 붙여 넣기 표지가 대화형 `UserPromptSubmit` 입력에 닿는지.
- 프로세스 안 팀원(in-process teammate)의 Stop, 그리고 그 팀원이 `omitClaudeMd`를 따르는지.
- 동시에 막는 Stop 훅 두 개를 Claude Code가 어떻게 합치는지.
- 모델이 `context N%` 알림을 보는지.

다른 플러그인과의 관계:

- 컨텍스트 사용량으로 막는 다른 플러그인의 Stop 훅이 devenv와 함께 돌 수 있다. 다른 훅이 먼저 막은 턴에서는 다음 Stop이 `stop_hook_active`를 달고 오고, devenv의 컨텍스트 검사는 그것을 통과시킨다.
- 다른 플러그인이 정의한 에이전트 type은 지침 파일을 계속 읽는다. SubagentStart 훅은 거기에 worker-rules를 더하지 않는다. `agent-def`는 그 type을 플러그인 설치 경로에서 찾는다.
- Agent 게이트는 플러그인 type을 포함한 모든 type의 호출을 검사한다. 정의가 model이나 effort를 고정한 type은 그 값으로 불러야 한다.
