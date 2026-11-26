# Personal AI Work Assistant — Local AI Meeting Agent

Mac mini에서 동작하는 개인용 로컬 AI 업무 비서입니다. 회의 음성을 업로드하면 로컬 STT(MLX Whisper)와 로컬 LLM(Ollama)이 회의록을 만들고, 사용자가 검토·승인한 뒤에만 이메일로 발송합니다. 외부 AI API는 사용하지 않습니다.

> 현재 진행 단계: **PHASE 6 — 통합 테스트 완료**. 음성 업로드부터 회의록·DOCX·이메일(승인 발송)까지 MVP 흐름이 동작하며, 합성 회의(2분·36분)·오류 복구·데이터 보존 테스트를 통과했습니다. 결과: [docs/test-reports/PHASE6-summary.md](docs/test-reports/PHASE6-summary.md)

## 실행 환경 (PHASE 0 점검 결과, 2026-11-23)

| 항목 | 값 |
|---|---|
| 하드웨어 | Mac mini (Mac17,16), Apple M5 Pro (CPU 15코어, GPU 16코어), 24GB 통합 메모리 |
| OS | macOS 27.2.1 |
| Homebrew | 7.0.15 (`/opt/homebrew`) |
| Node.js / npm | 22.23.5 / 10.9.9 (`brew install node@22`, keg-only → `~/.zprofile`에 PATH 추가) |
| Frontend | Next.js 16.4.6, React 19.3, Tailwind CSS 4.3, vitest 5 (단위 테스트) |
| Python | 3.12.16 (uv 관리, 프로젝트 `.venv`), 시스템 Python 3.9는 사용하지 않음 |
| uv | 0.13.9 |
| ffmpeg | 9.0.2 |
| Ollama | 0.40.17 (`brew services`로 로그인 시 자동 실행, `127.0.0.1:11434` 전용) |
| MLX | 0.32.4, GPU 작업 메모리 한도 약 17.8GB |

### 모델

| 용도 | 모델 | 비고 |
|---|---|---|
| LLM 기본 | `qwen3:14b` (9.3GB, 실행 시 약 9.8GB) | 전사문에 없는 숫자를 만들지 않았고 결정·담당자·기한이 정확. 담당 미정 업무를 미결 사항으로만 분류하는 경향 |
| LLM 비교 | `exaone3.5:7.8b` (4.8GB) | 가장 빠름(약 46 tok/s). 담당 미정 업무까지 잘 잡지만 요약에 계산한 수치("90%")를 넣고 담당자를 놓친 경우 있음 |
| LLM 비교 | `gemma3:12b` (8.2GB) | 업무 추출은 양호하나 요약에 없는 수치("21건")를 만들고 논의 타임스탬프를 비움 |
| STT | `mlx-community/whisper-large-v3-turbo` | 한국어 샘플 정확 인식, 문장별 타임스탬프 |

비교는 139초 분량의 합성 한국어 회의(3인, 결정·미결·담당자 지정/미지정 업무 포함)로 같은 전사문에 대해 수행했습니다(2026-11-24). 기본 LLM은 설정 화면이나 `.env`의 `LLM_MODEL`로, 회의별로는 상세 화면의 "다시 분석"으로 바꿀 수 있습니다. 24GB 메모리에서 STT와 LLM은 동시에 올리지 않고 순차 실행합니다(Whisper 모델은 STT가 끝나면 메모리에서 내립니다).

## 구조

```
local-ai-work-assistant/
├── frontend/        Next.js 16 (App Router, TypeScript, Tailwind 4) — :3000, LAN 접근 가능
├── backend/         FastAPI + SQLAlchemy + SQLite — 127.0.0.1:8000 (localhost 전용)
│   ├── app/         config, api, services, agents, prompts, models, schemas, db
│   ├── worker/      분석 작업 Worker (main.py: 대기열 폴링, pipeline.py: 처리 단계)
│   └── tests/
├── storage/         음성·전사·회의록·내보내기 파일 (Git 제외)
├── database/        meeting.db (Git 제외)
├── logs/            로그, pid 파일 (Git 제외)
└── scripts/         start.sh / stop.sh / health-check.sh
```

### 프롬프트 구조 대비 변경 사항
- `backend/app/logging_config.py`, `backend/app/api/health.py`, `backend/app/schemas/health.py` 추가 — 로그 설정과 상태 점검 API.
- `scripts/_common.sh` 추가 — 세 스크립트가 공유하는 경로/포트 설정.
- **Frontend → Backend 연결은 Next.js rewrite**(`/api/*` → `http://127.0.0.1:8000/api/*`, `fallback` 단계)로 처리합니다. Backend를 localhost에만 열어 두면서도 LAN의 다른 기기 브라우저가 Frontend를 통해 API를 쓸 수 있게 하기 위함입니다.
- **음성 업로드만은 전용 Route Handler**(`frontend/src/app/api/meetings/[id]/audio/route.ts`)가 Backend로 스트리밍 전달합니다. Next.js rewrite 프록시는 요청 본문을 메모리에 담고 10MB에서 잘라 버려 대용량 녹음 파일이 실패하기 때문입니다. 스트리밍 방식은 300MB 업로드에서도 Next.js 메모리 사용량이 늘지 않음을 확인했습니다.
- DB 테이블에 `documents`(생성된 DOCX 파일 목록)를 추가했습니다. 프롬프트의 7개 테이블에 더해, 회의별로 여러 번 생성되는 문서를 관리하기 위함입니다(PHASE 5에서 사용).
- `backend/app/services/`에 `storage.py`(저장 경로·삭제), `media.py`(ffprobe/ffmpeg, 파일 시그니처), `audio_service.py`(업로드 검증), `job_service.py`(작업 대기열)를 추가했습니다.

## 화면

| 경로 | 화면 | 주요 기능 |
|---|---|---|
| `/` | 대시보드 | 전체·이번 달 회의 수, AI 처리 중, 미완료 후속 업무, 최근 회의, AI 처리 상태, 최근 후속 업무, 최근 문서, 빠른 생성 |
| `/meetings` | 회의록 목록 | 제목·참석자·안건·회의 내용(회의록·전사문) 검색, 날짜 범위, 상태 필터 |
| `/meetings/new` | 새 회의록 생성 | 제목·날짜·참석자·목적·안건(순서 변경)·AI 지시사항(프리셋), 음성 파일 드래그 앤 드롭, 형식·MIME·크기·파일명 검증, 길이 표시 |
| `/meetings/[id]` | 회의 상세 | 처리 단계 진행 표시와 실패 시 재처리, 회의록 8개 섹션 보기·편집, 근거 발언·타임스탬프 → 전사문 이동, 전사문 검색·복사, 이메일 작성·미리보기, 회의 삭제(확인) |
| `/history` | 이력 · 후속 업무 | 회의 전체 후속 업무 조회·상태 변경(담당자 필터), 월별 회의 타임라인, 이메일 발송 이력 |
| `/settings` | 설정 | 실제 시스템 상태(`/api/health`), 설치된 Ollama 모델, 테마(라이트/다크/시스템) |

- 좌측 Sidebar + 상단 Header, 모바일에서는 메뉴 버튼으로 여는 서랍형 Sidebar, 다크/라이트 모드.
- 회의록에서 AI가 확인하지 못한 값은 노란색 **미확인** 표시로 구분합니다.
- **아직 연결되지 않은 버튼**: `DOCX 생성·다운로드`, `발송`은 비활성 상태이며 버튼에 `(PHASE 5)`가 표시됩니다.
- 새 회의록 생성 시 `회의 등록 → 업로드(진행률 표시) → 처리 대기열 등록` 순서로 진행되며, 업로드가 실패하면 등록된 회의를 자동으로 되돌립니다.

### Frontend 코드 구조

```
frontend/src/
├── app/                    페이지 (App Router)
├── components/
│   ├── layout/             AppShell, Sidebar, ThemeToggle
│   ├── common/             ui.tsx(버튼·카드·배지·탭·대화상자 등), Icon, SystemStatus
│   ├── meeting/            MeetingList, AudioDropzone, JobProgress, MinutesView, TranscriptView, EmailPanel, ListInput
│   └── editor/             MinutesEditor
├── services/
│   ├── meetings.ts         모든 페이지가 쓰는 데이터 함수 (Backend API 호출)
│   └── api.ts              fetch/업로드 공통 처리, 오류 메시지 변환
├── hooks/useAsync.ts       데이터 로딩·폴링
├── app/api/meetings/[id]/audio/route.ts   음성 업로드 스트리밍 전달
├── lib/                    형식 변환, 업로드 사전 검증, 이메일 초안, backend 주소 (+ *.test.ts)
└── types/meeting.ts        Backend API와 맞출 도메인 타입
```

## Backend

### API

