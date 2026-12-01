# 운영 배포 (SI-L)

Mac mini 한 대에서 상시 운영하는 방법, PostgreSQL 전환, 백업·복원을 설명합니다.
Docker·Linux 서버 이전은 이번 단계에서 만들지 않았고, 판단과 필요한 작업만 정리했습니다(맨 아래).

## 1. 구성

| 구성 요소 | 실행 방식 | 주소 |
|---|---|---|
| 백엔드(FastAPI) | launchd `kr.lawa.backend` (운영 모드, `--reload` 없음) | 127.0.0.1:8000 (외부 비공개) |
| 작업자(worker) | launchd `kr.lawa.worker` | — |
| 프런트엔드(Next.js) | launchd `kr.lawa.frontend` (`next start`, 운영 빌드) | 0.0.0.0:3000 (사내망) |
| 정기 백업 | launchd `kr.lawa.backup` (매일 03:00) | — |
| Ollama | Homebrew 서비스(기존) | 127.0.0.1:11434 |
| PostgreSQL 17 (선택) | Homebrew 서비스 `postgresql@17` | 127.0.0.1:5432 |

서비스는 로그인한 사용자 계정(LaunchAgent)으로 실행됩니다. 비정상 종료되면 10초 뒤 다시 켜지고, 로그인하면 자동으로 켜집니다.
개발할 때는 지금처럼 `scripts/start.sh`(개발 모드)를 씁니다. 둘을 동시에 쓰지 않습니다.

## 2. launchd 등록·제거

```bash
scripts/launchd/install.sh --dry-run   # plist만 logs/launchd-preview/ 에 만들어 확인 (등록 안 함)
scripts/launchd/install.sh             # 프런트 운영 빌드 → start.sh 프로세스 중지 → 등록·시작
scripts/launchd/status.sh              # 상태(실행 중 여부, pid, 마지막 종료 코드)
scripts/launchd/uninstall.sh           # 중지·등록 해제 (데이터·로그·백업은 그대로)
```

- 각 서비스는 `scripts/run-service.sh <이름>`을 실행합니다. 손으로 실행해 확인할 수도 있습니다.
- 로그: `logs/<서비스>.out.log`. 정기 백업이 50MB를 넘는 로그를 `logs/archive/*.log.gz`로 옮기고 원래 파일을 비웁니다(지우지 않음).
- 설정은 `.env`(또는 `APP_ENV_FILE`)를 읽습니다. 바꾼 뒤에는 `launchctl kickstart -k gui/$(id -u)/kr.lawa.backend`(worker도 같이)로 다시 시작합니다.

## 3. 백업

| 종류 | 언제 | 보관 |
|---|---|---|
| 정기 백업 `-daily-` | 매일 03:00 (`scripts/backup.sh`로 지금 실행 가능) | 최근 30개 (사용자 결정 2026-11-30). 더 오래된 정기 백업만 지움 |
| 수동 백업 `-manual-` | 관리 화면 ‘지금 백업’ | 지우지 않음 |
| 업데이트 전 자동 백업 `-before-` | 마이그레이션 적용 직전 | 지우지 않음 |

- SQLite: `.db` 사본(SQLite 백업 API, 단일 파일). PostgreSQL: `pg_dump` custom 형식 `.dump`.
- 폴더: `database/backups/` (`BACKUP_DIR`로 변경 가능). 외장 디스크·NAS로 옮기는 것은 직접 합니다(앱은 외부로 보내지 않음).
- 백업이 실패하면 아무것도 지우지 않고 `logs/backup.out.log`에 남깁니다.

## 4. 복원

관리 화면 → 백업 → **복원 미리보기**로 지금 DB와 건수 차이를 먼저 확인합니다. 복원 자체는 앱이 하지 않습니다.

**SQLite**
1. 앱 중지(`scripts/launchd/uninstall.sh` 또는 `scripts/stop.sh`)
2. 지금 DB를 한 번 더 백업
3. `cp database/backups/<백업>.db database/meeting.db` (같은 이름의 `-wal`, `-shm` 파일은 다른 곳으로 옮겨 둠)
4. 앱 시작 → 상태 화면 확인

