"""Phase 5 deterministic intelligence: statistics, anomaly detectors,
insight generation, and agent health scoring.

Everything here is grounded in measured telemetry: detectors compare a
recent window against an equal-length preceding baseline window and only
fire when sample sizes are large enough for the comparison to mean
something. No LLM is involved — AI explanations (optional, off by default)
live in app/ai_explain.py and can never create or modify these findings.

Terminology used in payloads:
- "measured": counted directly from stored rows.
- "estimate": derived from list pricing (estimated_cost) — estimates only.
- A finding's metrics always carry the sample sizes behind them.
"""
import math
import re
import statistics as _stats
from collections import Counter, defaultdict

from .config import (
    ANOMALY_MIN_SAMPLES, ANOMALY_MIN_METRIC_SAMPLES,
    ANOMALY_RELATIVE_THRESHOLD, ANOMALY_Z_THRESHOLD, HEALTH_MIN_EXECUTIONS,
)

# ---------------------------------------------------------------- helpers
def total_tokens(e):
    if e is None: return None
    pt, ct = getattr(e, "prompt_tokens", None), getattr(e, "completion_tokens", None)
    return (pt or 0) + (ct or 0) if (pt is not None or ct is not None) else None

def _mean(xs):
    return sum(xs) / len(xs) if xs else None

def _pstdev(xs):
    return _stats.pstdev(xs) if len(xs) > 1 else 0.0

def percentile(xs, pct):
    """Linear-interpolation percentile (same method as numpy's default)."""
    if not xs: return None
    s = sorted(xs)
    if len(s) == 1: return s[0]
    rank = (pct / 100) * (len(s) - 1)
    lo = math.floor(rank); hi = math.ceil(rank)
    if lo == hi: return s[int(rank)]
    return s[lo] + (s[hi] - s[lo]) * (rank - lo)

def _rel_change(cur, base):
    if cur is None or base is None or base == 0: return None
    return (cur - base) / base

def _is_shift(cur_mean, base_values, min_rel):
    """True when cur_mean exceeds the baseline mean by more than
    Z baseline standard deviations AND by at least min_rel relatively.
    With zero baseline variance, require a >=50% relative jump instead."""
    if cur_mean is None or not base_values: return False
    base_mean = _mean(base_values)
    if base_mean is None or base_mean <= 0: return False
    rel = (cur_mean - base_mean) / base_mean
    sd = _pstdev(base_values)
    if sd == 0:
        return rel >= max(min_rel, 0.5)
    return (cur_mean - base_mean) > ANOMALY_Z_THRESHOLD * sd and rel >= min_rel

def _severity_by_rel(rel, low=0.5, high=1.0):
    if rel is None: return "low"
    if rel >= high: return "high"
    if rel >= low: return "medium"
    return "low"

def execution_window_stats(rows):
    durations = [r.duration_ms for r in rows if r.duration_ms is not None]
    toks = [total_tokens(r) for r in rows if total_tokens(r) is not None]
    costs = [r.estimated_cost for r in rows if r.estimated_cost is not None]
    failed = sum(1 for r in rows if r.status == "failed")
    return {
        "count": len(rows), "failed": failed,
        "failure_rate": round(failed / len(rows), 4) if rows else None,
        "avg_duration_ms": _mean(durations), "durations_n": len(durations),
        "avg_tokens": _mean(toks), "tokens_n": len(toks),
        "avg_cost": _mean(costs), "costs_n": len(costs),
        "durations": durations, "toks": toks, "costs": costs,
    }

def _normalize_error(text):
    if not text: return "(no error message)"
    s = re.sub(r"\s+", " ", str(text).strip().lower())
    s = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27,}", "<id>", s)
    s = re.sub(r"\d+", "<n>", s)
    return s[:160]

