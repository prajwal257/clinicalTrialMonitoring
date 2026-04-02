"""
send_newsletter.py
───────────────────
Main orchestrator. Run this to generate and send the daily newsletter.

Usage:
    uv run send_newsletter.py              # send to all recipients
    uv run send_newsletter.py --preview    # save HTML locally, don't send email
    uv run send_newsletter.py --days 3     # look back 3 days instead of 1

Flow:
    1. Fetch top 10 changes from FastAPI /summary/changes
    2. Call Ollama (qwen2.5:4b) once per trial → individual summaries
    3. Build HTML newsletter from all summaries
    4. Send via Gmail SMTP (or save preview)
"""

import sys
import argparse
from datetime import datetime, timezone
from pathlib import Path

# ── Make scripts/ importable ───────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

from scripts.fetch_summary  import get_top_trials
from scripts.llm_summarizer import summarize_all
from scripts.html_builder   import build_newsletter_html
from scripts.mailer         import send_newsletter, save_html_preview


def parse_args():
    parser = argparse.ArgumentParser(description="Clinical Trials Newsletter Generator")
    parser.add_argument(
        "--preview", action="store_true",
        help="Save HTML preview locally instead of sending email"
    )
    parser.add_argument(
        "--days", type=int, default=1,
        help="How many days back to look for changes (default: 1)"
    )
    parser.add_argument(
        "--top", type=int, default=10,
        help="Number of trials to feature (default: 10)"
    )
    return parser.parse_args()


def run(days: int = 1, top_n: int = 10, preview: bool = False):
    start = datetime.now(timezone.utc)
    date_str = start.strftime("%B %d, %Y")

    print(f"\n{'='*60}")
    print(f"  Clinical Trials Newsletter — {date_str}")
    print(f"{'='*60}")

    # ── Step 1: Fetch ──────────────────────────────────────────────────────────
    print(f"\n[1/4] Fetching top {top_n} trials from last {days} day(s)...")
    try:
        trials = get_top_trials(days=days, top_n=top_n)
    except RuntimeError as e:
        print(f"\n[ERROR] {e}")
        sys.exit(1)

    if not trials:
        print("\n[newsletter] No changes found for this period. Nothing to send.")
        sys.exit(0)

    print(f"       → {len(trials)} trials selected for newsletter")

    # ── Step 2: Summarize via LLM ──────────────────────────────────────────────
    print(f"\n[2/4] Calling Ollama for individual trial summaries...")
    try:
        summaries = summarize_all(trials)
    except RuntimeError as e:
        print(f"\n[ERROR] {e}")
        sys.exit(1)

    # ── Step 3: Build HTML ─────────────────────────────────────────────────────
    print(f"\n[3/4] Building HTML newsletter...")
    html = build_newsletter_html(summaries, date_str=date_str)
    print(f"       → HTML generated ({len(html):,} characters)")

    # ── Step 4: Send or Preview ────────────────────────────────────────────────
    if preview:
        print(f"\n[4/4] Preview mode — saving HTML locally...")
        preview_path = f"newsletter_preview_{start.strftime('%Y%m%d')}.html"
        save_html_preview(html, path=preview_path)
    else:
        print(f"\n[4/4] Sending newsletter...")
        try:
            results = send_newsletter(html, date_str=date_str)
        except RuntimeError as e:
            print(f"\n[ERROR] Email failed: {e}")
            # Save preview as fallback so the content isn't lost
            fallback = f"newsletter_UNSENT_{start.strftime('%Y%m%d_%H%M')}.html"
            save_html_preview(html, path=fallback)
            print(f"       Newsletter saved locally as fallback: {fallback}")
            sys.exit(1)

    # ── Summary ────────────────────────────────────────────────────────────────
    elapsed = (datetime.now(timezone.utc) - start).total_seconds()
    print(f"\n{'='*60}")
    print(f"  Done in {elapsed:.1f}s")
    print(f"  Trials featured:   {len(summaries)}")
    if not preview:
        print(f"  Emails sent:       {len(results['sent'])}")
        if results['failed']:
            print(f"  Failed:            {results['failed']}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    args = parse_args()
    run(days=args.days, top_n=args.top, preview=args.preview)