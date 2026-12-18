# Node · TypeScript 설계 선택지 카탈로그

`project-design` 스킬이 질문에 쓰는 선택지와, 고른 뒤 만들 규칙 · 설정이다.
**추천은 출발점일 뿐이다.** 앞 단계 답(규모 · 배포 환경 · 팀)에 따라 추천을 바꾸고, 바꾼 이유를 선택지 설명에 적는다.
패키지 버전은 적지 않는다 — 설치할 때 패키지 매니저로 최신 안정 버전을 받고, 유지 상태(최근 릴리스 · 주간 다운로드)를 확인해 보고한다.
기존 프로젝트면 **지금 쓰는 것을 먼저 추정해** "그대로 기록할까, 바꿀까" 로 묻는다 — 프레임워크 교체를 추천하지 않는다.

---

## A. 제품 범위

| 주제 | 선택지 | 메모 |
|---|---|---|
| 형태 | ① HTTP API 서버 ② 풀스택 웹(Next.js 등) ③ 워커 · 배치 · CLI ④ 라이브러리 | ④면 배포 · 환경 질문을 줄인다 |
| 클라이언트 | 모바일 앱 · 웹 프런트 · 다른 서버 · 공개 API | 응답 형식 · 버전 정책 질문에 쓴다 |
| 데이터 저장 | ① PostgreSQL(직접 · ORM) ② Supabase/Firebase 같은 BaaS ③ MySQL · MongoDB 등 ④ 없음 | ②면 권한 = RLS · 보안 규칙이라는 것을 `project.md` 에 적는다 |
| 인증 | ① 자체 JWT (액세스 · 리프레시) ② 소셜 로그인(Apple · Google …) + 자체 토큰 ③ BaaS 인증 ④ 없음 | ①②면 토큰 저장 · 회전 · 만료 응답 코드를 정한다 |
| 배포 | Railway · Fly · Render · Vercel · AWS(ECS · Lambda) · 직접 서버 | Dockerfile 여부 · 실행 명령 · 리전 |

## B. 아키텍처

### B1. 프레임워크

| 선택지 | 언제 |
|---|---|
| **Express (기존이면 그대로) / Fastify (새 API 추천)** | 일반 REST API. Fastify 는 스키마 검증 · 성능 · 타입 지원이 기본 |
| Hono | 엣지 · 서버리스 · 여러 런타임(Node · Bun · Workers) |
| NestJS | 큰 팀 · 모듈 · DI 를 프레임워크로 강제하고 싶을 때 |
| Next.js Route Handlers | 웹과 API 를 한 앱에서 배포할 때 |

### B2. 폴더 구조 · 계층

| 선택지 | 언제 |
|---|---|
| **기능(도메인) 우선 + 계층 (추천)** | 도메인이 3개 이상 · 오래 유지할 서버 |
| 계층 우선 (`routes/ · services/ · repositories/`) | 도메인이 적고 공유 로직이 많을 때 |
| 프레임워크 기본 구조 그대로 (예: Next `app/` 라우트 + `lib/`) | 기존 프로젝트 · 작은 서버 |

기능 우선 + 계층
```
src/
  server.ts · app.ts             시작 · 앱 구성(미들웨어 · 라우트 등록 · 오류 처리)
  config/                        환경변수 읽기 · 검증 (한 곳)
  lib/                           여러 기능이 쓰는 것: db · logger · errors · auth · http
  modules/<기능>/
    <기능>.routes.ts             요청 파싱 · 검증 · 응답 — 비즈니스 로직 없음
    <기능>.service.ts            비즈니스 로직 — HTTP(req · res)를 모른다
    <기능>.repository.ts         DB 접근 — 행을 도메인 타입으로 바꿔 내보낸다
    <기능>.schema.ts             입력 · 출력 스키마
```
config `layers` (결정적 검사):
```json
[
  {"files": "src/modules/**/*.service.ts", "forbid": ["express", "fastify", "next/server", ".routes"],
   "message": "service 는 HTTP 프레임워크 · 라우트를 모른다", "rule": ".harness/rules/architecture.md"},
  {"files": "src/modules/**/*.routes.ts", "forbid": [".repository", "/db"],
   "message": "routes 는 DB · repository 를 직접 부르지 않는다 (service 를 거친다)", "rule": ".harness/rules/architecture.md"},
  {"files": "src/lib/**", "forbid": ["/modules/"],
   "message": "lib 는 특정 기능을 참조하지 않는다", "rule": ".harness/rules/architecture.md"}
]
```
(DB 클라이언트 패키지 — 예: `@supabase/supabase-js` · `pg` · `@prisma/client` — 를 routes 금지 목록에 더한다)

프레임워크 기본 구조(예: Next `src/app/**/route.ts` + `src/lib/`): route 파일은 파싱 · 권한 · 응답만, 로직은 `src/lib/<영역>.ts`. layers 예: `{"files": "src/lib/**", "forbid": ["next/server"], "message": "lib 는 요청 · 응답 객체를 모른다"}` (이미 섞여 있으면 새 코드부터 적용한다고 적는다).

### B3. 입력 검증 · 응답 형식

| 주제 | 선택지 |
|---|---|
| 검증 | **zod (추천)** · valibot · 프레임워크 스키마(Fastify JSON Schema · class-validator) · 직접 |
| 응답 형식 | **공통 응답 헬퍼 한 곳 (`{ data }` / `{ error: { code, message } }`) (추천)** · 프레임워크 기본 |
| API 문서 | **스키마에서 생성 (zod-to-openapi · Fastify swagger) (추천)** · 주석(swagger-jsdoc) · 수동 문서 |