# ---------------------------------------------------------------- detectors
def detect_anomalies(cur_execs, base_execs, cur_spans, base_spans, agent_name):
    """Return (findings, insufficient) where findings are dicts ready to
    persist and insufficient lists detector names skipped for lack of data."""
    findings, insufficient = [], []
    cur = execution_window_stats(cur_execs)
    base = execution_window_stats(base_execs)
    enough = cur["count"] >= ANOMALY_MIN_SAMPLES and base["count"] >= ANOMALY_MIN_SAMPLES

    # 1) failure-rate spike -------------------------------------------------
    if enough:
        fc, fb = cur["failure_rate"] or 0, base["failure_rate"] or 0
        delta = fc - fb
        ratio_ok = fc >= 1.5 * fb if fb > 0 else fc >= 0.20
        if delta >= 0.15 and ratio_ok and cur["failed"] >= 3:
            sev = "high" if (delta >= 0.35 or fc >= 0.5) else "medium" if delta >= 0.25 else "low"
            findings.append({
                "detector": "failure_rate", "severity": sev,
                "title": f"Failure rate increased for {agent_name}",
                "explanation": (f"{fc*100:.1f}% of executions failed in the recent window "
                                f"({cur['failed']}/{cur['count']}), compared with {fb*100:.1f}% "
                                f"({base['failed']}/{base['count']}) in the preceding baseline window."),
                "metrics": {"current_failure_rate": fc, "baseline_failure_rate": fb,
                            "current_failed": cur["failed"], "current_count": cur["count"],
                            "baseline_failed": base["failed"], "baseline_count": base["count"],
                            "delta_pp": round(delta * 100, 1)},
            })
    else:
        insufficient.append("failure_rate")

    # 2-4) duration / tokens / cost shifts ----------------------------------
    metric_specs = [
        ("duration", "avg_duration_ms", "durations", "durations_n", "ms",
         "Average execution duration increased"),
        ("tokens", "avg_tokens", "toks", "tokens_n", "tokens",
         "Average token usage per execution increased"),
        ("cost", "avg_cost", "costs", "costs_n", "USD (estimated)",
         "Average estimated cost per execution increased"),
    ]
    for detector, key, listkey, nkey, unit, label in metric_specs:
        if not (enough and cur[nkey] >= ANOMALY_MIN_METRIC_SAMPLES and base[nkey] >= ANOMALY_MIN_METRIC_SAMPLES):
            insufficient.append(detector)
            continue
        if _is_shift(cur[key], base[listkey], ANOMALY_RELATIVE_THRESHOLD):
            rel = _rel_change(cur[key], base[key])
            findings.append({
                "detector": detector, "severity": _severity_by_rel(rel),
                "title": f"{label} for {agent_name}",
                "explanation": (f"Recent average is {cur[key]:,.4g} {unit} vs a baseline "
                                f"average of {base[key]:,.4g} {unit} "
                                f"({rel*100:+.0f}%), based on {cur[nkey]} recent and "
                                f"{base[nkey]} baseline samples."),
                "metrics": {"current_avg": cur[key], "baseline_avg": base[key],
                            "relative_change": rel, "current_n": cur[nkey], "baseline_n": base[nkey],
                            "unit": unit},
            })

    # 5) volume drop ---------------------------------------------------------
    if enough and base["count"] > 0:
        drop = 1 - cur["count"] / base["count"]
        if drop >= 0.40:
            sev = "high" if drop >= 0.70 else "medium" if drop >= 0.55 else "low"
            findings.append({
                "detector": "volume_drop", "severity": sev,
                "title": f"Execution volume dropped for {agent_name}",
                "explanation": (f"{cur['count']} executions in the recent window vs "
                                f"{base['count']} in the equal-length baseline "
                                f"({drop*100:.0f}% fewer)."),
                "metrics": {"current_count": cur["count"], "baseline_count": base["count"],
                            "drop_ratio": round(drop, 4)},
            })
    elif not enough:
        insufficient.append("volume_drop")

    # 6) tool-call failures ---------------------------------------------------
    def tool_stats(spans):
        tools = [s for s in spans if (s.span_type or "").lower() == "tool"]
        failed_tools = [s for s in tools if s.status == "failed"]
        return tools, failed_tools
    cur_tools, cur_tools_failed = tool_stats(cur_spans)
    base_tools, base_tools_failed = tool_stats(base_spans)
    if enough and len(cur_tools) >= ANOMALY_MIN_METRIC_SAMPLES and len(base_tools) >= ANOMALY_MIN_METRIC_SAMPLES:
        fr_c = len(cur_tools_failed) / len(cur_tools)
        fr_b = len(base_tools_failed) / len(base_tools)
        if fr_c - fr_b >= 0.20 and len(cur_tools_failed) >= 3:
            sev = "high" if fr_c - fr_b >= 0.40 else "medium" if fr_c - fr_b >= 0.30 else "low"
            by_tool = Counter(s.name for s in cur_tools_failed)
            top_tool, top_n = by_tool.most_common(1)[0]
            findings.append({
                "detector": "tool_failures", "severity": sev,
                "title": f"Tool-call failures increased for {agent_name}",
                "explanation": (f"{fr_c*100:.1f}% of tool spans failed recently "
                                f"({len(cur_tools_failed)}/{len(cur_tools)}) vs {fr_b*100:.1f}% "
                                f"({len(base_tools_failed)}/{len(base_tools)}) at baseline. "
                                f"Most failures: '{top_tool}' ({top_n})."),
                "metrics": {"current_tool_failure_rate": round(fr_c, 4),
                            "baseline_tool_failure_rate": round(fr_b, 4),
                            "current_tool_spans": len(cur_tools), "baseline_tool_spans": len(base_tools),
                            "top_failing_tool": top_tool, "top_failing_tool_count": top_n},
            })
    else:
        insufficient.append("tool_failures")

    # 7) repeated errors (current window concentration) ----------------------
    failed_errors = [_normalize_error(r.error) for r in cur_execs if r.status == "failed"]
    if failed_errors:
        top_err, top_n = Counter(failed_errors).most_common(1)[0]
        share = top_n / len(failed_errors)
        if top_n >= 5 and share >= 0.40:
            sev = "high" if share >= 0.7 and top_n >= 10 else "medium"
            findings.append({
                "detector": "repeated_errors", "severity": sev,
                "title": f"Repeated error pattern for {agent_name}",
                "explanation": (f"The same error occurred {top_n} times in the recent window "
                                f"({share*100:.0f}% of {len(failed_errors)} failures): \"{top_err[:120]}\""),
                "metrics": {"error": top_err, "occurrences": top_n,
                            "failed_total": len(failed_errors), "share": round(share, 4)},
                "_dedupe_suffix": f"err:{abs(hash(top_err)) % 10**8}",
            })

    # 8) model usage pattern change -------------------------------------------
    def model_counts(rows):
        return Counter(r.model for r in rows if r.model)
    cm, bm = model_counts(cur_execs), model_counts(base_execs)
    cur_n = sum(cm.values()); base_n = sum(bm.values())
    if enough and cur_n >= ANOMALY_MIN_METRIC_SAMPLES:
        cur_top_model, cur_top_n = cm.most_common(1)[0]
        cur_share = cur_top_n / cur_n
        base_top_model = bm.most_common(1)[0][0] if bm else None
        new_model = cur_top_model if (bm.get(cur_top_model, 0) == 0 and cur_share >= 0.30) else None
        dominant_changed = base_top_model and cur_top_model != base_top_model and cur_share >= 0.50
        if new_model or dominant_changed:
            findings.append({
                "detector": "model_shift", "severity": "medium",
                "title": f"Model usage pattern changed for {agent_name}",
                "explanation": (f"'{cur_top_model}' now accounts for {cur_share*100:.0f}% of modelled "
                                f"executions ({cur_top_n}/{cur_n})"
                                + (f", and was not used in the baseline window." if new_model
                                   else f"; the baseline's most-used model was '{base_top_model}'.")),
                "metrics": {"current_dominant_model": cur_top_model, "current_share": round(cur_share, 4),
                            "baseline_dominant_model": base_top_model, "new_model": bool(new_model),
                            "current_n": cur_n},
            })
    else:
        insufficient.append("model_shift")

    return findings, insufficient