| Method | 경로 | 설명 |
|---|---|---|
| POST | `/api/meetings` | 회의 등록 |
| GET | `/api/meetings?q=&from=&to=&status=` | 회의 목록 (제목·목적·참석자·안건·전사문·회의록·후속 업무 내용 검색) |
| GET / DELETE | `/api/meetings/{id}` | 회의 조회 / 삭제 (DB 행과 저장된 모든 파일 삭제, 처리 중이면 409) |
| POST | `/api/meetings/{id}/audio` | 음성 업로드 (multipart `file`) |
| POST | `/api/meetings/{id}/analyze` | 분석 작업 등록. 본문(선택) `{"llm_model": "...", "overwrite_edited": false, "retranscribe": false}`. 같은 음성의 전사문이 있으면 재사용하고 AI 분석만 다시 실행. 직접 수정한 회의록이 있으면 `overwrite_edited: true` 없이는 409 |
| GET | `/api/jobs/{id}` | 작업 상태 |
| GET | `/api/meetings/{id}/transcript` | STT 결과 (없으면 `null`) |
| GET / PUT | `/api/meetings/{id}/minutes` | 회의록 조회 / 수정 (후속 업무 포함, 기존 업무 id 유지) |
| PATCH | `/api/meetings/{id}/action-items/{item_id}` | 후속 업무 상태 변경 |
| GET | `/api/action-items?status=OPEN\|PENDING\|IN_PROGRESS\|DONE&assignee=` | 전체 후속 업무 |
| GET | `/api/meetings/{id}/documents`, `/api/meetings/{id}/emails`, `/api/emails` | 문서·발송 이력 |
| POST | `/api/meetings/{id}/export` | 현재 회의록으로 DOCX 생성 |
| GET / DELETE | `/api/documents/{doc_id}/download`, `/api/documents/{doc_id}` | DOCX 다운로드(한글 파일명) / 삭제 |
| GET | `/api/meetings/{id}/email/draft` | 회의록 기반 메일 제목·본문 초안, SMTP 준비 상태 |
| POST | `/api/meetings/{id}/email/preview` | 보낼 내용 그대로의 미리보기 + `content_hash` (발송·파일 생성 없음) |
| POST | `/api/meetings/{id}/email/send` | `confirm: true`와 미리보기의 `content_hash`가 있어야 발송. 내용·회의록이 바뀌었으면 409 |
| POST | `/api/email/test-connection` | SMTP 로그인만 확인 (발송 없음) |
| GET | `/api/dashboard` | 대시보드 집계 |
| GET / POST / PUT / DELETE | `/api/glossary` | 프로젝트 용어집 |
| GET / PUT | `/api/settings` | 기본 LLM 모델 조회·변경(설치된 모델만 허용), 설치 모델 목록, STT·업로드·SMTP 설정 요약 |
| GET | `/api/health` | DB·Ollama·STT 상태 |

API 문서: <http://127.0.0.1:8000/docs> (이 Mac에서만 접속 가능).

### 데이터베이스 (SQLite, `database/meeting.db`)

`meetings`, `audio_files`, `jobs`, `transcripts`, `meeting_minutes`, `action_items`, `email_history`, `documents`, `app_settings`. WAL 모드로 API와 Worker가 함께 사용합니다. JSON 컬럼은 한글을 그대로 저장해 검색이 가능합니다. 나중에 추가된 nullable 컬럼은 시작 시 자동으로 `ALTER TABLE ADD COLUMN` 됩니다(데이터 삭제 없음).

### 음성 업로드 검증
1. 파일명은 표시용으로만 저장합니다(경로 부분·제어 문자 제거). 실제 저장 파일명은 서버가 만든 ID입니다: `storage/audio/original/<회의ID>/<파일ID>.<확장자>`.
2. 확장자(mp3·wav·m4a·mp4) → 브라우저가 보낸 MIME 형식 → 파일 앞부분 시그니처(RIFF/WAVE, ftyp, ID3/MPEG 프레임) → `ffprobe`로 실제 오디오 트랙 존재 확인.
3. 크기 제한(`MAX_UPLOAD_MB`, 기본 500MB)은 저장하면서 계속 확인하고, 초과하면 즉시 중단하고 임시 파일을 지웁니다.
4. 같은 회의에 다시 올리면 이전 파일을 교체합니다. 처리 중에는 거부합니다.

### 작업 대기열 · Worker
- `POST /analyze`가 `jobs`에 `PENDING` 행을 추가하고, Worker(`python -m worker.main`)가 2초마다 확인해 하나씩 처리합니다. 작업을 가져갈 때 조건부 UPDATE를 써서 같은 작업이 두 번 처리되지 않습니다.
- 처리 단계: `PREPROCESSING`(ffmpeg로 16kHz 모노 WAV 변환) → `TRANSCRIBING`(MLX Whisper) → `ANALYZING`(Ollama 구간 분석) → `GENERATING`(통합·근거 검증·저장) → `COMPLETED`.
- 실패하면 원인을 `jobs.error`에 기록하고 화면에서 "다시 처리"로 재시도할 수 있습니다. Worker가 처리 도중 종료되면 다음 시작 시 해당 작업을 실패로 표시합니다.

## AI 처리 (PHASE 4)

### 음성 인식 — `app/services/stt_service.py`
- `mlx-community/whisper-large-v3-turbo`, 한국어 고정. 실측 속도: 139초 음성을 약 3~4초(실시간 대비 30~40배).
- 긴 음성은 `STT_CHUNK_SECONDS`(기본 600초) 단위로 나누고 `STT_OVERLAP_SECONDS`(기본 10초)씩 겹쳐 인식합니다. 겹친 구간은 경계의 중간 지점을 기준으로 한쪽 결과만 남겨 문장 중복·누락을 막습니다.
- 회의 제목·안건·참석자를 Whisper 초기 프롬프트로 넣어 전문 용어·이름 인식을 돕습니다.
- 장시간 오디오에서 같은 문장이 반복되는 현상을 막기 위해 앞 문장 조건부 디코딩을 끄고, 무음 구간의 대표적인 환각 문구("시청해 주셔서 감사합니다" 등)·반복 출력·무음 판정 구간을 제거합니다.
- 결과는 DB(`transcripts`)와 `storage/transcripts/<회의ID>/transcript.txt`에 저장됩니다.

### 회의 분석 — `app/agents/`
1. **구간 분석**(`meeting_agent.py`): 전사문을 `[시:분:초] 문장` 형태로 만들어 `LLM_CHUNK_CHARS`(기본 6000자) 단위로 문장 경계에서 나눕니다. 짧은 회의는 한 번의 호출로, 긴 회의는 구간별로 분석한 뒤 구조화된 추출 결과만 모아 한 번 더 통합합니다(전체 전사문을 한 번에 보내지 않음). 각 구간 앞에는 이전 구간의 마지막 2문장을 문맥으로 붙입니다.
2. **구조화 출력**(`llm_service.py`): Ollama에 JSON 스키마를 `format`으로 지정하고(thinking 끔) Pydantic으로 검증합니다. 형식 오류 시 1회 재시도합니다. 모든 호출은 `logs/llm_calls.log`에 모델·소요 시간·토큰 수·성공 여부가 JSON 한 줄로 기록됩니다.
3. **근거 검증**(`review_agent.py`): AI 결과를 전사문과 대조합니다.
   - 결정사항·후속 업무의 근거 인용문을 전사문에서 찾아 **타임스탬프를 실제 문장 위치로 교체**합니다. 근거를 못 찾은 결정사항은 결정에서 빼고 미결 사항에 `[검증 필요]`로 옮깁니다.
   - 담당자·기한은 전사문에 실제로 나온 경우에만 남기고, 아니면 `미확인`으로 바꿉니다.
   - 업무 배정("누가 언제까지")이 결정사항에도 들어가면 결정사항에서 제외합니다.
   - 요약·논의·미결 문장에 전사문에 없는 **숫자**가 있으면 표시합니다(한글 수사 "열두", "스물세", "십이월"도 인식).
   - 화자 분리가 없으므로 발언자는 항상 `미확인`. 논의가 없었던 안건은 "논의가 확인되지 않음"으로 명시합니다.
4. **후속 업무 정리**(`task_agent.py`): 중복 업무 병합, 담당자를 등록된 참석자 이름으로 맞춤, STT가 참석자 이름을 한 글자 다르게 인식한 경우(예: 이지은→이지훈) 참석자 이름으로 보정(근거 인용문은 원문 유지).
5. 검증 결과는 회의록의 `review_notes`로 저장되어 화면에 **"검토가 필요한 항목"**으로 표시됩니다.

프롬프트는 `app/prompts/<이름>_v<N>.md` 파일로 관리하며, 사용 버전은 `app/services/prompt_service.py`의 `PROMPT_VERSIONS`에서 정합니다(현재 system v3, chunk·merge·single v2).

### 화자 분리 (pyannote.audio)
- 모델: `pyannote/speaker-diarization-community-1` (pyannote.audio 4.1.1, Apple GPU/MPS). 12분 33초 녹음 기준 화자 분리 약 24초, 모델 65MB.
- 처리: 음성 인식(단어 시각 모드 → 짧은 문장) → 화자 분리 → 문장마다 시간이 가장 많이 겹치는 화자 배정 → `화자 1`, `화자 2`… (처음 말한 순서). 단어 단위로 더 쪼개는 방식은 비교 결과 화자 분리 잡음을 따라가 더 나빠서 쓰지 않습니다.
- **화자 이름 지정**: 회의 상세 → 전사문 탭 → "화자 이름 지정". 저장하면 현재 회의록의 `화자 N` 표기(담당자·발언자·요약)가 이름으로 바뀌고(조사 이/가·은/는 등 자동 보정), 이후 다시 분석할 때 AI에 `[시:분:초] 이름: 발언` 형태로 전달됩니다.
- AI는 "제가 하겠습니다"처럼 본인이 맡겠다고 한 발언자를 담당자로 적을 수 있고, 근거 검증은 그 발언의 화자와 담당자가 일치하는지 확인합니다.
- 화자 분리에 실패하면 회의 처리는 계속되고(화자 표시 없음) 검토 항목에 이유가 남습니다.
- 한계: 맞장구·겹친 말, 비슷한 목소리, 화자 수 추정 오류. 화자 번호와 실제 인물 연결은 사용자가 지정합니다.

**최초 설정 (1회)**
1. <https://hf.co/pyannote/speaker-diarization-community-1> 사용 조건 동의, <https://huggingface.co/settings/tokens>에서 Read 토큰 발급
2. 토큰을 키체인에 저장: `security add-generic-password -s local-ai-work-assistant-hf -a huggingface -w`
3. 모델 받기: `cd backend && .venv/bin/python -m app.services.diarization_service download`
4. `.env`에 `DIARIZATION_ENABLED=true` 후 재시작

