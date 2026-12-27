"""Data retention runner (ops tool — intentionally NOT an HTTP endpoint).

Deletes telemetry older than DATA_RETENTION_DAYS (executions with their
events/traces/spans/alerts, plus stale daily API counters). Run it from a
cron job / scheduled task against the production database:

    cd backend && python -m scripts.retention            # uses DATA_RETENTION_DAYS
    cd backend && python -m scripts.retention --days 90  # explicit override

Safety: refuses to run without a positive day count. Subscription/org/billing
records are never touched — only telemetry rows past the cutoff.
"""
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
from app.database import SessionLocal
from app.models import Execution, ExecutionEvent, Trace, Span, Alert, ApiRequestCounter


def run_retention(db, days: int, now=None) -> dict:
    if days is None or int(days) <= 0:
        raise ValueError("retention days must be a positive integer")
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=int(days))
    old_executions = db.query(Execution).filter(Execution.started_at < cutoff).all()
    execution_ids = [e.id for e in old_executions]
    counts = {"executions": 0, "events": 0, "traces": 0, "spans": 0, "alerts": 0, "api_counters": 0}
    if execution_ids:
        trace_ids = [t.id for t in db.query(Trace).filter(Trace.execution_id.in_(execution_ids)).all()]
        if trace_ids:
            counts["spans"] = db.query(Span).filter(Span.trace_id.in_(trace_ids)).delete(synchronize_session=False)
        counts["events"] = db.query(ExecutionEvent).filter(ExecutionEvent.execution_id.in_(execution_ids)).delete(synchronize_session=False)
        counts["alerts"] = db.query(Alert).filter(Alert.execution_id.in_(execution_ids)).delete(synchronize_session=False)
        counts["traces"] = db.query(Trace).filter(Trace.execution_id.in_(execution_ids)).delete(synchronize_session=False)
        counts["executions"] = db.query(Execution).filter(Execution.id.in_(execution_ids)).delete(synchronize_session=False)
    day_cutoff = cutoff.strftime("%Y-%m-%d")
    counts["api_counters"] = db.query(ApiRequestCounter).filter(ApiRequestCounter.day < day_cutoff).delete(synchronize_session=False)
    db.commit()
    return counts


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    days = None
    if "--days" in argv:
        i = argv.index("--days")
        try:
            days = int(argv[i + 1])
        except (IndexError, ValueError):
            print("Usage: python -m scripts.retention [--days N]")
            return 2
    if days is None:
        from app.config import DATA_RETENTION_DAYS
        days = DATA_RETENTION_DAYS
    if not days or int(days) <= 0:
        print("DATA_RETENTION_DAYS is not set (or --days missing/invalid); refusing to run retention.")
        return 2
    db = SessionLocal()
    try:
        counts = run_retention(db, int(days))
        print(f"Retention complete (>{days}d): {counts}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
