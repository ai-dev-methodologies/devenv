# 발주: 견본 구현 - 검사 견본

영역: engine · 등급: ④ · 단계: 구현
목표: 견본 검사가 통과한다. 조항: C-61 · C-65
등급 사유: 게이트 판정을 새로 세운다(④).
등급 애매: 아니오 · ④와 ③ · ④
역할: worker-a · opus · high
쓰기 목록: (worktree `../wt` 안) `scripts/x.py` · `tests/`(시험 폴더) · 브랜치 `feat/x`(커밋 1개 + 합치기 1개) · worktree `../wt2`(새로 생김) ; (엔진 저장소 안) `.improve/engine/NAME-return.md`
작업 트리: `../wt`(브랜치 `feat/x`). 브랜치가 다르면 멈춘다
선행: `.improve/engine/demo-plan-goal-verdict.md`(목표 검토)

## 할 일

1. 시험을 먼저 쓴다.

```
목표: 코드 블록 안의 줄은 표지로 세지 않는다
- C1 · run: 코드 블록 안 → 아무것
```

## 종결 조건

- C1 · run: `uv run --no-project --directory ../wt python -m unittest discover -s tests -p test_x.py` → OK
- C2 · run: `uv run --no-project --directory ../wt python -m unittest discover -s tests` → OK · Ran >= 10
- C3 · run: `git -C ../wt status --porcelain` → 0줄
- C4 · run: `git -C ../wt branch --show-current` → `feat/x`
- C5 · run: `test -f ../wt/scripts/x.py` → exit 0
- C6 · grep0: `grep -rnE "(02|29)" ../wt/scripts` → 0줄
- C7 · run: `grep -c NAME .improve/engine/_registry.md` → 1
- C8 · files0: `../wt/tmp/*.log` `../wt/out.txt` → 0
- C9 · verdict: `.improve/engine/NAME-verdict.md` (첫째 검수) → H 0
- C10 · verdict: `.improve/engine/NAME-judge-verdict.md` (둘째 판정) → H 0
- C11 · registry: `.improve/engine/_registry.md` `| NAME |` → 1행
- C12 · 판단: 반환 표가 맞다 → 메인 확인

## 반환 형식

첫 줄은 받은 추가 지시 수다.
마지막 두 줄은 「주요 결정과 이유」와 「더 나은 길」로 시작한다.
