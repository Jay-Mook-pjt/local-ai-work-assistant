import {
  CalendarClock,
  ChartNoAxesColumn,
  ClipboardList,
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

// DESIGN.md §9.2 — information architecture of the sidebar. Routes are the existing ones; nothing is renamed.
export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  match: (path: string) => boolean;
  /** The list accepts ?project=<id> (the sidebar's project switcher narrows it). */
  projectParam?: boolean;
  adminOnly?: boolean;
  keywords?: string;
};
export type NavGroup = { title?: string; items: NavItem[] };

const starts = (p: string) => (path: string) => path === p || path.startsWith(`${p}/`);

export const NAV_GROUPS: NavGroup[] = [
  {
    items: [
      { href: "/", label: "대시보드", icon: LayoutDashboard, match: (p) => p === "/", keywords: "dashboard 홈" },
      { href: "/assistant", label: "AI 어시스턴트", icon: Sparkles, match: starts("/assistant"), keywords: "chat 질문 ai" },
      { href: "/portfolio", label: "포트폴리오", icon: ChartNoAxesColumn, match: starts("/portfolio"), keywords: "portfolio 전체 프로젝트" },
    ],
  },
  {
    title: "프로젝트 실행",
    items: [
      { href: "/projects", label: "프로젝트", icon: FolderKanban, match: starts("/projects"), keywords: "project" },
      { href: "/tasks", label: "업무", icon: ListChecks, match: starts("/tasks"), projectParam: true, keywords: "task 할일 후속" },
      { href: "/requirements", label: "요구사항", icon: ClipboardList, match: starts("/requirements"), keywords: "requirement REQ" },
      { href: "/change-requests", label: "변경 요청", icon: GitPullRequestArrow, match: starts("/change-requests"), keywords: "change CR" },
      { href: "/deliverables", label: "산출물", icon: Package, match: starts("/deliverables"), keywords: "deliverable" },
      { href: "/quality", label: "테스트 · 품질", icon: FlaskConical, match: starts("/quality"), keywords: "test defect 결함 quality" },
    ],
  },
  {
    title: "회의 · 지식",
    items: [
      { href: "/meetings", label: "회의록", icon: CalendarClock, match: starts("/meetings"), projectParam: true, keywords: "meeting minutes" },
      { href: "/decisions", label: "결정사항", icon: Gavel, match: starts("/decisions"), keywords: "decision" },
      { href: "/issues", label: "이슈", icon: CircleAlert, match: starts("/issues"), keywords: "issue 리스크" },
      { href: "/documents", label: "문서", icon: FileText, match: starts("/documents"), projectParam: true, keywords: "document 파일" },
    ],
  },
  {
    title: "보고 · 협업",
    items: [
      { href: "/reports", label: "보고서", icon: FileChartColumn, match: starts("/reports"), keywords: "report" },
      { href: "/workflow", label: "워크플로", icon: Workflow, match: starts("/workflow"), keywords: "workflow 승인" },
      { href: "/emails", label: "메일", icon: Mail, match: starts("/emails"), keywords: "mail email" },
    ],
  },
];

export const NAV_FOOTER: NavItem[] = [
  { href: "/history", label: "이력", icon: History, match: starts("/history"), keywords: "history 검색" },
  { href: "/settings", label: "설정", icon: Settings, match: starts("/settings"), keywords: "settings 테마 모델" },
  { href: "/admin", label: "관리", icon: ShieldCheck, match: starts("/admin"), adminOnly: true, keywords: "admin 사용자 백업" },
];

export const ALL_NAV: NavItem[] = [...NAV_GROUPS.flatMap((g) => g.items), ...NAV_FOOTER];

/** Labels for path segments that are not menu items (breadcrumbs). */
export const SEGMENT_LABEL: Record<string, string> = {
  new: "새 회의록",
  templates: "템플릿",
  briefings: "브리핑",
  "design-system": "디자인 시스템",
};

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

