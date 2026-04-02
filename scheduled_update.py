"""
scheduled_update.py
────────────────────
Run this once per day via cron or Task Scheduler.
It will:
  1. Check if ClinicalTrials.gov has new data since last run
  2. Fetch all newly registered trials
  3. Fetch all updated trials
  4. Run each through the comparator → write to DB
  5. Print a summary and exit

Cron example (runs daily at 10:00 AM UTC, after CT.gov's ~9AM update):
    0 10 * * * /path/to/.venv/bin/python /path/to/scheduled_update.py >> /var/log/ct_update.log 2>&1

Windows Task Scheduler:
    Program: uv
    Arguments: run scheduled_update.py
    Start in: D:\clinical_trial_monitoring_system
"""

import sys
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from db import init_schema, get_conn
from fetcher import get_db_timestamp, fetch_new_trials, fetch_updated_trials, parse_trial
from comparator import process_trial

# ── State file: track last successful run timestamp ───────────────────────────
# We store the last DB timestamp we processed so we can skip runs where
# ClinicalTrials.gov hasn't pushed new data yet.
STATE_FILE = Path(__file__).parent / ".last_run_state.json"


def load_state() -> dict:
    if STATE_FILE.exists():
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"last_db_timestamp": None}


def save_state(state: dict):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


# ── Main pipeline ──────────────────────────────────────────────────────────────
def run():
    run_start = datetime.now(timezone.utc)
    print(f"\n{'='*60}")
    print(f"[scheduler] Run started at {run_start.isoformat()}")
    print(f"{'='*60}")

    # ── Step 1: Check if CT.gov has fresh data ─────────────────────────────
    print("\n[Step 1] Checking ClinicalTrials.gov database timestamp...")
    current_db_ts = get_db_timestamp()
    print(f"  CT.gov last updated: {current_db_ts}")

    state = load_state()
    last_ts = state.get("last_db_timestamp")
    print(f"  Our last run used:   {last_ts or 'never'}")

    if current_db_ts == last_ts:
        print("\n[scheduler] CT.gov has not updated since last run. Nothing to do. Exiting.")
        sys.exit(0)

    # ── Step 2: Init DB schema (safe no-op if already exists) ─────────────
    print("\n[Step 2] Ensuring DB schema is up to date...")
    init_schema()

    # ── Step 3: Fetch from API ─────────────────────────────────────────────
    print("\n[Step 3] Fetching newly registered trials (last 1 day)...")
    new_raw = fetch_new_trials(days_back=1)

    print(f"\n[Step 3] Fetching recently updated trials (last 1 day)...")
    updated_raw = fetch_updated_trials(days_back=1)

    # Deduplicate: a trial might appear in both lists if it was registered AND
    # updated on the same day. Use a dict keyed by nct_id — last write wins
    # but since parse_trial is deterministic, it doesn't matter.
    combined: dict[str, dict] = {}
    for raw in new_raw + updated_raw:
        parsed = parse_trial(raw)
        nct_id = parsed.get("nct_id")
        if nct_id:
            combined[nct_id] = parsed

    total = len(combined)
    print(f"\n[Step 3] Total unique trials to process: {total}")

    # ── Step 4: Compare + write to DB ─────────────────────────────────────
    print(f"\n[Step 4] Processing trials...")
    conn = get_conn()

    counts = {"new": 0, "updated": 0, "no_change": 0, "skipped": 0, "error": 0}

    for i, (nct_id, parsed) in enumerate(combined.items(), 1):
        try:
            result = process_trial(parsed, conn)
            counts[result] = counts.get(result, 0) + 1

            # Progress log every 100 trials
            if i % 100 == 0 or i == total:
                print(f"  [{i}/{total}] new={counts['new']} "
                      f"updated={counts['updated']} "
                      f"no_change={counts['no_change']} "
                      f"errors={counts['error']}")
        except Exception as e:
            counts["error"] += 1
            print(f"  [ERROR] {nct_id}: {e}")
            conn.rollback()  # rollback this trial, continue with next

    conn.close()

    # ── Step 5: Save state + print summary ────────────────────────────────
    save_state({"last_db_timestamp": current_db_ts})

    run_end = datetime.now(timezone.utc)
    duration = (run_end - run_start).total_seconds()

    print(f"\n{'='*60}")
    print(f"[scheduler] Run complete in {duration:.1f}s")
    print(f"  New trials:       {counts['new']}")
    print(f"  Updated trials:   {counts['updated']}")
    print(f"  No changes:       {counts['no_change']}")
    print(f"  Errors:           {counts['error']}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    run()