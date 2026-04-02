import httpx
import time
from datetime import datetime, timedelta, timezone

BASE_URL  = "https://clinicaltrials.gov/api/v2/studies"
VERSION_URL = "https://clinicaltrials.gov/api/v2/version"

# ── Helpers ────────────────────────────────────────────────────────────────────
def get_db_timestamp() -> str:
    """
    Returns the last time ClinicalTrials.gov updated their database.
    Call this before a poll run — if it matches your last recorded timestamp,
    skip the entire run. No new data = no point fetching.
    """
    resp = httpx.get(VERSION_URL, timeout=10)
    resp.raise_for_status()
    return resp.json().get("dataTimestamp")  # e.g. "2026-04-01T09:00:05"


def _get(params: dict, retries: int = 3) -> dict:
    """
    Single GET with retry + exponential backoff on 429 / 5xx.
    All fetch functions go through here.
    """
    for attempt in range(retries):
        try:
            resp = httpx.get(BASE_URL, params=params, timeout=30)
            if resp.status_code == 429:
                wait = 60 * (attempt + 1)
                print(f"  [fetcher] Rate limited. Waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            if attempt == retries - 1:
                raise
            print(f"  [fetcher] HTTP {e.response.status_code}, retrying ({attempt+1}/{retries})...")
            time.sleep(5 * (attempt + 1))
    return {}


def fetch_all_pages(params: dict) -> list[dict]:
    """
    Paginate through every result page for a query.
    ClinicalTrials uses cursor-based pagination via nextPageToken.
    Returns flat list of all raw study objects.
    """
    all_studies = []
    page_token  = None
    page_num    = 1

    while True:
        if page_token:
            params["pageToken"] = page_token

        data = _get(params)
        studies = data.get("studies", [])
        all_studies.extend(studies)

        total = data.get("totalCount", "?")
        print(f"  [fetcher] Page {page_num}: got {len(studies)} studies "
              f"(total so far: {len(all_studies)} / {total})")

        page_token = data.get("nextPageToken")
        page_num  += 1

        if not page_token:
            break

        time.sleep(0.5)  # gentle on the API between pages

    return all_studies


def fetch_updated_trials(days_back: int = 1) -> list[dict]:
    """
    Fetch ALL trials whose lastUpdatePostDate falls within the last N days.
    These are trials that already exist but had changes pushed.
    days_back=1 is the standard daily job setting.
    """
    since = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%d")
    params = {
        "query.term": f"AREA[LastUpdatePostDate]RANGE[{since},MAX]",
        "pageSize":   1000,
        "format":     "json",
        "sort":       "LastUpdatePostDate:desc",
    }
    print(f"[fetcher] Fetching trials updated since {since}...")
    return fetch_all_pages(params)


def fetch_new_trials(days_back: int = 1) -> list[dict]:
    """
    Fetch trials whose StudyFirstPostDate is within the last N days.
    These are brand new registrations, not just updates.
    """
    since = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%d")
    params = {
        "query.term": f"AREA[StudyFirstPostDate]RANGE[{since},MAX]",
        "pageSize":   1000,
        "format":     "json",
        "sort":       "StudyFirstPostDate:desc",
    }
    print(f"[fetcher] Fetching trials first posted since {since}...")
    return fetch_all_pages(params)


def fetch_single_trial(nct_id: str) -> dict:
    """Fetch the complete record for one trial by NCT ID."""
    resp = httpx.get(f"{BASE_URL}/{nct_id}", params={"format": "json"}, timeout=30)
    resp.raise_for_status()
    return resp.json()


# ── Parser ─────────────────────────────────────────────────────────────────────
def parse_trial(study: dict) -> dict:
    """
    Flatten the deeply nested API response into a clean flat dict.
    This is the canonical shape used everywhere — DB, comparator, API responses.
    """
    proto   = study.get("protocolSection", {})
    ident   = proto.get("identificationModule", {})
    status  = proto.get("statusModule", {})
    design  = proto.get("designModule", {})
    desc    = proto.get("descriptionModule", {})
    eligib  = proto.get("eligibilityModule", {})
    sponsor = proto.get("sponsorCollaboratorsModule", {})

    return {
        "nct_id":             ident.get("nctId"),
        "brief_title":        ident.get("briefTitle"),
        "official_title":     ident.get("officialTitle"),
        "overall_status":     status.get("overallStatus"),
        "last_update_date":   status.get("lastUpdatePostDateStruct",  {}).get("date"),
        "first_posted_date":  status.get("studyFirstPostDateStruct",  {}).get("date"),
        "start_date":         status.get("startDateStruct",           {}).get("date"),
        "completion_date":    status.get("completionDateStruct",      {}).get("date"),
        "phases":             design.get("phases", []),
        "enrollment_count":   design.get("enrollmentInfo", {}).get("count"),
        "study_type":         design.get("studyType"),
        "brief_summary":      desc.get("briefSummary"),
        "min_age":            eligib.get("minimumAge"),
        "max_age":            eligib.get("maximumAge"),
        "sex":                eligib.get("sex"),
        "lead_sponsor":       sponsor.get("leadSponsor", {}).get("name"),
        "has_results":        study.get("hasResults", False),
    }