"""Phase 5 DB orchestration: engine evaluation + cost/performance/trends
analytics. Pure detection/scoring lives in app/intelligence.py; this module
queries stored telemetry and persists deduped findings/snapshots."""
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .config import (
    ANOMALY_CURRENT_DAYS, ANOMALY_BASELINE_DAYS, HEALTH_WINDOW_DAYS, HEALTH_MIN_EXECUTIONS,
)
from .intelligence import detect_anomalies, build_insights, compute_health, total_tokens, percentile
from .models import Agent, Execution, Trace, Span, AnomalyRecord, InsightRecord, HealthSnapshot
from .pricing import estimate_cost, DEFAULT_PRICING

SNAPSHOT_MIN_INTERVAL_SECONDS = 3600


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def agent_windows(db, agent_id, now):
    cur_start = now - timedelta(days=ANOMALY_CURRENT_DAYS)
    base_start = cur_start - timedelta(days=ANOMALY_BASELINE_DAYS)
    def execs(frm, to):
        return (db.query(Execution)
                .filter(Execution.agent_id == agent_id, Execution.started_at >= frm, Execution.started_at < to)
                .order_by(Execution.started_at).all())
    def spans(frm, to):
        return (db.query(Span).join(Trace, Span.trace_id == Trace.id)
                .filter(Trace.agent_id == agent_id, Span.started_at >= frm, Span.started_at < to)
                .order_by(Span.started_at).all())
    return {
        "window_start": cur_start, "window_end": now,
        "baseline_start": base_start, "baseline_end": cur_start,
        "cur_execs": execs(cur_start, now), "base_execs": execs(base_start, cur_start),
        "cur_spans": spans(cur_start, now), "base_spans": spans(base_start, cur_start),
    }


def _exists(db, model, dedupe_key):
    return db.query(model).filter(model.dedupe_key == dedupe_key).first() is not None


def evaluate_agent(db, agent, now=None):
    """Run detectors + insights + health for one agent. Persists new findings
    (deduped by key) and a throttled health snapshot. Caller commits."""
    now = now or datetime.now(timezone.utc)
    w = agent_windows(db, agent.id, now)
    project = agent.project
    org_id = project.organization_id if project else None
    bucket = w["window_start"].date().isoformat()

    findings, insufficient = detect_anomalies(w["cur_execs"], w["base_execs"], w["cur_spans"], w["base_spans"], agent.name)
    anomalies_created = 0
    for f in findings:
        suffix = f.pop("_dedupe_suffix", "")
        key = f"anomaly:{agent.id}:{f['detector']}:{bucket}" + (f":{suffix}" if suffix else "")
        if _exists(db, AnomalyRecord, key):
            continue
        db.add(AnomalyRecord(
            project_id=agent.project_id, agent_id=agent.id, organization_id=org_id,
            detector=f["detector"], severity=f["severity"], title=f["title"],
            explanation=f["explanation"], metrics_json=json.dumps(f["metrics"]),
            window_start=w["window_start"], window_end=w["window_end"],
            baseline_start=w["baseline_start"], baseline_end=w["baseline_end"],
            dedupe_key=key, status="open"))
        anomalies_created += 1

    insights_created = 0
    for ins in build_insights(w["cur_execs"], w["base_execs"], w["cur_spans"], agent.name):
        suffix = ins.pop("_dedupe_suffix", "general")
        key = f"insight:{agent.id}:{ins['category']}:{suffix}:{bucket}"
        if _exists(db, InsightRecord, key):
            continue
        db.add(InsightRecord(
            project_id=agent.project_id, agent_id=agent.id, organization_id=org_id,
            category=ins["category"], severity=ins["severity"], kind=ins["kind"],
            title=ins["title"], summary=ins["summary"], recommendation=ins.get("recommendation"),
            evidence_json=json.dumps(ins["evidence"]), dedupe_key=key, status="open"))
        insights_created += 1

    # Health: current HEALTH_WINDOW_DAYS vs previous equal window.
    h_start = now - timedelta(days=HEALTH_WINDOW_DAYS)
    h_base_start = h_start - timedelta(days=HEALTH_WINDOW_DAYS)
    cur_h = (db.query(Execution).filter(Execution.agent_id == agent.id,
                                        Execution.started_at >= h_start, Execution.started_at < now).all())
    base_h = (db.query(Execution).filter(Execution.agent_id == agent.id,
                                         Execution.started_at >= h_base_start, Execution.started_at < h_start).all())
    health = compute_health(cur_h, base_h, HEALTH_MIN_EXECUTIONS)
    snapshot_created = False
    latest = (db.query(HealthSnapshot).filter(HealthSnapshot.agent_id == agent.id)
              .order_by(HealthSnapshot.created_at.desc()).first())
    if not latest or (now - _aware(latest.created_at)).total_seconds() >= SNAPSHOT_MIN_INTERVAL_SECONDS:
        db.add(HealthSnapshot(
            project_id=agent.project_id, agent_id=agent.id, organization_id=org_id,
            score=health["score"], status=health["status"],
            breakdown_json=json.dumps(health), sample_size=health["sample_size"],
            window_start=h_start, window_end=now))
        snapshot_created = True

    return {"agent_id": agent.id, "agent_name": agent.name,
            "anomalies_created": anomalies_created, "insights_created": insights_created,
            "insufficient_data_detectors": insufficient,
            "health": {"status": health["status"], "score": health["score"],
                       "sample_size": health["sample_size"], "snapshot_created": snapshot_created}}


