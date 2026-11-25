# PHASE A — 현재 구조·구현 상태 분석과 확장 계획

작성일: 2026-11-25 · 대상: 「Personal AI Work Assistant - Final Architecture & Expansion」 지시서
범위: 분석·계획만 수행했습니다. **소스 코드와 DB는 변경하지 않았습니다.**

## 0. 분석한 현재 환경 (실측)

| 항목 | 값 |
|---|---|
| 하드웨어 | Apple M5 Pro (15코어), 통합 메모리 24GB, macOS 27.2.1, 디스크 여유 761GB |
| Ollama | 0.40.17, `qwen3:14b`(9.3GB, 기본), `gemma3:12b`(8.2GB), `exaone3.5:7.8b`(4.8GB). `OLLAMA_NO_CLOUD=1`, 127.0.0.1 바인딩 |
| STT / 화자 분리 | MLX Whisper `whisper-large-v3-turbo`, pyannote.audio 4.1.1 `community-1`(MPS). 모델은 `models/`에서 오프라인으로 로딩 |
| 코드 규모 | Backend 6,817줄 · Frontend 6,246줄 · 테스트 4,294줄 |
| API | 48개 엔드포인트 (회의 22 · 프로젝트 12 · 문서/메일 7 · 용어집 4 · 기타 3) |
| DB | SQLite(WAL), 테이블 16개. 실제 데이터: 회의 3 · 업무 8 · DOCX 5 · 메일 이력 2 · 작업 17 · 용어집 2 · 프로젝트 0. DB 5.7MB, 저장소 237MB |
| 전문 검색 | SQLite 3.53.1, **FTS5 사용 가능**(아직 미사용) |
| 테스트 | pytest 174 · vitest 26 통과. 통합: PHASE 6 E2E(short·long·recovery·persistence), 폐쇄망 14/14, 프로젝트 메모리 33/33 × 3 |
| Git | 마지막 커밋 PHASE 6-1. **PHASE 8 변경(85개 파일)은 아직 커밋하지 않음** |

## 1. 현재 구현 완료 기능

| 지시서 모듈 | 구현 상태 | 근거 (기존 코드) |
|---|---|---|
| 03 Meeting Agent | ✅ 업로드 검증·전처리·STT·화자 분리·타임라인·과거 회의 검색·비교·회의록·업무/결정 추출·근거 검증·사용자 편집 (지시서 절차 1~12 모두) | `worker/pipeline.py`, `agents/meeting_agent.py`, `agents/review_agent.py`, `services/stt_service.py`, `diarization_service.py` |
| 04 Project Memory | ✅ 과거 결정·미완료 업무·이슈 참조, 연속성 분석, 원본과 AI 메모리 구분(`review_status`), 원본 회의 ID·근거 위치 저장, 승인 기반 반영 | `agents/project_memory_agent.py`, `continuity_agent.py`, `services/memory_service.py`, `history_search.py` |
| 02 Project Management | ✅ CRUD·상태 5종·검색·보관/삭제(회의록 보존)·상세 탭 6개·프로젝트 범위 강제 | `api/projects.py`, `services/project_service.py`, `frontend/src/app/projects` |
| 09 Email Agent | ✅ 회의록 공유 초안, 미리보기·`content_hash` 승인 발송, 첨부 선택, 이력 기록, 키체인 비밀번호 | `services/email_service.py`, `api/emails.py` |
| 문서 출력 | ✅ 회의록 DOCX(8개 항목) | `services/document_service.py` |
| 작업 처리 | ✅ SQLite 작업 대기열(원자적 처리), 재시도, 단계·진행률, 단계별 시간·메모리 기록, 순차 메모리 관리 | `services/job_service.py`, `resource_monitor.py` |
| 오프라인 운영 | ✅ 외부 전송 차단, 모델 오프라인 로딩, wheelhouse, Ollama 백업·복원, 샌드박스 검증 | `app/offline.py`, `services/model_store.py`, `scripts/offline/`, `docs/OFFLINE.md` |
| 01 Dashboard | 🟡 회의 수·처리 중·미완료 업무·최근 회의·문서 (프로젝트·지연 업무·결정·이슈·보고서 없음) | `services/meeting_service.dashboard` |
| 05 Task & Decision | 🟡 업무·결정은 테이블로 관리, 상태 8종, 중복 연결, 결정 변경 이력, 승인 기반 상태 변경. **우선순위·시작일·날짜형 마감일·상태 변경 이력·전체 업무 화면 없음** | `action_items`, `project_decisions`, `/history` 화면 |
| 기타 | ✅ 프로젝트 용어집, 모델 선택, 회의별 화자 이름 지정 | |

