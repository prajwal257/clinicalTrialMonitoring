"""
scripts/html_builder.py
────────────────────────
Takes the list of enriched trial summaries (from llm_summarizer)
and renders a clean, email-safe HTML newsletter.

No external template engine needed — plain f-strings keep dependencies minimal
and give full control over the output. Email HTML has to be inline-styled
(most mail clients strip <style> tags), so everything is inline here.
"""

from datetime import datetime, timezone

# ── Colors and style constants ─────────────────────────────────────────────────
COLORS = {
    "bg":              "#f4f7f9",
    "card_bg":         "#ffffff",
    "header_bg":       "#1a2e44",
    "header_text":     "#ffffff",
    "accent":          "#2196F3",
    "text_primary":    "#1a1a2e",
    "text_secondary":  "#555770",
    "border":          "#e0e6ed",
    "tag_bg":          "#e8f4fd",
    "tag_text":        "#1565C0",
    "status_active":   "#e8f5e9",
    "status_text":     "#2e7d32",
    "footer_bg":       "#1a2e44",
    "footer_text":     "#aab4be",
    "divider":         "#dde3ea",
}


# ── Status badge color map ─────────────────────────────────────────────────────
STATUS_COLORS = {
    "RECRUITING":           ("#e8f5e9", "#2e7d32"),
    "ACTIVE_NOT_RECRUITING":("#fff8e1", "#f57f17"),
    "COMPLETED":            ("#e3f2fd", "#1565c0"),
    "NOT_YET_RECRUITING":   ("#f3e5f5", "#6a1b9a"),
    "TERMINATED":           ("#fce4ec", "#c62828"),
    "WITHDRAWN":            ("#eeeeee", "#424242"),
    "ENROLLING_BY_INVITATION": ("#e0f2f1", "#00695c"),
}


def _status_badge(status: str) -> str:
    bg, fg = STATUS_COLORS.get(status, ("#eeeeee", "#333333"))
    label  = status.replace("_", " ").title()
    return (
        f'<span style="display:inline-block;padding:3px 10px;border-radius:12px;'
        f'background:{bg};color:{fg};font-size:11px;font-weight:600;'
        f'letter-spacing:0.5px;">{label}</span>'
    )


def _change_tag(label: str) -> str:
    return (
        f'<span style="display:inline-block;margin:2px 4px 2px 0;padding:3px 9px;'
        f'border-radius:10px;background:{COLORS["tag_bg"]};color:{COLORS["tag_text"]};'
        f'font-size:11px;font-weight:500;">{label}</span>'
    )


def _trial_card(trial: dict, index: int) -> str:
    """Renders one trial as an email-safe HTML card block."""
    nct_id      = trial["nct_id"]
    title       = trial["brief_title"] or "Untitled Study"
    status      = trial["overall_status"] or "UNKNOWN"
    llm_summary = trial.get("llm_summary", "")
    labels      = trial.get("change_labels", [])
    url         = trial.get("ct_gov_url", f"https://clinicaltrials.gov/study/{nct_id}")

    tags_html   = "".join(_change_tag(l) for l in labels)
    badge_html  = _status_badge(status)

    # Build the changes detail table
    changes_rows = ""
    for c in trial.get("changes", []):
        if c["change_type"] == "NEW_TRIAL":
            continue   # already captured by status badge
        if not c.get("field_name"):
            continue
        field   = c["field_name"].replace("_", " ").title()
        old_val = c.get("old_value") or "—"
        new_val = c.get("new_value") or "—"
        changes_rows += f"""
        <tr>
          <td style="padding:5px 8px;color:{COLORS['text_secondary']};
                     font-size:12px;border-bottom:1px solid {COLORS['divider']};">
            {field}
          </td>
          <td style="padding:5px 8px;font-size:12px;color:#c62828;
                     text-decoration:line-through;border-bottom:1px solid {COLORS['divider']};">
            {old_val}
          </td>
          <td style="padding:5px 8px;font-size:12px;color:#2e7d32;font-weight:600;
                     border-bottom:1px solid {COLORS['divider']};">
            {new_val}
          </td>
        </tr>"""

    changes_table = ""
    if changes_rows:
        changes_table = f"""
        <table style="width:100%;border-collapse:collapse;margin-top:12px;
                      border:1px solid {COLORS['border']};border-radius:6px;overflow:hidden;">
          <thead>
            <tr style="background:{COLORS['bg']};">
              <th style="padding:6px 8px;text-align:left;font-size:11px;
                         color:{COLORS['text_secondary']};font-weight:600;">Field</th>
              <th style="padding:6px 8px;text-align:left;font-size:11px;
                         color:{COLORS['text_secondary']};font-weight:600;">Previous</th>
              <th style="padding:6px 8px;text-align:left;font-size:11px;
                         color:{COLORS['text_secondary']};font-weight:600;">Updated</th>
            </tr>
          </thead>
          <tbody>{changes_rows}</tbody>
        </table>"""

    return f"""
    <!-- Trial Card #{index} -->
    <div style="background:{COLORS['card_bg']};border:1px solid {COLORS['border']};
                border-radius:10px;margin-bottom:20px;overflow:hidden;
                box-shadow:0 1px 4px rgba(0,0,0,0.06);">

      <!-- Card Header -->
      <div style="padding:16px 20px 12px;border-bottom:1px solid {COLORS['border']};">
        <div style="margin-bottom:8px;">{tags_html}</div>
        <h3 style="margin:0 0 6px;font-size:15px;font-weight:700;
                   color:{COLORS['text_primary']};line-height:1.4;">
          {title}
        </h3>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <code style="font-size:11px;color:{COLORS['text_secondary']};
                       background:{COLORS['bg']};padding:2px 7px;border-radius:4px;">
            {nct_id}
          </code>
          {badge_html}
        </div>
      </div>

      <!-- LLM Summary -->
      <div style="padding:14px 20px;">
        <p style="margin:0 0 4px;font-size:11px;font-weight:600;
                  color:{COLORS['text_secondary']};text-transform:uppercase;
                  letter-spacing:0.8px;">AI Summary</p>
        <p style="margin:0;font-size:13.5px;line-height:1.65;
                  color:{COLORS['text_primary']};">
          {llm_summary}
        </p>
        {changes_table}
      </div>

      <!-- Card Footer -->
      <div style="padding:10px 20px;background:{COLORS['bg']};
                  border-top:1px solid {COLORS['border']};">
        <a href="{url}"
           style="font-size:12px;color:{COLORS['accent']};text-decoration:none;
                  font-weight:600;">
          View on ClinicalTrials.gov →
        </a>
      </div>

    </div>"""


