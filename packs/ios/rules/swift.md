---
description: Swift · SwiftUI 공통 — 포맷 · 린트 · 로깅 · 오류 · 옵셔널 · 동시성 · 화면 · 설정 값 · 의존성 · 비밀 값
paths:
  - "**/*.swift"
---

# Swift · SwiftUI 공통 (iOS 팩)

아키텍처 · 폴더 구조 · 내비게이션 · 데이터 계층처럼 **프로젝트가 고른 것**은 `.harness/rules/` 의 프로젝트 규칙을 따른다. 이 파일은 어떤 선택에도 해당하는 것만 둔다.

## 포맷 · 린트

- SwiftFormat · SwiftLint 를 프로젝트 설정 파일(`.swiftformat` · `.swiftlint.yml`) 그대로 따른다. 검사 대상은 앱 소스(`source_dirs`)다. (검사: `swiftformat` · `swiftlint-error`)
- 설정에서 규칙을 끄거나 `// swiftlint:disable` · `// swiftformat:disable` 을 넣으려면 이유를 적고 사용자 승인을 받는다.
- 생성 파일(`*.generated.swift` · `Generated/`)은 직접 고치지 않는다. 생성 도구의 입력을 고친다.

## 설정 값

- 타임아웃 · 재시도 횟수 · 크기 제한 같은 고정 설정 값은 상수 한 곳(예: `enum NetworkConstants { static let timeout: TimeInterval = 30 }`)에 두고, 코드 · 테스트가 같은 상수를 쓴다. 코드에 `.seconds(5)` · `timeoutInterval = 30` 같은 값을 직접 넣지 않는다. (검사: `config-literal`, `config.json` `config_literals.enabled` 로 켠다)

## 로깅 · 오류

- `print` · `debugPrint` · `dump` · `NSLog` 를 쓰지 않는다. `OSLog` 의 `Logger` 를 쓴다 — 파일 단위 `private let logger = Logger(subsystem: <번들 ID>, category: "<기능>")`. (검사: `logging`)
- 토큰 · 비밀번호 · Authorization 헤더 · 쿠키 · 개인정보를 로그 · 오류 메시지 · 분석 이벤트에 넣지 않는다. 있음/없음 · 길이 같은 상태만 남긴다. 값이 꼭 필요하면 `privacy: .private` 로 가린다. (검사: `sensitive-log`)
- 오류를 삼키지 않는다 (`try?` 로 버리기 · 빈 `catch {}` 금지). 처리하지 못하면 로그를 남기고 던지거나, 화면이 보여 줄 오류 상태로 바꾼다. 앱 오류는 프로젝트의 오류 타입으로 바꿔 올린다 — 화면이 `URLError` · `DecodingError` 를 직접 다루지 않게.

## 언어

- 강제 언래핑(`!`) · `try!` · `as!` 는 바로 위에서 보장될 때만 (예: 리터럴 URL). 그 외에는 `guard let` · `if let` · 기본값.
- 모델은 값 타입(`struct` · `enum`)과 `let` 을 기본으로 한다. 참조 타입이 필요하면 `final class`.
- 접근 수준을 좁게: 파일 밖에서 쓰지 않으면 `private`. 테스트를 위해 공개 범위를 넓히지 않는다 (`@testable import` 를 쓴다).
- JSON 은 `Codable` 로 경계(데이터 계층)에서 바로 타입으로 바꾼다. `[String: Any]` 를 계층 밖으로 내보내지 않는다.

## 동시성

- 새 비동기 코드는 `async`/`await` 로 쓴다. 완료 핸들러 · `DispatchQueue` 는 기존 API 를 감쌀 때만.
- UI 상태는 메인 액터에서 바꾼다 (`@MainActor` · 프로젝트 기본 격리). 화면 상태 객체는 `@MainActor` 로 둔다.
- 비구조적 `Task { }` 는 화면 수명과 묶는다 (SwiftUI `.task { }` 우선). 오래 걸리는 작업은 취소(`Task.checkCancellation` · `Task.isCancelled`)를 확인한다.
- 액터 경계를 넘는 타입은 `Sendable` 로 만든다. `@unchecked Sendable` · `nonisolated(unsafe)` 는 이유를 주석으로 남기고 사용자에게 알린다.

## 화면 (SwiftUI)

- `body` 에서 부수 효과(요청 · 저장 · 내비게이션 · 상태 변경)를 일으키지 않는다. 시작 작업은 `.task`, 이벤트는 액션 핸들러에서.
- 커지는 `body` 는 하위 `View` 타입으로 나눈다 (`some View` 를 돌려주는 메서드보다 우선).
- 색 · 글꼴 · 간격은 프로젝트 디자인 토큰을 쓴다. 하드코딩 색 · `.font(.system(size:))` 를 새로 만들지 않는다. 필요한 토큰이 없으면 **먼저 묻는다**.
- 사용자에게 보이는 문자열은 다국어 결정(`project.md`)을 따른다 (String Catalog `Localizable.xcstrings`).
- `#Preview` 는 파일 맨 끝에 둔다. 프리뷰에서 실제 네트워크 · 저장소를 쓰지 않는다 (가짜 구현을 주입).

## 의존성 · 비밀 값

- 패키지(SPM · CocoaPods) 추가 · 삭제 · 메이저 업그레이드는 사용자 승인 후에만 한다. 추가할 때는 유지 상태(최근 릴리스 · 이슈)와 이유를 함께 제안한다. 버전은 `Package.resolved` 를 커밋해 고정한다.
- 앱에 넣는 키는 공개된다고 가정한다. 서버 비밀 키를 앱에 넣지 않는다.
- 환경 값은 xcconfig(`Secrets.xcconfig` 등 → `Info.plist` → `Bundle.main`)로 넣고 실제 값 파일은 커밋하지 않는다. 예시는 `Secrets.example.xcconfig`. (검사: `secret-file`)
