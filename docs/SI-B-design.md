# SI-B — 도메인·DB 상세 설계

작성일: 2026-11-26 · 전제: [SI-A 분석](SI-A-analysis.md)의 권장안 승인(2026-11-26)
범위: 설계 문서와 설계 검증 실험만 진행했습니다. **기능 코드와 DB는 변경하지 않았습니다.** 기존 변경분은 `168b998`로 커밋했습니다(로컬, push 안 함).

## 0. 승인된 결정

| # | 결정 | 반영 |
|---|---|---|
| 1 | 기존 변경분 먼저 커밋 | `168b998` (251개 파일, 비밀정보·실제 회의 데이터 없음 확인) |
| 2 | 단계 이름 SI-A ~ SI-M | 이 문서부터 사용 |
| 3 | 권한 기반을 SI-C로 앞당김 | §3 |
| 4 | 추적성 테이블을 SI-C로 앞당김 | §5 |
| 5 | WBS는 새 테이블, 회의 업무는 유지하고 연결 | §2-3 |
| 6 | SI-K까지 SQLite 유지 | §1 이식성 규칙 |
| 7 | Gantt는 SVG 직접 구현 | §8 |
| 8 | 역할 4종은 코드 상수 | §3 |

## 1. 계층·디렉터리·공통 규칙

기존 계층(`api → services → (agents → ai)`, worker는 작업 대기열)을 그대로 씁니다. 기존 파일은 옮기지 않고 새 모듈만 추가합니다.

```
backend/app/
  models/__init__.py        # 기존 42개 모델 (변경: users·projects·action_items 컬럼 추가만)
  models/si.py              # 신규 모델 — __init__.py 끝에서 import (create_all 대상)
  core/access.py            # SI-C 역할·권한 검사 (require, visible_projects)
  services/si/
    ids.py                  # 프로젝트별 번호 발급 (REQ-001 …)
    history.py              # 신규 객체 공통 변경 이력
    trace.py                # 추적성 연결 생성·검증·조회 (SI-C 기반, SI-G 엔진)
    portfolio.py  project_org.py  wbs.py  requirement.py  change.py
    deliverable.py  quality.py
  api/si_*.py               # 모듈별 라우터
backend/migrations/0004_…   # 단계별 데이터 마이그레이션
frontend/src/app/{portfolio,requirements,change-requests,quality,admin}/
frontend/src/components/si/
```

**공통 규칙 (신규 코드)**
- 모든 신규 업무 테이블에는 `project_id`(NOT NULL, FK)가 있고, 조회 함수는 `project_id`를 반드시 받습니다(기존 프로젝트 범위 원칙).
- 삭제는 `deleted_at`(소프트 삭제) + 감사 로그. 하드 삭제 API는 만들지 않습니다.
- 변경은 공통 이력 테이블 `entity_history`에 필드 단위로 남깁니다(기존 `action_item_history`는 그대로 사용).
- **PostgreSQL 이식성**: 신규 코드는 SQLAlchemy 표준 문법만 씁니다. `INSERT OR IGNORE`·FTS5·`PRAGMA`는 신규 코드에서 쓰지 않습니다(마이그레이션 파일 제외). JSON은 SQLAlchemy `JSON`, 시각은 기존 `UTCDateTime`.
- AI가 만든 데이터는 `origin`(USER / AI / RULE / MIGRATED)과 확인 상태로 구분하고, 사용자가 확인하기 전에는 확정 데이터에 섞지 않습니다.

## 2. 테이블 설계

표기: **PK** 32자 hex 문자열(`new_id`, 기존과 동일) · `FK→x (ondelete)` · `?` nullable

### 2-1. 기존 테이블 확장 (nullable 컬럼 추가만 — `_add_missing_columns`가 자동 추가)

| 테이블 | 추가 컬럼 | 비고 |
|---|---|---|
| users | `role?`(ADMIN/PM/PL/MEMBER), `display_name?`, `email?`, `organization_id?` FK→organizations(SET NULL) | 0004에서 기존 사용자 `role='ADMIN'`. NULL은 MEMBER로 취급 |
| projects | `scope?`(수행 범위), `current_phase_id?` FK→project_phases(SET NULL), `closed_at?`, `closing_note?` | 기존 `manager`(문자열)는 유지. PM/PL은 `project_members`가 기준 |
| action_items | `wbs_item_id?` FK→wbs_items(SET NULL) | 회의 업무를 WBS에 연결. 기존 응답 형식 유지(필드만 추가) |

### 2-2. 조직·프로젝트 조직 (SI-C)

**organizations** — id, `name`, `code?` UNIQUE, `parent_id?` FK→organizations(SET NULL), created_at, deleted_at?

**project_members** — id, `project_id` FK→projects(CASCADE), `user_id` FK→users(CASCADE), `project_role`(PM/PL/MEMBER/TESTER), `responsibility?`(담당 업무 설명), joined_at, left_at?
- UNIQUE(project_id, user_id). 탈퇴는 `left_at` 기록(행 삭제 안 함).

**project_phases** — id, `project_id` FK(CASCADE), `name`, `seq`, `planned_start?`, `planned_end?`, `actual_start?`, `actual_end?`, `status`(PLANNED/IN_PROGRESS/DONE)
- 기본 단계 템플릿: 착수 · 분석 · 설계 · 개발 · 테스트 · 이행 · 종료(프로젝트 생성 시 선택 적용).

### 2-3. WBS & Schedule (SI-D)

**wbs_items**
| 컬럼 | 설명 |
|---|---|
| id, `project_id` FK(CASCADE), `parent_id?` FK→wbs_items(RESTRICT) | 계층. 하위가 있으면 소프트 삭제만 가능 |
| `phase_id?` FK→project_phases(SET NULL) | |
| `wbs_code` | 표시용 번호(1, 1.2, 1.2.3) — 위치 변경 시 재계산, UNIQUE(project_id, wbs_code) 아님(재계산 중 충돌 방지) |
| `seq` | 형제 간 순서 |
| `title`, `description?` | |
| `kind` | TASK / MILESTONE (하위가 있는 TASK는 '요약 작업'으로 계산) |
| `assignee_user_id?` FK→users(SET NULL), `assignee_name?` | 기존 업무처럼 사람 이름만 아는 경우 대비 |
| `planned_start?`, `planned_end?`, `actual_start?`, `actual_end?` | MILESTONE은 planned_end만 |
| `baseline_start?`, `baseline_end?` | 승인된 기준 일정(일정 변경 확정 시에만 바뀜) |
| `progress`(0~100) | 말단 작업만 입력. 요약 작업은 하위의 계획 기간 가중 평균으로 계산(저장 안 함) |
| `status` | NOT_STARTED / IN_PROGRESS / DONE / ON_HOLD / CANCELLED |
| `weight?` | 진행률 가중치(없으면 계획 기간 일수) |
| created_at, updated_at, created_by, deleted_at? | |

**wbs_dependencies** — id, `project_id`, `predecessor_id`·`successor_id` FK→wbs_items(CASCADE), `dep_type`(FS/SS/FF/SF, 기본 FS), `lag_days`(기본 0)
- UNIQUE(predecessor_id, successor_id), 자기 자신 금지, 같은 프로젝트만, **추가 전 순환 검사**(재귀 CTE, §9 실험).

**지연 판정(저장하지 않고 계산)**: 오늘 > planned_end 이고 DONE/CANCELLED가 아님 → 지연. 계획 대비 진행률 부족(경과율 − 진행률 ≥ 임계값) → 지연 위험. 선행 작업 지연으로 후행 시작일이 밀림 → 연쇄 지연. 결과는 기존 `risk_signals`에 신호 종류로 추가.

**업무와 WBS의 관계**: `action_items`(회의 업무)는 그대로 업무 화면의 대상입니다. `wbs_item_id`로 WBS 말단 작업에 연결되면 WBS 화면에 '관련 회의 업무'로 보이지만, 회의 업무 상태가 WBS 진행률을 자동으로 바꾸지는 않습니다(사용자가 갱신).

### 2-4. Requirement · Change Request (SI-E)

**requirements**
| 컬럼 | 설명 |
|---|---|
| id, `project_id` FK(RESTRICT) | 요구사항이 있는 프로젝트는 하드 삭제 불가 |
| `req_no`(정수), `req_code`(예: REQ-001) | UNIQUE(project_id, req_no). 번호는 재사용하지 않음(소프트 삭제 포함 최대값+1) |
| `title`, `description`, `acceptance_criteria?` | |
| `category` | FUNCTIONAL / NON_FUNCTIONAL / INTERFACE / DATA / SECURITY / PERFORMANCE / OTHER |
| `priority` | HIGH / MEDIUM / LOW |
| `owner_user_id?`, `owner_name?` | |
| `status` | 지시서 8종 (§4-1) |
| `current_version` | 1부터 |
| `source` | MANUAL / MEETING / DOCUMENT / CHANGE_REQUEST, `source_ref?`(JSON: 회의 id·발언 시점 등) |
| `approval_request_id?` FK→approval_requests(SET NULL) | 진행 중인 승인 |
| created_at, updated_at, created_by, deleted_at? | |

