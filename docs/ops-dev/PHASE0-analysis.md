# 운영·개발 환경 분리 PHASE 0 — 현재 운영 상태 분석 · 분리 설계

> 2026-12-05. 읽기 전용 조사. 운영 코드 · 설정 · DB · 서비스는 변경하거나 재시작하지 않았습니다.
> 비밀값(비밀번호 · 접속 문자열의 비밀번호)은 출력하지 않았습니다. 이 문서 외에 만든 파일은 없습니다.

## 0. 요약

- **지금 운영은 개발 작업 폴더 그 자체에서 개발 모드로 돌고 있습니다.** `scripts/start.sh dev`로 실행되어 백엔드는 `--reload`, 프런트엔드는 `next dev`입니다. 그래서 이 폴더에서 파일을 고치면 백엔드와 프런트엔드 운영에 즉시 반영됩니다. Worker만 11/30부터 재시작되지 않아 그보다 오래된 코드로 돌고 있습니다.
- launchd 서비스(`kr.lawa.*`)는 등록되어 있지 않습니다. 그래서 **매일 03:00 정기 백업도 돌지 않습니다.**
  - 마지막 DB 백업은 12/01 15:51입니다.
  - 그 뒤 12/04에 운영 음성 파일이 추가됐으므로, 최근 운영 데이터는 어떤 백업에도 없습니다.
  - 음성 · 전사 · 문서 파일(`storage/`)은 앱 백업 대상이 아닙니다.
- 개발 환경을 추가할 때 운영 데이터를 건드릴 수 있는 경로는 6가지입니다(§2-2).
  - 설정값이 비면 운영 기본값으로 돌아감
  - 셸 환경 변수가 `.env`보다 우선함
  - 시작할 때 DB 구조를 자동으로 바꿈
  - PostgreSQL의 로컬 소켓이 비밀번호 없이 허용됨(trust)
  - 같은 이름의 로그인 쿠키
  - Ollama 모델 일괄 해제
- **권장안**
  - 운영 폴더(지금 폴더)는 그대로 두고 **더 이상 편집하지 않습니다.**
  - 개발은 Git worktree `~/Desktop/lawa-dev`(브랜치 `develop`)에서 3001 · 8001 포트와 **별도 PostgreSQL 인스턴스(5433)** 로 합니다.
  - 이렇게 하면 PHASE 1에서 운영을 재시작하거나 설정을 바꿀 필요가 없습니다.

## 1. 현재 운영 서비스 (근거 · 미확인 구분)

| 구성 | 실행 방식(확인) | 주소 | 시작 시각 · 코드 버전 근거 |
|---|---|---|---|
| 백엔드 | `start.sh`가 띄운 `uvicorn app.main:app --reload` (pid 9848, `logs/run/backend.pid`) | 127.0.0.1:8000 | 11/30 16:33 시작. reload 자식 프로세스는 12/02 09:08 시작(마지막 파일 변경 반영). 작업 트리가 깨끗하므로 **파일 = HEAD `011ce7a`** |
| Worker | `python -m worker.main` (pid 9849, reload 없음) | — | **11/30 16:33 이후 재시작 없음.** 이후 커밋(`49f05b2` SI-M ~ `011ce7a`)에서 바뀐 모듈(예: `llm_service.py` 77줄)은 반영되지 않았습니다. 정확히 어떤 코드인지는 확인 불가: 그 시각의 미커밋 변경이 포함됐을 수 있습니다 |
| 프런트엔드 | `npm exec next dev -H 0.0.0.0 -p 3000` (pid 12398 → next-server 12418) | 0.0.0.0:3000 (LAN) | 11/30 16:50 시작. 개발 모드라 **파일 = HEAD** 상태가 즉시 반영됩니다 |
| PostgreSQL 17 | Homebrew 서비스 `sh.brew.postgresql@17`, 데이터 `/opt/homebrew/var/postgresql@17` | 127.0.0.1 · ::1 :5432 | 11/30 13:03 |
| Ollama 0.40.17 | Homebrew 서비스 `sh.brew.ollama` (`OLLAMA_NO_CLOUD=1`, `FLASH_ATTENTION=1`, `KV_CACHE_TYPE=q8_0`) | 127.0.0.1:11434 | 11/24. 모델: qwen3:14b, gemma3:12b, exaone3.5:7.8b, bge-m3. 조사 시점에 메모리에 올라간 모델은 없었습니다 |
| launchd 앱 서비스 | **등록 안 됨.** `logs/launchd-preview/`에 11/30 미리보기 plist만 있음 | — | — |
| 정기 백업 | **돌지 않음**(launchd 미등록) | — | — |

