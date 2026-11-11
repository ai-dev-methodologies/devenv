# devenv 청사진

[English](blueprint.md) | 한국어

이 문서는 devenv의 전체 설계를 소유한다. 무엇을 위한 것인지, 부품이 어떻게 맞물리는지, 어떤 순서로 쓰는지를 다룬다. 인자·종료 코드·설정 범위는 [README](../README.ko.md)에 두고, 이 문서는 되풀이하지 않고 링크로 가리킨다. 왜 이렇게 동작하는지는 [docs/article.ko.md](article.ko.md)가 설명한다.

## 1. 요약: 플러그인 하나가 어디서나 같은 Claude Code 환경을 세우고 규칙을 장치로 지킨다

devenv는 스킬 7개와 훅 등록 9개를 담은 Claude Code 플러그인이다. 여러 머신·여러 프로젝트에서 Claude Code를 쓰며 어디서나 같은 작업 환경을 원하는 사람을 위한 것이다. 하는 일은 세 가지다.

- 공용 기본 묶음을 `~/.claude`에 놓고 플러그인 버전마다 최신으로 유지한다. 묶음은 규칙 파일·에이전트 정의·연결 명령·진입 스크립트·`CLAUDE.md` 표시 블록이다. 사용자가 동의한 뒤에만 놓는다.
- 작업 규칙을 장치로 바꾼다. 장치는 거부하거나 막는 훅과 검사하는 스크립트다. 지침 파일에 문장으로만 있는 규칙에는 기대지 않는다.
- 한 세션이 알던 것을 핸드오프 파일로 다음 세션에 넘긴다. 세션이 끝나도 결정이 사라지지 않는다.

프로젝트는 엔진이 아니라 값을 바꾼다. 사용자 층과 프로젝트 층이 엔진 기본값의 이름 붙은 지점을 덮어쓴다.

## 2. 풀려는 문제: 문장으로만 있는 규칙은 지켜지지 않으므로 문제마다 장치를 둔다

| 문제 | 무엇이 잘못되는가 | 장치 |
|---|---|---|
| 문장으로만 적은 규칙은 지켜지지 않는다 | 「필요한 줄만 읽는다」 같은 규칙이 대체로 지켜지다가, 비용이 가장 클 때 깨진다 | 거부하거나 바꾸는 훅(큰 Read, 큰 Bash 출력, 긴 서브에이전트 회신). lean 모드가 켠다 |
| 세션이 끝나면 맥락이 사라진다 | 결정과 이유, 버린 방법, 실행 중인 일의 상태가 다음 세션에서 빠진다 | `/devenv:handoff`가 검사를 통과한 핸드오프 파일 하나를 쓴다. `/devenv:resume-handoff`가 그 파일을 읽고 실행 중인 일을 확인해 브리핑한다 |
| 핸드오프보다 압축이 먼저 온다 | 컨텍스트가 차면 Claude Code가 대화를 압축하고, 세션은 넘기기 전에 세부를 잃는다 | 컨텍스트 정지 훅이 압축 지점 전에 턴 종료를 막고 `/devenv:handoff`를 요구한다 |
| 메인 세션이 직접 일해 컨텍스트가 찬다 | 파일 내용과 긴 보고가 세션이 끝날 때까지 메인 대화에 남는다 | 지침 파일 없이 시작하는 tier 에이전트 정의, 모든 서브에이전트 호출에 model·effort를 요구하는 Agent 게이트, 회신 길이 게이트 |
| 대기 중인 일이 근거 없이 서 있다 | 남은 작업 표의 행이 뒤에 아무것도 없이 「나중에」로 기다린다 | 레인 장부. 대기 행마다 엔진이 확인하는 근거와 차단 사유를 적고, 근거가 맞지 않는 동안 Stop 훅이 막는다 |
| 머신마다 설정이 달라진다 | 규칙 파일·에이전트 정의·명령이 머신마다 다르다 | `/devenv:setup`이 적용하고 세션 시작 때 최신으로 유지하는 기본 묶음. `/devenv:doctor`가 설치를 점검한다 |
| 증거를 그 증거의 대상인 모델이 고칠 수 있다 | 도구 호출로 바뀐 전사·면제 행·장부 줄은 거짓 근거로 검사를 통과시킨다 | 증거 보호가 그것을 바꾸는 도구 호출을 거부한다. 면제 행과 장부 줄은 엔진 명령이 쓴다 |

## 3. 설계 원칙: 규칙은 엔진이 갖고 값은 층이 갖는다

아래 원칙은 모두 이 저장소의 코드가 지킨다.

