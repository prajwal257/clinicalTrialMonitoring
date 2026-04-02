# Clinical Trial Monitoring & Newsletter System

> An event-driven pipeline for detecting, tracking, and summarizing updates from ClinicalTrials.gov — with AI-generated digests delivered as a daily newsletter.

---

## What This Is

ClinicalTrials.gov registers tens of thousands of active studies at any given time, and the registry changes constantly. Trials shift status, enrollment numbers get revised, phases progress, and new studies appear every single day. There is no native notification system for these changes — you either check manually or you miss them.

This project automates that entirely. It polls the ClinicalTrials.gov API once daily, diffs every returned trial against what's stored in the database, records exactly what changed and when, and delivers a structured HTML newsletter summarized by a local LLM. Every change is preserved in a versioned history table, making the full timeline of any trial queryable through a FastAPI backend.

---

## System Architecture

### Prototype

![Prototype System Architecture](assets/prototype_architecture.png)

The prototype runs as a straight pipeline: scheduled fetch → PostgreSQL storage → field-level diff → Ollama summarization → HTML newsletter via SMTP.

### Enterprise Scale

![Enterprise System Architecture](assets/enterprise_architecture.png)

The enterprise design replaces each single-point-of-failure with a production-grade equivalent — cron becomes Airflow, direct DB writes become Kafka-backed event streams, and the application runs as horizontally-scaled pods behind Kong Gateway on Kubernetes.

---

## Newsletter Output

![Newsletter Preview](assets/newsletter_preview.png)

*Sample newsletter generated from the April 2, 2026 run — 10 trials, AI-summarized, delivered via Gmail SMTP.*

---

## Project Structure

```
clinical_trial_monitoring_system/
│
├── scheduled_update.py       # Daily job — fetches, diffs, writes to DB, exits
├── send_newsletter.py        # Orchestrator — fetch → summarize → build → send
├── main.py                   # FastAPI backend — all API endpoints
├── comparator.py             # Diff logic + DB write layer
├── fetcher.py                # ClinicalTrials.gov API client
├── db.py                     # Connection management + schema init
│
└── scripts/
    ├── fetch_summary.py      # Hits /summary/changes, returns top 10 by significance
    ├── llm_summarizer.py     # Calls Ollama once per trial, returns prose summaries
    ├── html_builder.py       # Compiles summaries into inline-styled HTML email
    └── mailer.py             # Gmail SMTP delivery + recipient management
```

**The separation is intentional.** `fetcher.py` only talks to the external API. `comparator.py` only talks to the database. `scripts/` only talks to the FastAPI backend. No module reaches across its boundary — which means each one is independently testable and replaceable.

---

## How It Works

### 1. Daily Ingestion (`scheduled_update.py`)

Runs once per day, after ClinicalTrials.gov's own nightly update settles (~09:00 UTC). The first thing it does is hit the `/version` endpoint and compare the returned `dataTimestamp` against the last recorded run. If the timestamp hasn't changed, the job exits immediately — no unnecessary API calls, no duplicate processing.

If there's fresh data, it fetches two separate query sets:
- Trials whose `StudyFirstPostDate` falls within the last day → new registrations
- Trials whose `LastUpdatePostDate` falls within the last day → existing trials with changes

Both use the Essie expression syntax (`AREA[LastUpdatePostDate]RANGE[date,MAX]`) rather than the broken `filter.lastUpdatePostDate` parameter from the classic API. Results are deduplicated by NCT ID before processing.

### 2. Storage — Three Tables, Not One

```
trials            → current state of every trial (upserted on each run)
trial_snapshots   → full JSON snapshot every time anything changes
trial_changes     → one row per changed field, per run (the timeline table)
```

The `trial_changes` table is the core of the system. Every row is one event: what field changed, from what value, to what value, at what time. This is what the timeline UI renders — one dot per row, ordered by `changed_at`.

The `trial_snapshots` table is the safety net. If the comparator ever has a bug and writes a wrong diff, you can reconstruct the correct state from the raw snapshot.

### 3. Change Detection (`comparator.py`)

Watches eight fields, not the entire record:

| Field | Change Type |
|---|---|
| `overall_status` | `STATUS_CHANGE` |
| `enrollment_count` | `ENROLLMENT_UPDATE` |
| `phases` | `PHASE_CHANGE` |
| `completion_date` | `DATE_CHANGE` |
| `start_date` | `DATE_CHANGE` |
| `lead_sponsor` | `SPONSOR_CHANGE` |
| `has_results` | `RESULTS_POSTED` |
| `brief_summary` | `DESCRIPTION_UPDATE` |

Not every field change is meaningful — a description reword should not generate the same alert as a trial moving from `RECRUITING` to `COMPLETED`. The watched field list is the explicit definition of "meaningful."

### 4. Summarization (`scripts/llm_summarizer.py`)

Calls a locally-running Qwen 2.5:4B model via Ollama once per trial. The model receives a structured prompt containing the trial title, current status, and a human-readable description of each detected change. It returns 2-3 sentences of editorial prose.

The LLM is used **only** for generating readable summaries — it is not involved in change detection, data validation, or any logic that affects correctness. If the model times out or fails, a fallback template kicks in and the newsletter still goes out.

### 5. Newsletter Generation (`scripts/html_builder.py`)

Assembles the final email using fully inline-styled HTML. Email clients strip external stylesheets and `<style>` blocks — every style rule has to be on the element itself. Each trial gets a card containing:

- Change type tags (e.g. `🔄 Status Change`, `👥 Enrollment Change`)
- The LLM-generated prose summary
- A before/after table for every changed field
- A direct link to the trial on ClinicalTrials.gov

