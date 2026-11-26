# SI-A — AI SI Project Intelligence Platform 전환을 위한 현황 분석

작성일: 2026-11-26 · 대상: 「FINAL PRODUCT ARCHITECTURE — AI SI Project Intelligence Platform」 지시서 11장
승인: 2026-11-26 사용자가 §10 권장안 8개를 모두 승인 → [SI-B 설계](SI-B-design.md)
범위: 분석·계획만 했습니다. **소스 코드와 DB는 변경하지 않았습니다.** 실제 DB는 읽기 전용(`sqlite3 -readonly`)으로만 열었습니다.

> 단계 이름: 지시서의 PHASE A~M은 이미 쓰인 PHASE A~K(아키텍처 확장)와 이름이 겹칩니다. 이 문서에서는 **SI-A ~ SI-M**으로 부르겠습니다(승인 필요, §10).

## 0. 분석한 현재 환경 (실측)

| 항목 | 값 |
|---|---|
| 하드웨어 | Apple M5 Pro, 통합 메모리 24GB |
| 코드 규모 | Backend(app+worker) 17,709줄 · Frontend 13,793줄 · 테스트 9,413줄 |
| API | 135개 엔드포인트(회의 19 · 프로젝트 13 · 보고서 13 · 지식 문서 12 · 워크플로 11 · 메일 9 · 업무 7 · 브리핑 6 · AI 대화 6 · 위험 5 · 인증 5 · 기타 29) |
| 화면 | 19개 페이지(대시보드, AI 어시스턴트, 프로젝트·상세, 회의록·생성·상세, 업무, 결정사항, 이슈, 문서, 보고서·상세, 브리핑, 워크플로, 메일, 이력, 설정, 로그인) |
| DB | SQLite(WAL, `foreign_keys=ON`), 테이블 42개, 마이그레이션 3개 적용(schema_version=3). integrity ok |
| 실제 데이터 | 사용자 1 · 프로젝트 1 · 회의 4 · 업무 15 · 업무 언급 15 · 결정 흐름 4 · DOCX 5 · 메일 이력 2 · 감사 로그 7. DB 8.2MB, 저장소 320MB, 모델 1.5GB |
| 테스트 | pytest 435 · vitest 62 통과. 통합 테스트: PI-9 폐쇄망 E2E 40/41(실패 1건은 수정 후 DB 복사본에서 재확인) |
| Git | 마지막 커밋 PHASE 8(50287d5). **그 뒤의 PHASE A~K와 PI-1~9 변경(204개 파일)이 아직 커밋되지 않았습니다.** |
| 배포 | `scripts/start.sh`·`stop.sh`(개발 모드 실행), Dockerfile 없음, launchd 미설정 |

## 1. 기존 구현 기능

| 영역 | 상태 | 근거 |
|---|---|---|
| 회의 처리 | ✅ 업로드 검증·STT(MLX Whisper)·화자 분리(pyannote)·회의록·업무/결정/이슈 추출·근거 검증·DOCX | `worker/pipeline.py`, `agents/meeting_agent.py`, `review_agent.py` |
| 프로젝트 | ✅ CRUD, 상태, 고객사, 담당자(문자열), 기간, 목표, 메모, 키워드, 상세 탭(개요·인텔리전스·회의·업무·결정·이슈·문서·위험 등) | `api/projects.py`, `models.Project` |
| 업무 | ✅ 회의에서 나온 업무(`action_items`): 담당자, 우선순위, 시작일, 날짜형 마감일, 상태 8종, 변경 이력, 회의 간 연결, 전체 업무 화면 | `services/task`, `action_item_history`, `task_mentions` |
| 결정·이슈 | ✅ 프로젝트 결정·이슈, 이전 결정 연결, 결정 흐름(충돌·변경 탐지), 반복 이슈 | `project_decisions`, `project_issues`, `decision_threads` |
| 연속성·위험 | ✅ 회의 간 변경 탐지(규칙), 위험 신호 7종(임계값 설정), 프로젝트 인텔리전스 대시보드, 회의 사전 브리핑 | `app/intelligence/*` |
| 지식 문서 | ✅ PDF·DOCX·XLSX·PPTX·TXT 업로드, 텍스트 추출, FTS5 전문 검색, bge-m3 의미 검색, 프로젝트 범위 검색 | `services/knowledge`, `semantic.py` |
| AI 어시스턴트 | ✅ 프로젝트 범위 질의응답, 근거 인용 검증 | `agents/chat_orchestrator.py`, `knowledge_agent.py` |
| 보고서 | ✅ 7종(주간·월간·프로젝트 진행·회의 결과·기술 검토·이슈·업무 처리 결과), 버전·복원·확정, DOCX·PDF 출력 | `services/report` |
| 메일 | ✅ 미리보기→사용자 확인 후 발송, 연락처, 발송 이력, 키체인 비밀번호 | `services/mail.py` |
| 워크플로·작업 | ✅ 작업 대기열(중복 방지 `dedupe_key`, 재시도, 단계 기록), 워크플로 실행 이력 | `background_jobs`, `workflows/` |
| 승인·감사 | ✅ 범용 승인 요청(`approval_requests`, 대상 지문 확인), 감사 로그 | `core/approvals.py`, `core/audit.py` |
| 인증 | 🟡 단일 사용자 로그인(scrypt, 세션 쿠키, 모든 API 로그인 필요). **역할·조직·프로젝트별 권한 없음** | `core/auth.py` |
| 폐쇄망 | ✅ 외부 전송 차단, 모델 오프라인 로딩, wheelhouse, 샌드박스 E2E | `app/offline.py`, `docs/OFFLINE.md` |
| 백업 | 🟡 마이그레이션 직전 자동 백업만 있음. 정기 백업·복원 화면 없음 | `db/migrate.py` |