**requirement_versions** — id, `requirement_id` FK(CASCADE), `version`, `snapshot`(JSON: title·description·acceptance·category·priority), `change_reason`, `change_request_id?` FK→change_requests(SET NULL), created_by, created_at · UNIQUE(requirement_id, version)
- 승인된 요구사항의 내용 변경은 새 버전을 만들고, 상태를 REVIEW로 되돌립니다(§4-1).

**change_requests**
| 컬럼 | 설명 |
|---|---|
| id, `project_id` FK(RESTRICT), `cr_no`, `cr_code`(CR-001) | UNIQUE(project_id, cr_no) |
| `title`, `cr_type` | SCOPE_ADD / SCOPE_CHANGE / SCOPE_REMOVE / SCHEDULE / TECHNICAL / OTHER |
| `reason`, `description`, `before_text?`, `after_text?` | 변경 전후 비교 |
| `requester_name`, `requested_at`, `requested_by?` FK→users | 고객 요청자는 사용자가 아닐 수 있어 이름 저장 |
| `status` | §4-2 |
| `approval_request_id?`, `decided_by?`, `decided_at?`, `decision_note?` | |
| `source`, `source_ref?` | MANUAL / MEETING |
| `impact_job_id?` FK→background_jobs(SET NULL) | AI 영향 분석 작업 |
| created_at, updated_at, deleted_at? | |

**change_impacts** — id, `change_request_id` FK(CASCADE), `target_type`, `target_id`, `impact_kind`(MODIFY/ADD/REMOVE/RETEST/RESCHEDULE/REVIEW), `description`, `origin`(AI/USER/RULE), `confidence?`(0~1, AI만), `evidence`(JSON: 근거 연결 경로·문서 위치), `status`(PROPOSED/CONFIRMED/DISMISSED), `confirmed_by?`, `confirmed_at?`, created_at
- UNIQUE(change_request_id, target_type, target_id). 확인(CONFIRMED)된 영향만 CR 승인 시 `CHANGED_BY` 추적성 연결로 바뀝니다.

### 2-5. Deliverable (SI-F)

**deliverable_types** — id, `code` UNIQUE, `name`, `default_phase?`(단계 이름), `required_default`(bool), `seq`, `active`, `project_id?`(NULL=공통 유형)
- 0005에서 지시서 예시 13종을 공통 유형으로 등록(INSERT만, 이미 있으면 건너뜀).

**deliverables** — id, `project_id` FK(RESTRICT), `type_id` FK→deliverable_types(RESTRICT), `title`, `phase_id?`, `author_*`, `reviewer_*`, `approver_*`(각 user_id? + name?), `due_date?`, `status`(§4-4), `required`(bool), `current_version`(0=파일 없음), `submitted_at?`, `approval_request_id?`, created_at, updated_at, deleted_at?

**deliverable_versions** — id, `deliverable_id` FK(CASCADE), `version`, `knowledge_document_id` FK→knowledge_documents(RESTRICT), `note`, created_by, created_at · UNIQUE(deliverable_id, version)
- 파일 저장·텍스트 추출·검색 색인은 기존 지식 문서 기능이 담당합니다. 산출물은 '어떤 파일이 몇 번째 버전인지'와 결재 정보만 관리합니다.

### 2-6. Test & Quality (SI-I)

**test_cases** — id, `project_id` FK(RESTRICT), `tc_no`, `tc_code`(TC-001), `title`, `precondition?`, `steps`(JSON 목록), `expected`, `test_level`(UNIT/INTEGRATION/SYSTEM/UAT), `priority`, `owner_*`, `status`(ACTIVE/DEPRECATED), created_at, updated_at, deleted_at? · UNIQUE(project_id, tc_no)

**test_runs**(테스트 차수·계획) — id, `project_id`, `name`(예: 통합테스트 1차), `test_level`, `planned_start?`, `planned_end?`, `status`(PLANNED/IN_PROGRESS/DONE), `owner_*`, created_at

**test_results** — id, `test_run_id` FK(CASCADE), `test_case_id` FK(RESTRICT), `attempt`(1부터), `result`(PASS/FAIL/BLOCKED/NOT_RUN), `executed_by_*`, `executed_at?`, `note?`, `evidence_document_id?` FK→knowledge_documents(SET NULL)
- UNIQUE(test_run_id, test_case_id, attempt). 차수 안의 최신 attempt가 그 차수의 결과입니다(재수행 이력 보존).

**defects** — id, `project_id` FK(RESTRICT), `df_no`, `df_code`(DF-001), `title`, `description`, `steps_to_reproduce?`, `severity`(CRITICAL/MAJOR/MINOR/TRIVIAL), `priority`, `status`(§4-5), `assignee_*`, `found_in_result_id?` FK→test_results(SET NULL), `resolved_at?`, `reopen_count`, created_at, updated_at, deleted_at? · UNIQUE(project_id, df_no)
- 결함(defect)과 프로젝트 이슈(project_issues)는 분리합니다. 결함은 테스트에서 발견된 제품 결함, 이슈는 프로젝트 운영상의 문제입니다.

### 2-7. 공통 (SI-C)

**traceability_links** — §5

**entity_history** — id, `project_id`, `target_type`, `target_id`, `field`, `old_value?`, `new_value?`, `changed_by`, `source`(USER/APPROVAL/CHANGE_REQUEST/SYSTEM), `evidence?`, `at` · INDEX(target_type, target_id)

**report_templates** (SI-J) — id, `kind`, `name`, `project_id?`, `sections`(JSON: key·제목·데이터 출처), `docx_template_document_id?` FK→knowledge_documents(SET NULL), `active`, created_by, created_at

**합계: 신규 19개 테이블, 기존 3개 테이블 컬럼 추가.** 기존 테이블 삭제·재작성·타입 변경 없음.

### 2-8. 번호 발급 (`services/si/ids.py`)

`next_no(db, Model, project_id)` = 해당 프로젝트의 최대 번호(소프트 삭제 포함) + 1. 동시에 두 명이 등록해 UNIQUE 충돌이 나면 최대 3회 다시 시도합니다. 코드 문자열(`REQ-001`)은 발급 시 저장하고 바꾸지 않습니다(프로젝트 코드가 바뀌어도 요구사항 ID 유지). 화면에서는 `{프로젝트 코드}-REQ-001`로 표시합니다.

## 3. 역할·권한 (SI-C 기반, SI-K 완성)

### 3-1. 두 단계 역할
- **시스템 역할** `users.role`: ADMIN / PM / PL / MEMBER. ADMIN은 모든 프로젝트·관리 기능.
- **프로젝트 역할** `project_members.project_role`: PM / PL / MEMBER / TESTER. 프로젝트 안의 권한은 **프로젝트 역할로 판단**합니다. 시스템 역할 PM은 '프로젝트를 새로 만들 수 있음'만 뜻합니다.
- 멤버가 아닌 프로젝트는 보이지 않습니다(ADMIN 제외).

### 3-2. 권한표 (코드 상수 `core/access.py`)

| 권한 | ADMIN | PM | PL | MEMBER | TESTER |
|---|:-:|:-:|:-:|:-:|:-:|
| 프로젝트 조회 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 프로젝트 정보·멤버·단계 수정, 종료 | ✅ | ✅ | | | |
| WBS 편집(구조·일정) | ✅ | ✅ | ✅ | | |
| 배정된 WBS·업무 진행률·상태 갱신 | ✅ | ✅ | ✅ | 본인 것 | 본인 것 |
| 기준 일정(baseline) 변경 확정 | ✅ | ✅ | | | |
| 요구사항 등록·수정 | ✅ | ✅ | ✅ | | |
| 요구사항 승인 | ✅ | ✅ | ✅* | | |
| 변경 요청 등록 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 변경 요청 승인·영향 확정 | ✅ | ✅ | | | |
| 산출물 등록·버전 추가 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 산출물 승인 | ✅ | 지정 승인자 또는 PM | 지정 승인자 | 지정 승인자 | |
| 테스트 케이스·차수 관리 | ✅ | ✅ | ✅ | | ✅ |
| 테스트 결과·결함 등록 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 회의록 등록 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 추적성 연결 생성 / AI 제안 연결 확정 | ✅ | ✅ | ✅ | 생성만 | 생성만 |
| 보고서 생성·확정 | ✅ | ✅ | ✅(확정 제외) | | |
| 사용자·조직·설정·백업 | ✅ | | | | |

