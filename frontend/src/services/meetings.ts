// Meeting data access used by every page, backed by the FastAPI backend.
import { NotFoundError, request, uploadWithProgress } from "@/services/api";
import type {
  ActionItemWithMeeting,
  AnalyzeOptions,
  AppSettings,
  ActionStatus,
  DashboardSummary,
  DocumentInfo,
  EmailDraft,
  EmailHistoryItem,
  EmailPreview,
  EmailRequest,
  GlossaryInput,
  GlossaryTerm,
  Job,
  Meeting,
  MeetingCreateInput,
  MeetingFilters,
  MeetingMinutes,
  Transcript,
} from "@/types/meeting";

export { NotFoundError };

const enc = encodeURIComponent;

export const getDashboard = () => request<DashboardSummary>("/api/dashboard");

export function listMeetings(filters: MeetingFilters = {}): Promise<Meeting[]> {
  const p = new URLSearchParams();
  if (filters.q?.trim()) p.set("q", filters.q.trim());
  if (filters.from) p.set("from", filters.from);
  if (filters.to) p.set("to", filters.to);
  if (filters.status && filters.status !== "ALL") p.set("status", filters.status);
  if (filters.project && filters.project !== "ALL") p.set("project", filters.project);
  const qs = p.toString();
  return request<Meeting[]>(`/api/meetings${qs ? `?${qs}` : ""}`);
}

export const getMeeting = (id: string) => request<Meeting>(`/api/meetings/${enc(id)}`);

/** Links a meeting to a project, moves it, or unlinks it (null). Its action items follow. */
export const setMeetingProject = (id: string, projectId: string | null) =>
  request<Meeting>(`/api/meetings/${enc(id)}/project`, { method: "PUT", json: { project_id: projectId } });

export type CreateStep = "creating" | "uploading" | "queueing";

/**
 * Registers the meeting, uploads the audio (with progress) and queues analysis.
 * If the upload fails the half-created meeting is removed again.
 */
export async function createMeeting(
  input: MeetingCreateInput,
  file: File,
  onProgress?: (step: CreateStep, ratio?: number) => void,
  options: AnalyzeOptions = {},
): Promise<{ meeting: Meeting; job: Job }> {
  onProgress?.("creating");
  const meeting = await request<Meeting>("/api/meetings", { method: "POST", json: input });
  try {
    onProgress?.("uploading", 0);
    const form = new FormData();
    form.append("file", file, file.name.normalize("NFC"));
    await uploadWithProgress<Meeting>(`/api/meetings/${enc(meeting.id)}/audio`, form, (r) => onProgress?.("uploading", r));
  } catch (e) {
    await request(`/api/meetings/${enc(meeting.id)}`, { method: "DELETE" }).catch(() => undefined);
    throw e;
  }
  onProgress?.("queueing");
  const job = await request<Job>(`/api/meetings/${enc(meeting.id)}/analyze`, { method: "POST", json: options });
  return { meeting, job };
}

export const getJob = (id: string) => request<Job>(`/api/jobs/${enc(id)}`);

/**
 * Queues (re-)analysis. Reuses the existing transcript when the audio is unchanged,
 * so re-running with another model only repeats the LLM step.
 */
export const analyzeMeeting = (meetingId: string, opts: { llm_model?: string; overwrite_edited?: boolean; retranscribe?: boolean } & AnalyzeOptions = {}) =>
  request<Job>(`/api/meetings/${enc(meetingId)}/analyze`, { method: "POST", json: opts });

export const listGlossary = () => request<GlossaryTerm[]>("/api/glossary");

export const createGlossaryTerm = (input: GlossaryInput) => request<GlossaryTerm>("/api/glossary", { method: "POST", json: input });

export const updateGlossaryTerm = (id: string, input: GlossaryInput) => request<GlossaryTerm>(`/api/glossary/${enc(id)}`, { method: "PUT", json: input });

export async function deleteGlossaryTerm(id: string): Promise<void> {
  await request(`/api/glossary/${enc(id)}`, { method: "DELETE" });
}

export const getSettings = () => request<AppSettings>("/api/settings");

export const updateSettings = (llm_model: string) => request<AppSettings>("/api/settings", { method: "PUT", json: { llm_model } });

export const setSpeakerNames = (meetingId: string, names: Record<string, string>) =>
  request<Meeting>(`/api/meetings/${enc(meetingId)}/speakers`, { method: "PUT", json: { names } });

export const getTranscript = (meetingId: string) => request<Transcript | null>(`/api/meetings/${enc(meetingId)}/transcript`);

export const getMinutes = (meetingId: string) => request<MeetingMinutes | null>(`/api/meetings/${enc(meetingId)}/minutes`);

export function updateMinutes(meetingId: string, m: MeetingMinutes): Promise<MeetingMinutes> {
  const body = {
    meeting_summary: m.meeting_summary,
    discussion_items: m.discussion_items,
    decisions: m.decisions,
    action_items: m.action_items,
    open_issues: m.open_issues,
    next_meeting_checks: m.next_meeting_checks,
  };
  return request<MeetingMinutes>(`/api/meetings/${enc(meetingId)}/minutes`, { method: "PUT", json: body });
}

export async function updateActionItemStatus(meetingId: string, itemId: string, status: ActionStatus): Promise<void> {
  await request(`/api/meetings/${enc(meetingId)}/action-items/${enc(itemId)}`, { method: "PATCH", json: { status } });
}

export const listActionItems = () => request<ActionItemWithMeeting[]>("/api/action-items");

export const listDocuments = (meetingId: string) => request<DocumentInfo[]>(`/api/meetings/${enc(meetingId)}/documents`);

export const listEmailHistory = (meetingId?: string) =>
  request<EmailHistoryItem[]>(meetingId ? `/api/meetings/${enc(meetingId)}/emails` : "/api/emails");

export const exportDocx = (meetingId: string) => request<DocumentInfo>(`/api/meetings/${enc(meetingId)}/export`, { method: "POST" });

export const documentDownloadUrl = (docId: string) => `/api/documents/${enc(docId)}/download`;

export async function deleteDocument(docId: string): Promise<void> {
  await request(`/api/documents/${enc(docId)}`, { method: "DELETE" });
}

export const getEmailDraft = (meetingId: string) => request<EmailDraft>(`/api/meetings/${enc(meetingId)}/email/draft`);

/** Server-side preview. Sends nothing and writes nothing. */
export const previewEmail = (meetingId: string, req: EmailRequest) =>
  request<EmailPreview>(`/api/meetings/${enc(meetingId)}/email/preview`, { method: "POST", json: req });

/** Sends exactly the previewed message. Only called from the user's confirmed 발송 action. */
export const sendEmail = (meetingId: string, preview: EmailPreview) =>
  request<EmailHistoryItem>(`/api/meetings/${enc(meetingId)}/email/send`, {
    method: "POST",
    json: {
      to: preview.to,
      cc: preview.cc,
      subject: preview.subject,
      body: preview.body,
      attach_docx: preview.attachment_name !== null,
      content_hash: preview.content_hash,
      confirm: true,
    },
  });

export const testSmtpConnection = () => request<{ status: string; message: string }>("/api/email/test-connection", { method: "POST" });

export async function deleteMeeting(meetingId: string): Promise<void> {
  await request(`/api/meetings/${enc(meetingId)}`, { method: "DELETE" });
}
