# 공통 GUI와 Windows 설치 키트

## 공통 GUI

소스의 기본 화면은 **HWP Studio**입니다. Python이 이 PC의 `127.0.0.1`에서만 UI를 제공하고 기본 브라우저에서 엽니다. 미리보기와 직접 편집은 문서를 업로드하지 않습니다. 로컬 WASM 뷰어와 문서·대화 제어 화면은 서로 다른 출처를 사용합니다. Windows 설치 키트의 WPF·한글 COM 도구는 별도입니다.

**Linux·macOS:** Python 3.11 이상이 필요합니다. 새 복제본에서 다음을 한 번 실행한 뒤에는 마지막 명령만 사용하세요.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
./start-desktop.command
```

**Windows:** 저장소의 `start-desktop.cmd`를 실행하세요. 이 명령은 `setup-source.cmd`로 기존 Python 환경을 확인하거나 준비한 뒤 공통 GUI를 엽니다. 배포 ZIP을 설치한 경우 시작 메뉴의 앱은 이전 Windows 버전입니다.

처음에 폴더를 지정하려면 `--workspace "폴더 경로"`를 붙이세요. 브라우저가 없는 터미널에서는 `--no-browser`로 같은 PC에서 열 일회용 링크를 표시합니다. 링크를 공유하지 마세요. 작업이 끝나면 대화 연결을 해제하고 실행 터미널에서 `Ctrl+C`로 서버를 종료하세요.

HWPX를 선택하고 **본문 바꾸기**에서 찾을 문구와 바꿀 문구를 입력하세요. 먼저 변경 전후를 확인하고, 저장을 선택해야 작업 파일이 바뀝니다. 이때 [hwpx-edit 스킬](../.agents/skills/hwpx-edit/SKILL.md)의 보조 스크립트와 같은 Python 함수가 원본·결과 해시를 검사합니다. 다른 앱에서 먼저 저장했으면 미리보기를 다시 확인하세요. 과거 저장본을 보는 것과 복원하는 것은 별도 동작입니다. 무서명·비보호 HWP5는 읽기 전용이며, 설치 글꼴에 따라 쪽 모양이 다를 수 있습니다.

Linux·macOS에서 편집을 마친 뒤 `.hwpreview`에 빈 잠금 파일이 남는 것은 정상입니다. 파일의 존재 여부가 아니라 운영체제가 잠금을 관리하므로 파일을 지울 필요가 없습니다. 네트워크 공유 폴더의 잠금 동작은 서버와 마운트 설정에 따라 달라집니다. 중요한 문서는 로컬 사본에서 편집하세요.

대화에만 Node.js, [Paseo CLI 0.18.2](https://www.npmjs.com/package/@getpaseo/cli/v/0.18.2), [OMP 19.2.1](https://www.npmjs.com/package/@oh-my-pi/pi-coding-agent/v/19.2.1)이 필요합니다. 문서 폴더에서 **연결 → 모델 선택 → 보내기** 순서로 시작하세요. Paseo는 실제 OMP 응답·도구 상태·권한 요청을 전달합니다. 쓰기·실행 권한은 자동 승인하지 않습니다. OMP는 OS 계정 권한으로 동작하며 셸은 작업 폴더에 격리되지 않습니다. 모델 요금은 선택한 계정과 모델에 따릅니다.

문단을 두 번 클릭하면 쪽·문단 번호와 인용문이 현재 폴더의 초안에 들어갑니다. 전송 후에는 질문·인용문과 OMP가 읽은 내용이 선택한 모델 제공자에게 전달될 수 있습니다. `hwpx_edit`에서는 **편집 내용 확인** 뒤 원본·새 사본 경로와 변경 전후 문구를 확인하세요. **이 변경 한 번 적용**을 선택해야 새 `.hwpx`를 만듭니다. 이름을 따로 주지 않으면 같은 폴더의 `원래이름-수정.hwpx`를 제안하며 기존 파일은 덮어쓰지 않습니다. 수동 **본문 바꾸기**와 달리 에이전트는 선택한 원본에 저장하지 않습니다.

초안은 작업 폴더별로 현재 탭의 메모리에만 남으므로 탭을 닫으면 사라집니다. 연결을 끊으면 화면의 대화도 비워집니다. 다만 OMP·Paseo가 만든 실행 기록은 시스템 임시 폴더의 해당 `hwp-gui-*` 디렉터리에 남을 수 있습니다.

개인 Paseo 데몬에 연결하거나 기존 대화·인증 파일을 복사하지 않습니다. 처음 **연결**하면 앱 전용 OMP 홈 `.hwpreview-gui-omp`를 사용자 홈 아래 준비합니다. Paseo가 없다면 Node 환경에서 `npm install -g @getpaseo/cli@0.18.2`로 설치하세요. 터미널에서 `paseo --version`과 `omp --version`을 확인할 수 있어야 합니다. Finder에서 실행할 때 도구를 찾지 못하면 두 명령이 작동하는 터미널에서 `./start-desktop.command`를 실행하세요.

모델 로그인이 필요하면 앱 연결을 해제하고 다음 명령으로 **앱 전용 프로필**을 연 뒤 OMP에서 `/login`을 실행하세요. 인증은 OMP에서 직접 처리합니다. OMP를 종료하고 화면에서 다시 연결하세요.

```sh
# Linux · macOS
omp_home="$HOME/.hwpreview-gui-omp"
(cd "$omp_home" && HOME="$omp_home" omp --profile hwp-report --allow-home --no-skills --no-prewalk --no-title --no-extensions)
```

```bat
:: Windows: 새 명령 프롬프트(cmd.exe)에서 실행하고 로그인 후 이 창을 닫으세요.
set "USERPROFILE=%USERPROFILE%\.hwpreview-gui-omp"
set "HOME=%USERPROFILE%"
set "LOCALAPPDATA=%USERPROFILE%\Local"
set "APPDATA=%USERPROFILE%\Roaming"
cd /d "%USERPROFILE%" && omp --profile hwp-report --allow-home --no-skills --no-prewalk --no-title --no-extensions
```

## 이 키트로 설치하기

Windows 10/11 x64에서 [공개 릴리스 목록](https://github.com/mud-the-developer/hwp-editor-public/releases)에서 원하는 빌드 태그의 **Assets**를 여세요. 같은 제품 버전이라도 빌드 태그와 ZIP 해시가 다를 수 있습니다. `HWPReview-win-x64-1.0.0-rc.5.zip`이 설치 키트입니다. 같은 릴리스의 `SHA256SUMS.txt`도 받으세요. GitHub가 자동 생성한 `Source code` 파일은 설치기가 아닙니다.

설치본에는 Python이 들어 있습니다. .NET 10 Desktop Runtime x64, WebView2 Runtime, 앱 전용 Bun 1.4.4 / OMP 19.2.1, PowerShell 7.6.9와 D2KodingLigature Nerd Font Propo는 별도로 준비합니다. 설치만 하려면 개발 SDK나 소스 빌드가 필요하지 않습니다.

WebView2 **SDK 1.0.4314.35**의 고정 Core/Wpf assembly·x64 Loader 3개와 LICENSE/NOTICE는 소스의 개발 입력입니다. SDK 포함은 외부 WebView2 **Runtime** 포함이나 사용권 대체가 아닙니다. 터미널 자산은 xterm 6.0.0, fit 0.11.0, graphemes 0.4.0이며 graphemes는 upstream experimental입니다. HWPX 렌더러는 `@rhwp/core 0.8.7`입니다.

## Windows 설치·제거

먼저 **Microsoft Visual C++ v14 x64 런타임(14.51.36247.0 이상)**을 확인합니다. 없거나 오래되면 [Microsoft 공식 x64 런타임](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)을 직접 설치하세요. 공개 키트에는 이 런타임이 없고 설치 스크립트가 다운로드하거나 설치하지도 않습니다.

압축을 풀기 전에 다운로드 폴더의 PowerShell에서 ZIP의 해시를 계산하세요.

```powershell
Get-FileHash .\HWPReview-win-x64-1.0.0-rc.5.zip -Algorithm SHA256
```

`SHA256SUMS.txt`에서 같은 파일명의 SHA-256과 출력값이 다르면 실행하지 마세요. 일치하면 ZIP 전체를 새 고정 로컬 폴더에 풀고 그 안의 `Install-HWPReview.cmd`를 실행하세요. 이 명령은 동봉된 Windows PowerShell 5.1 설치 스크립트를 사용합니다. 해시 일치는 게시자 서명이 아닙니다.

설치 대상은 현재 사용자의 `%LOCALAPPDATA%\Programs\HWPReview`이며 시작 메뉴와 HKCU 제거 등록을 준비합니다. 기존 다른 버전·파일·등록은 덮어쓰지 않습니다. 동일 영수증·모든 바이트·등록·바로가기가 맞아야 이미 설치됨으로 끝납니다. 고정 로컬 드라이브 하위 경로만 허용하며 재분석 지점·hardlink·대소문자 구분 폴더·모호한 별칭은 거부합니다.

`Install-HWPReview.ps1 -Operation Check`는 파일·경로·충돌을 읽고 JSON을 출력하는 사전검사입니다. EXE·필수 도구 확인기 실행, 로그·레지스트리·바로가기 생성은 하지 않습니다. 실제 설치에서만 검증한 EXE의 확인·준비 경로를 사용합니다. 완료 후 시작 메뉴 **HWP Editor**를 직접 엽니다.

제거는 Windows 설치된 앱 또는 `Uninstall-HWPReview.ps1`을 사용합니다. `hwp-user-install-receipt-v2`의 정확한 소유 파일·바로가기·등록만 제거하고 문서·프로젝트·AppData·인증·공유 도구는 보존합니다. 변경·추가 파일은 남기며 재귀 삭제·강제 종료·자동 업그레이드/복구는 없습니다. 핵심 삭제 사전검사 실패 시 제거 엔진·wrapper·manifest·영수증을 보존합니다. 저장장치/커널 오류 중 삭제는 원자적이지 않으므로 부분 상태가 남을 수 있습니다.

설치/제거 기록은 `%LOCALAPPDATA%\HWPReview\InstallRuns`의 새 폴더에 남깁니다. 실패·취소·재부팅 필요에서는 중단하며 앱·모델·한글을 자동 실행하지 않습니다. AI도 동봉된 `AI-INSTALL.md`와 동일 스크립트만 사용하며 약관·UAC·로그인은 사람이 처리합니다.

## 필수 도구 준비

모두 준비되면 다운로드·준비 창 없이 시작합니다. 기존 호환 설치는 유지하고 **누락분만** 준비하며 적용되는 필수 항목의 선택 해제는 없습니다. 새 .NET/WebView2/Bun/OMP가 필요하면 원문 약관·SmartScreen·업데이트 안내를 확인하는 버튼으로 시작합니다. 한글 보안모듈이 필요하면 파일 접근 확인 생략·사용자 등록에 대한 동의도 직접 확인해야 합니다. PowerShell/글꼴만 누락된 경우는 기존처럼 자동 준비합니다.

- .NET: 기존 호환 10.0.x 유지, 누락 시 고정 10.0.14 설치기. 잘못된 명시적 DOTNET_ROOT 설정은 다른 설치로 숨기지 않고 중단합니다.
- WebView2: 기존 등록 또는 고정 156.0.4314.58 Evergreen 설치기. Microsoft 공유 Updater 때문에 항상 사용자 전용 설치라고 약속하지 않습니다.
- Bun/OMP: 버전별 `%LOCALAPPDATA%\HWPReview\Dependencies` 아래에만 설치하며 실행기·라우팅·네이티브 모듈 등 28개 파일을 검증합니다. 설치 중 패키지 스크립트·OMP·모델을 실행하지 않습니다. 기존 버전, 사용자 `.bun`, 인증과 전역 PATH는 바꾸지 않습니다. 손상된 앱 전용 설치는 보존하고 중단합니다.
- PowerShell 7.6.9: 크기·SHA256·Microsoft 서명 검사 후 대화형 MSI를 사용합니다. UAC는 직접 확인하고 자동 재부팅하지 않습니다. Windows PowerShell 5.1은 유지합니다.
- Propo: 고정 Regular/Bold 두 파일을 사용자 Fonts·현재 사용자 등록에만 설치하며 기존 파일·등록은 보존합니다. 문서 글꼴이나 터미널 기본 글꼴을 바꾸지 않습니다.
- 한글 자동화 보안모듈: 호환되는 32비트 한글이 설치된 경우에만 준비합니다. [한컴 공식 안내](https://developer.hancom.com/hwpautomation)가 연결한 저장소의 고정 커밋 ZIP을 HTTPS로 받고 크기·SHA256·DLL 해시·32비트 형식을 확인한 뒤, 명시적 동의를 받아 사용자 로컬 경로와 현재 사용자 레지스트리(HKEY_CURRENT_USER, HKCU)에 등록합니다. 기존 정상 등록은 다운로드 없이 유지하고 손상·충돌은 보존해 중단합니다. 문서 작업기는 등록 상태만 확인하며 설치·수리하지 않습니다.

Windows 앱의 64비트 여부와 한글의 비트수는 별개입니다. 현재 공식 모듈은 x86 전용이며, 한글 미설치·인식된 비호환 비트수는 **대상 아님**으로 표시합니다. 이를 설치됨으로 기록하지 않으며 순수 HWPX 기능은 사용할 수 있습니다. 한글 자동화의 상업적 연동은 공식 안내에 따른 별도 한컴 승인·라이선스가 필요합니다. 이 모듈은 파일 접근 확인창을 생략하므로 보안 강화 제품으로 보지 마세요. 앱 제거 시 외부 도구와 이 사용자 모듈·등록은 보존합니다.

앱 메뉴 **필수 도구 상태**, `Setup-Requirements.cmd`, `HWPReview.exe --setup-requirements`는 같은 설치 가능한 준비 창입니다. 읽기 전용으로 오해하지 마세요. `HWPReview.exe --check-requirements <새 로컬 JSON 경로>`는 GUI·설치·모델 없이 상태를 읽고 새 보고서를 씁니다. 종료 코드는 준비 0, 누락 2, 실패 1이며 기존 보고서는 덮어쓰지 않습니다.

고정 크기·해시·해당 서명·구성원 검사를 통과하기 전 설치하지 않습니다. 실패·취소·불명·재부팅 필요에서 본 앱을 시작하지 않고 받은 파일·로그·부분 상태를 보존합니다. 자동 재시도·수리·롤백·강제 종료는 없습니다. 한글 본체·COM cache·개발 SDK·계정은 이 앱 준비 과정에서 설치하지 않습니다.

## 개발 소스 준비

설치된 Windows x64 Python 3.11 이상이 필요하며 검증 기준은 3.14.8입니다. `start-*.cmd` 소스 진입점은 공통 `setup-source.cmd`를 먼저 실행합니다. 환경만 준비하려면 저장소 루트에서 `.\setup-source.cmd`를 실행하세요. 이 명령 자체는 앱·모델·한글을 열지 않습니다.

- `.venv`가 없으면 새 가상환경을 만들고 `requirements.txt`의 정확한 실행 의존성만 공식 PyPI wheel로 설치합니다. 최초 준비에는 네트워크가 필요하며 소스 패키지 빌드·자동 재시도는 하지 않습니다.
- 기존 `.venv`는 필요한 버전·실제 모듈을 읽어 확인한 뒤 그대로 재사용합니다. 부족한 패키지·다른 버전·불완전한 환경·연결 경로는 자동 업그레이드·삭제·재생성 없이 중단합니다. 실패한 새 환경도 진단을 위해 남깁니다.
- Python 본체·전역 PATH·개인 설정·보고서 작업 폴더는 바꾸지 않습니다. EXE 배포본은 Python을 포함하므로 이 `.venv` 준비가 필요 없습니다.

기존 Windows 네이티브 UI를 개발할 때는 가상환경 준비 뒤 `.\.venv\Scripts\python.exe -I -B -X utf8 scripts\start_source.py`를 실행하세요. 등록된 UI가 없으면 새 `build/` 하위 작업 폴더를 만들고, 기존 SDK 10.0.401을 확인해 사용하거나 공식 SDK ZIP(300,608,304바이트)의 고정 SHA512를 검증해 `build/source-tools/`에만 풉니다. 기존 오프라인 빌더로 현재 소스의 UI를 빌드한 뒤 정확한 파일·소스 해시를 확인하고 최초 등록합니다. 이 경로는 공통 GUI에 필요하지 않습니다.

정상 등록은 SDK 다운로드·재빌드 없이 재사용합니다. 이전 준비가 진행 중이거나 실패 기록이 남은 경우, 등록·파일·소스가 맞지 않는 경우에는 기록을 지우거나 재시도하지 않습니다. UI 준비가 성공해야 기존 앱 실행 단계로 넘어갑니다. 설치본 EXE는 내장 UI를 사용하므로 이 소스 빌드 절차가 필요 없습니다.

검사/EXE 제작용 `requirements-dev.txt`·`requirements-build.txt`와 Node 개발 도구는 별도입니다. `setup-source.cmd` 자체는 가상환경만 준비합니다. 앱 없이 UI까지 준비하려면 그 다음 `.\.venv\Scripts\python.exe -I -B -X utf8 scripts\start_source.py --prepare-only`를 실행하세요.

고정 SDK DLL과 `packaging/terminal-dependencies.json`, `packaging/hwpx-renderer-dependencies.json`, `packaging/icon-dependencies.json`에 선언된 로컬 자산·원문 고지를 준비합니다. 소스 ZIP만 풀면 모든 개발 도구·upstream 빌드 입력이 생긴다고 가정하지 마세요.

`npm run check`는 lint·WebView/OMP 브릿지 Node 회귀와 Python 전체 회귀(합성 Tk 검토 포함)를 실행합니다. Python은 각 모듈을 별도 프로세스와 300초 제한으로 실행하며 하나가 실패하면 이후 검사를 중단합니다. CI는 같은 정렬된 전체 모듈을 `--shard=0`·`--shard=1`의 두 작업에 중복 없이 분산합니다. lint와 Node는 0번에서 한 번 실행합니다. 옵션 없는 로컬 명령은 전체 검사입니다. 실제 모델·한글·설치 검증의 대체가 아닙니다.

소스를 수정해 등록 UI가 오래됐을 때만, 기존 출력을 보존하고 아래처럼 아직 없는 경로로 명시적으로 다시 빌드·등록합니다.

```powershell
.\.venv\Scripts\python.exe scripts\build_native.py --output build\native-local\native-ui --register-source
.\.venv\Scripts\python.exe -I -B -X utf8 scripts\start_source.py
```

빌더 자체는 오프라인 NuGet 설정과 선택된 SDK만 사용하며 앱 런타임을 번들하지 않습니다. 자동 최초 준비는 누락된 소스 UI에만 적용합니다. 등록 UI와 현재 소스 해시가 다르면 실행을 막고 자동 재빌드·cache 수리하지 않습니다. 원본 SDK·렌더러·아이콘 입력의 해시가 다를 때도 npm/NuGet hook이나 다른 실행기로 복구하지 않습니다.

EXE 제작은 별도 [제작 안내](exe-personal.md), 사용 화면은 [사용법](user-guide.md), 권리·외부 의존성은 [라이선스](licensing.md)를 따릅니다.

## Arch Linux에서 HWPX 편집 검사

한글이나 그래픽 세션 없이 HWPX 본문 편집 CLI와 OMP 편집 도구의 호출 방식을 검사할 수 있습니다. 새 복제본의 루트에서 Python 3.14와 Node.js/npm으로 개발 환경을 한 번 준비하세요.

```sh
python3 -m venv .venv
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: -r requirements-dev.txt
npm ci --ignore-scripts --no-fund --no-audit
```

편집 코드를 바꾼 뒤 같은 루트에서 실행하세요.

```sh
npm run lint
.venv/bin/python -X utf8 -m unittest discover -s tests -p 'test_hwpx_edit_cli.py' -v
node --test tests/test_omp_hwpx_edit.mjs
```

Python 검사는 임시 폴더에서 한글 문구가 든 합성 HWPX를 실제 CLI로 편집하고, 본문 변경·원본 백업·나머지 ZIP 항목 보존을 확인합니다. Node 검사는 OMP가 인수를 전달하고 편집 실패를 보고하는지 확인하며 모델을 호출하지 않습니다.

이 검사는 Windows의 `npm run check`를 대체하지 않습니다. Windows 파일 공유 잠금, WPF/WebView2 화면, 한글 COM 자동화와 EXE 설치·실행은 Windows에서 검증하세요.
