import { request } from "@/services/api";
import type { Contact, ContactInput, MailCompose, MailDraft, MailHistoryRow, MailPreview, MailSource } from "@/types/mail";

const enc = encodeURIComponent;

function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const listContacts = (f: { q?: string; project?: string } = {}) => request<Contact[]>(`/api/contacts${qs(f)}`);
export const createContact = (body: ContactInput) => request<Contact>("/api/contacts", { method: "POST", json: body });
export const updateContact = (id: string, body: ContactInput) => request<Contact>(`/api/contacts/${enc(id)}`, { method: "PUT", json: body });
export const deleteContact = (id: string) => request<void>(`/api/contacts/${enc(id)}`, { method: "DELETE" });

export const mailDraft = (src: MailSource) => request<MailDraft>("/api/outbound/draft", { method: "POST", json: src });
export const mailSummary = (src: MailSource) => request<{ summary: string; notes: string[] }>("/api/outbound/summary", { method: "POST", json: src });
export const mailPreview = (body: MailCompose) => request<MailPreview>("/api/outbound/preview", { method: "POST", json: body });
/** Only called from the confirmation step of a preview the user has seen. */
export const mailSend = (body: MailCompose, contentHash: string) =>
  request<MailHistoryRow>("/api/outbound/send", { method: "POST", json: { ...body, content_hash: contentHash, confirm: true } });
export const mailHistory = (f: { project?: string; kind?: string; status?: string } = {}) => request<MailHistoryRow[]>(`/api/emails/history${qs(f)}`);