## 2. 구현 중인 기능
- **PHASE 7 (로컬 운영: launchd 자동 실행, 로그 순환, 백업)** — 예정만 되어 있고 시작하지 않았습니다. 지시서의 PHASE L에 해당합니다.
- **PHASE 8 커밋** — 기능과 검증은 끝났고 커밋만 남았습니다.

## 3. 미구현 기능

| 모듈 | 없는 것 |
|---|---|
| 06 Knowledge & RAG | 업무 문서 업로드(PDF·DOCX·XLSX·PPTX·TXT·MD), 텍스트 추출, 구조 분석, 청크, FTS5 색인, 임베딩, 벡터 검색, 재정렬, 근거가 붙은 답변 |
| 07 AI Chat | 자연어 질의 → 질문 유형 분류 → 해당 에이전트·검색 호출 → 근거가 붙은 답변, 대화 이력 |
| 08 Report Agent | 주간·월간·프로젝트·회의 결과·이슈 보고서 생성, 기간·프로젝트·담당자 선택, PDF 출력, 수정 이력(버전) |
| 09 Email 확장 | 보고서·프로젝트 현황 메일, 수신자 주소록 |
| 10 Workflow | 단계별 정의·실행, 단계 재시도, 중복 실행 방지(현재는 회의 처리 1종에만 있음), 승인 단계 |
| 공통 | **사용자 인증**, 감사 로그, 데이터 백업·복원 화면, 음성 보존 기간, 모델 Adapter 구조(현재 서비스별로 직접 호출), 프롬프트 템플릿 DB 관리 |
| 프로젝트 | 프로젝트 목표·메모 항목, Documents·Reports 탭 |
| 화면 | 사이드바 11개 메뉴 중 AI Assistant·Tasks·Decisions·Issues·Documents·Reports·Workflow 없음 |

## 4. 재사용할 부분

- **회의 처리 전체**(`pipeline.py` → STT → 화자 분리 → 과거 참조 → LLM → 검증): 그대로 두고 Workflow의 한 단계로 감쌉니다.
- **LLM 호출 `llm_service.chat_json`**: JSON 스키마 강제, 재시도, 호출 로그, 클라우드 차단 기능이 이미 있습니다. 이 위에 `LLMProvider` 인터페이스만 얹습니다.
- **검증 계층**(`review_agent`, `project_memory_agent.verify`, `continuity_agent`): 근거 문장 기준 판정, 데이터 블록 격리, 지시 주입 방지 방식을 RAG 답변 검증에도 그대로 씁니다.
- **승인 모델**(`memory_service`의 제안 → 승인/반려 → 반영, 이메일 `content_hash` 확인): 업무 상태 변경·보고서 확정·발송·Workflow 승인 단계의 공통 패턴으로 일반화합니다.
- **검색**(`history_search` BM25, 평가셋): 1차 검색기로 유지하고, FTS5·벡터를 하이브리드로 추가합니다. 평가 하네스로 개선 여부를 측정합니다.
- **DB 이전 방식**(`_add_missing_columns`): nullable 컬럼 추가와 외래키·인덱스 적용을 계속 씁니다. 다만 FTS5 가상 테이블·트리거는 새 방식이 필요합니다(6장).
- **작업 대기열**(`jobs`, `job_service.claim_next`): 원자적 처리, 하나만 실행, 재시도가 있습니다. `ai_jobs`를 새로 만들지 않고 `jobs`에 종류(`kind`)와 단계를 추가합니다.
- **`document_chunks`**(PHASE 8에서 만들었고 비어 있음): 회의록과 업무 문서의 청크·임베딩 저장소로 사용합니다.
- **테스트 자산**: 격리 실행기(`run-offline-test.sh`, 실제 DB 보호), 합성 시나리오, 평가셋, 샌드박스.
- **화면**: `ui.tsx` 공통 컴포넌트, `SourceChip`(근거 링크), 승인 패널, 프로젝트 선택기를 새 메뉴에서 재사용합니다.

## 5. 개선이 필요한 아키텍처

