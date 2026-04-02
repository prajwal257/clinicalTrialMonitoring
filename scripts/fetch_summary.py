"""
scripts/fetch_summary.py
─────────────────────────
Calls the local FastAPI /summary/changes endpoint and returns
the top N changes, cleaned and ready for the LLM summarizer.
"""

import httpx
from datetime import datetime, timezone

# ── Config ─────────────────────────────────────────────────────────────────────
API_BASE_URL = "http://localhost:8000"
DEFAULT_DAYS = 1          # look back 1 day (daily newsletter)
TOP_N        = 10         # cap at 10 studies to control LLM calls + noise

# Priority order for change types — more significant changes bubble up first
CHANGE_PRIORITY = {
    "RESULTS_POSTED":    1,
    "STATUS_CHANGE":     2,
    "PHASE_CHANGE":      3,
    "ENROLLMENT_UPDATE": 4,
    "DATE_CHANGE":       5,
    "SPONSOR_CHANGE":    6,
    "DESCRIPTION_UPDATE":7,
    "NEW_TRIAL":         8,   # lowest priority — too many on cold start
}


def fetch_changes(days: int = DEFAULT_DAYS) -> list[dict]:
    """
    Hits GET /summary/changes?days={days} and returns raw JSON changes list.
    Raises on connection error so the caller can handle gracefully.
    """
    url = f"{API_BASE_URL}/summary/changes"
    try:
        resp = httpx.get(url, params={"days": days}, timeout=15)
        resp.raise_for_status()
    except httpx.ConnectError:
        raise RuntimeError(
            f"Could not connect to FastAPI at {API_BASE_URL}. "
            "Make sure `uvicorn main:app` is running."
        )

    data     = resp.json()
    changes  = data.get("changes", [])
    total    = data.get("total", 0)
    print(f"[fetch_summary] Received {total} change events from last {days} day(s)")
    return changes


def deduplicate_by_trial(changes: list[dict]) -> list[dict]:
    """
    Multiple change events can exist for the same nct_id
    (e.g. status changed AND enrollment updated in same day).
    Collapse them: keep one entry per trial, attach all its changes as a list.
    Result is one dict per unique trial with a 'changes' key.
    """
    trials: dict[str, dict] = {}

    for event in changes:
        nct_id = event["nct_id"]
        if nct_id not in trials:
            trials[nct_id] = {
                "nct_id":         nct_id,
                "brief_title":    event.get("brief_title"),
                "overall_status": event.get("overall_status"),
                "changes":        [],
                # Track highest priority change type for sorting
                "_priority":      CHANGE_PRIORITY.get(event["change_type"], 99),
            }

        trials[nct_id]["changes"].append({
            "change_type": event["change_type"],
            "field_name":  event.get("field_name"),
            "old_value":   event.get("old_value"),
            "new_value":   event.get("new_value"),
            "changed_at":  event.get("changed_at"),
        })

        # Update priority to the most significant change seen for this trial
        p = CHANGE_PRIORITY.get(event["change_type"], 99)
        if p < trials[nct_id]["_priority"]:
            trials[nct_id]["_priority"] = p

    return list(trials.values())


def get_top_trials(days: int = DEFAULT_DAYS, top_n: int = TOP_N) -> list[dict]:
    """
    Main entry point called by send_newsletter.py.

    1. Fetches all changes from the API
    2. Deduplicates to one entry per trial
    3. Sorts by change significance (status changes > new trials etc.)
    4. Returns top N

    Each returned dict looks like:
    {
        "nct_id":         "NCT07252739",
        "brief_title":    "KEYMAKER-U01 ...",
        "overall_status": "RECRUITING",
        "changes": [
            {
                "change_type": "STATUS_CHANGE",
                "field_name":  "overall_status",
                "old_value":   "NOT_YET_RECRUITING",
                "new_value":   "RECRUITING",
                "changed_at":  "2026-04-02T..."
            }
        ]
    }
    """
    raw      = fetch_changes(days)
    per_trial = deduplicate_by_trial(raw)

    # Sort by significance then take top N
    per_trial.sort(key=lambda t: t["_priority"])
    selected = per_trial[:top_n]

    # Clean up internal sort key
    for t in selected:
        del t["_priority"]

    print(f"[fetch_summary] Deduplicated to {len(per_trial)} unique trials, "
          f"selected top {len(selected)}")
    return selected