- **공통 동작은 엔진에 있고, 프로젝트는 값만 덮어쓴다.** 프로젝트 층에는 목록에 있는 덮어쓰기 지점만 둘 수 있다. 목록은 `scripts/rules_layer.py`에 있다. 핸드오프 지점 4개·cycle 지점 14개·`lean-limits`·`paths`·`worker-rules`·`priority`다. 그 밖의 `## ` 절은 `WARNING: rules file section outside override points`를 출력하고 적용하지 않는다.
- **층은 셋이고 뒤 층이 이긴다.** 순서는 엔진 기본값, 사용자 층 `~/.claude/devenv.local.md`, 프로젝트 층 `<toplevel>/.claude/devenv.local.md`다. 뒤 층이 적지 않은 것은 앞 층을 따른다. 몇 지점은 다르게 합쳐지고, 지점마다 그렇게 적혀 있다.

| 지점 | 층을 합치는 방식 |
|---|---|
| `worker-rules` | 두 층을 잇는다. 사용자 층이 앞이고 우선한다고 표시한다 |
| `priority` | 프로젝트 층의 절이 통째로 이긴다 |
| `lane-ledger` | 프로젝트 층은 값을 더 엄격하게만 바꾼다 |
| `lean-limits` | 값은 기본값의 4배까지만 올릴 수 있다 |

- **가드를 끄거나 약하게 하는 설정은 사용자 층에서만 읽는다.** 해당하는 설정은 다음과 같다. 프로젝트 파일에서는 읽지 않는다. 프로젝트 파일은 모델이 날마다 고치는 저장소에 있기 때문이다.
  - `## context-guard`·`## project-off`·`## lean-full-keywords`·`## doctor-settings`·`## cross-critic`
  - `## lane-ledger`의 `off: true`, `## worker-rules`의 `project: off`
  - 이 가운데 세 절(`context-guard`·`lane-ledger`·`project-off`)은 모델의 Write·Edit·Bash 호출도 거부한다.
- **증거는 엔진 명령만 쓴다.** 검토 회차 면제 행은 `exempt-record`가 쓴다. 레인 장부 줄은 `lanes` 명령이 쓴다. 기본 묶음 상태는 묶음 스크립트가 쓴다. 세션 전사는 Claude Code가 쓴다. 증거 보호는 이것을 바꾸는 도구 호출을 모두 거부한다.
- **판정할 수 없으면 그렇다고 알린다. 조용히 넘어가지 않는다.** 무엇을 하는지는 잘못 통과시켰을 때의 비용에 따라 다르다.

| 장치 | 판정할 수 없을 때 |
|---|---|
| 증거 보호 | 보호 대상(사용자의 `~/.claude`, 면제 파일, 묶음 상태)을 적은 호출은 거부한다. 다른 호출은 stderr 한 줄과 함께 진행한다 |
| Agent 게이트 | `[devenv] Agent gate skipped: <reason>` 한 줄과 함께 호출을 진행시킨다 |
| 컨텍스트 정지 훅 | stderr 한 줄과 함께 턴 종료를 진행시킨다 |
| 레인 검사 | 턴 종료를 진행시키고, 고칠 때까지 매 종료마다 `[devenv] lane check error …`를 보여 준다 |
| lean 훅 | 읽을 수 없는 lean 상태 파일은 꺼짐이 아니라 `unknown`이다. 보이는 경고와 함께 호출을 진행시킨다 |
| 게이트 안의 진입 스크립트 | 종료 코드 4(엔진 없음)는 차단이다 |

- **엔진은 특정 프로젝트의 이름을 갖지 않는다.** 엔진이 아는 경로 키는 `improve_root`·`artifacts_root` 두 개다. 프로젝트의 다른 파일 이름은 그 프로젝트 층이 정한다. tier 에이전트 이름은 실행할 때 묶음 manifest에서 읽으므로 엔진 코드에 적지 않는다. 공개될 모든 파일에서 한 사람이나 한 프로젝트에 속한 이름·경로를 찾는 시험이 있다.

## 4. 다이어그램: 같은 시스템을 여섯 방향에서 본다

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
    subgraph SKILLS["스킬 (7)"]
        SH["handoff · resume-handoff"]
        SL["lean · lean-off"]
        SC["cycle"]
        SD["doctor"]
        SS["setup"]
    end
    subgraph HOOKS["훅 스크립트 (8)"]
        HR["hook_read"]
        HB["hook_bash"]
        HRT["hook_return"]
        HSS["hook_session_start"]
        HP["hook_prompt"]
        HC["hook_context"]
        HSA["hook_subagent_start"]
        HA["hook_agent"]
    end
    subgraph SCRIPTS["엔진 스크립트"]
        ST["handoff_state · check_handoff · run_log"]
        DS["devenv_state"]
        RL["rules_layer"]
        LL["lane_ledger"]
        RE["review_exempt"]
        AD["agent_def"]
        BS["baseline_sync"]
        DR["doctor"]
        CC["cross_critic"]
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
    HOOKS --> RL