\* 승인 정책(`app_settings.approval_policy`)으로 'PL도 요구사항 승인 가능'을 끌 수 있습니다(SI-K 화면, SI-C는 기본값 고정).

### 3-3. 적용 방식
- `require(perm)` FastAPI 의존성: 경로의 `project_id`(또는 대상 객체의 project_id)로 프로젝트 역할을 찾아 검사합니다. 실패하면 403, 감사 로그에 `ACCESS_DENIED`.
- `visible_projects(user)`: 목록·검색·대시보드·AI 질의가 볼 수 있는 프로젝트 범위. **AI 어시스턴트·검색도 이 범위로 제한**합니다(권한 없는 프로젝트의 회의록이 답변에 섞이지 않게).
- **SI-C**: 신규 API 전부 + 프로젝트 API에 적용. 기존 사용자는 ADMIN이라 지금 동작은 바뀌지 않습니다.
- **SI-K**: 나머지 기존 API(회의·업무·문서·보고서·메일·AI)에 적용하고, `test_every_api_route_needs_a_session`처럼 **모든 경로에 권한이 선언되었는지** 검사하는 테스트를 추가합니다. 이 시점에 사용자 추가 화면을 엽니다(그 전까지는 사용자 1명이라 권한 우회 위험 없음).
- 본인 승인: 사용자 1명인 동안은 허용, SI-K 승인 정책에서 '요청자 본인 승인 금지'를 선택할 수 있게 합니다.

## 4. 상태 전이

모든 전이는 사람이 실행합니다. AI는 전이를 실행하지 않고 '제안'만 만듭니다(지시서 9장). 승인이 필요한 전이는 기존 `approval_requests`(대상 지문 확인, 승인 후 적용, 감사)를 씁니다 — 현재 등록된 실제 처리기가 없고 테스트에서만 쓰이므로, SI-E가 첫 실사용입니다.

### 4-1. 요구사항
```
DRAFT → REVIEW → (승인 요청) → APPROVED → IN_PROGRESS → IMPLEMENTED → VERIFIED
  ↘ REJECTED (REVIEW에서)     ↘ DEFERRED (DRAFT·REVIEW·APPROVED에서) → REVIEW
APPROVED 이후 내용 변경 → 새 버전 + REVIEW (변경 요청과 연결 권장)
```
- APPROVED·REJECTED는 승인 요청을 통해서만.
- VERIFIED: `VALIDATES` 연결된 테스트 케이스 중 최신 결과가 PASS인 것이 하나 이상 있어야 함. 없으면 사유를 적어야 진행(감사 기록).
- IMPLEMENTED/VERIFIED에서 되돌리기는 PM만, 사유 필수.

### 4-2. 변경 요청
```
DRAFT → SUBMITTED → ANALYZING(AI 영향 분석, 선택) → REVIEW → APPROVED → IMPLEMENTED
                                                    ↘ REJECTED      DRAFT·SUBMITTED → WITHDRAWN
```
- 승인 시: 확인된 영향만 `CHANGED_BY` 연결 생성, 관련 요구사항은 새 버전 초안 생성(자동 승인 아님), 일정 영향은 WBS 기준 일정 변경 '제안'으로 등록.

### 4-3. WBS
NOT_STARTED → IN_PROGRESS → DONE, 어느 상태에서든 ON_HOLD / CANCELLED. DONE 처리 시 진행률 100. 기준 일정 변경은 승인 요청(PM).

### 4-4. 산출물
PLANNED → WRITING → REVIEW → (승인 요청) APPROVED → SUBMITTED, REVIEW → REJECTED(반려) → WRITING. 새 버전 업로드 시 APPROVED/SUBMITTED였다면 REVIEW로.

### 4-5. 결함
NEW → OPEN → IN_PROGRESS → RESOLVED → VERIFIED → CLOSED, RESOLVED/VERIFIED/CLOSED → REOPENED(`reopen_count`+1) → IN_PROGRESS, NEW/OPEN → REJECTED.

## 5. 추적성 (Traceability)

### 5-1. 테이블 `traceability_links`
| 컬럼 | 설명 |
|---|---|
| id, `project_id` FK(CASCADE) | |
| `source_type`, `source_id`, `target_type`, `target_id` | 객체 유형은 아래 11종 |
| `relation_type` | 9종 |
| `created_at`, `created_by` | |
| `evidence_reference?` | JSON: `{meeting_id, timestamp}`, `{document_id, page}`, `{finding_id}` 등 |
| `confidence?` | AI·규칙 연결만(0~1) |
| `approval_status` | CONFIRMED / PROPOSED / REJECTED — 사용자가 만든 연결은 CONFIRMED, AI가 만든 연결은 PROPOSED |
| `origin` | USER / AI / RULE / SYSTEM |
| `decided_by?`, `decided_at?`, `deleted_at?` | |
- **중복 방지**: UNIQUE(project_id, source_type, source_id, target_type, target_id, relation_type). RELATED_TO는 방향이 없으므로 (유형, id) 순으로 정렬해 저장. 삭제된 연결을 다시 만들면 새 행 대신 기존 행을 되살립니다.

### 5-2. 객체 유형 → 테이블
| 유형 | 테이블 | 유형 | 테이블 |
|---|---|---|---|
| REQUIREMENT | requirements | DECISION | project_decisions (기존) |
| CHANGE_REQUEST | change_requests | ISSUE | project_issues (기존) |
| WBS | wbs_items | DELIVERABLE | deliverables |
| TASK | action_items (기존) | TEST_CASE | test_cases |
| MEETING | meetings (기존) | TEST_RESULT | test_results |
| | | DEFECT | defects |

### 5-3. 허용 관계 (source → target)
| 관계 | 의미 | 허용 조합 |
|---|---|---|
| DERIVED_FROM | ~에서 도출 | REQUIREMENT → MEETING·DECISION·DELIVERABLE·CHANGE_REQUEST·REQUIREMENT · TASK·ISSUE·DECISION → MEETING · DEFECT → TEST_RESULT |
| IMPLEMENTS | ~을 구현 | WBS·TASK·DELIVERABLE → REQUIREMENT · TASK → WBS |
| VALIDATES | ~을 검증 | TEST_CASE → REQUIREMENT · TEST_RESULT → TEST_CASE |
| DEPENDS_ON | ~에 의존 | REQUIREMENT → REQUIREMENT · WBS → WBS · DELIVERABLE → DELIVERABLE |
| CHANGED_BY | ~로 변경됨 | REQUIREMENT·WBS·DELIVERABLE·TEST_CASE·DECISION → CHANGE_REQUEST |
| DISCUSSED_IN | ~에서 논의 | (MEETING 제외 모든 유형) → MEETING |
| APPROVED_BY | ~로 승인 | REQUIREMENT·CHANGE_REQUEST·DELIVERABLE → DECISION·MEETING |
| EVIDENCED_BY | 근거 자료 | (모든 유형) → DELIVERABLE·MEETING·TEST_RESULT |
| RELATED_TO | 관련 | 모든 조합(같은 객체 제외) |

### 5-4. 검증 (`services/si/trace.create_link`)
1. 유형·관계 조합이 §5-3에 있는지
2. 두 객체가 존재하고 삭제되지 않았는지
3. **두 객체 모두 같은 프로젝트**인지 (프로젝트가 없는 회의는 연결 불가)
4. 자기 자신 연결 금지, 중복 금지
5. DEPENDS_ON은 순환 금지
6. 요청한 사용자가 그 프로젝트에서 연결 권한이 있는지

### 5-5. 기존 연결 컬럼 — 복사하지 않고 '파생 연결'로 읽기
| 기존 데이터 | 파생 연결 |
|---|---|
| action_items.meeting_id / project_decisions.meeting_id / project_issues.meeting_id | TASK·DECISION·ISSUE DERIVED_FROM MEETING |
| action_items.related_action_item_id | TASK RELATED_TO TASK |
| action_items.wbs_item_id | TASK IMPLEMENTS WBS |
| project_decisions.previous_decision_id | DECISION RELATED_TO DECISION (변경 이전) |
| project_issues.related_issue_id | ISSUE RELATED_TO ISSUE |
| task_mentions | TASK DISCUSSED_IN MEETING |
| meeting_relations | MEETING RELATED_TO MEETING |
| wbs_dependencies | WBS DEPENDS_ON WBS |
| test_results.test_case_id / defects.found_in_result_id | TEST_RESULT VALIDATES TEST_CASE / DEFECT DERIVED_FROM TEST_RESULT |

조회 API는 저장된 연결 + 파생 연결을 합쳐 돌려주고, 파생 연결은 `origin="SYSTEM"`, 수정·삭제 불가로 표시합니다. 한 곳에서만 관리하므로 어긋날 일이 없습니다.

