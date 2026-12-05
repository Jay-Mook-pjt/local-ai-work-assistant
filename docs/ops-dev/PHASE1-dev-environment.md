# 운영·개발 환경 분리 PHASE 1 — 개발 환경 구축

> 2026-12-05. 승인된 결정은 D1-a(별도 PostgreSQL), D2(운영 백업), D3-a(운영 현행 유지), D5-a(Ollama 운영 규칙), D6-a(쿠키 이름 설정)입니다.
> 운영 코드 · 설정 · 서비스는 바꾸거나 재시작하지 않았습니다. 운영 폴더에 생긴 것은 백업 파일 2개뿐입니다. 변경은 모두 `develop` 브랜치에 있고 **커밋하지 않았습니다**.

## 1. 운영 백업 (D2)

| 항목 | 결과 |
|---|---|
| DB | `database/backups/lawa-manual-20261205-202416.dump`. 관리 화면 '지금 백업'과 같은 함수이고 `-manual-`이라 자동 정리되지 않습니다. `pg_restore --list`로 테이블 데이터 65개를 확인했습니다 |
| 파일 | `database/backups/storage-manual-20261205-202417/`. `storage/` 전체를 APFS 복제했고(91MB, 파일 10개), `diff -r`로 원본과 같음을 확인했습니다 |

## 2. 구성 (만든 것)

| 항목 | 운영 (변경 없음) | 개발 |
|---|---|---|
| 폴더 · 브랜치 | `~/Desktop/local-ai-work-assistant` · `main` `011ce7a` | `~/Desktop/lawa-dev` (git worktree) · `develop` |
| 설정 | `.env` | `.env.dev`(Git 제외, 권한 600). 원본은 `.env.dev.example` |
| 웹 · API | 0.0.0.0:3000 · 127.0.0.1:8000 | **127.0.0.1:3001** · 127.0.0.1:8001 |
| DB | Homebrew PostgreSQL 5432 / `lawa` | **별도 인스턴스 127.0.0.1:5433** (`lawa-dev/database/pg17`), DB `lawa_dev` · 테스트용 `lawa_dev_test` |
| DB 계정 | `lawa` | `lawa_dev`(슈퍼유저 아님, 운영 `lawa`처럼 DB 생성 가능. 개발 인스턴스 안에서만). 관리 계정 `lawa_dev_admin`. 둘 다 비밀번호 방식이고, 비밀번호는 `database/secrets/`(700)에 있습니다 |
| 파일 · 로그 · 백업 | 운영 폴더 안 | `lawa-dev/storage` · `logs` · `database/backups` |
| 모델 | `models/` | 운영 `models/`를 절대 경로로 읽기만 함 |
| Python · Node | 기존 | `.venv`는 운영 `wheelhouse`로 오프라인 설치, `node_modules`는 APFS 복제 |
| Worker | 운영 pid 9849 | `lawa-dev/logs/run/worker.pid` |
| 쿠키 | `lawa_session` | `lawa_dev_session` |
| 메일 | 운영 설정 그대로 | SMTP 비움. 값이 있으면 시작 거부 |
| Ollama | 공유 | 공유. `LLM_UNLOAD_AFTER_JOB=false`(운영 모델을 내리지 않음) |
| 화면 | 표시 없음 | 상단 가운데 "개발 환경 · v1.0.0 · 커밋(+수정)". 운영 백엔드에 붙으면 빨간 "경고: 운영 백엔드에 연결됨" |

**운영 DB에서 개발 계정은 거부됩니다:** `lawa_dev`로 5432에 접속하면 `password authentication failed`가 나옵니다(계정이 없음). 개발 인스턴스는 처음부터 비밀번호 방식이라, 운영의 `local trust` 같은 구멍이 없습니다.

## 3. 개발 명령

```bash
cd ~/Desktop/lawa-dev
scripts/dev/start-dev.sh          # 가드 → 개발 DB 시작 → 백엔드(--reload) · Worker · 프런트(next dev)
scripts/dev/stop-dev.sh           # 개발 앱 중지 (--with-db: 개발 DB도 중지)
scripts/dev/pg.sh status          # 개발 DB 상태 (운영 DB는 건드리지 않음)
scripts/dev/guard.sh              # 설정 점검만
PROD_ROOT=~/Desktop/local-ai-work-assistant scripts/dev/setup.sh   # 처음 준비 (단계마다 이미 됐으면 건너뜀)
```