```

- 스킬은 설치 때 지정한 인터프리터로 `bin/devenv-py`를 거쳐 엔진 스크립트를 부른다.
- 모든 훅은 `rules_layer`로 설정을 읽는다. Stop 훅은 `lane_ledger`의 레인 검사를 돌린다.
- 상태 파일마다 쓰는 스크립트가 정해져 있다. 보호 대상 파일을 바꾸는 도구 호출은 증거 보호와 lean 끄기 보호가 거부한다.

### 4.3 한 턴: 어느 훅이 무엇을 보는가

```mermaid
flowchart TD
    IN["사용자 메시지"] --> P["UserPromptSubmit: hook_prompt<br/>lean 켜짐: 전체 응답 키워드나 질문이면 줄 상한을 푼다"]
    P --> T{"도구 호출"}
    T -->|"Read, Write, Edit, Bash"| R["PreToolUse: hook_read<br/>lean: 큰 Read, lean 끄기<br/>항상: 증거 보호, 보호 절"]
    R --> B["PostToolUse Bash: hook_bash<br/>lean: 큰 출력을 앞부분과 파일 경로로 바꾼다"]
    T -->|"Agent, Task"| A["PreToolUse: hook_agent<br/>위임 구조 선택 시: model과 effort, 고정값 일치"]
    A --> S["SubagentStart: hook_subagent_start<br/>레인 표지, tier 에이전트에 worker-rules"]
    S --> E["SubagentStop 또는 SubagentHandback: hook_return<br/>lean: 30줄 넘는 회신을 한 번 돌려보낸다"]
    B --> T
    E --> T
    T -->|"턴 종료"| ST["Stop: hook_context"]
    ST --> CX["컨텍스트 검사<br/>70퍼센트부터 알림, block 수준에서 차단"]
    CX --> LC["레인 검사<br/>대기 행, 처리 안 된 반환, 표 해시"]
    LC --> DONE["턴이 끝나거나 사유와 함께 막힌다"]
```

- 마름모는 갈림길이다. 상자마다 이벤트·스크립트·대상을 적었다.
- 「lean」은 lean 모드가 켜진 곳에서만 동작한다는 뜻이다. 증거 보호·Agent 게이트·worker-rules·Stop 훅은 lean 모드와 관계없다.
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
    C -->|"yes: --c 있음, 기록 안 된 메시지 없음"| GO["브리핑 뒤 Exact Next Step 실행"]
    C -->|"no"| WAIT["브리핑 뒤 사용자를 기다린다"]
```

- block 수준의 기본값은 94%다. Claude Code의 자동 압축 지점이 더 이르면 그 2포인트 앞으로 낮아진다. 세션당 2번까지 막는다.
- `continue: yes`는 인자(`--c`·`--continue`)만 만든다. 핸드오프 본문의 문장은 근거가 아니다.
- `/handoff` 시작 뒤 사용자가 보낸 메시지를 파일이 인용하지 않으면 `continue`는 no가 된다.

### 4.5 레인 수명: 대기 행마다 근거가 있다

```mermaid
flowchart TD
    REQ["띄울 일"] --> Q{"지금 띄우는가"}
    Q -->|"예"| AG["Agent 호출이 Agent 게이트를 통과한다"]
    AG --> RUN["실행 중인 레인<br/>SubagentStart 표지, 세션 폴더의 meta 파일"]
    RUN --> RET["반환<br/>회신 길이 안의 회신"]
    RET --> HAN["lanes done: 반환 처리"]
    Q -->|"아직"| ADD["lanes add, 차단 사유와 근거"]
    ADD --> J{"Stop 때 차단 사유가 맞는가"}
    J -->|"예"| TAB["행이 lanes table에 남는다"]
    TAB --> J
    J -->|"아니오"| BLK["Stop 차단: 띄우기, 새 근거로 defer, drop"]
    BLK --> Q
    RET -->|"Stop 때 미처리"| BLK2["Stop 차단: lanes done 또는 lanes baseline"]
    BLK2 --> HAN
```

- 차단 사유는 일곱 종류다. `lane`·`files`·`user`·`busy`·`declared`·`capacity`·`none`이다. 메인 세션이 바쁘다는 것은 차단 사유가 아니다.
- 실행 중인 레인과 반환된 레인은 세션 폴더에서 읽는다. 손으로 더하는 것은 대기 행뿐이다.
- Stop 훅은 한 턴에 세 번까지 막는다. 그 뒤에는 해결되지 않은 이름을 보여 주고 턴을 끝낸다.

### 4.6 설치와 갱신: 동의 없이는 아무것도 쓰지 않는다

