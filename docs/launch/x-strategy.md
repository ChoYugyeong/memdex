# X(트위터) 지속 홍보 전략 — memdex

> 2026-11-04. 목표: 별이 아니라 "쓰는 사람"을 늘리는 것. 별은 후행 지표.

## 1. 오늘의 트윗 (로그인 후 바로 게시)

```
memdex, MCP 보안 스캔 Threat 100/100 (공개 규칙 86개).
감점은 단 하나 — '파일을 읽을 수 있다는 사실'.
라이브 스캔은 100/100.
github.com/ChoYugyeong/memdex
```

## 2. 팔로우 목록 (AI 코딩·MCP 니치, 10명)

| 핸들 | 누구 | 왜 |
|---|---|---|
| @simonw | Simon Willison | AI 개발 최고 인플루언서, 도구 리뷰 자주 |
| @swyx | Shawn Wang | Latent Space 팟캐스트, AI 엔지니어링 |
| @Theo | Theo (t3.gg) | T3 Code 제작자 — 우리와 보완 관계, 상호작용 가치 큼 |
| @alexalbert__ | Alex Albert | Claude Code 리드 — 정확한 타깃 |
| @karpathy | Andrej Karpathy | AI 빌더 최대 계정 |
| @amasad | Amjad Masad | Replit CEO, 에이전트 빌더 |
| @gdb | Greg Brockman | OpenAI |
| @teddynote | 테디노트 | 한국 AI 강의·개발 유명 |
| @zzsza | 변성윤 | 한국 데이터/AI 커뮤니티 중심 |
| @modelcontextprotocol | MCP 공식 (존재 시) | 프로토콜 공식 계정 |

**팔로우 규칙**: 하루 5명 이하로 나눠서 (한 번에 10명 = 봇 패턴). 팔로우 후 며칠 내 그들의 글에
**진짜 내용의 댓글** 1~2개 — 팔로우만 하면 봇으로 보인다.

## 3. 주간 트윗 캘린더 (1일 1트윗)

| 요일 | 주제 | 재료 |
|---|---|---|
| 월 | 기능 시연 | demo.gif + "두 에이전트가 한 기억" |
| 화 | 보안 | Threat 100/100, 스킬 주입 방어, fail-closed 실전 |
| 수 | 비용 | AA 가격 × bench 절약 (~$2/회) |
| 목 | 실사용 사례 | 4개 에이전트 태스크 릴레이 (오늘의 verify 완주) |
| 금 | 빌드 로그 | 오늘 고친 버그·추가한 기능 (진행형 매력) |
| 주말 | 리트윗/댓글 | 팔로우한 사람들의 글에 상호작용만 |

**문체 규칙**: 겸손한 빌더 톤. "써보세요"보다 "저는 이렇게 쓰는데, 다들 어떻게 하세요?" —
질문으로 끝내면 답글이 달린다 (알고리즘 노출 ↑).

## 4. 지표 (매주 금요일 확인)

- 팔로워 수, 노출 수 (X 분석)
- GitHub 유입: t.co 레퍼러 수 (gh api traffic/popular/referrers)
- PyPI 일간 다운로드 (pypistats)
- 목표: 4주 안에 t.co 유입 100명, 팔로워 +50 (현실적 목표)

## 5. 금지

- 팔로우-for-팔로우, 구매, 해시태그 스팸
- "최고의 도구"류 자화자찬
- 하루 3개 이상 자기홍보 트윗 (X가 리치를 깎음)
