---
description: 플랫폼 · 배포 설정 — Xcode 프로젝트 · 서명 · 번들 ID · 권한 · entitlements · xcconfig 환경 · 의존성 · CI/CD (위험 영역, L 경로)
paths:
  - "*.xcodeproj/**"
  - "*.xcworkspace/**"
  - "**/*.xcconfig"
  - "**/*.entitlements"
  - "**/Info.plist"
  - "Package.swift"
  - "Podfile"
  - "fastlane/**"
  - ".github/**"
---

# 플랫폼 · 배포 (iOS 팩)

이 파일의 대상은 모두 **위험 영역**이다 (`core.md` 작업 경로 L). 바꾸기 전에 계획을 공유하고 승인을 받는다.

## Xcode 프로젝트

- `project.pbxproj` 를 손으로 고치지 않는다. 타깃 · 빌드 설정 · 패키지 추가는 사용자가 Xcode 에서 하거나, 승인을 받은 뒤 바꾼다. 예외: 테스트 파일 등록은 `harness run register-test <경로>` (폴더 동기화 타깃이면 필요 없다).
- 앱 폴더는 폴더 동기화(Xcode 16+, `PBXFileSystemSynchronizedRootGroup`)를 쓰면 파일 추가에 pbxproj 변경이 없다. 새 타깃도 이 방식을 우선한다.
- 공유 scheme(`xcshareddata/xcschemes/`)을 커밋한다 — CI 가 같은 scheme 으로 빌드 · 테스트한다. `xcuserdata/` 는 커밋하지 않는다.
- 최소 iOS 버전 · Swift 언어 모드 · 기본 격리 · 엄격한 동시성 설정 변경은 이유와 영향(지원 기기 · 새 경고)을 함께 보고한다.

## 식별자 · 서명

- 번들 ID · 앱 이름 · 버전(`MARKETING_VERSION`) · 빌드 번호(`CURRENT_PROJECT_VERSION`) 규칙은 `project.md` 결정을 따른다. 임의로 바꾸지 않는다.
- 서명 파일(`*.p12` · `*.mobileprovision` · `*.cer` · `AuthKey_*.p8`)을 만들거나 커밋하지 않는다. 서명은 CI Secret(fastlane match 등)이나 사용자 로컬에서만. (검사: `secret-file`, 훅: 차단)
- `GoogleService-Info.plist` 는 공개 클라이언트 설정이라 커밋할 수 있다 (프로젝트가 정한다). 서버용 키는 커밋하지 않는다.

## 권한 · 설정

- 권한을 추가하면 `Info.plist`(또는 빌드 설정 `INFOPLIST_KEY_NS…UsageDescription`)의 사용 목적 문구를 함께 넣고, 사용자에게 보이는 문구는 사용자 확인을 받는다.
- entitlements(푸시 · 키체인 공유 · 연결 도메인 · Sign in with Apple)를 바꾸면 Apple Developer 의 App ID 설정도 바뀌어야 한다 — 사용자에게 알린다.
- 환경(dev · staging · prod)은 빌드 구성 · xcconfig 로 나눈다 (`project.md` 결정). 비밀 값은 `Secrets*.xcconfig`(커밋 안 함)에, 예시는 `Secrets.example.xcconfig` 에.

## CI/CD (`.github/` · `fastlane/`)

- `.github/workflows/ci.yml` 의 하네스 검사(`Harness` job)를 끄거나 건너뛰게 바꾸지 않는다. 서브모듈 checkout(`submodules: true`)을 빼지 않는다.
- 배포 · TestFlight · App Store 업로드 · 인증서 갱신은 사용자가 하거나 사용자가 승인한 워크플로가 한다. 에이전트가 `fastlane` · `xcrun altool` · `notarytool` 을 실행하지 않는다 (훅: 차단).
- Xcode 버전은 CI 에 고정한다 (`DEVELOPER_DIR` 또는 `xcode-select`). 올릴 때는 이유와 함께 PR 로.
- 워크플로에서 Secret 을 출력하지 않는다 (`echo $SECRET` 금지).