| 항목 | 현재 | 제안 | 위험·영향 |
|---|---|---|---|
| 디렉터리 | `services/`에 파일이 평평하게 모여 있음 (19개) | **기존 파일은 옮기지 않습니다.** 새 모듈만 `services/knowledge/`, `report/`, `workflow/`, `ai/embedding/` 같은 하위 패키지로 추가합니다 | 지시서 권장 구조로 전면 이동하면 import 경로 수백 곳이 바뀌어 회귀 위험이 큽니다. 원하시면 PHASE M 이후 별도로 진행합니다(승인 필요) |
| 모델 Adapter | LLM·STT·화자 분리 서비스가 각 라이브러리를 직접 호출 | `ai/` 아래에 `LLMProvider`·`STTProvider`·`DiarizationProvider`·`EmbeddingProvider` 인터페이스를 두고, 기존 서비스를 첫 구현체로 등록 | 기존 함수 이름과 동작은 유지합니다 |
| Repository 계층 | 서비스가 SQLAlchemy를 직접 사용 | 새 모듈부터 repository를 도입하고, 기존 서비스는 필요할 때만 바꿉니다 | 일괄 변경하지 않습니다 |
| 작업 종류 | `jobs`는 회의 분석 전용 | `jobs.kind`(meeting_analysis·document_index·report·workflow_step)와 `job_steps` 추가 | 기존 작업은 kind=meeting_analysis로 봅니다 |
| 인증 | 없음 (Frontend가 LAN에 열려 있음) | 로컬 계정 1개 + 세션 쿠키(Next.js 미들웨어 + Backend 검증), LAN 접근 제어 | 첫 로그인 설정이 필요합니다. 기존 화면 흐름 앞에 로그인 단계가 추가됩니다 |

## 6. DB 변경과 마이그레이션 계획

원칙: **추가만 하고, 기존 컬럼·데이터는 바꾸거나 지우지 않습니다.** 변경 전에 매번 `database/backups/`로 백업하고 복사본으로 먼저 검증합니다.

| 지시서 테이블 | 현재 | 계획 |
|---|---|---|
| projects | ✅ | `goal`, `memo` (nullable) 추가 |
| meetings / meeting_transcripts / meeting_minutes / meeting_relations | ✅ (`transcripts` 이름) | 재사용. `meeting_participants`는 현재 `attendees` JSON으로 충분해 보류(인물 관리가 필요해지면 도입) |
| project_decisions / project_issues / project_memory | ✅ | 재사용 |
| action_items | ✅ (상태 8종) | `priority`, `start_date`, `due_date`(날짜형 — 기존 `deadline` 문자열은 원문 표현 그대로 보존), `blocked_reason` 추가 |
| action_item_history | ❌ | 신규: 상태·담당자·마감일 변경 이력(누가·언제·이전값·새값·근거: 사용자/승인 제안 ID) |
| **documents** | ⚠️ **이미 "생성된 DOCX" 테이블로 사용 중** | 업무 문서는 **새 테이블 `knowledge_documents`** 로 분리합니다. 이름을 합치면 의미와 삭제 흐름이 섞입니다 |
| document_chunks | ✅ (비어 있음) | 재사용. `source_kind`(meeting/knowledge), `page`/`timestamp` 위치 추가 |
| document_embeddings | ❌ | `document_chunks.embedding`(BLOB) 컬럼이 이미 있어, 모델 정보 컬럼만 추가하고 별도 테이블은 만들지 않음 |
| (FTS5) | ❌ | 신규 가상 테이블 `chunks_fts` + 동기화 트리거. 기존 마이그레이션 함수가 만들 수 없어 **버전 기반 마이그레이션 스크립트**(`migrations/NNN_*.py` + `schema_version` 표) 도입 |
| reports / report_versions | ❌ | 신규 |
| email_history | ✅ | `report_id` 추가 |
| ai_jobs / ai_job_steps | ⚠️ `jobs` 있음 | `jobs`를 확장(`kind`, `payload`) + `job_steps` 신규 |
| ai_model_configs / prompt_templates | 부분 (`app_settings`, `prompts/*.md` 버전 파일) | 모델 설정은 `app_settings`를 재사용합니다. 프롬프트는 파일(Git으로 버전 관리)을 유지하고, DB 이전은 보류 |
| workflow_definitions / workflow_executions | ❌ | 신규 (정의는 코드로 등록, 실행 이력은 DB) |
| audit_logs | ❌ | 신규: 승인·발송·삭제·상태 변경·로그인 |
| app_settings | ✅ | 재사용 |
| (인증) | ❌ | 신규 `users`, `sessions` |

## 7. 예상되는 기술적 위험

