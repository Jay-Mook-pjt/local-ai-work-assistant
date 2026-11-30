import { request } from "@/services/api";
import type { AdminUser, AdminUserCreate, AdminUserPatch, ApprovalPolicy, BackupFile, Organization, RestorePreview } from "@/types/admin";

const enc = encodeURIComponent;

export const listUsers = () => request<AdminUser[]>("/api/admin/users");
export const createUser = (body: AdminUserCreate) => request<AdminUser>("/api/admin/users", { method: "POST", json: body });
export const updateUser = (id: string, body: AdminUserPatch) => request<AdminUser>(`/api/admin/users/${enc(id)}`, { method: "PATCH", json: body });
export const resetPassword = (id: string, password: string) =>
  request<{ status: string; message: string }>(`/api/admin/users/${enc(id)}/password`, { method: "POST", json: { password } });

export const listOrgs = () => request<Organization[]>("/api/admin/organizations");
export const createOrg = (body: { name: string; code?: string | null; parent_id?: string | null }) =>
  request<Organization>("/api/admin/organizations", { method: "POST", json: body });
export const updateOrg = (id: string, body: Partial<Pick<Organization, "name" | "code" | "parent_id" | "active">>) =>
  request<Organization>(`/api/admin/organizations/${enc(id)}`, { method: "PATCH", json: body });

export const getPolicy = () => request<ApprovalPolicy>("/api/admin/approval-policy");
export const savePolicy = (values: Partial<ApprovalPolicy["values"]>) => request<ApprovalPolicy>("/api/admin/approval-policy", { method: "PUT", json: values });

export const listBackups = () => request<{ directory: string; backups: BackupFile[] }>("/api/admin/backups");
export const createBackup = () => request<BackupFile>("/api/admin/backups", { method: "POST" });
export const previewRestore = (name: string) => request<RestorePreview>(`/api/admin/backups/${enc(name)}/preview`);
