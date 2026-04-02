import json
from datetime import datetime, timezone
from db import get_cursor

# ── Which fields to watch and what to call the change ─────────────────────────
# Add or remove fields here to control what shows up on the timeline.
WATCHED_FIELDS: dict[str, str] = {
    "overall_status":   "STATUS_CHANGE",
    "enrollment_count": "ENROLLMENT_UPDATE",
    "phases":           "PHASE_CHANGE",
    "completion_date":  "DATE_CHANGE",
    "start_date":       "DATE_CHANGE",
    "lead_sponsor":     "SPONSOR_CHANGE",
    "has_results":      "RESULTS_POSTED",
    "brief_summary":    "DESCRIPTION_UPDATE",
}


# ── Core diff logic ────────────────────────────────────────────────────────────
def compute_diff(old: dict, new: dict) -> list[dict]:
    """
    Compare two parsed trial dicts and return a list of changed fields.
    Each item in the list becomes one row in trial_changes (one dot on timeline).

    Returns:
        [
            {
                "field_name":  "overall_status",
                "change_type": "STATUS_CHANGE",
                "old_value":   "RECRUITING",
                "new_value":   "COMPLETED"
            },
            ...
        ]
    """
    diffs = []
    for field, change_type in WATCHED_FIELDS.items():
        old_val = old.get(field)
        new_val = new.get(field)

        # Normalize lists so ['PHASE2'] == ['PHASE2'] regardless of order
        if isinstance(old_val, list):
            old_val = sorted(old_val)
        if isinstance(new_val, list):
            new_val = sorted(new_val)

        if old_val != new_val:
            diffs.append({
                "field_name":  field,
                "change_type": change_type,
                "old_value":   str(old_val) if old_val is not None else None,
                "new_value":   str(new_val) if new_val is not None else None,
            })

    return diffs