| 위험 | 영향 | 대응 |
|---|---|---|
| **메모리 24GB**: LLM 10.3GB + 임베딩 모델(예: bge-m3 약 1.2GB) + 화자 분리 최대 4.9GB | 동시에 올라가면 압박 | 지금처럼 순차 실행하고 단계마다 해제합니다. 문서 색인은 회의 처리와 같은 대기열에서 하나씩 처리합니다 |
| **한국어 임베딩 품질** | RAG 정확도 | 기존 평가셋 방식으로 FTS5/BM25 단독과 하이브리드를 비교한 뒤 도입 여부를 결정합니다 |
| **신규 라이브러리·모델 다운로드** (임베딩 모델, `pypdf`, `openpyxl`, `python-pptx`) | 폐쇄망 반입 목록이 늘어남 | 각각 필요성을 설명하고 승인받은 뒤 wheelhouse·Ollama 백업에 추가합니다. **PyMuPDF는 AGPL 라이선스라 기본 후보에서 제외** |
| 스캔 PDF(이미지) | 텍스트 추출 불가 | 1차는 "텍스트 없음"으로 표시합니다. OCR은 별도 검토 |
| **업무 상태 체계 충돌**: 지시서 TODO/BLOCKED vs 현재 PENDING/DELAYED/ON_HOLD/DONE… | 기존 데이터·화면 | **결정 필요** — 아래 10장 |
| 14B 모델의 출력이 실행마다 크게 달라짐 (PHASE 8에서 확인) | Chat·보고서 품질 | 근거 블록 격리 + 사후 검증 + 근거 표시 + 사용자 확정 패턴을 그대로 적용합니다 |
| Chat의 지시 주입 (업로드 문서 속 명령) | 오동작 | 문서를 데이터 블록으로 격리하고, Chat은 읽기 전용 도구만 쓰게 합니다. 상태 변경은 제안으로만 처리합니다 |
| 인증 도입 | 기존 흐름이 바뀜 | 로컬 계정 1개, 첫 설정 화면, 키체인 사용 |
| 범위 확대에 따른 회귀 | 기존 기능 | 기존 테스트 174개와 통합 테스트를 단계마다 다시 실행 |

## 8. 최종 아키텍처 구성도

```mermaid
flowchart TB
  subgraph LAN["LAN (사용자 브라우저)"]
    UI["Next.js :3000<br/>Dashboard · AI Assistant · Projects · Meetings · Tasks<br/>Decisions · Issues · Documents · Reports · Workflow · Settings"]
  end
  subgraph Mac["Mac mini (localhost only)"]
    API["FastAPI :8000<br/>인증·감사 로그·프로젝트 범위 강제"]
    subgraph Agents["Agents (판단)"]
      ORCH["Chat Orchestrator<br/>질문 분류 → 도구 호출"]
      MA["Meeting ✅"]; PMA["Project Memory ✅"]; TA["Task/Decision 🟡"]
      KA["Knowledge/RAG ❌"]; RA["Report ❌"]; EA["Email ✅/확장"]; RV["Review/검증 ✅"]
    end
    subgraph Services["Services (업무 로직) + Repository"]
      SVC["meeting · project · task · knowledge · report · email · workflow · approval"]
    end
    subgraph AI["AI Adapters"]
      LLM["LLMProvider → Ollama qwen3:14b"]; STT["STTProvider → MLX Whisper"]
      DIA["DiarizationProvider → pyannote"]; EMB["EmbeddingProvider → (승인 후) 로컬 임베딩"]
    end
    WK["Worker (jobs + job_steps)<br/>순차 실행 · 재시도 · 메모리 해제"]
    subgraph Data["Data"]
      DB[("SQLite<br/>+ FTS5 + 벡터(BLOB)")]; FS[("storage/<br/>음성·문서·결과물")]
    end
  end
  SMTP["내부 SMTP 릴레이"]
  UI -->|"/api 프록시"| API --> Agents --> Services --> Data
  Agents --> AI
  API --> WK --> Agents
  EA -.->|"사용자 승인 후"| SMTP
```

## 9. 단계별 개발 계획 (지시서 순서 유지)