- 상태 확인: `GET :8000/api/health`가 200을 반환했습니다(`env: development`, DB · Ollama · STT · 화자 분리 모두 ok). `:3000/`은 307(로그인 이동)입니다.
- 버전 표시: 앱에 버전이나 커밋 표시가 없습니다. health에도 없고, `package.json`은 0.1.0입니다. 그래서 운영 버전의 근거는 프로세스 시작 시각과 Git 상태뿐입니다.
- Git:
  - 이 폴더의 브랜치는 `main` = `origin/main` = `011ce7a`이고, 작업 트리는 깨끗합니다.
  - 로컬 브랜치 `assistant-extension`(011ce7a)과 `role-workspace`(7915748)가 있습니다.
  - 태그 · stash · 추가 worktree는 없습니다.

## 2. 연결 구조와 충돌 지점

### 2-1. 설정과 경로

- 설정 로더 `backend/app/config.py`:
  - `PROJECT_ROOT/<APP_ENV_FILE 또는 .env>`를 읽습니다.
  - **셸 환경 변수가 `.env`보다 우선합니다**(pydantic-settings).
  - `STORAGE_DIR` · `LOG_DIR` · `MODELS_DIR` · SQLite 경로가 상대 경로이면 **실행하는 폴더 기준**으로 정합니다.
  - 따라서 별도 worktree는 저장 · 로그 경로가 자동으로 분리됩니다.
- 운영 `.env`(키만 확인):
  - `APP_ENV=development`, `BACKEND_PORT=8000`, `STORAGE_DIR=storage`, `LOG_DIR=logs`, `MODELS_DIR=models`, `LLM_UNLOAD_AFTER_JOB=true`, `DIARIZATION_ENABLED=true`
  - `DATABASE_URL`: `postgresql+psycopg`, 사용자 `lawa`, `127.0.0.1:5432/lawa`
- DB에 저장된 파일 경로는 **`storage_dir` 기준 상대 경로**입니다(`storage.relative`). DB 사본을 개발로 가져가도 운영 파일을 가리키지 않습니다.
- 운영 데이터 규모(건수만 확인): DB `lawa` 13MB, `storage/audio` 91MB, `database/backups` 22MB.
  - 사용자 1, 회의 1, 채팅 대화 1, 작업 대기열은 모두 완료 상태
  - schema_version 1–5

### 2-2. 충돌 지점 (개발 추가 시)