# ── DB write helpers ───────────────────────────────────────────────────────────
def _insert_snapshot(cur, nct_id: str, parsed: dict, trigger: str) -> int:
    """Insert a full snapshot and return its ID."""
    cur.execute(
        """
        INSERT INTO trial_snapshots (nct_id, snapshot_data, trigger)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (nct_id, json.dumps(parsed, default=str), trigger)
    )
    return cur.fetchone()["id"]


def _insert_change(cur, nct_id: str, change_type: str,
                   field_name, old_value, new_value, snapshot_id: int):
    cur.execute(
        """
        INSERT INTO trial_changes
            (nct_id, change_type, field_name, old_value, new_value, snapshot_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (nct_id, change_type, field_name, old_value, new_value, snapshot_id)
    )


def _upsert_trial(cur, parsed: dict):
    """Insert or update the current state in the trials table."""
    cur.execute(
        """
        INSERT INTO trials (
            nct_id, brief_title, official_title, overall_status,
            phases, enrollment_count, study_type, lead_sponsor,
            start_date, completion_date, first_posted_date, last_update_date,
            min_age, max_age, sex, brief_summary, has_results,
            first_seen_at, last_synced_at
        ) VALUES (
            %(nct_id)s, %(brief_title)s, %(official_title)s, %(overall_status)s,
            %(phases)s, %(enrollment_count)s, %(study_type)s, %(lead_sponsor)s,
            %(start_date)s, %(completion_date)s, %(first_posted_date)s, %(last_update_date)s,
            %(min_age)s, %(max_age)s, %(sex)s, %(brief_summary)s, %(has_results)s,
            NOW(), NOW()
        )
        ON CONFLICT (nct_id) DO UPDATE SET
            overall_status   = EXCLUDED.overall_status,
            phases           = EXCLUDED.phases,
            enrollment_count = EXCLUDED.enrollment_count,
            completion_date  = EXCLUDED.completion_date,
            start_date       = EXCLUDED.start_date,
            lead_sponsor     = EXCLUDED.lead_sponsor,
            has_results      = EXCLUDED.has_results,
            brief_summary    = EXCLUDED.brief_summary,
            brief_title      = EXCLUDED.brief_title,
            official_title   = EXCLUDED.official_title,
            last_update_date = EXCLUDED.last_update_date,
            last_synced_at   = NOW()
        """,
        parsed
    )


# ── Main entry point called by scheduled_update.py ────────────────────────────
def process_trial(parsed: dict, conn) -> str:
    """
    Process a single parsed trial:
      - NEW:        insert into all three tables, emit NEW_TRIAL change event
      - UPDATED:    diff against existing, write snapshot + per-field change rows
      - NO CHANGE:  just update last_synced_at, no snapshot taken

    Returns one of: "new" | "updated" | "no_change"
    """
    nct_id = parsed["nct_id"]
    if not nct_id:
        return "skipped"

    with conn.cursor() as raw_cur:
        raw_cur.execute(
            "SELECT * FROM trials WHERE nct_id = %s", (nct_id,)
        )
        raw_cur.connection.commit()  # avoid holding open read txn

    # Use RealDictCursor for the actual work
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:

        cur.execute("SELECT * FROM trials WHERE nct_id = %s", (nct_id,))
        existing = cur.fetchone()

        # ── BRAND NEW ─────────────────────────────────────────────────────────
        if existing is None:
            _upsert_trial(cur, parsed)
            snap_id = _insert_snapshot(cur, nct_id, parsed, "NEW_TRIAL")
            _insert_change(
                cur, nct_id, "NEW_TRIAL",
                field_name=None,
                old_value=None,
                new_value=parsed.get("overall_status"),
                snapshot_id=snap_id
            )
            conn.commit()
            return "new"

        # ── EXISTING — DIFF ───────────────────────────────────────────────────
        existing_dict = dict(existing)
        diffs = compute_diff(existing_dict, parsed)

        if not diffs:
            # Touch sync timestamp only
            cur.execute(
                "UPDATE trials SET last_synced_at = NOW() WHERE nct_id = %s",
                (nct_id,)
            )
            conn.commit()
            return "no_change"

        # Write snapshot + one change row per diffed field
        snap_id = _insert_snapshot(cur, nct_id, parsed, "UPDATE_DETECTED")
        for diff in diffs:
            _insert_change(
                cur, nct_id,
                diff["change_type"],
                diff["field_name"],
                diff["old_value"],
                diff["new_value"],
                snap_id
            )

        # Update current state
        _upsert_trial(cur, parsed)
        conn.commit()
        return "updated"


# ── Query used by FastAPI ──────────────────────────────────────────────────────
def get_timeline(nct_id: str, conn) -> list[dict]:
    """
    Return the full ordered change history for one trial.
    This is what the FastAPI /timeline/{nct_id} endpoint calls.
    """
    import psycopg2.extras
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT
                tc.id,
                tc.nct_id,
                t.brief_title,
                tc.changed_at,
                tc.change_type,
                tc.field_name,
                tc.old_value,
                tc.new_value
            FROM trial_changes tc
            JOIN trials t ON t.nct_id = tc.nct_id
            WHERE tc.nct_id = %s
            ORDER BY tc.changed_at ASC
            """,
            (nct_id,)
        )
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def get_todays_summary(conn) -> dict:
    """
    Return a summary of everything that happened today.
    Called by FastAPI /summary/today and consumed by send_newsletter.py.

    Returns:
        {
            "new_trials":     [ {trial fields + first change} ],
            "updated_trials": [ {trial fields + list of changes} ],
            "as_of":          "2026-04-02T..."
        }
    """
    import psycopg2.extras
    today = datetime.now(timezone.utc).date().isoformat()

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:

        # New trials seen today
        cur.execute(
            """
            SELECT t.*, tc.changed_at, tc.change_type, tc.new_value AS initial_status
            FROM trial_changes tc
            JOIN trials t ON t.nct_id = tc.nct_id
            WHERE tc.change_type = 'NEW_TRIAL'
              AND DATE(tc.changed_at) = %s
            ORDER BY tc.changed_at DESC
            """,
            (today,)
        )
        new_trials = [dict(r) for r in cur.fetchall()]

        # Updated trials today (all change events, grouped by nct_id)
        cur.execute(
            """
            SELECT
                tc.nct_id,
                t.brief_title,
                t.overall_status,
                t.lead_sponsor,
                JSON_AGG(
                    JSON_BUILD_OBJECT(
                        'change_type', tc.change_type,
                        'field_name',  tc.field_name,
                        'old_value',   tc.old_value,
                        'new_value',   tc.new_value,
                        'changed_at',  tc.changed_at
                    ) ORDER BY tc.changed_at
                ) AS changes
            FROM trial_changes tc
            JOIN trials t ON t.nct_id = tc.nct_id
            WHERE tc.change_type != 'NEW_TRIAL'
              AND DATE(tc.changed_at) = %s
            GROUP BY tc.nct_id, t.brief_title, t.overall_status, t.lead_sponsor
            ORDER BY MAX(tc.changed_at) DESC
            """,
            (today,)
        )
        updated_trials = [dict(r) for r in cur.fetchall()]

    return {
        "as_of":          datetime.now(timezone.utc).isoformat(),
        "new_trials":     new_trials,
        "updated_trials": updated_trials,
    }