### 오프라인 동작 (외부 전송 차단)
- API·Worker는 시작 시 가장 먼저 `app/offline.py`를 실행해 `HF_HUB_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `PYANNOTE_METRICS_ENABLED=false`를 설정합니다(실행 스크립트에도 동일하게 지정).
  - pyannote.audio 4.x는 사용 통계(모델명·음성 길이·화자 수)를 `otel.pyannote.ai`로 보내는 기능이 **기본으로 켜져 있어** 이를 끕니다.
  - MLX Whisper는 실행할 때마다 huggingface.co에 모델 최신 버전을 조회하고 있었습니다(PHASE 4~6). 오프라인 모드로 차단했습니다.
- 확인: 처리 중 Worker·Backend 프로세스의 네트워크 연결을 0.2초 간격으로 감시한 결과 외부 연결 0건, Worker 로그의 외부 HTTP 요청 0건.
- 모델은 `models/` 폴더에서 로딩합니다. 인터넷이 필요한 작업은 준비 단계의 `model_store fetch`뿐입니다. 자세한 내용은 아래 [폐쇄망 설치 및 운영](#폐쇄망-설치-및-운영)을 참고하세요.

### 프로젝트 용어집
설정 → **프로젝트 용어집**에서 업무 용어와 뜻(필요하면 음성 인식이 잘못 적는 표기)을 등록합니다. 모델을 재학습하는 방식이 아니라, 새로 처리하는 모든 회의에 다음처럼 참고 자료로 전달됩니다.
- **음성 인식**: 용어를 Whisper 초기 프롬프트(표기 힌트)에 포함 — 참석자 이름·용어·안건 순, 300자 이내.
- **AI 분석**: 시스템 프롬프트 끝에 `# 프로젝트 용어집` 섹션으로 뜻을 전달. 용어집 내용을 회의록에 새로 추가하지 말라는 규칙을 함께 넣습니다.
- 이미 만든 회의록에 반영하려면 회의 상세 → 다시 분석 → **음성 인식부터 다시 실행**을 선택합니다.
- API: `GET/POST /api/glossary`, `PUT/DELETE /api/glossary/{id}`. 데이터는 DB(`glossary_terms`)에 저장되며 Git에는 포함되지 않습니다.

### 모델 비교 방법
회의 상세 → **다시 분석** → 모델 선택. 같은 음성이면 전사문을 재사용해 LLM 단계만 실행합니다. 결과 회의록에는 사용한 모델명이 표시됩니다. 직접 수정한 회의록은 덮어쓰기 확인 후에만 바뀝니다.

### 알려진 한계
- 화자 분리 결과는 `화자 N` 번호이며, 실제 인물과의 연결은 사용자가 "화자 이름 지정"으로 합니다. 이름을 지정하기 전에는 담당자를 발언 내용("박정우 책임님이…")으로 판단합니다.
- 논의사항 요약 문장 자체는 근거 인용이 없어 자동 검증이 숫자 확인에 한정됩니다. 최종 회의록은 사용자가 검토·수정하는 것을 전제로 합니다.
- 실측 처리 시간(qwen3:14b): 2분 회의 약 35~40초(한 번 호출), 구간 분석 경로는 구간당 20~35초 + 통합 약 40초.

## 문서 · 이메일 (PHASE 5)

### DOCX — `app/services/document_service.py`
- A4, 맑은 고딕(Windows Word 기준, Mac Word는 Apple SD 고딕으로 대체), 8개 섹션: 회의 개요(요약 포함) · 회의 목적 · 참석자 · 주요 논의사항(표, 시각) · 의사결정 사항(근거 인용·시각) · 담당자별 후속 업무(표) · 미결 사항 · 다음 회의 확인사항.
- `미확인`은 주황색으로 표시해 실제 값과 구분합니다. 표는 고정 너비·테두리를 문서에 직접 지정해 뷰어마다 모양이 달라지지 않게 했습니다.
- 파일: `storage/exports/<회의ID>/<문서ID>.docx`, 다운로드 이름 `YYYYMMDD_<제목>_회의록.docx`. 생성할 때마다 새 버전이 쌓이며 화면에서 개별 삭제할 수 있습니다.

### 이메일 — `app/services/email_service.py`
흐름: **작성 → 미리보기(서버가 보낼 내용 그대로 생성) → 발송 버튼 → 확인 창 → 발송**.
- 미리보기는 수신자·제목·본문·첨부 여부·회의록 수정 시각으로 `content_hash`를 만듭니다. 발송 요청은 같은 해시와 `confirm: true`가 있어야 처리되므로, 사용자가 보지 않은 내용은 발송되지 않습니다. 미리보기 후 회의록이 수정되면 발송이 거부되고 다시 미리보기를 요구합니다.
- AI(Worker)는 발송 기능을 호출하지 않습니다. 발송은 화면의 버튼으로만 이루어집니다.
- 수신자 형식·중복·최대 50명, 제목·주소의 줄바꿈(헤더 주입) 차단. 첨부 DOCX는 발송 시점의 회의록으로 생성되어 문서 목록에도 남습니다.
- 결과(성공/실패와 원인)는 `email_history`에 기록되어 회의 상세와 이력 화면에 표시됩니다.

### 이메일 발송 설정
`.env`에 입력한 뒤 `scripts/stop.sh && scripts/start.sh`로 재시작합니다.

```
SMTP_HOST=smtp.gmail.com        # Microsoft 365: smtp.office365.com
SMTP_PORT=587                   # 465면 SSL 자동 사용
SMTP_USE_TLS=true
SMTP_USERNAME=me@example.com
SMTP_FROM=me@example.com
SMTP_FROM_NAME=AI 회의록 비서
```

