import type { SourceLink } from "@/types/chat";

export type BriefingStatus = "PENDING" | "READY" | "FAILED";

export interface BriefingItem {
  text: string;
  refs: string[];
  tag?: string;
}

export interface BriefingSection {
  title: string;
  items: BriefingItem[];
}

export interface BriefingSource {
  ref: string;
  kind: string;
  title: string;
  text: string;
  date: string | null;
  link: SourceLink;
}

export interface Briefing {
  id: string;
  project_id: string;
  project_name: string | null;
  meeting_id: string | null;
  meeting_title: string | null;
  scheduled_date: string | null;
  agenda: string[];
  attendees: string[];
  document_ids: string[];
  status: BriefingStatus;
  message: string | null;
  notes: string[] | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  stale: boolean;
  reused: boolean;
}

export interface BriefingDetail extends Briefing {
  content: {
    sections: Record<string, BriefingSection>;
    ai: { questions: BriefingItem[]; agenda: BriefingItem[] } | null;
  } | null;
  sources: BriefingSource[] | null;
}

export interface BriefingCreate {
  scheduled_date?: string | null;
  agenda?: string[];
  attendees?: string[];
  document_ids?: string[];
  meeting_id?: string | null;
}
