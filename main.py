"""
main.py  —  FastAPI backend
───────────────────────────
Endpoints:

  GET /trials                      → paginated list of all tracked trials
  GET /trials/{nct_id}             → single trial current state
  GET /trials/{nct_id}/timeline    → ordered change history (renders the timeline UI)
  GET /summary/today               → new + updated trials today (used by newsletter)
  GET /health                      → liveness check

Run locally:
    uv run uvicorn main:app --reload --port 8000
"""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional
import psycopg2.extras

from db import get_conn
from comparator import get_timeline, get_todays_summary

app = FastAPI(
    title="Clinical Trials Monitor",
    description="Tracks changes to ClinicalTrials.gov studies",
    version="1.0.0",
)

# Allow Next.js frontend on any localhost port during development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


# ── DB helper (per-request connection) ────────────────────────────────────────
def get_db():
    """Open a connection for one request, close it after."""
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()


# ── Endpoints ──────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    """Simple liveness check. Also confirms DB is reachable."""
    try:
        conn = get_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM trials")
            count = cur.fetchone()[0]
        conn.close()
        return {"status": "ok", "trials_in_db": count}
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/trials")
def list_trials(
    page:   int = Query(default=1,  ge=1),
    size:   int = Query(default=20, ge=1, le=100),
    status: Optional[str] = Query(default=None, description="Filter by overall_status"),
    phase:  Optional[str] = Query(default=None, description="Filter by phase e.g. PHASE2"),
):
    """
    Paginated list of all trials in our DB.
    Optionally filter by status or phase.
    """
    offset = (page - 1) * size
    conn   = get_conn()

    filters = []
    params  = []

    if status:
        filters.append("overall_status = %s")
        params.append(status.upper())
    if phase:
        filters.append("%s = ANY(phases)")
        params.append(phase.upper())

    where = ("WHERE " + " AND ".join(filters)) if filters else ""

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT COUNT(*) AS total FROM trials {where}", params)
        total = cur.fetchone()["total"]

        cur.execute(
            f"""
            SELECT
                nct_id, brief_title, overall_status, phases,
                enrollment_count, lead_sponsor, start_date,
                completion_date, last_update_date, has_results,
                first_seen_at, last_synced_at
            FROM trials
            {where}
            ORDER BY last_synced_at DESC
            LIMIT %s OFFSET %s
            """,
            params + [size, offset]
        )
        rows = [dict(r) for r in cur.fetchall()]

    conn.close()
    return {
        "page":      page,
        "page_size": size,
        "total":     total,
        "trials":    rows,
    }


@app.get("/trials/{nct_id}")
def get_trial(nct_id: str):
    """
    Full current state of one trial.
    """
    conn = get_conn()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM trials WHERE nct_id = %s", (nct_id.upper(),))
        row = cur.fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail=f"{nct_id} not found in database")

    return dict(row)


@app.get("/trials/{nct_id}/timeline")
def trial_timeline(nct_id: str):
    """
    Ordered list of all changes ever recorded for this trial.
    This is what the Next.js timeline component consumes.

    Response shape:
    {
        "nct_id": "NCT04280705",
        "brief_title": "...",
        "timeline": [
            {
                "id": 1,
                "changed_at": "2020-02-21T...",
                "change_type": "NEW_TRIAL",
                "field_name": null,
                "old_value": null,
                "new_value": "NOT_YET_RECRUITING"
            },
            {
                "id": 2,
                "changed_at": "2020-03-01T...",
                "change_type": "STATUS_CHANGE",
                "field_name": "overall_status",
                "old_value": "NOT_YET_RECRUITING",
                "new_value": "RECRUITING"
            },
            ...
        ]
    }
    """
    nct_id = nct_id.upper()
    conn   = get_conn()

    # Confirm trial exists first
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "SELECT nct_id, brief_title, overall_status FROM trials WHERE nct_id = %s",
            (nct_id,)
        )
        trial = cur.fetchone()

    if not trial:
        conn.close()
        raise HTTPException(status_code=404, detail=f"{nct_id} not found in database")

    timeline = get_timeline(nct_id, conn)
    conn.close()

    return {
        "nct_id":         trial["nct_id"],
        "brief_title":    trial["brief_title"],
        "overall_status": trial["overall_status"],
        "timeline":       timeline,
    }


@app.get("/summary/today")
def today_summary():
    """
    Returns everything that changed today:
      - new_trials:     list of trials first seen today
      - updated_trials: list of trials with field changes today, each with their changes list

    This endpoint is consumed by:
      - The Next.js home/dashboard page
      - send_newsletter.py to build the email digest
    """
    conn   = get_conn()
    result = get_todays_summary(conn)
    conn.close()
    return result


@app.get("/summary/changes")
def recent_changes(
    days: int = Query(default=7, ge=1, le=90, description="How many days back to look"),
    change_type: Optional[str] = Query(default=None, description="Filter by change_type")
):
    """
    All change events across all trials for the last N days.
    Useful for building a full activity feed.
    """
    conn = get_conn()
    filters = ["tc.changed_at >= NOW() - (%s || ' days')::INTERVAL"]
    params: list = [days]

    if change_type:
        filters.append("tc.change_type = %s")
        params.append(change_type.upper())

    where = "WHERE " + " AND ".join(filters)

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            f"""
            SELECT
                tc.id,
                tc.nct_id,
                t.brief_title,
                t.overall_status,
                tc.changed_at,
                tc.change_type,
                tc.field_name,
                tc.old_value,
                tc.new_value
            FROM trial_changes tc
            JOIN trials t ON t.nct_id = tc.nct_id
            {where}
            ORDER BY tc.changed_at DESC
            LIMIT 500
            """,
            params
        )
        rows = [dict(r) for r in cur.fetchall()]

    conn.close()
    return {"days": days, "total": len(rows), "changes": rows}