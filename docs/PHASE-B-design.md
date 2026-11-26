# PHASE B — 최종 아키텍처·DB 설계

작성일: 2026-11-25 · 전제: [PHASE A 분석](PHASE-A-analysis.md)의 권장안이 승인됨(2026-11-25)
범위: 설계 문서와 설계 검증 실험만 진행했습니다. **기능 코드와 DB는 변경하지 않았습니다.** PHASE 8은 `50287d5`로 커밋했습니다.

## 0. 승인된 결정 (PHASE A 권장안)

| # | 결정 | 이 설계에 반영된 방식 |
|---|---|---|
| 1 | PHASE 8 커밋 | `50287d5` (로컬 커밋, push 안 함) |
| 2 | 업무 상태: 저장 값은 유지하고 표시만 5종으로 매핑 | §4 |
| 3 | 디렉터리: 기존 파일은 그대로, 새 모듈만 권장 구조로 | §1 |
| 4 | 새 라이브러리·모델: 필요한 단계에서 각각 승인 | §9 (승인 목록. 이번 단계에서는 설치하지 않음) |
| 5 | 인증: PHASE C에서 도입 | §6 |

## 1. 계층과 디렉터리

```
요청 → api/ (입력 검증·인증·권한) → services/ (업무 규칙·트랜잭션·감사) → repositories/ (조회 조건·프로젝트 범위)
                                    ↘ agents/ (LLM 판단, 근거 검증) → ai/ (모델 Adapter)
worker/ (jobs 대기열) → workflows/ → services / agents
```

- **API 계층은 LLM을 직접 부르지 않습니다.** 항상 service나 agent를 거칩니다.
- **agent는 DB에 직접 쓰지 않습니다.** 결과(제안)를 service에 넘기고, 승인을 받은 뒤에 service가 저장합니다. PHASE 8에서 쓴 방식입니다.
- **프로젝트 범위는 repository에서 강제합니다.** 프로젝트에 속한 데이터를 조회하는 함수는 `project_id` 인자를 반드시 받습니다.

새로 추가하는 경로입니다. 기존 파일은 옮기지 않습니다.

```
backend/app/
  ai/                      # PHASE C — 모델 Adapter
    base.py                #   LLMProvider · STTProvider · DiarizationProvider · EmbeddingProvider (Protocol)
    registry.py            #   설정에 따라 구현체 선택
    ollama_llm.py          #   → 기존 services/llm_service.py를 감쌈
    mlx_stt.py             #   → 기존 services/stt_service.py를 감쌈
    pyannote_diar.py       #   → 기존 services/diarization_service.py를 감쌈
    ollama_embed.py        #   PHASE F (승인 후)
  core/                    # PHASE C — 인증·감사·승인·마이그레이션
    auth.py  audit.py  approvals.py  security.py
  repositories/            # 새 모듈부터 사용
  services/knowledge/      # PHASE F — extract · chunk · index · search
  services/report/         # PHASE H
  services/task/           # PHASE E — 상태 이력·지연 탐지
  workflows/               # PHASE J — 정의(코드)·실행기
  agents/chat_orchestrator.py  knowledge_agent.py  report_agent.py   # G·F·H
backend/migrations/        # PHASE C — 버전 기반 마이그레이션
frontend/src/app/{assistant,tasks,decisions,issues,documents,reports,workflow,login}/
```

## 2. AI Adapter 인터페이스 (PHASE C)

```python
class LLMProvider(Protocol):
    name: str
    def chat_json(self, *, system: str, user: str, schema: type[T], model: str | None, purpose: str) -> tuple[T, CallStats]: ...
    def chat_text(self, *, system: str, user: str, model: str | None, purpose: str) -> tuple[str, CallStats]: ...   # Chat·보고서 본문
    def installed_models(self) -> list[str]: ...
    def unload_all(self) -> list[str]: ...

class STTProvider(Protocol):
    def transcribe(self, wav: Path, *, initial_prompt: str, on_progress, word_timestamps: bool) -> list[Segment]: ...
    def unload(self) -> None: ...

class DiarizationProvider(Protocol):
    def diarize(self, wav: Path) -> list[Turn]: ...
    def unload(self) -> None: ...

class EmbeddingProvider(Protocol):          # PHASE F
    model_id: str; dim: int
    def embed(self, texts: list[str]) -> list[list[float]]: ...
    def unload(self) -> None: ...
```

