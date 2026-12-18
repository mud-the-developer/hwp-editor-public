# 릴리스와 공개 배포 세트

대상 공개 소스는 <https://github.com/mud-the-developer/hwp-editor-public>입니다. 제품 버전의 기준은 `scripts/hwp_resources.py`의 `APP_VERSION`입니다. 태그는 같은 제품 버전의 빌드도 커밋별로 구분합니다.

## 자동 사전 릴리스

공개 저장소의 `main`에 푸시하면 GitHub의 읽기 전용 `check.yml`이 두 테스트 묶음, Windows EXE 빌드·자체시험, Fumadocs 미리보기 빌드를 검사합니다. **푸시나 CI 통과만으로 릴리스나 Pages가 게시되지는 않습니다.** 아래 자동화는 운영자가 별도로 등록하고 실행한 Windows PC에서만 동작합니다. PR 코드는 운영 PC에서 실행하지 않습니다. CI의 원시 EXE·`BUILD.json`·로컬 영수증은 공개 아티팩트로 보관하지 않습니다.

**Windows 운영 PC에서 한 번 등록:** 대화형 Windows x64 계정에 승인된 앱 전용 OMP와 필수 프로그램, 고정 Python 빌드 의존성, .NET SDK 10.0.401, `git`, `gh`가 준비되어 있어야 합니다. `gh`는 공개 저장소의 Releases·Actions 작업이 가능한 기존 사용자 로그인을 사용합니다. 토큰을 파일이나 인수에 넣지 마세요. Git `origin`이 위 공개 HTTPS 주소인 검토된 로컬 `main`에서 실행합니다.

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$homeDir = "$env:LOCALAPPDATA\HWPReviewDelivery"
& $python scripts\release_host.py enable --home $homeDir --repo (Get-Location).Path `
  --upstream 'D:\release-inputs\verified-sources' --wrappers 'D:\release-inputs\prepared-gen_py\3.14'
```

`--upstream`은 `packaging/upstream-source-index.json`의 22개 원본만 들어 있는 읽기 전용 자료 폴더입니다. 기존 21개 구성에는 `defusedxml-0.7.1.tar.gz`를 추가하고, 빌드용 가상환경도 `requirements.txt`에 맞춰 갱신한 뒤 새 후보를 빌드하세요. `--wrappers`는 준비된 한글 COM wrapper 3개를 읽어 복사할 로컬 위치입니다. 둘 다 Git에 넣지 않습니다. 등록은 기존 경로를 덮어쓰지 않고 현재 사용자의 시작프로그램에 **HWPReview Public Delivery** 바로가기 하나를 추가합니다. 자격 증명을 저장하거나 공용 저장소용 self-hosted runner를 등록하지 않습니다.

1. 로그인 중이면 3분 간격으로 성공한 `main` 푸시를 확인합니다. 로그인하지 않은 동안의 푸시도 다음 로그인에 확인합니다. 원격에서만 병합한 커밋은 운영용 로컬 `main`에서 검토·반영해야 진행합니다. 운영 PC의 작업 파일은 자동으로 pull·checkout하지 않습니다.
2. 각 커밋을 새 폴더에서 빌드하고 공개용 ZIP을 먼저 정제합니다. **배포할 바로 그 ZIP**을 새 사용자 설치 경로에 설치해 WPF 화면, 합성 문서, 앱 전용 OMP, 정상 종료를 확인합니다. 기존 설치·바로가기·사용자 `.bun`은 바꾸지 않습니다. 필수 프로그램이 빠지면 설치 창을 누르지 않고 멈춥니다.
3. 상태와 EXE의 SHA-256을 확인합니다. `awaiting_native`일 때만 해당 해시에 대해 새 무서명 합성 문서 시험을 허용할 수 있습니다. 한글 작업을 닫고, 배포할 대응 소스와 고지·권리 및 배포 범위를 검토한 뒤 운영자가 **그 한 번의 시험**을 시작합니다. 이전 승인이나 다른 빌드의 영수증은 쓸 수 없습니다.

```powershell
& $python "$homeDir\release_host.py" status --home $homeDir
& $python "$homeDir\release_host.py" qualify --home $homeDir --commit <40자리-커밋> `
  --new-unsigned-toys-for <64자리-EXE-SHA256> --reviewed-materials