## 2. 신규 아키텍처와 중복되는 기능

| 지시서 모듈 | 현재 대응 | 판정 |
|---|---|---|
| 01 Project Portfolio | 대시보드(전체 요약), 프로젝트 목록, 프로젝트별 위험·인텔리전스 | **부분 중복** — 프로젝트별 계산은 있음. 여러 프로젝트를 한 화면에 모아 비교하는 집계와 PM/PL 지정·인력 현황이 없음 |
| 02 Project Management | 프로젝트 CRUD·상태·고객사·기간·목표 | **대부분 중복** — 수행 범위, 고객 담당자, 프로젝트 조직(멤버·역할), 단계(phase), 종료 관리가 없음 |
| 03 WBS & Schedule | 회의 업무(시작일·마감일·우선순위·상태·이력), 일정 변경 탐지·지연 위험 | **부분 중복** — 계층 구조, 진행률, 마일스톤, 선후행 관계, Gantt가 없음 |
| 04 Requirement | 없음(결정사항은 요구사항이 아님) | **신규** |
| 05 Change Request | 승인 요청 공통 모델, 결정 변경·일정 변경 탐지 | **기반만 있음** — 변경 요청 객체·영향도 분석 없음 |
| 06 Meeting Intelligence | 회의록·브리핑·과거 회의 검색·변경 분석·결정/업무/이슈 추출·후속 업무 추적 | **거의 완성** — 요구사항·변경 요청 '추출 제안'만 추가 |
| 07 Deliverable | 지식 문서(파일 등록·추출·검색) | **부분 중복** — 산출물 유형, 버전, 작성/검토/승인자, 제출 예정일·상태가 없음 |
| 08 Test & Quality | 없음 | **신규** |
| 09 Traceability | 개별 연결 컬럼(업무↔이전 업무, 결정↔이전 결정, 이슈↔관련 이슈, 회의↔회의, 근거 발언 시점) | **부분 중복** — 범용 연결 테이블과 연결 검증·조회 엔진이 없음 |
| 10 AI Project Intelligence | 브리핑·연속성·결정 충돌·위험·인텔리전스·질의응답·보고서 생성 | **대부분 중복** — 상태·반복 이슈·미완료 업무·위험·Q&A·보고서는 있음. 요구사항·변경 영향·산출물 누락·테스트 불일치·프로젝트 간 공통 이슈가 없음 |
| 11 PM Reporting | 보고서 7종, 버전, DOCX·PDF | **대부분 중복** — 템플릿 등록, 변경 요청·테스트·산출물·완료 보고서 종류가 없음 |
| 12 Administration | 단일 로그인, 감사 로그, 승인, 설정, 모델 선택 | **부분 중복** — 사용자·조직·역할·프로젝트 권한·승인 정책·백업/복원이 없음 |

## 3. 재사용 가능한 서비스