### 5-6. 끊어진 연결
- 소프트 삭제된 객체를 가리키는 연결은 기본 조회에서 숨깁니다.
- 기존 기능이 회의를 하드 삭제할 때는 그 회의를 가리키는 연결을 함께 지웁니다(회의 삭제 서비스에 한 줄 추가 — 기존 동작 변경 없음).
- 회의를 다른 프로젝트로 옮기거나 연결을 해제하면 그 회의와의 연결이 '프로젝트가 다른 연결'이 됩니다. 이 경우 연결을 지우지 않고 숨긴 뒤 무결성 점검에 표시합니다(회의를 되돌리면 다시 보임).
- `GET /api/projects/{id}/trace/integrity`: 대상이 없는 연결, 프로젝트가 다른 연결을 보고만 합니다(자동 삭제 안 함).

## 6. 마이그레이션 계획

| 번호 | 단계 | 내용 |
|---|---|---|
| — | 각 단계 | 신규 테이블은 `create_all`, 기존 테이블 nullable 컬럼은 `_add_missing_columns`가 생성 |
| 0004 | SI-C | `users.role`이 NULL인 기존 사용자 → ADMIN. 기존 프로젝트마다 그 사용자를 PM 멤버로 등록(멤버가 없어 프로젝트가 안 보이는 일 방지) |
| 0005 | SI-F | 산출물 공통 유형 13종 등록 |
| 0006 | SI-J | 기존 보고서 종류 7종을 기본 템플릿으로 등록(내용은 현재 `kinds.py`와 동일) |

- 모든 마이그레이션은 INSERT·UPDATE(NULL 채우기)만 합니다. 기존 값 덮어쓰기·삭제 없음.
- 실행 전 자동 백업(`database/backups/`)은 기존 기능 그대로.
- 각 마이그레이션은 실제 DB의 **복사본**에 먼저 적용해 결과(건수·integrity)를 확인한 뒤 실제 DB에 적용합니다.

## 7. API 계획 (모두 로그인 + 권한 검사)

| 단계 | API |
|---|---|
| SI-C | `GET /api/portfolio` · `GET/POST/PATCH /api/projects/{id}/members` · `GET/POST/PATCH /api/projects/{id}/phases` · `POST /api/projects/{id}/close` · `GET /api/me/access` · `POST/GET/DELETE /api/projects/{id}/links`, `GET /api/projects/{id}/links/of/{type}/{oid}` |
| SI-D | `GET/POST /api/projects/{id}/wbs`, `PATCH/DELETE /api/wbs/{wid}`, `POST /api/wbs/{wid}/move`, `POST/DELETE /api/projects/{id}/wbs-dependencies`, `GET /api/projects/{id}/schedule`(Gantt 데이터·지연), `POST /api/wbs/{wid}/baseline-change`(승인 요청) |
| SI-E | `/api/projects/{id}/requirements`(CRUD·상태 전이·버전·승인 요청) · `/api/projects/{id}/change-requests`(CRUD·제출·영향 분석 시작·영향 확인/제외·승인 요청) |
| SI-F | `/api/projects/{id}/deliverables`(CRUD·버전 업로드·상태·승인 요청), `GET /api/projects/{id}/deliverables/missing`, `/api/deliverable-types` |
| SI-G | `GET /api/projects/{id}/trace/graph?from=&depth=` · `GET /api/projects/{id}/trace/matrix`(요구사항 × 설계·개발·테스트) · `GET /api/projects/{id}/trace/integrity` · 제안 연결 확정/거절 |
| SI-H | 변경 영향 분석·산출물 검토·요구사항 후보 추출 작업, 프로젝트 간 공통 이슈 |
| SI-I | `/api/projects/{id}/test-cases`, `/test-runs`, `/test-results`, `/defects`, `GET /api/projects/{id}/quality`(커버리지·미검증 요구사항·반복 결함) |
| SI-J | 보고서 종류 추가, `/api/report-templates` |
| SI-K | `/api/admin/users`, `/api/admin/organizations`, `/api/admin/approval-policy`, `/api/admin/backups`(생성·목록·복원 미리보기) |

## 8. 화면·메뉴

기존 화면 주소는 유지하고 메뉴 묶음만 지시서 8장 순서로 바꿉니다.

| 지시서 메뉴 | 화면 |
|---|---|
| Dashboard | `/` (기존, 포트폴리오 요약 카드 추가) |
| Project Portfolio | `/portfolio` (신규: 프로젝트별 진척률·지연·위험·주요 이슈·인력) |
| Project Management | `/projects`, `/projects/[id]` (탭 추가: 조직·단계, WBS, 요구사항, 변경 요청, 산출물, 품질, 추적성) |
| WBS & Schedule | 프로젝트 'WBS' 탭: 트리 표 + SVG Gantt(일·주 단위, 선행 화살표, 기준 일정 막대, 오늘선, 지연 표시) |
| Requirements | `/requirements` (전체 프로젝트, 필터) + 프로젝트 탭 |
| Change Requests | `/change-requests` + 프로젝트 탭 |
| Meetings | `/meetings` (기존 유지) + 회의 상세에 '요구사항·변경 요청 후보' 영역(SI-H) |
| Deliverables | `/documents` 확장(산출물 / 일반 문서 구분) |
| Test & Quality | `/quality` + 프로젝트 탭 |
| AI Project Intelligence | 프로젝트 '인텔리전스' 탭(기존) + `/assistant`(기존) |
| Reports | `/reports` (기존 + 종류·템플릿) |
| Administration | `/settings`(기존) + `/admin`(사용자·조직·승인 정책·백업, SI-K) |

업무·결정사항·이슈·이력·워크플로·메일 메뉴는 'Project Management'와 'Meetings' 아래 하위 메뉴로 그대로 둡니다.

## 9. 설계 검증 실험 (scratchpad, 메모리 DB)

| 실험 | 결과 |
|---|---|
| WBS 3,000개 / 최대 깊이 118 트리를 재귀 CTE로 조회 | 1.1ms |
| 선후행 4,000개에서 순환 검사(재귀 CTE) 200회 | 1.7ms, 기존 간선을 뒤집은 200건 모두 순환으로 판정 |
| 순환이 없는 간선 추가 검사 | 0.0ms, 순환 없음으로 판정 |

SI 프로젝트 1개의 WBS는 보통 수백~수천 개이므로 SQLite 재귀 조회로 충분합니다. 같은 SQL은 PostgreSQL에서도 동작합니다(`WITH RECURSIVE`).

## 10. 단계별 완료 기준

각 단계 공통: 단위 테스트(정상·권한 거부·프로젝트 범위·잘못된 입력), 변이 확인(핵심 규칙을 되돌리면 테스트 실패), 기존 pytest·vitest 전체, 실제 DB 복사본에 마이그레이션 적용 확인, 화면 확인(격리 스택), 단계 끝에 기존 E2E 회귀(실제 앱 약 30분 정지 — 실행 전 알림).

| 단계 | 추가 기준 |
|---|---|
| SI-C | 기존 사용자로 모든 기존 화면이 그대로 동작. 멤버 아닌 사용자는 프로젝트·연결이 안 보임(테스트 사용자로 확인). 추적성 검증 6항목 각각 거부 테스트 |
| SI-D | 순환·다른 프로젝트 의존 거부, 진행률 집계, 지연 판정을 날짜 고정으로 검증, Gantt 300개 표시 성능 |
| SI-E | 상태 전이표 밖의 전이 거부, 승인 없이 APPROVED 불가, 버전 보존, AI가 상태를 바꾸지 않음 |
| SI-F | 필수 산출물 누락 탐지, 버전 업로드 시 기존 파일 보존 |
| SI-G | 파생 연결과 저장 연결이 중복 없이 합쳐짐, 추적 매트릭스 수치가 DB와 일치 |
| SI-H | AI 결과가 모두 PROPOSED, 근거 객체가 실제로 존재, 폐쇄망 동작 |
| SI-I | 커버리지 = VALIDATES로 연결된 요구사항 / 전체(승인 이후 상태), 재수행 이력 보존 |
| SI-K | 모든 API 경로에 권한 선언 테스트, 역할별 거부 테스트, 백업 복원 리허설(복사본) |

## 11. 해당 단계에서 확인할 설계 결정

1. **요구사항 승인자 기본값**: PM과 PL 모두(현재 설계) vs PM만 — SI-E 시작 시 확인.
2. **요약 작업 진행률 가중치**: 계획 기간 일수(현재 설계) vs 동일 가중치 — SI-D.
3. **기존 프로젝트 삭제**: 지금은 프로젝트 코드를 다시 입력해야 삭제되고, 회의록·업무·문서는 남기고(연결만 해제) 결정·이슈·관계·메모리는 지웁니다. 요구사항·변경 요청·산출물·테스트·결함이 생긴 프로젝트는 FK RESTRICT로 삭제가 막히므로, 그때는 삭제 미리보기에서 이유를 보여 주고 '보관(ARCHIVED)'만 안내할지 — SI-C.
4. **AI 제안 연결 자동 생성 범위**: 회의 발언에서 요구사항 연결 후보를 만들 때 신뢰도 하한 — SI-H.

