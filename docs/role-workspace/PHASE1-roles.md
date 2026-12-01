# 역할별 업무 공간 PHASE 1 — 역할 · 프로젝트별 권한

> 2026-12-01. 설계: `PHASE0-analysis.md` §6. 사용자 결정 D1·D3(제안대로 승인).

## 1. 바뀐 것

| 항목 | 내용 | 위치 |
|---|---|---|
| 프로젝트 역할 `DEVELOPER`(개발자) | PM · PL · **개발자** · 구성원 · 테스트 담당. 권한은 구성원과 같고, 업무 공간만 다름. 기존 구성원은 자동으로 바뀌지 않음 — PM이 조직 화면에서 지정 | `core/access.py` `PROJECT_ROLES`, `api/si_projects.py`, `lib/si.ts` |
| 새 권한 5개 | 아래 표 | `core/access.py` `PERMISSIONS` |
| AI 자료 범위 | AI 질의는 "볼 수 있는 프로젝트" 중 `ai.context` 권한이 있는 프로젝트만 씀(`access.ai_project_ids`). 기본은 모든 역할이 가지므로 현재 동작은 같음 | `services/chat/store.py` |
| `GET /api/me/access` | `projects`(참여 중인 프로젝트별 역할·업무 공간), `workspace`(기본 업무 공간), `?project_id=`일 때 `project_workspace` 추가. 기존 필드는 그대로 | `api/si_projects.py` |
| 프런트엔드 타입 | `ProjectRole`에 `DEVELOPER`, `Workspace` 타입, `Permission` 목록을 백엔드 44개와 일치 | `types/si.ts` |

DB 구조 변경과 마이그레이션은 없습니다(`project_role`은 문자열 컬럼, 허용 값만 추가).

## 2. 새 권한

| 권한 | 이름 | 기본 역할 | 쓰이는 단계 |
|---|---|---|---|
| `ai.context` | AI 답변·분석에 프로젝트 자료 사용 | 전원 | 지금(AI 질의 범위) |
| `techenv.edit` | 기술 환경 편집 | PM·PL | PHASE 6 |
| `knowledge.verify` | 검증된 기술 지식 확정 | PM·PL | PHASE 6 |
| `worklog.write` | 업무 댓글·수행 기록 | 전원 | PHASE 5 |
| `myreport.create` | 개인 업무보고 작성 | 전원 | PHASE 8 |

`ai.context`를 특정 구성원에게서만 빼는 설정 화면은 아직 없습니다. 역할 단위로는 권한 표에서 바로 바꿀 수 있고, 구성원 단위 예외가 필요해지면 그때 컬럼 추가(마이그레이션)를 따로 제안합니다.

## 3. 업무 공간 결정 규칙

| 프로젝트 역할 | 업무 공간 |
|---|---|
| PM | PM |
| PL | PL |
| 테스트 담당 | QA |
| 개발자 | DEV |
| 구성원 | MEMBER |

- 현재 프로젝트를 골랐으면 그 프로젝트 역할의 공간(`project_workspace`). 관리자가 구성원이 아닌 프로젝트를 보면 PM 공간.
- 고르지 않았으면 참여 프로젝트에서 가장 많이 맡은 역할의 공간. 같으면 PM → PL → QA → DEV → MEMBER 순. 참여 프로젝트가 없으면 시스템 역할 ADMIN·PM → PM, PL → PL, 그 외 MEMBER.
- 업무 공간은 화면 배치만 정합니다. 권한은 언제나 프로젝트 역할 × 권한 표로 백엔드가 검사합니다.

## 4. 검증

| 테스트 | 내용 |
|---|---|
| `tests/test_rw_p1_roles.py` (12개) | 권한 표 전체(44개 × 5개 역할)를 문서로 고정, 개발자 = 구성원 권한, 프로젝트마다 다른 역할 → 다른 권한, 알 수 없는 역할 422, 개발자의 PM·PL 작업은 API가 403(남의 프로젝트는 404), AI 범위 = 볼 수 있는 프로젝트 ∩ `ai.context`, 실제 AI 질의 실행 경로가 그 범위를 씀(옛 방식으로 되돌리면 실패하는 것 확인), `/api/me/access`의 프로젝트·업무 공간 |
| `tests/test_si_k_routes.py` | "권한 없는 역할은 모든 변경 API에서 403" 검사에 개발자 역할 추가 |
| 화면 (격리 사본) | 조직 화면 역할 목록에 "개발자", 김개발 구성원 → 개발자 변경 저장·이력 기록, 구성원 목록 정렬(PM·PL·개발자·구성원·테스트 담당) |
