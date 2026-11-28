# DB 동시성·백업 검증 — 2026-11-25

범위: 원본 SQLite의 읽기 스냅샷, 작업 원자성, 연결 소유권, 임베딩 대기, 백업, 엔진 버전. UI 변경·DB 서버 이관·전역 Python 수정은 하지 않는다. 기존 다른 작업의 미커밋 변경을 유지한다.

## 확인한 문제와 변경

1. 작업 생성·상태 전이에서 `with connection`의 SELECT는 write transaction을 시작하지 않았다. 경쟁하는 두 연결이 같은 이전 상태를 읽어 둘 다 성공할 수 있었다. 조건을 읽기 전에 `BEGIN IMMEDIATE`, 중첩 시 savepoint를 사용한다.
2. SQLite 연결의 `check_same_thread=False`를 제거했다. worker마다 자기 연결을 열고 닫는다. 기존 테스트 세 곳도 별도 연결을 worker 안에서 생성하도록 바로잡았다.
3. 메모리/요약 임베딩을 호출하며 쓰기 잠금을 유지하던 경로에서 모델 계산을 쓰기 전으로 옮겼다. 외부 트랜잭션 중의 선택적 임베딩은 생략한다.
4. `synchronous=FULL`, 초기화 실패 시 연결 해제, 미래 스키마를 변경 전 거부, 시작 잠금 재시도의 시간 한도를 적용했다.
5. 공통 읽기 연결은 기존 `mode=ro`·`BEGIN`에 `query_only=ON`을 더했다. 실시간 읽기를 오래된 복제본으로 전환하지 않았다.
6. 백업은 읽기 전용 원본 + Online Backup API + 무결성 검사 + SHA-256 메타데이터로 바꿨다. 이전 `--db` 읽기 전용 안내를 실제 `board --db` 조회 안내로 고쳤다.
7. 시스템/이전 Studio의 SQLite 3.49.1이 WAL-reset 수정 전 버전임을 확인했다. doctor가 실제 엔진과 백업 상태를 표시하며 Windows 빌드에는 공식 SHA3-256으로 검증한 3.54.1을 고정한다.

## 재현과 회귀 검사

- `work/db-safety-20261125/reproduce-legacy-race.py`: 이전의 deferred 연결 컨텍스트를 격리 테스트에 주입했을 때 중복 작업 시작, 작업 개수 제한 초과, 중첩 작업의 조기 커밋 **세 문제가 모두 재현**됐다. `legacy-race.json`에 예상 실패 결과를 보존했다.
- 새 테스트는 실제 별도 SQLite 연결로 상태 충돌·제한·중첩 롤백·이벤트 실패·busy timeout·읽기 snapshot·읽기 전용 거부·스레드 소유권·백업 일관성·미래 스키마 보존·초기화 실패 해제를 검증한다.
- 임베딩 모의 함수 안에서 다른 연결의 쓰기가 성공하는지 확인했다. 실제 모델은 호출하지 않았다.
- 별도 프로세스를 미커밋 쓰기 중 종료한 뒤 상태/이벤트의 롤백과 quick_check를 확인했다. 전원 차단을 직접 실험한 것은 아니다.
- Windows DLL 다운로드 변조·캐시 변조 거부, 지정한 DLL만 추출, 재배치 runtime의 버전/FTS5/JSON 확인을 검사한다.
- 첫 전체 실행은 905개 중 기존 테스트의 스레드 간 연결 공유 한 건이 실패했다. 그 fixture를 worker별 연결로 바꿨다. 최종 전체 실행은 **909 tests, 102.460s, OK**. `work/db-safety-20261125/unittest.log`에 기록했다. 로그의 `the database is angry` traceback은 기존 오류 응답 검증 fixture가 의도적으로 발생시킨 것으로 테스트 실패가 아니다.
- `git diff --check`, 변경 Python 컴파일 검사를 통과했다. UI는 변경하지 않아 브라우저 화면 QA를 다시 수행하지 않았다.

## 실제 데이터 확인

원본은 `C:\Users\cho46\.memdex\memdex.db`, 220,868,608 bytes, schema 17, WAL. 읽기 전용 quick_check 결과 `ok`.

2026-11-25 08:02 KST에 복구 스냅샷을 생성했다(파일명은 UTC):

`C:\Users\cho46\.memdex\backups\memdex-20261124-230211-0b8ad5456fb9.db`

- 220,868,608 bytes, 3.266초.
- SHA-256: `e1effad3446d185fe638606a9b430031e526e0c7b453b59b6afea632e5581f63`.
- 완성본 integrity_check=`ok`; 다시 읽기 전용으로 열어 quick_check=`ok`, journal=`delete`, schema=17 확인.
- 증거: `work/db-safety-20261125/live-db-backup.json`. 대화 본문이나 API 키는 결과 파일에 담지 않았다.

## 설치 및 한계

`rebuild-studio.bat -NoPause`가 정상 완료됐다. 이번 빌드는 `dist/local/20261125-081030-333bca`, Studio 버전 표시는 기존 `0.1.0-preview.24`다. ZIP SHA-256은 `8c062bd6f0ddd63886f590e49dd1976da10df20b7fc2af7ce57d189b829315cf`.

- 설치된 내장 Python에서 **SQLite 3.54.1** 확인. 핵심 변경 5개 Python 파일이 소스와 SHA-256 일치.
- 설치된 DLL이 검증한 공식 ZIP의 DLL과 일치. DLL SHA-256: `4b59d3cded9dc1608544160f3b4b10ac974c6ac0d6ffc23064e5f4c8dbd05aea`.
- 새 엔진으로 격리 DB 대상 **59 tests, 11.756s, OK**. 동시성·작업 전이·재전송·협업 상태를 다시 검사했다.
- 새 엔진에서 실제 백업을 읽기 전용으로 열어 integrity_check=`ok`. 읽은 뒤에도 백업의 SHA-256이 동일했다.
- 바탕화면·시작 메뉴 바로가기 두 개가 갱신된 안정 설치 경로를 가리키며 그 경로의 앱 창 실행을 확인했다.
- 이전 설치본 보관: `C:\Users\cho46\AppData\Local\Memdex-Studio\updates\20261125-081101-685740\previous-app`.

증거: `work/db-safety-20261125/installed-verification.json`, `installed-tests.log`, `install-paths.json`.

전역 Python/기존 MCP 프로세스의 SQLite 3.49.1은 그대로다. 모든 writer가 패치됐다는 주장을 하지 않는다. 기본 백업은 같은 컴퓨터에 있으므로 장치 장애 대응용 별도 저장장치 복제나 자동 백업 스케줄은 추가 운영 결정이 필요하다. 라이브 데이터에 자동 restore·삭제·마이그레이션 실험을 하지 않았다.

다음 세션 첫 프롬프트: 이 QA와 `docs/database-safety.ko.md`를 먼저 읽고, 새 증상이 있는 경로만 확인한다. 저장소 전체 재탐색·기존 Qwen 수집 재실행·검증된 백업 덮어쓰기는 하지 않는다.
