export type MailKind = "REPORT" | "PROJECT_STATUS";

export interface Contact {
  id: string;
  name: string;
  email: string;
  organization: string | null;
  memo: string | null;
  project_id: string | null;
  project_name: string | null;
  updated_at: string;
}

export interface ContactInput {
  name: string;
  email: string;
  organization?: string | null;
  memo?: string | null;
  project_id?: string | null;
}

export interface MailAttachment {
  key: string;
  name: string;
  /** null = generated when sent (report files) */
  size: number | null;
  label: string;
}

export interface MailSource {
  kind: MailKind;
  report_id?: string | null;
  project_id?: string | null;
}

export interface MailDraft {
  subject: string;
  body: string;
  attachments: MailAttachment[];
  suggested: Contact[];
  smtp_ready: boolean;
  smtp_problem: string | null;
  sender: string | null;
  max_attachment_mb: number;
}

export interface MailCompose extends MailSource {
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  attachments: string[];
}

export interface MailPreview {
  to: string[];
  cc: string[];
  sender: string | null;
  subject: string;
  body: string;
  attachments: MailAttachment[];
  warnings: string[];
  content_hash: string;
  smtp_ready: boolean;
  smtp_problem: string | null;
}

export interface MailHistoryRow {
  id: string;
  kind: "MINUTES" | MailKind;
  subject: string;
  to: string[];
  cc: string[];
  attachments: string[];
  status: "SENT" | "FAILED";
  error: string | null;
  sent_at: string;
  sent_by: string | null;
  project_id: string | null;
  project_name: string | null;
  meeting_id: string | null;
  report_id: string | null;
  source_title: string | null;
}
