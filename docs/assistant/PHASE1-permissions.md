# Conversational AI Assistant PHASE 1 — 대화 이력 · 인용 · AI 문맥의 권한 일관성

> 2026-12-01. 기준 `7915748`. 결정: PHASE 0 분석 §9를 제안대로(사용자 승인). DB 구조 변경 없음.

## 1. 정책 (`backend/app/services/chat/visibility.py`)

답변의 **출처** = 그 답변을 만들 때 쓴 기록의 프로젝트.
- 근거(`sources`, 인용 여부와 무관 — 모두 프롬프트에 들어갔음): 링크로 기록의 **현재** 프로젝트를 다시 찾음(회의 · 업무 · 문서 · WBS · 결함 · 테스트 차수 · 프로젝트 · 보고서). 기록이 삭제됐으면 저장 당시 프로젝트.
- 범위(`scope`)가 프로젝트를 지정한 경우(SESSION · MENTIONED · FOLLOW_UP)의 프로젝트 — "확인 불가: <프로젝트> …" 같은 고정 답변도 이름을 담을 수 있어 포함.
- 기록을 쓰지 않은 일반 답변, 범위가 "전체"인 답변은 프로젝트 없음.

| 상황 | 화면 표시 | 후속 질문 문맥 |
|---|---|---|
| 출처 중 하나라도 **지금 볼 수 없는** 프로젝트(탈퇴 · 보관 · 기록이 다른 프로젝트로 이동) | **답변 전체 숨김** — 본문 · 일반 지식 · 메모 · 근거 · 범위를 보내지 않고 사유만. 사용자 질문은 그대로 | 제외 |
| 볼 수는 있지만 **`ai.context`가 없는** 프로젝트 | 그대로 표시 | 제외 |
| 대화를 **다른 프로젝트로 고정**한 뒤, 고정 프로젝트 밖 출처 | 그대로 표시(볼 수 있으면) | 제외 |
| **출처를 알 수 없는 예전 답변**(근거 · 범위 모두 없음) | "출처 정보 없음" 표시와 함께 표시. 대화의 고정 프로젝트를 볼 수 없으면 숨김 | 항상 제외 |
| 근거 기록이 **삭제됨** | 본문 표시(당시 볼 수 있던 내용), 그 근거는 "(삭제된 기록)"으로 링크 없이 | 출처는 저장 당시 프로젝트 기준 |
| 대화의 고정 프로젝트를 볼 수 없음 | 목록 · 상세에서 프로젝트 이름 대신 "볼 수 없는 프로젝트"(`project_hidden`) | 새 질문은 기존대로 LLM 없이 "확인 불가" |
| 권한이 그대로인 사용자 | 변화 없음(내용 · 근거 · 링크 동일) | 변화 없음 |

판정은 **보여 줄 때와 답을 만들 때마다** 현재 권한으로 다시 합니다(저장값을 바꾸지 않음). 권한을 되찾으면 다시 보입니다.

## 2. 변경 파일

| 파일 | 내용 |
|---|---|
| `backend/app/services/chat/visibility.py` (신규) | 출처 판정, 표시 판정(`present`), 문맥 사용 판정(`usable`), 삭제 기록 링크 제거, 범위의 프로젝트 거르기 |
| `backend/app/services/chat/store.py` | `_history`가 대화 · 사용자 · AI 허용 범위로 턴을 거름 |
| `backend/app/api/chat.py` | 대화 목록 · 상세 · 생성 · 수정 응답에 `project_hidden`, 메시지를 현재 권한으로 표시 |
| `backend/app/schemas/chat.py` | `ChatSessionOut.project_hidden`, `ChatMessageOut.withheld_reason` · `provenance_unknown` (추가만) |
| `backend/app/api/si_projects.py` | `/api/me/access`에 `permissions_any`(어느 프로젝트에서든 가진 권한, 관리자는 전부) |
| `frontend/src/components/workspace/AiAnswer.tsx` | `WithheldAnswer`, `ProvenanceUnknown` — 어시스턴트 · 업무 AI 패널 · 개발 지원이 같이 사용 |
| `frontend/src/app/assistant/page.tsx` | 숨긴 답변 · 출처 정보 없음 표시, 목록 · 범위 배지의 "볼 수 없는 프로젝트" |
| `frontend/src/components/common/Cited.tsx` | 근거의 "(삭제된 기록)" |
| `frontend/src/components/layout/nav.ts` · `lib/workspace.ts` · `Sidebar.tsx` | 메뉴 항목에 필요한 권한(`perm`): 보고서 `report.create`, 워크플로 `workflow.run`, 메일 `mail.send`, 개발 지원 `ai.context`, 내 업무보고 `myreport.create`. 업무 공간 규칙에 더해, 현재 프로젝트(없으면 어느 프로젝트에서든)의 서버 권한에 없으면 숨김. 불러오는 중에는 업무 공간 규칙만 |
| `WorkspaceContext.tsx` · `ProjectContext.tsx` | 창으로 돌아올 때(30초 간격 이상) 접근 정보 · 프로젝트 목록을 다시 받음 — 역할 변경 · 탈퇴가 새로고침 없이 메뉴 · 선택기에 반영 |
| 타입 | `ChatMessage.withheld_reason · provenance_unknown`, `ChatSession.project_hidden`, `ChatSource.gone`, `Access.permissions_any` |