```mermaid
flowchart TD
    I1["claude plugin marketplace add"] --> I2["python 옵션과 함께 claude plugin install"]
    I2 --> I3["새 세션: /devenv:doctor, 마지막 줄 fail=0"]
    I3 --> S1["/devenv:setup: 질문 네 개"]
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

- 질문 네 개는 위임 구조 묶음, 메인 세션 묶음, `CLAUDE.md` 블록 절, 교차 비판이다.
- 엔진이 기대는 것은 동의하면 묻지 않고 설치한다. 연결 명령·컨텍스트 정지 규칙·진입 스크립트·사용자 규칙 파일(없을 때만)이 그것이다.
- 사용자가 고친 파일이나 기록 없이 원래 있던 파일은 충돌이다. `/devenv:setup`에서 고를 때만 덮어쓴다.

## 5. 구성 요소: 스킬 7개, 훅 등록 9개, 기본 묶음 하나, 상태 파일

### 5.1 스킬

| 스킬 | 실행하는 쪽 | 목적 | 언제 쓰는가 |
|---|---|---|---|
| `/devenv:handoff` | 사용자 또는 모델 | 검사를 통과한 핸드오프 파일 하나를 쓴다. 실행 중인 일은 멈추지 않는다 | 세션을 넘기기 전, 또는 컨텍스트 정지 훅이 요구할 때 |
| `/devenv:resume-handoff [--c]` | 사용자 또는 모델 | 이 프로젝트의 최신 핸드오프를 읽고 실행 중인 일을 확인해 브리핑한 뒤 기다리거나 이어 간다 | 다음 세션을 시작할 때 |
| `/devenv:lean` · `session` · `status` | 사용자 또는 모델 | 이 프로젝트나 이 세션에 lean 모드를 켜거나 상태를 알린다 | lean 훅이 동작하기를 바라는 곳 |
| `/devenv:lean-off` | 사용자만, 직접 입력 | 이 프로젝트의 lean 모드를 끈다 | lean 모드를 멈출 때. 모델은 부를 수 없다 |
| `/devenv:cycle <task>` | 사용자만 | 기본 사이클을 돈다. 계획, critic 레인 1개, 개정, 실행, 적대 검증 1회다 | 계획·검토·검증을 거쳐야 하는 작업 |
| `/devenv:doctor` | 사용자만 | 설치를 점검하거나 개발자 모드를 바꾸거나 프로젝트 규칙 파일을 만든다 | 설치 뒤, 갱신 뒤, 무언가 동작하지 않을 때 |
| `/devenv:setup` · `decline` | 사용자만 | 동의를 받아 기본 묶음을 검토·적용하거나, 이 버전을 거절했다고 기록한다 | 설치 뒤 한 번, 그리고 충돌이나 새 묶음에 답이 필요할 때 |

전체 표: [스킬](../README.ko.md#스킬).

### 5.2 훅

| 이벤트(matcher) | 스크립트 | 보는 것 | 막거나 바꾸는 것 | 끄는 곳 |
|---|---|---|---|---|
| UserPromptSubmit | `hook_prompt.py` | 사용자 메시지(붙여 넣은 글 제외) | 그 턴의 보고 줄 상한을 푸는 메모를 더한다 | lean 모드 끄기 |
| SessionStart | `hook_session_start.py` | 지침 파일의 시작 부하, lean 상태, 묶음 버전, `## priority`, `## project-off` | 충돌 없는 묶음 갱신을 쓰고 알림을 더한다 | 끄지 않는다. 막는 것이 없다 |
| PreToolUse(Read, Write, Edit, Bash) | `hook_read.py` | 파일 경로와 명령 문자열 | 큰 Read(lean), 모델의 lean 끄기(lean), 증거와 사용자 층 보호 절의 변경(항상) | lean 부분은 lean 모드 끄기. 항상 부분은 끌 수 없다 |
| PreToolUse(Agent, Task) | `hook_agent.py` | `subagent_type`·`model`·`effort`, 정의의 고정값 | `model`이나 `effort`가 없거나 고정값과 다른 호출 | `## project-off` `agent-gate`, 또는 위임 구조 묶음을 고르지 않음 |
| PreToolUse(SubagentHandback) | `hook_return.py handback` | 서브에이전트의 보고 | `return_lines`(30)를 넘는 보고. 에이전트마다 한 번 | lean 모드 끄기 |
| PostToolUse(Bash) | `hook_bash.py` | Bash 출력 크기 | 16 KiB나 200줄을 넘는 출력을 앞 40줄과 파일 경로로 바꾼다 | lean 모드 끄기 |
| Stop | `hook_context.py` | 컨텍스트 사용량, 레인 장부, 세션 폴더, 그 턴의 표 끝줄 | block 수준의 턴 종료, 레인 문제가 남은 동안의 턴 종료 | `## context-guard` `off: true`. `## lane-ledger` `off: true`나 `## project-off` `lane-check`(사용자 층) |
| SubagentStop | `hook_return.py stop` | 서브에이전트의 마지막 회신 | `return_lines`를 넘는 회신을 한 번 돌려보낸다 | lean 모드 끄기 |
| SubagentStart | `hook_subagent_start.py` | 에이전트 type과 두 층의 `## worker-rules` | 막지 않는다. tier 에이전트에 worker-rules를 더하고 레인 표지를 남긴다 | 사용자 층의 `project: off`가 프로젝트 몫을 뺀다 |

