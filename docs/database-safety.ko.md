# Memdex DB 구조와 동시성 — 2026-11-25

Memdex는 같은 컴퓨터의 에이전트와 프로젝트가 하나의 SQLite 원본을 공유한다. **로컬 규모에서는 WAL + 별도 연결 + 짧은 트랜잭션으로 충분히 동작할 수 있다.** DB 하나라는 사실만으로 동시성이 안전하거나 위험하다고 판단할 수는 없다. 잠금 대기, 상태 변경의 원자성, 엔진 버전, 복구 가능한 백업을 함께 관리해야 한다.

## 읽기와 쓰기

```mermaid
flowchart LR
    A[IDE·MCP·AI 작업자] -->|작업자마다 별도 연결| W[짧은 쓰기 트랜잭션]
    W -->|SQLite가 한 번에 한 writer 허용| P[(원본 SQLite + WAL)]
    R[Studio·board 조회] -->|mode=ro · query_only · BEGIN| P
    P -->|Online Backup API| V[무결성 검사 · fsync]
    V --> B[(시간이 표시된 복구 스냅샷)]
```

- **실시간 조회:** `board.read_db`는 공통 `database.read_connection`을 사용한다. 읽기 전용 연결에서 짧은 읽기 트랜잭션을 열어 관련 테이블을 일관된 시점으로 읽는다. 다른 writer의 미커밋 변경은 보이지 않고, 열린 읽기 트랜잭션의 시점도 도중에 바뀌지 않는다. 다음 요청에서 새 커밋을 볼 수 있다.
- **쓰기:** SQLite는 여러 프로세스의 요청을 받아도 실제 writer는 한 번에 하나다. `busy_timeout=10000ms`로 대기하고, 시간이 지나면 오류를 돌려준다. 무조건 성공하거나 잠금 오류가 없어지는 설정이 아니다.
- **상태 확인 후 변경:** 작업 생성·상태 전이는 `BEGIN IMMEDIATE`로 writer 자리를 얻은 뒤 조건을 확인한다. 상태 변경과 이벤트 기록은 함께 커밋하거나 롤백한다. 중첩 호출은 savepoint로 묶어 바깥 작업을 먼저 커밋하지 않는다.
- **연결 소유권:** `Store`는 만든 스레드에서만 쓴다. 다른 스레드에서 재사용하면 SQLite가 거부한다. 새 worker는 그 안에서 Store를 열고 닫는다. 현재 MCP stdio 요청은 순차 처리되고 Studio/모델 worker는 별도 연결을 연다.
- **긴 처리:** 모델 추론·네트워크 대기를 쓰기 트랜잭션 안에 넣지 않는다. 메모리·요약 임베딩은 쓰기 전에 계산한다. 이미 외부 트랜잭션이 열려 있다면 선택적인 임베딩을 건너뛰고 본문/키워드 인덱스를 저장한다. 파일 인덱싱은 기존처럼 묶음 단위로 커밋한다.
- **내구성:** 새 Store 연결은 `synchronous=FULL`을 사용한다. NORMAL보다 커밋 시 동기화 비용이 늘지만, 전원 손실에 대한 내구성을 강화한다. 디스크·파일시스템 자체의 보장까지 대체하지는 않는다. 이미 열린 예전 연결의 설정은 재연결 전까지 바뀌지 않는다.
- **시작 실패:** 지원하지 않는 미래 스키마는 DDL·저널 설정 전에 거부한다. 초기화 실패 시 연결을 닫고, 시작 시 잠금 재시도가 10초짜리 busy 대기를 50번 반복하지 않도록 시간 한도를 뒀다. 한 번의 SQLite 호출은 그 연결의 timeout까지 걸릴 수 있다.

`BEGIN IMMEDIATE`는 변경하려는 현재 상태를 읽기 전에 사용해야 한다. 이미 열린 읽기 트랜잭션을 쓰기로 바꿀 때 생기는 snapshot 충돌은 호출자가 전체 작업을 다시 판단해야 하며, 임의의 SQL 한 문장만 자동 재실행하지 않는다. 기존 모든 쓰기 메서드를 새 helper로 전환한 것은 아니다. 이번에는 재현된 작업 전이·작업 생성과 메모리/요약 저장 경로를 보완했다.

## 읽기 복사본을 기본으로 쓰지 않는 이유

WAL에서는 일반적으로 reader와 writer가 서로 진행할 수 있다. 단순 복사본을 기본 조회 대상으로 두면, 방금 보낸 메시지·작업 상태·파일 claim이 아직 반영되지 않는 문제가 생긴다. 어떤 AI가 맡았는지 판단하는 정보는 특히 최신 원본을 기준으로 확인해야 한다.

읽기 복사본은 긴 통계 분석·복구 확인에는 유용하다. 이때는 복사 시각과 오래된 자료라는 사실을 표시하고, 그 복사본에서 읽은 상태로 현재 작업의 소유권을 결정하지 않는다. 이번 변경은 실시간 읽기를 복사본으로 전환하거나, 원본 오류 때 조용히 오래된 DB로 넘어가게 하지 않는다.

