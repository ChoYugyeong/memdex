# 재빌드 후 설치본·바로가기 업데이트 QA · 2026-11-24

## 결과

`rebuild-studio.bat` 기본 동작을 **재빌드 → 설치본 업데이트 → 바탕화면·시작 메뉴 바로가기 갱신 → 최신 앱 실행**으로 변경했다. `-BuildOnly`는 설치 없이 빌드만 수행한다. `-NoOpen`은 설치까지 수행하고 실행을 생략한다. 기존 설치 스크립트의 강제 종료·재귀 삭제를 제거했다.

실제 설치 경로는 `C:/Users/cho46/AppData/Local/Memdex-Studio/app`이다. 현재 설치본의 `organize.js`, `memory.js`, `main.cjs`, `organizer.py`, `collector.py` 해시가 작업 중인 소스와 일치한다. 앱 버전은 기존과 동일한 `0.1.0-preview.24`이며 이번 로컬 변경을 포함한다.

## 수행한 검증

- `python -m unittest discover -s tests -p test_studio_install.py -v`: **9 tests, OK**. 격리된 임시 LOCALAPPDATA와 가짜 앱/바로가기로 실제 파일 교체 로직을 실행했다. 호스트 잠금·실제 앱 실행·COM 바로가기 조작은 이 단위 테스트에서 대체했고 아래 실제 설치에서 확인했다.
- 성공 교체와 기존 앱 해시 백업, SHA-256 불일치 거절, ZIP 경로 탈출/여러 앱 루트 거절, 관리 경로 밖 설치 거절, 동시 업데이트 잠금, 정상 종료 실패 시 교체 중단, 종료 중 프로세스가 사라지는 상황, 교체 후 검증 실패 복구, 바로가기 저장 실패 시 앱·링크 복구를 검증했다.
- Windows PowerShell 구문 분석 및 수정 문서/재빌드 스크립트 `git diff --check` 통과.
- 실제 PC의 Node 실행 경로가 둘 이상일 때 첫 경로만 선택하도록 수정했다. 첫 실제 설치 시도는 이 문제로 설치 전 중단됐으며 기존 앱은 유지됐다.
- 기존 Electron 앱 정상 종료 중 자식 프로세스가 먼저 종료되는 경합을 보완했다. 종료 요청 예외를 허용하되, 20초 내 설치 경로 아래 프로세스가 모두 종료됐는지 재확인한다. 강제 종료는 하지 않는다.
- 수정 후 실제 설치 성공, 이어서 저장소 밖 `C:/Dev`에서 **`rebuild-studio.bat -NoPause -NoOpen` 전체 흐름 exit 0** 확인.
- 설치 시 safe-ops host-lock 획득/해제와 앱별 파일 잠금 확인. 마지막 host-lock 파일이 남지 않았음을 확인했다.
- 바탕화면·시작 메뉴 `.lnk`의 대상, 작업 폴더, 아이콘, 빈 실행 인자를 실제 COM으로 읽어 확인했다.
- **바탕화면 바로가기를 실제 실행**해 설치 경로의 `Memdex-Studio.exe` 프로세스와 `Dev — Memdex Studio` 창을 확인했다(PID 8988). 새 앱은 사용자에게 열린 상태로 남겼다. 시작 메뉴 링크는 동일한 대상으로 연결됨을 읽어 확인했으며 별도로 중복 실행하지 않았다.

## 결과물과 복구 자료

- 최종 빌드/설치 로그: `dist/local/20261124-152158-b951c6/build.log`
- 최종 ZIP: 같은 폴더의 `Memdex-Studio-0.1.0-preview.24-Windows-x64.zip`
- 최종 업데이트 기록: `C:/Users/cho46/AppData/Local/Memdex-Studio/updates/20261124-152227-3c5c1f/`
- 최초 성공 교체에서 보존한 원래 설치본: `C:/Users/cho46/AppData/Local/Memdex-Studio/updates/20261124-152100-fd39de/previous-app/`
- 각 업데이트 폴더에 `update.json`, `previous-files.json`, 이전 바로가기 사본, `previous-app`과 성공 상태를 남긴다. 기존 파일은 이동 전후 SHA-256을 비교했다. 실패 스테이징도 자동 삭제하지 않는다.

실제 변경한 바로가기:

- `C:/Users/cho46/OneDrive/Desktop/Memdex Studio.lnk`
- `C:/Users/cho46/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Memdex Studio.lnk`

Memdex DB·프로필·전역 설정은 설치 스크립트의 변경 대상이 아니다. 실제 설치 실패 복구는 격리 테스트로 검증했으며 사용자 설치를 고의로 손상시키는 실험은 하지 않았다. 이번 변경은 Windows 패키징 스크립트에 한정해 관련 테스트와 실제 빌드·설치·실행을 수행했고, 전체 애플리케이션 862개 테스트는 다시 실행하지 않았다.

다음 세션 첫 프롬프트: **`docs/studio-release.ko.md`의 재빌드 절차와 이 QA 기록을 읽고 이어서 진행해. 레포 전체 재탐색과 기존 더티 변경 초기화는 하지 마.**
