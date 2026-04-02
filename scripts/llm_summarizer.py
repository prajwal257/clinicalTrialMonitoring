"""
scripts/llm_summarizer.py
──────────────────────────
Calls local Ollama (qwen3.5:4b) once per trial to generate
a human-readable summary of what changed and why it matters.
Returns structured summary dicts that html_builder.py consumes.
"""

import httpx
import json
import time

# ── Config ─────────────────────────────────────────────────────────────────────
OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_MODEL    = "qwen3.5:4b"    # ollama pull qwen3.5:4b
OLLAMA_TIMEOUT  = 120             # seconds — local model can be slow

# Friendly labels for the email
CHANGE_TYPE_LABELS = {
    "NEW_TRIAL":          "🆕 Newly Registered",
    "STATUS_CHANGE":      "🔄 Status Change",
    "PHASE_CHANGE":       "📈 Phase Update",
    "ENROLLMENT_UPDATE":  "👥 Enrollment Change",
    "DATE_CHANGE":        "📅 Timeline Update",
    "SPONSOR_CHANGE":     "🏢 Sponsor Change",
    "RESULTS_POSTED":     "📊 Results Posted",
    "DESCRIPTION_UPDATE": "📝 Description Updated",
}


def _build_prompt(trial: dict) -> str:
    """
    Constructs the prompt sent to the LLM for one trial.
    Keep it tight — small model, so clear and specific instructions matter.
    """
    changes_text = ""
    for c in trial["changes"]:
        ctype = c["change_type"]
        if ctype == "NEW_TRIAL":
            changes_text += f"- Trial was newly registered with status: {c['new_value']}\n"
        elif c["field_name"]:
            changes_text += (
                f"- {c['field_name'].replace('_', ' ').title()} changed "
                f"from '{c['old_value']}' to '{c['new_value']}'\n"
            )

    prompt = f"""You are a clinical research newsletter writer. 
Write a concise 2-3 sentence summary about this clinical trial update for healthcare professionals.
Be factual, specific, and explain why this change is significant. Do not add headers or bullet points.
Write in plain flowing prose only.

Trial ID: {trial['nct_id']}
Title: {trial['brief_title']}
Current Status: {trial['overall_status']}
Changes detected:
{changes_text}

Write the summary now:"""

    return prompt


def _call_ollama(prompt: str, retries: int = 2) -> str:
    """
    Calls Ollama /api/generate and returns the response text.
    Uses non-streaming mode for simplicity.
    """
    payload = {
        "model":  OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.3,   # low temp = more factual, less hallucination
            "num_predict": 200,   # cap output tokens — we want short summaries
        }
    }

    for attempt in range(retries + 1):
        try:
            resp = httpx.post(
                f"{OLLAMA_BASE_URL}/api/generate",
                json=payload,
                timeout=OLLAMA_TIMEOUT
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("response", "").strip()

        except httpx.ConnectError:
            raise RuntimeError(
                f"Cannot reach Ollama at {OLLAMA_BASE_URL}. "
                "Make sure Ollama is running: `ollama serve`"
            )
        except httpx.TimeoutException:
            if attempt < retries:
                print(f"  [llm] Timeout on attempt {attempt+1}, retrying...")
                time.sleep(5)
            else:
                print(f"  [llm] All retries exhausted, using fallback summary")
                return _fallback_summary(prompt)
        except Exception as e:
            print(f"  [llm] Unexpected error: {e}")
            return _fallback_summary(prompt)

    return _fallback_summary(prompt)


def _fallback_summary(trial_context: str) -> str:
    """
    If the LLM fails for any reason, return a safe template-based summary
    so the newsletter still goes out.
    """
    return (
        "This trial has been updated with new information. "
        "Please refer to ClinicalTrials.gov for complete details."
    )


def summarize_trial(trial: dict) -> dict:
    """
    Takes one trial dict (from fetch_summary.get_top_trials),
    calls the LLM, returns an enriched dict ready for html_builder.

    Returns:
    {
        "nct_id":         "NCT07252739",
        "brief_title":    "...",
        "overall_status": "RECRUITING",
        "changes":        [...],          # original change events
        "change_labels":  ["🔄 Status Change", ...],   # human-readable
        "llm_summary":    "The KEYMAKER-U01 trial has transitioned...",
        "ct_gov_url":     "https://clinicaltrials.gov/study/NCT07252739"
    }
    """
    nct_id = trial["nct_id"]
    print(f"  [llm] Summarizing {nct_id}: {trial['brief_title'][:55]}...")

    prompt      = _build_prompt(trial)
    llm_summary = _call_ollama(prompt)

    # Unique human-readable change labels for this trial
    seen   = set()
    labels = []
    for c in trial["changes"]:
        label = CHANGE_TYPE_LABELS.get(c["change_type"], c["change_type"])
        if label not in seen:
            labels.append(label)
            seen.add(label)

    return {
        **trial,
        "change_labels": labels,
        "llm_summary":   llm_summary,
        "ct_gov_url":    f"https://clinicaltrials.gov/study/{nct_id}",
    }


def summarize_all(trials: list[dict]) -> list[dict]:
    """
    Runs summarize_trial for each trial sequentially.
    Sequential is intentional — local Ollama can't handle parallel requests well
    and we only have 10 trials so speed isn't a concern here.
    """
    summaries = []
    total     = len(trials)

    print(f"\n[llm_summarizer] Generating summaries for {total} trials...")
    for i, trial in enumerate(trials, 1):
        print(f"  [{i}/{total}]", end=" ")
        summary = summarize_trial(trial)
        summaries.append(summary)

    print(f"[llm_summarizer] Done. {len(summaries)} summaries generated.\n")
    return summaries