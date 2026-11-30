# iOS 설계 선택지 카탈로그

`project-design` 스킬이 질문에 쓰는 선택지와, 고른 뒤 만들 규칙 · 설정이다.
**추천은 출발점일 뿐이다.** 앞 단계 답(백엔드 · 규모 · 오프라인 · 팀 경험)에 따라 추천을 바꾸고, 바꾼 이유를 선택지 설명에 적는다.
패키지 버전은 적지 않는다 — 추가할 때 최신 안정 버전을 받고 유지 상태(최근 릴리스 · 이슈)를 확인해 보고한다. 패키지는 **꼭 필요할 때만** — 표준 프레임워크로 되는 것은 표준을 추천한다.

---

## A. 제품 범위

| 주제 | 선택지 | 메모 |
|---|---|---|
| 기기 | **iPhone (추천)** · iPhone + iPad · + Mac(Designed for iPad · Catalyst) | 골격은 iPhone. iPad 를 고르면 `TARGETED_DEVICE_FAMILY = "1,2"` |
| 최소 iOS | **18.0 (추천: 대부분 기기 · 최신 SwiftUI · Observation)** · 17.0 (Observation · SwiftData 최소) · 26.0 | 낮출수록 쓸 수 있는 API 가 줄어든다 — 이유를 기록 |
| 백엔드 | ① 자체 REST/GraphQL 서버 ② Firebase ③ Supabase ④ CloudKit ⑤ 없음 (기기 안에서만) | ②③④이면 네트워크 클라이언트 질문을 줄인다 |
| 로그인 | ① 없음 ② 이메일 · 비밀번호 ③ 소셜(Apple · Google · Kakao …) ④ 백엔드 SDK 인증 | 소셜 로그인을 넣으면 **Sign in with Apple 이 필요할 수 있다**(App Store 심사 지침)고 알린다 |
| 오프라인 | ① 온라인 전용 ② 최근 데이터 캐시 ③ 오프라인 우선(동기화) | ③이면 SwiftData · GRDB 추천 |

## B. 아키텍처

### B1. UI 프레임워크

| 선택지 | 언제 |
|---|---|
| **SwiftUI (추천)** | 새 앱 대부분 |
| SwiftUI + 일부 UIKit (`UIViewRepresentable`) | 카메라 · 지도 · 복잡한 텍스트 편집 등 SwiftUI 로 부족한 화면이 있을 때 |
| UIKit | 팀이 UIKit 중심 · 세밀한 제어가 핵심일 때 |

### B2. 상태 · 화면 구조

| 선택지 | 언제 | 메모 |
|---|---|---|
| **MVVM — `@Observable` ViewModel (추천)** | 대부분. 화면 로직을 테스트하기 쉽다 | 표준만 사용 |
| MV (View + 모델 · 서비스, ViewModel 없음) | 작은 앱 · 화면 로직이 단순할 때 | 로직은 서비스 · 모델에, 테스트는 그쪽에 |
| TCA (The Composable Architecture) | 상태 흐름을 엄격히 남기고 싶을 때 · 팀이 익숙할 때 | 패키지 `swift-composable-architecture` · 학습 비용 큼 |

규칙에 쓸 것
- MVVM: 화면마다 `@MainActor @Observable final class <화면>ViewModel`. View 는 `@State private var viewModel` 로 소유하거나 주입받는다. ViewModel 은 SwiftUI 를 import 하지 않는다. 화면 상태는 `enum` (`idle · loading · loaded(…) · failed(…)`) 하나로 그린다. 비동기 시작은 View 의 `.task { await viewModel.load() }`. 의존성(저장소)은 생성자로 주입받는다 (프로토콜).
- MV: View 는 `@Environment` 로 서비스를 받는다. 로직은 서비스 · 모델에 두고 View 에는 그리기 · 이벤트 전달만.
- TCA: 기능마다 `@Reducer`, 부수 효과는 `Effect` 와 `@Dependency`. 테스트는 `TestStore`.

### B3. 폴더 구조 · 계층

| 선택지 | 언제 |
|---|---|
| **계층 우선 — Presentation · Domain · Data (추천)** | 기능이 여러 개 · 오래 유지할 앱 · 서버 연동 |
| 기능 우선 — `Features/<기능>/{View,ViewModel,…}` + `Core/` | 기능 간 공유가 적고 기능 단위로 나눠 일할 때 |
| 단순 (계층 없음) | 프로토타입 · 해커톤 |

