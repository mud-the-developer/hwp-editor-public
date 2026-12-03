# 작업별 문서 지도

[HWP Editor 프로젝트 홈](../README.md)은 설치와 첫 문서 열기부터 안내합니다. 설치본을 사용할 때는 `main`의 소스가 아니라 [게시된 빌드 태그](status.md)에 맞는 자료를 고르세요.

| 하려는 일 | 읽을 문서 |
| --- | --- |
| 기존 HWPX 양식과 근거 자료로 검토용 보고서 쓰기 | [소스에서 hwpx-edit로 초안 만들기](user-guide.md#양식을-살려-보고서-초안-만들기) |
| Windows·Linux·macOS에서 HWP Studio와 OMP + Paseo 대화 열기 | [공통 GUI](desktop-app.md#공통-gui) |
| Windows에 설치하거나 제거하기 | [설치 키트·필수 도구·제거](desktop-app.md#이-키트로-설치하기) |
| 작업 폴더를 열고 저장본 비교하기 | [HWPX와 읽기 전용 HWP5 사용법](user-guide.md#작업-폴더에서-저장본-따라가기) |
| AI에 문단 발췌 전달하기 | [OMP 로그인·문단 전달·폴더 전환](user-guide.md#omp-터미널) |
| HWPX 일반 본문의 한 줄 문구 바꾸기 | [에이전트용 문구 편집 CLI](user-guide.md#에이전트용-cli) |
| 한글에서 기존 HWP 수정안 검토하기 | [수정안 저장, 승인, 별도 적용](user-guide.md#기존-hwp-도구) |
| 소스를 실행하거나 EXE를 제작하기 | [개발 환경 준비](desktop-app.md#개발-소스-준비) · [EXE 제작](exe-personal.md) |
| 무엇을 실제로 검사했는지 확인하기 | [배포별 검증 범위](status.md) · [게시된 키트의 Windows 검사](releases.md#게시된-버전의-새-pc-설치실행-검사) |
| 새 빌드를 배포하거나 소스를 재배포하기 | [운영 PC의 선택적 배포 절차](releases.md) · [라이선스·고지·대응 소스](licensing.md) |

## 고급 기능과 설계

[보고서 하네스](report-harness.md)는 소스의 에이전트용 보고서 CLI와 별도의 기존 검토 경로를 구분합니다. [준비 원고를 사용한 초안](template-review-draft.md)은 별도의 고급 경로이며, 일반 보고서 작성에 준비 원고가 필요하지 않습니다. 구현을 변경할 때는 [에이전트 런타임 계약](hwp-agent-runtime.md), [내장 에이전트 설계](embedded-agent-design.md)를 참고하세요. 버전별 변경은 [변경 이력](../CHANGELOG.md)에 있습니다.
