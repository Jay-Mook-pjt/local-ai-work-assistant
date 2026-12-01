# Conversational AI Assistant PHASE 3 — 대화 화면 · 실시간 응답

> 2026-12-01. 기준 `7915748` + PHASE 1·2(미커밋). DB 구조 변경 없음.

## 1. 결정

| 항목 | 결정 | 이유 |
|---|---|---|
| 전달 방식 | **SSE**(`GET /api/chat/sessions/{id}/events`) + 기존 폴링은 그대로(대체 경로) | 한 방향 알림만 필요. 브라우저 기본 `EventSource`로 충분해 새 라이브러리 없음 |
| 글자 단위 표시 | **일반 질문의 "일반 지식" 설명만**(`kinds == [GENERAL]`, 업무 패널 · 개발 지원 제외) | 업무 기록으로 만든 답은 근거 확인(`verify`) 전에 보여 주면 확인되지 않은 내용이 기록처럼 보임 → 단계만 실시간, 본문은 확인 후 |
| 작성 중 글 | 점선 상자 "작성 중 · 확정 전 — 일반 지식 초안" — 저장하지 않음, 완료되면 저장된 답으로 교체 | 확정 답과 구분 |
| 프록시 | Next Route Handler `app/api/chat/sessions/[id]/events/route.ts` | 압축 · 버퍼링을 명시적으로 끄고, 브라우저가 떠나면 백엔드 요청도 끊기 위해 |

## 2. 흐름

```
질문(POST, 202) ─▶ 답변 PENDING ──────────────────────────────▶ DONE
                     │ store.run (백엔드 안, 한 번에 하나)
                     │  stage: SEARCH → GENERATE → VERIFY      ── 알림 ─┐
                     │  일반 질문: Ollama 스트리밍 조각 → general_knowledge 부분 추출 → 메모리(_PARTIAL) ── 알림 ─┤
화면 ── EventSource ──▶ Next 프록시 ──▶ /events: hello · stage · partial · done(권한 필터를 거친 최종 메시지) · idle · timeout
     └ 연결 실패 · 종료 시 폴링(1.5초)으로 이어받음. 스트림이 열려 있는 동안 폴링은 멈춤
```

- 이벤트 스트림은 답이 바뀔 때 바로 깨어나고(조건 변수, 0.1초 묶음), 그렇지 않아도 1초마다 DB를 짧게 확인(다른 프로세스의 상태 변경 · 재시작 반영). 15초마다 주석 줄(연결 유지). 최대 960초 후 `timeout` → 화면은 폴링으로.
- `done`의 메시지는 대화 화면과 **같은 권한 필터**(`visibility.present`)를 거침. 매 확인마다 대화 주인인지 다시 확인.
- 폴링 응답에도 `partial` 필드(같은 초안)가 있어 이벤트를 못 받는 환경도 같은 초안을 봄.
- 아무도 만들지 않는 `PENDING`은 스트림에서도 `FAILED`로 끝남(PHASE 2 고아 복구).

## 3. 변경 파일

| 파일 | 내용 |
|---|---|
| `backend/app/services/llm_service.py` | `ON_PARTIAL`(설정되면 스트리밍으로 받고 조각마다 지금까지의 글을 알림). 결과 모양 · 기록은 기존과 같음 |
| `backend/app/agents/chat_orchestrator.py` | `answer(..., live=)` — 일반 질문일 때만 `ON_PARTIAL` 설정 |
| `backend/app/services/chat/events.py` (신규) | 잘린 JSON에서 문자열 필드 읽기(`partial_field`), SSE 생성기(`stream`) |
| `backend/app/services/chat/store.py` | 초안 보관(`set_partial` · `partial` · `clear_partial`), 변화 알림(`wait_change`), `latest_pending_id`, 끝나거나 중지되면 초안 삭제 |
| `backend/app/api/chat.py` · `schemas/chat.py` | `GET /api/chat/sessions/{id}/events`(`text/event-stream`, `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`), 메시지에 `partial` |
| `frontend/src/app/api/chat/sessions/[id]/events/route.ts` (신규) | 쿠키 · UA · x-forwarded-for 전달, 백엔드에 `Accept-Encoding: identity`, 브라우저가 끊으면 백엔드 요청 중단(`request.signal`) |
| `frontend/src/hooks/useAnswerEvents.ts` (신규) | EventSource 연결 · 이벤트 반영 · 끝나거나 실패하면 다시 불러와 폴링으로 |
| `frontend/src/lib/answerState.ts` (+ 테스트) | `applyAnswerEvent`(늦은 초안이 끝난 답을 다시 열지 않음), `pendingAnswerId` |
| `frontend/src/components/workspace/AiAnswer.tsx` | `DraftText`(점선 상자), 화면 읽기 프로그램에는 단계만 알림(초 · 글자마다 읽지 않음) |
| `frontend/src/app/assistant/page.tsx` | 이벤트 연결, 초안이 자라면 아래로 따라감(사용자가 위로 올렸으면 그대로), **대화 목록 탭 전체 · 일반 · 업무 패널 · 개발 지원**(개수 표시), 개발 지원 대화는 입력창 대신 "개발 지원 화면에서 새 요청" 안내 |
| `frontend/src/components/workspace/AiPanel.tsx` · `app/dev/page.tsx` | 같은 이벤트 연결(단계 실시간, 본문은 완료 후) |
| `frontend/src/lib/chat.ts` (+ 테스트) | 대화 종류(`sessionKind` · `sessionsOfKind`) |