| 서비스 | 새 모듈에서의 용도 |
|---|---|
| `core/approvals.py` (승인 요청·대상 지문·승인/거절 API) | 요구사항 승인, 변경 요청 승인, 일정 변경 확정, 산출물 승인 — **9장 승인 정책 전부를 이 모델로 처리**. `change_approvals` 테이블을 따로 만들지 않음 |
| `core/audit.py` | 모든 신규 객체의 변경·삭제 기록 |
| `background_jobs` + worker | 변경 영향 분석, 산출물 검토, 보고서 생성 등 AI 작업(중복 방지·재시도 그대로) |
| `intelligence/engine.cached` (지문 기반 캐시) | 포트폴리오 집계, 추적성 분석, 커버리지 계산 결과 캐시 |
| `intelligence/risk.py` (신호·임계값·상태) | 지연 WBS·미검증 요구사항·반복 결함·산출물 누락 신호를 같은 틀로 추가 |
| `intelligence/rules.py`·`findings` | 회의에서 요구사항·변경 요청 후보 추출(제안 → 승인) |
| `services/knowledge` (추출·FTS5·의미 검색) | 산출물 파일 저장·색인·검색. 산출물 버전은 지식 문서를 가리키게 함 |
| `services/report` (종류·버전·DOCX/PDF) | 보고서 종류 추가와 템플릿 기능 |
| `ai/registry` (Provider Adapter) | 지시서의 AI Provider Adapter가 이미 있음 |
| `agents/chat_orchestrator` | 하위 Agent(요구사항·변경 영향·테스트 품질 등)를 붙일 오케스트레이터 |
| `action_item_history` 패턴 | 요구사항·WBS·변경 요청 변경 이력 |

## 4. DB Migration 계획

### 4-1. 방식 (기존 방식 유지)
- 새 테이블은 SQLAlchemy `create_all`, 기존 테이블의 nullable 컬럼 추가는 `_add_missing_columns`, 데이터 채우기는 번호 마이그레이션(`0004_…`)으로 합니다. 마이그레이션은 실행 전에 DB를 자동 백업합니다(`database/backups/`).
- 적용된 마이그레이션은 수정하지 않습니다(fix forward). 컬럼 삭제·타입 변경·NOT NULL 해제처럼 SQLite 테이블 재작성이 필요한 변경은 하지 않습니다.
- 신규 업무 테이블은 삭제 대신 `deleted_at`(소프트 삭제) + 감사 로그로 이력을 남깁니다.

### 4-2. 지시서 도메인 → 기존 스키마 대응

| 지시서 | 처리 | 내용 |
|---|---|---|
| users | 확장 | `role`(ADMIN/PM/PL/MEMBER, 기존 사용자는 ADMIN), `display_name`, `organization_id` |
| roles · permissions | 코드 상수 | 역할 4종과 권한표를 코드에 둡니다. 테이블은 사용자 정의 역할이 필요해질 때 추가 |
| organizations | 신규 | 조직·부서(상위 조직 참조) |
| projects | 확장 | `scope`, `phase`(현재 단계), `closed_at`·`closing_note` |
| project_members | 신규 | 프로젝트·사용자·프로젝트 역할(PM/PL/MEMBER/TESTER) — 프로젝트별 권한의 기준 |
| project_phases | 신규 | 단계명·순서·기간(착수/분석/설계/개발/테스트/이행) |
| wbs_items | 신규 | 상위 항목(계층), WBS 코드, 담당자, 시작·종료일(계획/실적), 진행률, 상태, 종류(작업/마일스톤) — **milestones는 별도 테이블 없이 여기에 포함** |
| tasks | 기존 `action_items` | 새 테이블을 만들지 않습니다. `wbs_item_id`(nullable)만 추가해 회의 업무를 WBS에 연결 |
| task_dependencies | 신규 `wbs_dependencies` | 선행·후행(FS/SS/FF/SF), 순환 금지 검증 |
| requirements · requirement_versions | 신규 | 프로젝트별 ID 자동 발급(`REQ-{코드}-001`), 상태 8종, 버전 스냅샷 |
| change_requests · change_impacts | 신규 | 변경 전후, 영향 대상(AI 제안/사용자 확정 구분) |
| change_approvals | 기존 `approval_requests` | 새 테이블 없음 |
| meetings · meeting_transcripts · meeting_minutes | 기존 | `meetings`, `transcripts`, `meeting_minutes` 그대로 |
| decisions · issues | 기존 | `project_decisions`, `project_issues` 그대로 |
| deliverables · document_versions | 신규 | 산출물(유형·작성/검토/승인자·제출 예정일·상태) + 버전(→ `knowledge_documents` 파일) |
| test_cases · test_runs · test_results · defects | 신규 | 결함은 이슈와 분리(재현 절차·심각도·해결 상태·관련 테스트 결과) |
| traceability_links | 신규 | 지시서 9번 항목 그대로 + 중복 방지 유니크 키 |
| document_chunks · embeddings | 기존 | `knowledge_chunks`, `embedding_cache` |
| ai_jobs · ai_analysis_results | 기존 | `background_jobs`, `intel_cache`·`continuity_findings`·`risk_signals`. 범용 결과 테이블은 만들지 않음 |
| reports · report_versions | 기존 + `report_templates` 신규 | 템플릿 등록(DOCX 양식 + 섹션 정의) |
| workflow_executions · audit_logs · app_settings | 기존 | 그대로 |