def build_newsletter_html(summaries: list[dict], date_str: str = None) -> str:
    """
    Takes all 10 trial summaries and composes the full newsletter HTML.
    Returns a complete HTML string ready to pass to mailer.py.
    """
    if not date_str:
        date_str = datetime.now(timezone.utc).strftime("%B %d, %Y")

    # Stats line
    total       = len(summaries)
    new_count   = sum(1 for t in summaries
                      if any(c["change_type"] == "NEW_TRIAL" for c in t["changes"]))
    update_count = total - new_count

    # Build all trial cards
    cards_html = "\n".join(
        _trial_card(trial, i + 1)
        for i, trial in enumerate(summaries)
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Clinical Trials Monitor — {date_str}</title>
</head>
<body style="margin:0;padding:0;background:{COLORS['bg']};
             font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">

  <div style="max-width:680px;margin:0 auto;padding:24px 16px;">

    <!-- Header -->
    <div style="background:{COLORS['header_bg']};border-radius:12px 12px 0 0;
                padding:28px 32px;text-align:center;">
      <p style="margin:0 0 4px;font-size:11px;color:#7fa8c9;font-weight:600;
                text-transform:uppercase;letter-spacing:1px;">
        Clinical Trials Monitor
      </p>
      <h1 style="margin:0 0 6px;font-size:24px;font-weight:700;
                 color:{COLORS['header_text']};">
        Daily Trials Digest
      </h1>
      <p style="margin:0;font-size:13px;color:#aab4be;">{date_str}</p>
    </div>

    <!-- Stats Bar -->
    <div style="background:#ffffff;border-left:1px solid {COLORS['border']};
                border-right:1px solid {COLORS['border']};
                padding:16px 32px;display:flex;gap:32px;">
      <div style="text-align:center;">
        <p style="margin:0;font-size:26px;font-weight:700;
                  color:{COLORS['accent']};">{total}</p>
        <p style="margin:0;font-size:11px;color:{COLORS['text_secondary']};
                  text-transform:uppercase;letter-spacing:0.5px;">
          Trials Featured
        </p>
      </div>
      <div style="width:1px;background:{COLORS['border']};"></div>
      <div style="text-align:center;">
        <p style="margin:0;font-size:26px;font-weight:700;color:#2e7d32;">{new_count}</p>
        <p style="margin:0;font-size:11px;color:{COLORS['text_secondary']};
                  text-transform:uppercase;letter-spacing:0.5px;">
          New Registrations
        </p>
      </div>
      <div style="width:1px;background:{COLORS['border']};"></div>
      <div style="text-align:center;">
        <p style="margin:0;font-size:26px;font-weight:700;color:#f57f17;">{update_count}</p>
        <p style="margin:0;font-size:11px;color:{COLORS['text_secondary']};
                  text-transform:uppercase;letter-spacing:0.5px;">
          Updates Detected
        </p>
      </div>
    </div>

    <!-- Intro -->
    <div style="background:#ffffff;border-left:1px solid {COLORS['border']};
                border-right:1px solid {COLORS['border']};
                padding:16px 32px 20px;border-bottom:2px solid {COLORS['accent']};">
      <p style="margin:0;font-size:13.5px;line-height:1.6;
                color:{COLORS['text_secondary']};">
        Below are the top {total} most significant clinical trial updates detected
        in the last 24 hours, ranked by change significance and summarized
        by AI for quick review.
      </p>
    </div>

    <!-- Trial Cards -->
    <div style="margin-top:20px;">
      {cards_html}
    </div>

    <!-- Footer -->
    <div style="background:{COLORS['footer_bg']};border-radius:0 0 12px 12px;
                padding:20px 32px;text-align:center;">
      <p style="margin:0 0 6px;font-size:12px;color:{COLORS['footer_text']};">
        Data sourced from
        <a href="https://clinicaltrials.gov"
           style="color:#7fa8c9;text-decoration:none;">ClinicalTrials.gov</a>
        · Summaries generated by Qwen2.5:4B via Ollama
      </p>
      <p style="margin:0;font-size:11px;color:#6a7d8e;">
        This digest is for informational purposes only.
        Always verify clinical trial details on the official registry.
      </p>
    </div>

  </div>
</body>
</html>"""