## 4. DB · API 영향

- DB 변경 없음. 초안은 메모리에만 있고 저장하지 않음(백엔드 재시작 시 사라지고, 답변은 PHASE 2 규칙대로 실패 → 다시 시도).
- API: 경로 1개 추가, 메시지에 `partial` 추가. 기존 202 · PENDING · 폴링 그대로.
- 동시 연결: 스트림 1개가 백엔드 작업 스레드 1개를 씀(기본 40개). 답변이 끝나면 바로 닫힘.

## 5. 테스트

| 항목 | 결과 |
|---|---|
| `tests/test_chat_streaming.py` (16개, **먼저 작성**) | 잘린 JSON 읽기 7종(이스케이프 · 유니코드 · 잘린 `\u`), Ollama 스트리밍 조각 알림, **일반 질문만 초안**, 업무 답변은 초안 없음, 폴링에도 초안, 스트림 hello→stage→partial→done, 대기 없음 → idle, 고아 → FAILED로 done, 남의 대화 404 · 헤더, 초안이 스트림을 바로 깨움 |
| 검사가 실제로 잡는지 | 일반 질문 조건을 빼면 "업무 답변은 초안 없음"이 실패함을 확인 후 원래대로 |
| 백엔드 전체 (SQLite) | 717 통과 |
| PostgreSQL | 채팅 · 복구 · 권한 이력 · 스트리밍 84개를 임시 DB에서 통과(삭제 완료) |
| 프런트엔드 | 187 통과(이벤트 반영 2 · 대화 종류 1 추가), 타입 · 린트 · 토큰 검사, 운영 빌드 |

## 6. 실제 로컬 모델 측정 (격리 사본, qwen3:14b, Next 프록시 :3011 경유)

| 질문 | 접수(202) | 첫 이벤트 | 답변 작성 중 | 첫 글자(초안) | 완료 |
|---|---|---|---|---|---|
| 마이크로서비스 아키텍처란? (일반) | 31ms | 44ms | 0.27초 | **0.82초** | 4.2초(초안 갱신 24회) |
| REST API란? (일반, 변화 알림 적용 전 0.4초 확인) | 11ms | 31ms | 1.3초 | 3.7초 | 6.6초(갱신 7회) |
| 진행 중인 업무 알려줘 (업무 기록) | 12ms | 59ms | 0.24초 | 없음(의도대로) | 17.3초 |
| 개발 지원 코드 초안 | — | 29ms | 0.03초 | 없음(의도대로) | 4.4초 |

- 응답 헤더: `text/event-stream`, `cache-control: no-cache, no-transform`, **압축 없음**(`content-encoding` 없음). 일반 `/api/*` 경로는 gzip으로 나가므로 Route Handler로 끈 효과를 확인.
- **연결 끊김**: 브라우저 쪽에서 스트림을 끊으니 2초 안에 Next ↔ 백엔드 연결이 닫힘(`lsof`). 답변은 서버에서 계속 만들어짐(설계대로).
- **새로고침**: 긴 일반 질문을 보내고 1.5초 뒤 새로고침 → 1.5초 후 진행 단계와 초안(16자)이 보이고 1초 뒤 61자로 자람(폴링 간격보다 빠름 = 이벤트로 받음) → 완료.
- 화면: 점선 초안 상자, 목록 탭(전체 2 · 일반 1 · 업무 패널 0 · 개발 지원 1), 전체 탭의 "개발 지원 ·" 표시, 개발 지원 대화의 입력 안내. 390px에서 가로 넘침 없음.
- 정리: 측정용 대화 2개를 지워 격리 사본을 원래대로(대화 0개).

## 7. 확인하지 못한 것 · 알려 둘 것

- **Safari · 다른 기기(LAN)** 에서는 확인하지 않았습니다(이 Mac의 앱 내 브라우저만). Safari의 첫 1KB 버퍼링에 대비해 스트림 앞에 2KB 공백 주석을 보냅니다.
- 여러 사람이 동시에 스트림을 여는 부하는 재현하지 않았습니다(연결마다 백엔드 작업 스레드 1개).
- 업무 AI 패널 화면에서의 이벤트 연결은 코드 · 빌드로만 확인했습니다(개발 지원은 API로, 어시스턴트는 화면으로 확인).
- 측정 중 발견: 격리 사본의 프런트엔드 실행 설정에 `BACKEND_URL`이 없어 새 Route Handler가 실제 백엔드(:8000)로 요청을 보냈습니다(로그인 정보가 달라 401로 거부됨, 데이터 영향 없음). `next.config`의 rewrite는 빌드 때 값을 쓰지만 Route Handler는 실행 때 값을 읽기 때문입니다. 격리 실행 설정(Git 제외 파일)에 값을 넣어 해결했습니다. 운영은 둘 다 기본값 `127.0.0.1:8000`이라 영향 없습니다.
- 실제 앱: 백엔드(`--reload`)와 프런트엔드(`next dev`) 모두 이번 코드를 자동으로 반영했습니다. 상태 확인 200, 프런트엔드 :3000을 거친 로그인 전 이벤트 요청 401까지 확인했고, 실제 앱에 로그인한 화면은 보지 못했습니다.