- 첫 구현체는 기존 서비스 함수를 그대로 호출합니다. **기존 함수의 이름과 동작, 테스트의 대체(monkeypatch) 지점은 바꾸지 않습니다.**
- 클라우드 차단(`_guard_local`), 호출 로그, JSON 스키마 강제는 Ollama 구현체 안에 그대로 남습니다.

## 3. DB 설계

### 3-1. 마이그레이션 방식 (PHASE C)
지금 쓰는 `_add_missing_columns()`(nullable 컬럼 자동 추가)는 그대로 둡니다. 여기에 다음을 더합니다.

```
backend/migrations/
  0001_baseline.py          # 현재 스키마를 기준점으로 기록만 함 (변경 없음)
  0002_fts.py               # FTS5 가상 테이블 + 트리거
  ...
schema_version(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT, checksum TEXT)
```

- `init_db()` 실행 순서: `create_all` → `_add_missing_columns` → 아직 적용하지 않은 `migrations/*`를 순서대로 적용합니다(파일마다 하나의 트랜잭션).
- **적용 전 자동 백업**: `sqlite3 .backup` 방식으로 `database/backups/meeting-before-<version>-<시각>.db`에 저장합니다.
- 마이그레이션 스크립트에는 `DROP`·`DELETE`·`UPDATE … SET <기존 컬럼>`을 쓰지 않습니다. 테스트로 막습니다.
- 검증 절차: 실제 DB의 복사본에 먼저 적용 → 행 수·해시 비교 → 실제 DB에 적용. PHASE 8과 같은 절차입니다.

### 3-2. 기존 테이블 확장 (nullable 컬럼만 추가)

| 테이블 | 추가 컬럼 | 용도 |
|---|---|---|
| projects | `goal` TEXT, `memo` TEXT | 프로젝트 목표·메모 |
| action_items | `priority` VARCHAR(10) (LOW/MEDIUM/HIGH/URGENT), `start_date` DATE, `due_date` DATE, `blocked_reason` TEXT, `edited_by_user` BOOLEAN | 기존 `deadline` 문자열(발언 원문)은 그대로 두고, 날짜형 `due_date`를 별도로 둡니다. 날짜형 값은 사용자가 입력하거나 확인한 경우에만 채웁니다(AI가 날짜를 계산하지 않음) |
| jobs | `kind` VARCHAR(30) (기본값 없음 → NULL이면 meeting_analysis), `payload` JSON, `target_type`/`target_id`, `dedupe_key` | 회의 외 작업(문서 색인·보고서·워크플로 단계) |
| document_chunks | `source_kind` (MEETING/KNOWLEDGE), `knowledge_document_id` FK, `position` JSON (`{"page": 3}` 또는 `{"start": 12.5}`), `embedding_model`, `token_count` | 회의 청크·문서 청크 공용 저장소 |
| email_history | `report_id` FK, `kind` (MINUTES/REPORT/STATUS) | 보고서 메일 |
| meeting_minutes | `edited_fields` JSON | 사용자가 수정한 항목 기록(원본 AI 결과와 구분, 원칙 9) |

기존 컬럼의 NOT NULL 제약은 바꾸지 않습니다. 예를 들어 `action_items.meeting_id`는 계속 필수이므로, 회의 없이 사용자가 직접 만든 업무는 3-3의 별도 방식으로 처리합니다.

### 3-3. 신규 테이블