## 12. 진행 기록

### SI-C 포트폴리오 · 프로젝트 관리 · 권한 · 추적성 기반 — 완료 (2026-11-26)

설계에서 바꾼 점
- **`projects.current_phase_id` 컬럼은 만들지 않았습니다.** `projects ↔ project_phases`가 서로를 참조하는 순환 외래 키가 되고, SQLite에서는 나중에 외래 키를 추가할 수 없기 때문입니다. 현재 단계는 상태가 ‘진행 중’인 첫 단계로 정합니다(날짜로 추정하지 않음).
- **조회 권한 검사를 앞당겼습니다.** 설계에서는 기존 API의 권한 적용을 SI-K로 미뤘지만, 주소에 `{project_id}`가 있는 모든 경로(기존 위험·인텔리전스·브리핑 등 포함)는 앱 공통 의존성 하나로 `project.view`를 검사하게 했습니다. 기존 사용자는 관리자라 동작 변화가 없고, 경로 30개 × 메서드 전체를 비구성원으로 호출해 모두 거부(감사 기록)되는 것을 테스트합니다. 회의·업무·문서처럼 프로젝트 id가 주소에 없는 API와 AI 어시스턴트·검색 범위는 SI-K에 남습니다.
- **마이그레이션 안전 테스트 조정.** 기존 테스트는 마이그레이션 안의 `UPDATE`를 모두 막았습니다. 0004의 `UPDATE users SET role = 'ADMIN' WHERE role IS NULL`은 방금 추가된 빈 컬럼만 채우므로, ‘같은 컬럼이 NULL인 행만 채우는’ 형태만 예외로 허용하고 다른 형태(전체 행, 다른 컬럼 조건, 조건 확장, 문장 이어붙이기)는 계속 막히는지 테스트를 추가했습니다. 0004는 실제 DB에 적용된 뒤라 파일은 고치지 않았습니다.

검증
- 실제 DB 복사본에 새 스키마와 0004를 두 번 적용 → integrity·외래 키 정상, 48개 테이블 중 `users`(역할)·`project_members`(1행)·`schema_version`만 변경. 그 뒤 실제 DB에 적용(자동 백업 생성), 회의 4·업무 15·사용자 1 유지.
- 격리 스택(테스트 DB)에서도 0004 적용 확인(계정 1 → 관리자, 프로젝트 4개 PM). 화면: 포트폴리오, 조직·단계 탭(기본 단계, 상태 변경, 현재 단계, 종료·다시 진행, 변경 이력), 구성원 계정으로 다른 프로젝트 404·읽기 전용 화면, 모바일 폭.
- 변이 확인 30개(권한·가시성·마지막 PM·단계 날짜·종료·추적성 규칙 9종·제안 확정·회의 삭제 정리·포트폴리오 범위 등) 모두 테스트가 잡음.

### SI-D WBS · 일정 — 완료 (2026-11-26)

설계에서 바꾼 점
- **WBS 코드는 저장하지 않고 조회할 때 트리 순서로 계산**합니다. 저장하면 이동·삭제 때 어긋날 수 있기 때문입니다.
- **선후행은 하위 작업이 없는 작업·마일스톤 사이에만** 겁니다. 요약 작업에 선후행이 걸리면 하위 작업 전체의 일정 계산이 모호해지기 때문이며, 선후행이 걸린 작업 아래에는 하위 작업을 만들 수 없습니다.
- **상위 항목 외래 키는 `CASCADE`** (설계는 RESTRICT). RESTRICT로는 프로젝트 삭제가 막혔습니다. 일반 삭제는 여전히 소프트 삭제이고, 하위 작업이 있으면 지울 수 없습니다. 실제 DB에는 먼저 RESTRICT로 만들어졌으나 비어 있던 두 테이블만 지우고 다시 만들었습니다(백업 후, 복사본 리허설).
- **요약 작업의 상태**도 하위 작업에서 계산합니다(설계는 진행률만 명시).
- **회의 업무 연결 API는 WBS 쪽**(`/api/wbs/{id}/tasks/{task}`)에 두었습니다. 기존 업무 API는 바꾸지 않았습니다.
- **위험 신호**: 지연 판정 4종 중 ‘계획 종료일 지남’만 위험 신호(`SCHEDULE_DELAY`)로 저장합니다. 나머지(진척 부족·시작 지연·선행 영향)는 WBS 화면 계산값입니다. 이 신호는 회의 수 기준(`min_meetings`)과 관계없이 판단하고, 회의 기반 신호가 판단 보류여도 전체 위험도에 반영합니다.
- 진행률 가중치는 설계 기본값(계획 일수, 작업별 가중치 지정 가능)대로 구현했습니다.

검증
- 실제 DB 복사본: 새 테이블 2개 + `action_items` 빈 컬럼 1개, 기존 48개 테이블의 기존 컬럼 값 동일, integrity·외래 키 정상.
- 격리 스택: SI 프로젝트 형태의 WBS(4단계·13항목·선후행 10개) → 요약 진행률, 지연·진척 부족·선행 영향, 예상 종료, 기준 일정 확정 → 계획 변경 → 승인 요청 → 화면에서 승인, 담당 구성원 계정으로 자기 작업 진행률만 수정, 간트(일·주), 모바일 폭.
- 변이 확인 38개(집계·지연 경계·전파·FS/FF·지연 일수·구조 규칙·권한·기준 일정 승인/STALE·위험 신호·캐시·추적성) 모두 테스트가 잡음.

### SI-E 요구사항 · 변경 요청 — 완료 (2026-11-26)

사용자 결정: 요구사항 승인자는 **PM·PL 모두**(§11-1). 변경 요청 승인은 PM.

설계에서 바꾼 점
- **버전 = 승인된 내용.** `requirement_versions`에는 승인 시점의 내용만 저장하고(불변), 작업 중인 내용은 요구사항 행에 있습니다. 승인 전 수정은 버전을 늘리지 않습니다.
- **승인 요청 거절은 요구사항을 기각하지 않습니다.** 거절하면 검토 상태로 남고, 기각은 사유와 함께 별도 상태 전이로 합니다.
- **검증 완료(VERIFIED)** 는 테스트 결과가 생기는 SI-I 전까지 사유(근거) 입력을 필수로 했습니다. SI-I에서 ‘검증 테스트 통과’ 조건을 추가합니다.
- **영향 분석 1차는 규칙 기반**(확정된 추적성 연결 2단계)입니다. `ANALYZING` 상태와 LLM 분석은 SI-H에서 씁니다. 다시 분석하면 이전 규칙 제안 중 더 이상 찾지 못한 것은 ‘해당 없음(SUPERSEDED)’으로 남깁니다(삭제하지 않음).
- **변경 요청 승인 시 WBS는 바꾸지 않습니다.** 설계의 ‘기준 일정 변경 제안 등록’ 대신, 일정 영향 모의 계산과 ‘승인 후 할 일’로 안내하고 실제 조정은 WBS → 기준 일정 변경 승인 절차를 따릅니다(승인 경로를 하나로 유지).
- 승인 요청 공통 기능: 처리기가 승인자를 기록할 수 있도록 `decided_by`를 처리기 실행 전에 채웁니다.
- 프로젝트 삭제 보호(§11-3 권장안): 요구사항·변경 요청이 있으면 삭제 미리보기에 사유를 보여 주고 삭제를 막습니다.

검증
- 실제 DB 복사본: 새 테이블 4개, 기존 50개 테이블 값 동일, integrity·외래 키 정상 → 백업 후 적용.
- 격리 스택: 요구사항 3건(2건 승인), WBS·요구사항 추적성 연결, CR-001 등록 → 제출 → 검토 → 영향 분석(제안 5건, 경로 표시) → 확정·제외 → 일정 모의 계산(+12일) → 승인 요청 → 화면에서 PM 승인 → 요구사항 v2 검토로 전환, ‘변경’ 연결, 승인 후 할 일. 구성원 계정 권한, 전체 목록, 프로젝트 삭제 차단.
- 변이 확인 38개 중 37개 검출. 화면 확인에서 찾은 ‘승인 요청 뒤 새 제안’ 결함은 고친 뒤, 고치기 전 코드에서 새 테스트가 실패하는 것을 확인.

### SI-F 산출물 — 완료 (2026-11-26)

