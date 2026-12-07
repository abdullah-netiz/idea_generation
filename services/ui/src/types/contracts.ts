export type VerdictLabel = "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";
export type StabilityLabel = "STABLE" | "BORDERLINE";

export interface StudentProfile {
  user_id: string;
  skills: string[];
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: "laptop" | "free_gpu" | "paid";
  goal: "startup" | "portfolio" | "course_project";
  interests: string[];
  profile_version?: number;
}

export interface DimensionScore {
  dimension: string;
  score: number | null;
  confidence: number;
  evidence_ids: string[];
  features: Record<string, number>;
  reason: string;
  rubric_version: string;
  model: string;
  abstained: boolean;
  estimated_hours?: number | null;
  risk_blocker?: string | null;
  duplicate_of?: string | null;
}

export interface GateResult {
  evidence: "pass" | "fail";
  feasibility: "pass" | "fail" | "skipped";
  risk: "pass" | "fail" | "skipped";
  duplicate: "pass" | "fail" | "skipped";
  detail: Record<string, string>;
}

export interface WhatIfChange {
  change: string;
  dimension: string | null;
  delta: number | null;
  new_score: number | null;
  new_verdict: VerdictLabel;
  stable: boolean;
}

export interface Verdict {
  idea_id: string;
  version: number;
  run_id: string;
  verdict: VerdictLabel;
  stability: StabilityLabel | null;
  score: number | null;
  confidence: number;
  gates: GateResult;
  weights: Record<string, number>;
  thresholds: Record<string, number>;
  scores: DimensionScore[];
  weakest_dimension: string | null;
  reasons: string[];
  flips: string[];
  what_would_make_go: WhatIfChange[];
  sensitivity: Record<string, number>;
  versions: Record<string, string>;
  n_sources: number;
  n_platforms: number;
  cache_hit?: boolean;
}

export interface RunEvent {
  run_id: string;
  seq: number;
  type:
    | "agent_started"
    | "agent_finished"
    | "tool_call"
    | "llm_call"
    | "question"
    | "approval_required"
    | "budget"
    | "partial_result"
    | "result"
    | "error";
  agent?: string | null;
  message: string;
  data: Record<string, unknown>;
  spend_usd: number;
  ts: string;
}

export interface ClarifyQuestion {
  field: string;
  question: string;
  options: string[];
}

export interface PendingApproval {
  action: string;
  estimate_usd: number;
  spent_usd: number;
  limit_usd: number;
}

export interface RunStatusResponse {
  run_id: string;
  kind: string;
  state: string;
  status: "running" | "waiting_user" | "done" | "failed" | "stopped";
  questions?: ClarifyQuestion[];
  pending_approval?: PendingApproval | null;
  result?: unknown;
  error?: string | null;
}

export interface Idea {
  id: string;
  user_id: string;
  title: string;
  source: "own" | "generated";
}

export interface CompareSide {
  idea: Idea;
  version: { version: number; text: string } | null;
  verdict: Verdict | null;
  scores: Record<string, number | null>;
}

export interface CompareOut {
  a: CompareSide;
  b: CompareSide;
  dimensions: string[];
}