비밀번호(Gmail은 [앱 비밀번호](https://myaccount.google.com/apppasswords))는 둘 중 하나로 넣습니다.
- `.env`의 `SMTP_PASSWORD=` (파일은 Git에 포함되지 않음)
- 또는 macOS 키체인에 저장하고 `.env`에는 서비스 이름만 지정 (권장):

```bash
security add-generic-password -s local-ai-work-assistant-smtp -a me@example.com -w
```

```
SMTP_KEYCHAIN_SERVICE=local-ai-work-assistant-smtp
```

설정 화면의 **SMTP 연결 테스트**로 로그인만 확인할 수 있습니다(메일은 보내지 않음).

## 프로젝트 메모리 (PHASE 8)

회의를 프로젝트별로 묶어 두면, 새 회의록을 만들 때 같은 프로젝트의 이전 회의(결정사항·미완료 업무·이슈·원문)를 참고해 연속성 있는 회의록을 만듭니다. 모든 처리는 로컬(Ollama·SQLite)에서 이루어집니다.

### 사용 흐름
1. **프로젝트** 메뉴에서 프로젝트를 만듭니다 (코드·설명·고객사·담당자·기간·상태·키워드).
2. **새 회의록 생성**에서 프로젝트를 고르면 안건에 맞춰 관련 과거 회의와 미완료 업무가 표시됩니다. 참조할 과거 회의를 고르거나, 과거 참조를 끌 수 있습니다. 프로젝트 없이도 회의록을 만들 수 있습니다.
3. 처리가 끝나면 회의록 탭 위쪽 **이전 회의와의 연속성** 카드에서 완료·진행·지연·확인 필요 업무, 바뀐 결정, 해결된 이슈, 신규 업무를 출처 회의 링크와 함께 확인합니다.
4. **프로젝트 메모리** 탭에서 AI 제안을 검토합니다. 승인한 항목만 프로젝트 데이터(결정·이슈·요약, 이전 업무 상태, 결정 변경)에 반영됩니다. 수정 후 반영, 제외, 반영 취소가 가능합니다.
5. 기존 회의는 회의 화면의 "프로젝트 연결" 또는 프로젝트의 "기존 회의 연결"로 묶을 수 있습니다.

### 동작 원리
| 단계 | 내용 | 코드 |
|---|---|---|
| 검색 | 같은 프로젝트의 **이전 날짜** 회의만, 안건 관련도(한국어 BM25·조사 제거·용어집 표기) → 미완료 업무 → 관련 결정 → 최근순 | `app/services/history_search.py` |
| 참조 | 과거 기록을 `[P1]…` 번호를 붙여 `<past_records>` **데이터 블록**으로 전달(지시로 해석 금지), 받은 참조는 회의록과 함께 저장 | `app/agents/project_memory_agent.py` |
| 검증 | 과거 내용을 이번 회의 결정·업무로 쓰면 제외, 없는 `[P#]` 제거, 상태 변경은 **이번 회의 전사문의 근거 문장**과 상태 표현(완료·지연·취소…)이 있을 때만, 같은 업무는 기존 업무에 연결 | `app/agents/continuity_agent.py` |
| 반영 | AI 제안 → 사용자 승인 → `project_decisions`·`project_issues`·`project_memory`·이전 업무 상태·`meeting_relations` | `app/services/memory_service.py` |

- 다른 프로젝트의 회의는 검색·참조·변경 대상이 되지 않습니다(승인 시점에도 다시 확인).
- 사용자가 승인하기 전에는 기존 업무·결정·이슈·프로젝트 상태가 바뀌지 않습니다.
- 프로젝트를 삭제해도 회의록은 삭제되지 않고 연결만 해제됩니다(프로젝트 코드 입력 확인).
- DOCX·이메일 출력은 기존 형식 그대로입니다.

### 검증
```bash
cd backend && .venv/bin/python -m tests.history_eval                 # 과거 회의 검색 품질 (임시 DB)
cd backend && .venv/bin/python -m tests.integration.memory_check     # 로컬 LLM 연속성 분석 (임시 DB)
scripts/offline/run-offline-test.sh project_memory_e2e               # 실제 음성 2회 회의 + 다른 프로젝트, 인터넷 차단 상태 (테스트 1~12)
```
평가·통합 테스트는 실제 DB(`database/`)를 쓰지 않습니다(임시 DB가 아니면 실행을 거부).

최근 결과(2026-11-25): 인터넷 차단 상태 통합 테스트 33/33 × 3회 연속(명세 테스트 1~12 전부, 외부 연결 0건), 로컬 LLM 연속성 13/13, 검색 평가 hit@1 1.0 · 관련 판정 정밀도 0.92. 발견·수정 내역과 한계는 [PHASE8-summary.md](docs/test-reports/PHASE8-summary.md)에 있습니다.

### 알려진 한계
- 과거 회의 검색은 어휘 기반입니다. 같은 뜻의 다른 표현("산출물 문서 포맷" ↔ "보고서 양식")은 찾지 못합니다. 로컬 임베딩 모델 도입은 별도 승인 후 검토합니다.
- 업무 상태 판단(완료·지연)은 근거 문장의 표현 규칙에 의존합니다. 최종 반영은 사용자 승인으로 확정합니다.
- 모델이 회의록 본문에 `[P#]` 출처를 거의 쓰지 않습니다. 연속성은 별도 카드로 표시합니다.
- 음성 인식 오류(예: "사사오입" → "4452부")는 그대로 반영될 수 있습니다. 자주 쓰는 용어는 용어집에 등록하고, 승인 시 "수정 후 반영"으로 고칩니다.

## 업무 문서 검색 (PHASE F)

프로젝트마다 업무 문서를 등록하고, 그 프로젝트의 문서와 회의 기록에서 근거 위치와 함께 찾습니다. 메뉴: **문서**, 프로젝트 상세의 **문서** 탭.

- **형식**: PDF(쪽) · DOCX(제목 절·표) · XLSX(시트·행, 수식은 계산하지 않고 저장된 값만) · PPTX(슬라이드·표·발표자 노트) · TXT/MD(줄·제목). 최대 50MB(`MAX_DOCUMENT_MB`)
- **업로드 검증**: 확장자, MIME, 파일 시그니처, 압축 폭탄(DOCX/XLSX/PPTX), 같은 프로젝트의 중복 파일(409). 파일 이름은 표시용으로만 쓰고 저장 경로는 서버가 정합니다.
- **색인 상태**: 색인 대기 → 검색 가능 / 텍스트 없음(스캔 PDF, 글자 정보가 깨진 PDF) / 읽기 실패(암호 PDF, 손상 파일). 문자 인식(OCR)은 지원하지 않습니다.
- **검색**: 프로젝트 필수. 조사를 떼고 한글 2글자 단위로 색인(FTS5)한 뒤 회의 검색과 같은 BM25 규칙으로 순위를 매깁니다. 용어집 별칭도 함께 찾습니다. 다른 프로젝트의 문서·회의는 결과와 점수 계산에 쓰이지 않습니다.
- **근거**: 문서 결과는 문서·쪽/절/시트/슬라이드·일치 단어, 회의 결과는 회의·기록 종류·발언 시각(전사문 위치로 이동)을 보여 줍니다.
- **문서 내용은 지시가 아닙니다**: LLM에 넣을 때는 `<reference_documents>` 데이터 블록 안에 인용만 하며, 블록을 닫거나 새 지시처럼 보이게 하는 표시는 무력화합니다(`app/agents/knowledge_agent.py`, PHASE G 대화에서 사용).
- 프로젝트를 삭제하면 문서는 남고 연결만 해제되어 어떤 프로젝트에서도 검색되지 않습니다. 문서 삭제는 원본 파일과 색인을 지우며 감사 로그에 남습니다.
- 평가: `cd backend && .venv/bin/python -m tests.knowledge_eval` (hit@1 1.0, recall@3 1.0, 정밀도 0.88, 다른 프로젝트 노출 0). 같은 단어가 없는 동의어 질의는 recall@3 0.4로, 의미 기반 검색(임베딩)은 아직 없습니다.

## AI 어시스턴트 (PHASE G)

메뉴 **AI 어시스턴트**에서 업무를 자연어로 묻습니다. 답은 사용자의 기록(회의·업무·결정·이슈·변경 이력·업무 문서)에서만 만들고, 문장마다 근거 번호 [S#]를 붙입니다. 근거를 누르면 해당 회의(발언 시각)·문서(해당 단락)로 이동합니다.

- **질문 해석은 규칙으로**: 질문 종류(진행 상황·업무·결정·이슈·일정 변경·보고서 초안·검색·일반 질문·작업 요청), 기간(오늘·이번 주·지난달·N월·최근 N일 등, 서버 날짜 기준), 프로젝트(대화에 고정한 프로젝트 > 질문에 나온 프로젝트 > 전체를 프로젝트별로 분리)를 규칙으로 정합니다. 같은 질문은 항상 같은 기록을 읽습니다.
- **프로젝트 분리**: 프로젝트를 고정한 대화는 다른 프로젝트를 읽지 않습니다. 다른 프로젝트만 묻는 질문에는 범위 안내만 합니다.
- **근거 확인**: 없는 근거 번호는 지우고, 근거 없는 문장에는 '근거 없음'을 붙이며, 기록에 없는 날짜는 메모로 알립니다. 근거가 하나도 없으면 '근거 부족'으로 표시합니다. 관련도가 높은데 답변에 인용되지 않은 기록(서로 다른 기록 등)은 메모로 알려 줍니다.
- **일반 지식은 따로**: 모델의 일반 설명은 '일반 지식' 칸에만 표시하고 업무 사실과 섞지 않습니다.
- **기록이 없으면 확인 불가**: 찾은 기록이 없으면 AI를 호출하지 않고 '확인 불가'로 답합니다.
- **작업을 하지 않음**: 메일 발송·상태 변경·삭제·승인 요청에는 정해진 안내만 하고 데이터는 바꾸지 않습니다.
- **메모리 보호**: 회의 분석이 진행 중이면 AI 없이 찾은 기록만 보여 줍니다. Ollama에 연결할 수 없을 때도 같습니다.
- 대화는 로그인한 사용자 본인만 볼 수 있습니다. 대화 삭제는 감사 로그에 남습니다. 프롬프트: `app/prompts/chat_system_v1.md`.
- 실제 LLM 평가: `cd backend && .venv/bin/python -m tests.integration.chat_eval` (격리 DB, 12개 질문).

## 보고서 (PHASE H)

메뉴 **보고서**(또는 프로젝트 상세의 보고서 탭)에서 7종 보고서를 만듭니다: 주간·월간 업무보고, 프로젝트 진행, 회의 결과, 기술 검토, 프로젝트 이슈, 업무 처리 결과.

- **선택 항목**: 종류, 프로젝트(주간·월간·업무 결과는 여러/전체 프로젝트 가능), 기간(이번 주·지난주·이번 달·지난달 바로 선택), 담당자, 회의(회의 결과), 검토 주제(기술 검토). 내보내기 형식(DOCX·PDF)은 보고서 화면에서 고릅니다.
- **초안**: 백그라운드 작업(`report_generate`)으로 로컬 AI가 섹션 본문만 씁니다. 모든 줄에 근거 [S#]를 붙이고, 채팅과 같은 검증(없는 근거 제거·근거 없는 줄 표시·기록에 없는 날짜 알림)을 거칩니다. **업무·이슈·결정 표는 DB에서 그대로** 만들어 AI가 상태·담당·날짜를 바꿀 수 없습니다. AI를 쓸 수 없으면 기록 목록으로 초안을 만들고 알려 줍니다.
- **버전 관리**: AI 초안, 사용자 수정, 이전 버전 복원이 모두 새 버전으로 쌓이고 덮어쓰지 않습니다. 수정본 위에 AI 초안을 다시 만들 때는 확인을 받습니다. 동시에 고친 경우(기준 버전 불일치) 저장을 거부합니다.
- **확정**: 확정하면 수정·다시 생성이 막히고, 확정 해제로 되돌릴 수 있습니다. 생성·수정·확정·해제·내보내기·삭제는 감사 로그에 남습니다.
- **내보내기**: DOCX(python-docx), PDF(reportlab + 나눔고딕 내장, `backend/app/assets/fonts/`, OFL). 제목·상태(초안이면 "검토 필요")·섹션·표·근거 자료 부록이 들어갑니다.
- 실제 LLM 평가: `cd backend && .venv/bin/python -m tests.integration.report_eval` (격리 DB, 7종).

## 메일 (PHASE I)

메뉴 **메일**에서 보고서·프로젝트 진행 현황 메일을 쓰고, 연락처를 관리하고, 모든 발송 이력을 봅니다. 회의록 메일은 기존처럼 회의 화면의 ‘문서 · 이메일’ 탭에서 보냅니다(연락처에서 수신자를 고를 수 있게 추가).

- **보고서 메일**: 확정된 보고서만 보낼 수 있습니다(보고서 화면의 ‘메일로 보내기’). 본문은 보고서 섹션으로 만들고 [S#]·‘근거 없음’ 표시는 빼며, 근거 자료는 첨부한 보고서 파일(PDF·DOCX, 보낼 때 현재 확정 버전으로 생성)에 있습니다.
- **프로젝트 진행 현황 메일**: 최근 회의, 진행 중 업무(지연 포함), 결정사항, 미결 이슈를 **DB에서 그대로** 만듭니다(AI 없음). 프로젝트의 업무 문서와 확정 보고서를 첨부할 수 있습니다(합계 `EMAIL_MAX_ATTACHMENT_MB`, 기본 20MB).
- **AI 요약(선택)**: ‘AI 요약 문장 넣기’를 누르면 로컬 AI가 초안 내용만으로 2~4문장 요약을 써서 인사말 뒤에 넣습니다. 원문에 없는 날짜는 경고합니다. 회의 분석 중에는 실행하지 않습니다.
- **승인 후 발송**: 미리보기가 보낼 내용(수신자·제목·본문·첨부) 그대로를 보여 주고, 확인 창에서 ‘보내기’를 눌러야 발송합니다. 미리보기 뒤에 본문·첨부 선택·첨부 파일 내용·보고서 버전이 바뀌면 거부합니다(다시 미리보기). 연락처에 없는 주소와 본문에 남은 근거 표시는 경고합니다. AI는 발송 기능을 호출하지 않습니다.
- **연락처**: 이름·이메일(중복 불가)·소속·담당 프로젝트. 담당 프로젝트 연락처는 그 프로젝트 메일의 받는 사람으로 미리 채웁니다.
- **기록**: 발송 결과(성공·실패와 오류)를 모두 남기고, 발송·연락처 변경은 감사 로그에 남습니다. SMTP 설정과 비밀번호는 기존처럼 `.env` 또는 macOS 키체인에만 둡니다.

## 워크플로 (PHASE J)

메뉴 **워크플로**(회의 화면의 ‘워크플로로 진행’)에서 여러 단계를 이어서 진행합니다. 정의는 코드(`backend/app/workflows/definitions.py`)에 있고 실행과 단계 기록만 DB에 저장합니다.

| 워크플로 | 단계 |
|---|---|
| 회의 → 보고서 → 메일 | 회의 분석(작업 대기: 음성 전처리 → 음성 인식·화자 분리 → 과거 회의 조회·회의록·업무 추출) → 회의록 검토(승인) → 보고서 초안 요청 → 보고서 초안 작성(작업 대기) → 보고서 검토·확정(승인) → 메일 발송(직접 처리, 건너뛰기 가능) |
| 주간 보고 → 메일 | 보고서 초안 요청 → 보고서 초안 작성 → 보고서 검토·확정(승인) → 메일 발송(직접 처리) |

- **단계 종류**: 자동, 작업 대기(다른 작업이 끝나기를 기다림), 승인 필요(사람이 승인·반려), 직접 처리(다른 화면에서 사람이 함).
- **승인**: 보고서 확정은 ‘보고서 검토·확정’ 승인에서만 일어납니다. 워크플로는 메일을 보내지 않으며, 메일 화면에서 미리보기 → 보내기로 사람이 보내면 그 단계가 끝납니다. 승인·반려·건너뛰기·재시도·취소는 감사 로그에 남습니다.
- **재시도**: 실패하면 실패한 단계부터 다시 실행하고 끝난 단계는 다시 하지 않습니다(회의 분석·보고서 초안은 새 작업으로 다시 요청). 단계마다 시도 횟수·오류·결정자·메모가 남습니다.
- **중복 방지**: 같은 회의(주간 보고는 같은 프로젝트·같은 주)로 진행 중인 실행이 있으면 시작하지 않습니다(409).
- **진행 확인**: 작업자가 작업 사이사이 대기 중인 단계를 다시 확인합니다(사람의 승인만 기다리는 실행은 건너뜀). 화면의 ‘지금 상태 확인’으로 바로 확인할 수도 있습니다.
- 취소해도 이미 만든 회의록·보고서·보낸 메일은 그대로 남습니다.

## 대시보드 · 메뉴 (PHASE K)

- **대시보드**: 전체·진행 중 프로젝트, 이번 주 회의, 미완료·지연 업무, 검토할 보고서 초안, AI 처리 상태, **프로젝트별 업무 진행 막대**(완료·진행 중·대기·보류·지연), 이번 주 업무 요약(회의·새 업무·완료·마감 예정·결정), 지연 업무, 최근 결정사항, 주요 이슈(확정 이슈의 심각도 순), 최근 보고서·회의록 문서, 승인·확인 대기 알림.
- 숫자는 다른 화면과 같은 규칙(업무 상태 표시·지연 판정)으로 세며, 테스트가 DB 직접 조회 값과 대조합니다. 숫자·항목을 누르면 해당 화면(업무 `?overdue=1`, 보고서 `?status=DRAFT` 등)이 그 조건으로 열립니다.
- 이번 주 = 월요일~일요일. ‘최근 회의’ 날짜는 오늘까지 열린 회의 기준입니다(앞으로 잡힌 회의 제외). 보관한 프로젝트는 진행 막대에서 뺍니다.
- **메뉴**: 지시서 순서(대시보드 → AI 어시스턴트 → 프로젝트 → 회의록 → 업무 → 결정사항 → 이슈 → 문서 → 보고서 → 워크플로 → 설정)를 묶음(프로젝트 업무 / 보고·공유 / 기타)으로 정리했고, 메일·이력은 관련 묶음에 두었습니다.

## 프로젝트 포트폴리오 · 조직 · 권한 (SI-C)

설계: [docs/SI-B-design.md](docs/SI-B-design.md) · 현황 분석: [docs/SI-A-analysis.md](docs/SI-A-analysis.md)

- **역할 두 단계**: 시스템 역할(`users.role` — 관리자·PM·PL·구성원)과 프로젝트 역할(`project_members` — PM·PL·구성원·테스트 담당). 프로젝트 안에서 할 수 있는 일은 **프로젝트 역할**로 정해집니다. 관리자는 모든 프로젝트를 봅니다. 처음 만든 계정은 관리자이고, 기존 계정은 마이그레이션 0004에서 관리자 + 기존 프로젝트의 PM이 되어 이전과 똑같이 쓸 수 있습니다.
- **프로젝트 범위**: 구성원이 아닌 프로젝트는 목록·포트폴리오에 보이지 않고, 주소에 `{project_id}`가 들어간 **모든 API**(위험·인텔리전스·브리핑 등 기존 API 포함)가 ‘없는 프로젝트’와 같은 404로 답합니다. 거부는 감사 로그(`ACCESS_DENIED`)에 남습니다. 회의·업무 등 프로젝트 id가 주소에 없는 기존 API와 AI 어시스턴트·검색의 권한 적용은 SI-K에서 합니다(지금은 사용자 1명).
- **프로젝트 ‘조직 · 단계’ 탭**: 구성원 추가·역할 변경·제외(마지막 PM은 뺄 수 없음, 제외해도 기록 유지), 단계(기본 단계 착수~종료 또는 직접 추가, 계획·실적 일자, ‘진행 중’ 단계가 현재 단계), 프로젝트 종료·다시 진행(종료일·메모), 변경 이력. 프로젝트 수정 화면에 ‘수행 범위’ 추가.
- **프로젝트 포트폴리오** `/portfolio`: 볼 수 있는 프로젝트마다 PM·PL, 현재 단계, 업무 완료율과 기간 경과율, 기한 지난 업무, 미해결·반복 이슈, 위험도와 주요 위험 신호, 최근·다음 회의. 수치는 인텔리전스 탭과 같은 계산(테스트로 대조)이며, 완료율이 경과율보다 20%p 이상 낮으면 ‘기간 대비 뒤처짐’.
- **추적성 연결 기반** (`traceability_links`, 화면은 SI-G): 객체 11종 × 관계 9종 중 허용 조합만, 같은 프로젝트끼리만, 자기 자신·중복·의존 순환 금지. 회의 업무·결정·이슈와 회의 사이처럼 기존 컬럼이 이미 나타내는 연결은 복사하지 않고 읽을 때 함께 보여 줍니다(수정 불가). AI·규칙이 만든 연결은 ‘제안’으로 저장되어 PM·PL이 확정하기 전에는 확정 연결로 세지 않습니다. 회의를 삭제하면 그 회의와 함께 지워지는 기록의 연결은 삭제 표시로 정리하고, 다른 프로젝트로 옮겨진 대상의 연결은 숨기고 점검(`/trace/integrity`)에 보고합니다.

## 처음 설정

```bash
cp .env.example .env            # 이미 있으면 생략. SMTP 값은 PHASE 5에서 입력
cd backend && uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements-dev.txt   # 운영만: requirements.txt
cd ../frontend && npm install
```

### 로그인 계정 (PHASE C부터 필수)
모든 화면과 API에 로그인이 필요합니다. 처음 접속하면 관리자 계정을 만드는 화면이 나옵니다.
1. 브라우저에서 `http://<Mac mini IP>:3000` 접속 → "아직 계정이 없습니다" 화면
2. **Mac mini 터미널**에서 일회용 설정 코드 확인: `cat logs/setup-code.txt`
3. 설정 코드, 사용자 이름, 비밀번호(8자 이상)를 입력 → 계정이 만들어지고 로그인됩니다(코드는 1회용이라 바로 삭제됨)

또는 터미널에서 직접 만듭니다: `cd backend && .venv/bin/python -m app.core.auth create-user <이름>` (비밀번호 입력 요청)

- 세션: 7일, 12시간 동안 사용하지 않으면 만료. 비밀번호를 바꾸면 모든 기기에서 로그아웃됩니다.
- 같은 계정으로 로그인에 5번 실패하면 60초 동안 잠깁니다.
- 로그인·발송·삭제·상태 변경·승인·설정 변경은 감사 로그(`GET /api/audit-logs`)에 남습니다.
- 통합 테스트(`scripts/offline/run-offline-test.sh`)는 격리 DB에 임시 계정을 만들어 씁니다. 실행 중인 앱을 대상으로 E2E를 돌릴 때는 `E2E_USER`·`E2E_PASSWORD` 환경변수를 지정합니다.

## 실행 / 중지 / 점검

```bash
scripts/start.sh          # 개발 모드 (backend --reload, next dev)
scripts/start.sh prod     # 프로덕션 빌드 후 실행
scripts/health-check.sh   # Ollama, Backend, Frontend, 프록시, Worker, DB·LLM·STT 상태
scripts/stop.sh           # Frontend/Worker/Backend 중지 (Ollama는 건드리지 않음)
```

- 웹: <http://localhost:3000> (같은 LAN: `http://<Mac mini IP>:3000`)
- API 상태: `GET /api/health`
- 로그: `logs/backend.log`, `logs/worker.log`, `logs/*.out.log`

## 테스트

```bash
cd backend && .venv/bin/python -m pytest -q     # 임시 DB·저장소, ffmpeg로 만든 실제 음성, 로컬 SMTP 서버(aiosmtpd)로 검증
cd frontend && npm test && npm run typecheck && npm run lint && npm run build
```

## 통합 테스트 (PHASE 6)

정답이 정해진 한국어 회의 음성을 macOS TTS로 합성해 실제 경로(`:3000`)로 처리하고 자동 채점합니다. 보고서는 `docs/test-reports/`에 저장됩니다.

```bash
cd backend
.venv/bin/python -m tests.integration.e2e run short     # 2분 회의
.venv/bin/python -m tests.integration.e2e run long      # 36분 회의
.venv/bin/python -m tests.integration.e2e recovery      # Worker 강제 종료·Ollama 연결 실패·잘못된 파일
.venv/bin/python -m tests.integration.e2e persistence   # 전체 재시작 후 데이터 비교
```

최근 결과: short 16/17, long 26/27(실패는 모두 STT 이름 오인식이며 회의록에서는 보정됨), recovery 9/9, persistence 4/4. 36분 회의 처리 약 4.7분. 자세한 내용과 남은 한계는 [PHASE6-summary.md](docs/test-reports/PHASE6-summary.md)를 참고하세요.

## 폐쇄망 설치 및 운영

외부 인터넷 없이 동작합니다. 필요한 네트워크는 LAN 사용자 접속(`:3000`)과 내부 메일 릴레이(SMTP)뿐입니다. 점검 결과, 반입 목록, 메모리 측정값, 남은 한계는 [docs/OFFLINE.md](docs/OFFLINE.md)에 정리했습니다.

### 1) 준비 — 개발 환경(인터넷 연결)에서 1회
```bash
# STT·화자 분리 모델 → models/ (화자 분리는 HF 토큰이 키체인에 있어야 함. 토큰은 이 단계에서만 사용)
cd backend
.venv/bin/python -m app.services.model_store fetch
.venv/bin/python -m app.services.model_store verify --load

# Python 패키지: 버전 고정 목록 + wheel 묶음
uv pip freeze -p .venv/bin/python --exclude-editable > requirements.lock.txt
uvx --from pip pip download -r requirements.lock.txt -d ../wheelhouse --only-binary=:all:

# LLM 모델: manifest + blob만 복사, sha256 검사
cd .. && scripts/offline/ollama-models.sh export /Volumes/<반입매체>/ollama-backup qwen3:14b

# Frontend
cd frontend && npm ci && npm run build
```
반입할 것: 프로젝트 폴더(`models/`, `wheelhouse/`, `frontend/node_modules`, `frontend/.next` 포함), `ollama-backup/`, uv의 Python 3.12 런타임, Homebrew 도구(`ollama`, `ffmpeg`, `node@22`, `uv`). Homebrew 도구의 오프라인 설치는 아직 검증하지 않았습니다(docs/OFFLINE.md 6-3).

### 2) 설치 — 폐쇄망 장비
```bash
cd backend
UV_OFFLINE=1 uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python --offline --no-index --find-links ../wheelhouse -r requirements.lock.txt
.venv/bin/python -m app.services.model_store verify --load        # 네트워크·토큰 없이 두 모델 로딩 확인
cd ..
scripts/offline/ollama-models.sh import /Volumes/<반입매체>/ollama-backup   # sha256 검사 후 ~/.ollama/models로 복원
scripts/ollama-offline.sh apply                                    # Ollama에 OLLAMA_NO_CLOUD=1, 127.0.0.1 바인딩
cp .env.offline.example .env.offline                               # SMTP_HOST 등 내부 값 입력
```

### 3) 운영
```bash
APP_ENV_FILE=.env.offline scripts/start.sh prod
APP_ENV_FILE=.env.offline scripts/health-check.sh   # 실행 중인 프로세스의 HF_HUB_OFFLINE·PYANNOTE_METRICS_ENABLED·OLLAMA_NO_CLOUD까지 확인
scripts/stop.sh
```
- 모델은 실행 중에 다운로드되지 않습니다. `models/` 폴더가 없으면 오류를 내고 멈춥니다(`HF_HUB_OFFLINE=1`).
- 클라우드 모델(`*-cloud`)은 Ollama와 앱 양쪽에서 거부합니다.
- `brew services restart ollama`를 실행하면 `OLLAMA_NO_CLOUD`가 빠집니다. `scripts/ollama-offline.sh status`로 확인하고, 빠졌으면 `apply`를 다시 실행하세요.
- LLM 모델 백업 손상 여부 확인: `scripts/offline/ollama-models.sh verify <폴더>`

### 4) 폐쇄망 검증 테스트
```bash
scripts/offline/run-offline-test.sh
```
- macOS 샌드박스로 외부 연결과 DNS를 차단하고 localhost만 허용합니다. 그 안에서 별도 DB로 업로드 → STT → 화자 분리 → 회의록 → DOCX → 내부 SMTP → SQLite까지 실행하고, 외부 연결이 없는지 감시합니다.
- 테스트 중에는 정상 서비스를 멈췄다가 끝나면 다시 시작합니다.
- 최근 결과: 14/14, 외부 연결 0건.

## 보안 원칙
- 외부 AI API 미사용, 모든 음성·텍스트는 이 Mac에서만 처리
- Ollama·Backend는 `127.0.0.1` 바인딩, Frontend만 LAN 노출, 포트포워딩 없음
- `.env`, `storage/`, `database/`, `logs/`는 Git에 포함하지 않음
- 이메일은 사용자가 미리보기 후 발송 버튼을 누르고 확인했을 때만 전송, 미리보기 이후 내용이 바뀌면 발송 거부
- SMTP 비밀번호는 `.env` 또는 macOS 키체인에만 저장하며 API·화면·로그에 노출하지 않음
- 회의 삭제 시 음성·전사문·DOCX 파일 모두 삭제, DOCX는 개별 삭제 가능
- 로그인 필수(scrypt 해시, HttpOnly·SameSite=Strict 세션 쿠키, 토큰은 해시만 저장), 상태를 바꾸는 요청은 `X-Requested-With` 헤더 확인(CSRF 방어)
- 첫 계정은 Mac mini에서만 읽을 수 있는 일회용 코드로만 생성. 접속 IP는 판단에 쓰지 않음(Next.js 프록시 뒤에서는 위조 가능함을 확인)
- DB 구조 변경은 버전 기반 마이그레이션(추가만 허용, 적용 전 자동 백업 `database/backups/`)

## 진행 현황

| Phase | 내용 | 상태 |
|---|---|---|
| 0 | 개발환경 분석·설치 | ✅ 완료 |
| 1 | 프로젝트 초기화 | ✅ 완료 |
| 2 | Frontend UI (Mock) | ✅ 완료 |
| 3 | Backend API·DB·Worker | ✅ 완료 (STT·LLM 단계 제외) |
| 4 | Ollama·MLX Whisper 연동 | ✅ 완료 |
| 5 | DOCX·이메일 | ✅ 완료 (실제 발송은 SMTP 계정 입력 필요) |
| 6 | 통합 테스트 | ✅ 완료 |
| 6-1 | 로컬 AI 폐쇄망 검증 | ✅ 완료 (Homebrew 도구 오프라인 설치는 미검증) |
| 7 | 로컬 운영(launchd, 백업) | ⏳ 예정 |
| 8 | 프로젝트 메모리 (8-1 ~ 8-8) | ✅ 완료 (의미 기반 검색은 PI-6에서 도입) |

## 변경 이력
- **SI-C 포트폴리오 · 프로젝트 관리 · 권한 · 추적성 기반**:
  - 신규 테이블 5개(`organizations`, `project_members`, `project_phases`, `traceability_links`, `entity_history`), 기존 테이블 컬럼 추가(`users`: role·display_name·email·organization_id, `projects`: scope·closed_at·closing_note). 마이그레이션 0004: 기존 계정 → 관리자, 기존 프로젝트의 PM으로 등록(빈 값 채우기·추가만). 실제 DB 복사본에서 먼저 적용해 48개 테이블 중 users·project_members·schema_version만 바뀐 것을 확인한 뒤 실제 DB에 적용(자동 백업 `database/backups/meeting-before-v0004-*.db`)
  - 마이그레이션 안전 테스트: `UPDATE … SET 컬럼 = '값' WHERE 같은 컬럼 IS NULL` 형태(빈 값 채우기)만 허용하도록 좁게 조정하고, 다른 형태는 계속 막히는지 테스트 추가
  - API: `/api/portfolio`, `/api/me/access`, `/api/users`, 프로젝트 구성원·단계·종료·다시 진행·변경 이력, 추적성 연결 생성·조회·삭제·확정/거절·규칙·점검. 프로젝트 생성은 관리자·PM만, 만든 사람이 그 프로젝트의 PM
  - 화면: 메뉴 ‘프로젝트 포트폴리오’, 프로젝트 상세 ‘조직 · 단계’ 탭, 수정 폼 ‘수행 범위’, 권한이 없으면 수정·보관·삭제 버튼 숨김
  - pytest 472개(SI-C 37개 추가), vitest 66개. 변이 확인 30개 모두 테스트가 잡음
- **Project Intelligence PI-9 통합 테스트·성능**:
  - 네트워크 차단 샌드박스 통합 테스트 `scripts/offline/run-offline-test.sh project_intel_e2e`: 실제 음성(TTS) → STT → 화자 분리 → 로컬 qwen3:14b → 규칙 점검·결정 흐름·위험 신호 → 브리핑·문서 검색(bge-m3)·인텔리전스. 일정 변경·상충 결정·반복 이슈 프로젝트와 같은 단어를 쓰는 다른 프로젝트, 긴 회의(36분) 포함. 첫 실행 41개 중 40개 통과(보고서 `docs/test-reports/20261126-1009-e2e-project-intelligence-offline.md`)
  - 통합 테스트로 찾아 고친 것: 한 단어 주제의 짧은 결정('앱 출시일은 12월 10일로 확정합니다')끼리 충돌을 못 찾던 문제, 첫 회의 업무에 연결된 업무의 기한을 최근 기한이 아닌 처음 기한과 비교하던 문제, 브리핑 일정 변경 이력에 회의에서 말한 기한 변경이 빠지던 문제, 승인으로 처음 정해진 마감일이 인텔리전스 일정 변경에서 빠지던 문제, 일정 문구의 날짜 중복 표기
  - 측정(긴 회의): 전체 361초(LLM 242초), 인텔리전스 후처리 0.01초, Ollama 적재 모델 최대 10.9GB(qwen3:14b + bge-m3), 시스템 여유 메모리 최저 16%. 인텔리전스 탭 5~19ms, 문서 검색 64ms, 프로젝트 캐시 재사용 59회
  - 모든 API 경로가 로그인 없이 401인지 자동으로 확인하는 테스트 추가. pytest 435개
- **Project Intelligence PI-8 프로젝트별 인텔리전스 대시보드**:
  - 프로젝트 상세 '인텔리전스' 탭: 진행 현황(지난·예정 회의, 최근 회의, 기간 D-day·경과율), 업무 수(전체·상태별·미완료·지연·담당자 미정, 완료율은 취소 제외), 반복 이슈, 최근 변경·충돌 결정, 일정 변경 내역(회의 발언·승인 반영·업무 화면 수정 구분), 위험 분석 요약, 최근 회의, 다음 회의 확인 사항
  - 모든 영역에 근거 종류를 표시: '기록 기준'(DB 수치·규칙 결과, 업무·결정·이슈 화면과 같은 기준), '회의록 기준'(AI가 작성한 회의록 내용), 'AI 추정'(검증을 통과한 위험 요약)
  - 아직 열리지 않은 회의는 지난 회의 수·최근 회의·반복 이슈·결정 변경에 넣지 않음. 읽기 전용(업무·이슈·결정을 바꾸지 않음), 캐시된 프로젝트 스냅샷을 사용
  - 새 API `GET /api/projects/{id}/intelligence`. DB 변경 없음. pytest 430개
- **Project Intelligence PI-7 위험 분석**:
  - 프로젝트 기록에서 규칙으로 7가지 위험 신호를 찾음: 동일 이슈 반복, 일정 반복 변경, 장기 미완료, 담당자 미지정, 미결 사항 장기 유지, 같은 업무 반복 지연, 상충 요구사항. 예측이 아니라 기록 기준이며, 업무·이슈·결정은 바꾸지 않음
  - 신호마다 측정값(회의 수·변경 횟수·지난 날)을 기준값과 비교해 낮음/보통/높음. 근거가 부족하면 '판단 보류'(지난 회의가 기준보다 적음, 완료로 언급됐는데 상태는 미완료, 상대 표현뿐인 일정 변경, 확정 여부를 알 수 없는 결정)로 두고 프로젝트 위험도에 넣지 않음
  - 기준값은 설정 화면 '위험 신호 기준'에서 조정(신호별 사용 여부·낮음·보통·높음, 판단에 필요한 최소 회의 수). 반복 미완료 기준(기존 3회 고정)도 이 설정을 따름
  - 프로젝트 상세 '위험 분석' 탭: 프로젝트 위험도와 이유, 신호별 근거 회의·발언 링크, 해제/다시 표시(해제 후 위험도가 오르면 다시 표시). 'AI 요약'은 요청할 때만 로컬 모델이 작성하고, 숫자·근거 번호·미래 단정 표현을 검사해 통과한 문장만 'AI 추정'으로 표시
  - DB 변경 없음(PI-1의 `risk_signals` 사용). pytest 421개
- **Project Intelligence PI-6 지식 베이스 보완**:
  - 의미 기반 검색: 사용자 승인으로 로컬 임베딩 모델 bge-m3(약 1.2GB, MIT, Ollama) 도입. 문서 단락·회의 기록의 벡터는 작업자가 계산하고 같은 문장은 해시로 한 번만 계산(재색인해도 재사용). 검색 때는 질문만 계산
  - 결합 방식: 단어 검색 결과는 그대로 먼저, 뜻이 비슷한 결과만 뒤에 '의미 유사'로 덧붙임. 평가셋에서 정밀도 변화 없이 동의어 질의 recall 0.40 → 0.80(문서), 0/2 → 2/2(회의), 답이 없는 질의는 여전히 결과 없음
  - 문서 유형 필터(PDF·Word·Excel·PowerPoint·텍스트·Markdown), 검색 화면의 의미 검색 켜기/끄기·준비 상태. 모델에 연결되지 않으면 단어 검색 결과만 표시
  - 새 표 `embedding_cache`(추가만). pytest 390개
- **Project Intelligence PI-5 결정 충돌 탐지**:
  - 결정마다 확정 / 제안·검토 / 보류를 원문 발언의 표현 규칙으로 판단(회의록 문장보다 원문 발언 우선, 사용자가 승인한 프로젝트 결정은 확정). 표현으로 판단 못 한 문장만 로컬 AI가 추정하고, 판단 근거 구절이 실제 문장에 있을 때만 남기며 'AI 추정'은 확정으로 세지 않음
  - 같은 주제의 결정을 묶은 "결정 흐름": 최초 → 변경 → 최신, 확정 값 변화(예: 11월 20일 → 11월 25일 → 12월 3일), 변경 횟수·사유, 충돌(값이 다른데 변경 표현 없음), 현재 유효 결정, 확인 필요 사항. 제안만 있었던 내용은 최종 결정으로 보지 않음
  - 사용자가 문장별 확정 여부를 직접 지정 가능(다시 만들어도 유지, 결정 기록 자체는 바꾸지 않음)
  - 화면: 결정사항 "결정 흐름" 탭, 목록에 확정 여부·흐름 상태 표시, 프로젝트 결정 탭에서 바로 이동. pytest 381개
- **Project Intelligence PI-4 업무 추적 확장**:
  - 규칙 점검이 찾은 담당자 변경·기한 날짜 변경을 "프로젝트 메모리 반영" 패널의 승인 제안(규칙 제안)으로 표시, 승인해야만 이전 회의 업무의 담당자·마감일에 반영(변경 이력에 근거 발언·회의·시각 기록, 수정 후 반영 가능)
  - 반려·승인 결과는 다시 점검해도 유지, 사용자가 이미 같은 값으로 바꾼 업무·끝난 업무는 제안하지 않음
  - 업무 화면: "N회 회의에서 미완료" 표시, 상세의 "회의별 흐름"(같은 업무의 회의별 담당·기한, 회의 언급 이력). API `GET /api/tasks/{id}/timeline`. pytest 352개
- **Project Intelligence PI-3 연속성 분석 확장**:
  - 회의 분석 뒤 규칙 점검 단계 추가(기존 회의록 생성·PHASE 8 분석은 그대로): 담당자 변경, 업무 기한 날짜 변경(상대 표현은 날짜로 바꾸지 않고 '확인 필요'), 같은 미완료 업무 3회 이상 언급, 같은 이슈 반복, 결정 값 변경(변경 표현 있음) / 충돌(변경 표현 없음·같은 회의 안 불일치)
  - 같은 프로젝트의 이전 날짜 회의와만 비교, 결과는 정보로만 저장(업무·결정·이슈는 바꾸지 않음), 회의가 다시 분석되면 그 회의와 이후 회의를 다시 점검
  - 화면: 프로젝트 "연속성 분석" 탭(유형별 개수·항목·검색, 규칙 점검 다시 실행), 회의 상세 프로젝트 탭의 "이전 회의와 비교" 카드. pytest 344개
- **Project Intelligence PI-2 회의 사전 브리핑**:
  - 프로젝트·회의 예정일·안건·참석자·문서를 받아, 예정일 이전의 그 프로젝트 기록만으로 최근 회의·지난 결정·미완료/지연 업무·미해결 이슈·일정 변경·관련 문서·확인 사항을 기록 그대로 표시(모든 항목에 근거 번호)
  - 확인 질문·추천 안건은 작업자에서 로컬 AI가 작성, 근거 번호가 실제 기록을 가리키고 기록에 없는 날짜가 없는 항목만 남김. 기록이 없으면 AI를 부르지 않음. AI 실패 시에도 기록 항목은 유지
  - 같은 조건·같은 기록이면 기존 브리핑 재사용, 기록이 바뀌면 "기록 변경됨" 표시 후 새로 만들기(이전 브리핑 보관)
  - 화면: `/briefings/[id]`, 프로젝트 "회의 브리핑" 탭, 새 회의 등록·회의 상세(프로젝트 탭)의 브리핑 버튼. pytest 335개
- **Project Intelligence PI-1 데이터 구조**: 연속성 결과 7개 유형 표(`continuity_findings`), 업무 언급 이력, 결정 묶음·브리핑·위험 신호·분석 캐시 표, 데이터 지문 기반 프로젝트 스냅샷(`app/intelligence/`), 기존 결과 이전(마이그레이션 0003). 계획: `docs/PI-analysis.md`. pytest 326개
- **PHASE K 대시보드·화면 통합**:
  - 대시보드 확장(기존 항목 유지 + 프로젝트·지연·결정·이슈·보고서·이번 주 요약·프로젝트별 진행 막대·승인 대기)
  - 메뉴를 지시서 순서로 묶어 정리, 업무·보고서 화면이 주소의 필터를 읽도록 함
  - 전체 17개 화면 데스크톱·모바일 회귀 점검, pytest 315개
- **PHASE J 워크플로**:
  - 워크플로 2종(회의 → 보고서 → 메일, 주간 보고 → 메일), 승인·반려·건너뛰기, 실패 단계 재시도, 중복 실행 방지, 단계별 이력
  - 승인 대기 목록, 회의 화면에서 바로 시작, 작업자의 대기 단계 자동 확인
  - pytest 308개
- **PHASE I 메일**:
  - 보고서·프로젝트 진행 현황 메일(미리보기 → 확인 후 발송), 첨부파일 선택(보고서 PDF·DOCX, 업무 문서), 선택적 AI 요약
  - 연락처 관리(회의록 메일에서도 선택), 회의록·보고서·현황 메일을 합친 발송 이력
  - pytest 296개 (로컬 SMTP 서버로 실제 발송·첨부 확인)
- **PHASE H 보고서**:
  - 보고서 7종 초안(근거·검증), DB에서 만든 표, 버전 이력·복원·확정, DOCX·PDF 내보내기
  - 새 라이브러리: reportlab(BSD), 글꼴: 나눔고딕(OFL) — wheelhouse·저장소에 포함
  - 실제 로컬 LLM 평가 7/7(연속 4회), pytest 285개
- **PHASE G AI 어시스턴트**:
  - 대화 화면(`/assistant`), 프로젝트 고정 대화, 근거 번호와 원본 바로가기, 일반 지식 분리 표시
  - 질문 종류·기간·프로젝트 규칙 해석, 기록 검색(업무·결정·이슈·변경 이력·문서·회의), 답변 근거 검증
  - 실제 로컬 LLM 평가 12/12 × 3회 연속, pytest 274개
- **PHASE F 업무 문서 검색**:
  - 업무 문서 등록·목록·상세(추출 텍스트 확인)·이름 변경·프로젝트 이동·다시 색인·내려받기·삭제
  - 형식별 텍스트 추출(위치 정보 포함), 업로드 검증, 깨진 PDF 탐지
  - 프로젝트 범위 문서·회의 통합 검색(`POST /api/search`), 근거 위치 표시
  - 새 라이브러리: pypdf(BSD-3), openpyxl(MIT), python-pptx(MIT) — wheelhouse에 추가
  - pytest 237개
- **PHASE E 업무·결정·이슈 통합**:
  - 업무 화면: 프로젝트·상태·담당자·마감일·지연·검색 필터, 상태·우선순위·마감일·담당자 수정, 변경 이력, 중복 후보 표시
  - 결정사항·이슈 화면: 확정 기록과 회의록 기록 구분, 변경 전후 표시
  - 업무 상태는 저장 값을 그대로 두고 대기·진행 중·보류·완료·취소로 표시. 지연은 마감일 기준으로 계산
  - 상태 변경 이력은 모든 경로에서 기록: 업무 화면, 회의 화면, 회의록 편집, 연속성 승인
  - 업무 화면에서 수정하면 해당 회의록을 '수정됨'으로 표시(다시 분석할 때 덮어쓰기 확인 필요)
  - pytest 215개
- **PHASE D 프로젝트 보완**: 프로젝트 목표·메모(사용자 메모는 AI 결과와 구분 표시), 프로젝트 상세 탭 8개(문서: 회의록 DOCX 모음 · 보고서: 준비 중), AI 프로젝트 메모리를 종류별로 묶고 출처 회의 표시, 설정 화면의 비밀번호 변경, pytest 206개
- **PHASE C 공통 기반**:
  - 버전 기반 마이그레이션(적용 전 자동 백업, 추가만 허용, 실패 시 롤백), FTS5 색인 테이블
  - 로그인·세션·CSRF·계정별 잠금, 일회용 설정 코드
  - 감사 로그, 범용 승인 요청(대상 변경 시 거부)
  - AI 모델 Adapter(교체 가능한 구조), 범용 백그라운드 작업 대기열(중복 방지, 실패한 단계만 재시도), 회의 작업 단계 이력
  - pytest 203개
- **PHASE 8 프로젝트 메모리**:
  - 8-1~8-3: 프로젝트 관리(DB·API·화면), 회의-프로젝트 연결(범위 보호)
  - 8-4: 과거 회의 검색(한국어 어휘 검색, 평가셋)
  - 8-5: 과거 회의 참조 분석(데이터 블록, 지시 주입 방지), 승인 기반 프로젝트 메모리
  - 8-6: 연속성 분석(근거 문장 기준 검증, 규칙 기반 보완, 변경 제안·승인)
  - 8-7: 결과 화면(연속성 카드, 출처 링크, 승인 상태)
  - 8-8: 통합·폐쇄망 테스트(33/33 × 3)
  - 통합 테스트에서 발견해 고친 문제: 다건 승인 오류, '결정 보류'가 결정사항으로 기록되던 문제, LLM 오분류(문장 단위 판정)
  - pytest 174개
- **PHASE 6-1 폐쇄망 검증**:
  - 외부 연결 점검과 차단: MLX Whisper의 버전 조회, pyannote 사용 통계, Ollama 클라우드 모델
  - 모델 로딩 경로 통합(`models/`, `model_store`), `.env.offline` 운영 프로필
  - Ollama `OLLAMA_NO_CLOUD` 적용(`ollama-offline.sh`), 실행 중인 프로세스의 환경변수 점검
  - 단계별 시간·메모리 기록(`jobs.metrics`), 작업 전후 LLM 해제
  - 샌드박스 폐쇄망 통합 테스트: 14/14, 외부 연결 0건
  - wheelhouse 오프라인 설치 검증, Ollama 모델 백업·복원 스크립트(sha256 검사)
  - 수정: 측정 실패로 작업이 멈추던 문제, 테스트 후 정상 서비스가 테스트 DB를 바라보던 문제
  - pytest 114개
- **화자 분리** — pyannote.audio 4.1.1(community-1, MPS) 화자 분리, 화자 이름 지정 API·화면(회의록 표기 자동 갱신, 조사 보정), 발언자 정보를 AI 분석·근거 검증에 반영(시스템 프롬프트 v4), 처리 실패 시 계속 진행, 모델 라이브러리 오프라인 강제(pyannote 텔레메트리·Hugging Face 버전 조회 차단, 실측 외부 연결 0건), health에 화자 분리 상태, pytest 110개.
- **PHASE 6** — 재실행 가능한 통합 테스트 하네스(TTS 합성·자동 채점·자원 측정·보고서), short/long/recovery/persistence 시나리오, 발견 문제 수정(자모 기반 이름 보정, 여러 명 담당자 검증, 미결/다음 회의 정리·중복 제거, 의견의 결정 등록 방지, 업무 배정 판정 회귀 수정, 녹음에 없는 '다음 회의' 표시, 문장 잘림), 프롬프트 system v3·chunk/single/merge v2, 프로젝트 용어집(STT·LLM 참고)과 "음성 인식부터 다시" 옵션, pytest 102개.
- **PHASE 5** — DOCX 생성(8개 섹션, 고정 표 레이아웃, 미확인 강조)·다운로드(한글 파일명)·삭제, 이메일 초안·서버 미리보기·해시 기반 승인 발송·발송 이력, SMTP STARTTLS/SSL·키체인 비밀번호·연결 테스트, 화면의 문서·이메일 패널과 발송 확인 창, 설정 화면 SMTP 연결 테스트, 메일 초안 생성을 Backend로 이전, aiosmtpd 개발 의존성(requirements-dev.txt), pytest 89개.
- **PHASE 4** — MLX Whisper 음성 인식(구간 분할·오버랩·환각 필터·초기 프롬프트), Ollama 구조화 출력 클라이언트(호출 로그·재시도·오류 메시지), Meeting Agent(구간 분석→통합), 근거 검증(타임스탬프 교정·담당자/기한/숫자 확인·업무 배정 분리·이름 보정), 검토 항목 화면 표시, 기본 모델 설정 API·화면, 다른 모델로 다시 분석(전사문 재사용·수정본 보호), DB 컬럼 자동 추가, 프롬프트 버전 관리, pytest 73개, 실제 한국어 회의 음성으로 3개 모델 비교.
- **PHASE 3** — SQLAlchemy 모델 8개 테이블, 회의·업로드·분석·작업·전사문·회의록·후속 업무·대시보드 API, 다단계 업로드 검증, SQLite 작업 대기열과 Worker(ffmpeg 전처리), 회의 삭제 시 파일 삭제, Frontend Mock 제거 및 실제 API 연결(업로드 진행률 표시), 대용량 업로드용 스트리밍 Route Handler, rewrite를 `fallback`으로 변경, 스크립트에 Worker 추가, pytest 40개.
- **PHASE 2** — 대시보드·회의 목록·생성·상세(회의록 보기/편집, 전사문, 이메일 미리보기)·이력·설정 화면, 반응형 레이아웃과 다크/라이트 모드, Backend API와 같은 형태의 Mock 데이터 계층(localStorage), 업로드 사전 검증, vitest 단위 테스트 26개. `@types/node`를 실행 환경(Node 22)에 맞춰 v22로 변경.
- **PHASE 1** — 디렉터리 구조, FastAPI 기본 앱(`/api/health`: DB·Ollama·STT 점검), SQLite 엔진(WAL), 설정/로그, Next.js 초기화와 상태 점검 화면, 실행 스크립트, 단위 테스트 3개.