## 3. API · 스키마 영향

- 응답 필드 **추가만**: `withheld_reason`, `provenance_unknown`, `project_hidden`, 근거의 `gone`, `permissions_any`. 기존 필드 · 경로 · 202 폴링 그대로.
- 숨긴 답변은 `content` "" · `sources` [] · `general_knowledge` null · `notes` [] · `scope` null로 보냄(필드 자체는 유지).
- DB 변경 · 마이그레이션 없음. 저장된 메시지는 바꾸지 않음.

## 4. 테스트

| 항목 | 결과 |
|---|---|
| `tests/test_chat_permission_history.py` (17개, **먼저 작성**) | 탈퇴(여러 프로젝트 답변 숨김 · 이력 제외 · 남은 프로젝트 대화 그대로), 고정 프로젝트 탈퇴(목록 · 상세 이름 숨김, 새 질문은 확인 불가), 구성원 유지 역할 변경(변화 없음), `ai.context`만 회수(표시 · 문맥 제외), 범위 전환(다른 프로젝트 턴 제외, 같은 프로젝트 턴 유지), 업무의 회의 이동, 다른 사용자 영향 없음, 출처 없는 예전 답변, 고정 답변, 삭제된 기록(링크만 끔), **역할 5종 각각**, 업무 AI 패널 · 개발 지원 대화, `permissions_any` |
| 검사가 실제로 잡는지 | 문맥 필터를 끄면 4개, 표시 필터를 끄면 3개 실패 확인 후 원래대로 |
| 작성 중 찾은 누출 | ① 숨긴 답변의 범위(`scope.work`)에 업무 제목이 남음 → 범위도 숨김. ② 개발 지원의 고정 답변이 프로젝트를 지정해도 "프로젝트 없음"으로 판정 → 지정 범위 포함 |
| 백엔드 전체 (SQLite) | 687 통과(670 + 17) |
| PostgreSQL | 채팅 · 업무 패널 · 개발 지원 · 역할 · 권한 경로 테스트 96개를 임시 DB에서 통과(삭제 완료) |
| 프런트엔드 | 182 통과(메뉴 권한 규칙 1개 추가), 타입 · 린트 · 토큰 검사, 운영 빌드 |
| 화면 (격리 사본) | 김구성을 INS에 추가 → 두 대화에서 실제 로컬 모델로 답변(20.1초 · 2.5초) → 관리자가 INS에서 제외 → INS 고정 대화: 목록 "볼 수 없는 프로젝트", 답변 자리에 "권한이 바뀌어 이 답변을 표시하지 않습니다". TEST_AI 대화: 답변과 근거 링크 9개 그대로. 390px 가로 넘침 0. 확인 후 대화 · 구성원 행을 지워 원래대로 |

## 5. 확인하지 못한 것

- 실제 앱에서 로그인한 화면은 보지 못했습니다(실제 앱은 상태 확인 · 로그인 페이지 · 로그인 전 요청 거부까지).
- 창으로 돌아올 때의 접근 정보 새로고침은 코드 · 빌드로만 확인했고, 브라우저에서 역할을 바꿔 가며 시간 간격을 두고 확인하지는 않았습니다.
- 메뉴가 숨는 경우(예: PL 업무 공간인데 어느 프로젝트에서도 `report.create`가 없는 사용자)는 단위 테스트로만 확인했습니다. 현재 권한 표에서는 PL 역할이면 항상 `report.create`가 있어 실제로는 드뭅니다.
- 대화가 매우 길 때 출처 판정의 속도(근거마다 기록 조회, 메시지 묶음 단위 캐시)는 측정하지 않았습니다.
