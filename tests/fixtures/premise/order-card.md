# 발주: 견본 구현 - 결정 카드 견본

영역: engine · 등급: ④ · 단계: 구현
목표: 견본 종결 검사가 통과한다. 조항: C-66 · C-93
등급 사유: 게이트 판정을 새로 세운다(④).
등급 애매: 아니오 · ④와 ③ · ④
역할: worker-a · tier-a · level-a
쓰기 목록: (worktree `../wt` 안) `scripts/x.py` · `tests/`(시험 폴더) ; (엔진 저장소 안) `.improve/engine/NAME-return.md` · `.improve/engine/NAME-question.md`
작업 트리: `../wt`(브랜치 `feat/x`). 브랜치가 다르면 멈춘다
선행: `.improve/engine/demo-plan-goal-verdict.md`(목표 검토)

## 할 일

1. 물음 파일에 `rules/sample-rules.md:4`의 줄 전체와 두 유형을 싣는다.

## 종결 조건

- C1 · run: `git -C ../wt branch --show-current` → `feat/x`
- C2 · run: `test -f ../wt/scripts/x.py` → exit 0
- C3 · grep0: `grep -rn NEEDLE ../wt/scripts` → 0줄
- C4 · files0: `../wt/tmp/*.log` → 0
- C5 · verdict: `.improve/engine/NAME-verdict.md` (첫째 검수) → H 0
- C6 · verdict: `.improve/engine/NAME-judge-verdict.md` (둘째 판정) → H 0
- C7 · registry: `.improve/engine/_registry.md` `| NAME |` → 0행
- C8 · 판단: 반환 표가 맞다 → 메인 확인

## 반환 형식

첫 줄은 받은 추가 지시 수다.
마지막 두 줄은 「주요 결정과 이유」와 「더 나은 길」로 시작한다.