개발 테스트 계정은 `devadmin`입니다. 비밀번호는 `database/secrets/dev-admin.txt`에 있습니다(Git 제외).

## 4. 운영 데이터 연결을 막는 장치

1. **설정을 읽는 순간 검사** — `app/ops/env_guard.py`, `config.get_settings()`.
   - `APP_ENV=dev`일 때만 동작합니다. 백엔드 · Worker · 백업 등 설정을 읽는 모든 프로세스가 DB 연결 · 구조 변경(`init_db`) · 폴더 생성 · 로그 기록보다 먼저 멈춥니다.
   - 검사 항목:
     - 운영 DB 포트(5432)나 이름(`lawa`)
     - 개발 폴더 밖의 SQLite
     - 개발 폴더 밖이나 운영 폴더 안의 저장 · 로그 · 백업 경로
     - 백엔드 포트 8000
     - 쿠키 `lawa_session`
     - SMTP 값
     - `PROD_ROOT`가 비었거나 운영 폴더 자체에서 실행
   - 오류 메시지에 비밀번호는 넣지 않습니다.
2. **셸 쪽 검사** — `scripts/dev/guard.sh`.
   - 포트 3000 · 8000, 프런트엔드 → 백엔드 주소(:8000), 쿠키 이름을 확인합니다.
   - **셸에 남은 `DATABASE_URL`**(`.env.dev`보다 우선)도 확인합니다.
   - 문제가 없으면 위의 Python 검사를 이어서 실행합니다.
3. **테스트 보호** — `tests/conftest.py`. 테스트는 매번 모든 테이블을 지우므로 `TEST_DATABASE_URL`이 `lawa`이면 시작하지 않습니다(이전부터 있던 위험).
4. **보조 장치** — 화면 배지(연결된 백엔드의 환경을 직접 확인), 별도 쿠키, 127.0.0.1 바인딩.

## 5. 코드 변경 (`develop`)

| 파일 | 내용 | 운영 기본 동작 |
|---|---|---|
| `backend/app/ops/env_guard.py` (신규) | 위 검사, `python -m app.ops.env_guard` | `APP_ENV=dev`가 아니면 아무것도 안 함 |
| `backend/app/config.py` | `prod_root`, `session_cookie_name`(기본 `lawa_session`), `get_settings()`에서 가드 실행 | 같음 |
| `backend/app/core/auth.py` · `core/security.py` · `api/auth.py` | 쿠키 이름을 설정에서 읽음(`cookie_name()`) | 같은 이름 |
| `backend/app/version.py` (신규) · `api/health.py` · `schemas/health.py` · `VERSION`(1.0.0) | health에 `version` · `commit` · `dirty` 추가(git, 없으면 `RELEASE_COMMIT` 파일) | 필드만 추가 |
| `frontend/src/proxy.ts` | 로그인 쿠키 이름을 `SESSION_COOKIE_NAME`에서 읽음 | 기본값 같음 |
| `frontend/src/components/layout/EnvBadge.tsx` · `lib/envLabel.ts` (+테스트) · `app/layout.tsx` · `types/health.ts` | 개발 배지 | `NEXT_PUBLIC_APP_ENV`가 없으면 아무것도 그리지 않음 |
| `scripts/_common.sh` | `.env`의 `FRONTEND_HOST`를 읽음 | 기본값 `0.0.0.0` 그대로 |
| `scripts/dev/*.sh` (신규) · `.env.dev.example` · `.gitignore`(예시 파일 포함) | 개발 준비 · 시작 · 중지 · 가드 · DB | — |
| `backend/tests/conftest.py` · `tests/test_ops_env_guard.py` (신규, 20개) | 가드 각 경로 · 비밀번호 비노출 · 운영 프로필은 검사 안 함 · `get_settings` 단계 차단 · 쿠키 이름 · health 버전 · 릴리스 커밋 파일 | — |

운영에는 아무것도 반영되지 않았습니다. 운영 폴더는 `main` 체크아웃 그대로이고, 이 변경은 PHASE 2 릴리스 후보에 포함됩니다.

## 6. 검증

