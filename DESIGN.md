# DESIGN.md — AI SI Project Intelligence Platform 디자인 시스템

> 상태: PHASE 8 반영 (2026-12-01) — 리뉴얼 완료. 이 문서가 화면 코드의 기준입니다. 바꿀 때는 이 문서를 먼저 고칩니다.
> 구현: 토큰 `frontend/src/app/globals.css`, 컴포넌트 `frontend/src/components/ui/*`, 미리보기 `/design-system`(메뉴에 없음), 검사 `npm run check:tokens`.
> 근거 분석: [docs/ui-renewal/PHASE0-analysis.md](docs/ui-renewal/PHASE0-analysis.md) · 시안: [docs/ui-renewal/mockup-shell-dashboard.html](docs/ui-renewal/mockup-shell-dashboard.html)

## 1. Design Philosophy — “Calm Density”

PM·PL이 하루 종일 켜 두고 프로젝트 상태를 판단하는 도구입니다. 화면은 눈에 띄는 것보다 **빨리 읽히고 오래 봐도 피곤하지 않은 것**을 우선합니다.

| 원칙 | 의미 | 하지 않는 것 |
|---|---|---|
| **차분한 표면** | 회색 배경 + 흰 표면 + 얇은 구획선. 강조색은 Primary 하나 | 그라데이션, 장식 그림자, 색 배경 아이콘 타일, 무지개 KPI |
| **높은 정보 밀도** | 본문 14px, 표 13px, 컨트롤 32px. 표·목록·구획선으로 정보를 묶음 | 모든 것을 카드로 감싸기, 카드 안의 카드, 큰 제목, 넓은 빈 카드 |
| **맥락 고정** | 프로젝트 선택기가 범위를 정하고, 브레드크럼이 위치를 알림 | 페이지마다 프로젝트를 다시 고르게 하기 |
| **출처가 보이는 AI** | 모든 값에 출처(Provenance) 표시. AI 결과는 모양으로도 구분 | AI 추정을 확정된 사실처럼 같은 모양으로 표시하기 |
| **사람이 확정** | 승인·확정·발송·삭제는 항상 사람이 누르는 명시적 동작 + 확인 | AI가 자동 확정한 것처럼 보이는 문구·자동 진행 |
| **키보드 우선** | ⌘K, `/`, `Esc`, 방향키 | 마우스로만 닿는 기능 |
| **폐쇄망 완결** | 폰트·아이콘·라이브러리 모두 로컬 번들 | CDN 폰트, 외부 이미지, 원격 아이콘 |

레퍼런스는 Linear(사이드바·밀도·키보드), Vercel(타이포·설정 화면·절제된 색), Attio(표 + 측면 패널 + 필터 칩), shadcn/ui(접근 가능한 컴포넌트 구조)입니다. 어느 제품의 화면도 그대로 옮기지 않습니다.

## 2. Color Tokens

모든 색은 `app/globals.css`의 CSS 변수(의미 기반 토큰)로만 씁니다. 화면 코드에서 `slate-500`, `#3349A7`, `indigo-600` 같은 원색 값을 직접 쓰지 않습니다. Tailwind 클래스는 토큰 이름으로 씁니다(`bg-surface`, `text-muted-foreground`, `border-border`, `bg-primary`).

### 2.1 기본 토큰

| 토큰 | 라이트 | 다크 | 용도 |
|---|---|---|---|
| `--background` | `#F8F9FB` | `#0B0F17` | 앱 배경 |
| `--surface` | `#FFFFFF` | `#111723` | 패널, 표, 사이드바, 대화상자 |
| `--surface-muted` | `#F1F4F8` | `#182032` | 표 헤더, 선택·호버 행, 보조 영역 |
| `--surface-raised` | `#FFFFFF` | `#161E2E` | 팝오버, 드롭다운, 대화상자 (다크에서 한 단계 밝게) |
| `--foreground` | `#182337` | `#E6EAF2` | 본문, 제목 |
| `--foreground-secondary` | `#475569` | `#B6C1D2` | `surface-muted` 위 보조 텍스트, 표 헤더 |
| `--muted-foreground` | `#5E6C82` | `#94A3B8` | 설명·메타 텍스트 (모든 표면 위 AA). 명세의 Muted `#64748B`는 `neutral` 상태색으로 남김 |
| `--border` | `#E2E8F0` | `#263248` | 구획선, 표 행, 패널 테두리 |
| `--border-strong` | `#CBD5E1` | `#344158` | 입력 상자 테두리, 분할 핸들 |
| `--primary` | `#3349A7` | `#7B8FEA` | 주 동작, 선택된 항목, 링크 |
| `--primary-foreground` | `#FFFFFF` | `#0B0F17` | Primary 위 텍스트 |
| `--primary-hover` | `#2A3D8F` | `#93A4F0` | 주 버튼 hover |
| `--primary-subtle` | `#EBEEF9` | `#172042` | 선택된 메뉴·행 배경 |
| `--focus-ring` | `rgb(51 73 167 / 0.45)` | `rgb(123 143 234 / 0.55)` | 포커스 링 (2px + offset 2px) |

### 2.2 상태 토큰

상태색은 **의미가 있을 때만** 씁니다(장식 금지). 각 상태에는 세 변수가 있습니다: 기본(아이콘·점·막대), `-text`(텍스트), `-subtle`(배지·배너 배경).

