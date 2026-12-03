# HWP Editor

HWP Editor는 기존 한글 양식을 바탕으로 근거 자료를 반영한 검토용 보고서를 만들고, 문서 저장본을 미리 보거나 이전 버전과 비교하는 도구입니다. 보고서 작성은 **소스 체크아웃의 에이전트 스킬**로, 저장본 미리보기는 GUI로 시작할 수 있습니다.

소스 코드·문서·이슈·수정 제안은 [이 공개 저장소](https://github.com/mud-the-developer/hwp-editor-public)에서 관리합니다.

[Windows x64 사전 릴리스 받기](https://github.com/mud-the-developer/hwp-editor-public/releases) · [저장소 설치 안내](docs/desktop-app.md#이-키트로-설치하기) · [문서 지도](docs/README.md) · [웹 설치 설명서](https://mud-the-developer.github.io/hwp-editor-public/docs/installation/)

## 양식을 살려 보고서 초안 만들기

이 소스 체크아웃에서 OMP·Codex에 [hwpx-edit 스킬](.agents/skills/hwpx-edit/SKILL.md)을 사용하도록 요청하세요. 원본 양식은 `.hwp`(HWP5) 또는 `.hwpx`, 결과는 **새 `.hwpx` 사본**입니다. 양식과 근거 자료, 보고서 목적, 새 파일 이름을 알려 주세요.

> 문서 폴더의 `사업보고서-양식.hwpx`를 바탕으로 진행 상황 보고서를 써 줘. 근거는 `현장회의록.md`와 `집계.csv`만 사용하고, 숫자와 판단을 어디서 가져왔는지 확인할 수 있게 정리해 줘. 필요하면 진행 흐름을 그림으로 넣고, 원본은 그대로 둔 채 `사업보고서-검토.hwpx`로 저장해 줘.

에이전트는 양식의 글꼴·목록·표 서식을 먼저 확인하고, 지정한 자료로 본문·그림과 **편집 가능한 표**를 작성합니다. 표의 빈 데이터 행이 3개인데 자료가 5건이면 같은 서식으로 2행을 추가합니다. 머리행·열 너비·비고는 유지합니다. 저장한 사본을 다시 열어 배치를 보고, 글꼴·여백·표 구조나 지정 쪽수를 바꿔야 하면 먼저 묻습니다. [표에 쓸 수 있는 범위와 사용법](docs/user-guide.md#양식을-살려-보고서-초안-만들기)

전자서명이 있다는 이유만으로 양식을 미리 변환할 필요는 없습니다. 지원하는 서명은 **원본에 그대로 남고**, 새 보고서에는 원본의 전자서명·승인이 승계되지 않습니다. 화면에 보이는 도장 그림이나 결재란은 전자서명과 다릅니다. HWP5는 로컬 Node.js와 내장 변환기로 읽으며 한글 자동화를 실행하지 않습니다. 암호·배포 보호·DRM을 해제하지 않습니다.

저장 전 변경 내역과 근거를 확인하세요. 저장 후에는 원본 SHA-256이 작업 전과 같은지, 새 파일 SHA-256이 미리보기에서 확인한 후보와 같은지 대조하세요. 검토본의 쪽 나눔과 그림 배치는 한글에서 마지막으로 확인하세요. [소스 준비·CLI 호출·해시 확인 방법](docs/user-guide.md#양식을-살려-보고서-초안-만들기)

## 공통 GUI 실행

Python 3.11 이상에서 `requirements.txt`를 설치하고 가상환경의 Python으로 `scripts/hwp_gui.py`를 실행하세요. Windows 소스에서는 `start-desktop.cmd`, Linux·macOS에서는 가상환경을 준비한 뒤 `./start-desktop.command`로 열 수 있습니다. [설치 명령과 대화 연결](docs/desktop-app.md#공통-gui)

문서 폴더를 열어도 모델을 호출하지 않습니다. 문단을 두 번 클릭하면 발췌가 대화 초안에만 들어갑니다. 내용을 확인하고 직접 보내세요. 문서 미리보기와 HWPX 본문 편집 자체에는 한컴 한글이나 AI 로그인이 필요하지 않습니다. **아래 Windows 배포 ZIP은 기존 WPF·OMP 터미널 버전입니다.** 새 공통 GUI나 위 보고서 작성 CLI가 이미 포함됐다는 뜻이 아닙니다.

## 한 줄 문구만 바꾸기

같은 [hwpx-edit 스킬](.agents/skills/hwpx-edit/SKILL.md)의 `inspect` → `preview` → `edit --output 새파일.hwpx`는 일반 본문에 한 번 나오는 한 줄 문구를 바꿉니다. 보고서 작성 때와 마찬가지로 원본은 읽기만 합니다. [호출 예시와 JSON 규약](docs/user-guide.md#에이전트용-cli)

## Windows에 설치하기

1. Windows 10/11 x64에 **Microsoft Visual C++ v14 x64 런타임 14.51.36247.0 이상**이 있는지 확인하세요. 누락됐으면 [Microsoft 공식 배포처](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)에서 먼저 설치하세요.
2. 설치할 빌드 태그의 **Assets**에서 Windows ZIP(`HWPReview-win-x64-1.0.0-rc.5.zip`)과 `SHA256SUMS.txt`를 같은 폴더에 받으세요. PowerShell에서 아래 명령을 실행하고, 나온 해시가 체크섬 파일의 같은 ZIP 이름 옆 값과 일치할 때만 계속하세요.

   ```powershell
   Get-FileHash .\HWPReview-win-x64-1.0.0-rc.5.zip -Algorithm SHA256
   ```

3. ZIP **전체**를 새 로컬 폴더에 풀고 그 안의 `Install-HWPReview.cmd`를 실행하세요. 누락된 필수 도구의 약관과 Windows 권한 요청은 직접 확인하세요. 설치가 끝나면 시작 메뉴에서 **HWP Editor**를 여세요.

## Windows 설치본에서 첫 문서와 이력 확인하기

1. `Ctrl+O`로 빈 작업 폴더를 고르고 `Ctrl+N`으로 빈 HWPX를 만드세요. 왼쪽에 첫 쪽이 보이면 로컬 미리보기가 작동합니다. 문서가 이미 있으면 원본 대신 작업용 사본을 폴더에 넣고 선택하세요.
2. HWPX 사본을 편집기에서 수정해 같은 파일에 저장하세요. 앱은 수동 새로고침 없이 새 저장본을 보여 줍니다. **한글에서 열기**는 `.hwpx`의 Windows 기본 앱을 엽니다. 다른 앱이 연결됐다면 한글의 **파일 → 열기**를 사용하세요.
3. `Ctrl+B`로 최초 원본과 체크포인트를 비교하세요. 과거 시점을 선택해도 작업 파일은 바뀌지 않습니다. **현재 파일로 돌아가기**로 최신 저장본을 다시 봅니다.

| 기본 창에서 할 일 | HWPX (`.hwpx`) | 무서명·비보호 HWP5 (`.hwp`) |
| --- | --- | --- |
| 저장본 미리보기와 이력 비교 | 가능 | 읽기 전용 |
| 체크포인트 복원·별도 파일로 내보내기 | 가능 | 지원하지 않음 |

암호·배포 보호·전자서명 HWP는 열지 않습니다. 한글에서 최종 쪽맞춤을 확인하거나 [기존 HWP 도구로 수정안을 승인·적용](docs/user-guide.md#기존-hwp-도구)하는 일은 미리보기와 별개입니다.

AI를 사용할 때만 오른쪽 OMP에서 `/login`과 `/model`을 실행하세요. 문단을 더블클릭하면 위치와 발췌를 붙여 넣을 뿐 모델에 보내지는 않습니다. 셸은 Windows 계정 권한으로 실행되므로 작업 폴더 밖의 파일도 읽거나 쓸 수 있습니다.

## 한글 없이 HWPX 본문 편집하기

이 소스의 OMP는 `hwpx_edit`로 일반 본문의 고유한 한 줄 문구를 바꿉니다. 지원하지 않는 문서에서는 한글을 대신 열지 않습니다. [명령줄 사용법과 제한](docs/user-guide.md#명령줄에서-직접-편집)을 확인하세요. 이전 설치 키트 `v1.0.0-rc.5-build.f83ffb94805d`에는 이 명령이 없습니다. 설치본은 제품 버전뿐 아니라 빌드 태그를 구분하세요.

## 소스 실행과 기여

- 소스 개발: [공통 GUI](docs/desktop-app.md#공통-gui) · [별도 Windows 네이티브 앱](docs/desktop-app.md#개발-소스-준비) · [Arch Linux에서 HWPX 편집 검사](docs/desktop-app.md#arch-linux에서-hwpx-편집-검사). 배포용 EXE에는 Python이 포함됩니다. [EXE 제작 안내](docs/exe-personal.md)
- 버그는 [공개 이슈](https://github.com/mud-the-developer/hwp-editor-public/issues)에 운영체제, 소스인지 설치본인지, 릴리스 태그나 커밋, 합성 문서로 재현하는 절차를 남기세요. **실제 문서·인증 정보·개인 경로가 담긴 로그나 화면은 올리지 마세요.**
- 이 저장소의 `main`과 게시된 설치본은 다를 수 있습니다. [검증 범위와 버전별 기록](docs/status.md)에서 태그를 확인하세요. 웹 설명서는 게시한 태그를 기준으로 배포합니다.
- 자체 코드는 [AGPL-3.0-only](LICENSE)입니다. 같은 릴리스에서 정확한 앱 입력 ZIP, 대응 소스 ZIP과 `SOURCE-MATERIALS.txt`를 받으세요. [제3자 고지와 소스 제공 조건](docs/licensing.md)도 적용됩니다.