결과: **신규 테이블 약 17개, 기존 테이블 컬럼 추가 3곳(users·projects·action_items)**, 기존 테이블 삭제·재작성 0.

### 4-3. 추적성 연결의 무결성
- 다형 참조(`source_type`+`source_id`)는 외래 키를 걸 수 없으므로, 서비스 계층에서 대상 존재·같은 프로젝트 여부를 검사하고, 대상 삭제 시 연결을 함께 정리합니다. 정기 무결성 점검 API로 끊어진 연결을 보고합니다.
- 기존 연결 컬럼(업무↔이전 업무, 결정↔이전 결정 등)은 **복사하지 않고** 추적성 엔진이 읽어서 함께 보여 줍니다. 복사하면 두 곳의 데이터가 어긋날 수 있기 때문입니다.

## 5. 신규 모듈별 구현 계획

| 모듈 | 백엔드 | 화면 | 재사용 |
|---|---|---|---|
| 01 Portfolio | 프로젝트별 진척률·지연·위험·주요 이슈·인력 집계 API | `/portfolio` 표·카드 | risk, overview, engine.cached |
| 02 Project | 멤버·단계·범위·종료 관리 API | 프로젝트 상세 '조직'·'단계' 탭 | projects API |
| 03 WBS | WBS 트리 CRUD, 선후행·순환 검사, 진행률 상향 집계, 일정 변경 이력, 지연 탐지 | 프로젝트 'WBS' 탭(트리 표 + Gantt) | action_item_history 패턴, risk 신호 |
| 04 Requirement | ID 발급, 상태 전이 규칙, 버전, 승인(approval_requests) | `/requirements`, 프로젝트 탭 | approvals, audit |
| 05 Change Request | 등록·승인, AI 영향 분석 작업(추적성 그래프 + LLM 요약, 제안으로 저장) | `/change-requests` | background_jobs, approvals |
| 06 Meeting | 회의에서 요구사항·변경 요청 후보 추출 → 승인 대기 | 회의 상세에 '제안' 영역 | findings, rules |
| 07 Deliverable | 유형·버전·제출 상태, 누락 탐지(단계별 필수 산출물) | `/documents` 확장 | knowledge 서비스 |
| 08 Test & Quality | 테스트 케이스·수행·결과·결함, 커버리지, 미검증 요구사항, 반복 결함 | `/quality` | risk 신호 |
| 09 Traceability | 연결 CRUD·검증·그래프 조회(N단계), 무결성 점검 | 각 객체 상세의 '연결' 패널 | 기존 연결 컬럼 |
| 10 AI Intelligence | 하위 Agent를 오케스트레이터에 추가(같은 qwen3:14b를 순차 호출), 프로젝트 간 공통 이슈 | 인텔리전스 탭 확장 | chat_orchestrator, risk, briefing |
| 11 Reporting | 보고서 종류 추가(변경 요청·테스트·산출물·완료), 템플릿 등록 | `/reports` 확장 | report 서비스 |
| 12 Admin | 사용자·조직·역할·프로젝트 권한, 승인 정책, 백업·복원 | `/settings` → '관리' | auth, audit |

