import psycopg2
import psycopg2.extras
import os
from contextlib import contextmanager

# ── Config ────────────────────────────────────────────────────────────────────
DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "dbname":   os.getenv("DB_NAME", "clinical_trials"),
    "user":     os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", "root"),
    "port":     os.getenv("DB_PORT", "5432"),
}

# ── Connection ─────────────────────────────────────────────────────────────────
def get_conn():
    """Returns a raw psycopg2 connection. Caller must close it."""
    return psycopg2.connect(**DB_CONFIG)

@contextmanager
def get_cursor(conn=None):
    """
    Context manager that yields a RealDictCursor.
    If no connection passed, creates and closes its own.
    Usage:
        with get_cursor() as cur:
            cur.execute(...)
    """
    owns_conn = conn is None
    conn = conn or get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if owns_conn:
            conn.close()

# ── Schema Init ────────────────────────────────────────────────────────────────
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS trials (
    nct_id              TEXT PRIMARY KEY,
    brief_title         TEXT,
    official_title      TEXT,
    overall_status      TEXT,
    phases              TEXT[],
    enrollment_count    INTEGER,
    study_type          TEXT,
    lead_sponsor        TEXT,
    start_date          TEXT,
    completion_date     TEXT,
    first_posted_date   TEXT,
    last_update_date    TEXT,
    min_age             TEXT,
    max_age             TEXT,
    sex                 TEXT,
    brief_summary       TEXT,
    has_results         BOOLEAN,
    first_seen_at       TIMESTAMPTZ DEFAULT NOW(),
    last_synced_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trial_snapshots (
    id              BIGSERIAL PRIMARY KEY,
    nct_id          TEXT NOT NULL REFERENCES trials(nct_id),
    snapshot_data   JSONB NOT NULL,
    captured_at     TIMESTAMPTZ DEFAULT NOW(),
    trigger         TEXT
);

CREATE TABLE IF NOT EXISTS trial_changes (
    id          BIGSERIAL PRIMARY KEY,
    nct_id      TEXT NOT NULL REFERENCES trials(nct_id),
    changed_at  TIMESTAMPTZ DEFAULT NOW(),
    change_type TEXT NOT NULL,
    field_name  TEXT,
    old_value   TEXT,
    new_value   TEXT,
    snapshot_id BIGINT REFERENCES trial_snapshots(id)
);

CREATE INDEX IF NOT EXISTS idx_changes_nct_id     ON trial_changes(nct_id);
CREATE INDEX IF NOT EXISTS idx_changes_changed_at ON trial_changes(changed_at DESC);
CREATE INDEX IF NOT EXISTS idx_changes_type       ON trial_changes(change_type);
CREATE INDEX IF NOT EXISTS idx_snapshots_nct_id   ON trial_snapshots(nct_id);
"""

def init_schema():
    """Create all tables if they don't exist yet. Safe to call repeatedly."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
        conn.commit()
        print("[db] Schema ready.")
    finally:
        conn.close()