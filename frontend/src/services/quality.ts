import { request } from "@/services/api";
import type { Defect, DefectDetail, DefectStatus, QualityRow, QualitySummary, ResultRow, RunStatus, Severity, TestCase, TestCaseDetail, TestRun, TestRunDetail } from "@/types/quality";

const enc = encodeURIComponent;
const qs = (o: Record<string, string | undefined>) => {
  const p = new URLSearchParams(Object.entries(o).filter(([, v]) => v) as [string, string][]).toString();
  return p ? `?${p}` : "";
};

export const getQuality = (pid: string) => request<QualitySummary>(`/api/projects/${enc(pid)}/quality`);
export const listQuality = () => request<QualityRow[]>("/api/quality");

export const listCases = (pid: string, q?: string) => request<TestCase[]>(`/api/projects/${enc(pid)}/test-cases${qs({ q })}`);
export const getCase = (id: string) => request<TestCaseDetail>(`/api/test-cases/${enc(id)}`);
export const createCase = (pid: string, body: Record<string, unknown> & { title: string; requirement_ids?: string[] }) =>
  request<TestCase>(`/api/projects/${enc(pid)}/test-cases`, { method: "POST", json: body });
export const updateCase = (id: string, body: Record<string, unknown>) => request<TestCase>(`/api/test-cases/${enc(id)}`, { method: "PATCH", json: body });
export const deleteCase = (id: string) => request<void>(`/api/test-cases/${enc(id)}`, { method: "DELETE" });

export const listRuns = (pid: string) => request<TestRun[]>(`/api/projects/${enc(pid)}/test-runs`);
export const getRun = (id: string) => request<TestRunDetail>(`/api/test-runs/${enc(id)}`);
export const createRun = (pid: string, body: Record<string, unknown> & { name: string; case_ids?: string[] }) =>
  request<TestRunDetail>(`/api/projects/${enc(pid)}/test-runs`, { method: "POST", json: body });
export const updateRun = (id: string, body: Record<string, unknown>) => request<TestRunDetail>(`/api/test-runs/${enc(id)}`, { method: "PATCH", json: body });
export const deleteRun = (id: string) => request<void>(`/api/test-runs/${enc(id)}`, { method: "DELETE" });
export const addRunCases = (id: string, caseIds: string[]) => request<TestRunDetail>(`/api/test-runs/${enc(id)}/cases`, { method: "POST", json: { case_ids: caseIds } });
export const removeRunCase = (id: string, caseId: string) => request<TestRunDetail>(`/api/test-runs/${enc(id)}/cases/${enc(caseId)}`, { method: "DELETE" });
export const moveRun = (id: string, to: RunStatus) => request<TestRunDetail>(`/api/test-runs/${enc(id)}/transition`, { method: "POST", json: { to } });
export const recordResult = (id: string, body: { test_case_id: string; result: "PASS" | "FAIL" | "BLOCKED"; note?: string | null; evidence_document_id?: string | null }) =>
  request<TestRunDetail & { recorded: ResultRow }>(`/api/test-runs/${enc(id)}/results`, { method: "POST", json: body });

export const listDefects = (pid: string | null, f: { status?: DefectStatus | ""; severity?: Severity | ""; open_only?: boolean; q?: string } = {}) =>
  request<Defect[]>(
    `${pid ? `/api/projects/${enc(pid)}` : "/api"}/defects${qs({ status: f.status || undefined, severity: f.severity || undefined, open_only: f.open_only ? "true" : undefined, q: f.q || undefined })}`,
  );
export const getDefect = (id: string) => request<DefectDetail>(`/api/defects/${enc(id)}`);
export const createDefect = (pid: string, body: Record<string, unknown> & { title: string; found_in_result_id?: string | null }) =>
  request<Defect>(`/api/projects/${enc(pid)}/defects`, { method: "POST", json: body });
export const updateDefect = (id: string, body: Record<string, unknown>) => request<Defect>(`/api/defects/${enc(id)}`, { method: "PATCH", json: body });
export const deleteDefect = (id: string) => request<void>(`/api/defects/${enc(id)}`, { method: "DELETE" });
export const moveDefect = (id: string, to: DefectStatus, note?: string) => request<Defect>(`/api/defects/${enc(id)}/transition`, { method: "POST", json: { to, note: note || null } });