AI 하위 Agent 9개는 별도 모델이나 프로세스가 아니라 **같은 로컬 모델에 역할별 프롬프트·스키마를 주는 코드 모듈**로 만듭니다. 규칙으로 계산할 수 있는 지표(지연, 커버리지, 누락)는 LLM 없이 DB에서 계산하고, LLM은 요약·영향 설명·후보 추출에만 씁니다.

## 6. 기존 기능에 미치는 영향

| 기존 기능 | 영향 | 대응 |
|---|---|---|
| 회의 처리(STT·화자 분리·LLM·DOCX·메일) | 없음. 후보 추출은 기존 분석 뒤 별도 후처리로 추가 | 기존 E2E로 회귀 확인 |
| 업무(`action_items`) | 컬럼 1개(`wbs_item_id`) 추가 | 기존 업무 화면·API 응답 유지 |
| 인증 | 역할 검사가 모든 API에 들어감 — **회귀 위험이 가장 큼** | 기존 사용자를 ADMIN으로 설정하고 `test_every_api_route_needs_a_session` 방식으로 전체 경로 권한 테스트 |
| 메뉴 | 지시서 12개 메뉴로 재구성 | 기존 화면 주소는 그대로 두고 메뉴 묶음만 바꿈. 업무·결정·이슈·이력·워크플로·메일은 하위 메뉴로 유지 |
| 대시보드·인텔리전스·위험 | WBS·테스트 지표가 추가되면 수치가 늘어남 | 기존 계산은 그대로 두고 섹션 추가 |
| 프로젝트 삭제 | 현재 결정·이슈는 CASCADE 삭제 | 신규 테이블은 소프트 삭제. 기존 동작 변경은 별도 승인 필요 |

## 7. Mac mini 성능·메모리 위험

- **실측(PI-9)**: 최대 메모리 Worker 2.2GB, Ollama 10.9GB(qwen3:14b + bge-m3), 시스템 여유 최저 16%. 짧은 회의 24~44초, 36분 회의 361초.
- **CRUD 모듈(WBS·요구사항·테스트·산출물)**: AI를 쓰지 않으므로 메모리 영향이 거의 없습니다. 수천 건 규모까지는 SQLite로 충분합니다(인텔리전스 탭 5~19ms).
- **AI 작업 증가가 주 위험**: 변경 영향 분석·산출물 검토·보고서가 늘면 LLM 호출이 회의 처리와 같은 대기열에서 순서대로 실행됩니다. 회의 처리 중에는 대기 시간이 길어집니다(LLM 1회 수십 초). → 작업 우선순위(회의 처리 우선)와 대기 상태 표시가 필요합니다.
- **모델을 더 올리면 안 됩니다**: 24GB에서 14B 모델 2개 동시 적재나 더 큰 모델은 여유 메모리가 부족합니다. Agent는 모두 같은 모델을 순차 사용합니다.
- **다중 사용자**: SQLite는 쓰기 1개씩이라 동시 사용자 수십 명까지는 문제없을 것으로 보지만 **측정하지 않았습니다**. SI-M에서 동시 접속 부하 측정이 필요합니다.
- **Gantt**: 업무 수백 개를 그릴 때 프런트 성능을 확인해야 합니다. 새 라이브러리 없이 SVG로 직접 그리는 방안을 권장합니다(의존성·폐쇄망 반입 부담 없음).

## 8. 폐쇄망 전환 시 고려사항

- **이미 있는 것**: 외부 전송 차단, Python wheelhouse, 모델 오프라인 로딩, Ollama 모델 백업·복원, 네트워크 차단 샌드박스 E2E(`docs/OFFLINE.md`). 프런트 의존성은 next·react·react-dom 3개뿐이고 외부 CDN·웹폰트 호출이 없습니다.
- **Linux 서버 이전의 핵심 문제**: MLX Whisper는 Apple Silicon 전용이고, Docker(리눅스 컨테이너) 안에서는 Mac의 GPU(Metal)를 쓸 수 없습니다. 따라서
  - Mac mini: Docker 없이 네이티브 실행(launchd)이 현실적입니다.
  - 사내 Linux 서버: STT를 CUDA용 엔진으로 바꾸는 어댑터가 필요하고, 같은 품질인지 다시 검증해야 합니다. pyannote·Ollama는 Linux/CUDA에서 동작합니다.
