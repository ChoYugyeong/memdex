# Studio 사용성·로컬 기억 수집 QA — 2026-11-24

## 불편함의 원인과 변경

| 관찰한 코드/흐름 | 사용자가 겪는 비용 | 이번 변경 |
|---|---|---|
| `studio/chats.js`에서 Codex·Claude 기록 탭과 AI 모델 탭을 같은 이름으로 나열 | 읽을 대화와 질문할 모델 구분이 어렵고 IDE를 바꿔 가며 검색 | **AI 대화 / IDE 기록**으로 이름을 구분하고 기록을 통합 목록·IDE 필터로 제공 |
| 프로젝트의 notes를 탐색하는 Studio 화면이 없음 | 무엇을 기억하고 있는지 알기 어렵고 다른 도구로 확인해야 함 | **프로젝트 기억**: 제목·본문 검색, 원본 열기, 입력창에 넣기, 복사 |
| LocalChats는 원문 판독만 하고 importer는 Markdown만 처리 | 다른 AI 대화를 열 수 있어도 다음 IDE에 재사용할 지식이 남지 않음 | Ollama 증분 요약·일반 note 저장·기존 MCP 검색 연결 |
| 일반 brief는 handoff·decision·todo 중심 | 수집한 note가 생겨도 발견하기 어려움 | 미검증 표시와 함께 최근 두 개 수집 기억의 제목·ID 표시 |

이는 현재 저장소 코드와 동작을 보고 내린 진단이다. 타 IDE의 정량적 사용성 우위를 측정한 연구는 아니다.
기존 미커밋 작업은 보존했다. 새 모델 설치, 유료 API 호출, 푸시, 릴리스, 설치본 교체는 하지 않았다.

## 실제 실행한 검증

- 최종 `python -m unittest discover -s tests`: **846 tests, OK**, 68.513초.
- 신규 수집기 테스트 **15개**: 프로젝트 격리, 중복 방지, append/원본 교체, 긴 한글 발화 분할,
  실패·잘못된 JSON·잘린 응답, partial JSONL, 비밀값 대표 패턴 가림, analysis 제외,
  실제 동시 예약, 기본 DB 경로, CLI 오류, 모델 호출 예산, note 저장 직후 중단 복구,
  Claude·Gemini 입력, RPC 토큰·기록 전용 쓰기 거부, 기존 검색·brief 노출.
- Node 문법 검사: `studio/main.cjs`, `studio/studio.js`, `studio/chats.js`, `studio/memory.js`.
- 변경 Python 모듈 `compileall`, `git diff --check` 성공. 기존 CRLF 변환 안내만 출력됨.
- 설치된 **qwen2.5:latest**를 실제로 호출: 별도 QA DB의 합성 Codex 대화를 약 9초 만에 요약,
  출처가 있는 note 한 개 저장. 두 번째 수집은 **모델 호출 0회, 추가 note 0개**.
- Ego TaskSpace 56에서 실제 Studio 자바스크립트·CSS와 Python Studio RPC를 연결한 로컬 프리뷰 사용.
  모델 선택·설정 저장·자동 수집 체크박스 저장, 진행/완료 표시, 기억 내용 검색·빈 결과,
  원본 대화 열기, 전체 IDE·Claude 필터, 모바일 목록/본문 이동, 입력창에 기억 삽입 확인.
- Escape로 기억 창 닫기와 트리거로 포커스 복귀 확인.
- 375/768/1280 CSS px: 최종 기억 창과 페이지의 가로 넘침 없음.
  200% 상당의 640×450 CSS px / DPR 2에서도 기억 창 내용이 내부 스크롤로 접근 가능.
  실제 브라우저 확대 메뉴를 조작한 검증은 아님.
- 라이트·다크 각각 메모 본문/도움말/제목의 실제 계산 색상 대비 측정:
  라이트 최저 **5.22:1**, 다크 최저 **5.82:1**.
- QA 탭은 `finish({keep:[]})`로 정리했고 임시 서버 PID를 확인해 종료했다. 사용자 Ego 창은 유지.

## 결과 파일

- `work/memory-20261124/final-memory-1280.png`
- `work/memory-20261124/final-memory-768.png`
- `work/memory-20261124/final-memory-375.png`
- `work/memory-20261124/memory-dark-375.png`
- `work/memory-20261124/memory-200-equivalent.png`
- `work/memory-20261124/history-375.png`
- 같은 폴더의 `preview.py`, `round-*.mjs`, `qa.db`는 합성 대화 기반 검증 자료다. 운영 DB와 분리했다.

## 남은 범위

- Electron 설치본 재빌드·실행 및 네이티브 파일 대화상자·터미널은 이번 검증 범위가 아니다.
- 자동 수집은 현재 프로젝트가 Studio에서 열려 있을 때만 실행한다. OS 상주 수집은 설치하지 않았다.
- 유료/원격 요약 모델, Cursor·Windsurf·DeepSeek Harness 기록 어댑터, 모든 원문 본문 통합 검색은 포함하지 않는다.
- 입력과 요약에 대표 비밀값 패턴을 가리지만, 모든 개인정보/비밀정보를 완전 탐지한다는 보장은 없다.
- Gemini 프로젝트 발견의 기존 512 KiB 제한과 4 MiB 이상 JSONL 레코드 건너뛰기 제한은 유지한다.

## 다음 세션 첫 프롬프트

`docs/qa/local-memory-2026-11-24.md`와 `docs/local-memory.ko.md`부터 읽고 요청된 후속 범위만 진행.
레포 전체 재탐색 금지. 핵심 구현은 `memdex/collector.py`, `studio/memory.js`,
`tests/test_collector.py`; 연결부는 CLI·Studio RPC·brief·패키징 목록이다.