def evaluate_agents(db, agents, now=None):
    return [evaluate_agent(db, a, now) for a in agents]


# ------------------------------------------------------------------ cost
def _model_rates(model):
    if not model: return None
    m = model.lower()
    for prefix, rates in DEFAULT_PRICING.items():
        if m.startswith(prefix) or prefix in m:
            return rates
    return None


def _agent_name_map(db, project_ids, agent_id=None):
    q = db.query(Agent).filter(Agent.project_id.in_(project_ids))
    if agent_id: q = q.filter(Agent.id == agent_id)
    return {a.id: a.name for a in q.all()}


def cost_intelligence(db, project_ids, agent_id=None, start=None, end=None):
    now = end or datetime.now(timezone.utc); end = now
    start = start or (now - timedelta(days=30))
    q = db.query(Execution).filter(Execution.project_id.in_(project_ids),
                                   Execution.started_at >= start, Execution.started_at <= end)
    if agent_id: q = q.filter(Execution.agent_id == agent_id)
    execs = q.all()
    names = _agent_name_map(db, project_ids, agent_id)

    priced = [e for e in execs if e.estimated_cost is not None]
    total_cost = round(sum(e.estimated_cost for e in priced), 6) if priced else None
    tok_rows = [e for e in execs if total_tokens(e) is not None]
    total_tokens_all = sum(total_tokens(e) for e in tok_rows) if tok_rows else None

    per_agent = {}
    for e in execs:
        a = per_agent.setdefault(e.agent_id, {"agent_id": e.agent_id, "agent_name": names.get(e.agent_id, "Unknown"),
                                              "executions": 0, "priced_executions": 0, "tokens": 0, "_tok": False,
                                              "cost": 0.0, "_cost": False, "failed_cost": 0.0, "failed_priced": 0})
        a["executions"] += 1
        t = total_tokens(e)
        if t is not None: a["tokens"] += t; a["_tok"] = True
        if e.estimated_cost is not None:
            a["cost"] += e.estimated_cost; a["_cost"] = True; a["priced_executions"] += 1
            if e.status == "failed": a["failed_cost"] += e.estimated_cost; a["failed_priced"] += 1
    per_agent_list = []
    for a in per_agent.values():
        per_agent_list.append({
            "agent_id": a["agent_id"], "agent_name": a["agent_name"], "executions": a["executions"],
            "priced_executions": a["priced_executions"],
            "tokens": a["tokens"] if a["_tok"] else None,
            "estimated_cost": round(a["cost"], 6) if a["_cost"] else None,
            "avg_cost_per_priced_execution": round(a["cost"] / a["priced_executions"], 6) if a["priced_executions"] else None,
            "failed_estimated_cost": round(a["failed_cost"], 6) if a["failed_priced"] else None,
            "failed_priced_executions": a["failed_priced"],
        })
    per_agent_list.sort(key=lambda x: -(x["estimated_cost"] or 0))

    per_model = {}
    for e in priced:
        m = per_model.setdefault(e.model or "Unavailable", {"model": e.model or "Unavailable", "executions": 0,
                                                            "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0})
        m["executions"] += 1
        m["prompt_tokens"] += e.prompt_tokens or 0
        m["completion_tokens"] += e.completion_tokens or 0
        m["cost"] += e.estimated_cost
    per_model_list = [{"model": m["model"], "executions": m["executions"],
                       "prompt_tokens": m["prompt_tokens"], "completion_tokens": m["completion_tokens"],
                       "total_tokens": m["prompt_tokens"] + m["completion_tokens"],
                       "estimated_cost": round(m["cost"], 6),
                       "avg_cost_per_execution": round(m["cost"] / m["executions"], 6)}
                      for m in sorted(per_model.values(), key=lambda x: -x["cost"])]

    # LLM spans (cost per LLM operation)
    sq = (db.query(Span).join(Trace, Span.trace_id == Trace.id)
          .filter(Span.project_id.in_(project_ids), Span.started_at >= start, Span.started_at <= end))
    if agent_id: sq = sq.filter(Trace.agent_id == agent_id)
    llm_spans = [s for s in sq.all() if (s.span_type or "").lower() == "llm" and (s.model or s.estimated_cost is not None or total_tokens(s) is not None)]
    trace_agent = {t.id: t.agent_id for t in db.query(Trace).filter(Trace.id.in_([s.trace_id for s in llm_spans])).all()} if llm_spans else {}
    ops = {}
    for s in llm_spans:
        aid = trace_agent.get(s.trace_id)
        key = (aid, s.model or "Unavailable", s.name)
        o = ops.setdefault(key, {"agent_id": aid, "agent_name": names.get(aid, "Unknown"), "model": s.model or "Unavailable",
                                 "operation": s.name, "calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
                                 "cost": 0.0, "_cost": False, "_tok": False})
        o["calls"] += 1
        if total_tokens(s) is not None:
            o["prompt_tokens"] += s.prompt_tokens or 0; o["completion_tokens"] += s.completion_tokens or 0; o["_tok"] = True
        if s.estimated_cost is not None: o["cost"] += s.estimated_cost; o["_cost"] = True
    llm_ops = [{"agent_id": o["agent_id"], "agent_name": o["agent_name"], "model": o["model"], "operation": o["operation"],
                "calls": o["calls"],
                "tokens": (o["prompt_tokens"] + o["completion_tokens"]) if o["_tok"] else None,
                "prompt_tokens": o["prompt_tokens"] if o["_tok"] else None,
                "completion_tokens": o["completion_tokens"] if o["_tok"] else None,
                "estimated_cost": round(o["cost"], 6) if o["_cost"] else None,
                "avg_cost_per_call": round(o["cost"] / o["calls"], 6) if o["_cost"] else None}
               for o in sorted(ops.values(), key=lambda x: -x["cost"])]

    expensive_traces = (db.query(Trace).filter(Trace.project_id.in_(project_ids), Trace.started_at >= start, Trace.started_at <= end)
                        .join(Execution, Trace.execution_id == Execution.id)
                        .filter(Execution.estimated_cost.isnot(None))
                        .order_by(Execution.estimated_cost.desc()).limit(10).all())
    expensive_trace_rows = []
    for t in expensive_traces:
        e = t.execution
        expensive_trace_rows.append({"trace_id": t.id, "execution_id": t.execution_id,
                                     "agent_id": t.agent_id, "agent_name": names.get(t.agent_id, "Unknown"),
                                     "name": t.name, "estimated_cost": e.estimated_cost,
                                     "tokens": total_tokens(e), "duration_ms": t.duration_ms,
                                     "started_at": _aware(t.started_at).isoformat() if t.started_at else None})
    expensive_spans = (db.query(Span).filter(Span.project_id.in_(project_ids), Span.started_at >= start, Span.started_at <= end,
                                             Span.estimated_cost.isnot(None))
                       .order_by(Span.estimated_cost.desc()).limit(10).all())
    span_trace_agent = {}
    if expensive_spans:
        for t in db.query(Trace).filter(Trace.id.in_([s.trace_id for s in expensive_spans])).all():
            span_trace_agent[t.id] = t.agent_id
    expensive_span_rows = [{"span_id": s.id, "trace_id": s.trace_id, "name": s.name, "span_type": s.span_type,
                            "model": s.model, "estimated_cost": s.estimated_cost, "tokens": total_tokens(s),
                            "duration_ms": s.duration_ms,
                            "agent_name": names.get(span_trace_agent.get(s.trace_id), "Unknown")}
                           for s in expensive_spans]

    # Daily cost/token series
    series_map = {}
    d = _aware(start).date()
    while d <= _aware(end).date():
        series_map[d.isoformat()] = {"date": d.isoformat(), "estimated_cost": 0.0, "_cost": False, "tokens": 0, "_tok": False, "executions": 0}
        d += timedelta(days=1)
    for e in execs:
        bucket = series_map.get(_aware(e.started_at).date().isoformat())
        if not bucket: continue
        bucket["executions"] += 1
        if e.estimated_cost is not None: bucket["estimated_cost"] += e.estimated_cost; bucket["_cost"] = True
        t = total_tokens(e)
        if t is not None: bucket["tokens"] += t; bucket["_tok"] = True
    series = [{"date": b["date"], "executions": b["executions"],
               "estimated_cost": round(b["estimated_cost"], 6) if b["_cost"] else None,
               "tokens": b["tokens"] if b["_tok"] else None} for b in (series_map[k] for k in sorted(series_map))]

    # Recommendations (deterministic; savings only when defensible)
    recommendations = []
    for a in per_agent_list:
        if a["estimated_cost"] and a["failed_estimated_cost"] is not None and a["estimated_cost"] > 0:
            share = a["failed_estimated_cost"] / a["estimated_cost"]
            if share >= 0.25 and a["failed_priced_executions"] >= 3:
                recommendations.append({
                    "type": "failed_execution_spend", "agent_id": a["agent_id"], "agent_name": a["agent_name"],
                    "title": f"Failed executions consumed {share*100:.0f}% of {a['agent_name']}'s estimated cost",
                    "detail": (f"${a['failed_estimated_cost']:,.4f} of ${a['estimated_cost']:,.4f} estimated spend in this window "
                               f"came from {a['failed_priced_executions']} priced failed executions. This is measured spend on "
                               f"failures — an upper bound on savings, not a guaranteed saving."),
                    "measured": {"failed_estimated_cost_usd": a["failed_estimated_cost"],
                                 "total_estimated_cost_usd": a["estimated_cost"], "failed_share": round(share, 4)},
                    "potential_savings_usd": a["failed_estimated_cost"], "savings_kind": "failed_spend_upper_bound",
                })
    priced_avgs = sorted(a["avg_cost_per_priced_execution"] for a in per_agent_list
                         if a["avg_cost_per_priced_execution"] is not None and a["priced_executions"] >= 10)
    if len(priced_avgs) >= 2:
        median_avg = priced_avgs[len(priced_avgs) // 2] if len(priced_avgs) % 2 else (priced_avgs[len(priced_avgs)//2 - 1] + priced_avgs[len(priced_avgs)//2]) / 2
        for a in per_agent_list:
            if a["avg_cost_per_priced_execution"] and median_avg > 0 and a["avg_cost_per_priced_execution"] >= 2 * median_avg:
                recommendations.append({
                    "type": "high_cost_per_execution", "agent_id": a["agent_id"], "agent_name": a["agent_name"],
                    "title": f"{a['agent_name']} costs {a['avg_cost_per_priced_execution']/median_avg:.1f}x the median agent per priced execution",
                    "detail": (f"Average estimated cost per priced execution is ${a['avg_cost_per_priced_execution']:,.4f} vs a "
                               f"${median_avg:,.4f} median across agents with at least 10 priced executions. Compare its model "
                               f"mix and token counts before assuming inefficiency."),
                    "measured": {"avg_cost_per_priced_execution_usd": a["avg_cost_per_priced_execution"],
                                 "median_avg_cost_usd": round(median_avg, 6), "priced_executions": a["priced_executions"]},
                    "potential_savings_usd": None, "savings_kind": None,
                })
    for o in llm_ops:
        if o["calls"] >= 3 and o["estimated_cost"]:
            rates = _model_rates(o["model"])
            best_alt = None
            if rates and o["prompt_tokens"] is not None:
                for alt in DEFAULT_PRICING:
                    if alt == (o["model"] or "").lower(): continue
                    alt_cost = estimate_cost(alt, o["prompt_tokens"], o["completion_tokens"])
                    if alt_cost is None: continue
                    saving = o["estimated_cost"] - alt_cost
                    if saving > 0 and (best_alt is None or saving > best_alt[1]):
                        best_alt = (alt, saving, alt_cost)
            measured = {"calls": o["calls"], "estimated_cost_usd": o["estimated_cost"],
                        "tokens": o["tokens"], "avg_cost_per_call_usd": o["avg_cost_per_call"]}
            if best_alt:
                measured["cheaper_priced_model_in_catalog"] = best_alt[0]
                measured["estimated_cost_at_alternative_usd"] = round(best_alt[2], 6)
                recommendations.append({
                    "type": "repeated_expensive_llm_operation", "agent_id": o["agent_id"], "agent_name": o["agent_name"],
                    "title": f"Repeated LLM operation '{o['operation']}' ({o['model']}) cost ${o['estimated_cost']:,.4f} over {o['calls']} calls",
                    "detail": (f"At the same recorded token counts, the priced model '{best_alt[0]}' would have cost an estimated "
                               f"${best_alt[2]:,.4f} — a difference of ${best_alt[1]:,.4f}. This assumes identical token counts and "
                               f"says nothing about output quality: evaluate both models on your own workload before switching. "
                               f"Reducing calls (caching, batching, shorter prompts) avoids the quality question entirely."),
                    "measured": measured,
                    "potential_savings_usd": round(best_alt[1], 6), "savings_kind": "estimate_same_token_counts",
                })
            else:
                recommendations.append({
                    "type": "repeated_expensive_llm_operation", "agent_id": o["agent_id"], "agent_name": o["agent_name"],
                    "title": f"Repeated LLM operation '{o['operation']}' ({o['model']}) cost ${o['estimated_cost']:,.4f} over {o['calls']} calls",
                    "detail": "This operation is a repeated cost driver. Consider reducing call volume (caching, batching, smaller prompts) or evaluate model alternatives on your own workload; AgentOps does not claim a cheaper model preserves quality.",
                    "measured": measured, "potential_savings_usd": None, "savings_kind": None,
                })
            if len([r for r in recommendations if r["type"] == "repeated_expensive_llm_operation"]) >= 5:
                break

    return {
        "window": {"from": _aware(start).isoformat(), "to": now.isoformat()},
        "totals": {"executions": len(execs), "priced_executions": len(priced),
                   "unpriced_executions": len(execs) - len(priced),
                   "estimated_cost": total_cost,
                   "total_tokens": total_tokens_all,
                   "avg_cost_per_priced_execution": round(total_cost / len(priced), 6) if priced and total_cost is not None else None,
                   "estimated_cost_spread_per_execution": round(total_cost / len(execs), 6) if execs and total_cost is not None else None},
        "cost_available": total_cost is not None,
        "per_agent": per_agent_list, "per_model": per_model_list,
        "llm_operations": llm_ops[:20],
        "expensive_traces": expensive_trace_rows, "expensive_spans": expensive_span_rows,
        "series": series, "recommendations": recommendations,
        "note": ("Costs are USD estimates from configured list pricing (PRICING_JSON) applied to reported tokens. "
                 "Executions/spans on unpriced models are excluded from cost totals (counted in unpriced_executions), never estimated."),
    }


# ------------------------------------------------------------------ performance
def performance_intelligence(db, project_ids, agent_id=None, start=None, end=None):
    now = end or datetime.now(timezone.utc); end = now
    start = start or (now - timedelta(days=30))
    q = (db.query(Span).join(Trace, Span.trace_id == Trace.id)
         .filter(Span.project_id.in_(project_ids), Span.started_at >= start, Span.started_at <= end))
    if agent_id: q = q.filter(Trace.agent_id == agent_id)
    spans = q.all()
    names = _agent_name_map(db, project_ids, agent_id)
    trace_agent = {}
    if spans:
        for t in db.query(Trace).filter(Trace.id.in_([s.trace_id for s in spans])).all():
            trace_agent[t.id] = t.agent_id

    timed = [s for s in spans if s.duration_ms is not None]
    total_time = sum(s.duration_ms for s in timed)
    overall_avg = (total_time / len(timed)) if timed else None

    ops = {}
    for s in timed:
        key = (s.span_type or "custom", s.name)
        o = ops.setdefault(key, {"span_type": key[0], "name": key[1], "calls": 0, "_times": [],
                                 "failed": 0, "example_trace_id": None, "_example_ms": -1})
        o["calls"] += 1; o["_times"].append(s.duration_ms)
        if s.status == "failed": o["failed"] += 1
        if s.duration_ms > o["_example_ms"]:
            o["_example_ms"] = s.duration_ms; o["example_trace_id"] = s.trace_id
    operations = []
    for o in ops.values():
        times = o["_times"]
        operations.append({"span_type": o["span_type"], "name": o["name"], "calls": o["calls"],
                           "failed": o["failed"], "failure_rate": round(o["failed"] / o["calls"], 4) if o["calls"] else None,
                           "avg_duration_ms": round(sum(times) / len(times), 1),
                           "p95_duration_ms": round(percentile(times, 95), 1),
                           "total_duration_ms": sum(times),
                           "share_of_span_time": round(sum(times) / total_time, 4) if total_time else None,
                           "example_trace_id": o["example_trace_id"]})
    operations.sort(key=lambda x: -x["total_duration_ms"])

    llm_by_model = {}
    for s in spans:
        if (s.span_type or "").lower() == "llm" and s.model and s.duration_ms is not None:
            m = llm_by_model.setdefault(s.model, {"model": s.model, "calls": 0, "_times": [], "failed": 0})
            m["calls"] += 1; m["_times"].append(s.duration_ms)
            if s.status == "failed": m["failed"] += 1
    llm_list = [{"model": m["model"], "calls": m["calls"], "failed": m["failed"],
                 "avg_duration_ms": round(sum(m["_times"]) / len(m["_times"]), 1),
                 "p95_duration_ms": round(percentile(m["_times"], 95), 1)}
                for m in sorted(llm_by_model.values(), key=lambda x: -(sum(x["_times"]) / len(x["_times"]) if x["_times"] else 0))]

    tool_spans = [s for s in spans if (s.span_type or "").lower() == "tool"]
    tool_time = sum(s.duration_ms for s in tool_spans if s.duration_ms is not None)
    tool_failures = defaultdict(int)
    for s in tool_spans:
        if s.status == "failed": tool_failures[s.name] += 1

    tq = (db.query(Trace).filter(Trace.project_id.in_(project_ids), Trace.started_at >= start, Trace.started_at <= end,
                                 Trace.duration_ms.isnot(None)))
    if agent_id: tq = tq.filter(Trace.agent_id == agent_id)
    tq = tq.order_by(Trace.duration_ms.desc()).limit(10)
    slowest_traces = [{"trace_id": t.id, "execution_id": t.execution_id, "agent_id": t.agent_id,
                       "agent_name": names.get(t.agent_id, "Unknown"), "name": t.name, "status": t.status,
                       "duration_ms": t.duration_ms, "started_at": _aware(t.started_at).isoformat() if t.started_at else None}
                      for t in tq.all()]

    # Previous equal-length window comparison (executions)
    span_len = end - start if (start and end) else timedelta(days=30)
    prev_end = start; prev_start = start - span_len
    def exec_durations(frm, to):
        qq = db.query(Execution).filter(Execution.project_id.in_(project_ids), Execution.started_at >= frm, Execution.started_at < to,
                                        Execution.duration_ms.isnot(None))
        if agent_id: qq = qq.filter(Execution.agent_id == agent_id)
        return [e.duration_ms for e in qq.all()]
    cur_durs = exec_durations(start, end); prev_durs = exec_durations(prev_start, prev_end)
    def _avg(xs): return round(sum(xs) / len(xs), 1) if xs else None
    def _p95(xs): return round(percentile(xs, 95), 1) if xs else None
    comparison = {
        "current": {"avg_duration_ms": _avg(cur_durs), "p95_duration_ms": _p95(cur_durs), "n": len(cur_durs)},
        "previous": {"avg_duration_ms": _avg(prev_durs), "p95_duration_ms": _p95(prev_durs), "n": len(prev_durs)},
        "available": bool(cur_durs and prev_durs),
        "note": None if (cur_durs and prev_durs) else "Comparison unavailable: insufficient executions with recorded durations in one of the two windows.",
    }

    recommendations = []
    for o in operations:
        if overall_avg and o["calls"] >= 3 and o["avg_duration_ms"] >= 2 * overall_avg:
            recommendations.append({
                "type": "repeated_slow_operation", "span_type": o["span_type"], "name": o["name"],
                "title": f"'{o['name']}' ({o['span_type']}) is repeatedly slow",
                "detail": (f"Average {o['avg_duration_ms']:,.0f} ms across {o['calls']} calls "
                           f"({o['share_of_span_time']*100:.0f}% of recorded span time), vs {overall_avg:,.0f} ms overall average."),
                "measured": {"avg_duration_ms": o["avg_duration_ms"], "p95_duration_ms": o["p95_duration_ms"],
                             "calls": o["calls"], "share_of_span_time": o["share_of_span_time"]},
                "example_trace_id": o["example_trace_id"],
            })
        if len(recommendations) >= 5: break
    hotspots = [o for o in operations if o["failed"] >= 3 and (o["failure_rate"] or 0) >= 0.30][:5]
    for o in hotspots:
        recommendations.append({
            "type": "failure_hotspot", "span_type": o["span_type"], "name": o["name"],
            "title": f"'{o['name']}' ({o['span_type']}) fails often",
            "detail": f"{o['failed']} of {o['calls']} calls failed ({o['failure_rate']*100:.0f}%) in this window.",
            "measured": {"failed": o["failed"], "calls": o["calls"], "failure_rate": o["failure_rate"]},
            "example_trace_id": o["example_trace_id"],
        })

    return {
        "window": {"from": _aware(start).isoformat(), "to": now.isoformat()},
        "operations": operations[:20],
        "llm_by_model": llm_list,
        "tool_summary": {"tool_spans": len(tool_spans),
                         "share_of_span_time": round(tool_time / total_time, 4) if total_time else None,
                         "failed_tool_spans": sum(tool_failures.values()),
                         "top_failing_tools": [{"tool": k, "failures": v} for k, v in sorted(tool_failures.items(), key=lambda kv: -kv[1])[:5]]},
        "slowest_traces": slowest_traces,
        "comparison": comparison,
        "failure_hotspots": hotspots,
        "recommendations": recommendations,
        "note": "Span times are as reported by SDK instrumentation/exporters; operations are grouped by (span_type, name).",
    }


# ------------------------------------------------------------------ trends
def trends(db, project_ids, agent_id=None, start=None, end=None):
    from .config import ANOMALY_MIN_SAMPLES
    now = end or datetime.now(timezone.utc); end = now
    start = start or (now - timedelta(days=7))
    length = end - start
    prev_start = start - length
    hourly = length <= timedelta(hours=48)

    def fetch(frm, to):
        q = db.query(Execution).filter(Execution.project_id.in_(project_ids),
                                       Execution.started_at >= frm, Execution.started_at <= to)
        if agent_id: q = q.filter(Execution.agent_id == agent_id)
        return q.order_by(Execution.started_at).all()

    rows = fetch(start, end)
    prev_rows = fetch(prev_start, start)

    buckets = {}
    if hourly:
        cur = _aware(start).replace(minute=0, second=0, microsecond=0)
        while cur <= _aware(end):
            buckets[cur.isoformat()] = {"bucket": cur.isoformat(), "total": 0, "success": 0, "failed": 0,
                                        "_dur": [], "tokens": 0, "_tok": False, "cost": 0.0, "_cost": False}
            cur += timedelta(hours=1)
        keyfn = lambda e: _aware(e.started_at).replace(minute=0, second=0, microsecond=0).isoformat()
    else:
        d = _aware(start).date()
        while d <= _aware(end).date():
            buckets[d.isoformat()] = {"bucket": d.isoformat(), "total": 0, "success": 0, "failed": 0,
                                      "_dur": [], "tokens": 0, "_tok": False, "cost": 0.0, "_cost": False}
            d += timedelta(days=1)
        keyfn = lambda e: _aware(e.started_at).date().isoformat()
    for e in rows:
        b = buckets.get(keyfn(e))
        if not b: continue
        b["total"] += 1
        if e.status == "success": b["success"] += 1
        elif e.status == "failed": b["failed"] += 1
        if e.duration_ms is not None: b["_dur"].append(e.duration_ms)
        t = total_tokens(e)
        if t is not None: b["tokens"] += t; b["_tok"] = True
        if e.estimated_cost is not None: b["cost"] += e.estimated_cost; b["_cost"] = True
    series = [{"bucket": b["bucket"], "total": b["total"], "success": b["success"], "failed": b["failed"],
               "avg_duration_ms": round(sum(b["_dur"]) / len(b["_dur"]), 1) if b["_dur"] else None,
               "tokens": b["tokens"] if b["_tok"] else None,
               "cost": round(b["cost"], 6) if b["_cost"] else None} for b in (buckets[k] for k in sorted(buckets))]

    def totals(rs):
        succ = sum(1 for r in rs if r.status == "success")
        durs = [r.duration_ms for r in rs if r.duration_ms is not None]
        toks = [total_tokens(r) for r in rs if total_tokens(r) is not None]
        costs = [r.estimated_cost for r in rs if r.estimated_cost is not None]
        return {"executions": len(rs), "success": succ,
                "failed": sum(1 for r in rs if r.status == "failed"),
                "success_rate": round(succ / len(rs) * 100, 1) if rs else None,
                "avg_duration_ms": round(sum(durs) / len(durs), 1) if durs else None,
                "tokens": sum(toks) if toks else None,
                "cost": round(sum(costs), 6) if costs else None,
                "_dur_n": len(durs), "_tok_n": len(toks), "_cost_n": len(costs)}
    cur_t, prev_t = totals(rows), totals(prev_rows)
    sufficient_prev = len(prev_rows) >= ANOMALY_MIN_SAMPLES
    def metric(name, cur_v, prev_v, prev_n):
        available = prev_v is not None and prev_n >= ANOMALY_MIN_SAMPLES
        delta = None
        if available and prev_v not in (None, 0) and cur_v is not None:
            delta = round((cur_v - prev_v) / prev_v * 100, 1)
        return {"current": cur_v, "previous": prev_v, "delta_pct": delta, "available": available,
                "reason": None if available else f"Previous window has only {prev_n} comparable samples (minimum {ANOMALY_MIN_SAMPLES}); comparison not shown."}
    comparison = {
        "executions": metric("executions", cur_t["executions"], prev_t["executions"], len(prev_rows)),
        "success_rate": metric("success_rate", cur_t["success_rate"], prev_t["success_rate"], len(prev_rows)),
        "avg_duration_ms": metric("avg_duration_ms", cur_t["avg_duration_ms"], prev_t["avg_duration_ms"], prev_t["_dur_n"]),
        "tokens": metric("tokens", cur_t["tokens"], prev_t["tokens"], prev_t["_tok_n"]),
        "cost": metric("cost", cur_t["cost"], prev_t["cost"], prev_t["_cost_n"]),
    }
    for t in (cur_t, prev_t):
        for k in ("_dur_n", "_tok_n", "_cost_n"):
            t.pop(k, None)
    return {
        "window": {"from": _aware(start).isoformat(), "to": now.isoformat(),
                   "previous_from": _aware(prev_start).isoformat(), "previous_to": _aware(start).isoformat()},
        "granularity": "hourly" if hourly else "daily",
        "series": series, "totals": cur_t, "previous_totals": prev_t,
        "comparison": comparison,
        "note": "Current and previous windows have exactly equal length. Previous-window metrics below the minimum sample threshold are reported without a delta rather than compared on weak evidence.",
    }