설계에서 바꾼 점
- **공통 유형은 고정 id**(코드의 해시)로 넣어 마이그레이션을 반복 실행해도 중복되지 않게 했습니다(SQLite는 NULL이 들어간 유니크 키로 중복을 막지 못함).
- **승인자**: 승인 요청 공통 기능에 `can_decide` 훅을 추가해 ‘지정 승인자 또는 PM(deliv.approve)’을 구현했습니다. 권한표의 ‘PL은 지정 승인자일 때만’과 같습니다.
- **버전 업로드 시 상태**: 작성 예정 → 작성 중으로 자동 전환(첫 파일), 승인·제출 → 검토(설계대로). 반려 상태에서 올리면 상태는 그대로 두고 작성자가 ‘작성 중’으로 옮깁니다.
- **누락 판단 기준**: 단계 이름과 유형의 ‘보통 단계’ 이름이 같고, 그 단계가 진행 중·완료이거나 계획 시작일이 지났을 때. 단계가 없는 프로젝트는 판단하지 않는다고 표시합니다.
- **기존 문서 기능 보완**: 산출물 버전으로 쓰이는 문서는 삭제·프로젝트 이동을 거부합니다(설계에는 없던 보호). 산출물을 지워도 파일(문서)은 남습니다.
- 위험 신호(산출물 누락·지연)는 SI-H에서 위험 분석에 넣습니다. 지금은 산출물 탭과 포트폴리오에서 보여 줍니다.

검증
- 실제 DB 복사본: 0005 두 번 적용 → 13종, 기존 54개 테이블 값 동일(`schema_version` 제외), integrity·외래 키 정상 → 실제 DB 적용(자동 백업).
- 격리 스택: 분석 단계 진행 중 → 요구사항 정의서 ‘누락’ 표시 → 누락에서 바로 등록(유형·단계 채워짐) → 파일 업로드(v1, 작성 중) → 검토 → 승인 요청 → 지정 승인자(구성원 계정)가 전체 산출물 화면에서 승인. 구성원은 저장 버튼 없음.
- 변이 확인 25개 모두 검출(처음 남은 3개는 경계 테스트 추가 후 검출).

### SI-G 추적성 엔진 — 완료 (2026-11-26)

설계에서 바꾼 점
- 매트릭스 열: 설계 §7의 ‘요구사항 × 설계·개발·테스트’에 근거(회의·결정), 변경 요청, 관련 요구사항을 더했습니다. 산출물은 유형의 ‘보통 단계’로 설계(분석·설계, 요구사항 정의서 제외)·테스트·기타(개발 열)로 나눕니다.
- 커버리지 분모는 승인 이후 상태의 요구사항입니다(초안·검토 중인 요구사항에 구현 연결을 요구하지 않음). 근거 비율은 기각·보류를 뺀 전체가 분모입니다.
- 그래프는 서버가 1~3단계·최대 150개로 자르고 `truncated`로 알립니다. 화면은 거리별 열 배치(새 라이브러리 없음).
- 제안 확정·거절과 무결성 점검은 SI-C의 API를 그대로 쓰고, 화면용으로 이름(라벨)만 붙였습니다. DB 변경은 없습니다.

검증
- 매트릭스 열 배치·커버리지·빈틈·제안 비포함·확정 후 반영, 그래프 단계·제안 표시·노드 제한·다른 프로젝트 대상, 범위(비구성원 404), 포트폴리오 수치를 테스트로 확인. 변이 19개 중 18개 검출.
- 격리 스택: 커버리지·빈틈·매트릭스, REQ-001 중심 그래프(9개 객체), AI 제안 확정 → 구현 연결 0% → 100%.

### SI-H AI 프로젝트 인텔리전스 확장 — 완료 (2026-11-26)

설계에서 바꾼 점
- **회의 후보는 새 테이블 없이 승인 요청으로** 저장합니다(`REQ_CANDIDATE`·`CR_CANDIDATE`, 대상 = 회의). 승인 때 고칠 수 있는 항목만 받아(나머지는 422) 초안을 만들고, 만들어진 ID·제목을 요청에 기록합니다. 승인 권한은 요구사항 후보 = req.edit, 변경 요청 후보 = cr.edit.
- **회의 후보는 사용자가 실행**합니다. 회의 처리 파이프라인에 자동으로 넣지 않은 것은 기존 회의 처리 기능을 바꾸지 않는다는 원칙 때문입니다(회의당 LLM 4~8초 추가 비용도 있음).
- **변경 요청 `ANALYZING` 상태는 쓰지 않았습니다.** AI 분석은 작업 상태로 보여 주고, 변경 요청 상태는 바꾸지 않습니다(작업 실패 시 상태가 묶이는 문제를 피함).
- **모델 다음의 규칙 검사**: qwen3:14b가 ‘하지 말라’ 규칙을 자주 어겨, 후보 추출 뒤 업무·일정 결정·첫 결정·같은 발언 중복을 코드로 거릅니다. 영향 제안은 후보 번호·이유·금지 표현을 검사합니다.
- **위험 신호 대상 종류 코드**: `risk_signals.target_type`이 10자라 `DELIV`·`DELIV_TYPE`·`REQ`를 씁니다(PostgreSQL 이식성).
- 프로젝트 간 공통 이슈는 기존 결정 흐름의 주제 비교(`rules.same_topic`)를 재사용한 규칙 결과입니다. 볼 수 있는 프로젝트만 비교합니다.

검증
- 단위 테스트(가짜 LLM): 영향 제안 검사(번호·금지 표현·중복·신뢰도 상한·기존 항목 보존·실패), 후보 근거 확인·시각·재실행 중복 없음·규칙 검사·승인 시 생성과 연결·권한·회의가 옮겨진 경우, 위험 신호 3종과 해소, 공통 이슈 범위. 변이 26개 모두 검출.
- 실제 qwen3:14b(테스트 DB 복사본): PI-9 시나리오 회의 6건에서 ‘푸시 알림’(요구사항), ‘출시일 12/10 → 12/17’, ‘수급 기한 11/20 → 11/25’(변경 요청)를 찾고 업무·일정 결정은 걸러짐. 변경 요청 ‘결제 모듈 자체 개발’에서 후보 13개 중 4개(카드 결제 승인·외부 솔루션 결정·SDK 연동 개발·결제 통합 테스트) 제안. ‘결제 취소’ 요구사항은 고르지 않음(누락 가능성은 규칙 분석·사용자 추가로 보완).
- 격리 스택 화면: 회의 후보 카드(실제 LLM 결과 2건) → 제목 수정 후 등록(REQ-004, 근거 시각 00:00:30), 포트폴리오 공통 이슈. 변경 요청의 ‘AI 영향 분석’ 버튼 화면은 타입 검사·API 테스트로만 확인했습니다.

### SI-I 테스트 · 품질 — 완료 (2026-11-26)

설계에서 바꾼 점
- **테스트 결과에 `project_id`, 차수에 `deleted_at`, 결함에 `resolution`(조치 내용)을 더했습니다.** 프로젝트 범위 조회와 차수 소프트 삭제, 조치 완료 기록 때문입니다.
- **계획 행**: 차수에 케이스를 넣으면 1회차 `NOT_RUN` 행이 생기고, 첫 수행이 그 행을 채웁니다. 이후 수행은 회차를 늘립니다(이전 결과 보존). 한 번도 수행하지 않은 계획 행만 차수에서 뺄 수 있고(행 삭제, 이력 기록), 결과가 있는 차수·케이스는 지울 수 없습니다.
- **케이스의 결과** = 지워지지 않은 모든 차수 중 가장 최근 수행. **요구사항 테스트 상태**: 사용 중인 검증 케이스 중 실패가 있으면 실패, 없고 통과가 있으면 통과, 그다음 차단·미실행·테스트 없음.
- **검증 완료(VERIFIED)**: 설계 §4-1대로 통과 시 사유 없이 진행하고, 최근 실패가 있는 경우도 ‘통과 아님’으로 보아 사유를 받습니다. 검증 완료 후 다시 실패하면 상태는 그대로 두고 품질 현황에 ‘검증 완료 후 실패’로 보여 줍니다(되돌리기는 사람이 판단).
- **반복 결함**: 2회 이상 실패한 케이스와 재발생한 결함으로 판단합니다(같은 결함 판별에 AI를 쓰지 않음).
- **권한**: 결과 기록·결함 등록은 구성원 전체(`test.record`), 케이스·차수 관리와 결함 분류·확인·종료는 PM·PL·테스트 담당. 결함 담당자는 조치 시작·조치 완료만 할 수 있습니다.
- 위험 분석 신호(결함 등)는 이번 단계에 넣지 않았습니다. 품질 현황·포트폴리오에서 보여 줍니다.