| # | 경로 | 일어날 수 있는 일 | 대응(PHASE 1) |
|---|---|---|---|
| C1 | **운영이 편집 폴더에서 개발 모드로 실행** | 이 폴더를 편집하면 운영 백엔드 · 프런트엔드가 즉시 바뀝니다. 모델 파일을 고치면 운영 DB 구조도 바로 바뀝니다 | 개발은 별도 worktree에서 하고, 운영 폴더는 편집 금지. 운영을 운영 모드로 전환할지는 결정 사항 D3 |
| C2 | **설정이 비면 운영 기본값** | 백엔드 기본 포트 8000, 프런트 `BACKEND_URL` 기본값 `127.0.0.1:8000`, `start.sh` 기본 3000 · 8000. **12/01에 실제로 일어났습니다**: 격리 사본의 Route Handler가 운영 :8000으로 요청을 보냈고 401로 거부됐습니다 | 개발 시작 스크립트가 `BACKEND_URL`을 반드시 넘기고, 값이 없거나 운영 값이면 시작 거부 |
| C3 | **셸 환경 변수 우선** | 셸에 `DATABASE_URL`이 남아 있으면 개발 `.env`를 무시하고 그 DB를 씁니다 | 개발 시작 시 운영 DB(5432/`lawa`) · 운영 저장 경로 · 운영 포트이면 오류로 중단(가드) |
| C4 | **시작할 때 DB 자동 변경** | `init_db()`가 `create_all` → 컬럼 추가 → 대기 중인 마이그레이션을 바로 적용합니다. 개발 코드가 운영 DB에 붙으면 운영 구조가 바뀝니다(직전 pg_dump 백업은 생김) | C3 가드를 `init_db()` 전에 실행. 개발 DB는 물리적으로 분리 |
| C5 | **PostgreSQL 접근 통제가 약함** | `pg_hba.conf`의 `local all all trust`: 이 Mac의 어떤 프로세스든 Unix 소켓으로 **비밀번호 없이 어떤 역할로든**(슈퍼유저 `mook` 포함) 접속할 수 있습니다. `CONNECT` 권한도 기본값으로 모두에게 열려 있습니다. `lawa` 역할은 `lawa` · `lawa_test`(184MB) · `lawa_rehearsal`(12MB)의 소유자이고 CREATEDB 권한이 있습니다 | 같은 인스턴스에 개발 계정만 만드는 것으로는 운영 DB 접근을 막지 못합니다 → 결정 사항 D1 |
| C6 | **작업 대기열** | Worker는 DB의 대기열에서 작업을 가져갑니다. DB가 같으면 개발 Worker(새 코드)가 운영 회의 분석을 처리합니다 | DB 분리로 해결. 개발 Worker 시작 시 C3 가드 |
| C7 | **Ollama 공유** | Worker는 작업 시작 · 끝에 `unload_all()`로 **Ollama의 모든 모델**을 내립니다. 개발 Worker가 운영 모델도 내리면 운영의 다음 답변이 다시 적재돼 수 초 늦어집니다. 24GB에서 qwen3:14b는 10.3GB이고, 개발이 다른 모델을 시험하면 두 모델이 동시에 올라가 메모리가 부족해집니다. 채팅 답변의 "한 번에 하나" 제한은 프로세스 안에서만 적용되므로, 개발과 운영 채팅은 Ollama에서 동시에 처리됩니다 | 개발은 기본으로 `LLM_UNLOAD_AFTER_JOB=false`, 운영 시연 · 회의 분석 중에는 개발 AI 시험 금지(운영 규칙). 필요하면 개발용 해제를 "자기 모델만"으로 바꾸는 코드 변경(D5) |
| C8 | **로그인 쿠키 이름이 같음** | 쿠키 `lawa_session`은 포트를 구분하지 않습니다. 같은 브라우저에서 `localhost:3001`(개발)에 로그인하면 `localhost:3000`(운영) 쿠키를 덮어써 **운영이 로그아웃**됩니다 | 쿠키 이름을 설정값으로 바꾸고 개발은 `lawa_dev_session`(코드 변경). 그 전까지는 개발을 `127.0.0.1:3001`로 접속 |
| C9 | 메일 | 운영 `.env`의 SMTP 호스트 · 발신자가 비어 있어 지금은 운영도 실제 발송이 되지 않습니다(`smtp_configured=false`) | 개발은 SMTP를 비우고, 개발 프로필에서 SMTP 값이 있으면 시작 거부 |
| C10 | 모델 파일 · 패키지 | `models/`(1.5GB) · `wheelhouse/` · `.venv` · `node_modules`는 Git에서 제외되어 있어 worktree에 없습니다 | 개발 `.env`의 `MODELS_DIR`는 운영 `models/`의 절대 경로(읽기만 함). 가상환경은 `wheelhouse`로 오프라인 설치, `node_modules`는 `npm ci`(네트워크 필요) 또는 복사 |
| C11 | 백업 공백 | 정기 백업이 없고, 마지막 덤프는 12/01 15:51입니다. 파일 저장소는 백업 대상이 아닙니다 | **PHASE 1 전에 운영 수동 백업 + `storage/` 사본 권장**(D2) |

## 3. 권장 Git · 디렉터리 구성과 운영 버전 고정

```
~/Desktop/local-ai-work-assistant/   운영본 (지금 폴더, main 체크아웃 유지 · 편집 금지)
  .env · storage/ · database/backups/ · logs/   운영 데이터 (그대로)
~/Desktop/lawa-dev/                   개발본 = git worktree, 브랜치 develop (기능 브랜치는 여기서 분기)
  .env.dev · storage/ · logs/ · database/backups/   개발 데이터 (전부 이 폴더 안)
```

- **worktree를 권장하는 이유:** Git 이력은 공유하지만, 체크아웃 · 설정(.env) · 데이터 폴더 · `.venv` · `.next`는 폴더마다 따로입니다. 그래서 이번 구조에 맞습니다.
- **운영 폴더에서 하지 않을 것:** `git checkout` · `pull` · `reset`을 하지 않습니다. 운영 버전은 운영 폴더의 체크아웃으로 정해집니다.
- **운영 버전 고정:**
  - 승인 후 `011ce7a`에 `v1.0.0` 태그를 붙입니다.
  - 이후 운영 반영은 `git -C 운영폴더 checkout vX.Y.Z`(분리된 HEAD) + 재시작으로 합니다(PHASE 4).
  - 다만 Worker가 옛 코드로 돌고 있으므로, **"운영 = v1.0.0"이 실제로 성립하려면 Worker를 한 번 재시작해야 합니다**(D3).
