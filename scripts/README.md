# Always preview first — opens an HTML file in browser, no email sent
uv run send_newsletter.py --preview

# Once happy, actually send it
uv run send_newsletter.py

# Look back 3 days instead of 1 (useful for testing)
uv run send_newsletter.py --preview --days 3
```

---

## What Happens Internally
```
fetch_summary.py  → hits /summary/changes → deduplicates to 1 entry per trial
                    → sorts by significance (RESULTS_POSTED first, NEW_TRIAL last)
                    → returns top 10

llm_summarizer.py → loops over 10 trials, one Ollama call each
                    → if Ollama times out on any trial, uses a fallback string
                    → never crashes the whole newsletter over one bad LLM call

html_builder.py   → builds fully inline-styled HTML (required for email clients)
                    → each trial gets a card with: change tags, LLM summary,
                       before/after table for field changes, CT.gov link

mailer.py         → Gmail SMTP with STARTTLS
                    → if email fails entirely, saves the HTML locally so content isn't lost