| 테이블 | 핵심 컬럼 | 비고 |
|---|---|---|
| `action_item_history` | id, action_item_id FK CASCADE, project_id, field (status/assignee/due_date/priority), old_value, new_value, changed_by (user/approval), approval_ref, evidence, created_at | 원칙 6·10: 모든 상태 변경 경로(직접 수정·승인 반영)에서 기록 |
| `manual_tasks` | 회의와 무관하게 사용자가 직접 만든 업무 | **설계상 검토 사항**: `action_items.meeting_id` NOT NULL을 풀지 않으려면 테이블을 나눠야 합니다. 대안은 프로젝트 "업무 노트" 회의(가상)인데 의미가 왜곡되므로 채택하지 않음. → PHASE E에서 필요성 확인 후 결정 |
| `knowledge_documents` | id, project_id FK (NULL = 공용), title, original_filename, stored_path, mime, size, sha256 (중복 업로드 탐지), page_count, text_status (PENDING/EXTRACTED/NO_TEXT/FAILED), uploaded_at, meeting_id FK NULL (관련 회의) | 기존 `documents`(생성된 DOCX)와 분리 |
| `chunks_fts` | FTS5 가상 테이블: `terms`(전처리된 검색어), `chunk_id` UNINDEXED, `project_id` UNINDEXED | §3-4 |
| `reports` | id, project_id NULL(여러 프로젝트), kind (WEEKLY/MONTHLY/PROJECT/MEETING/TECH/ISSUE/TASK_RESULT), period_start/end, assignee 필터, status (DRAFT/FINAL), current_version, created_at | |
| `report_versions` | id, report_id FK, version, content JSON (섹션별), sources JSON (근거 레코드 목록), created_by (AI/USER), note, created_at | 수정 이력: 사용자 수정은 새 버전으로 저장 |
| `approval_requests` | id, kind (TASK_STATUS/EMAIL_SEND/REPORT_FINAL/WORKFLOW_STEP/DELETE…), project_id, target_type, target_id, proposed JSON, evidence JSON, status (PENDING/APPROVED/REJECTED/EXPIRED), requested_by (AI/WORKFLOW/USER), decided_at, decided_by | **신규 기능 전용** 승인 큐. 기존 프로젝트 메모리 제안(필요할 때 계산하는 방식)과 이메일 `content_hash` 방식은 그대로 둡니다 |
| `job_steps` | id, job_id FK CASCADE, name, status, attempt, started_at, finished_at, error, metrics JSON | 단계별 재시도·이력 |
| `workflow_executions` | id, workflow (코드로 등록한 정의의 이름), project_id, trigger, status, current_step, context JSON, created_at, finished_at | 워크플로 정의는 코드에서 버전 관리 (`workflow_definitions` 테이블은 만들지 않음) |
| `audit_logs` | id, at, actor (user id / "system" / "ai"), action (LOGIN/APPROVE/REJECT/SEND/DELETE/STATUS_CHANGE/SETTINGS…), target_type, target_id, project_id, detail JSON, ip | 추가만 하고 수정·삭제 API는 두지 않음 |
| `users` | id, username UNIQUE, password_hash (scrypt), created_at, last_login_at, disabled | 로컬 계정 1개 이상 |
| `sessions` | id, user_id FK, token_hash UNIQUE, created_at, expires_at, last_seen_at, ip, user_agent | |
| `chat_sessions` / `chat_messages` | session(id, user_id, project_id NULL, title, created_at) / message(id, session_id, role, content, sources JSON, created_at) | PHASE G |
| `schema_version` | §3-1 | |

**모든 주요 레코드는 `project_id`와 원본 출처(`meeting_id`·`source_record_id`·`knowledge_document_id`+위치)를 가집니다(지시서 5장).**

### 3-4. 전문 검색(FTS5) 설계 — 실험으로 검증
실험 데이터: 회의 문장 6개, 질의 13개. 임시 메모리 DB에서 진행했습니다.

| 질의 유형 | 기본 토크나이저 + 접두어 | trigram | **조사 제거 + 바이그램 전처리** |
|---|---|---|---|
| 일반 단어(재검증, RPA, checkmate) | ✅ | ✅ | ✅ |
| 두 글자 단어(약관, 반영, 서버 증설) | ✅ | ❌ (3글자 미만 불가) | ✅ |
| 복합어 중간·뒤(검증→재검증, 설명서→상품설명서) | 부분 | — | ✅ |
| 조사가 다른 질의(오류가 ↔ 오류를) | ❌ | — | ✅ |
| 조사가 붙은 질의(서버를 증설, 텍스트를) | ❌ | — | ✅ |

**채택: FTS5 기본 토크나이저 + 앱에서 전처리**
- 저장·질의 모두 PHASE 8 검색과 같은 처리(`history_search.words` + 한글 바이그램)를 거친 `terms`를 씁니다.
- 순위는 FTS5 `bm25()`로 1차 정렬한 뒤, 기존 재정렬(안건 단어 일치 필수, 상대 점수 기준 0.3)을 적용합니다.
- 알려진 잡음: 바이그램이 겹쳐 "텍스트" 질의가 "테스트"에도 걸립니다. 재정렬 단계에서 단어 단위 일치(0.6)로 거릅니다.
- 동기화: 청크를 저장하는 시점에 서비스 코드가 `chunks_fts`에 함께 씁니다. 트리거는 전처리 함수를 부를 수 없어 쓰지 않습니다.