- **버전 표시:** 앱 버전과 커밋을 health · 화면에 표시합니다(PHASE 1 · 2 코드 변경). 이렇게 해야 "운영에 실제 반영된 버전"을 화면에서 확인할 수 있습니다.
- **나중에(PHASE 2 이후) 검토:** 운영도 `~/lawa/releases/vX.Y.Z` 같은 릴리스 폴더에서 실행하고, 데이터는 절대 경로로 지정하는 방식. 고객사 반입 구조와 같아지지만, 지금은 운영 데이터 경로를 옮겨야 하므로 권장하지 않습니다.

## 4. 운영 · 개발 구성표 (안)

| 항목 | 운영 (현행 유지) | 개발 (제안) |
|---|---|---|
| 폴더 · 소스 | `~/Desktop/local-ai-work-assistant`, `main`(→ 태그 고정) | `~/Desktop/lawa-dev`, `develop` + 기능 브랜치 |
| 설정 파일 | `.env` | `.env.dev` (`APP_ENV_FILE=.env.dev`, `APP_ENV=dev`) |
| 웹 | 0.0.0.0:3000 (LAN) | **127.0.0.1:3001** (Mac 내부만, 빈 포트 확인함) |
| API | 127.0.0.1:8000 | 127.0.0.1:8001 (빈 포트 확인함) |
| DB | PostgreSQL 5432 / DB `lawa` / 역할 `lawa` | **(권장) 별도 인스턴스 127.0.0.1:5433** / DB `lawa_dev` / 역할 `lawa_dev`. 대안은 D1 |
| 파일 | `storage/` | `lawa-dev/storage/` |
| 로그 · pid | `logs/`, `logs/run/` | `lawa-dev/logs/`, `lawa-dev/logs/run/` |
| 백업 | `database/backups/` | `lawa-dev/database/backups/` |
| 모델 | `models/` | 운영 `models/` 절대 경로(읽기만 함) |
| Worker | `start.sh`가 띄운 프로세스 (나중에 `kr.lawa.worker`) | `start-dev.sh`가 띄운 프로세스 (서비스 등록 시 `kr.lawa-dev.*`, `LAWA_LABEL_PREFIX`가 이미 지원) |
| 쿠키 | `lawa_session` | `lawa_dev_session` (코드 변경 후) |
| 메일 | 승인 흐름 유지 (현재 SMTP 미설정) | SMTP 비움 · 값이 있으면 시작 거부 |
| Ollama | 공유 127.0.0.1:11434 | 공유. `LLM_UNLOAD_AFTER_JOB=false`, 운영 시연 · 분석 중 시험 금지 |
| 화면 표시 | (없음) | 상단 "개발 환경" 띠 + 버전 · 커밋 |
| 데이터 | 실제 데이터 | 합성 회의 · 가상 프로젝트 · 테스트 계정 |

## 5. 개발에서 운영 데이터 연결을 막는 방법

1. **물리 분리(권장):** 개발 DB를 별도 PostgreSQL 인스턴스(5433, 데이터 폴더 `~/lawa-dev-pg`)에 둡니다. 개발 계정은 운영 인스턴스에 존재하지 않습니다. 운영 인스턴스 설정은 바꾸지 않습니다.
2. **시작 전 가드** — 새 `scripts/dev/guard.sh`와 백엔드 시작 시 검사(`APP_ENV=dev`일 때만 동작). 다음 중 하나라도 해당하면 시작을 거부합니다:
   - `DATABASE_URL`의 포트가 5432이거나 DB 이름이 `lawa`
   - `STORAGE_DIR` · `LOG_DIR` · `BACKUP_DIR`가 운영 폴더 안
   - 포트가 3000 · 8000
   - `BACKEND_URL`이 없거나 :8000
   - SMTP 값이 있음
   - 셸에 `DATABASE_URL`이 남아 있는데 `.env.dev`와 다름

   백엔드 검사는 `init_db()`보다 먼저 실행해 C4를 막습니다.
