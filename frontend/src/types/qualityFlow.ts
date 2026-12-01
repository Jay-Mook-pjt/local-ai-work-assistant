// Role-based workspace PHASE 7: test run execution, retest queue, coverage (backend services/quality_flow.py).
import type { Attempt, Defect, Priority, ReqTestState, TestLevel, TestRun } from "@/types/quality";

export type ExecItem = {
  case: {
    id: string;
    tc_code: string;
    title: string;
    test_level: TestLevel;
    priority: Priority;
    status: "ACTIVE" | "DEPRECATED";
    deleted: boolean;
    precondition: string | null;
    steps: string[];
    expected: string;
    requirements: string[];
  };
  latest: Attempt;
  attempts: Attempt[];
  done: boolean;
};

export type ExecView = TestRun & {
  items: ExecItem[];
  project: { id: string; code: string; name: string } | null;
  progress: { total: number; done: number; rate: number | null };
  next_case_id: string | null;
  can: { record: boolean; defect: boolean; manage: boolean };
  closed_note: string | null;
};

export type RetestHint = "PASSED_AFTER" | "FAILED_AFTER" | "BLOCKED_AFTER" | "NOT_RETESTED" | "NO_CASE";

export type RetestItem = Defect & {
  project_code: string;
  waiting_days: number | null;
  hint: RetestHint;
  hint_label: string;
  retest: { result: "PASS" | "FAIL" | "BLOCKED"; result_label: string; at: string; run_id: string; run_name: string } | null;
  run_open: boolean;
  execute_href: string | null;
  can_decide: boolean;
};

export type CoverageRow = {
  id: string;
  req_code: string;
  title: string;
  status: string;
  priority: string;
  state: ReqTestState;
  state_label: string;
  cases: { id: string; tc_code: string; title: string; latest_result: string | null; latest_result_label: string; run_name: string | null }[];
};

export type Coverage = { counted: number; by_state: Record<ReqTestState, number>; coverage: number | null; pass_rate: number | null; rows: CoverageRow[]; note: string };