검증
- 실제 DB: 모델 파일을 저장하자 실행 중인 개발 서버가 다시 시작되며 빈 테이블 4개가 복사본 리허설 없이 생성됐습니다. v0005 직전 백업과 비교해 새 테이블 4개 외 테이블 정의 변화 없음, integrity·외래 키 정상, 회의·업무 건수 그대로임을 확인하고 바로 수동 백업(`meeting-si-i-tables-…db`)했습니다. 이후 모델 변경은 복사본에서 먼저 확인합니다.
- 단위 테스트 12개: 번호·검증 연결·입력 검사, 회차 보존·계획 행·완료 차수, 차수 간 최근 결과와 요구사항 상태·커버리지·매트릭스, 검증 완료 규칙, 결함 상태·담당자·재발생, 반복 실패, 권한·범위, 문서·프로젝트 삭제 보호, 추적성 객체·변경 영향 재테스트. 변이 34개 중 33개 검출(1개는 결과 있는 차수를 지울 수 없어 생기지 않는 경우).
- 격리 스택 화면: BANCA에서 TC-001 등록(REQ-002 검증) → 통합테스트 1차 생성 → 실패 기록(내용 필수) → 실패 결과에서 DF-001(치명) 등록 → 접수·조치 중·조치 완료 → 재수행 통과(2회차, 1회차 실패 보존) → REQ-002 구현 완료 후 사유 없이 검증 완료(근거 ‘검증 테스트 통과: TC-001’) → 추적성 매트릭스 테스트 열·검증 테스트 연결 100%, 전체 품질 화면.

### SI-J SI 보고서 · 템플릿 — 완료 (2026-11-27)

설계에서 바꾼 점
- **마이그레이션 0006(기존 7종을 기본 템플릿으로 등록)은 만들지 않았습니다.** 기본 구성은 지금처럼 `kinds.py`에 두고, 템플릿 목록에는 ‘기본’ 항목으로만 보여 줍니다. 데이터로 복사하면 기본 구성을 고칠 때 기존 보고서가 함께 바뀔 수 있고, 기존 보고서 기능을 바꾸지 않는다는 원칙에도 맞지 않기 때문입니다.
- **DOCX 양식은 지식 문서가 아니라 저장 폴더의 별도 파일**(`report_templates/<id>-<sha>.docx`)로 둡니다. 양식은 프로젝트 업무 문서가 아니라서 문서 검색·AI 답변에 섞이면 안 됩니다. 확장자·크기(5MB)·ZIP 구조·매크로 여부·python-docx로 열리는지를 검사하고, 내보낼 때 SHA-256이 다르면 쓰지 않습니다. 새로 올리거나 해제해도 이전 파일은 지우지 않습니다.
- **템플릿은 섹션 구성만 바꿉니다.** 표와 수치는 템플릿과 관계없이 기록에서 만듭니다. 추가 섹션(custom_1…20)은 작성 지침이 필수이고, 지침은 한 줄로 정리해 AI 입력에 넣습니다. 지침이 없는 템플릿의 AI 입력은 기본 구성과 같은 형식입니다(프롬프트 파일은 바꾸지 않음).
- **SI 보고서 4종은 프로젝트 1개 대상**이고, 테스트·산출물·완료 보고서는 작성일 기준 현황입니다(기간은 제목에만 씀). 변경 요청 보고서만 기간으로 거릅니다.
- 기존 보고서 API의 권한 적용은 SI-K 범위라 그대로 두고, **SI 보고서와 프로젝트 템플릿을 쓰는 보고서 생성에만** 프로젝트 조회 권한을 확인합니다.

검증
- 실제 DB 복사본에 `init_db` 두 번: 새 테이블 1개, `reports`에 열 1개 추가(외래 키 SET NULL), 기존 67개 테이블 값 동일, integrity·외래 키 정상 → 수동 백업(`meeting-before-si-j-…db`) 후 적용, 실제 로그에서 같은 변경 확인. (첫 리허설은 복사 명령이 실패해 빈 DB에 실행됐던 것을 발견하고 다시 했습니다. 실제 DB에는 영향 없음을 확인.)
- 단위 테스트 13개: 종류별 표·수치·근거 종류, 기간 필터, SI 기록 없는 프로젝트의 보고서 불변, 템플릿 섹션·지침·기록 목록 대체, 검증 규칙, 사용 규칙(종류·프로젝트·사용 중지), 권한·범위, DOCX 양식 검사·내보내기·변조 파일 무시·해제. 변이 28개 중 27개 검출.
- 시간대 결함: 날짜가 바뀐 뒤 전체 테스트에서 SI-H 위험 신호 테스트가 실패해 원인(UTC 날짜 사용)을 찾아 고쳤고, 고치기 전 코드에서 실패하는 회귀 테스트를 추가했습니다.
- 격리 스택: 템플릿 화면에서 BANCA 테스트 보고 템플릿(추가 섹션 ‘고객 확인 요청 사항’) 생성 → DOCX 양식 업로드 → 새 보고서에서 템플릿 선택 → 실제 qwen3:14b 초안(20.7초) → DOCX에 양식 머리글·바닥글 유지, 양식 본문 제거, 표 3개. 완료 보고서(27.2초) 모든 줄 근거, 경고 0건.

### SI-K 권한 완성 · 관리 · 백업 — 완료 (2026-11-30)

사용자 결정 (2026-11-30)
- 프로젝트에 연결되지 않은 회의·업무는 **관리자와 등록한 사람만** 봅니다. 회의에 `created_by` 열을 추가했고, SI-K 이전 회의(값 없음)는 관리자만 봅니다.
- 회의록·보고서·프로젝트 현황 메일 발송은 **프로젝트 구성원 전체**가 할 수 있습니다(미리보기 확인 후 사람이 직접 발송하는 기존 절차는 그대로).
- SI-K를 나누지 않고 한 번에 진행했습니다.

설계에서 바꾼 점·더한 점
- **선언 방식**: 경로마다 `@access.policy("…")`로 public / login / admin / 권한 이름 중 하나를 선언합니다. 앱 공통 검사(`project_path_guard`)가 선언 없는 경로는 403(fail closed), admin 경로는 관리자만, 주소에 `{project_id}`가 있으면 선언된 권한을 그 프로젝트에서 확인합니다. 주소에 프로젝트가 없는 경로는 경로 안에서 대상의 프로젝트(없으면 등록자)로 `require_on`을 부릅니다. ‘login’ 경로는 목록을 사용자가 볼 수 있는 범위로 거릅니다.
- **업무는 소속 회의의 공개 범위를 따릅니다**(기존 업무 목록이 회의의 프로젝트로 보여 주는 방식과 같게). 담당자 본인 수정은 업무의 담당자 이름이 사용자의 표시 이름이나 사용자 이름과 같을 때입니다(담당자가 회의록의 이름 문자열이라서).
- **여러 프로젝트 보고서**는 포함된 프로젝트를 모두 볼 수 있어야 보이고, 관리자가 아닌 사람의 ‘전체 프로젝트’ 보고서는 만들 때 그 사람이 보고서를 쓸 수 있는 프로젝트 목록으로 저장합니다(다른 프로젝트 기록이 섞이지 않게).
- 회의를 프로젝트에서 빼는 것(연결 해제)은 그 프로젝트 구성원에게서 회의를 숨기므로 회의 삭제와 같은 권한(PM·PL 또는 등록자)을 요구합니다.
- 프로젝트가 없는 승인 요청은 그 요청이 나온 회의의 등록자와 관리자만 보고 처리합니다.
- 설정의 AI 모델·위험 기준·의미 검색 켜고 끄기·메일 서버 확인·용어집 편집, 감사 로그 조회는 관리자 전용으로 했습니다(모든 사용자에게 영향을 주는 설정이라서).
- **백업 복원은 미리보기만** 제공합니다. 앱이 실행 중에 DB 전체를 바꾸면 진행 중 작업·세션이 깨지고 되돌리기 어렵기 때문입니다. 미리보기는 백업과 현재 DB를 읽기 전용으로 열어 무결성, 구조 버전, 테이블별 건수 차이를 보여 주고, 앱을 멈춘 뒤의 복원 순서를 안내합니다. 백업 이름은 정해진 형식만 받고, 백업 폴더 밖을 가리키는 링크는 따라가지 않습니다.
- 관리자가 비밀번호를 바꾸면 그 사용자의 세션을 모두 끝냅니다(본인이 바꿀 때와 같은 기존 동작). 계정·조직은 사용 중지만 합니다.

