"use client";

// Component preview for the design system (DESIGN.md §8). Not in the menu; for development and visual QA only.
// Everything below uses sample text — no API calls, nothing is saved.

import { MoreHorizontal, Pencil, Plus, Sparkles, Trash2 } from "lucide-react";
import { useState } from "react";
import {
  ActivityFeed,
  AiSuggestion,
  Badge,
  Button,
  Callout,
  Checkbox,
  DataTable,
  Dialog,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  ErrorState,
  FilterBar,
  FormField,
  IconButton,
  Input,
  Kbd,
  ListSkeleton,
  MetricStrip,
  NativeSelect,
  PageHeader,
  Panel,
  ProgressBar,
  ProvenanceTag,
  SearchBar,
  SectionHeader,
  SegmentedBar,
  Sheet,
  StatusBadge,
  StatusDot,
  Tabs,
  Textarea,
  Timeline,
  Tooltip,
  notify,
  type ActiveFilter,
  type ColumnDef,
} from "@/components/ui";

type Row = { id: string; title: string; owner: string; due: string; status: string; label: string; source: "minutes" | "ai" | "confirmed" };

const ROWS: Row[] = Array.from({ length: 32 }, (_, i) => ({
  id: `T-${String(i + 1).padStart(3, "0")}`,
  title: ["추가 인력 확보", "코드값 확인", "OCR 사용 횟수 기준 협의", "테이블 스페이스 생성 및 테스트", "PPR 쪽과 인터뷰 진행"][i % 5],
  owner: ["미확인", "김개발", "이PL", "최QA"][i % 4],
  due: `2026.12.${String((i % 28) + 1).padStart(2, "0")}`,
  status: ["PENDING", "IN_PROGRESS", "DONE", "ON_HOLD", "OVERDUE"][i % 5],
  label: ["대기", "진행 중", "완료", "보류", "지연"][i % 5],
  source: (["minutes", "ai", "confirmed"] as const)[i % 3],
}));

const COLUMNS: ColumnDef<Row, unknown>[] = [
  { accessorKey: "id", header: "ID", meta: { width: "88px" }, cell: (c) => <span className="font-mono text-caption text-muted-foreground">{c.getValue() as string}</span> },
  { accessorKey: "title", header: "업무", cell: (c) => <span className="font-medium">{c.getValue() as string}</span> },
  { accessorKey: "owner", header: "담당자", cell: (c) => ((c.getValue() as string) === "미확인" ? <ProvenanceTag source="unknown" /> : (c.getValue() as string)) },
  { accessorKey: "due", header: "마감일", meta: { numeric: true } },
  { accessorKey: "status", header: "상태", cell: (c) => <StatusBadge status={c.row.original.status} label={c.row.original.label} /> },
  { accessorKey: "source", header: "출처", meta: { defaultHidden: false }, enableSorting: false, cell: (c) => <ProvenanceTag source={c.getValue() as Row["source"]} /> },
];

