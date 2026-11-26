// SI-I: test cases, runs, results, defects, quality view. Mirrors backend/app/api/si_quality.py.
import type { HistoryRow, LinksOf, Move } from "@/types/req";

export type TestLevel = "UNIT" | "INTEGRATION" | "SYSTEM" | "UAT";
export type TestResultValue = "PASS" | "FAIL" | "BLOCKED" | "NOT_RUN";
export type RunStatus = "PLANNED" | "IN_PROGRESS" | "DONE";
export type Severity = "CRITICAL" | "MAJOR" | "MINOR" | "TRIVIAL";
export type DefectStatus = "NEW" | "OPEN" | "IN_PROGRESS" | "RESOLVED" | "VERIFIED" | "CLOSED" | "REOPENED" | "REJECTED";
export type ReqTestState = "PASS" | "FAIL" | "BLOCKED" | "NOT_RUN" | "NO_TEST";
export type Priority = "HIGH" | "MEDIUM" | "LOW";

export interface TestCase {
  id: string;
  project_id: string;
  tc_no: number;
  tc_code: string;
  title: string;
  precondition: string | null;
  steps: string[];
  expected: string;
  test_level: TestLevel;
  test_level_label: string;
  priority: Priority;
  owner_user_id: string | null;
  owner_name: string | null;
  owner: string | null;
  status: "ACTIVE" | "DEPRECATED";
  created_at: string;
  updated_at: string;
  latest_result: Exclude<TestResultValue, "NOT_RUN"> | null;
  latest_result_label: string;
  latest_at: string | null;
  latest_run: string | null;
  requirements: { id: string; req_code: string; title: string }[];
}

export interface ResultRow {
  id: string;
  test_run_id: string;
  run_name: string | null;
  test_case_id: string;
  attempt: number;
  result: TestResultValue;
  result_label: string;
  executed_by: string | null;
  executed_at: string | null;
  note: string | null;
  evidence_document_id: string | null;
}

export interface TestCaseDetail extends TestCase {
  executions: ResultRow[];
  links: LinksOf | null;
  history: HistoryRow[];
  can: { edit: boolean; delete: boolean };
}

export type RunCounts = Record<TestResultValue, number> & { total: number };

export interface TestRun {
  id: string;
  project_id: string;
  name: string;
  test_level: TestLevel;
  test_level_label: string;
  planned_start: string | null;
  planned_end: string | null;
  status: RunStatus;
  status_label: string;
  owner_user_id: string | null;
  owner_name: string | null;
  owner: string | null;
  counts: RunCounts;
  executed_rate: number | null;
  pass_rate: number | null;
  created_at: string;
}

export interface DefectRef {
  id: string;
  df_code: string;
  title: string;
  status: DefectStatus;
  status_label: string;
  severity: Severity;
}

export interface Attempt extends ResultRow {
  evidence_filename: string | null;
  defects: DefectRef[];
}

export interface RunItem {
  case: { id: string; tc_code: string; title: string; test_level: TestLevel; priority: Priority; status: "ACTIVE" | "DEPRECATED"; deleted: boolean };
  latest: Attempt;
  attempts: Attempt[];
}

export interface TestRunDetail extends TestRun {
  items: RunItem[];
  can: { edit: boolean; record: boolean; delete: boolean; transitions: RunStatus[] };
  history: HistoryRow[];
}

export interface FoundIn {
  result_id: string;
  test_case_id: string;
  tc_code: string;
  case_title: string;
  run_id: string;
  run_name: string;
  attempt: number;
  result: TestResultValue;
}

export interface Defect {
  id: string;
  project_id: string;
  df_no: number;
  df_code: string;
  title: string;
  description: string;
  steps_to_reproduce: string | null;
  severity: Severity;
  severity_label: string;
  priority: Priority;
  status: DefectStatus;
  status_label: string;
  open: boolean;
  assignee_user_id: string | null;
  assignee_name: string | null;
  assignee: string | null;
  found_in_result_id: string | null;
  found_in: FoundIn | null;
  resolution: string | null;
  resolved_at: string | null;
  reopen_count: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface DefectDetail extends Defect {
  transitions: Move[];
  links: LinksOf | null;
  history: HistoryRow[];
  can: { edit: boolean; delete: boolean };
}

export interface ReqTestRow {
  id: string;
  req_code: string;
  title: string;
  status: string;
  state: ReqTestState;
  state_label: string;
  cases: { id: string; tc_code: string; title: string; latest_result: TestResultValue | null; latest_result_label: string; run_name: string | null }[];
}

export interface QualitySummary {
  requirements: { total: number; counted: number; with_test: number; coverage: number | null; passed: number; pass_rate: number | null; by_state: Record<ReqTestState, number> };
  unverified: ReqTestRow[];
  regressions: ReqTestRow[];
  ready_to_verify: ReqTestRow[];
  cases: { active: number; by_latest: { PASS: number; FAIL: number; BLOCKED: number; NONE: number } };
  runs: TestRun[];
  defects: {
    total: number;
    open: number;
    open_by_severity: Record<Severity, number>;
    by_status: Record<DefectStatus, number>;
    reopened: Defect[];
    critical_open: Defect[];
  };
  repeated_fail_cases: { id: string; tc_code: string; title: string; fail_count: number; latest_result: TestResultValue | null }[];
  note: string;
}

export interface QualityRow {
  id: string;
  name: string;
  project_code: string;
  status: string;
  coverage: number | null;
  pass_rate: number | null;
  counted: number;
  open_defects: number;
  critical_open: number;
  cases: number;
}

export interface Verification {
  state: ReqTestState;
  state_label: string;
  passed: boolean;
  cases: ReqTestRow["cases"];
}