| PHASE | 내용 | 주요 산출물 | 선행 조건 |
|---|---|---|---|
| **B** | 아키텍처·DB 설계 확정 | 테이블 정의서, API 목록, 상태 체계 결정, 라이브러리·모델 승인 목록 | 10장 결정 사항 |
| **C** | 공통 기반 | 버전 기반 마이그레이션(+FTS5), `audit_logs`, 승인 공통화, AI Adapter 인터페이스, `jobs.kind`·`job_steps`, **로컬 인증** | B |
| **D** | Project 보완 | 목표·메모 항목, Documents·Reports 탭(빈 상태), 메모리 화면 개선 | C |
| **E** | Task·Decision·Issue 통합 | 업무 우선순위·날짜형 마감일·상태 이력, 지연 탐지(마감일 기준), 전체 Tasks/Decisions/Issues 화면(필터·근거 링크·승인/반려) | C |
| **F** | Knowledge·RAG | 문서 업로드·추출·청크·FTS5 → (평가 후) 임베딩·하이브리드 검색, 근거 붙은 검색 API | C, 라이브러리 승인 |
| **G** | AI Chat | 질문 분류 → 검색 도구 → 근거가 붙은 답변, 근거 부족 시 "확인 불가" 표시, 대화 이력 | F |
| **H** | Report Agent | 주간·월간·프로젝트·이슈 보고서 초안, DOCX(기존 엔진)·PDF, 버전 관리 | E, F |
| **I** | Email 확장 | 보고서·현황 메일, 주소록, 기존 승인 발송 재사용 | H |
| **J** | Workflow | 정의·실행·단계 재시도·중복 방지·승인 단계, 회의 처리 이전 | C, H, I |
| **K** | Dashboard·UI 통합 | 11개 메뉴, 지시서 대시보드 항목 전부, 시각화 | E~J |
| **L** | 성능·오프라인 운영 | (기존 PHASE 7) launchd, 백업·복원, 로그 순환, 음성 보존 기간, 메모리·긴 회의 실측, 반입 목록 갱신 | 전체 |
| **M** | 통합 테스트·최종 검증 | 지시서 11장 테스트 전체, 폐쇄망 재검증, 회귀 | 전체 |

## 10. 우선순위·예상 작업량과 사용자 결정 사항

예상 작업량은 상대 규모로 표시했습니다(S: 지금까지의 PHASE 8 한 단계 정도 · M: 2~3단계 · L: 4단계 이상).

| 순위 | PHASE | 규모 | 이유 |
|---|---|---|---|
| 1 | B·C (설계·공통 기반, 인증 포함) | M | 이후 모든 기능의 바탕. 인증은 LAN 노출 위험을 줄입니다 |
| 2 | E (업무·결정·이슈) | M | 이미 있는 데이터를 바로 활용하며 사용 빈도가 가장 높습니다 |
| 3 | F (Knowledge/RAG) | L | 새 라이브러리·모델과 품질 평가가 필요합니다 |
| 4 | H (보고서) | M | 주간보고는 E의 데이터만으로도 1차 구현 가능 |
| 5 | G (Chat) | M~L | F가 있어야 근거가 붙은 답변이 가능합니다 |
| 6 | K (대시보드·메뉴 통합) | M | |
| 7 | I·J (메일 확장·Workflow) | M | 기존 승인 발송과 작업 대기열을 일반화합니다 |
| 8 | L·M (운영·최종 검증) | M | |

**PHASE B 시작 전에 결정이 필요한 사항**
1. **PHASE 8 커밋** — 현재 85개 파일이 커밋되지 않았습니다. PHASE B 전에 커밋을 권장합니다.
2. **업무 상태 체계** — 지시서는 TODO/IN_PROGRESS/BLOCKED/COMPLETED/CANCELLED, 현재는 PENDING/IN_PROGRESS/DONE/COMPLETED/DELAYED/ON_HOLD/CANCELLED/UNKNOWN입니다.
   - 권장: **저장 값은 그대로 두고** 지시서 5종으로 보이게 매핑합니다(PENDING→TODO, ON_HOLD→BLOCKED, DONE→COMPLETED).
   - 지연(DELAYED)은 상태 대신 "마감일 지남" 표시로 계산하고, UNKNOWN은 "확인 필요"로 둡니다.
   - 저장 값까지 바꾸려면 기존 데이터를 변환해야 하므로 별도 승인이 필요합니다.
3. **디렉터리 구조** — 권장: 기존 파일은 그대로 두고 새 모듈만 권장 구조로 추가합니다. 전면 이동은 하지 않습니다.
4. **새 라이브러리와 모델(각각 승인 필요)**
   - 문서 추출: `pypdf`(BSD), `openpyxl`(MIT), `python-pptx`(MIT). DOCX는 기존 `python-docx`로 처리
   - 임베딩: Ollama `bge-m3`(약 1.2GB, 다국어·한국어) 후보. FTS5만으로 먼저 구현하고 평가 후 다운로드 여부를 결정합니다
5. **인증 도입 시점** — 권장: PHASE C (LAN 노출 상태가 계속되는 것을 줄이기 위해)
