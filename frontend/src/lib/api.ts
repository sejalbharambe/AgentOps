import { createClient } from "@supabase/supabase-js";

export const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL || "";
export const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || "";
export const supabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey);
export const supabase = supabaseConfigured ? createClient(supabaseUrl, supabaseAnonKey) : null;

export interface User { id: string; email: string; display_name?: string | null; created_at?: string; auth_mode?: string }
export interface Project { id: string; name: string; description?: string; created_at: string; agent_count?: number; execution_count?: number }
export interface Agent { id: string; project_id: string; name: string; description?: string; framework?: string; integration_type?: string; created_at: string; last_seen_at?: string | null; status: string; execution_count: number; latest_execution?: Execution | null; successful_executions?: number; failed_executions?: number; success_rate?: number | null; avg_duration_ms?: number | null; total_tokens?: number | null; estimated_cost?: number | null }
export interface Span { id: string; span_id: string; trace_id: string; parent_span_id?: string | null; parent_client_span_id?: string | null; client_span_id?: string | null; span_type: string; name: string; status: string; input?: string | null; output?: string | null; model?: string | null; prompt_tokens?: number | null; completion_tokens?: number | null; total_tokens?: number | null; estimated_cost?: number | null; error_message?: string | null; started_at: string; completed_at?: string | null; duration_ms?: number | null; metadata?: Record<string, unknown> | null; depth?: number }
export interface Trace { id: string; trace_id: string; project_id: string; agent_id?: string | null; agent_name?: string | null; execution_id?: string | null; client_trace_id?: string | null; name: string; status: string; started_at: string; completed_at?: string | null; duration_ms?: number | null; span_count?: number; llm_spans?: number; tool_spans?: number; failed_spans?: number; total_tokens?: number | null; estimated_cost?: number | null; spans?: Span[]; execution?: Execution | null }
export interface AlertRule { id: string; project_id: string; name: string; condition_type: string; threshold_value?: number | null; threshold_count?: number | null; agent_id?: string | null; severity: string; enabled: boolean; cooldown_minutes: number; email_enabled: boolean; created_at: string }
export interface AlertItem { id: string; project_id: string; rule_id: string; agent_id?: string | null; agent_name?: string | null; execution_id?: string | null; title: string; description?: string | null; severity: string; is_read: boolean; email_status: string; created_at: string }
export interface AgentStats { executions: number; successful_executions: number; failed_executions: number; success_rate: number | null; failure_rate?: number | null; avg_duration_ms: number | null; prompt_tokens?: number | null; completion_tokens?: number | null; total_tokens: number | null; estimated_cost: number | null }
export interface AgentAnalytics { agent: Agent; period: { from: string | null; to: string | null; days: number }; stats: AgentStats; series: Overview["series"]; models: { model: string; executions: number; tokens: number | null; estimated_cost: number | null }[]; recent_errors: Execution[]; recent_executions: Execution[] }
export interface Organization { id: string; name: string; is_personal: boolean; role: string; created_at: string; member_count?: number; project_count?: number }
export interface OrgMember { id: string; profile_id: string; email: string | null; display_name: string | null; role: string; created_at: string }
export interface Invitation { id: string; organization_id: string; email: string; role: string; status: string; expires_at: string | null; created_at: string; invitation_token?: string }
export interface SubscriptionInfo { organization: Organization; subscription: { plan: string; status: string; stripe_customer_configured: boolean; stripe_subscription_configured: boolean; current_period_start: string | null; current_period_end: string | null; cancel_at_period_end: boolean }; plan_limits: Record<string, number>; usage: { metrics: Record<string, { used: number; limit: number | null; remaining: number | null; at_or_over_limit: boolean; near_limit: boolean }>; tokens_reported: boolean; period_start: string; period_end: string }; billing_configured: boolean; checkout_available: Record<string, boolean>; manage_available: boolean }
export interface PlansInfo { billing_configured: boolean; webhook_configured: boolean; usage_policy: string; grace_percent: number; plans: Record<string, { limits: Record<string, number>; checkout_available: boolean }>; note: string }
export interface Execution {
  id: string; project_id: string; agent_id?: string | null; agent_name?: string | null; status: string;
  input?: string | null; output?: string | null; model?: string | null;
  prompt_tokens?: number | null; completion_tokens?: number | null; total_tokens?: number | null;
  estimated_cost?: number | null; error?: string | null; source?: string | null;
  started_at: string; completed_at?: string | null; duration_ms?: number | null;
  metadata?: Record<string, unknown> | null; events?: ExecEvent[]; agent?: Agent | null;
  trace_id?: string | null; client_trace_id?: string | null;
}
export interface ExecEvent { id: string; execution_id: string; event_type: string; name?: string | null; input?: string | null; output?: string | null; metadata?: Record<string, unknown> | null; timestamp: string; duration_ms?: number | null; status?: string | null }
export interface Overview {
  totals: { executions: number; success: number; failed: number; running: number; success_rate: number | null; avg_duration_ms: number | null; total_tokens: number | null; estimated_cost: number | null; cost_available: boolean; tokens_available?: boolean; connected_agents?: number; active_agents?: number; idle_agents?: number };
  series: { date: string; total: number; success: number; failed: number; avg_duration_ms: number | null; tokens: number | null; cost: number | null }[];
  agents: Agent[]; recent: Execution[]; recent_errors: Execution[]; recent_alerts?: AlertItem[]; project_count: number; agent_count: number; days?: number;
  period?: { from: string | null; to: string | null; days: number };
}
export interface ApiKeyInfo { id: string; project_id: string; name: string; key_prefix: string; created_at: string; last_used_at?: string | null; revoked_at?: string | null }