3. **보조 장치:** 개발 화면 표시, 쿠키 이름 분리, `127.0.0.1` 바인딩.
4. **알려 둘 한계:** 운영 인스턴스의 `local trust`가 남아 있는 한, 이 Mac의 사용자가 의도적으로 소켓으로 접속하는 것은 막을 수 없습니다. 이것은 실수 방지 장치이지 보안 경계는 아닙니다. 운영 인스턴스를 비밀번호 방식으로 바꾸는 것은 D1-b.

## 6. 기존 스크립트 재사용 범위와 PHASE 1 변경 대상

| 기존 | 재사용 | 비고 |
|---|---|---|
| `scripts/_common.sh` | 그대로 | `APP_ENV_FILE`로 프로필 선택, 포트는 `.env`에서 읽음. 폴더 기준 경로라 worktree에서 자동 분리 |
| `scripts/start.sh` · `stop.sh` · `health-check.sh` · `backup.sh` | 개발 폴더에서 `APP_ENV_FILE=.env.dev`로 그대로 사용 | `start.sh`의 프런트엔드는 `BACKEND_URL`을 넘기지 않음 → 개발 래퍼에서 넘김 |
| `scripts/run-service.sh` · `launchd/install.sh` | 운영 모드 전환(D3) · 개발 서비스 등록 시 | `LAWA_LABEL_PREFIX=kr.lawa-dev`로 이름 분리 가능 |
| `app/ops/backup.py` · 관리 화면 백업 · 복원 미리보기 | 그대로 | 파일 저장소 백업은 없음 → PHASE 3에서 추가 |
| `app/db/migrate.py` (적용 전 자동 백업) | 그대로 | PHASE 2 업그레이드 시험의 기반 |
| `scripts/offline/*`, `wheelhouse/`, `requirements.lock.txt` | PHASE 2 릴리스 패키지 | 모델 export + sha256 검증 이미 있음 |

PHASE 1 변경 예정(개발 쪽 파일 위주, 운영 동작은 바뀌지 않게):

- 신규:
  - `scripts/dev/setup.sh`(worktree · `.venv` · `node_modules` · 개발 DB 준비)
  - `scripts/dev/start-dev.sh` · `stop-dev.sh` · `guard.sh`
  - `.env.dev.example`
  - `docs/ops-dev/PHASE1-*.md`
- 코드:
  - `backend/app/config.py`: 쿠키 이름 · 환경 표시 · 가드 설정
  - `backend/app/db/session.py` 또는 `main.py`: `init_db` 전 가드
  - `backend/app/core/auth.py` · `api/auth.py`: 쿠키 이름 설정값
  - health에 환경 · 버전
  - 프런트 앱 셸: 개발 띠 · 버전 표시
- 이 코드 변경은 커밋하기 전까지 운영 폴더에 들어가지 않습니다. **개발 worktree에서만 고치므로 운영에는 반영되지 않습니다.**
- 운영에 반영되는 것은 PHASE 4(승인된 릴리스)부터입니다. 기본값은 지금 동작과 같게 둡니다(쿠키 `lawa_session`, 가드는 `APP_ENV=dev`에서만).

## 7. 검증 · 릴리스 · 백업 · 복구 계획

**동시 실행 검증 (PHASE 1 완료 기준)**
1. 운영 :3000과 개발 127.0.0.1:3001을 같은 브라우저에서 동시에 열고 각각 로그인합니다. 운영 세션이 유지되는지 확인합니다.
2. 개발에서 합성 회의 업로드 → 분석, 업무 · 채팅을 만든 뒤 운영 DB의 해당 건수가 변하지 않았는지 확인합니다(읽기 전용 count).
3. 개발 Worker가 운영 작업을 가져가지 않는지 확인합니다(운영 `jobs.worker_id`가 그대로인지).
4. 개발 서비스를 중지해도 운영 health · 화면이 200인지 확인합니다.
5. 가드 시험: 개발 설정에 운영 DB · 경로 · 포트를 넣으면 시작이 거부되는지 확인합니다.
6. Ollama: 개발 작업 중 운영 모델이 내려가지 않는지 확인합니다(`/api/ps`).

**릴리스 (PHASE 2)**
- `RELEASE.md`(또는 `releases/vX.Y.Z.json`)에 다음을 기록합니다: 버전 · 커밋 · 변경 내역 · 마이그레이션 번호 · 필요 모델(이름 · digest) · Python · Node · Ollama 버전 · 설치 순서.
- 개발 DB에서 두 경우를 모두 시험합니다:
  - ① 빈 DB 신규 설치
  - ② 이전 릴리스 DB(`v1.0.0` 덤프로 만든 합성 데이터) 업그레이드