### 3-5. 벡터 검색 (PHASE F에서 평가 후 결정)
- 저장: `document_chunks.embedding` BLOB(float32)과 `embedding_model` 컬럼을 씁니다. 외부 벡터 DB 서버는 쓰지 않습니다.
- 검색: 프로젝트 범위로 후보를 먼저 거른 뒤 numpy로 코사인 유사도를 계산합니다. 후보 1만 개 이하로 예상되어 별도 인덱스는 두지 않습니다.
- **도입 조건**: 평가셋(기존 + 동의어 사례 확장)에서 하이브리드 검색이 FTS 단독보다 recall을 높이고 정밀도를 떨어뜨리지 않을 때만 도입합니다.

## 4. 업무 상태 매핑 (결정 2)

저장 값은 바꾸지 않습니다. 화면·API·보고서에서는 지시서의 5개 상태로 보여 줍니다.

| 저장 값 (현재) | 표시 상태 (지시서) | 추가 표시 |
|---|---|---|
| PENDING | TODO | |
| UNKNOWN | TODO | "확인 필요" 배지 |
| IN_PROGRESS | IN_PROGRESS | |
| DELAYED | IN_PROGRESS | "지연" 배지 |
| ON_HOLD | BLOCKED | `blocked_reason` |
| DONE, COMPLETED | COMPLETED | |
| CANCELLED | CANCELLED | |

- **지연 판정**: 저장 값이 DELAYED이거나, `due_date`가 오늘 이전이고 아직 끝나지 않은 업무(계산 값이며 저장하지 않음)입니다.
- 새 화면에서 상태를 바꿀 때는 현재 저장 값 체계로 씁니다(TODO→PENDING, BLOCKED→ON_HOLD, COMPLETED→COMPLETED).
- API 응답에는 `status`(저장 값)와 `display_status`·`is_overdue`를 함께 줍니다. 기존 화면은 그대로 동작합니다.

## 5. 승인·감사 공통 모델 (PHASE C)

- **승인이 필요한 작업**: 외부 발송, 삭제, 기존 레코드 상태 변경, 보고서 확정, 워크플로의 외부 작용 단계 (지시서 10장 Workflow, 원칙 10)
- 처리 흐름: 제안 생성(`approval_requests` PENDING, 근거 포함) → 사용자가 화면에서 승인·반려 → service가 실제 반영 → `audit_logs` 기록
- 제안을 만든 뒤 대상이 바뀌면 승인을 거부합니다(409). PHASE 8의 제안 재계산과 이메일 `content_hash` 확인을 일반화한 방식입니다.
- 감사 로그 기록 지점: 로그인/로그아웃, 모든 승인·반려, 메일 발송, 삭제(회의·프로젝트·문서·보고서), 업무 상태 변경, 설정 변경, 모델 변경

## 6. 인증·접근 제어 (PHASE C)

| 항목 | 설계 |
|---|---|
| 계정 | 로컬 계정 1개로 시작(여러 계정 가능 구조). 처음 실행할 때 `/login`에서 관리자 계정을 만들거나 CLI `python -m app.core.auth create-user`로 생성 |
| 비밀번호 | `hashlib.scrypt` (표준 라이브러리 — **새 의존성 없음**), 사용자별 salt |
| 세션 | 무작위 32바이트 토큰. 쿠키 `HttpOnly; SameSite=Strict; Path=/`, DB에는 토큰 해시만 저장. 기본 만료 7일, 유휴 만료 12시간 |
| 검증 위치 | **Backend가 최종 검증**: `/api/health`, `/api/auth/*`를 뺀 모든 `/api`. Next.js 미들웨어는 쿠키가 없으면 `/login`으로 보냄(화면 편의용). 업로드 스트리밍 라우트도 쿠키를 그대로 전달 |
| CSRF | SameSite=Strict + 상태를 바꾸는 요청은 `Origin`/`Host` 일치 확인 |
| 네트워크 | Backend·Ollama는 계속 127.0.0.1만 사용합니다. Frontend만 LAN에 엽니다. 로그인 실패 5회가 넘으면 IP별 지연 |
| 영향 | 기존 화면 흐름 앞에 로그인 단계가 추가됩니다. **기존 테스트는 인증된 클라이언트 fixture로 바꾸고**, 인증이 없는 요청이 거부되는지 확인하는 테스트를 새로 추가합니다 |
| 프로젝트 권한 | 1차는 단일 사용자라 모든 프로젝트에 접근합니다. 여러 사용자가 필요해지면 `project_members`를 추가할 수 있도록 repository 계층에서 범위를 확인합니다 |