export interface InsightItem { id: string; project_id: string; agent_id?: string | null; agent_name?: string | null; category: string; severity: string; kind: string; title: string; summary: string; recommendation?: string | null; evidence: Record<string, unknown>; status: string; generated_at: string; dismissed_at?: string | null }
export interface AnomalyItem { id: string; project_id: string; agent_id?: string | null; agent_name?: string | null; detector: string; severity: string; title: string; explanation: string; metrics: Record<string, unknown>; window: { start: string | null; end: string | null; baseline_start: string | null; baseline_end: string | null }; status: string; detected_at: string }
export interface HealthFactor { name: string; weight: number; score: number | null; measured: Record<string, unknown> | null; note: string }
export interface AgentHealth { agent: Agent; health: { status: string; score: number | null; sample_size: number; window: { from: string | null; to: string | null }; factors: HealthFactor[]; method: string }; snapshots: { id: string; score: number | null; status: string; sample_size: number; created_at: string }[] }
export interface CostRec { type: string; agent_id?: string | null; agent_name?: string | null; title: string; detail: string; measured: Record<string, unknown>; potential_savings_usd?: number | null; savings_kind?: string | null }
export interface CostIntelligence { window: { from: string; to: string }; totals: { executions: number; priced_executions: number; unpriced_executions: number; estimated_cost: number | null; total_tokens: number | null; avg_cost_per_priced_execution: number | null; estimated_cost_spread_per_execution: number | null }; cost_available: boolean; per_agent: { agent_id?: string | null; agent_name: string; executions: number; priced_executions: number; tokens: number | null; estimated_cost: number | null; avg_cost_per_priced_execution: number | null; failed_estimated_cost: number | null; failed_priced_executions: number }[]; per_model: { model: string; executions: number; total_tokens: number; estimated_cost: number; avg_cost_per_execution: number }[]; llm_operations: { agent_name: string; model: string; operation: string; calls: number; tokens: number | null; estimated_cost: number | null; avg_cost_per_call: number | null }[]; expensive_traces: { trace_id: string; execution_id?: string | null; agent_name: string; name: string; estimated_cost: number; tokens: number | null; duration_ms?: number | null; started_at: string }[]; expensive_spans: { span_id: string; trace_id: string; name: string; span_type: string; model?: string | null; estimated_cost: number; tokens: number | null; duration_ms?: number | null; agent_name: string }[]; series: { date: string; executions: number; estimated_cost: number | null; tokens: number | null }[]; recommendations: CostRec[]; note: string }
export interface PerfIntelligence { window: { from: string; to: string }; operations: { span_type: string; name: string; calls: number; failed: number; failure_rate: number | null; avg_duration_ms: number; p95_duration_ms: number; share_of_span_time: number | null; example_trace_id?: string | null }[]; llm_by_model: { model: string; calls: number; failed: number; avg_duration_ms: number; p95_duration_ms: number }[]; tool_summary: { tool_spans: number; share_of_span_time: number | null; failed_tool_spans: number; top_failing_tools: { tool: string; failures: number }[] }; slowest_traces: { trace_id: string; execution_id?: string | null; agent_name: string; name: string; status: string; duration_ms: number; started_at: string }[]; comparison: { current: { avg_duration_ms: number | null; p95_duration_ms: number | null; n: number }; previous: { avg_duration_ms: number | null; p95_duration_ms: number | null; n: number }; available: boolean; note?: string | null }; failure_hotspots: PerfIntelligence["operations"]; recommendations: { type: string; title: string; detail: string; measured: Record<string, unknown>; example_trace_id?: string | null }[]; note: string }
export interface TrendsData { window: { from: string; to: string }; granularity: string; series: { bucket: string; total: number; success: number; failed: number; avg_duration_ms: number | null; tokens: number | null; cost: number | null }[]; totals: Record<string, unknown>; comparison: Record<string, { current: number | null; previous: number | null; delta_pct: number | null; available: boolean; reason?: string | null }>; health_trend?: { created_at: string; score: number | null; status: string }[]; health_trend_note?: string; anomaly_history?: { id: string; detector: string; severity: string; title: string; status: string; detected_at: string }[]; note: string }

const TOKEN_KEY = "agentops_token";
export function getToken(): string | null { return typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY); }
export function setToken(t: string | null) { if (typeof window !== "undefined") { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } }

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let token = getToken();
  if (supabaseConfigured && supabase) {
    const { data } = await supabase.auth.getSession();
    token = data.session?.access_token || token;
  }
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init.headers || {}) },
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try { const j = await res.json(); msg = j.detail || msg; } catch { /* keep default */ }
    throw new Error(typeof msg === "string" ? msg : "Request failed. Please try again.");
  }
  return res.json() as Promise<T>;
}

export const fmtDuration = (ms?: number | null) => ms == null ? "—" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`;
export const fmtCost = (v?: number | null) => v == null ? "Unavailable" : `$${v < 0.01 && v > 0 ? v.toFixed(6) : v.toFixed(4)}`;
export const fmtDate = (s?: string | null) => s ? new Date(s).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
export const fmtNum = (v?: number | null) => v == null ? "Unavailable" : v.toLocaleString();
export const truncate = (s?: string | null, n = 72) => !s ? "—" : s.length > n ? s.slice(0, n) + "…" : s;
export function statusTone(s: string): "green" | "red" | "amber" | "zinc" { return s === "success" ? "green" : s === "failed" ? "red" : s === "running" ? "amber" : "zinc"; }
export function agentTone(s: string): "green" | "amber" | "zinc" { return s === "active" ? "green" : s === "idle" ? "amber" : "zinc"; }