**PostgreSQL**
1. 앱 중지, 지금 DB를 한 번 더 백업(`scripts/backup.sh`)
2. `PGPASSWORD=… pg_restore -h 127.0.0.1 -U lawa -d lawa --clean --if-exists --no-owner database/backups/<백업>.dump`
3. 앱 시작 → 상태 화면 확인

리허설(2026-11-30): SQLite 백업을 새 위치에, PostgreSQL 백업을 새 데이터베이스에 각각 복원 → 테이블 건수 동일, 앱 시작·상태 정상.

## 5. PostgreSQL 전환

### 이번에 준비한 것
- Homebrew `postgresql@17`(17.12) 설치. 데이터: `/opt/homebrew/var/postgresql@17`, `localhost`만 수신.
- 접속 보안: TCP(127.0.0.1, ::1) 접속은 비밀번호(scram-sha-256) 필수로 바꿨습니다(원래 설정은 `pg_hba.conf.orig-trust`로 보관). 이 Mac 사용자의 로컬 소켓 접속은 Homebrew 기본(trust) 그대로이며, 관리 작업(역할·DB 생성)에만 씁니다.
- 앱 전용 역할 `lawa`(DB 생성 권한: 테스트·복원 미리보기의 임시 DB용). 비밀번호는 `.env`에만 저장합니다.
- 드라이버 `psycopg[binary]` 3.2(LGPL-3.0, libpq 포함 wheel). `DATABASE_URL`이 PostgreSQL일 때만 씁니다.

### 전환 순서
```bash
brew services start postgresql@17     # 상시 실행(재부팅 후에도) — launchd 등록
scripts/switch-to-postgres.sh         # 앱 중지 → SQLite 백업 → 이전·검증 → .env 변경 → 앱 시작
```
`switch-to-postgres.sh`는 대상 DB에 데이터가 있으면 멈추고, 이전·검증이 하나라도 실패하면 `.env`를 바꾸지 않고 SQLite로 다시 시작합니다.
검증은 테이블마다 행 수와 모든 값(같은 컬럼 형식으로 읽은 값의 해시)을 비교합니다.

### 실제 전환 기록 (2026-11-30 13:03)
- `brew services start postgresql@17`로 상시 실행 등록(수동 `pg_ctl` 실행은 중지). 수신: 127.0.0.1·::1:5432만.
- `scripts/switch-to-postgres.sh --yes` → 이전 전 SQLite 백업 `database/backups/meeting-before-postgres-20261130-130331.db`, 63/63개 테이블 일치, `.env` 이전 파일 `.env.before-postgres-20261130-130331`.
- 전환 후: 상태 API 정상, 백엔드·작업자가 PostgreSQL `lawa`에 접속, 정기 백업(`pg_dump`) 1회 성공. SQLite 파일은 그대로(무결성 ok).
- 역할 `lawa`의 비밀번호가 새로 바뀌었으므로 `TEST_DATABASE_URL`로 테스트할 때는 `.env`의 값을 씁니다.

### 되돌리기
`.env.before-postgres-<시각>`을 `.env`로 복사하고 앱을 다시 시작하면 SQLite로 돌아갑니다(SQLite 파일은 전환 때 바뀌지 않음).
**전환 이후 PostgreSQL에 생긴 기록은 SQLite에 없습니다.** 전환 후 오래 지나 되돌리려면 그 사이 기록을 옮기는 작업이 따로 필요합니다(지금은 PostgreSQL → SQLite 도구 없음).

### SQLite 전용 코드와 처리