## 7. 작업·워크플로 (PHASE C 기반, PHASE J 완성)

- `jobs.kind`별 처리기를 등록합니다: `meeting_analysis`(기존 `pipeline.run`) · `document_index` · `report_generate` · `workflow_step`
- **중복 실행 방지**: 같은 `dedupe_key`로 실행 중인 작업이 있으면 409를 돌려줍니다. 기존 회의별 실행 중 작업 확인을 일반화한 것입니다.
- **재시도**: 실패한 단계만 다시 실행합니다(`job_steps.attempt`). 회의 분석은 지금처럼 전사문을 재사용합니다.
- **메모리 원칙**: 대기열 하나에 작업자 하나로 순차 실행합니다. 모델 종류가 바뀔 때마다 이전 모델을 내리고, 모든 작업 종류에서 `resource_monitor`로 기록합니다.
- **워크플로 정의**: 코드에 단계 목록으로 둡니다. 예: `meeting_to_report = [analyze_meeting, review(승인), generate_report, review(승인), send_email(승인)]`. 실행 상태는 `workflow_executions`에 저장합니다.

## 8. 신규 API (계획)

| PHASE | 엔드포인트 |
|---|---|
| C | `POST /api/auth/login` · `POST /api/auth/logout` · `GET /api/auth/me` · `POST /api/auth/setup`(최초 1회) · `GET /api/approvals?status=` · `POST /api/approvals/{id}/approve|reject` · `GET /api/audit-logs` |
| E | `GET /api/tasks?project&status&assignee&due_from&due_to&overdue&q` · `PATCH /api/tasks/{id}`(상태·담당자·마감일·우선순위 → 이력 기록) · `GET /api/tasks/{id}/history` · `GET /api/decisions?project&status&q` · `GET /api/issues?project&status&q` |
| F | `POST /api/projects/{id}/documents`(업로드) · `GET /api/projects/{id}/documents` · `GET/DELETE /api/knowledge-documents/{id}` · `GET /api/knowledge-documents/{id}/download` · `POST /api/search` (project 필수, 기간, 종류: 회의/문서) |
| G | `POST /api/chat/sessions` · `GET /api/chat/sessions` · `POST /api/chat/sessions/{id}/messages` (답변 + sources + "근거 부족" 표시) |
| H | `POST /api/reports`(종류·기간·프로젝트·담당자 → 초안 작업) · `GET /api/reports` · `GET /api/reports/{id}` · `PUT /api/reports/{id}`(새 버전) · `GET /api/reports/{id}/versions` · `POST /api/reports/{id}/export?format=docx|pdf` |
| I | `POST /api/reports/{id}/email/preview|send` (기존 승인 발송 재사용) · `GET/POST /api/contacts` |
| J | `GET /api/workflows` · `POST /api/workflows/{name}/run` · `GET /api/workflow-executions/{id}` · `POST /api/workflow-executions/{id}/retry` |
| K | `GET /api/dashboard` 확장 (기존 필드 유지 + 프로젝트·지연·결정·이슈·보고서·이번 주) |

기존 48개 엔드포인트는 경로와 응답 형식을 유지합니다. 필드 추가만 합니다.

## 9. 새 라이브러리·모델 승인 목록 (이번 단계에서는 설치하지 않음)