규칙: 검증 실패는 400, 인증 없음 · 만료는 401, 권한 없음은 403, 없음은 404 — 프로젝트가 정한 코드 표를 `architecture.md` 에 적는다. 오류 코드 문자열은 상수 한 곳.

### B4. 데이터 접근

| 선택지 | 메모 |
|---|---|
| **기존 클라이언트 그대로 (Supabase SDK · pg 등)** | 기존 프로젝트 |
| Drizzle (새 프로젝트 추천) | SQL 에 가까운 타입 안전 쿼리 · 마이그레이션 |
| Prisma | 스키마 우선 · 생태계 |
| Kysely · pg 직접 | SQL 을 직접 다루고 싶을 때 |

규칙: DB 호출은 repository(또는 `lib/<영역>.ts`) 안에만. 목록 조회는 페이지네이션 필수 (BaaS · PostgREST 는 기본 행 제한이 있다 — 조용히 잘리는지 확인). 여러 쓰기는 트랜잭션 · RPC 로 묶는다.

## C. 운영

| 주제 | 선택지 |
|---|---|
| 로깅 | **pino 래퍼 `lib/logger.ts` (추천: JSON · 레벨 · 요청 id)** · console.warn/error 만 (작은 서버 — `node.console` 기본 그대로) · winston |
| 환경변수 | **시작할 때 zod 로 검증하는 `config/env.ts` 한 곳 (추천)** · dotenv + 직접 읽기 |
| 오류 추적 | Sentry · 없음 (배포 환경 · 예산에 따라 따로 묻는다) |
| 백그라운드 작업 | 없음 · 프로세스 안 큐 · 외부 큐(BullMQ · SQS) · 크론(플랫폼 스케줄러) |

## D. 개발 방식

| 주제 | 선택지 | config · 규칙 |
|---|---|---|
| 브랜치 | **`main` 하나 — 기능 브랜치 → PR → Squash (추천: 1~3인)** · `dev` + `main` (dev 에서 개발, 출시 때 main 으로 승격) | `base_branch` · `protected_branches`, CI `push.branches` |
| Node 버전 | **`.nvmrc` 로 고정 (추천)** · 시스템 Node | CI 가 같은 버전을 쓴다 |
| 패키지 매니저 | **기존 lock 파일 그대로** · 새 프로젝트는 npm 또는 pnpm | 팩 명령이 lock 파일로 고른다 |
| 테스트 도구 | **vitest (추천: TS 설정 없이 바로)** · jest · node:test(+ tsx) | dev 의존성, `harness test` 가 package.json 으로 고른다 |
| 테스트 정책 | **service · 검증 · 권한 · 변환은 TDD 필수, 라우트는 핵심 흐름 (추천)** · 로직만 · 라우트까지 전부 | `architecture.md` · 팩 `testing.md` |
| TDD Guard (강제) | **켬 — TDD 필수 범위의 코드는 실패하는 테스트를 실행한 뒤에만 고칠 수 있다 (추천)** · 끔 — 절차 안내만 | `config.json` `tdd` (아래) |
| 포맷 · 린트 | **prettier + eslint(typescript-eslint) (추천)** · biome · 기존 설정 그대로 · 없음(tsc 만) | 설정 파일 · CI |
| CI 범위 | **하네스 검사 + 포맷 · 린트 · 타입 · 테스트 (추천)** · + Docker 빌드 확인 · 배포 자동화는 나중에 따로 | `.github/workflows/ci.yml` |

TDD Guard 를 켜면 `config.json` 에 테스트 정책의 "TDD 필수" 범위를 경로로 쓴다. 라우트 연결 · 설정 · 문서는 넣지 않는다.

```json
"tdd": {
  "enabled": true,
  "paths": ["src/modules/**/*.service.ts", "src/modules/**/*.schema.ts", "src/lib/auth/**"]
}
```
(기존 구조면 실제 로직 폴더 — 예: `src/lib/**` — 를 고르고, 아직 테스트가 없으면 "새로 고치는 파일부터" 적용된다고 알린다)

---

## 만드는 파일 (선택 → 산출물)

| 산출물 | 내용 |
|---|---|
| `.harness/decisions/0001-initial-design.md` | 모든 주제의 선택 · 고려한 대안 · 이유 (`decisions/README.md` 형식) |
| `.harness/rules/project.md` | 개요 · 도메인 용어 · 핵심 결정 요약 · 배포 · 브랜치 · 기능 목록 (60줄 이내, 항상 로드) |
| `.harness/rules/architecture.md` | `paths: ["src/**"]` — 폴더 구조 · 계층 · 의존 방향 · 응답 · 오류 코드 · 검증 · 로깅 (위 "규칙" 중 고른 것만) |
| `.harness/rules/data.md` | `paths:` 데이터 폴더 — DB 접근 · 페이지네이션 · 트랜잭션 · 권한 정책 · 마이그레이션 (DB 가 있을 때만) |
| `.harness/config.json` | `design_done: true` · `base_branch` · `protected_branches` · `source_dirs` · `layers` · `risk_areas`(인증 · 결제 · DB 폴더) · `tdd` · `node` |
| 골격 (새 프로젝트만) | `config.json`(`tdd` 포함)을 먼저 쓴 뒤 `package.json` · `tsconfig.json`(strict) · 린트 설정 · 패키지 → 시작 코드 · 환경 설정 · 로거 · 오류 처리 · 헬스 체크 라우트 → 스모크 테스트. TDD Guard 대상 경로의 코드는 만들지 않고 첫 기능에서 테스트부터 만든다 |
