CREATE TABLE IF NOT EXISTS incidents (
    incident_id SERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    suspected_service TEXT NOT NULL,
    suspected_fault TEXT NOT NULL,
    confidence NUMERIC(4, 3) NOT NULL,
    runbook_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    resolved_at TIMESTAMPTZ
);
-- started_at: first matching log line in the window.
-- detected_at: when triage ran. resolved_at: NULL while open; set by
-- remediation/remediate.py when an auto-remediation runs, or by hand:
--   UPDATE incidents SET resolved_at = now() WHERE incident_id = N;
CREATE INDEX IF NOT EXISTS incidents_open_idx
    ON incidents (detected_at) WHERE resolved_at IS NULL;
