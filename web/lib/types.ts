// Mirrors the API's JSON (concord/api/views.py). Amounts are paise and rates are basis points,
// always whole numbers.

export type Loop = "A" | "B";
export type RecordKind = "ledger" | "razorpay_txn" | "settlement" | "bank_credit";
export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

export interface RunSummary {
  run_id: string;
  label: string;
  recorded_at: string | null;
  records: number;
  accepted: number;
  exceptions: number;
  reviewed: number;
}

export interface FunnelStep {
  loop: Loop;
  stage: string;
  matches: number;
  records: number;
}

export interface LoopOverview {
  loop: Loop;
  records: number;
  records_matched: number;
  match_rate_bps: number;
  value_reconciled: number;
  value_at_risk: number;
  exceptions: number;
}

export interface RunOverview {
  run_id: string;
  label: string;
  recorded_at: string | null;
  matcher_version: string;
  code_version: string;
  record_counts: Record<string, number>;
  records: number;
  records_matched: number;
  match_rate_bps: number;
  value_reconciled: number;
  value_at_risk: number;
  accepted: number;
  exceptions: number;
  reviewed: number;
  gate_rejects: number;
  ingest_issues: string[];
  loops: [LoopOverview, LoopOverview];
  funnel: FunnelStep[];
  elapsed_ms: number | null;
  records_per_second: number | null;
  accuracy: {
    precision_bps: number;
    recall_bps: number;
    ceiling_bps: number;
    wrong_matches: number;
    exceptions_per_1000: number;
  } | null;
  accuracy_note: string;
  agent: {
    provider: string;
    model: string;
    clusters: number;
    asked_model: number;
    auto_resolved: number;
    gate_rejects: number;
    model_errors: number;
  } | null;
}

export interface RecordView {
  kind: RecordKind;
  id: string;
  amount: number;
  when: string;
  label: string;
  details: Record<string, Json>;
  match_id: string | null;
  exception_ids: string[];
}

export interface MatchView {
  id: string;
  loop: Loop;
  stage: string;
  rule: string;
  confidence_bps: number;
  delta: number;
  evidence: Record<string, Json>;
  journal_entries: Record<string, Json>[];
  members: RecordView[];
  arithmetic: {
    lines: { label: string; amount: number }[];
    difference: number;
    journal_total: number;
    unexplained: number;
  };
}

export interface ReviewView {
  decision: "accept" | "reject";
  reviewer: string;
  note: string;
  at: string;
  seq: number;
}

export interface ExceptionView {
  id: string;
  loop: Loop;
  category: string;
  status: string;
  amount_at_risk: number;
  diagnosis: string;
  records: RecordView[];
  proposal: MatchView | null;
  agent_trace_id: string | null;
  review: ReviewView | null;
}

export interface RecordDetail {
  record: RecordView;
  match: MatchView | null;
  exceptions: ExceptionView[];
}

export interface EventView {
  seq: number;
  ts: string;
  actor: string;
  action: string;
  summary: string;
  hash: string;
  prev_hash: string;
  payload: Record<string, Json>;
}

export interface AuditPage {
  run_id: string;
  total: number;
  offset: number;
  events: EventView[];
}

export interface VerifyResult {
  run_id: string;
  ok: boolean;
  events: number;
  problems: string[];
}