계층 우선
```
<App>/
  <App>App.swift              앱 시작 · 의존성 조립(DIContainer 등)
  Presentation/<화면>/          View · ViewModel · 화면 전용 컴포넌트
  Domain/                      Entity · Repository 프로토콜 · (필요하면) UseCase — UI · 네트워크를 모른다
  Data/                        DTO · API 클라이언트 · Repository 구현 · 로컬 저장 — DTO 는 여기서 Entity 로 바꿔 내보낸다
  Common/                      로깅 · 오류 · 디자인 토큰 · 확장 · 상수
<App>Tests/ 는 <App>/ 구조를 그대로
```
config `layers` (결정적 검사 — Swift 는 모듈 import 만 보이므로 프레임워크 · 패키지 import 를 막는다):
```json
[
  {"files": "<App>/Domain/**", "forbid": ["SwiftUI", "UIKit", "Alamofire", "SwiftData"],
   "message": "Domain 은 UI · 네트워크 · 저장 프레임워크를 모른다", "rule": ".harness/rules/architecture.md"},
  {"files": "<App>/Presentation/**", "forbid": ["Alamofire"],
   "message": "Presentation 은 네트워크 클라이언트를 직접 쓰지 않는다 (Repository 를 거친다)", "rule": ".harness/rules/architecture.md"}
]
```
같은 모듈 안의 타입 참조(예: Presentation 이 DTO 를 직접 씀)는 import 로 보이지 않는다 — 필요하면 `feedback` 스킬로 프로젝트 검사(`.harness/checks.py`)를 추가한다 (예: Presentation 에서 `\w+DTO\b` 금지).
계층을 컴파일러로 강제하려면 로컬 Swift Package(`Packages/Domain` …)로 나눈다 — 설정이 무거워서 기본으로 추천하지 않는다.

유스케이스 계층은 기본으로 만들지 않는다 — 여러 저장소를 조합하거나 규칙이 복잡한 로직만 `Domain/UseCase/` 에 둔다 (빈 전달 클래스 금지).

### B4. 내비게이션

| 선택지 | 메모 |
|---|---|
| **`NavigationStack` + 경로 enum 라우터 (추천)** | `enum Route: Hashable` · `NavigationPath`. 딥링크 · 푸시 알림 이동을 한 곳에서 |
| 화면마다 `NavigationLink(value:)` 직접 | 화면 3~4개짜리 |
| Coordinator (UIKit) | UIKit 앱 |

규칙: 경로 · 라우터는 `Presentation/Routing/` 한 곳. 화면 간 전달은 id 같은 작은 값만. 탭은 `TabView`, 탭마다 `NavigationStack`.

### B5. 의존성 주입

**생성자 주입 + 앱 시작점의 조립 객체(`DIContainer`) (추천)** · SwiftUI `@Environment` 로 서비스 전달 · 라이브러리(Factory · swift-dependencies) — 라이브러리는 TCA 를 고른 경우 swift-dependencies.
테스트 · 프리뷰는 가짜 구현(`Test<이름>Repository` 등)을 주입한다.

## C. 데이터 · 인프라

### C1. 네트워크 (백엔드가 ① 자체 서버일 때)

| 선택지 | 메모 |
|---|---|
| **URLSession + async/await 자체 클라이언트 (추천)** | 패키지 없음. 인증 헤더 · 토큰 갱신 · 오류 매핑을 직접 (`Data/Common/Network/`) |
| Alamofire | 인터셉터 · 재시도 · 업로드가 많을 때 |
| OpenAPI 생성 (swift-openapi-generator) | 서버가 OpenAPI 스펙을 주고 API 가 많을 때 |

규칙: 클라이언트는 하나 (기본 URL · 타임아웃 · 인증). 오류는 데이터 계층에서 앱 오류 타입으로 바꿔 올린다. 토큰 갱신 동시 요청은 한 번만 갱신(actor · 대기열). 요청 · 응답 로그에 `Authorization` · 쿠키 · 토큰을 남기지 않는다. DTO 는 서버 스펙과 같게, Entity 는 앱이 쓰는 필드만. 네트워크 · 토큰 폴더는 위험 영역(`risk_areas`).

Firebase / Supabase / CloudKit: SDK 호출은 `Data/` 안에만. 보안 규칙(Firestore Rules · RLS)이 실제 권한이라는 것을 `project.md` 에 적는다.

### C2. 로컬 저장

| 선택지 | 메모 |
|---|---|
| **UserDefaults(설정 값) + Keychain(토큰 · 비밀 값) (추천)** | 토큰은 반드시 Keychain (`Security` 프레임워크 래퍼를 `Data/Common/` 에) |
| + SwiftData | 관계형 데이터 · 오프라인 (iOS 17+) |
| + GRDB | SQL 이 필요하거나 SwiftData 로 부족할 때 |
| + Core Data | 기존 Core Data 앱 · iOS 16 이하 지원 |

### C3. 다국어 · 디자인

| 주제 | 선택지 |
|---|---|
| 다국어 | **한국어만 + String Catalog(`Localizable.xcstrings`) 준비 (추천: 나중에 언어 추가)** · 처음부터 다국어 · 하드코딩 허용(프로토타입) |
| 디자인 | **시스템 컴포넌트 + 프로젝트 토큰 (`Common/DesignSystem/` — 색 · 글꼴 · 간격) (추천)** · 디자인 시스템(Figma 등) 있음 → 토큰을 옮겨 온다 |

### C4. 환경 분리

