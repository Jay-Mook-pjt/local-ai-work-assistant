# E2E SI lifecycle offline

생성: 2026-11-30 15:47

## SI 프로젝트 전 과정 통합 테스트 (sandbox-exec: 외부 네트워크·DNS 차단, localhost만 허용)

DB: postgresql+psycopg · 사용자 6명(관리자가 격리 DB에만 생성) · API http://127.0.0.1:3000

| 영역 | 항목 | 결과 | 상세 |
|---|---|---|---|
| 관리 | 승인 정책 변경 (본인 승인 금지 켜기) | ✅ | {'pl_can_approve_requirements': True, 'no_self_approval': False} → {'pl_can_approve_requirements': True, 'no_self_approval': True} |
| 관리 | 조직·사용자 6명 등록 | ✅ | pm, pl, dev, qa, cust, out |
| 권한 | 관리 API는 관리자만 (PM 거부) | ✅ | HTTP 403 |
| 프로젝트 | PM이 프로젝트·단계 생성 | ✅ | INS · 단계 ?개 |
| 프로젝트 | 구성원 등록 (PM·PL·MEMBER·TESTER) | ✅ | MEMBER, PL, PM, TESTER |
| 권한 | 구성원이 아니면 프로젝트가 보이지 않음 | ✅ | HTTP 404 |
| 권한 | 구성원이 아니면 목록에도 없음 | ✅ |  |
| 요구사항 | PL이 요구사항 3건 등록 | ✅ | REQ-001, REQ-002, REQ-003 |
| 권한 | MEMBER는 요구사항 등록 불가 | ✅ | HTTP 403 |
| 승인 | 요청자 본인 승인 거부 (PL) | ✅ | HTTP 403 |
| 승인 | MEMBER 승인 거부 · PM 승인 → APPROVED | ✅ | 3/3 |
| WBS | WBS 3건·선후행 2건·요구사항 연결 3건 | ✅ |  |
| 추적성 | 추적 매트릭스 조회 | ✅ | 3행 |
| WBS | 담당 개발자가 진척 갱신 | ✅ | HTTP 200:  |
| 변경 | 변경 영향 분석 (연결된 WBS·후행 작업) | ✅ | {'added': 3, 'proposed': 3} |
| 변경 | 검토하지 않은 영향 제안이 있으면 승인 요청 불가 | ✅ | HTTP 409 |
| 변경 | PL이 영향 제안 확정 | ✅ | REQUIREMENT:MODIFY, WBS:RESCHEDULE, WBS:RESCHEDULE, WBS:RESCHEDULE |
| 변경 | 변경 요청 PM 승인 | ✅ | APPROVED |
| 변경 | 승인된 변경의 대상 요구사항은 새 버전으로 재검토 | ✅ | REQ-001 REVIEW v2 |
| 산출물 | 작성자가 버전 파일 등록 | ✅ | HTTP 201  |
| 승인 | 지정 승인자가 아니면 산출물 승인 불가 (PL) | ✅ | HTTP 403 |
| 산출물 | 지정 승인자(PM) 승인 → APPROVED | ✅ |  |
| 품질 | 결함 흐름 (TESTER 분류 → 담당 개발자 해결 → TESTER 검증·종료) | ✅ | [403, 200, 403, 200, 200, 403, 200, 200] |
| 품질 | 품질 현황 (커버리지·통과율) | ✅ | {'requirements': {'total': 3, 'counted': 2, 'with_test': 1, 'coverage': 0.5, 'passed': 1, 'pass_rate': 0.5, 'by_state': {'PASS': 1, 'FAIL': 0, 'BLOCKED': 0, 'NOT_RUN': 0, 'NO_TEST': 1}}, 'unverified': [{'id': 'e952c13712f243c7aa115fdd32f05ba0', 'req_code': 'REQ-003', 'title': '보험료 계산', 'status': 'APPROVED', 'state': 'NO_TEST', 'state_label': '테스트 없음', 'cases': []}], 'regressions': [], 'ready_to_verify': []} |
| 요구사항 | 테스트 통과 후 요구사항 VERIFIED (근거 = 테스트 결과, 사유 입력 없이) | ✅ | [200, 200, 200] |
| 보고서 | TEST 보고서 생성 (로컬 LLM) | ✅ | READY  · 18초 · 근거 3건 |
| 보고서 | COMPLETION 보고서 생성 (로컬 LLM) | ✅ | READY  · 28초 · 근거 11건 |
| 권한 | MEMBER는 보고서 확정 불가 | ✅ | HTTP 403 |
| 보고서 | PM이 보고서 확정 | ✅ | HTTP 200  |
| 문서 | 보고서 DOCX 내보내기 | ✅ | 38001 bytes |
| 메일 | 확인 없이 발송 요청 → 거부 | ✅ | HTTP 400 |
| 권한 | 구성원이 아니면 보고서 메일 발송 불가 | ✅ | HTTP 404 |
| 메일 | 구성원이 미리보기 후 발송 → 내부 SMTP 릴레이 수신 | ✅ | HTTP 200, 수신 1통 |
| 문서 | 프로젝트 문서 등록·색인 | ✅ | EXTRACTED · 조각 1개 |
| 권한 | 구성원이 아니면 프로젝트 문서가 보이지 않음 | ✅ | HTTP 404 |
| AI | 프로젝트 문서 근거 AI 답변 (로컬 LLM) | ✅ | DONE · 6초 · 근거 1건 · '전자서명 유효시간은 10분입니다 [S1].' |
| AI | 근거가 없는 질문은 지어내지 않고 '확인 불가' | ✅ | 2초 · 요구사항·변경·결함은 AI 질의 검색 대상이 아님 · '확인 불가: 보험 청약 시스템 구축 · 기간 지정 없음에서 이 질문과 관련된 기록을 찾지 못했습니다. 프로젝' |
| 권한 | 남의 대화는 보이지 않음 | ✅ | HTTP 404 |
| 권한 | 구성원이 아니면 그 프로젝트로 AI 질의 불가 | ✅ | HTTP 404 |
| 권한 | PL은 프로젝트 종료 불가 | ✅ | HTTP 403 |
| 프로젝트 | PM이 프로젝트 종료 | ✅ | HTTP 200 |
| 백업 | 관리자 백업 (pg_dump) | ✅ | HTTP 201 lawa_e2e_20261130_154638-manual-20261130-154746.dump |
| 백업 | 복원 미리보기 (임시 DB 복원 후 건수 비교) | ✅ | HTTP 200 |
| DB | postgresql 저장·조회 | ✅ | {'requirements': 3, 'requirement_versions': 3, 'wbs_items': 3, 'traceability_links': 9, 'change_requests': 1, 'change_impacts': 4, 'deliverable_versions': 1, 'test_results': 3, 'defects': 1, 'reports': 2, 'approval_requests': 5, 'outbound_emails': 1, 'entity_history': 62, 'audit_logs': 98} |
| 감사 | 주요 행위 감사 기록 | ✅ | ACCESS_DENIED, APPROVAL_POLICY, APPROVAL_REQUESTED, APPROVE, BACKUP_CREATE, BACKUP_PREVIEW, CHANGE_IMPACT_ANALYSIS, CHANGE_IMPACT_CONFIRMED, CHANGE_REQUEST_CREATE, CHANGE_REQUEST_STATUS, DEFECT_CREATE, DEFECT_STATUS, DELIVERABLE_CREATE, DELIVERABLE_STATUS, DELIVERABLE_VERSION, DOCUMENT_UPLOAD, LOGIN |
| 시간 | 시나리오 전체 | ✅ | 66초 |
| 네트워크 | 샌드박스 프로세스의 외부 연결 | ✅ | 0건 |