자세한 내용: [훅이 강제하는 것](../README.ko.md#훅이-강제하는-것).

### 5.3 기본 묶음이 놓는 것

| 종류 | 항목 | 놓는 곳 | 설치 |
|---|---|---|---|
| 연결 명령 | `/handoff`·`/resume-handoff`·`/lean` | `~/.claude/commands/` | 항상 |
| 컨텍스트 정지 규칙 | `context-stop-handoff.md` | `~/.claude/rules/` | 항상 |
| 고정 진입 스크립트 | `devenv_engine.py` | `~/.claude/scripts/` | 항상 |
| 사용자 규칙 파일 | 핸드오프 추가 규칙과 `## doctor-settings`를 담은 `devenv.local.md` | `~/.claude/` | 항상. 없을 때만 놓고 추적하지 않는다 |
| 위임 구조 묶음 | tier 에이전트 정의 7개(탐색 1·구현 3·검토 2·판정 1단계), `subagent-model-routing.md`, `main-session-scope.md`, 블록 항목 3개 | `~/.claude/agents/`·`~/.claude/rules/`·블록 | 고를 때. Agent 게이트도 켜진다 |
| 메인 세션 묶음 | `parallel-first-main-role.md`·`user-input-visibility.md` | `~/.claude/rules/` | 고를 때 |
| `CLAUDE.md` 블록 | `DEVENV:START`와 `DEVENV:END` 표지 사이의 항목 49개(절 10개) | `~/.claude/CLAUDE.md` | 고른 절과 항목만 |
| 교차 비판 한도 확인 스크립트 | 교차 비판이 지정할 수 있는 외부 검토 도구용 스크립트 하나 | `~/.claude/scripts/` | 그 도구를 고를 때만 |

자세한 내용: [기본 묶음](../README.ko.md#기본-묶음).

### 5.4 상태 파일

| 위치 | 내용 | 쓰는 쪽 |
|---|---|---|
| `~/.claude/handoffs/` | 핸드오프 파일, `history/` 줄, `.state/` 상태 파일과 개발자 모드 기록 | `/devenv:handoff`·`handoff_state.py`·실행 기록과 사건 기록 스크립트 |
| `~/.claude/state/lean-mode.json` · `devenv-dev.json` | 프로젝트·세션별 lean 모드, 개발자 모드 | `devenv_state.py` |
| `~/.claude/state/lanes/` | 레인 장부, 서브에이전트 시작 표지, 차단 횟수 | `lane_ledger.py`·SubagentStart 훅·Stop 훅 |
| `~/.claude/state/devenv-baseline.json` | 적용한 버전, 동의, 고른 묶음과 항목, 파일 해시 | `baseline_sync.py` |
| `~/.claude/backups/devenv-baseline/` | 묶음 적용이 덮어쓴 파일의 사본 | `baseline_sync.py` |
| `<improve_root>/state/review-exemptions.tsv` | 검토 회차 면제 행 | `exempt-record` |
| `<plugin data>/bash-out/` | 바꿔 넣은 Bash 출력의 전문 | `hook_bash.py` |

전체 목록: [실행하면 생기는 파일](../README.ko.md#실행하면-생기는-파일).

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

세션에서 `/devenv:setup`을 실행한다. 질문 네 개를 권장안과 함께 묻는다.

| 질문 | 권장 | 「예」가 바꾸는 것 |
|---|---|---|
| 1. 위임 구조 | 예 | tier 에이전트 정의 7개와 라우팅 규칙을 놓고, 블록 항목 3개를 더하고, 모든 세션에 Agent 게이트를 켠다 |
| 2. 메인 세션 | 예 | 작업 순서 규칙과 사용자 입력 표시 규칙을 놓는다 |
| 3. 블록 절 | Operating rules·Git hygiene·Coding guidelines | 고른 항목을 `~/.claude/CLAUDE.md`의 표시 블록에 쓴다. 아무것도 고르지 않으면 `CLAUDE.md`를 열지 않는다 |
| 4. 교차 비판 | 이미 쓰는 것. 없으면 none | 도구·model·effort를 사용자 층의 `## cross-critic`에 저장한다. `none`이면 교차 비판이 없다 |

그다음 dry-run이 쓸 내용을 보여 준다. 같은 이름의 기존 파일과 고른 항목과 같은 말을 하는 블록 밖 줄은 있을 때만 묻는다. 「예」라고 답하기 전에는 아무것도 쓰지 않는다. `/devenv:setup decline`은 이 버전을 거절했다고 기록한다.

### 6.3 일상 사용

1. 훅이 동작할 곳에 lean 모드를 켠다. `/devenv:lean`은 이 프로젝트, `/devenv:lean session`은 이 세션이다. `/devenv:lean status`로 확인한다.
2. 일을 서브에이전트에 맡긴다. 위임 구조 묶음이 있으면 모든 Agent 호출에 type의 고정값과 같은 `model`·`effort`를 적는다.
3. 대기 행은 차단 사유와 근거를 붙여 레인 장부에 넣는다. `<python>`은 설치 때 지정한 인터프리터다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes add <name> --blocker <kind> --evidence <text>
   ```

4. 남은 작업 표는 손으로 쓰지 않고 장부에서 출력한다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes table
   ```

5. 반환된 레인을 처리한 뒤 처리했다고 표시한다.

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes done <agent id>
   ```

6. Stop 훅이 턴 종료를 막으면 사유를 읽는다. 사유는 문제마다 그대로 실행되는 명령을 적는다. 행을 띄우거나, 맞는 근거로 `lanes defer`하거나, `lanes drop`하거나, 반환을 `lanes done`한다. 컨텍스트 때문에 막혔으면 `/devenv:handoff`를 실행한다.

자세한 내용: [레인 장부](../README.ko.md#레인-장부), [작업 순서](../README.ko.md#작업-순서).

### 6.4 세션 넘기기

1. 세션 A에서 `/devenv:handoff`(연결 명령으로는 `/handoff`)를 실행한다. 파일 경로와 `Resume: ready` 여부를 알린다.
2. 쓰는 동안 세션이 묻는 것에 답한다. `/handoff` 시작 뒤 보낸 메시지는 파일의 `## After Handoff`에 모두 인용해야 한다. 이 세션의 전사를 읽을 수 있으면 검사기는 빠진 파일을 실패시킨다.
3. 같은 프로젝트의 세션 B에서 `/devenv:resume-handoff`를 실행하면 브리핑한 뒤 기다린다. `/devenv:resume-handoff --c`는 브리핑 뒤 `Exact Next Step`을 이어 간다.

스킬은 연결 명령 `/handoff`로 부른다. After Handoff·Before Handoff 게이트는 전사에서 `/handoff` 입력을 찾으며 `/devenv:handoff`는 보지 못한다. 자세한 내용: [핸드오프와 재개](../README.ko.md#핸드오프와-재개).

### 6.5 프로젝트에 맞추기

1. 프로젝트 규칙 파일을 만든다. `/devenv:doctor init-project`가 모든 지점을 예시 제목으로 담아 파일을 쓴다.
2. `.claude/devenv.local.md`를 `.gitignore`에 넣는다. git이 무시할 때까지 doctor 줄 `rules-ignored`가 경고한다.
3. 프로젝트에 필요한 덮어쓰기 지점만 `## <id>` 절로 적는다.

| 프로젝트 층이 바꿀 수 있는 것 | 프로젝트 층이 바꿀 수 없는 것 |
|---|---|
| 핸드오프 지점 4개(`runner-completion`·`state-files`·`forbidden-writes`·`values`) | `## context-guard`·`## project-off`·`## lean-full-keywords`·`## doctor-settings`·`## cross-critic` |
| cycle 지점 14개. `lane-ledger`는 더 엄격하게만 | `## lane-ledger`의 `off: true`나 검사를 느슨하게 하는 값 |
| `lean-limits`. 기본값의 4배까지 | 목록 밖의 모든 절 |
| `paths`·`worker-rules`·`priority` | 모든 Agent 호출에 model·effort를 적는 규칙 |

자세한 내용: [프로젝트 층이 덮어쓰는 지점](../README.ko.md#프로젝트-층이-덮어쓰는-지점).

### 6.6 자체 게이트가 있는 저장소에서 쓰기

자체 Agent 게이트나 레인 검사를 아직 쓰는 저장소는 사용자 층에서 그 저장소만 엔진 장치를 끈다.

```
## project-off
/abs/path/of/main-worktree: agent-gate, lane-check
```

그러면 세션 시작 때 `[devenv] project-off: <devices> off for this repository`가 보이고 `/devenv:doctor`가 그 저장소를 적는다. 증거 보호와 보호 절은 켜진 채로 남는다.

프로젝트 훅이나 게이트 도구는 플러그인 폴더가 아니라 고정 진입 스크립트로 엔진을 부른다.

```sh
<python> ~/.claude/scripts/devenv_engine.py --gate <command> [arguments...]
```

- 명령은 닫힌 목록이다. `paths`·`exempt-record`·`exempt-check`·`agent-def`·`lanes`다.
- `--gate`는 종료 코드 0을 그대로 두고 나머지를 모두 2로 바꾼다. PreToolUse 훅은 2를 차단으로 읽는다. 게이트에서 종료 코드 4(엔진 없음)는 언제나 차단이다.
- Stop 훅은 `--gate`를 쓰지 않는다. 종료 코드 4에서는 사용자에게 알리고 통과시킨다. 거기서 막으면 모든 턴 종료가 막힌다.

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

### 6.8 끄기와 제거

| 끌 대상 | 방법 |
|---|---|
| lean 모드 | `/devenv:lean-off`를 직접 입력한다 |
| 컨텍스트 정지 | 사용자 층 `## context-guard`에 `off: true`를 손으로 적는다 |
| 레인 검사 | 사용자 층 `## lane-ledger`의 `off: true`, 또는 한 저장소만 `## project-off`의 `lane-check` |
| Agent 게이트 | 한 저장소만 `## project-off`의 `agent-gate` |
| 프로젝트의 worker-rules | 사용자 층 `## worker-rules`의 `project: off` |
| 기본 묶음 파일 하나 | 사용자 층 `## baseline-skip` 아래 `- file: <path under ~/.claude>` |

플러그인을 지우려면 다음을 순서대로 실행한다.

```sh
claude plugin disable devenv@devenv
claude plugin uninstall devenv@devenv --keep-data
claude plugin marketplace remove devenv
```

`~/.claude/state/`와 `~/.claude/handoffs/` 아래 파일, `~/.claude/`에 놓인 묶음 파일과 블록은 남는다. 손으로 지운다. 이전 내용은 백업 폴더에 있다. 자세한 내용: [갱신과 제거](../README.ko.md#갱신과-제거).

## 7. 가드 일람: 언제 동작하고, 무엇을 막고, 무엇을 놓치는가

| 장치 | 켜지는 조건 | 막는 것 | 판정할 수 없을 때 | 끄는 방법 | 알려진 한계 |
|---|---|---|---|---|---|
| 큰 Read 거부(`hook_read.py`) | lean 모드 켜짐, 메인 스레드 | 기준 안의 줄 범위 없이 32 KiB나 400줄을 넘는 텍스트 파일 Read | 읽을 수 없는 lean 상태는 `unknown`이다. 경고와 함께 호출을 진행한다 | `/devenv:lean-off` | 바이너리 파일과 `~/.claude/handoffs/`는 거부하지 않는다. 서브에이전트는 제한 없이 읽는다. 출력 형식이 문서화되지 않은 도구의 큰 출력은 막지 않는다 |
| Bash 출력 교체(`hook_bash.py`) | lean 모드 켜짐, 메인 스레드 | 16 KiB나 200줄을 넘는 출력을 앞 40줄과 파일 경로로 바꾼다 | 읽을 수 없는 lean 상태면 바꾸지 않고 경고한다 | `/devenv:lean-off` | 형식이 틀린 교체는 Claude Code가 무시하고 디버그 파일에만 남긴다 |
| 회신 길이 게이트(`hook_return.py`) | lean 모드 켜짐 | 30줄을 넘는 서브에이전트 회신이나 handback 보고를 한 번 돌려보낸다 | 읽을 수 없는 lean 상태는 경고와 함께 통과한다. 표지를 쓰지 못하면 거부하지 않는다 | `/devenv:lean-off`. `return_lines`는 4배까지 올린다 | 한 번만 돌려보낸다. auto 모드에서는 에이전트마다 긴 보고를 한 번 거부한다 |
| lean 끄기 보호(`hook_read.py`, 스킬 설정) | lean 모드 켜짐 | lean 상태 파일의 Write·Edit와 상태 도구의 `lean off`를 실행하는 Bash. 모델은 `/devenv:lean-off`를 부를 수 없다 | 큰 Read 거부와 같다 | 끄지 않는다 | 상태 파일의 리디렉션·`rm`·`mv`·`chmod`는 거부하지 않는다(그 뒤 상태는 `unknown`). 셸을 한 겹 더 거쳐 실행 중에 만든 명령도 거부하지 않는다. 상태 도구와 `lean`·`off`를 함께 적은 무해한 Bash는 거부한다 |
| 증거 보호(`hook_read.py`) | 언제나. 서브에이전트 포함 | 세션 전사·검토 면제 파일·레인 장부 폴더·묶음 상태의 변경. Agent 게이트가 켜진 동안 놓인 에이전트 정의의 변경. 서브에이전트의 장부 변경 | 보호 대상을 적은 호출은 거부한다. 다른 호출은 stderr 한 줄과 함께 진행한다 | 끄지 않는다 | 실행 중에 만든 경로, `cd` 뒤 상대 이름 쓰기, 스크립트 파일, 다른 인터프리터와 도구, 이 훅이 로드되지 않은 세션. 사용자가 요청한 정리도 거부한다 |
| 사용자 층 보호 절(`hook_read.py`) | 언제나. 서브에이전트 포함 | `## context-guard`·`## lane-ledger`·`## project-off`를 바꾸는 Write·Edit, 사용자 층 파일을 그 절의 낱말과 함께 적은 Bash | 증거 보호와 같다 | 끄지 않는다. 사용자가 손으로 고친다 | 파일을 바꿔치는 `cp`·`mv`, 실행 중에 만든 이름, 다른 도구는 거부하지 않는다. 그런 낱말을 적은 읽기용 Bash도 거부한다(받아들인 오판) |
| Agent 게이트(`hook_agent.py`) | `/devenv:setup`에서 위임 구조 묶음을 고름 | `model`이나 `effort`가 없거나 정의의 고정값과 다른 서브에이전트 호출 | `[devenv] Agent gate skipped: <reason>`과 함께 호출을 진행한다 | `## project-off` `agent-gate`(저장소 하나) | managed settings와 `--agents` 플래그는 읽지 않는다. 적은 모델이 실제로 돌았는지는 확인하지 않는다 |
| 컨텍스트 정지(`hook_context.py`) | 메인 세션의 모든 Stop. lean 모드와 관계없다 | block 수준의 턴 종료. 세션당 `max-blocks`(2)번까지 | 사용량을 모르면 stderr 한 줄과 함께 종료를 진행한다. 설정을 읽지 못하면 창 크기의 자체 압축 지점을 쓰고 doctor가 경고한다 | 사용자 층 `## context-guard` `off: true` | 턴 끝에 재지만 Claude Code는 턴 중간에도 압축할 수 있다. `window`를 적지 않으면 창 크기를 추정한다. 사용자 층 파일을 `cp`·`mv`로 바꾸면 `off: true`를 넣을 수 있다(doctor가 보여 준다) |
| 레인 검사(`hook_context.py`) | 서브에이전트를 시작했거나, 레인 meta 파일·장부 줄이 있거나, 표 끝줄로 끝나는 세션의 메인 Stop | 맞는 차단 사유가 없는 대기 행, 처리 표시 없는 반환, 현재 해시가 없는 표 끝줄. 한 턴에 세 번까지 | 오류가 나면 종료를 진행하고 매 종료마다 `[devenv] lane check error …`를 보여 준다. 2분 안에 meta 파일이 없는 레인은 판정하지 못했다고 알린다 | 사용자 층 `## lane-ledger` `off: true`나 `## project-off` `lane-check` | 어디에도 적지 않은 일, 거짓 `declared` 사유는 정한 시간 동안 맞는 것으로 친다, 실제 이유가 아닌데 맞는 근거, 행 수를 맞춘 손 표, 앞 세션의 행은 넘어오지 않는다 |
| worker-rules(`hook_subagent_start.py`) | 기본 묶음이 놓은 tier 에이전트 type이 시작함 | 막지 않는다. 사용자 층과 프로젝트 층의 `## worker-rules`를 더한다 | 4000자를 넘으면 아무것도 더하지 않고 stderr 한 줄을 남긴다. doctor가 경고한다 | 사용자 층의 `project: off`가 프로젝트 몫을 뺀다 | 내장 type과 플러그인 type에는 더하지 않는다. 메인 세션으로 돌린 에이전트에서는 `omitClaudeMd`가 무시된다 |
| 핸드오프 게이트(`check_handoff.py`·`handoff_state.py --resume`) | `CLAUDE_CODE_SESSION_ID`나 파일의 `**Session:**`이 UUID | `/handoff` 뒤 사용자 메시지·Before Handoff 줄·검토 행을 빠뜨린 핸드오프 파일. 기록 안 된 메시지가 있는 동안의 `continue: yes` | `WARNING: … not checked: <reason>`. 종료 코드와 `continue:`는 바뀌지 않는다 | 스위치가 없다 | 플러그인 이름 `/devenv:handoff`로 부른 호출은 보지 못한다. 결정했지만 입력하지 않은 것은 잡지 못한다 |
| 검토 회차 면제(`exempt-check`) | 상한을 넘는 회차 전에 게이트나 메인 세션이 묻는다 | 정확히 맞는 행이 없는 회차. 전사 확인을 걸면 맞는 사용자 답이 없는 회차 | 종료 코드 3·5·7. 게이트가 차단으로 바꾼다 | 부를지는 프로젝트 게이트가 정한다 | 파일이 모델이 쓸 수 있는 폴더에 있다. 증거 보호가 읽지 못하는 경로로는 행을 더할 수 있다. 같은 답이 다른 저장소의 행을 뒷받침할 수 있다 |

각 행의 한계는 [훅이 막지 못하는 것](../README.ko.md#훅이-막지-못하는-것)·[레인 검사가 잡지 못하는 것](../README.ko.md#레인-검사가-잡지-못하는-것)·[한계](../README.ko.md#한계)에서 왔다. 전체 문장은 그 절에 있다.

## 8. 범위 밖과 앞으로: devenv가 하지 않는 것과 확인하지 않은 것

devenv가 하지 않는 것:

- 설정(권한·환경 변수)을 설치하지 않는다. doctor는 `## doctor-settings`에 적은 설정 키 이름의 유무만 알린다.
- 놓은 파일이 묶음에서 빠지거나 플러그인을 지워도 그 파일을 지우지 않는다.
- 교차 비판의 model·effort를 고르지 않는다. 외부 검토 도구를 직접 부르지도 않는다. 그 명령은 프로젝트가 정한다.
- Windows에서 돌지 않는다.
- 강제가 컨텍스트를 얼마나 아끼는지 재지 않는다. 개발자 모드는 강제가 동작한 횟수를 센다.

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
</content>
</invoke>