```

4. 동일 EXE가 스키마 1·3·4의 저장·재개방 검증을 모두 통과하면 운영 PC가 **6개 파일만** 새 사전 릴리스 `v<제품버전>-build.<커밋앞12자리>`에 올립니다. 초안의 파일 해시를 대조한 뒤 공개하고, 비로그인 상태로 자산을 다시 읽어 해시가 맞아야 `docs.yml`을 요청합니다. Pages는 같은 커밋·태그·체크섬을 독립 검증하고 배포합니다. 기존 릴리스를 수정하거나 정식판으로 승격하지 않습니다.

`stopped`이면 `$homeDir\<커밋앞12자리>\state.json`, `failure.log`, 해당 단계 로그를 확인하세요. 재실행·강제 종료·이력 삭제는 자동으로 하지 않습니다. `published` 이후의 실패는 이미 공개된 릴리스를 취소하지 않으며 이전 Pages를 유지합니다. Pages만 실패했고 그 커밋이 여전히 공개 `main`이면 `gh workflow run docs.yml --ref main -f tag=<게시된태그> -f commit=<전체커밋> --repo mud-the-developer/hwp-editor-public`으로 **같은 공개 파일**을 재검증할 수 있습니다. 로그인 시 자동 시작을 끄려면 Windows 시작프로그램에서 위 바로가기를 비활성화하세요.

기존 HWP 검수는 한글이 기준 HWPX·PDF를 처음 저장한 직후의 SHA-256을 기록합니다. 다음 단계에서는 기준 HWPX와 왕복 저장 HWP의 검증된 새 사본만 열며, 입력이나 출력이 달라지면 준비 완료로 기록하지 않습니다. 이전 검토 폴더를 다시 준비할 필요는 없습니다. 스키마 3·4에서 기준본의 읽기 순서가 `no`이거나 불명확하면 편집 전 중단합니다. 오류의 `role=header/body/unknown`은 해당 머리글·본문·미확인 리소스를 뜻합니다. 이 검사는 한글의 저장 표기를 바꾸지 않으며, 검수 통과나 새 릴리스 게시를 뜻하지 않습니다.

게시 전 검증기는 스키마 1·3·4 각각의 첫 무수정 준비 기록을 다시 읽습니다. 기록의 원본 HWP 해시와 HWPX·PDF 저장 해시가 실제 기준 자료와 일치해야 하며, 성공 표시만으로는 게시할 수 없습니다.

### 설치할 화면이 아직 준비되지 않았을 때

이미 구성한 운영 환경에서는 아래 두 명령을 분리해 실행할 수 있습니다. 자동 감시는 켤 필요가 없습니다. 두 단계 모두 검토한 로컬 `main`이 변경 없이 공개 `main`과 일치해야 합니다. `$sha`는 그 커밋의 전체 SHA입니다.

```powershell
& $python scripts\release_host.py prepare --build-only --home $homeDir --commit $sha
```

`awaiting_install`이면 정제된 ZIP과 EXE의 해시가 고정된 상태입니다. 같은 계정에서 잠금을 푼 일반 데스크톱에 접속한 뒤, **같은** `$homeDir`와 `$sha`로 실행하세요. 새로 빌드하지 않습니다.

```powershell
& $python scripts\release_host.py install --home $homeDir --commit $sha
```

데스크톱 사전 확인에서 거부되면 실제 설치를 시작하지 않고 대기 상태를 유지합니다. 실제 설치를 시작한 뒤 실패하면 `stopped`이며 재시도하지 않습니다. 설치·실행·정상 종료 영수증이 일치해야 `awaiting_native`로 넘어갑니다. 두 명령은 한글 시험·게시·Pages를 시작하지 않습니다. 이후 한글 시험은 위의 해시별 별도 승인 절차를 따릅니다.

## 게시된 버전의 새 PC 설치·실행 검사

게시 전 운영 PC 검사와 별개로, [Published Windows recipient check](https://github.com/mud-the-developer/hwp-editor-public/actions/workflows/recipient.yml)는 **릴리스가 게시될 때마다** 사전 릴리스를 포함해 새 GitHub 호스팅 Windows x64 VM 한 대에서 실행합니다. 기존 릴리스는 Actions에서 **Run workflow → main → 게시 태그**로 한 번 요청합니다. 예: `v1.0.0-rc.5-build.f83ffb94805d`. `main`, `latest`, 임의 커밋이나 URL은 설치 입력이 아닙니다. 기존 푸시 CI·제작·한글 검수·Pages는 그대로입니다. 검사 실패는 게시를 취소하거나 다른 버전을 대신 시험하지 않습니다.

**Actions 결과 읽기:** Summary의 `check`는 파일 검사이고 `install`은 실제 설치 시도입니다. `install_exit=5`와 `vcpp_x64=false`는 설치기가 외부 C++ 런타임에서 멈춘 것입니다. `requirements`의 `false`는 설치기가 누락을 실제 확인했다는 뜻이고 `null`은 확인하지 못했다는 뜻입니다. 무인 VM에는 Python·SDK나 앱 도구를 추가하지 않고, 준비 전용으로 같은 설치기를 딱 한 번 실행합니다. 사용자의 약관 동의·UAC가 필요한 항목을 대신 설치하지 않습니다. `normal_launch`, `synthetic_preview`, `managed_omp`, `normal_close`가 모두 `verified`인 경우에만 설치 후 정상 실행까지 통과입니다. `not_started`는 미실행입니다. 빨간 결과에서 **Re-run jobs**로 통과를 시도하지 마세요.

**깨끗한 실제 Windows x64 PC 또는 새 VM에서 사람이 이어서 시험하려면:**

1. HWPReview를 설치한 적 없는 시험 계정에서 로그인하세요. 운영 중인 PC·업무 문서·인증 계정은 사용하지 않습니다. Actions에서 시험할 태그와 검토된 **검사 워크플로 커밋**을 확인하고 공개 저장소에서 그 커밋의 소스 ZIP을 새 로컬 폴더에 풉니다. 과거 `rc.5` 배포 당시 소스에는 이 검사기가 없으므로 `rc.5` 태그의 소스 ZIP을 **검사 도구**로 쓰지 않습니다. 반면 설치할 **제품 ZIP**은 검사기가 지정한 태그에서 직접 받습니다.
2. 열린 대화형 데스크톱에서 **64비트 Windows PowerShell 5.1**을 열고 방금 푼 검사기 소스 루트에서 아래 명령을 한 번 실행합니다. PowerShell 7, Python, 개발 SDK, Git, 관리자 셸은 검사기 전제조건이 아닙니다. 보안 정책이 실행을 막으면 끄지 말고 중단하세요.

   ```powershell
   powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File .\scripts\test_published_install.ps1 -Tag 'v1.0.0-rc.5-build.f83ffb94805d' -Attended
   ```

   위 실행 정책 옵션은 동봉된 설치 CMD처럼 해당 PowerShell 프로세스에만 적용되며 조직 정책을 무효화하거나 PC 설정을 변경하지 않습니다. 검토된 도구에만 사용하세요.

3. 검사기는 공개 태그·커밋·체크섬·ZIP·EXE·설치 스크립트를 대조하고 실제 `Check`, `Install`을 순서대로 호출합니다. `-Attended`에서만 같은 설치기의 필수 도구 준비 창이 열릴 수 있습니다. 표시된 원문 고지·약관·변경 범위를 **직접** 확인하고 수락할 때만 진행합니다. 거절·취소·재부팅·실패 시 중단합니다. C++ 런타임이 없다면 해당 시도는 실패입니다. 사람이 [공식 x64 준비 안내](../packaging/AI-INSTALL.md)를 보고 별도 시험 PC를 준비할 수 있지만 이전 시도를 재개하거나 성공으로 바꾸지는 않습니다.
4. 설치 성공 후에는 설치된 바로가기 대상인 동일 EXE로 새 무서명 빈 HWPX를 열어 WPF 미리보기, 앱 전용 OMP, 한 번의 정상 종료를 관찰합니다. 모델에 보내거나 한글을 실행하지 않습니다. 이 검사는 일반 설치의 파일·바로가기·등록 생성 경로를 사용하되 관찰기 소유권 확인을 위해 **시험 전용 경로**에 설치합니다. 기본 설치 위치나 업그레이드·제거를 검증한 것은 아닙니다.
5. 끝에 표시되는 `summary.json`과 원시 로그는 PC 안에만 둡니다. 창이 떴는지·합성 문서가 보였는지·OMP가 대기했는지·정상 종료했는지를 직접 보았다면 각각 기록하세요. 공개 이슈에는 태그·공개 해시·단계·종료 코드·상태만 적고 개인 경로, 설치 영수증, 화면 캡처, 실제 문서, 계정명은 올리지 마세요. 자동 검사가 중단되면 다른 EXE나 바로가기 재실행으로 결과를 대체하지 않습니다.

유지관리자: [영문 검사 계약과 수동 요청 명령](recipient-ops.md)

## 정확한 소스에서 새로 제작

공개 소스 URL·문서·고지가 변경되면 공개 commit에서 새 후보를 제작해야 합니다. 다른 소스의 기존 EXE나 raw 키트를 새 source ZIP과 묶지 않습니다. source ZIP은 빌더 allowlist의 정확한 바이트와 `SOURCE-MANIFEST.json`을 포함하고 실제 후보·공개 commit에 대응해야 합니다. 소스 입력과 EXE는 배포 정제 과정에서 수정하지 않습니다.

게시한 태그·자산은 덮어쓰거나 force push하지 않습니다. 변경은 새 식별자로 제공합니다. 초안 상태와 사전 릴리스 표시를 유지하는 것은 공개 바이너리 게시 허가나 정식 승격이 아닙니다.

## 내부 후보와 공개용 distribution의 분리

기존 후보 빌더의 엄격한 내부 BUILD·Native 승격 검사는 그대로 유지합니다. 내부 후보의 원시 BUILD에는 기기·사용자·실행 inventory가 포함될 수 있으므로 그대로 업로드하지 않습니다.

공개용 별도 packager는 **데이터만** 처리합니다. 설치기·문서 실행기·qualification 도구가 아니며 앱·모델·한글을 실행하지 않습니다. 정확한 공개 소스와 commit에 일치하는 후보를 입력으로 받아 **새 소유 출력 폴더**에 정확한 EXE·source ZIP·설치 스크립트·LICENSE·고지를 복사합니다. 입력 후보·source·EXE는 바꾸지 않습니다.

저장소 루트에서 아래 형식으로 실행합니다. 후보는 해당 공개 commit에서 새로 만든 `checked-release`여야 합니다. 출력은 소스·후보 밖의 아직 없는 폴더이며 상위 폴더는 미리 존재해야 합니다. 기존 후보를 수정하거나 설치·실행하지 않습니다.

```powershell
.\.venv\Scripts\python.exe scripts\prepare_public_release.py --candidate build\NEW-BUILD\checked-release --output ..\NEW-public-distribution --commit FULL_40_CHARACTER_COMMIT_SHA --repository https://github.com/mud-the-developer/hwp-editor-public
```

실패한 출력은 불완전한 미게시 자료로 보존합니다. 자동 롤백·덮어쓰기는 하지 않습니다. 필요한 upstream 소스는 원래 고지를 유지해 설치기의 닫힌 `installer/` 폴더 밖에 별도 제공합니다.

`scripts/hwp_release_sources.py --candidate <checked-release> --upstream <고정 자료 폴더> --output <새 폴더> --commit <정확한 커밋 SHA>`는 상류 입력 22개를 검증하고 앱 입력 ZIP·배포할 상류 자료 21개·체크섬을 준비합니다. 전체 WebView2 NuGet은 로컬 검증용이며 pywin32 소스는 AutoDuck·SWIG 도구 실행 파일을 빼고 출처를 표시합니다. 공개용 정제·Git 바이트 대조·게시 허가는 별도입니다. 원시 후보나 이 도구의 출력 폴더 전체를 그대로 업로드하지 않습니다.

공개 root `BUILD.json`에는 설치 소비자에게 필요한 최소 binding만 남깁니다.

- 버전과 정확한 EXE/source ZIP 식별·해시
- root 스크립트·안내·LICENSE의 `input_sha256`
- 정확한 고지 이름과 `licenses_sha256`
- 필요한 소스 결합 정보

전체 Native·기기·사용자·selftest·원시 실행 inventory는 포함하지 않습니다. 닫힌 `INSTALL-MANIFEST.json`, 체크섬, transport ZIP은 정제된 새 세트로 다시 생성하고 기존 installer 소비자와의 호환성을 별도로 확인해야 합니다. ZIP이나 체크섬만 바꾸어 다른 입력을 끼우는 방식은 허용하지 않습니다.

바깥 `RELEASE-MANIFEST.json`은 공개 저장소·commit·버전·해시·검증 한계만 담습니다. 로컬 경로·사용자·PID·원시 영수증·실제 문서는 공개하지 않습니다. 정제된 manifest가 원본 후보의 검증을 새 소스·다른 PC에 소급 부여하지 않습니다.

## 설치 키트 계약

`Install-HWPReview.cmd`/`.ps1`, `Uninstall-HWPReview.ps1`, 동봉 안내와 정확한 EXE/source/notices는 한 세트입니다. 닫힌 manifest의 이름·크기·SHA256, BUILD의 root 입력·정확한 고지 해시, EXE/source identity가 모두 일치해야 합니다. 현재 사용자 소유권 계약은 `hwp-user-install-receipt-v2`입니다. 정제로 이 계약이나 경로·바이트·충돌 검사를 약화하지 않습니다.

공개 EXE는 Visual C++ v14 x64 런타임 DLL을 동봉하지 않습니다. 설치기는 EXE 시작 전에 외부 런타임을 확인하며 누락되면 Microsoft 공식 파일을 직접 준비하도록 안내합니다.

필수 도구는 기존 호환 설치를 유지하고 누락분만 공식 고정 입력으로 준비합니다. Bun·OMP는 버전별 앱 전용 설치만 인정합니다. 호환 x86 한글의 보안모듈 준비는 명시적 동의가 있을 때만 요청합니다. 한글 본체·COM cache·개인 인증은 준비하지 않습니다. [설치 상세](desktop-app.md)

## 검증과 승격의 구분

배포별로 실제 수행한 검사만 정확한 commit·EXE·환경·입력에 결합해 기록합니다. 공개 복사본에서 실행하지 않은 검사를 PASS로 쓰지 않습니다.

1. 소스·테스트·문서와 민감 자료 제외를 검토하고 개발 검사를 수행합니다. `npm run check`의 합성·모의 경계는 실제 Native 증거가 아닙니다.
2. 새 EXE의 source/notice/payload binding과 frozen 동작을 확인합니다. 소스 검사는 frozen GUI·실제 모델 검사를 대신하지 않습니다.
3. 실제 Windows 설치·제거, 누락 도구·취소·UAC·재부팅·충돌과 clean-PC/다른 PC 검증은 각각 별도입니다. 미수행은 미검증으로 남깁니다.
4. 실제 한글은 정확한 후보·허용된 새 소유 시험 입력으로만 별도 검수합니다. schema1/3/4 strict guard, schema2·generic Native 차단을 유지하고 첫 실패·timeout·불명확한 정리에서 중단합니다. 자동 재시도·cache 수리·강제 종료로 통과시키지 않습니다.
   `--verify-release` 및 로컬 승격은 동일 EXE의 스키마 1·3·4 저장·재개방 증거를 모두 요구합니다. 검증 명령은 후보와 기존 배포물을 바꾸지 않습니다.
   스키마 3은 편집 세션 종료 후 저장한 HWP의 해시가 같은 사본을 새 한글 세션에서 한 번 열어 HWPX와 PDF를 함께 내보냅니다. 두 소유 세션의 정상 종료, 저장본·사본·출력 해시 및 변경하지 않은 읽기 순서/구조/픽셀 검사를 확인합니다. 스키마 4는 편집 버퍼와 저장본 재개방을 각각 검사합니다.
5. 대응 소스·고지·실제 수령자 접근·권리 조건을 검토합니다. 기술 검사와 라이선스 적합성은 서로의 증거가 아닙니다.
6. 사람의 배포·게시 결정은 검증과 별도입니다. 채택·Native 허용·제출 승인도 게시 권한이 아닙니다.

서명 미완료·다른 PC 미검증·`redistribution_ready=false`는 정직하게 유지합니다. 정확한 근거 없이는 clean-PC·실제 OS 수명주기·정식 준비 완료를 주장하지 않습니다.

## 허용 자료와 대응 소스

공개 자산은 검토한 새 distribution, 정확한 앱 입력 source ZIP, 필요한 upstream source/build/notices, 공개용 manifest·체크섬·한계 안내로 제한합니다. 설치된 OS·타사 앱/runtime/font, 인증/provider 설정, 한글·보안 DLL·개인 문서·승인·원시 실행 영수증·기기 inventory는 넣지 않습니다. 고정 BSD WebView2 SDK DLL 3개와 LICENSE/NOTICE는 외부 Runtime과 구분합니다.

upstream 자료는 원문 고지·manifest와 함께 별도 제공하며 공개용 정제로 원본 출처를 바꾸지 않습니다. 앱 source ZIP만으로 모든 대응 소스·재구성 입력·수령자 접근이 완성된다고 주장하지 않습니다. [라이선스와 재구성 한계](licensing.md)