# ---------------------------------------------------------------- insights
def build_insights(cur_execs, base_execs, cur_spans, agent_name):
    """Deterministic insights from measured telemetry. Each insight carries
    kind='measured' (direct counts) or 'estimate' (pricing-derived), its
    evidence numbers, and a dedupe suffix stable within a window."""
    insights = []
    cur = execution_window_stats(cur_execs)
    base = execution_window_stats(base_execs)
    enough = cur["count"] >= ANOMALY_MIN_SAMPLES and base["count"] >= ANOMALY_MIN_SAMPLES

    # Failure trend / absolute failure level
    if enough and cur["failed"] >= 3:
        fc, fb = cur["failure_rate"] or 0, base["failure_rate"] or 0
        if fc - fb >= 0.15:
            insights.append({
                "category": "failures", "kind": "measured",
                "severity": "high" if fc - fb >= 0.35 else "medium",
                "title": f"Execution failures increased for {agent_name}",
                "summary": (f"Execution failures increased compared with the previous period: "
                            f"{fc*100:.1f}% of recent executions failed ({cur['failed']}/{cur['count']}) "
                            f"vs {fb*100:.1f}% ({base['failed']}/{base['count']}) in the baseline window."),
                "recommendation": "Open the failed executions to check whether one error, tool, or input pattern dominates.",
                "evidence": {"current_failure_rate": fc, "baseline_failure_rate": fb,
                             "failed": cur["failed"], "count": cur["count"]},
                "_dedupe_suffix": "failure_trend",
            })
    if cur["count"] >= ANOMALY_MIN_SAMPLES:
        fc = cur["failure_rate"] or 0
        failed_costs = [r.estimated_cost for r in cur_execs if r.status == "failed" and r.estimated_cost is not None]
        all_costs = [r.estimated_cost for r in cur_execs if r.estimated_cost is not None]
        if failed_costs and all_costs:
            failed_cost = sum(failed_costs); total_cost = sum(all_costs)
            if total_cost > 0 and failed_cost / total_cost >= 0.20 and len(failed_costs) >= 3:
                insights.append({
                    "category": "cost", "kind": "estimate",
                    "severity": "medium" if failed_cost / total_cost < 0.5 else "high",
                    "title": f"Failed executions are consuming budget for {agent_name}",
                    "summary": (f"Failed executions account for an estimated ${failed_cost:,.4f} of the "
                                f"${total_cost:,.4f} total estimated cost in the recent window "
                                f"({failed_cost/total_cost*100:.0f}%, {len(failed_costs)} priced failures). "
                                f"This is measured spend on failures, not a guaranteed saving."),
                    "recommendation": "Prioritise the dominant failure cause; retries are spending the same tokens/cost repeatedly.",
                    "evidence": {"failed_estimated_cost_usd": round(failed_cost, 6),
                                 "total_estimated_cost_usd": round(total_cost, 6),
                                 "failed_priced_executions": len(failed_costs)},
                    "_dedupe_suffix": "failed_cost",
                })

    # Latency vs historical average
    if enough and cur["durations_n"] >= ANOMALY_MIN_METRIC_SAMPLES and base["durations_n"] >= ANOMALY_MIN_METRIC_SAMPLES:
        if _is_shift(cur["avg_duration_ms"], base["durations"], ANOMALY_RELATIVE_THRESHOLD):
            rel = _rel_change(cur["avg_duration_ms"], base["avg_duration_ms"])
            insights.append({
                "category": "latency", "kind": "measured",
                "severity": _severity_by_rel(rel),
                "title": f"{agent_name} is taking longer than its historical average",
                "summary": (f"Average execution duration is {cur['avg_duration_ms']:,.0f} ms vs "
                            f"{base['avg_duration_ms']:,.0f} ms in the baseline window ({rel*100:+.0f}%)."),
                "recommendation": "Check the slowest spans in recent traces — performance intelligence lists the operations driving the increase.",
                "evidence": {"current_avg_duration_ms": cur["avg_duration_ms"],
                             "baseline_avg_duration_ms": base["avg_duration_ms"],
                             "relative_change": rel, "current_n": cur["durations_n"], "baseline_n": base["durations_n"]},
                "_dedupe_suffix": "duration_trend",
            })
    # Slowest operation share (current window, measured)
    dur_spans = [s for s in cur_spans if s.duration_ms is not None]
    if len(dur_spans) >= ANOMALY_MIN_METRIC_SAMPLES:
        by_op = defaultdict(list)
        for s in dur_spans: by_op[(s.span_type or "custom", s.name)] += [s.duration_ms]
        total_time = sum(s.duration_ms for s in dur_spans)
        if total_time > 0:
            (stype, name), times = max(by_op.items(), key=lambda kv: sum(kv[1]))
            share = sum(times) / total_time
            if share >= 0.40 and len(times) >= 3:
                insights.append({
                    "category": "latency", "kind": "measured", "severity": "medium",
                    "title": f"One operation dominates {agent_name}'s execution time",
                    "summary": (f"'{name}' ({stype}) accounts for {share*100:.0f}% of recorded span time "
                                f"in the recent window ({len(times)} calls, avg {sum(times)/len(times):,.0f} ms)."),
                    "recommendation": "Profile this operation first when optimising latency.",
                    "evidence": {"operation": name, "span_type": stype, "time_share": round(share, 4),
                                 "calls": len(times), "avg_duration_ms": sum(times) / len(times)},
                    "_dedupe_suffix": f"slow_op:{name}",
                })

    # Failures concentrated on one tool
    failed_tool_spans = [s for s in cur_spans if (s.span_type or "").lower() == "tool" and s.status == "failed"]
    if len(failed_tool_spans) >= 3:
        by_tool = Counter(s.name for s in failed_tool_spans)
        top_tool, top_n = by_tool.most_common(1)[0]
        share = top_n / len(failed_tool_spans)
        if share >= 0.50:
            insights.append({
                "category": "tools", "kind": "measured", "severity": "medium",
                "title": f"Most tool failures come from '{top_tool}'",
                "summary": (f"{top_n} of {len(failed_tool_spans)} failed tool spans ({share*100:.0f}%) are "
                            f"from '{top_tool}' in the recent window."),
                "recommendation": "Inspect recent failing spans of this tool for a common error or input pattern.",
                "evidence": {"tool": top_tool, "failed_tool_spans": len(failed_tool_spans),
                             "top_tool_failures": top_n, "share": round(share, 4)},
                "_dedupe_suffix": f"tool_fail:{top_tool}",
            })

    # Model token concentration
    tok_by_model = Counter()
    tok_total = 0
    for r in cur_execs:
        t = total_tokens(r)
        if t is not None and r.model:
            tok_by_model[r.model] += t; tok_total += t
    if tok_total > 0 and tok_by_model:
        top_model, top_tok = tok_by_model.most_common(1)[0]
        share = top_tok / tok_total
        if share >= 0.50:
            insights.append({
                "category": "models", "kind": "measured", "severity": "low",
                "title": f"One model dominates {agent_name}'s token usage",
                "summary": (f"'{top_model}' accounts for {share*100:.0f}% of reported tokens "
                            f"({top_tok:,}/{tok_total:,}) in the recent window. This is a usage "
                            f"concentration fact, not a quality judgement."),
                "recommendation": None,
                "evidence": {"model": top_model, "token_share": round(share, 4),
                             "model_tokens": top_tok, "total_tokens": tok_total},
                "_dedupe_suffix": f"model_tokens:{top_model}",
            })

    # Cost per execution trend (estimate, pricing-derived)
    if enough and cur["costs_n"] >= ANOMALY_MIN_METRIC_SAMPLES and base["costs_n"] >= ANOMALY_MIN_METRIC_SAMPLES:
        if _is_shift(cur["avg_cost"], base["costs"], ANOMALY_RELATIVE_THRESHOLD):
            rel = _rel_change(cur["avg_cost"], base["avg_cost"])
            insights.append({
                "category": "cost", "kind": "estimate",
                "severity": _severity_by_rel(rel),
                "title": f"Estimated cost per execution increased for {agent_name}",
                "summary": (f"Average estimated cost per priced execution is ${cur['avg_cost']:,.4f} vs "
                            f"${base['avg_cost']:,.4f} in the baseline window ({rel*100:+.0f}%), based on "
                            f"list pricing. Costs are estimates; unpriced models are excluded."),
                "recommendation": "Cost intelligence breaks this down by model and operation.",
                "evidence": {"current_avg_cost_usd": cur["avg_cost"], "baseline_avg_cost_usd": base["avg_cost"],
                             "relative_change": rel, "current_n": cur["costs_n"], "baseline_n": base["costs_n"]},
                "_dedupe_suffix": "cost_trend",
            })

    return insights

