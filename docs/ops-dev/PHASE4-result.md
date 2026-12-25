# PHASE 4 — 운영 반영 결과 (2026-12-13)

대상: `~/Desktop/local-ai-work-assistant` · v1.0.0 (`011ce7a`, git 체크아웃) → **v1.1.0** (`d0621e8`, 패키지 `lawa-v1.1.0-rc.2`)
실행 방식: `start.sh prod` (D3 확정) · 기록 원본: `/Users/mook/Desktop/lawa-releases/phase4-20261213-214939` (700)

## 시간
| 시각 | 내용 |
|---|---|
| 21:50:26 | 사전 확인: 패키지 검증 정상 · 진행 중 작업 0건 · 전체 테이블 건수·storage 기록 · health ok |
| 21:50:35 | 운영 중지 (`stop.sh`, 남은 프로세스 0) |
| 21:50:40–21:51:14 | 업그레이드: DB 백업 `lawa-upgrade-20261213-215106.dump` + storage 사본 `storage-upgrade-20261213-215040`(13개) → 코드 교체 → 마이그레이션(새 것 없음) |
| 21:51:19 | `start.sh prod` 시작 |
| 21:51:40 | 정상 응답 — **서비스 중단 약 65초** |

## 자동 점검 (읽기 전용)
- **health:** ok, version 1.1.0, commit d0621e8. database·ollama·stt·diarization 모두 정상.
- **전체 65개 테이블:** 줄어든 테이블 없음. 바뀐 것은 `audit_logs` 36→37(업그레이드 기록 1건)뿐.
- **storage:** 파일 13개 → 13개.
- **실행 방식:**
  - backend는 `--reload` 없이 실행.
  - frontend는 `next start`(운영 빌드).
  - worker는 새 코드로 다시 시작(pid 2517).
  - 운영 폴더에서 도는 개발 모드 프로세스 0개.
- **포트:** backend는 127.0.0.1:8000만, frontend는 :3000(사내망). 이전과 같음.
- **화면:** `/login` 200. 로그인이 필요한 화면은 로그인 화면으로 넘어감(307, 정상).
- **로그:** 재시작 뒤 오류 없음. 남아 있던 `ImportError ... chat events`는 12-01 개발 모드 자동 재로드 때 생긴 이전 기록.

## 책임자 확인 (로그인 필요 — 절차서 3장)
- [ ] 1 홈 · 2 프로젝트 · 3 회의 2건(전사·회의록·할 일) · 4 할 일 18건 · 5 AI 어시스턴트(기존 채팅 + 질문 1개) · 6 관리 → 백업에 `lawa-upgrade-20261213-215106` · 7 버전 1.1.0
- 판정: 유지 / 되돌리기 (기준 R1–R5, 21:51 기준 20분)

## 되돌리기 (필요할 때만)
```
cd ~/Desktop/local-ai-work-assistant && scripts/stop.sh
~/Desktop/lawa-releases/lawa-v1.1.0-rc.2/rollback.sh --target ~/Desktop/local-ai-work-assistant
cd ~/Desktop/local-ai-work-assistant && scripts/start.sh dev
```
이전 코드는 `.previous/unknown-20261213-215040/code`에 있습니다. v1.0.0이 git 체크아웃이라 이전 버전 표시가 `unknown`으로 나옵니다.

## 참고
- 운영 `.env`의 `APP_ENV=development` 설정은 바꾸지 않았습니다. health의 env 값도 그대로 development로 나옵니다. 실행 방식(운영 모드)과는 별개입니다.
- 운영 폴더 `git status`에는 변경이 많이 보입니다(D8). 버전은 `RELEASE_COMMIT` 기준으로 표시됩니다.
- 자동 재시작과 정기 백업은 아직 없습니다. 폴더 이전 후 launchd로 바꾸는 후속 작업에서 다룹니다(절차서 8장).