| 선택지 | 메모 |
|---|---|
| **빌드 구성 Debug · Release + xcconfig (`Config/Debug.xcconfig` · `Release.xcconfig` → `Info.plist` → `Bundle.main`) (추천)** | 비밀 값은 `Config/Secrets.xcconfig`(커밋 안 함, `#include?`) · 예시 `Secrets.example.xcconfig` |
| + Staging 구성 · scheme | 서버 환경이 셋일 때 |
| + 환경별 번들 ID · 아이콘 | 한 기기에 dev · prod 동시 설치 |
| 하나만 | 프로토타입 |

### C5. 로깅 · 크래시

**OSLog `Logger` (파일 단위, category = 기능) (추천)** · 크래시 수집: Firebase Crashlytics · Sentry 는 백엔드 · 예산에 따라 따로 묻는다.

## D. 개발 방식

| 주제 | 선택지 | config · 규칙 |
|---|---|---|
| 브랜치 | **`main` 하나 — 기능 브랜치 → PR → Squash (추천: 1~3인)** · `dev` + `main` · `dev` + `staging` + `main` | `base_branch` · `protected_branches`, CI `push.branches` |
| Swift 언어 모드 | **Swift 5 + 기본 격리 MainActor + Approachable Concurrency (추천: Xcode 26 새 프로젝트 기본)** · Swift 6 (엄격한 동시성 — 데이터 경합을 컴파일 오류로) | `new_app.py --swift 5|6` |
| Xcode 버전 | **`.xcode-version` 에 고정 (추천)** · 러너 기본 | CI 가 그 버전을 고른다 |
| 테스트 프레임워크 | **Swift Testing (추천: `@Test` · `#expect` · 인자 테스트)** · XCTest (기존 코드 · UI 테스트는 XCTest) | `new_app.py --tests swift-testing|xctest` |
| 테스트 정책 | **Domain · ViewModel · Data 변환은 TDD 필수, 화면은 상태별 ViewModel 테스트로 (추천)** · 로직만 · + 스냅샷 | `architecture.md` · 팩 `testing.md` |
| TDD Guard (강제) | **켬 — TDD 필수 범위의 기능 코드는 실패하는 테스트를 실행한 뒤에만 고칠 수 있다 (추천)** · 끔 — 절차 안내만 | `config.json` `tdd` (아래) |
| 가짜 객체 | **프로토콜 + 직접 만든 가짜 구현 (추천: 도구 없음)** · 매크로 기반 목 라이브러리 | dev 의존성 |
| 포맷 · 린트 | **SwiftFormat + SwiftLint (팩 템플릿 설정) (추천)** · SwiftLint 만 · 없음 | 루트 `.swiftformat` · `.swiftlint.yml` |
| 설정 값 리터럴 검사 | **켬 (추천)** · 끔 | `"config_literals": {"enabled": true}` |
| CI 범위 | **하네스 검사 + 포맷 · 린트 · 테스트 (추천)** · + Release 빌드 확인 · + 배포(TestFlight) 자동화는 나중에 따로 | `.github/workflows/ci.yml` |

TDD Guard 를 켜면 `config.json` 에 테스트 정책의 "TDD 필수" 범위를 경로로 쓴다. View · 디자인 토큰 · 문구는 넣지 않는다.

```json
"tdd": {
  "enabled": true,
  "paths": ["<App>/Domain/**", "<App>/Data/**", "<App>/Presentation/**/*ViewModel.swift"]
}
```
(구조 선택에 맞춰 `*ViewModel.swift` · `*Feature.swift`(TCA) · `*Store.swift` 를 고른다. 인증 · 결제 폴더가 있으면 더한다)

---

## 만드는 파일 (선택 → 산출물)

| 산출물 | 내용 |
|---|---|
| `.harness/decisions/0001-initial-design.md` | 모든 주제의 선택 · 고려한 대안 · 이유 (`decisions/README.md` 형식) |
| `.harness/rules/project.md` | 개요 · 도메인 용어 · 핵심 결정 요약 · 브랜치 · 기능 목록 (60줄 이내, 항상 로드) |
| `.harness/rules/architecture.md` | `paths: ["<App>/**"]` — 폴더 구조 · 계층 · 의존 방향 · 상태 · 내비게이션 · DI · 오류 처리 (위 "규칙에 쓸 것" 중 고른 것만) |
| `.harness/rules/data.md` | `paths:` 데이터 폴더 (예: `<App>/Data/**`) — 네트워크 · DTO/Entity · 저장소 · 토큰 저장 (백엔드 · 저장소가 있을 때만) |
| `.harness/config.json` | `design_done: true` · `source_dirs` · `test_dirs` · `base_branch` · `protected_branches` · `layers` · `risk_areas` · `tdd` · (필요하면) `ios` |
| 앱 골격 | `config.json` 을 먼저 쓴 뒤 `new_app.py` → `.swiftformat` · `.swiftlint.yml` → 폴더 구조 · 앱 시작 · 라우터 · 디자인 토큰 · 로거 · 오류 타입 → 스모크 테스트. TDD Guard 대상 경로(네트워크 클라이언트 · 저장소 · ViewModel)의 코드는 만들지 않고 첫 기능에서 테스트부터 만든다 |
