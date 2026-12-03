# HWP Editor

HWP Editor는 한글 문서의 저장본을 미리보고 이전 버전과 비교하는 앱입니다. **소스의 HWP Studio**는 Windows·Linux·macOS에서 같은 로컬 브라우저 화면을 사용합니다. 한쪽에는 실제 HWP·HWPX 쪽을, 다른 쪽에는 OMP + Paseo 대화를 표시합니다. 미리보기와 HWPX 본문 편집에는 한컴 한글이나 AI 로그인이 필요하지 않습니다.

소스 코드·문서·이슈·수정 제안은 [이 공개 저장소](https://github.com/mud-the-developer/hwp-editor-public)에서 관리합니다.

[Windows x64 사전 릴리스 받기](https://github.com/mud-the-developer/hwp-editor-public/releases) · [저장소 설치 안내](docs/desktop-app.md#이-키트로-설치하기) · [문서 지도](docs/README.md) · [웹 설치 설명서](https://mud-the-developer.github.io/hwp-editor-public/docs/installation/)

## 공통 GUI 실행

Python 3.11 이상에서 `requirements.txt`를 설치하고 가상환경의 Python으로 `scripts/hwp_gui.py`를 실행하세요. Windows 소스에서는 `start-desktop.cmd`, Linux·macOS에서는 가상환경을 준비한 뒤 `./start-desktop.command`로 열 수 있습니다. [설치 명령과 대화 연결](docs/desktop-app.md#공통-gui)

문서 폴더를 열어도 모델을 호출하지 않습니다. 문단을 두 번 클릭하면 발췌가 대화 초안에만 들어갑니다. 내용을 확인하고 직접 보내세요. **아래 Windows 배포 ZIP은 기존 WPF·OMP 터미널 버전입니다.** 새 공통 GUI가 이미 포함됐다는 뜻이 아닙니다.

## AI 에이전트에서 CLI로 편집

저장소의 [hwpx-edit 스킬](.agents/skills/hwpx-edit/SKILL.md)은 OMP·Codex가 `.hwpx`의 일반 본문을 수정할 때 사용합니다. 스킬의 [보조 스크립트](.agents/skills/hwpx-edit/scripts/hwp_cli.py)와 Studio는 같은 Python 편집 엔진을 사용합니다. GUI나 별도 모델 호출 없이도 `inspect`로 읽고 `preview`로 변경 전후를 확인한 뒤 `edit`로 새 사본을 저장할 수 있습니다. 원래 작업 파일을 바꾸려면 `--in-place`를 지정하세요. [호출 예시와 JSON 규약](docs/user-guide.md#에이전트용-cli)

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
