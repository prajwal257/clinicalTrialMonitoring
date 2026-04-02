import httpx
import json
from datetime import datetime, timedelta

BASE_URL = "https://clinicaltrials.gov/api/v2/studies"
VERSION_URL = "https://clinicaltrials.gov/api/v2/version"


def get_db_last_updated() -> str:
    """
    Check when ClinicalTrials.gov last updated their database.
    Call this FIRST in your scheduler — only proceed if date changed since last run.
    This saves you from wasting API calls on a day they haven't updated yet.
    """
    resp = httpx.get(VERSION_URL, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    print(f"API version: {data.get('apiVersion')}")
    print(f"DB last updated: {data.get('dataTimestamp')}")
    return data.get("dataTimestamp")


def fetch_recently_updated_trials(days_back: int = 1, page_size: int = 10) -> dict:
    """
    Fetch all trials updated in the last N days.
    Uses Essie expression syntax via query.term — this is the correct v2 way.
    """
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    params = {
        # Essie expression: trials updated from since_date to present
        "query.term": f"AREA[LastUpdatePostDate]RANGE[{since_date},MAX]",
        "pageSize": page_size,
        "format": "json",
        "sort": "LastUpdatePostDate:desc",  # newest updates first
    }

    resp = httpx.get(BASE_URL, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch_newly_registered_trials(days_back: int = 1, page_size: int = 10) -> dict:
    """
    Fetch trials that were FIRST posted in the last N days.
    This is how you detect NEW trials vs just updated ones.
    """
    since_date = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    params = {
        "query.term": f"AREA[StudyFirstPostDate]RANGE[{since_date},MAX]",
        "pageSize": page_size,
        "format": "json",
        "sort": "StudyFirstPostDate:desc",
    }

    resp = httpx.get(BASE_URL, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch_single_trial(nct_id: str) -> dict:
    """Fetch complete data for one trial. Use this to get full snapshot before storing."""
    resp = httpx.get(f"{BASE_URL}/{nct_id}", params={"format": "json"}, timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch_all_pages(params: dict) -> list:
    """
    Paginate through ALL results for a query.
    ClinicalTrials uses cursor-based pagination via nextPageToken.
    Use this in production — a single day's updates can be thousands of records.
    """
    all_studies = []
    page_token = None

    while True:
        if page_token:
            params["pageToken"] = page_token

        resp = httpx.get(BASE_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        studies = data.get("studies", [])
        all_studies.extend(studies)

        page_token = data.get("nextPageToken")
        print(f"  Fetched {len(all_studies)} / {data.get('totalCount', '?')} trials...")

        if not page_token:
            break

    return all_studies


def parse_trial(study: dict) -> dict:
    """
    Flatten the nested response into a clean dict for DB storage and diffing.
    Only the fields that matter for change detection.
    """
    proto = study.get("protocolSection", {})

    ident   = proto.get("identificationModule", {})
    status  = proto.get("statusModule", {})
    design  = proto.get("designModule", {})
    desc    = proto.get("descriptionModule", {})
    eligib  = proto.get("eligibilityModule", {})
    sponsor = proto.get("sponsorCollaboratorsModule", {})

    return {
        # Identity
        "nct_id":               ident.get("nctId"),
        "brief_title":          ident.get("briefTitle"),
        "official_title":       ident.get("officialTitle"),

        # Status — MOST IMPORTANT for change detection
        "overall_status":       status.get("overallStatus"),
        "last_update_date":     status.get("lastUpdatePostDateStruct", {}).get("date"),
        "first_posted_date":    status.get("studyFirstPostDateStruct", {}).get("date"),
        "start_date":           status.get("startDateStruct", {}).get("date"),
        "completion_date":      status.get("completionDateStruct", {}).get("date"),

        # Design — second most important
        "phases":               design.get("phases", []),         # list e.g. ["PHASE2"]
        "enrollment_count":     design.get("enrollmentInfo", {}).get("count"),
        "study_type":           design.get("studyType"),

        # Description
        "brief_summary":        desc.get("briefSummary"),

        # Eligibility
        "min_age":              eligib.get("minimumAge"),
        "max_age":              eligib.get("maximumAge"),
        "sex":                  eligib.get("sex"),

        # Sponsor
        "lead_sponsor":         sponsor.get("leadSponsor", {}).get("name"),

        # Results flag
        "has_results":          study.get("hasResults", False),
    }


# ─── MAIN TEST ────────────────────────────────────────────────────────────────

if __name__ == "__main__":

    # 1. Check DB freshness — your scheduler should do this first
    print("=" * 60)
    print("STEP 1: DB Version Check")
    print("=" * 60)
    get_db_last_updated()

    # 2. Fetch newly REGISTERED trials (brand new to the system)
    print("\n" + "=" * 60)
    print("STEP 2: Newly Registered Trials (last 7 days)")
    print("=" * 60)
    new_data = fetch_newly_registered_trials(days_back=7, page_size=3)
    print(f"Total new trials in last 7 days: {new_data.get('totalCount')}")
    for study in new_data.get("studies", []):
        parsed = parse_trial(study)
        print(json.dumps(parsed, indent=2))
        print("-" * 40)

    # 3. Fetch recently UPDATED trials (existing trials that changed)
    print("\n" + "=" * 60)
    print("STEP 3: Recently Updated Trials (last 1 day)")
    print("=" * 60)
    updated_data = fetch_recently_updated_trials(days_back=1, page_size=3)
    print(f"Total updated trials today: {updated_data.get('totalCount')}")
    for study in updated_data.get("studies", []):
        parsed = parse_trial(study)
        print(json.dumps(parsed, indent=2))
        print("-" * 40)

    # 4. Single trial deep fetch
    print("\n" + "=" * 60)
    print("STEP 4: Single Trial Full Fetch")
    print("=" * 60)
    single = fetch_single_trial("NCT04280705")  # famous remdesivir COVID trial
    print(json.dumps(parse_trial(single), indent=2))