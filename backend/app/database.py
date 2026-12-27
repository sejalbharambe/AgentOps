from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from .config import DATABASE_URL

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# Columns added after the initial release. create_all() never alters existing
# tables, so we add missing nullable columns idempotently at startup. For
# Supabase/Postgres production, prefer supabase/migrations/002_*.sql instead;
# this helper keeps local SQLite dev databases working without a reset.
_ADDED_COLUMNS = {
    "executions": {"client_execution_id": "VARCHAR"},
    "execution_events": {"client_event_id": "VARCHAR"},
    "profiles": {"display_name": "VARCHAR"},
    "agents": {"integration_type": "VARCHAR"},
    "spans": {"parent_client_span_id": "VARCHAR"},
    "projects": {"organization_id": "VARCHAR"},
    "executions": {"ingest_bytes": "INTEGER"},
}

def ensure_added_columns():
    try:
        insp = inspect(engine)
        existing_tables = set(insp.get_table_names())
        with engine.begin() as conn:
            for table, cols in _ADDED_COLUMNS.items():
                if table not in existing_tables:
                    continue
                have = {c["name"] for c in insp.get_columns(table)}
                for col, typ in cols.items():
                    if col not in have:
                        conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {col} {typ}'))
    except Exception:
        # Never block startup on the convenience migrator; the SQL migration
        # files are the source of truth for production databases.
        pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