| 위치 | SQLite 전용 기능 | PostgreSQL에서 |
|---|---|---|
| `db/session.py` | PRAGMA(WAL, 외래 키, 대기 시간) | 연결 확인(pool_pre_ping)·연결 풀 |
| `db/migrate.py` | `BEGIN IMMEDIATE`, `sqlite_master`, sqlite3 백업 | 마이그레이션마다 트랜잭션, inspector, `pg_dump` |
| `migrations/0002~0005` (적용된 파일, 수정 안 함) | FTS5, `INSERT OR IGNORE`, `PRAGMA table_info`, `?` | `migrations/postgresql/`의 같은 번호 파일(`ON CONFLICT DO NOTHING`, inspector) |
| 문서 검색(`chunks_fts`) | FTS5 `MATCH`·`bm25` | 일반 테이블 + `to_tsvector('simple')` GIN 색인 + `ts_rank`. 후보 순서만 다를 수 있고 최종 점수는 같은 계산 |
| 관리 화면 백업 | sqlite3 백업 API | `pg_dump`·`pg_restore`(미리보기는 임시 DB에 복원 후 삭제) |
| `intel_cache.fingerprint` | 길이 64 선언이지만 실제 170자(SQLite는 길이 미검사) | 길이 제한 없는 Text로 정의 수정(SQLite 테이블은 그대로) |

새 마이그레이션은 표준 SQL만 쓰고 `PORTABLE = True`를 적거나, `migrations/postgresql/`에 같은 번호 파일을 둡니다. 둘 다 없으면 PostgreSQL에서는 적용을 거부합니다.
같은 테스트 전체를 PostgreSQL로 돌리려면: `TEST_DATABASE_URL=postgresql+psycopg://lawa:…@127.0.0.1:5432/lawa_test .venv/bin/python -m pytest`

## 6. 동시 접속·AI 질의 (SI-M 측정, 2026-11-30)

- 동시 10명(생각 시간 포함): p95 67ms, 최대 105ms. 생각 시간 없이 10명: 245요청/초, p95 90ms. 오류 0건. 결과: docs/test-reports/SI-M-summary.md
- 로컬 LLM은 AI 질의에 한 번에 하나씩 답합니다. 10명이 동시에 물으면 마지막 사람은 약 3~4분 기다립니다(첫 답 16초, 중앙값 88초, 마지막 208초). 그동안 화면 조회는 느려지지 않습니다.
- AI 질의 답변 한 건의 출력 상한: `CHAT_MAX_OUTPUT_TOKENS`(기본 2048). 넘으면 찾은 기록만 보여 주고 다음 질문으로 넘어갑니다. 회의 분석에는 상한이 없습니다.
- 백엔드와 작업자는 동시에 시작해도 됩니다. DB 초기화·마이그레이션은 한 프로세스씩 합니다.
- 폐쇄망 통합 테스트를 PostgreSQL로: `DB=postgres scripts/offline/run-offline-test.sh si_e2e`(검사: `offline_check`·`project_memory_e2e`·`project_intel_e2e`·`si_e2e`·`load_test`). 임시 DB `lawa_e2e_<시각>`를 만들어 쓰고 끝나면 덤프 후 지웁니다. 실행 중에는 앱이 멈춥니다.

## 7. Docker · Linux 서버 (만들지 않음)

- **이 Mac에는 Docker가 없고**, Docker(리눅스 컨테이너) 안에서는 Mac GPU(Metal)를 쓸 수 없어 MLX Whisper가 동작하지 않습니다. Mac mini는 launchd 네이티브 실행이 맞습니다.
- 사내 Linux(GPU) 서버로 옮길 때 필요한 것:
  - STT 어댑터: MLX Whisper → CUDA용 엔진(예: faster-whisper)으로 바꾸고, 같은 회의 녹음으로 인식 품질을 다시 검증
  - pyannote·Ollama·bge-m3는 Linux/CUDA 지원(모델 파일 반입)
  - Linux용 wheelhouse(아키텍처별), Node 빌드 결과물, PostgreSQL 패키지, Docker 이미지(`docker save`)
  - systemd 서비스(launchd 대신), 사내 SMTP 릴레이·NTP·인증서
- 이번에 만든 PostgreSQL 지원·이전 도구·백업 스크립트는 Linux에서도 그대로 씁니다(`PG_BIN_DIR`로 도구 위치 지정).