| 항목 | 결과 |
|---|---|
| 백엔드 전체 (SQLite) | **768 통과**, 7 건너뜀(PostgreSQL 전용) — 기존 748 + 이번 20 |
| 백엔드 전체 (**개발 PostgreSQL** `lawa_dev_test`) | 첫 실행 769 통과 · 4건 실패: 복원 미리보기와 DB 이전 · 동시 시작 테스트가 임시 DB를 만드는데 `lawa_dev`에 DB 생성 권한이 없었음. 운영 `lawa`와 같게 **개발 인스턴스에서만** `CREATEDB`를 주고(setup.sh에도 반영) 해당 4개 파일 39개를 다시 돌려 모두 통과. 임시 DB는 남지 않음. 이제 운영 인스턴스에 임시 DB를 만들지 않습니다 |
| 프런트엔드 | 191 통과, 타입 · 린트 · 디자인 토큰 검사 |
| **동시 실행** | 운영 :3000 · 개발 :3001을 같은 브라우저에서 동시에 엶. 개발에는 배지("개발 환경 · v1.0.0 · 011ce7a+수정"), 운영 화면에는 배지 없음 |
| **개발 데이터가 운영에 안 나타남** | 개발에서 가상 프로젝트, 합성 회의(macOS 음성 16초) 업로드 → 개발 Worker 분석 완료(STT 5.8초 · 화자 분리 24.9초 · LLM 27.6초), 업무 2건, 채팅 답변(근거 2건, 6초). **운영 DB 건수 10종 + 운영 파일 수가 전후 모두 같음**(회의 1 · 작업 1 · 업무 10 · 채팅 1/2 · 사용자 1 · 세션 3 · 프로젝트 1 · 감사 31 · 파일 10). 개발 작업은 개발 Worker(pid 27150)가 처리 |
| 로그인 쿠키 | 개발 로그인 응답의 쿠키는 `lawa_dev_session`뿐 |
| **개발 중지 후 운영** | 개발 3개 프로세스 중지 → :3001 · :8001 닫힘. 운영 화면 200 · API 200 · 프록시 200, 운영 프로세스(9848 · 9849 · 12418) 그대로 |
| 가드 거부 | ① 셸에 `DATABASE_URL`이 있으면 시작 안 함 ② 운영 DB · 운영 저장 경로 · 운영 쿠키를 넣은 설정으로 백엔드를 띄우면 `ProductionDataError`, ③ Worker도 같음. 운영 PostgreSQL 로그에 이때의 접속 시도가 없음(연결 전에 멈춤) |

## 7. 알려 둘 것

- **메모리:** 개발 분석의 LLM 단계에서 시스템 여유 메모리가 19%까지 내려갔습니다(같은 시각에 백엔드 테스트도 실행 중). 운영 회의 분석과 겹치면 부족할 수 있으므로, 운영 분석이나 시연 중에는 개발 AI 시험을 하지 않는다는 규칙(D5-a)이 필요합니다. 개발은 `LLM_UNLOAD_AFTER_JOB=false`라 모델이 `LLM_KEEP_ALIVE`(2분) 동안 남습니다.
- **배지 위치:** 상단 검색창 위에 일부 겹칩니다(클릭은 통과). 개발 화면에서만 보입니다.
- **개발 DB 자동 시작 안 함:** 재부팅 후에는 `start-dev.sh`가 개발 DB를 함께 띄웁니다(서비스 등록 안 함).
- **운영 쪽 미해결 사항(이번 범위 밖):**
  - 운영 Worker가 옛 코드로 돌고 있음
  - 정기 백업이 꺼져 있음
  - 운영 PostgreSQL이 로컬 소켓을 비밀번호 없이 허용(`local trust`)
  - 운영 실행 방식은 D3-b로 별도 결정합니다.
- **이 문서와 PHASE 0 문서 위치:** 운영 폴더에 썼던 PHASE 0 문서는 `lawa-dev/docs/ops-dev/`로 옮겼습니다.

## 8. PHASE 2로 넘길 것

- `develop` 커밋, 운영 버전 태그(`v1.0.0` = `011ce7a`) 생성 — 승인 필요
- 릴리스 기록 형식, 신규 설치 · 업그레이드 시험(개발 인스턴스에서 `v1.0.0` 덤프 → 새 버전)
- `VERSION` 올리기와 `RELEASE_COMMIT` 생성을 릴리스 절차에 포함
