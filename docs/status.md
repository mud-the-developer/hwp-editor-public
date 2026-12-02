# 현재 상태

## 설치본의 빌드 태그 확인하기

[공개 릴리스 목록](https://github.com/mud-the-developer/hwp-editor-public/releases)에서 설치할 빌드 태그를 고르세요. 같은 제품 버전 안에서도 커밋과 체크섬은 빌드마다 다릅니다. `main`의 HWPX 오프라인 편집 기능을 이전 설치본의 기능으로 간주하지 마세요.

### 공개 빌드 기록: rc.5 (`f83ffb94805d`)

[Windows x64 사전 릴리스 `v1.0.0-rc.5-build.f83ffb94805d`](https://github.com/mud-the-developer/hwp-editor-public/releases/tag/v1.0.0-rc.5-build.f83ffb94805d)의 제작 커밋은 `f83ffb94805dd78ee80bc35ab1139baf3cea9c99`입니다. 아래 해시와 검증은 이 태그의 **Assets**에만 해당합니다. 이 빌드에는 `--hwpx-edit`가 없습니다.

- **설치 파일**: `HWPReview-win-x64-1.0.0-rc.5.zip`의 SHA-256은 `682cc2d742426a14bedfd51e39168e579adc2edf9b29a7da74eb34289a5c0dfd`입니다. [설치 안내](desktop-app.md#이-키트로-설치하기)에 따라 같은 릴리스의 `SHA256SUMS.txt`와 대조하세요.
- **제작 자료**: `RELEASE-MANIFEST.json`에서 커밋과 EXE 해시를 확인하세요. 앱 입력 ZIP, 대응 소스 ZIP, `SOURCE-MATERIALS.txt`도 같은 태그에서 제공합니다.
- **운영 PC 검사**: 릴리스 기록은 한 Windows PC의 새 시험 경로에서 해당 키트를 설치·실행한 결과와 새 무서명 합성 문서의 한글 스키마 1·3·4 검사에 한정됩니다. 코드 서명, 실제 업무 문서나 기관 제출용 조판을 보증하지 않습니다.
- **다른 환경**: [공개 키트의 Windows VM 검사](https://github.com/mud-the-developer/hwp-editor-public/actions/runs/46183024429)는 파일 점검을 통과했지만 필요한 앱 전용 OMP와 글꼴이 없어 설치에서 멈췄습니다. 해당 VM에서 앱을 실행하지 않았으며 깨끗한 PC 검증을 통과한 것은 아닙니다.

### 과거 기록: rc.4

아래 설치·한글 검사 결과는 과거 `rc.4` 키트에만 해당합니다.
- 공개 Windows x64 [사전 릴리스 `v1.0.0-rc.4`](https://github.com/mud-the-developer/hwp-editor-public/releases/tag/v1.0.0-rc.4)의 빌드 커밋은 `fb25553a3f046f2f1073f5f7d838d9eb32c31fa9`입니다. 설치 ZIP·정확한 앱 입력·대응 소스·체크섬을 같은 릴리스에서 받습니다. [설치 안내](https://mud-the-developer.github.io/hwp-editor-public/docs/installation/)
- 한 Windows x64 PC의 별도 빈 시험 경로에서 앱 전용 Bun·OMP를 실제로 새로 다운로드·설치하고, 런타임 21개 파일과 두 실행 파일의 버전을 확인했습니다. 같은 PC에 공개 키트를 실제 설치해 앱 전용 OMP, 합성 HWPX 미리보기와 원본 보존, 정상 종료를 확인했습니다. 기존 설치와 사용자 `.bun`은 보존했습니다.
- 같은 `rc.4` EXE의 오프라인 빌드·자체시험, 읽기 전용 설치 점검, 실제 한글 스키마 1·3·4의 새 합성 문서 저장·재개방·렌더링을 통과했습니다. 다른 PC, 업그레이드·제거, 실제 업무 문서, 코드 서명과 모델 호출은 검증하지 않았습니다.

### 이전 공개 `rc.3`

- 공개 Windows x64 [사전 릴리스 `v1.0.0-rc.3`](https://github.com/mud-the-developer/hwp-editor-public/releases/tag/v1.0.0-rc.3)는 빌드 커밋 `038e48078048d539b19a03cfe3b29cd11fc95c7b`에 대응합니다. 설치 ZIP·정확한 앱 입력·대응 소스·체크섬을 같은 릴리스에서 받을 수 있습니다. [설치 안내](https://mud-the-developer.github.io/hwp-editor-public/docs/installation/)
- 이 EXE는 오프라인 WPF 빌드, 자체시험과 읽기 전용 설치 키트·필수 도구 점검을 통과했습니다. 같은 Windows x64 PC의 실제 한글에서 새 무서명 합성 문서로 스키마 1·3·4를 저장하고 다시 열어 구조, 원래 행 높이, 텍스트와 픽셀을 검사했습니다. 다른 PC 설치, 실제 업무 문서, 코드 서명과 모델 호출은 미검증입니다.
- 첫 후보는 재개방한 `section0`의 읽기 순서가 `linear="no"`로 바뀌어 미게시 상태로 보존했습니다. 게시된 빌드는 스키마 3의 독립 저장본 재개방에서 HWPX와 PDF를 함께 얻으며, 같은 읽기 순서·구조 검사를 유지합니다.

## 제공하는 소스 기능

`rc.5`는 앱 전용 Bun 1.4.4 / OMP 19.2.1을 사용합니다. 기본 창은 HWPX와 무서명·비보호 HWP5의 저장본을 표시하고 최초 원본과 체크포인트를 보존합니다. HWP5는 읽기 전용입니다. 복원·내보내기는 HWPX에서만 가능합니다. [작업 폴더 사용법](user-guide.md)

개발 소스는 [소스 환경 준비](desktop-app.md#개발-소스-준비)를 따릅니다. 문서나 고지를 포함해 제작 입력이 달라진 커밋에 과거 EXE의 검증 결과를 옮기지 않습니다. GitHub의 `main` 검사와 운영자가 별도로 등록하는 [배포 절차](releases.md)는 구분합니다.

## 검증 주장의 경계

이 문서는 기능·검증 경계의 안내이며 현재 후보의 시험 영수증이 아닙니다. 실제 수행한 검사는 해당 릴리스의 정확한 commit·EXE·검증 manifest로 확인합니다. 과거 검사 수치나 다른 후보의 결과는 승계하지 않으며, 별도 증거가 없는 항목은 **미검증**입니다.

- 합성·모의 SDK/모델/Native 검사는 실제 모델·한글의 양성 검증이 아닙니다.
- frozen EXE의 정확한 UI·터미널·렌더러 동작은 소스 검사와 별개입니다.
- 다른 PC·깨끗한 PC 검증과 실제 Windows 설치/제거·UAC·취소·재부팅·충돌 수명주기를 완료했다고 주장하지 않습니다.
- 코드 서명 완료·전체 재배포 적합성·한글 최종 배치·제출 승인을 주장하지 않습니다.
- 배포 한계 표시는 `redistribution_ready=false`, 서명 미완료, 다른 PC 미검증 상태를 정직하게 유지해야 합니다.

## 유지되는 제한

생성 동의, 정확한 파일 채택, 실제 한글 검수, Native 적용, 제출은 각각 별도입니다. schema1/3/4의 strict 정책, schema2와 generic Native 차단, 외부 binding·입력/출력 해시·소유 인스턴스 검사는 공개판에서도 완화하지 않습니다. 실패·timeout·불명확한 정리에서 멈추며 자동 재시도·cache 수리·강제 종료로 통과시키지 않습니다.

[릴리스 규칙](releases.md) · [라이선스](licensing.md) · [사용법](user-guide.md)