# ---------------------------------------------------------------- health
def _trend_factor(cur_values, base_values, min_n):
    """Score 100 when the recent average is at/below baseline; decreases
    linearly with relative increase (a doubling -> 0). None if unusable."""
    if len(cur_values) < min_n or len(base_values) < min_n: return None, None
    cm, bm = _mean(cur_values), _mean(base_values)
    if not bm or bm <= 0 or cm is None: return None, None
    rel = (cm - bm) / bm
    score = 100.0 if rel <= 0 else max(0.0, 100.0 - rel * 100.0)
    return round(score, 1), {"current_avg": cm, "baseline_avg": bm, "relative_change": rel,
                             "current_n": len(cur_values), "baseline_n": len(base_values)}

def compute_health(cur_execs, base_execs, min_executions=HEALTH_MIN_EXECUTIONS):
    """Deterministic health score from measured factors only.

    Factors (weights renormalised over those with sufficient data):
      success_rate (40) — success % in the current window (core factor)
      latency_trend (20) — avg duration vs previous equal window
      token_trend  (20) — avg reported tokens/execution vs previous window
      cost_trend   (20) — avg estimated cost/priced execution vs previous window
    Trend factors score 100 at/below baseline and decrease linearly with
    the relative increase. With fewer than min_executions current-window
    executions the result is insufficient_data with score None — an agent
    is never penalised for data that does not exist.
    """
    factors = []
    cur = execution_window_stats(cur_execs)
    base = execution_window_stats(base_execs)
    if cur["count"] < min_executions:
        return {"status": "insufficient_data", "score": None, "sample_size": cur["count"],
                "factors": [{"name": "success_rate", "weight": 40, "score": None,
                             "measured": {"executions": cur["count"]},
                             "note": f"Only {cur['count']} executions in the window; at least {min_executions} are required for a reliable score."}],
                "method": "success_rate(40) + latency_trend(20) + token_trend(20) + cost_trend(20), renormalised over measurable factors"}
    succ_rate = round((cur["count"] - cur["failed"]) / cur["count"] * 100, 1) if cur["count"] else None
    # success excludes still-running executions from failures; use counted successes:
    succ = sum(1 for r in cur_execs if r.status == "success")
    succ_rate = round(succ / cur["count"] * 100, 1)
    factors.append({"name": "success_rate", "weight": 40, "score": succ_rate,
                    "measured": {"success": succ, "failed": cur["failed"], "executions": cur["count"],
                                 "success_rate_pct": succ_rate},
                    "note": "Successful executions as a percentage of all executions in the window."})
    for name, weight, curvals, basevals, label, unit in [
        ("latency_trend", 20, cur["durations"], base["durations"], "average execution duration", "ms"),
        ("token_trend", 20, cur["toks"], base["toks"], "average reported tokens per execution", "tokens"),
        ("cost_trend", 20, cur["costs"], base["costs"], "average estimated cost per priced execution", "USD"),
    ]:
        score, measured = _trend_factor(curvals, basevals, max(5, ANOMALY_MIN_METRIC_SAMPLES // 2))
        if score is None:
            factors.append({"name": name, "weight": weight, "score": None, "measured": None,
                            "note": f"Excluded: insufficient comparable data to measure {label} trend (needs current and previous-window samples)."})
        else:
            factors.append({"name": name, "weight": weight, "score": score, "measured": measured,
                            "note": f"{label.capitalize()} now vs previous equal window; 100 = no increase, decreases with relative increase."})
    usable = [f for f in factors if f["score"] is not None]
    total_w = sum(f["weight"] for f in usable)
    score = round(sum(f["score"] * f["weight"] for f in usable) / total_w, 1) if total_w else None
    return {"status": "scored" if score is not None else "insufficient_data", "score": score,
            "sample_size": cur["count"], "factors": factors,
            "method": "Weighted mean of measurable factors (success_rate 40, latency/token/cost trends 20 each), renormalised; trend factors score 100 at/below baseline."}
