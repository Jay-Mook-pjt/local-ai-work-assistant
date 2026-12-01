import {
  AlertTriangle,
  AudioLines,
  BarChart3,
  CalendarClock,
  Check,
  ChevronRight,
  Cpu,
  Download,
  FileText,
  Folder,
  History,
  LayoutDashboard,
  ListChecks,
  Mail,
  Menu,
  MessageSquareText,
  Monitor,
  Moon,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Sun,
  Trash2,
  Upload,
  X,
  type LucideIcon,
} from "lucide-react";

// Adapter: screens keep calling <Icon name="…" />, the glyphs now come from lucide (DESIGN.md §7, stroke 1.75).
// New screens import lucide icons directly.
const ICONS = {
  folder: Folder,
  dashboard: LayoutDashboard,
  meetings: CalendarClock,
  plus: Plus,
  history: History,
  settings: Settings,
  sun: Sun,
  moon: Moon,
  monitor: Monitor,
  menu: Menu,
  close: X,
  upload: Upload,
  file: FileText,
  audio: AudioLines,
  check: Check,
  alert: AlertTriangle,
  search: Search,
  report: BarChart3,
  chat: MessageSquareText,
  mail: Mail,
  download: Download,
  trash: Trash2,
  edit: Pencil,
  refresh: RefreshCw,
  tasks: ListChecks,
  cpu: Cpu,
  chevronRight: ChevronRight,
  x: X,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof ICONS;

export function Icon({ name, className = "h-4 w-4" }: { name: IconName; className?: string }) {
  const Glyph = ICONS[name];
  return <Glyph className={className} strokeWidth={1.75} aria-hidden="true" />;
}
