-- Current state of every trial (upserted on each poll)
CREATE TABLE trials (
    nct_id              TEXT PRIMARY KEY,
    brief_title         TEXT,
    official_title      TEXT,
    overall_status      TEXT,
    phases              TEXT[],         -- postgres array, e.g. {PHASE2,PHASE3}
    enrollment_count    INTEGER,
    study_type          TEXT,
    lead_sponsor        TEXT,
    start_date          DATE,
    completion_date     DATE,
    first_posted_date   DATE,
    last_update_date    DATE,
    min_age             TEXT,
    max_age             TEXT,
    sex                 TEXT,
    brief_summary       TEXT,
    has_results         BOOLEAN,
    
    -- Internal tracking
    first_seen_at       TIMESTAMPTZ DEFAULT NOW(),  -- when WE first picked it up
    last_synced_at      TIMESTAMPTZ DEFAULT NOW()   -- when we last polled it
);

-- Full raw snapshot every time we detect any change
-- Never update, only insert. This is your safety net.
CREATE TABLE trial_snapshots (
    id                  BIGSERIAL PRIMARY KEY,
    nct_id              TEXT NOT NULL REFERENCES trials(nct_id),
    snapshot_data       JSONB NOT NULL,     -- entire parsed_trial dict dumped as JSON
    captured_at         TIMESTAMPTZ DEFAULT NOW(),
    trigger             TEXT                -- 'NEW_TRIAL' | 'UPDATE_DETECTED' | 'MANUAL'
);

-- One row per changed field per poll cycle — this is what renders the timeline
CREATE TABLE trial_changes (
    id                  BIGSERIAL PRIMARY KEY,
    nct_id              TEXT NOT NULL REFERENCES trials(nct_id),
    changed_at          TIMESTAMPTZ DEFAULT NOW(),
    
    change_type         TEXT NOT NULL,  -- 'NEW_TRIAL' | 'STATUS_CHANGE' | 'ENROLLMENT_UPDATE'
                                        -- | 'PHASE_CHANGE' | 'DATE_CHANGE' | 'SPONSOR_CHANGE'
                                        -- | 'RESULTS_POSTED' | 'OTHER_UPDATE'
    field_name          TEXT,           -- e.g. 'overall_status'
    old_value           TEXT,           -- e.g. 'RECRUITING'
    new_value           TEXT,           -- e.g. 'COMPLETED'
    
    snapshot_id         BIGINT REFERENCES trial_snapshots(id)  -- link back to full snapshot
);

-- Indexes for timeline queries
CREATE INDEX idx_changes_nct_id     ON trial_changes(nct_id);
CREATE INDEX idx_changes_changed_at ON trial_changes(changed_at DESC);
CREATE INDEX idx_changes_type       ON trial_changes(change_type);
CREATE INDEX idx_snapshots_nct_id   ON trial_snapshots(nct_id);