- **반입 준비물**: Linux용 wheelhouse(아키텍처별 별도), npm 패키지 캐시 또는 빌드 결과물, Docker 이미지(`docker save`), PostgreSQL·pgvector 패키지, Ollama 모델 파일, Whisper·pyannote·bge-m3 모델, 한글 폰트(이미 포함).
- **PostgreSQL 전환**: 현재 코드는 SQLite 전용 기능(FTS5, PRAGMA, `INSERT OR IGNORE`)을 씁니다. 전환 시 전문 검색·임베딩 검색·마이그레이션을 다시 만들어야 합니다. 신규 코드는 SQLAlchemy 표준 문법만 쓰고, 전환 자체는 SI-L에서 결정하는 것을 권장합니다.
- **기타**: 내부 SMTP 릴레이, 시간 동기화(사내 NTP — 기한·지연 계산에 영향), 인증서(사내 CA), 백업 저장 위치(NAS).

## 9. 단계별 개발 난이도와 우선순위

| 단계 | 내용 | 난이도 | 비고 |
|---|---|---|---|
| SI-A | 현황 분석 | — | 이 문서 |
| SI-B | 도메인·DB 상세 설계 | M | 상태 전이표, 권한표, 추적성 관계 규칙 |
| SI-C | Portfolio · Project 관리 + **역할·멤버 기반** | M | 권한 검사를 여기서 먼저 넣기를 권장(§10-3) |
| SI-D | WBS & Schedule | L | 계층·선후행·순환 검사·진행률 집계·Gantt |
| SI-E | Requirement · Change Request | L | 상태 전이, 버전, 승인 |
| SI-F | Deliverable | M | 지식 문서 재사용 |
| SI-G | Traceability Engine | L | 제품 핵심. 연결 테이블은 SI-C에서 먼저 만들기를 권장(§10-4) |
| SI-H | AI Project Intelligence 확장 | L | 많은 부분 재사용, 변경 영향 분석이 가장 어려움 |
| SI-I | Test & Quality | M~L | 커버리지·미검증 요구사항 |
| SI-J | PM Reporting | M | 기존 보고서 확장, 템플릿 |
| SI-K | 권한·보안 완성 | L | 조직·승인 정책·백업/복원·관리 화면 |
| SI-L | On-Premise 배포 | XL | launchd·Docker·Linux STT 어댑터·PostgreSQL 결정 |
| SI-M | 통합 테스트 | M | 폐쇄망 E2E·동시 접속 부하·회귀 |

각 단계는 완료 후 단위 테스트 + 기존 E2E 회귀(실제 앱이 약 30분 멈춤)를 수행합니다.

## 10. 승인이 필요한 결정 사항

1. **기존 변경분 커밋 (강력 권장)**: PHASE A~K와 PI-1~9의 204개 파일이 커밋되지 않았습니다. 새 작업 전에 커밋해 두면 문제가 생겼을 때 되돌릴 기준점이 생깁니다.
2. **단계 이름**: 지시서 PHASE A~M을 `SI-A ~ SI-M`으로 부를지.
3. **권한 기반을 앞당김**: 역할 컬럼·`project_members`·권한 검사 틀을 SI-C에서 먼저 넣고, SI-K에서 관리 화면·조직·승인 정책을 완성. 나중에 넣으면 그때까지 만든 모든 API를 다시 고쳐야 합니다.
4. **추적성 테이블을 앞당김**: `traceability_links`와 검증 서비스를 SI-C에서 만들고, 각 모듈이 처음부터 이를 사용. 조회 엔진·화면은 SI-G.
5. **업무 모델**: WBS는 새 `wbs_items`로 두고, 회의 업무(`action_items`)는 그대로 유지하면서 WBS 항목에 연결(권장). `action_items`를 범용 업무 테이블로 바꾸려면 `meeting_id` NOT NULL을 풀기 위한 테이블 재작성이 필요해 권장하지 않습니다.
6. **DB 엔진**: SI-K까지 SQLite 유지, PostgreSQL 전환은 SI-L에서 결정.
7. **Gantt**: 새 라이브러리 없이 SVG로 직접 구현(권장) vs 오픈소스 라이브러리 도입.
8. **역할·권한 테이블**: 역할 4종을 코드 상수로 시작(권장) vs 처음부터 `roles`·`permissions` 테이블.