### 6. Delivery (`scripts/mailer.py`)

Gmail SMTP with STARTTLS. Credentials are read from environment variables — never hardcoded. If the send fails entirely, the HTML is written to disk so the content is not lost.

---

## API Endpoints (`main.py`)

All endpoints served by FastAPI, running on `localhost:8000` by default.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Liveness check — returns DB trial count |
| `GET` | `/trials` | Paginated list of all tracked trials |
| `GET` | `/trials/{nct_id}` | Full current state of one trial |
| `GET` | `/trials/{nct_id}/timeline` | Ordered change history — what the timeline UI renders |
| `GET` | `/summary/today` | New + updated trials for today — consumed by the newsletter |
| `GET` | `/summary/changes?days=7` | All change events for the last N days |

The `/summary/today` endpoint is the integration point between the backend and everything downstream — the Next.js frontend and `send_newsletter.py` both consume it.

---

## Setup

### Prerequisites

- Python 3.12+
- PostgreSQL 14+
- [Ollama](https://ollama.com) with `qwen2.5:4b` pulled
- `uv` (recommended) or `pip`

### Install

```bash
git clone https://github.com/prajwal257/clinicalTrialMonitoring
cd clinicalTrialMonitoring

# using uv (recommended)
uv venv && uv pip install -r requirements.txt

# or pip
pip install httpx fastapi uvicorn psycopg2-binary
```

### Configure

```bash
# Database — edit db.py or set env vars
export DB_HOST=localhost
export DB_NAME=clinical_trials
export DB_USER=postgres
export DB_PASSWORD=yourpassword

# Newsletter sender (Gmail App Password)
# Get one at: myaccount.google.com/apppasswords
export NEWSLETTER_SENDER_EMAIL=you@gmail.com
export NEWSLETTER_SENDER_PASSWORD="xxxx xxxx xxxx xxxx"
```

Add your recipient email in `scripts/mailer.py`:
```python
RECIPIENTS = [
    {"name": "Your Name", "email": "your@email.com"},
]
```

### Create the database

```bash
psql -U postgres -c "CREATE DATABASE clinical_trials;"
```

Schema is created automatically on first run.

### Run Ollama

```bash
ollama pull qwen2.5:4b
ollama serve
```

---

## Usage

```bash
# Run the daily update (fetches from API, updates DB)
uv run scheduled_update.py

# Start the API server
uv run uvicorn main:app --reload --port 8000

# Preview the newsletter in browser (no email sent)
uv run send_newsletter.py --preview

# Send the newsletter
uv run send_newsletter.py

# Look back 3 days instead of 1
uv run send_newsletter.py --preview --days 3 --top 10

```

## DB Setup and Usage:
```bash
- DB Name: clinical_trials
- DB Command: psql -U postgres -d clinical_trials
- DB View Table: \dt
- DB Describe Table: \d <table_name>
- DB view data from the table: SELECT * FROM <table_name>

```

## Trade-offs

**Polling over webhooks.** ClinicalTrials.gov does not support push-based notifications. The `/version` timestamp check at the start of each run is a direct response to this — it avoids wasting API quota on days when the registry hasn't actually updated.

**LLM over rule-based summaries.** A rule-based system could produce "Status changed from RECRUITING to COMPLETED" — accurate, but not useful to someone who needs to quickly understand what that means for a trial they care about. The LLM adds the contextual layer that makes the newsletter worth reading. The trade-off is non-determinism, managed by running the model locally and keeping a template fallback.

**Eventual consistency over real-time.** The system processes a day's worth of changes in a single batch. For a daily newsletter delivered to researchers, a trial that changed at 2PM and gets reported the next morning has lost nothing meaningful. If the use case were clinical decision support or regulatory alerting, the architecture would need to change.

---

## Enterprise Considerations

The prototype makes deliberate simplifications that break at scale:

- The scheduler has no alerting — a missed run is silent
- The fetcher and comparator are synchronous — one slows the other
- PostgreSQL accepts direct connections — unsustainable beyond a handful of concurrent readers

The enterprise architecture (diagram above) addresses each of these:

| Prototype | Enterprise |
|---|---|
| cron | Apache Airflow (DAG history, SLA alerts, retry) |
| Synchronous pipeline | Apache Kafka (decoupled, replayable) |
| Direct DB writes | Debezium CDC (WAL-based change capture) |
| PostgreSQL | PostgreSQL + TimescaleDB + PgBouncer |
| No cache | Redis (1h TTL on `/summary/today`) |
| FastAPI direct | Kong Gateway + FastAPI (rate limiting, auth) |
| Gmail SMTP | AWS SES (bounce management, bulk delivery) |
| print() | Prometheus + Grafana + ELK stack |

The core abstractions — `fetcher`, `comparator`, `trial_changes` event log — are already designed to slot into this architecture without rewriting business logic.

---

## Future Enhancements

- **Personalized newsletters** — filter the daily digest per subscriber by therapeutic area, phase, or specific NCT IDs
- **RAG-based search** — query the historical change database in natural language ("show me oncology trials that completed enrollment in Q1")
- **Next.js dashboard** — timeline UI rendering the `trial_changes` table per trial as an interactive visual
- **Webhook support** — if ClinicalTrials.gov ever adds push notifications, the Kafka layer already provides the separation to swap polling out cleanly

---

## Tech Stack

![Python](https://img.shields.io/badge/Python-3.12-3572A5?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-336791?style=flat-square&logo=postgresql&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-Qwen2.5:4B-black?style=flat-square)
![httpx](https://img.shields.io/badge/httpx-async-informational?style=flat-square)

---

## Author

**Prajwal Dwivedi** — 2026

Case study write-up and full architecture documentation available in the repository.