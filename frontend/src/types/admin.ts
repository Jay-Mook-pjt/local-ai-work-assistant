// SI-K administration (system ADMIN only).
import type { SystemRole } from "@/types/si";

export interface AdminUser {
  id: string;
  username: string;
  display_name: string | null;
  email: string | null;
  system_role: SystemRole;
  role_label: string;
  organization_id: string | null;
  organization_name: string | null;
  disabled: boolean;
  projects: number;
  created_at: string;
  last_login_at: string | null;
}

export interface AdminUserCreate {
  username: string;
  password: string;
  role: SystemRole;
  display_name?: string | null;
  email?: string | null;
  organization_id?: string | null;
}

export type AdminUserPatch = Partial<Pick<AdminUser, "display_name" | "email" | "organization_id" | "disabled">> & { role?: SystemRole };

export interface Organization {
  id: string;
  name: string;
  code: string | null;
  parent_id: string | null;
  active: boolean;
  users: number;
  created_at: string;
}

export interface PolicyItem {
  key: "pl_can_approve_requirements" | "no_self_approval";
  label: string;
  value: boolean;
  default: boolean;
}

export interface ApprovalPolicy {
  values: Record<PolicyItem["key"], boolean>;
  items: PolicyItem[];
}

export interface BackupFile {
  name: string;
  size: number;
  modified_at: string;
  kind: "MANUAL" | "DAILY" | "MIGRATION" | "OTHER";
  format?: "SQLITE" | "POSTGRESQL"; // SI-L
}

export interface RestorePreview {
  name: string;
  size: number;
  integrity: string;
  backup_schema_version: number | null;
  current_schema_version: number | null;
  tables: { table: string; backup: number | null; current: number | null; difference: number }[];
  changed_tables: number;
  rows_only_in_current: number;
  warnings: string[];
  steps: string[];
}