- 전체 테스트(SQLite · PostgreSQL · 프런트엔드)를 돌립니다.
- 패키지: 소스 아카이브 + wheelhouse + `node_modules` · `.next` + 모델 export + `SHA256SUMS`.

**백업 · 복구 (PHASE 3)**
- DB 덤프와 `storage/`(음성 · 전사 · 문서 · 첨부)를 **같은 시각 기준으로 묶어** 백업합니다.
- 운영과 같은 구성의 격리 폴더 · 인스턴스에 복원한 뒤, 링크와 파일 열기를 확인합니다.
- 앱만 되돌릴 수 있는 변경과 DB 복원이 필요한 변경(마이그레이션 포함)을 구분해 릴리스 기록에 표시합니다.

## 8. 사용자 결정이 필요한 항목

| # | 결정 | 선택지와 운영 영향 |
|---|---|---|
| **D1** | 개발 DB 위치 | **a(권장) 별도 PostgreSQL 인스턴스 :5433**: 운영 인스턴스 무변경, 개발 계정이 운영에 존재하지 않음. 메모리 약 100–200MB 추가. **b 같은 인스턴스 + 개발 DB/역할**: 운영 DB에 `REVOKE CONNECT ... FROM PUBLIC`, `pg_hba`를 `local trust` → 비밀번호 방식으로 바꾸고 다시 읽기(reload) 필요 = **운영 설정 변경**. 운영 앱은 TCP 비밀번호로 접속하므로 영향은 적을 것으로 예상하지만, 손으로 쓰는 `psql`이나 스크립트는 비밀번호가 필요해짐. **c SQLite**: 가장 간단하지만 운영(PostgreSQL)과 달라 회귀 의미가 줄어듦 |
| **D2** | PHASE 1 전 운영 백업 | 지금 운영 DB 수동 백업(`-manual-`, 지우지 않음) + `storage/` 사본을 만들지. 서비스 중단은 없음. 12/01 이후 데이터(12/04 음성 등)가 백업에 없음 |
| **D3** | 운영 실행 방식 | **a 당분간 현행 유지(개발 모드)**: 무중단, 단 Worker 코드가 옛 버전이고 운영 폴더 편집 금지 규칙에만 의존. **b 시연 전 운영 모드(launchd · `next start` · reload 없음)로 전환**: 재시작 1–2분 중단, 운영 빌드 1회, 정기 백업도 함께 켜짐, 이후 운영 폴더 파일이 바뀌어도 자동 반영 안 됨. b는 PHASE 4 방식으로 별도 승인 · 작업 시간에 진행 권장 |
| **D4** | 개발 폴더 · 브랜치 이름 | `~/Desktop/lawa-dev` · `develop` (제안). 이후 Claude 세션은 개발 폴더에서 열어야 합니다 |
| **D5** | Ollama 공유 방식 | a 운영 규칙만(시연 · 분석 중 개발 AI 시험 금지, 개발 `LLM_UNLOAD_AFTER_JOB=false`). b 추가로 개발에서는 자기 모델만 내리도록 코드 변경. c 별도 장비(나중) |
| **D6** | 쿠키 분리 방식 | a 코드 변경(설정 가능한 쿠키 이름, 운영 기본값 그대로). b 코드 변경 없이 개발은 `127.0.0.1:3001`로만 접속(규칙) |
| D7 | 남아 있는 DB | `lawa_test`(184MB) · `lawa_rehearsal`(12MB)은 이전 단계의 시험용으로 보입니다. **지우지 않고 그대로 둡니다**(정리하려면 별도 지시) |

## 9. 확인하지 못한 것

- Worker가 실제로 어떤 코드로 돌고 있는지(11/30 16:33 당시 작업 트리는 기록이 없음).
- `lawa_test` · `lawa_rehearsal`을 누가 언제 만들었는지(소유자 `lawa`만 확인).
- LAN의 다른 기기에서 운영 :3000에 접속하는 사용 현황.
- 운영을 운영 모드로 전환했을 때의 실제 중단 시간(추정 1–2분, 측정 안 함).
- 별도 PostgreSQL 인스턴스의 실제 메모리 사용량(추정).