| 단계 | 항목 | 필요성 | 라이선스 | 오프라인 반입 | 대안 |
|---|---|---|---|---|---|
| F | `pypdf` | PDF 텍스트·페이지 번호 추출 | BSD-3 | wheel (순수 Python) | PyMuPDF — 더 빠르지만 **AGPL이라 제외** |
| F | `openpyxl` | XLSX 시트·셀 텍스트 | MIT | wheel | — |
| F | `python-pptx` | PPTX 슬라이드 텍스트 | MIT | wheel (lxml·Pillow는 이미 설치됨, XlsxWriter 추가) | — |
| F | 임베딩 모델 (후보: Ollama `bge-m3`, 약 1.2GB, MIT) | 같은 뜻의 다른 표현 검색 | MIT | `ollama-models.sh export`로 반입 | `nomic-embed-text`(영어 중심), sentence-transformers(`torch`는 이미 있음) — FTS 평가 후 결정 |
| H | PDF 출력: `reportlab`(BSD) + 한글 폰트 Noto Sans KR(OFL, 파일 동봉) | 보고서 PDF 내보내기 | BSD / OFL | wheel + 폰트 파일 | DOCX→PDF 변환에는 LibreOffice(수백 MB)가 필요해 제외. macOS 시스템 폰트를 PDF에 내장하는 것은 라이선스가 불명확해 제외 |
| — | 그 외 | 이미 있는 라이브러리 재사용: python-docx(DOCX 읽기·쓰기), numpy(코사인 유사도), hashlib(인증) | | | |

## 10. 화면 구성 (PHASE K에서 통합, 각 PHASE에서 화면 추가)

| 메뉴 | 경로 | 기존/신규 |
|---|---|---|
| Dashboard | `/` | 기존 확장 |
| AI Assistant | `/assistant` | 신규 (G) |
| Projects | `/projects` (+ Documents·Reports 탭) | 기존 확장 (D·F·H) |
| Meetings | `/meetings`, `/meetings/new`, `/meetings/[id]` | 기존 |
| Tasks | `/tasks` | 신규 (E). 기존 `/history`의 후속 업무 탭은 Tasks로 연결 |
| Decisions / Issues | `/decisions`, `/issues` | 신규 (E) |
| Documents | `/documents` | 신규 (F) |
| Reports | `/reports`, `/reports/[id]` | 신규 (H) |
| Workflow | `/workflow` (실행 이력·승인 대기) | 신규 (J) |
| Settings | `/settings` (+ 계정·백업·보존 기간·외부 호출 여부 표시) | 기존 확장 |
| (로그인) | `/login` | 신규 (C) |

공통 컴포넌트: 프로젝트·기간·상태·키워드 필터 바, `SourceChip`(근거 링크), 승인 패널(PHASE 8 `ProjectMemoryPanel`을 일반화).

## 11. 단계별 완료 기준과 테스트

| PHASE | 완료 기준 (자동화된 테스트) |
|---|---|
| C | 마이그레이션: 기준점 기록, 적용 전 자동 백업, 실제 DB 복사본에서 행 수·해시 동일, 두 번 실행해도 결과가 같음. 인증: 미인증 401, 세션 만료, CSRF 거부. 감사 로그 기록. 기존 테스트 174개가 인증 fixture로 통과. Adapter 교체 테스트(가짜 구현체) |
| D | 프로젝트 목표·메모 CRUD, 기존 프로젝트 테스트 회귀 없음 |
| E | 상태 매핑 표의 모든 경우, 상태·담당자·마감일 변경 이력, 지연 판정(날짜 경계), 프로젝트 필터 분리, 승인 반영 시 이력 기록 |
| F | 형식별 추출(+페이지 위치), 크기·MIME·경로 검증, 중복 업로드, 스캔 PDF는 "텍스트 없음", FTS5 한국어 검색 평가셋, 프로젝트 분리, 문서 속 지시 주입 격리 |
| G | 근거 있는 답변/근거 부족 시 "확인 불가", 출처 링크 유효, 프로젝트 분리, 일반 지식과 사용자 데이터 구분 표시, 실제 LLM 평가 |
| H | 기간·프로젝트·담당자 필터, 근거 레코드 연결, 버전 이력, DOCX·PDF 생성(한글 폰트) |
| I·J | 승인 없이 발송 불가, 워크플로 실패 → 해당 단계만 재시도, 중복 실행 409 |
| K | 대시보드 각 수치를 DB 직접 조회 값과 대조, 화면 회귀 |
| L·M | 폐쇄망 샌드박스 전체, 긴 회의·메모리 실측, 백업·복원 왕복, 기존 PHASE 6·8 통합 테스트 회귀 |

## 12. 남은 설계 결정 (해당 PHASE에서 확인)
1. 회의 없이 만든 업무 저장 방식(`manual_tasks` 분리 여부) — PHASE E
2. 임베딩 모델 도입 여부와 모델 선택 — PHASE F (FTS 평가 후)
3. PDF 출력 라이브러리·폰트 — PHASE H
4. 여러 사용자·프로젝트 권한 필요 여부 — 현재 단일 사용자로 설계
