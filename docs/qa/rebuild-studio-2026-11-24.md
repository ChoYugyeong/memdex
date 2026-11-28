# Studio 재빌드 BAT 검증 · 2026-11-24

루트 `rebuild-studio.bat`가 Windows PowerShell 5.1의 `packaging/windows/rebuild-studio.ps1`을 호출한다. 기존 `build.py --studio-dist`를 재사용하며 새 `dist/local/날짜-시간-고유값/`에 앱·ZIP·SHA-256·빌드 로그를 남긴다. 완료 시 새 앱 폴더를 열고 Enter를 기다린다. 설치·기존 빌드 삭제·실행 중인 앱 종료는 수행하지 않는다.

## 실행한 검증

- 저장소 밖 `C:/Dev`에서 `rebuild-studio.bat -CheckOnly -NoPause -NoOpen`: 성공, exit 0.
- 동일 위치에서 `rebuild-studio.bat -NoPause -NoOpen`: **실제 Windows Electron 패키지 빌드 성공**, exit 0.
- 한글·공백 경로 `work/rebuild QA 한글/`에 BAT와 helper만 복사해 사전 점검: 경로 처리 성공, 누락된 Electron 의존성 안내, exit 1, `dist` 미생성 확인. 실제 node_modules나 설치 상태는 변경하지 않았다.
- 첫 사전 점검에서 PowerShell 5.1의 네이티브 인자 전달이 Python probe의 큰따옴표를 제거하는 문제를 발견했다. probe를 작은따옴표 리터럴로 바꾸고 성공·실패 경로를 다시 검증했다.
- 생성 ZIP의 SHA-256을 실제 해시와 비교해 일치 확인.
- 번들 Python의 격리 모드에서 `organizer`, `collector`, `studio_rpc` import 성공.
- 번들 `organize.js`, `memory.js`, `studio.js`, `chats.js`의 해시가 현재 소스와 일치.
- 수정 문서 `git diff --check` 통과.

## 생성 결과

- 폴더: `dist/local/20261124-150459-d4c4b1/`
- 앱: `Memdex-Studio-0.1.0-preview.24-Windows-x64/Memdex-Studio.exe`
- ZIP: `Memdex-Studio-0.1.0-preview.24-Windows-x64.zip` (175,712,251 bytes)
- SHA-256: `cdb853fae04672693b9de387d07fd71108feb7b3f93447b7cf9bda27060a3620`
- 로그: 같은 폴더의 `build.log`

실제 설치본이나 바로가기를 교체하지 않았다. 검증은 `-NoOpen -NoPause`로 실행했으므로 Explorer 자동 열기·Enter 대기·새 Electron 앱의 GUI 실행은 이번 검증에 포함하지 않는다. UI 자체의 이전 검증은 `project-organize-2026-11-24.md`와 `local-memory-2026-11-24.md`에 있다.

다음 세션 첫 프롬프트: **`docs/studio-release.ko.md`의 더블클릭 재빌드 절차와 이 QA 기록을 읽고 이어서 진행해. 레포 전체를 다시 탐색하지 말고 기존 더티 변경을 보존해.**
