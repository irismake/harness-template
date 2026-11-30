---
description: iOS 테스트 — XCTest · Swift Testing 구성 · 등록 · 가짜 객체 · TDD 실행 방법
paths:
  - "**/*Tests/**"
  - "**/*Tests.swift"
---

# 테스트 (iOS 팩)

## 구성

- 테스트 타깃 폴더(`<App>Tests/`)는 앱 폴더 구조를 그대로 따른다. 파일 이름은 `<대상>Tests.swift` (`App/Network/APIClient.swift` ↔ `AppTests/Network/APIClientTests.swift`).
- 테스트 프레임워크는 프로젝트 결정을 따른다 (Swift Testing `@Suite` · `@Test` · `#expect` 또는 XCTest). 한 파일에 섞지 않는다.
- 테스트는 **타입 안에** 둔다 (`@Suite struct …` · `final class …: XCTestCase`). 하네스는 파일의 스위트 이름으로 테스트를 골라 실행한다 — 최상위 `@Test func` · `#if` 안에서 들여쓴 스위트는 찾지 못해 `load_error` 가 된다.
- 앱 코드는 `@testable import <App>` 으로 쓴다. 테스트 때문에 접근 수준을 넓히지 않는다.
- **테스트 타깃이 폴더 동기화가 아니면** 새 테스트 파일은 `harness run register-test <경로>` 로 등록해야 컴파일된다. 등록하지 않으면 실행되지 않은 채 "통과" 로 보인다. (검사: `test-registration`)
- 공용 가짜 객체 · 픽스처는 `<App>Tests/Helpers/` (또는 프로젝트 규칙이 정한 위치)에 둔다. 스위트가 없는 보조 파일은 `harness test` 결과를 남기지 않는다 (RED 로 쓸 수 없다).
- UI 테스트(`<App>UITests/`)는 핵심 흐름만. 느리고 불안정하므로 CI 에서 돌릴지는 프로젝트가 정한다.

## 무엇을 테스트하나 (우선순위)

1. **단위**: 도메인 로직 · 화면 상태 객체(ViewModel 등) 전이 · 변환 · 저장소 매핑 · 오류 분기 · 디코딩.
2. **통합**: 네트워크 클라이언트 + `URLProtocol` 스텁 (요청 모양 · 오류 매핑 · 토큰 갱신).
3. 스냅샷 테스트는 기기 · OS 버전에 따라 결과가 달라진다. 쓰기로 결정한 경우에만 쓴다.

## 규칙

- 테스트에서 실제 네트워크 · 실제 키체인 · `UserDefaults.standard` · 현재 시간에 기대지 않는다. 프로토콜 + 가짜 구현, `URLProtocol` 스텁, 주입한 시계 · 저장소를 쓴다. 공유 상태를 건드렸으면 `tearDown` · `deinit` 에서 되돌린다.
- 한 테스트는 한 동작만. 이름은 동작을 설명한다 (`test_<조건>이면_<기대_결과>` · `@Test("<조건>이면 <기대 결과>")`).
- 비동기 테스트는 `async` 테스트로 쓴다. 고정 시간 `sleep` 으로 기다리지 않는다 (`confirmation` · `XCTestExpectation` · 주입한 시계).
- 실패하는 테스트를 지우거나 `.disabled` · `XCTSkip` 으로 통과시키지 않는다. 필요하면 이유를 적고 사용자에게 묻는다.
- **설정 값**(타임아웃 · 재시도 횟수 · 크기 제한 등)은 코드와 **같은 상수를 참조해** 비교한다 — 값을 테스트에 다시 적으면 한쪽만 바뀌어 어긋난다. (검사: `config-literal`, 켰을 때)
- **동작 결과**(변환 · 계산 · 파싱)의 기대값은 테스트에 **직접 적는다** — 구현의 상수 · 로직을 재사용하면 구현이 틀려도 같이 틀려 통과한다.

## 실행 (TDD)

- 관련 테스트만: `.harness/core/harness test <App>Tests/<경로>Tests.swift` (폴더도 된다). 시뮬레이터 · scheme 은 자동으로 고른다 (`config.json` `ios` 로 지정 가능). RED 는 **기대한 이유로** 실패하는지까지 확인한다.
- Swift 는 테스트 타깃 전체를 한 번에 컴파일한다. 다른 테스트 파일에 컴파일 오류가 있으면 대상 테스트도 `load_error` 가 된다 — 먼저 빌드 오류를 고친다.
- 전체 테스트(`harness test --all`)는 CI 가 한다. 사용자가 요청할 때만 로컬에서 실행한다.
- 테스트는 꼭 `harness test` 로 실행한다 (직접 `xcodebuild test` 는 TDD Guard 기록이 남지 않는다). CI 는 PR 의 새 테스트를 변경 전 코드에서 실행해 실패하는지 다시 확인한다.
