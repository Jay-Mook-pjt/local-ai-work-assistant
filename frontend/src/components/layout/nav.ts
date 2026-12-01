import {
  CalendarClock,
  CalendarDays,
  ListTodo,
  NotebookPen,
  UserRound,
  ChartNoAxesColumn,
  ClipboardList,
  CodeXml,
  FileChartColumn,
  FileText,
  FlaskConical,
  FolderKanban,
  Gavel,
  GitPullRequestArrow,
  History,
  LayoutDashboard,
  ListChecks,
  Mail,
  CircleAlert,
  Package,
  Settings,
  ShieldCheck,
  Sparkles,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import type { Permission, Workspace } from "@/types/si";

// DESIGN.md §9.2 — information architecture of the sidebar. Routes are the existing ones; nothing is renamed.
export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  match: (path: string) => boolean;
  /** The list accepts ?project=<id> (the sidebar's project switcher narrows it). */
  projectParam?: boolean;
  adminOnly?: boolean;
  /** Shown in the menu of these workspaces only (role-based workspace PHASE 2); still reachable with ⌘K. */
  workspaces?: Workspace[];
  /** Shown only to users who hold this permission (in the current project, else in any project) — assistant PHASE 1. */
  perm?: Permission;
  keywords?: string;
};
export type NavGroup = { title?: string; items: NavItem[] };

const starts = (p: string) => (path: string) => path === p || path.startsWith(`${p}/`);

const LEAD: Workspace[] = ["PM", "PL"]; // decision D4: project-management screens stay in the PM / PL menus
const BUILD: Workspace[] = ["PM", "PL", "DEV"]; // PHASE 6: development support (design §6.4)

// Role-based workspace PHASE 2 (docs/role-workspace/PHASE0-analysis.md §6.4): project · engineering · collaboration ·
// intelligence. Same routes as before; PHASE 4 adds the personal group (내 업무 공간 · 내 업무 · 내 일정).
export const NAV_GROUPS: NavGroup[] = [
  {
    items: [{ href: "/", label: "대시보드", icon: LayoutDashboard, match: (p) => p === "/", keywords: "dashboard 홈 업무 공간" }],
  },
  {
    title: "내 업무",
    items: [
      { href: "/me", label: "내 업무 공간", icon: UserRound, match: (p) => p === "/me", keywords: "my workspace 개인" },
      { href: "/me/tasks", label: "내 업무", icon: ListTodo, match: starts("/me/tasks"), keywords: "my tasks 할일 보드 board" },
      { href: "/me/schedule", label: "내 일정", icon: CalendarDays, match: starts("/me/schedule"), keywords: "my schedule 일정 마감" },
      { href: "/me/reports", label: "내 업무보고", icon: NotebookPen, match: starts("/me/reports"), perm: "myreport.create", keywords: "my report 일일 주간 업무보고 daily weekly" },
    ],
  },
  {
    title: "프로젝트",
    items: [
      { href: "/projects", label: "프로젝트", icon: FolderKanban, match: starts("/projects"), keywords: "project wbs 일정" },
      { href: "/tasks", label: "업무", icon: ListChecks, match: starts("/tasks"), projectParam: true, keywords: "task 할일 후속 업무 보드" },
      { href: "/requirements", label: "요구사항", icon: ClipboardList, match: starts("/requirements"), keywords: "requirement REQ" },
      { href: "/change-requests", label: "변경 요청", icon: GitPullRequestArrow, match: starts("/change-requests"), keywords: "change CR" },
      { href: "/issues", label: "이슈 · 위험", icon: CircleAlert, match: starts("/issues"), keywords: "issue 리스크 위험" },
      { href: "/decisions", label: "결정사항", icon: Gavel, match: starts("/decisions"), workspaces: LEAD, keywords: "decision" },
    ],
  },
  {
    title: "엔지니어링",
    items: [
      { href: "/dev", label: "개발 지원", icon: CodeXml, match: starts("/dev"), workspaces: BUILD, perm: "ai.context", keywords: "development code 코드 리뷰 로그 오류 기술 환경 AI" },
      { href: "/quality", label: "테스트 · 품질", icon: FlaskConical, match: starts("/quality"), keywords: "test defect 결함 quality" },
      { href: "/documents", label: "지식 · 문서", icon: FileText, match: starts("/documents"), projectParam: true, keywords: "document 파일 knowledge 지식" },
    ],
  },
  {
    title: "협업",
    items: [
      { href: "/meetings", label: "회의록", icon: CalendarClock, match: starts("/meetings"), projectParam: true, keywords: "meeting minutes" },
      { href: "/deliverables", label: "산출물", icon: Package, match: starts("/deliverables"), keywords: "deliverable" },
      { href: "/reports", label: "보고서", icon: FileChartColumn, match: starts("/reports"), workspaces: LEAD, perm: "report.create", keywords: "report" },
      { href: "/workflow", label: "워크플로", icon: Workflow, match: starts("/workflow"), workspaces: LEAD, perm: "workflow.run", keywords: "workflow 승인" },
      { href: "/emails", label: "메일", icon: Mail, match: starts("/emails"), workspaces: LEAD, perm: "mail.send", keywords: "mail email" },
    ],
  },
  {
    title: "인텔리전스",
    items: [
      { href: "/assistant", label: "AI 어시스턴트", icon: Sparkles, match: starts("/assistant"), keywords: "chat 질문 ai" },
      { href: "/portfolio", label: "포트폴리오", icon: ChartNoAxesColumn, match: starts("/portfolio"), workspaces: LEAD, keywords: "portfolio 전체 프로젝트" },
    ],
  },
];

export const NAV_FOOTER: NavItem[] = [
  { href: "/history", label: "이력", icon: History, match: starts("/history"), workspaces: LEAD, keywords: "history 검색" },
  { href: "/settings", label: "설정", icon: Settings, match: starts("/settings"), keywords: "settings 테마 모델" },
  { href: "/admin", label: "관리", icon: ShieldCheck, match: starts("/admin"), adminOnly: true, keywords: "admin 사용자 백업" },
];

export const ALL_NAV: NavItem[] = [...NAV_GROUPS.flatMap((g) => g.items), ...NAV_FOOTER];

/** Labels for path segments that are not menu items (breadcrumbs). */
export const SEGMENT_LABEL: Record<string, string> = {
  me: "내 업무 공간",
  tasks: "내 업무",
  schedule: "내 일정",
  reports: "내 업무보고",
  new: "새 회의록",
  templates: "템플릿",
  briefings: "브리핑",
  "design-system": "디자인 시스템",
};

/** Kind segment of a work item's URL (/me/tasks/{kind}/{id}, PHASE 5). */
export const WORK_KIND_SEGMENT: Record<string, string> = { WBS: "WBS", TASK: "회의 업무", DEFECT: "결함", TEST: "테스트 차수" };

export const PROJECT_TAB_LABEL: Record<string, string> = {
  overview: "개요",
  intelligence: "인텔리전스",
  org: "조직 · 단계",
  wbs: "WBS · 일정",
  requirements: "요구사항",
  changes: "변경 요청",
  deliverables: "산출물",
  quality: "품질",
  trace: "추적성",
  meetings: "회의 이력",
  decisions: "주요 결정사항",
  actions: "후속 업무",
  issues: "주요 이슈",
  documents: "문서",
  memory: "AI 프로젝트 메모리",
  continuity: "연속성 분석",
  risks: "위험 분석",
  reports: "보고서",
  briefings: "회의 브리핑",
};