검증
- 실제 DB 복사본에 `init_db` 두 번: `meetings`·`contacts`에 열 1개씩, 색인 1개, 기존 68개 테이블 값 동일, integrity·외래 키 정상 → 수동 백업(`meeting-before-si-k-20261130-091401.db`) 후 적용.
- 진행 중 사고: 공통 검사(선언 없는 경로 거부)를 실제 저장소 파일에 먼저 저장해, 실행 중인 앱이 약 11초 동안 모든 API에 403을 응답했습니다(그사이 들어온 요청은 상태 확인 1건). 곧바로 되돌렸고, 이후 작업은 복사본에서 끝까지 만들고 시험한 뒤 한 번에 옮겼습니다.
- 테스트 38개: 경로 전체 선언 확인, 비구성원으로 경로 전체 호출(모든 종류의 대상을 실제로 만든 뒤 403/404와 감사 기록 확인), 구성원·테스트 담당·PL 역할별로 권한 없는 변경 경로 전체 403, 관리자 전용 경로 거부, 프로젝트 없는 회의·업무·문서·연락처·승인, 목록·대시보드·메일 이력·결정·이슈 필터, 보고서 범위, AI 어시스턴트 범위, 승인 정책, 관리 API(사용자·조직·정책·백업·경로 이탈). 변이 59개 모두 검출(처음 55개, 테스트 보강 후 나머지 4개).
- 복원 리허설(복사본): 격리 스택에서 만든 백업을 새 위치에 복사 → 앱 초기화(`init_db`) → 68개 테이블 건수가 백업과 같고 integrity·외래 키 정상, 앱 시작·상태 확인 200·로그인 없는 요청 401. 백업 파일은 단일 파일 모드(DELETE)로 저장해 옆에 -wal/-shm 파일이 생기지 않게 했습니다(앱이 열 때 WAL로 다시 바꿈).
- 격리 스택(실제 DB 복사본): 관리 화면에서 조직·구성원 계정 생성 → 프로젝트 구성원 등록 → 그 계정으로 회의 1건·업무 7건만 보임(프로젝트 없는 예전 회의 3건 숨김, 주소로 열어도 ‘찾을 수 없음’), 관리 메뉴 없음, 설정에 관리자 전용 안내 → 관리자로 백업 생성·복원 미리보기(백업 이후 회의 1건 차이 표시)·승인 정책 화면 확인.

### SI-L 운영 배포 · PostgreSQL — 완료 (2026-11-30)

사용자 결정 (2026-11-30)
- 범위: Mac mini 운영 배포 + **PostgreSQL 실제 전환**. Docker·Linux 파일은 만들지 않고 판단만 문서화(docs/DEPLOY.md §7).
- launchd: **파일과 스크립트만 만들고 등록은 사용자가 직접** 실행.
- 정기 백업: 매일 03:00, **정기 백업만 30개 보관**(수동·업데이트 전 백업은 지우지 않음).

설계
- **양쪽 지원**: `DATABASE_URL`로 SQLite(기본)·PostgreSQL을 고릅니다. 시간은 두 DB 모두 UTC(시간대 없는 값)로 저장해 의미가 같습니다. 임베딩은 bytea이고 유사도는 지금처럼 Python에서 계산합니다(pgvector 불필요).
- **적용된 마이그레이션은 수정하지 않습니다.** PostgreSQL에서는 `migrations/postgresql/NNNN_*.py`(같은 번호, 같은 효과)를 실행하고, 새 마이그레이션은 표준 SQL이면 `PORTABLE = True`. 둘 다 없으면 PostgreSQL에서 적용 전에 거부합니다. PostgreSQL 마이그레이션은 하나씩 트랜잭션으로 실행하고, 기존 DB에 적용하기 전 `pg_dump` 백업을 만듭니다.
- **문서 검색**: FTS5 대신 일반 테이블 `chunks_fts` + `to_tsvector('simple', terms)` GIN 색인. 앱이 한국어를 이미 2글자 단위로 나눠 저장하므로 `simple` 설정이면 같은 단어 집합입니다. 후보 순서는 `ts_rank`라 FTS5 `bm25`와 다를 수 있지만 최종 점수는 기존과 같은 Python 계산입니다.
- **이전 도구**는 원본을 읽기 전용으로 열고, 데이터가 있는 대상에는 쓰지 않으며, 자기 자신을 가리키는 행(WBS 상위 항목 등)은 부모부터 넣고, 끝나면 테이블마다 행 수와 모든 값의 해시를 비교합니다.
- **보안**: PostgreSQL은 localhost만 수신, TCP 접속 비밀번호 필수, 앱 비밀번호는 `.env`에만(Git 제외). 명령줄 도구에는 비밀번호를 환경변수로만 넘깁니다.

검증
- 실제 DB 복사본 → PostgreSQL 리허설 DB 이전: 63/63 테이블(앱 61 + 마이그레이션 기록 + 단어 색인) 행 수·값 일치. 그 DB로 운영 모드 서비스(`run-service.sh`) 실행 → 대시보드·회의 목록·한국어 검색·프로젝트 분석 등 API 19개 정상, 관리 화면 `pg_dump` 백업·복원 미리보기 확인.
- 복원 리허설: SQLite 백업(SI-K)·PostgreSQL 백업을 각각 새 위치에 복원 → 건수 동일, 앱 시작 정상.
- 전환 스크립트: 별도 폴더·역할·DB에서 실행 → 전환 성공, 다시 실행하면 거부되고 `.env`가 바뀌지 않음.
- 같은 테스트 전체를 두 DB에서: SQLite 601 통과, PostgreSQL 605 통과. PostgreSQL에서 처음 돌렸을 때 실패 90건의 원인은 세 가지였습니다: `intel_cache.fingerprint` 길이 초과 58건, 테스트가 SQLite 마이그레이션 파일·PRAGMA를 직접 쓰던 30건, SQLite를 전제한 테스트 기대값 2건(DB 주소 형식, 백업 파일 형식). 변이 20개 모두 검출.
- 실제 앱: 모델 정의 변경(fingerprint)은 복사본에 두 번 적용해 변화 없음을 확인하고 백업(`meeting-before-si-l-…db`) 후 반영. 실제 앱은 아직 SQLite로 실행 중입니다(전환은 사용자 확인 후).


### SI-M 통합 테스트 — 완료 (2026-11-30)

사용자 결정 (2026-11-30)
- 테스트 동안 실제 앱을 멈춤 · 동시 사용자 목표 **10명** · 폐쇄망 E2E는 **PostgreSQL만**(SQLite는 pytest 전체로 회귀 확인).

설계
- 하네스 `run-offline-test.sh`에 `DB=postgres`: 같은 서버·역할로 임시 DB `lawa_e2e_<시각>`를 만들고, 끝나면 덤프 후 삭제. 백업 폴더(`BACKUP_DIR`)도 테스트 폴더로 격리. 검사 코드는 `testdb.py`로 격리 DB를 읽기 전용으로만 읽음(실제 DB 이름·경로면 거부).
- `si_e2e`: 관리자가 격리 DB에만 6명을 만들고, 각자 자기 로그인으로 SI 전 과정을 진행. 사람이 확정해야 하는 단계(영향 제안 확정, 승인, 보고서 확정, 메일 발송 확인)는 테스트가 그 역할로 직접 수행.
- `load_test`: 1→5→10명(생각 시간 0.5~1.5초), 10명 스트레스, 캐시 경합(동시 시작 장벽), AI 대기열(10명 동시 질의 + 그동안 화면 조회 지연).

고친 결함 (복사본에서 고치고 두 DB 전체 테스트 후 반영)
- 분석 캐시·결정 흐름·위험 신호 동시 재구성: `engine.project_lock(db, project_id, 이름)` — PostgreSQL은 호출한 트랜잭션 안의 `pg_advisory_xact_lock`(API·작업자 모두, 행 잠금과 함께 교착 감지), SQLite는 프로세스 내 재진입 잠금. `engine.store`는 다른 프로세스가 먼저 넣은 행을 덮어씀. `decisions.rebuild`·`risk.sync`의 쓰기도 같은 잠금. 잠금 뒤 다시 읽을 때 `populate_existing`(세션 설정 `expire_on_commit=False` 때문).
- AI 질의 출력 상한: `purpose == "chat"`에만 `num_predict = CHAT_MAX_OUTPUT_TOKENS`(2048). `done_reason == "length"`면 재시도 없이 오류 → 기존 처리대로 찾은 기록만 보여 줌.
- `init_db` 프로세스 사이 잠금: PostgreSQL 세션 advisory lock(전용 연결), SQLite `flock`(DB 옆 `.<파일>.init-lock`).

검증
- 폐쇄망 5종(PostgreSQL): SI 47/47, 부하 8/8, 폐쇄망 14/14, 메모리 33/33, 인텔리전스 41/41. 첫 공식 실행에서 4종이 시작 단계에서 실패해 `init_db` 경합을 찾았고, 고친 뒤 다시 실행해 통과.
- pytest SQLite 615 / PostgreSQL 620 통과, vitest 89, tsc·eslint 오류 없음. 새 테스트: 동시성 5, 출력 상한 8, 동시 시작 2.
- 결과·수치·고치지 않은 발견: docs/test-reports/SI-M-summary.md