여러 컴퓨터가 같은 파일을 네트워크 드라이브로 열거나, writer 대기 시간·처리량이 지속적으로 요구를 넘는다면 단일 writer 서비스 또는 서버형 DB로 바꿀 근거가 된다. 먼저 지연·잠금 오류·WAL 크기를 측정해야 한다. 긴 읽기 트랜잭션은 checkpoint 진행을 늦춰 WAL을 키울 수 있어 UI 조회도 요청이 끝나면 닫는다.

## 백업과 실제 복구 확인

```powershell
memdex backup
memdex backup --to "D:\Memdex-Backups"
memdex board --db "C:\Users\사용자\.memdex\backups\memdex-날짜-ID.db" --path "G:\Dev\프로젝트"
```

`backup`은 원본을 **읽기 전용으로** 열고 SQLite Online Backup API로 일관된 복사본을 만든다. 원본의 Store 생성·마이그레이션·백필을 수행하지 않는다. 복사 중에도 원본에 대한 다른 연결의 쓰기는 가능하다. 원본에 남은 WAL의 커밋도 포함하고 미커밋 변경은 제외한다.

완성 전에는 `.partial`, 완성 후에는 `integrity_check`, 파일 동기화와 SHA-256을 확인한 `.db`와 `.json` 메타데이터가 남는다. 같은 초의 호출도 다른 이름을 사용한다. 실패한 복사본은 정상 `.db`로 공개하지 않는다. 파일명 시각과 메타데이터는 UTC다. 백업의 journal은 DELETE로 저장해 WAL 없이 단독으로 읽을 수 있다.

기존 안내와 달리 **`--db` 자체는 읽기 전용 옵션이 아니다.** 위의 CLI `board` 조회는 읽기 전용이고, `remember`, `serve`, Studio의 변경 기능 등은 지정된 DB를 쓸 수 있다. 실시간 `.db` 파일만 탐색기에서 복사하면 WAL에 남아 있는 커밋을 놓칠 수 있으므로 백업 API를 사용한다. 오래된 복사본을 쓰기용으로 여는 일을 자동 복구로 취급하지 않는다.

기본 백업은 원본과 같은 컴퓨터에 있다. 논리 오류·이전 시점 확인에는 도움이 되지만 디스크·컴퓨터 장애에 대한 별도 복제는 아니다. `--to`로 다른 저장장치에 스냅샷을 둘 수 있다. 자동 복원·정기 실행·보존본 삭제는 이번에 설정하지 않았다.

## SQLite 엔진 버전

점검 시 시스템 CPython과 기존 Studio는 SQLite **3.49.1**을 사용했다. SQLite 공식 문서상 다중 연결 WAL 환경에서 드물게 발생할 수 있는 WAL-reset 결함의 수정 전 버전이다. 수정은 3.51.3 이상 및 3.50.7/3.44.6 백포트에 포함된다.

Windows Studio 빌드는 이제 `packaging/windows/sqlite-runtime.json`에 고정한 **3.54.1 x64 DLL**을 공식 배포처에서 받아 공개 SHA3-256과 대조한다. 매 빌드에서 캐시도 재검증하며, 새 번들의 Python으로 정확한 버전·FTS5 trigram·JSON 동작을 실행 확인한다. 시스템 Python의 DLL을 복사해 그대로 배포하지 않는다.

**전역 Python과 이미 실행 중인 IDE/MCP 프로세스는 이 교체에 포함되지 않는다.** `memdex doctor`가 그 프로세스의 실제 SQLite 버전과 수정 여부를 표시한다. 구버전 writer가 남은 동안 머신 전체가 패치되었다고 볼 수 없다. 전역 Python 설치는 변경하지 않았으며, 모든 writer가 수정 엔진을 사용하는지 별도로 맞춰야 한다. `doctor`를 Studio 내장 Python으로 실행하면 그 번들의 엔진을 검사할 수 있다.

## 근거

- [SQLite WAL](https://sqlite.org/wal.html): 다중 reader/단일 writer, checkpoint, 네트워크 파일시스템 제한, WAL-reset 결함.
- [SQLite isolation](https://sqlite.org/isolation.html): 읽기 snapshot과 `BEGIN IMMEDIATE`.
- [SQLite Online Backup API](https://sqlite.org/backup.html): 실행 중인 DB의 일관된 복사본.
- [SQLite synchronous](https://sqlite.org/pragma.html#pragma_synchronous): FULL/NORMAL 내구성 차이.
- [공식 Windows 배포 및 체크섬](https://sqlite.org/download.html): 고정한 SQLite DLL 검증.

검증 범위와 실제 결과는 [QA 기록](qa/database-safety-2026-11-25.md)에 남긴다.