| 상태 | 의미 | 라이트 기본 / -text / -subtle | 다크 기본·-text / -subtle |
|---|---|---|---|
| `success` | 완료, 승인됨, 정상 | `#16845D` / `#12714F` / `#E8F5EF` | `#43C08F` / `#10291F` |
| `warning` | 지연 임박, 미확인, 검토 필요 | `#B7791F` / `#8A5A0F` / `#FDF3E1` | `#E3AA4F` / `#2C2110` |
| `danger` | 오류, 지연, 위험, 삭제 | `#C34C4C` / `#A93F3F` / `#FBECEC` (+ `-foreground` #FFFFFF, 4.7:1) | `#EC7A7A` / `#2E1517` (+ `-foreground` #0B0F17, 7.0:1) |
| `info` | 진행 중, 처리 중, 안내 | `#2F6FB5` / `#285F9C` / `#EAF2FB` | `#6FA8EA` / `#122236` |
| `ai` | AI 생성·추정 (출처 표시 전용) | `#6A4FB3` / `#5B43A0` / `#F1EDFA` | `#A994F2` / `#1E1832` |
| `neutral` | 대기, 초안, 보관 | `#64748B` / `#475569` / `#F1F4F8` | `#94A3B8` / `#182032` |

- Primary·Foreground·Background·Surface·Border·Muted·Success·Danger 값은 요청하신 기본 테마를 그대로 썼습니다. Warning·Info·AI·다크 값은 이 문서에서 새로 정한 것입니다.
- **대비 검증 (WCAG 2.2 AA, 일반 텍스트 4.5:1)**:
  - 라이트 foreground 15.7:1, primary 7.9:1, muted 5.33:1(surface 위)·5.06:1(background 위)·4.83:1(surface-muted 위)·4.6:1(primary-subtle 위)
  - 상태 `-text` on `-subtle` 5.3–6.8:1, 흰 글자 on primary 7.9:1
  - 다크 foreground 14.9:1, primary 5.9:1, 상태색 6.2–8.7:1
  - 명세의 Muted `#64748B`는 `surface-muted`(표 머리, 선택 행) 위에서 4.31:1이라 AA에 못 미쳐, PHASE 8에서 텍스트 토큰을 `#5E6C82`로 조정했습니다. `src/app/tokens-contrast.test.ts`가 모든 텍스트 토큰 쌍(라이트·다크)을 4.5:1 이상으로 검사합니다.
  - 기본 상태색(`#16845D`·`#C34C4C`)은 background 위 작은 글자에서 4.4:1이라, 텍스트에는 항상 `-text` 변수를 씁니다.
- **차트·진행 막대** 계열 색은 `primary`, `info`, `success`, `warning`, `danger`, `neutral` 순서로만 씁니다. 범례는 색 점 + 텍스트를 함께 씁니다.

### 2.3 Provenance (출처 표시) — AI와 확정 데이터 구분

| 종류 | 표시 | 모양 |
|---|---|---|
| **확정** (사람이 승인·확정·입력) | 일반 텍스트, 필요하면 `승인됨`·`확정` 배지(success, 실선) | 실선 테두리, 채운 배경 |
| **기록 기준** (DB 기록으로 계산한 값) | `기록 기준` 태그(neutral) | 실선 테두리 |
| **회의록 기준** (회의록에서 나온 사실) | 회의 링크 `11.25 회의 ↗` + 근거 발언 타임스탬프 | 링크 텍스트 |
| **AI 추정·제안** (LLM이 만든 판단, 아직 승인 전) | `AI` 표식(✦ 아이콘 + `ai-text`) + `AI 추정`/`AI 제안` 라벨 | **점선 테두리** + `ai-subtle` 배경. 확정 버튼과 나란히 |
| **미확인** (값이 없거나 회의에서 정하지 않음) | `미확인` (warning-text, 배경 없음) | 텍스트만, ⚠ 아이콘 |

규칙:
- AI 결과는 색만이 아니라 **모양(점선)과 라벨**로도 구분합니다(색각 이상 대응).
- AI 결과를 승인하면 점선이 실선으로 바뀌고, `승인됨 · 이름 · 시각`이 남습니다.
- AI가 만든 문장에 근거 번호(`[S1]`)가 있으면 근거 패널과 연결합니다.

## 3. Typography

| 항목 | 값 |
|---|---|
| 서체 | **Pretendard Variable** 한 가지를 로컬(woff2, `next/font/local`)로 제공. 라틴 글자가 Inter 기반이라 한·영 혼용 시 굵기·높이가 맞습니다. Inter를 따로 넣지 않아 용량을 줄입니다(Inter는 Pretendard에 없는 기호가 필요할 때만 추가 검토). |
| 고정폭 | `ui-monospace, "SF Mono", Menlo, Consolas, monospace` (코드·ID·타임스탬프) |
| 숫자 | 표·지표·날짜는 `font-variant-numeric: tabular-nums` (`.tabular` 유틸리티) |
| 기본 크기 | 14px (`text-sm`), 표·보조 13px |
| 렌더링 | `-webkit-font-smoothing: antialiased`, `text-rendering: optimizeLegibility`, 한국어 `word-break: keep-all` (긴 영문·URL은 `overflow-wrap: anywhere`) |

| 토큰 | 크기 / 줄 간격 / 굵기 | 용도 |
|---|---|---|
| `text-display` | 24 / 32 / 600 | 대시보드 지표 숫자 (한 화면 1–2곳) |
| `text-title` | 20 / 28 / 600 | 페이지 제목 |
| `text-heading` | 16 / 24 / 600 | 섹션 제목, 대화상자 제목 |
| `text-body` | 14 / 21 / 400 | 본문, 폼 |
| `text-body-strong` | 14 / 21 / 500 | 강조 본문, 메뉴, 버튼 |
| `text-small` | 13 / 19 / 400 | 표 셀, 목록 메타 |
| `text-caption` | 12 / 16 / 500 | 라벨, 배지, 표 헤더, 그룹 제목 |

- 쓰는 크기는 위 7개뿐입니다. `text-[9px]`·`text-[11px]` 같은 임의 크기는 쓰지 않습니다(PHASE 0 기준 35곳 정리 대상).
- 굵기는 400·500·600 세 가지만 씁니다. 700 이상은 쓰지 않습니다.
- 제목에 색을 넣지 않습니다(항상 foreground).

## 4. Spacing System

4px 단위만 씁니다: `1`=4 · `2`=8 · `3`=12 · `4`=16 · `5`=20 · `6`=24 · `8`=32 · `12`=48.

| 자리 | 값 |
|---|---|
| 페이지 좌우 여백 | 24px (태블릿 16, 모바일 16) |
| 페이지 제목 ↔ 본문 | 24px |
| 섹션 사이 | 24px (구획선이 있으면 구획선 위아래 16) |
| 패널 안쪽 | 16px (조밀한 표 패널은 0 + 표 셀 패딩) |
| 표 셀 | 가로 12px, 행 높이 36px(조밀 기본) / 44px(편안) |
| 폼 라벨 ↔ 입력 | 6px, 필드 사이 16px |
| 아이콘 ↔ 텍스트 | 8px (작은 배지 4px) |
| 버튼 그룹 사이 | 8px |

## 5. Border Radius

| 토큰 | 값 | 대상 |
|---|---|---|
| `rounded-xs` | 4px | 배지, 태그, 체크박스, 키보드 표시(kbd) |
| `rounded-sm` | 6px | 버튼, 입력, 선택 상자, 메뉴 항목 |
| `rounded-md` | 8px | 패널, 카드, 팝오버, 대화상자, 시트 |
| `rounded-full` | 9999px | 상태 점, 아바타, 진행 막대 |

12px 이상의 둥근 모서리는 쓰지 않습니다.

## 6. Elevation

| 단계 | 그림자 | 대상 |
|---|---|---|
| 0 | 없음 (테두리 1px `--border`) | 페이지 안의 모든 패널·표·카드 |
| 1 | `0 1px 2px rgb(16 24 40 / .06), 0 4px 12px rgb(16 24 40 / .08)` | 드롭다운, 팝오버, 툴팁, 명령 팔레트 |
| 2 | `0 8px 24px rgb(16 24 40 / .14), 0 2px 6px rgb(16 24 40 / .08)` | 대화상자, 시트 |

- 다크 모드에서는 그림자 대신 `--surface-raised` 배경과 테두리로 높이를 표현합니다.
- 오버레이 배경은 `rgb(11 15 23 / .45)`, 블러는 쓰지 않습니다. 상단 헤더도 반투명·블러 대신 불투명 surface입니다.

## 7. Icon System

- **lucide-react**를 씁니다(PHASE 2 설치, 사용자 승인 후). 선 굵기 1.75, 크기 16px(본문·표·버튼), 18px(사이드바), 20px(빈 상태·헤더 동작). 색은 `currentColor`입니다.
- 기존 `components/common/Icon.tsx`는 같은 `name`을 받는 어댑터로 바꿉니다. 그러면 사용처를 고치지 않고 아이콘만 교체됩니다.
- **메뉴마다 고유 아이콘**을 씁니다(PHASE 0에서 check·refresh·file·report 아이콘이 여러 메뉴에 중복). 배정안:

| 메뉴 | 아이콘 | 메뉴 | 아이콘 |
|---|---|---|---|
| 대시보드 | `LayoutDashboard` | 회의록 | `CalendarClock` |
| 포트폴리오 | `ChartNoAxesColumn` | 결정사항 | `Gavel` |
| AI 어시스턴트 | `Sparkles` | 이슈 | `CircleAlert` |
| 프로젝트 | `FolderKanban` | 문서 | `FileText` |
| 업무 | `ListChecks` | 보고서 | `FileChartColumn` |
| 요구사항 | `ClipboardList` | 워크플로 | `Workflow` |
| 변경 요청 | `GitPullRequestArrow` | 메일 | `Mail` |
| 산출물 | `Package` | 이력 | `History` |
| 테스트·품질 | `FlaskConical` | 설정 / 관리 | `Settings` / `ShieldCheck` |

- 아이콘만 있는 버튼에는 `aria-label`과 툴팁을 붙입니다. 닫기는 ‘✕’ 글자가 아니라 `X` 아이콘을 씁니다.
- 이모지와 장식용 일러스트는 쓰지 않습니다. 빈 상태에는 20px 아이콘 + 한 줄 설명 + 동작 버튼만 둡니다.

## 8. Component Variants

공통 컴포넌트는 `components/ui/*`(새 컴포넌트)에 둡니다. 기존 `components/common/ui.tsx`의 사용 방식(props)은 유지하고 내부만 새 컴포넌트로 바꿉니다.

| 컴포넌트 | 변형 | 크기 | 규칙 |
|---|---|---|---|
| **Button** | `primary` · `secondary`(테두리) · `ghost` · `danger` · `link` | `sm` 28 · `md` 32(기본) · `lg` 40 | 한 영역에 primary는 1개. 아이콘+텍스트 간격 8. 로딩 중에는 폭 유지 + 스피너 |
| **IconButton** | `ghost` · `secondary` | 28 · 32 | `aria-label` 필수, 툴팁 |
| **Input / Textarea** | 기본 · 오류 | 32 | 테두리 `border-strong`, 포커스 링. 오류는 `danger` 테두리 + 아래 메시지 |
| **Select** | 네이티브(폼) · Radix(필터·메뉴) | 32 | 폼 안의 단순 선택은 네이티브를 유지할 수 있습니다(모바일 친화). 필터·검색 선택은 Radix |
| **Checkbox / Switch** | — | 16 / 20 | 라벨 클릭 가능 |
| **Badge** | `neutral` · `success` · `warning` · `danger` · `info` · `ai` · `outline` | 20 높이, `text-caption` | 상태 배지는 점 + 텍스트. 배경은 `-subtle`, 글자는 `-text` |
| **StatusIndicator** | 상태 키 → (색, 라벨, 아이콘) 매핑 한 곳 | — | 업무·요구사항·결함·산출물·작업 상태가 모두 이 매핑을 씁니다 |
| **Provenance** | `confirmed` · `record` · `minutes` · `ai` · `unknown` | — | §2.3 |
| **DataTable** | 조밀 36 · 편안 44 | — | TanStack Table. 정렬, 페이지(25/50/100), 컬럼 표시 설정, 행 선택, 고정 헤더, 빈·로딩·오류 상태 내장. 숫자 열은 오른쪽 정렬 + tabular |
| **SearchBar** | — | 32 | 돋보기 아이콘, `/` 단축키 힌트, 지우기 버튼 |
| **FilterBar** | 필터 칩 | 28 | `[필드: 값 ✕]` 칩 + `+ 필터`. 활성 필터 수 표시, ‘초기화’ |
| **PageHeader** | 기본 · 상세(뒤로·메타·탭) | — | 제목 20/600, 설명 1줄(muted), 오른쪽 동작 최대 3개(나머지는 ⋯ 메뉴) |
| **SectionHeader** | — | — | 16/600 + 오른쪽 링크·동작, 아래 구획선 없이 12px |
| **MetricCard / MetricStrip** | 단독 · 띠 | — | 라벨(caption) + 숫자(display/title, tabular) + 보조 1줄. 색 아이콘 타일 없음. 숫자를 누르면 해당 목록으로 이동 |
| **EmptyState** | 기본 · 필터 결과 없음 · 권한 없음 | — | 아이콘 20 + 한 줄 + 동작 1개 |
| **LoadingSkeleton** | 표 행 · 목록 · 지표 | — | 실제 레이아웃과 같은 크기 (흔들림 방지) |
| **ErrorState** | 인라인 · 페이지 | — | 무엇이 실패했는지 + 다시 시도 + 상세(접힘) |
| **Dialog** | `sm` 400 · `md` 560 · `lg` 720 | — | Radix. 제목·설명·본문·하단 버튼(오른쪽: 취소, 주 동작). 포커스 가두기, `Esc`. 입력 중 바깥 클릭으로 닫히지 않음 |
| **Sheet** | 오른쪽 480 · 640 | — | 표 행 상세·편집. URL 쿼리(`?item=`)와 동기화해 새로고침·공유 가능 |
| **DropdownMenu / Tooltip / Popover** | — | — | Radix, elevation 1 |
| **Tabs** | 밑줄(페이지) · 세그먼트(보기 전환) | — | 밑줄 탭 최대 7개. 넘으면 그룹 탭 + 보조 탭(§9.4) |
| **Toast** | `success` · `error` · `info` | — | 오른쪽 아래, 4초(오류는 닫을 때까지). 저장·발송·삭제 결과 |
| **Timeline / ActivityFeed** | — | — | 시각(tabular) · 행위자 · 내용 · 출처 링크. 승인·상태 변경 이력에 사용 |
| **ProgressBar** | 기본 · 분할(상태별) | 4 / 6 높이 | 숫자 라벨 함께 표시. 장시간 AI 작업은 단계명 + 경과 시간 + 취소 |
| **Kbd** | — | — | 단축키 표시 |

## 9. Layout Rules

### 9.1 앱 셸

```
┌ Sidebar (240 / 접힘 56) ┬ Topbar 48: 브레드크럼 · ⌘K 검색 · 알림 · AI 엔진 · 테마 · 사용자 ┐
│ 제품 표식                │                                                              │
│ [프로젝트 선택 ▾]         │ Page: PageHeader → (FilterBar) → Content                      │
│ 메뉴 그룹                 │                                                              │
│ …                       │                                                              │
│ 설정 · 관리 · 접기         │                                                              │
└─────────────────────────┴──────────────────────────────────────────────────────────────┘
```

- **Topbar**: 높이 48, 불투명 surface, 아래 구획선.
  - 왼쪽: 브레드크럼(`프로젝트 / AI 공모전 테스트 / WBS`)
  - 가운데: 검색 버튼(누르면 명령 팔레트)
  - 오른쪽: 알림(승인 대기·지연 업무·실행 중 AI 작업 등 기존 데이터만), AI 엔진 상태 점(기존 `/api/health`), 테마, 사용자 메뉴(이름, 역할, 로그아웃)
- **Sidebar**:
  - 너비 240px, 접으면 56px(아이콘 + 툴팁). 접은 상태는 브라우저에 기억합니다.
  - 상단: 제품 표식과 **프로젝트 선택기**(‘전체 프로젝트’ 포함, 선택값은 기존 화면 필터의 기본값으로 연결)
  - 그룹 제목은 caption 크기의 muted 텍스트입니다.
- **명령 팔레트(⌘K / Ctrl+K)**: 화면 이동, 프로젝트 전환, ‘새 회의록’, 최근 회의(기존 회의 목록 API), 테마. 새 검색 API는 없습니다.
- **구현 (PHASE 3)**: `components/layout/` — `AppShell`(접기 상태 `lawa.sidebar`, ⌘\ 접기, 본문 건너뛰기 링크), `Sidebar`(프로젝트 선택기, 그룹 메뉴, 접힌 상태 툴팁), `Topbar`, `CommandPalette`(cmdk, 네이티브 `<dialog>`), `ProjectContext`(현재 프로젝트 `lawa.project`), `nav.ts`(메뉴·브레드크럼 정의), `notifications.ts`.
  - **프로젝트 선택기**: 고르면 그 프로젝트 화면으로 이동하고 브라우저에 기억합니다. 프로젝트 화면에 들어가면 자동으로 그 프로젝트가 선택됩니다. 이미 `?project=`를 받는 업무·문서 메뉴는 링크에 현재 프로젝트를 붙입니다. 다른 화면의 기본 필터 연결은 PHASE 4–7에서 화면을 옮길 때 합니다(`useCurrentProject()`).
  - **알림**: 승인 대기(`GET /api/approvals?status=PENDING`, 60초마다 개수), 열 때 워크플로 확인 대기·지연 업무 수·AI 처리 중 작업(기존 대시보드 API)을 불러옵니다. 각 항목은 이미 승인 버튼이 있는 화면으로 연결됩니다.
  - **로그인 화면**: 로그인 폼이 셸 위를 덮고, 셸은 그 화면에서 데이터를 불러오지 않습니다(로그인·로그아웃은 전체 페이지 이동).
- 기존 라우트는 모두 그대로입니다.

### 9.2 사이드바 정보 구조 (기존 라우트 유지)

| 그룹 | 항목 (경로) |
|---|---|
| (상단) | 대시보드 `/` · AI 어시스턴트 `/assistant` · 포트폴리오 `/portfolio` |
| 프로젝트 실행 | 프로젝트 `/projects` · 업무 `/tasks` · 요구사항 `/requirements` · 변경 요청 `/change-requests` · 산출물 `/deliverables` · 테스트·품질 `/quality` |
| 회의·지식 | 회의록 `/meetings` · 결정사항 `/decisions` · 이슈 `/issues` · 문서 `/documents` |
| 보고·협업 | 보고서 `/reports` · 워크플로 `/workflow` · 메일 `/emails` |
| (하단 고정) | 이력 `/history` · 설정 `/settings` · 관리 `/admin`(ADMIN만) · 접기 |

- ‘새 회의록 생성’(`/meetings/new`)은 메뉴 항목에서 빼고 회의록 화면의 주 버튼, 대시보드 주 버튼, 명령 팔레트로 옮깁니다. 라우트는 그대로입니다.
- 들여쓴 하위 메뉴는 쓰지 않습니다(그룹 안에서 모두 같은 단계).

### 9.3 페이지 유형

| 유형 | 구성 | 최대 폭 |
|---|---|---|
| **목록** (프로젝트·업무·요구사항 등) | PageHeader → FilterBar → DataTable → 행 클릭 Sheet | 제한 없음 (전체 폭) |
| **상세** (프로젝트·회의·보고서) | PageHeader(상세) → 탭 → 본문. 회의·보고서는 본문 + 오른쪽 고정 패널(320) | 제한 없음 |
| **문서형** (회의록 본문·보고서 편집) | 본문 열 최대 760 + 오른쪽 패널 | 1200 |
| **설정형** (설정·관리) | 왼쪽 섹션 목록(200) + 오른쪽 폼(최대 720) | 1080 |
| **대시보드** | 지표 띠 → 2열(8:4) 그리드 → 목록 섹션 | 제한 없음 |

- 그리드는 12열, 간격 24입니다. 카드는 독립된 묶음(대시보드 섹션, 설정 섹션)에만 쓰고, 표·목록을 다시 카드로 감싸지 않습니다.

### 9.3.1 대시보드 (PHASE 4, `app/page.tsx`, 계산 `lib/dashboardView.ts`)

| 영역 | 데이터 (기존 API만) |
|---|---|
| 지표 띠 6개 | 진행 중 프로젝트·미완료 업무·지연 업무·이번 주 회의·AI 처리 중(`/api/dashboard`), 승인 대기(`/api/approvals?status=PENDING`) |
| 필요한 조치 | 승인 대기 요청(각 요청이 결정되는 화면으로), 지연 업무, 담당자 미정 업무, 확인 대기·실패 워크플로, 보고서 초안, 기한 지난 산출물, 치명 결함 — 0이면 표시하지 않음 |
| 프로젝트 현황 | `/api/portfolio`: 상태, 진행(WBS가 있으면 WBS 진척률, 없으면 업무 완료율), 남은 기간, 미완료·지연, 위험, 다음 회의 |
| 위험 · 이슈 | 포트폴리오 위험 신호(기록 기준, 같은 문장은 ×N으로 묶음) + 대시보드 주요 이슈(확정 / 회의록 미결) |
| 현재 프로젝트 | 사이드바에서 고른 프로젝트의 포트폴리오 행 |
| 다가오는 일정 | 다음 회의, 프로젝트 종료일, 계획보다 늦은 WBS 예상 종료일 |
| 이번 주 · AI 처리 중 · 최근 회의 · 최근 결정사항 · 최근 보고서 · 최근 회의록 문서 | `/api/dashboard` |

- 포트폴리오의 `completion_rate`·`elapsed_rate`는 0–1 비율이고 WBS `progress`는 0–100입니다(`percent()`로 맞춤).
- 대시보드 API에는 프로젝트 필터가 없어 목록은 볼 수 있는 모든 프로젝트 기준입니다. 현재 프로젝트는 별도 패널로 보여 줍니다.

### 9.4 많은 탭 — 그룹 탭

밑줄 탭이 7개를 넘으면 그룹 탭 + 보조 탭으로 나눕니다. 프로젝트 상세(현재 19개):

| 그룹 | 보조 탭 (기존 `?tab=` 값) |
|---|---|
| 개요 | 개요(overview) |
| 계획 | 조직·단계, WBS·일정 |
| 범위 | 요구사항, 변경 요청, 추적성 |
| 품질·산출물 | 품질, 산출물 |
| 회의·기록 | 회의 이력, 주요 결정사항, 후속 업무, 주요 이슈, 문서, AI 프로젝트 메모리 |
| 분석 | 인텔리전스, 연속성 분석, 위험 분석, 보고서, 회의 브리핑 |

기존 `?tab=` 주소는 그대로 동작하고, 그룹은 이 값에서 계산합니다.

### 9.5 PHASE 5 적용 (프로젝트 · 업무)

- 프로젝트 상세: 그룹 탭(밑줄) + 보조 탭(세그먼트)으로 구현. 헤더는 뒤로 가기·코드·상태·고객사·기간.
- 프로젝트 목록·업무: `DataTable`(정렬·컬럼 설정·페이지). 행 동작(수정·보관)은 ⋯ 메뉴.
- 업무: 표는 읽기 전용, 행을 누르면 측면 `Sheet`에서 상태·우선순위·마감일·시작일·담당자·보류 사유를 편집합니다. 바꿀 때마다 기존과 같이 `PUT /api/tasks/{id}` 한 번이고, 결과는 Toast. 근거 발언·중복 후보·변경 이력·회의별 흐름도 시트에 있습니다.
- SI 화면(요구사항·변경·산출물·품질·WBS·추적성·조직)과 프로젝트 대화상자: 원색·`dark:` 클래스를 `frontend/scripts/tokens-codemod.py`로 토큰으로 바꿨습니다(구조·동작 변경 없음). 간트 차트와 추적성 그래프의 SVG 색은 손으로 토큰화했습니다(노드 종류: 요구사항 primary, WBS info, 업무 neutral, 회의·결정 warning, 이슈 danger, 산출물 success, 변경 ai).
- 코드모드는 SVG의 `dark:fill`/`dark:stroke`는 지우지 않습니다(그림의 다크 색이 사라지는 회귀를 막음).
- `DataTable`은 자체 Suspense 경계 안에서 렌더링합니다(TanStack Table이 `Date.now()`를 읽어 cacheComponents 미리 렌더링 경고가 나던 문제).

### 9.6 PHASE 6 적용 (회의 · AI 분석)

- 회의 목록: `DataTable`(날짜·회의·프로젝트·길이·상태), 기존 필터 유지, `?project=`로 사이드바 프로젝트가 기본 필터가 됩니다(회의록 메뉴 링크에 붙음). 처리 중인 회의가 있으면 3초마다 갱신(기존과 동일).
- 회의 상세: 새 헤더(뒤로 가기·상태·프로젝트 칩·날짜·길이·참석자), ‘다시 분석’ 외 동작(워크플로·프로젝트 연결·삭제)은 ⋯ 메뉴, 저장·연결 결과는 Toast. 회의록 카드에 출처 표시: 편집 전 `AI 생성 · 모델`(점선 AI 태그), 편집 후 `사람이 편집함`.
- AI 어시스턴트: 새 대화의 범위 기본값 = 사이드바의 현재 프로젝트(사용자가 바꾸면 그 값), 대화 영역은 화면 높이에 맞추고 빈 상태를 안내 문구로.
- 회의·분석 컴포넌트(전사문·회의록 보기/편집·연속성·인텔리전스·위험·결정 흐름·브리핑·근거 인용·문서/메일 패널)와 새 회의록·브리핑 화면을 토큰으로 변환. **화자 색(`components/meeting/speakers.ts`)은 화자를 구분하는 범주형 색이라 그대로 둡니다**(상태 토큰으로 바꾸면 화자끼리 색이 겹침).

### 9.7 PHASE 7 적용 (나머지 화면 · 공통)

- 포트폴리오·워크플로·보고서(목록·상세·템플릿)·문서·메일·이력·결정·이슈·설정·관리·로그인 화면을 토큰으로 변환. 임의 글자 크기(`text-[10/11/13px]`)는 `text-caption`/`text-small`로.
- 포트폴리오 KPI: 색 아이콘 타일 → `MetricStrip`(기한 지난 업무·미해결 이슈는 목록으로 연결).
- 설정: 시스템 상태 카드가 긴 모델 경로 때문에 모바일에서 594px로 넘치던 문제 수정(`min-w-0`, 줄바꿈).
- 로그인: 제품 표식 `SI Intelligence`·부제 `AI SI Project Intelligence Platform`, 토큰 배경.
- 체크박스 강조색 `accent-primary`/`accent-danger`.
- **남은 원색(의도된 예외)**: 화자 색(`speakers.ts`), 간트·추적성 SVG 안의 `text-[9px]`·`text-[11px]` 글자. 레거시 팔레트 연결층은 화자 색 때문에 유지합니다(indigo 계열이 primary 색을 따름).

### 9.8 PHASE 8 적용 (Visual QA 결과 수정)

결과 보고서: `docs/ui-renewal/PHASE8-visual-qa.md`.

- **테마·사이드바 초기화**: `next/script` `beforeInteractive`는 앱 라우터에서 스크립트를 런타임 대기열(`__next_s`)에 넣기만 해, 첫 화면이 라이트로 그려진 뒤 다크로 바뀌었습니다(색 전환 애니메이션까지 보임). `<head>`의 인라인 `<script>`로 바꿔 첫 페인트 전에 실행합니다. 같은 스크립트가 접힌 사이드바를 `<html data-sidebar="collapsed">`로 표시하고, 셸 폭은 `in-data-[sidebar=collapsed]:` 변형으로 정해 새로고침 때 펼침→접힘 점프가 없습니다.
- **상단 바**: 768–1023px에서 검색 칸이 최소 폭 아래로 줄지 못해 페이지가 스크롤바 폭(14px)만큼 넘치던 문제 → `min-w-0`.
- **DataTable 모바일 목록**: 640px 미만에서는 표 대신 목록으로 그립니다. 제목 열(`meta.mobileTitle`, 없으면 첫 열)이 머리, 머리글 없는 열(⋯ 메뉴)은 오른쪽, 나머지는 "머리글 · 값" 줄. `meta.mobileHidden`으로 뺄 수 있습니다.
- **DataTable 행 접근성**: Enter·Space로 열기(행 자체에 포커스가 있을 때만 — 안쪽 메뉴 버튼 키는 그대로), 포커스 테두리 2px(안쪽), 선택 행은 `aria-selected`(표 역할에서 무효) 대신 `aria-current`.
- **모바일 메뉴**: 1024px 미만 사이드바를 네이티브 모달 `<dialog>`로(포커스 가두기·Esc·바깥 클릭). `useModal`을 `components/ui`에서 내보냅니다.
- **대시보드 위험 목록**: 요약이 길면 `×N` 개수가 말줄임에 가려지던 문제 → 개수는 줄지 않는 별도 요소.
- **대비**: `--muted-foreground` 라이트 값 조정(§2), 대비 회귀 테스트 추가.

## 10. Responsive Breakpoints

| 이름 | 폭 | 셸 | 콘텐츠 |
|---|---|---|---|
| `mobile` | < 768 (기준 390) | 사이드바 숨김 → 햄버거로 오버레이(280). Topbar에 브레드크럼 대신 현재 화면 이름 | 표 → 목록 카드(주요 열 2–3개). 필터는 ‘필터’ 버튼 → 시트. 버튼 높이 40, 터치 대상 40 이상 |
| `tablet` | 768–1279 | 사이드바 오버레이 또는 접힘(56) | 표 유지, 낮은 우선순위 열 숨김 |
| `desktop` | 1280–1439 | 사이드바 기본 접힘 가능, 사용자 선택 기억 | 2열 레이아웃 |
| `wide` | ≥ 1440 (1920 포함) | 사이드바 펼침 | 대시보드 2열(8:4), 상세 오른쪽 패널 |

- 어떤 폭에서도 **페이지 가로 스크롤은 없습니다**. 넓은 표만 자기 영역 안에서 가로 스크롤합니다(첫 열 고정).
- 긴 한국어 문장은 `keep-all`로 단어 단위 줄바꿈, 버튼·배지 텍스트는 줄바꿈하지 않습니다(`whitespace-nowrap`). PHASE 0의 ‘상세’ 세로 깨짐 같은 문제를 막습니다.

## 11. Interaction Rules

- **전환**: 120–160ms `ease-out`, 색·투명도·transform만 바꿉니다. `prefers-reduced-motion`이면 끕니다. Motion 라이브러리는 쓰지 않습니다.
- **호버·선택**: 행 호버 `surface-muted`, 선택 `primary-subtle` + 왼쪽 2px primary 막대(메뉴).
- **피드백**: 저장·발송·삭제 결과는 Toast로 알립니다. 폼 오류는 필드 아래에 표시합니다. 실패한 요청은 ErrorState와 ‘다시 시도’를 보여 줍니다.
- **로딩**: 300ms 안에 끝나면 아무것도 표시하지 않습니다. 그보다 길면 Skeleton(목록·표) 또는 버튼 안 스피너(동작)를 보여 줍니다.
- **장시간 AI 작업**: 단계 목록(업로드 → 음성 인식 → 화자 분리 → 분석 → 저장) + 현재 단계 진행률 + 경과 시간을 보여 줍니다(기존 job metrics). 페이지를 떠나도 Topbar 알림에 진행 중으로 남습니다.
- **확인 절차**:
  - 삭제·보관은 대상 이름과 결과를 쓴 확인 대화상자를 거칩니다(danger 버튼).
  - 메일 발송은 미리보기 → ‘확인 후 발송’입니다(기존 `content_hash`·`confirm` 흐름 유지).
  - 승인·확정은 승인자 이름과 근거를 표시하고, AI가 대신 누르지 않는다는 문구를 유지합니다.
- **편집**: 표 안에 입력 상자를 늘어놓지 않습니다. 행을 선택하면 Sheet에서 편집합니다. 자주 쓰는 한 값(상태 등)만 셀 안 드롭다운으로 바꿀 수 있습니다.
- **키보드**:
  - `⌘K`/`Ctrl+K` 팔레트, `/` 화면 검색, `Esc` 닫기
  - 표에서 `↑↓` 행 이동, `Enter` 열기
  - `g` 다음 `d`·`p`·`m`·`t` 화면 이동(선택 사항, PHASE 3에서 확정)
- **URL 상태**: 필터·정렬·탭·열린 Sheet는 URL 쿼리에 반영해 새로고침과 공유에 유지합니다(기존 쿼리 이름 유지).

## 12. Accessibility Rules (WCAG 2.2 AA)

- 텍스트 대비 4.5:1, 큰 텍스트·아이콘·포커스 링 3:1(§2 검증값).
- 모든 동작은 키보드로 도달할 수 있어야 합니다. 포커스 링은 숨기지 않습니다(`:focus-visible`, 2px `--focus-ring` + offset 2).
- 상태를 색만으로 표시하지 않습니다(점 + 텍스트, AI는 점선 + 라벨).
- 대화상자·시트: `role="dialog"`, 제목 연결(`aria-labelledby`), 포커스 가두기, 닫으면 원래 위치로 포커스 복귀.
- 표: `<th scope>`, 정렬 상태는 `aria-sort`, 행 선택 체크박스에 라벨.
- 아이콘 버튼: `aria-label`. 실시간 진행 상태: `aria-live="polite"`.
- 터치 대상: 데스크톱 최소 32px(조밀 표 안의 보조 동작 28px 허용), 모바일 40px.
- `lang="ko"`. 날짜는 `2026.11.30` 형식으로 통일하고, 상대 표현(‘5일 전’) 옆에 절대 날짜를 툴팁으로 둡니다.

## 13. Light and Dark Mode

- 테마는 라이트 · 다크 · 시스템 설정 세 가지입니다(기존 `ThemeToggle`의 저장 방식·초기화 스크립트 유지). `html.dark` 클래스로 바꿉니다.
- 화면 코드에는 `dark:` 변형을 쓰지 않습니다. 토큰 값이 테마에 따라 바뀝니다. 지금 839곳인 `dark:` 변형은 PHASE 2–7에서 토큰으로 바꿉니다.
- 다크 모드 규칙:
  - 순수 검정·순수 흰색은 쓰지 않습니다.
  - 높이는 그림자 대신 `surface-raised`로 표현합니다.
  - 상태색은 채도를 낮춘 밝은 값을 씁니다(§2.2).
  - 이미지·차트 배경은 surface를 씁니다.
- 두 테마 모두 같은 대비 기준(§12)을 통과해야 합니다.

## 14. 구현 매핑 (PHASE 2 기준)

```css
/* app/globals.css (요지) */
@import "tailwindcss";
@custom-variant dark (&:where(.dark, .dark *));

:root { --background: #F8F9FB; --surface: #FFFFFF; --foreground: #182337; --primary: #3349A7; /* … §2 전체 */ }
:root.dark { --background: #0B0F17; --surface: #111723; --foreground: #E6EAF2; --primary: #7B8FEA; /* … */ }

@theme inline {
  --color-background: var(--background);
  --color-surface: var(--surface);
  --color-surface-muted: var(--surface-muted);
  --color-foreground: var(--foreground);
  --color-muted-foreground: var(--muted-foreground);
  --color-border: var(--border);
  --color-primary: var(--primary);
  --color-success: var(--success); --color-success-text: var(--success-text); --color-success-subtle: var(--success-subtle);
  /* warning · danger · info · ai · neutral 동일 */
  --font-sans: var(--font-pretendard), -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif;
  --radius-xs: 4px; --radius-sm: 6px; --radius-md: 8px;
}
```

- 클래스 예: `bg-surface border border-border text-foreground`, `text-muted-foreground`, `bg-primary text-primary-foreground hover:bg-primary-hover`, `bg-success-subtle text-success-text`.
- 컴포넌트 변형은 `class-variance-authority`로 정의하고, 클래스 병합은 `tailwind-merge`로 합니다(기존 `cx` 대체).
- 폰트 파일은 `frontend/src/app/fonts/PretendardVariable.woff2`(OFL-1.1, 라이선스 파일 동봉)에 둡니다.
- **금지 검사** `npm run check:tokens` (`frontend/scripts/check-tokens.mjs`): 원색 팔레트 클래스, hex, `dark:`, `text-[Npx]`를 셉니다. 디자인 시스템 파일(`components/ui`, `/design-system`, `Icon.tsx`)은 0이어야 하고(아니면 실패), 기존 화면은 개수만 보고합니다. PHASE 2 기준: 기존 화면 74개 파일 · 팔레트 1,939 · `dark:` 886 · `text-[px]` 35 → PHASE 7 후: 3개 파일 · 팔레트 24 · `dark:` 12 · `text-[px]` 8(모두 §9.7의 의도된 예외).
- **이전 기간 연결층**: `globals.css`의 ‘Legacy palette bridge’가 기존 화면이 쓰는 팔레트 단계(indigo 전체, slate 50/100/900/950, emerald·red·amber·sky·violet의 50/500–700)를 디자인 시스템 색으로 바꿔 줍니다. 기존 화면도 새 색으로 보이고, 화면을 토큰으로 옮기면 이 블록을 지웁니다. 큰 모서리(`rounded-xl` 이상)도 8px로 제한합니다.
- **tailwind-merge 설정**: `cn()`은 디자인 시스템의 글자 크기(`text-caption`…`text-display`)와 그림자(`shadow-elevation-*`)를 알도록 확장했습니다. 그렇지 않으면 `text-display`를 색으로 보고 지웁니다(`cn.test.ts`).

## 15. 라이브러리 결정

| 라이브러리 | 결정 | 이유 |
|---|---|---|
| Tailwind CSS 4.3 | 유지 | 토큰을 `@theme`으로 연결 |
| lucide-react 1.84.0 | 도입 (PHASE 2) | 메뉴별 고유 아이콘, 쓰는 것만 번들 |
| radix-ui 1.8.1 (shadcn/ui 방식으로 코드를 `components/ui`에 둠) + class-variance-authority 0.7.1 + clsx 2.1.1 + tailwind-merge 3.7.1 | 도입 (PHASE 2) | 드롭다운·팝오버·툴팁·체크박스의 접근성. **대화상자·시트는 네이티브 `<dialog>`** 위에 만듦(브라우저가 포커스 가두기·Esc·배경 비활성 처리, Next.js `cacheComponents`로 숨겨진 페이지에 모달이 남지 않게 하는 기존 처리와 맞음) |
| cmdk 1.1.1 | 설치 (PHASE 2), 사용 PHASE 3 | 명령 팔레트 |
| @tanstack/react-table **8.21.3** | 도입 (PHASE 2) | 표 기능을 한 번만 구현. 9.x는 API가 크게 바뀐 새 메이저(`useTable`·기능 등록 방식)라 검증된 8.x를 씀 |
| sonner 2.0.8 | 도입 (PHASE 2) | Toast (`notify.success/error/info`) |
| Pretendard Variable 1.3.9 (woff2 2.0MB) | 도입 (PHASE 2) | `src/app/fonts/`에 파일만 포함(npm 패키지 97MB는 넣지 않음). Inter는 따로 넣지 않음(§3) |
| Recharts | 보류 | 추이 차트가 필요해질 때 |
| React Hook Form + Zod | 보류 | 폼 로직은 그대로 두고 겉모습만 바꿈 |
| Motion | 도입 안 함 | CSS 전환으로 충분 |
| React Flow | 보류 | 추적성 그래프는 자체 SVG로 동작 중 |

- 설치 전에 React 19.3 / Next 16.4 호환성, 라이선스(MIT·OFL), 추가 용량을 확인하고 보고합니다.
- 폐쇄망 반입 방식(`node_modules` 반입)은 `docs/OFFLINE.md`에 반영합니다.

## 16. 체크리스트 (모든 화면 공통, PHASE 8에서 확인 — 결과는 `docs/ui-renewal/PHASE8-visual-qa.md`)

- [x] 원색 Tailwind 색·hex·`dark:` 직접 사용 0 (의도된 예외: 화자 색, SVG 작은 글자 — §9.7)
- [x] 임의 글자 크기 0(SVG 예외), 굵기 400/500/600만
- [x] 1920·1440·1280·768·390에서 페이지 가로 스크롤 0, 버튼·배지 텍스트 줄바꿈 0
- [x] 라이트·다크 대비 AA (토큰 쌍 기준, 자동 테스트)
- [x] 모든 대화상자: 포커스 가두기·`Esc`·제목 연결 (`components/ui` Dialog·Sheet·CommandPalette — 네이티브 `<dialog>`)
- [x] AI 결과에 Provenance 표시, 승인 전후 모양 변화
- [x] 빈·로딩·오류 상태 존재
- [x] 기존 URL·필터 쿼리·권한 표시 유지, 기존 기능 회귀 없음 (자동 테스트 범위 안에서)