export default function DesignSystemPage() {
  const [tab, setTab] = useState<"a" | "b" | "c">("a");
  const [seg, setSeg] = useState<"list" | "board">("list");
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState<ActiveFilter[]>([
    { key: "project", label: "프로젝트", value: "AI 공모전 테스트" },
    { key: "status", label: "상태", value: "미완료" },
  ]);
  const [dialog, setDialog] = useState(false);
  const [sheet, setSheet] = useState<Row | null>(null);
  const [checked, setChecked] = useState(true);
  const rows = ROWS.filter((r) => !q || r.title.includes(q));

  return (
    <div className="space-y-10 pb-16">
      <PageHeader
        title="디자인 시스템"
        description="DESIGN.md §8 컴포넌트 미리보기 (예시 데이터, 저장되지 않음)"
        meta={<Badge tone="outline">개발용</Badge>}
        actions={
          <>
            <Button variant="secondary">
              <Sparkles />
              AI에게 묻기
            </Button>
            <Button variant="primary">
              <Plus />새 회의록
            </Button>
          </>
        }
      />

      <section>
        <SectionHeader title="지표" description="MetricStrip — 색 아이콘 타일 없이 숫자와 보조 한 줄" />
        <MetricStrip
          metrics={[
            { label: "남은 기간", value: "D-15", sub: "경과 32%" },
            { label: "미완료 업무", value: 11, sub: "담당자 미확인 7", href: "#" },
            { label: "지연 업무", value: 0, sub: "마감 지난 업무 없음" },
            { label: "승인 대기", value: 2, sub: "요구사항 · 산출물", tone: "warning" },
            { label: "이번 주 회의", value: 1, sub: "이번 달 5" },
            { label: "AI 처리 중", value: 0, sub: "대기 중인 작업 없음" },
          ]}
        />
      </section>

      <section className="grid gap-6 lg:grid-cols-2">
        <Panel title="버튼" bodyClassName="flex flex-wrap items-center gap-2 p-4">
          <Button variant="primary">주 동작</Button>
          <Button variant="secondary">보조</Button>
          <Button variant="ghost">고스트</Button>
          <Button variant="danger">
            <Trash2 />
            삭제
          </Button>
          <Button variant="danger-outline">보관</Button>
          <Button variant="link">링크</Button>
          <Button loading>저장 중</Button>
          <Button size="sm">작게</Button>
          <Button size="lg" variant="primary">
            크게
          </Button>
          <Tooltip content="편집">
            <IconButton label="편집">
              <Pencil />
            </IconButton>
          </Tooltip>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <IconButton label="더 보기">
                <MoreHorizontal />
              </IconButton>
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuItem onSelect={() => notify.success("복사했습니다")}>
                <Pencil />
                편집
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem danger onSelect={() => setDialog(true)}>
                <Trash2 />
                삭제
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </Panel>

        <Panel title="배지 · 상태 · 출처" bodyClassName="space-y-3 p-4">
          <div className="flex flex-wrap gap-2">
            <StatusBadge status="PENDING" label="대기" />
            <StatusBadge status="IN_PROGRESS" label="진행 중" />
            <StatusBadge status="DONE" label="완료" />
            <StatusBadge status="REVIEW" label="검토" />
            <StatusBadge status="FAILED" label="실패" />
            <Badge tone="primary">계획</Badge>
            <Badge tone="outline">TEST_AI</Badge>
          </div>
          <div className="flex flex-wrap gap-3">
            <StatusDot tone="success">완료</StatusDot>
            <StatusDot tone="info">진행 중</StatusDot>
            <StatusDot tone="danger">지연</StatusDot>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <ProvenanceTag source="confirmed" />
            <ProvenanceTag source="record" />
            <ProvenanceTag source="minutes" />
            <ProvenanceTag source="ai" />
            <ProvenanceTag source="unknown" />
          </div>
          <AiSuggestion
            actions={
              <>
                <Button size="sm" onClick={() => notify.success("안건으로 추가했습니다")}>
                  다음 회의 안건으로 추가
                </Button>
                <Button size="sm" variant="ghost">
                  무시
                </Button>
              </>
            }
          >
            담당자가 정해지지 않은 업무가 많아 다음 회의에서 배정이 필요해 보입니다. <span className="text-caption text-primary">[S1] 11.25 회의</span>
          </AiSuggestion>
        </Panel>

        <Panel title="입력" bodyClassName="grid gap-4 p-4 sm:grid-cols-2">
          <FormField id="ds-title" label="제목" required hint="회의록 목록에 보이는 이름">
            <Input id="ds-title" placeholder="예: 주간 회의" />
          </FormField>
          <FormField id="ds-err" label="마감일" error="마감일 형식이 올바르지 않습니다.">
            <Input id="ds-err" aria-invalid="true" defaultValue="2026-13-40" />
          </FormField>
          <FormField id="ds-sel" label="상태">
            <NativeSelect id="ds-sel" defaultValue="PENDING">
              <option value="PENDING">대기</option>
              <option value="IN_PROGRESS">진행 중</option>
            </NativeSelect>
          </FormField>
          <div className="flex items-center gap-2 self-end pb-1.5">
            <Checkbox id="ds-chk" checked={checked} onCheckedChange={(v) => setChecked(v === true)} />
            <label htmlFor="ds-chk" className="text-body">
              지연만 보기
            </label>
          </div>
          <FormField id="ds-memo" label="메모" className="sm:col-span-2">
            <Textarea id="ds-memo" rows={3} />
          </FormField>
        </Panel>

        <Panel title="탭 · 진행 · 알림" bodyClassName="space-y-5 p-4">
          <Tabs
            label="예시 탭"
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "a", label: "개요" },
              { id: "b", label: "회의 · 기록", count: 6 },
              { id: "c", label: "분석" },
            ]}
          />
          <Tabs variant="segmented" label="보기" value={seg} onChange={setSeg} tabs={[{ id: "list", label: "목록" }, { id: "board", label: "보드" }]} />
          <ProgressBar value={32} label="프로젝트 경과" />
          <SegmentedBar
            label="업무"
            segments={[
              { value: 3, tone: "success", label: "완료" },
              { value: 2, tone: "info", label: "진행 중" },
              { value: 5, tone: "neutral", label: "대기" },
              { value: 1, tone: "danger", label: "지연" },
            ]}
          />
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => notify.success("저장했습니다")}>
              성공 알림
            </Button>
            <Button size="sm" onClick={() => notify.error("저장하지 못했습니다", "네트워크 연결을 확인하세요.")}>
              오류 알림
            </Button>
            <Button size="sm" onClick={() => setDialog(true)}>
              대화상자
            </Button>
          </div>
          <Callout tone="warning" title="검토가 필요한 항목 2개">
            AI 결과를 전사문과 대조해 자동으로 표시했습니다.
          </Callout>
          <p className="text-small text-muted-foreground">
            단축키 <Kbd>⌘K</Kbd> 명령 · <Kbd>/</Kbd> 검색
          </p>
        </Panel>
      </section>

      <section>
        <SectionHeader title="데이터 테이블" description="정렬 · 페이지 · 컬럼 표시 · 행 클릭 → 측면 시트" />
        <DataTable
          columns={COLUMNS}
          data={rows}
          getRowId={(r) => r.id}
          onRowClick={setSheet}
          activeRowId={sheet?.id}
          caption="업무 예시"
          toolbar={
            <>
              <SearchBar value={q} onValueChange={setQ} slashShortcut placeholder="업무 검색" />
              <FilterBar filters={filters} onRemove={(k) => setFilters((f) => f.filter((x) => x.key !== k))} onReset={() => setFilters([])} />
            </>
          }
          empty={{ title: "조건에 맞는 업무가 없습니다", description: "검색어나 필터를 바꿔 보세요." }}
        />
      </section>

      <section className="grid gap-6 lg:grid-cols-3">
        <Panel title="일정" bodyClassName="p-4">
          <Timeline
            items={[
              { id: "1", time: "12.03", title: "화면 설계 완료", meta: "WBS · 김개발" },
              { id: "2", time: "12.15", title: "프로젝트 종료 예정", meta: "D-15", tone: "warning" },
            ]}
          />
        </Panel>
        <Panel title="활동" bodyClassName="px-4">
          <ActivityFeed
            items={[
              { id: "1", actor: "박PM", action: "요구사항 REQ-002를 승인했습니다", time: "11.30 14:02" },
              { id: "2", actor: "AI", action: "변경 영향 3건을 제안했습니다 (확정 전)", time: "11.30 13:58" },
            ]}
          />
        </Panel>
        <Panel title="상태" bodyClassName="divide-y divide-border">
          <ListSkeleton rows={2} />
          <EmptyState kind="filtered" title="결과가 없습니다" description="필터를 바꿔 보세요." />
          <ErrorState message="서버에 연결할 수 없습니다." onRetry={() => notify.info("다시 시도합니다")} detail="GET /api/tasks → 502" />
        </Panel>
      </section>

      <Dialog
        open={dialog}
        onClose={() => setDialog(false)}
        title="업무를 삭제할까요?"
        description="‘추가 인력 확보’와 변경 이력이 삭제됩니다. 되돌릴 수 없습니다."
        size="sm"
        footer={
          <>
            <Button onClick={() => setDialog(false)}>취소</Button>
            <Button
              variant="danger"
              onClick={() => {
                setDialog(false);
                notify.info("예시 화면이라 실제로 삭제하지 않았습니다");
              }}
            >
              삭제
            </Button>
          </>
        }
      />

      <Sheet
        open={!!sheet}
        onClose={() => setSheet(null)}
        title={sheet?.title ?? ""}
        description={sheet ? `${sheet.id} · 11.25 회의에서 생성` : undefined}
        footer={
          <>
            <Button onClick={() => setSheet(null)}>닫기</Button>
            <Button variant="primary" onClick={() => setSheet(null)}>
              저장
            </Button>
          </>
        }
      >
        {sheet && (
          <div className="space-y-4">
            <FormField id="sh-owner" label="담당자">
              <Input id="sh-owner" defaultValue={sheet.owner === "미확인" ? "" : sheet.owner} placeholder="미확인" />
            </FormField>
            <FormField id="sh-due" label="마감일">
              <Input id="sh-due" type="date" />
            </FormField>
            <div>
              <p className="mb-1.5 text-small font-medium">근거 발언</p>
              <p className="rounded-sm bg-surface-muted px-3 py-2 text-small text-foreground-secondary">“1월 초에 한 명이 추가 인력으로 와서 …” · 00:08:34</p>
            </div>
          </div>
        )}
      </Sheet>
    </div>
  );
}
