// SI-G: traceability engine views. Mirrors backend/app/services/si/trace_view.py.
import type { ObjType, TraceObj } from "@/types/req";

export interface CellItem extends TraceObj {
  relation: string;
  relation_label: string;
}

export type MatrixCol = "source" | "design" | "development" | "test" | "change" | "related";

export interface TraceMatrix {
  rows: { id: string; req_code: string; title: string; status: string; priority: string; counted: boolean; cells: Record<MatrixCol, CellItem[]> }[];
  columns: { key: MatrixCol; label: string }[];
  test_available: boolean;
  summary: {
    requirements: number;
    counted: number;
    with_development: number;
    development_rate: number | null;
    with_design: number;
    design_rate: number | null;
    with_source: number;
    source_rate: number | null;
    with_test?: number;
    test_rate?: number | null;
    test_passed?: number;
    test_pass_rate?: number | null;
  };
  gaps: {
    no_development: { id: string; label: string; status: string }[];
    orphan_wbs: { id: string; label: string }[];
    orphan_design: { id: string; label: string }[];
  };
  note: string;
}

export interface GraphNode extends TraceObj {
  key: string;
  depth: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  relation: string;
  relation_label: string;
  origin: string;
  approval_status: "CONFIRMED" | "PROPOSED" | "REJECTED";
  link_id: string | null;
}

export interface TraceGraph {
  root: string;
  depth: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
}

export interface Proposal {
  id: string;
  source_type: ObjType;
  target_type: ObjType;
  relation_type: string;
  relation_label: string;
  confidence: number | null;
  origin: string;
  created_by: string;
  created_at: string;
  note: string | null;
  evidence_reference: Record<string, unknown> | null;
  source: TraceObj | null;
  target: TraceObj | null;
  valid: boolean;
}

export interface Integrity {
  checked: number;
  problems: { link_id: string; side: "source" | "target"; type: ObjType; id: string; problem: "MISSING" | "OTHER_PROJECT"; label: string; relation_label: string; type_label: string; other_label: string | null }[];
}
