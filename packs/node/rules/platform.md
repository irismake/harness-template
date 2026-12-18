---
description: 배포 · 인프라 · DB 스키마 — Dockerfile · CI/CD · 마이그레이션 · SQL · 의존성 파일 (위험 영역, L 경로)
paths:
  - "Dockerfile*"
  - "docker-compose*.yml"
  - ".github/**"
  - "**/migrations/**"
  - "**/*.sql"
  - "package.json"
---

# 배포 · 인프라 (Node 팩)

이 파일의 대상은 모두 **위험 영역**이다 (`core.md` 작업 경로 L). 바꾸기 전에 계획을 공유하고 승인을 받는다.

## DB 스키마 · 마이그레이션

- 스키마 변경은 마이그레이션 파일(또는 프로젝트가 정한 SQL 폴더)로 남긴다. 운영 DB 에 직접 적용하는 명령(`migrate deploy` · `db push` · `db reset`)은 사용자가 한다.
- 이미 적용된 마이그레이션 파일은 고치지 않는다. 새 파일을 더한다.
- 컬럼 삭제 · 이름 변경 · NOT NULL 추가는 배포 순서(코드 먼저 → 스키마, 또는 그 반대)와 기존 데이터 처리를 함께 제안한다.
- 행 수준 보안(RLS) · 권한 정책을 바꾸면 영향받는 테이블 · 역할을 보고한다.

## 배포 · 실행 환경

- Dockerfile · 실행 스크립트(`start`) · 포트 · Node 버전을 바꾸면 배포 환경(`project.md`)에서 무엇이 달라지는지 함께 적는다.
- 배포 · 운영 환경변수 변경은 사용자가 한다. 새 환경변수가 필요하면 `.env.example` 에 키를 더하고 보고한다.

## CI/CD (`.github/`)

- `.github/workflows/ci.yml` 의 하네스 검사(`Harness` job)를 끄거나 건너뛰게 바꾸지 않는다. 서브모듈 checkout(`submodules: true`)을 빼지 않는다.
- 배포 워크플로는 사용자가 실행하거나 사용자가 승인한 트리거로만 돈다. 에이전트가 실행하지 않는다.
- 워크플로에서 Secret 을 출력하지 않는다 (`echo $SECRET` 금지).
