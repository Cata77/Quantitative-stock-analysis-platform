-- P4: S&P 500 and Nasdaq-100 membership reconstructed from dated public changes (Wikipedia,
-- CC BY-SA 4.0) and linked to SEC issuers (CIK, CUSIP). quant_research.membership_import writes
-- it only when the validation reports pass (reconstruction, Alpaca bars, issuer identity).
--
-- Research data for backtests. The collector, the monthly publication and the web backend keep
-- reading reference.universe_snapshots, which this migration does not change. A row is an
-- observation made when its sources were retrieved (sources_retrieved_at): importing it does not
-- make the membership known at an earlier time.
--
-- A reconstruction covers one universe and one set of evidence files, and is immutable: a
-- correction is a new reconstruction. A period is the half-open range [period_from, period_to) of
-- one ticker under one issuer. Several periods split a membership interval where the ticker passed
-- to another issuer. A NULL end means a member at the anchor date, the revision date of the current
-- list. from_history_start marks intervals already open at history_from: members since at least
-- then, not additions on that day.
CREATE TABLE research.membership_reconstructions (
    reconstruction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    universe_id UUID NOT NULL REFERENCES reference.universes(universe_id),
    method VARCHAR(60) NOT NULL,
    history_from DATE NOT NULL,
    anchor_date DATE NOT NULL,
    sources_retrieved_at TIMESTAMPTZ NOT NULL,
    source_pages JSONB NOT NULL,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    artifacts JSONB NOT NULL,
    evidence_sha256 CHAR(64) NOT NULL,
    validation JSONB NOT NULL,
    interval_count INTEGER NOT NULL,
    period_count INTEGER NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_membership_reconstruction_evidence
        UNIQUE (universe_id, evidence_sha256),
    CONSTRAINT ck_research_membership_reconstruction_method
        CHECK (method IN ('WIKIPEDIA_CHANGES_SEC_IDENTITY_V1')),
    CONSTRAINT ck_research_membership_reconstruction_dates
        CHECK (anchor_date > history_from
            AND anchor_date <= (sources_retrieved_at AT TIME ZONE 'UTC')::date
            AND sources_retrieved_at <= imported_at),
    CONSTRAINT ck_research_membership_reconstruction_evidence
        CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_research_membership_reconstruction_documents
        CHECK (jsonb_typeof(source_pages) = 'array' AND jsonb_array_length(source_pages) > 0
            AND jsonb_typeof(artifacts) = 'object' AND jsonb_typeof(validation) = 'object'),
    CONSTRAINT ck_research_membership_reconstruction_counts
        CHECK (interval_count > 0 AND period_count >= interval_count)
);

CREATE TABLE research.membership_periods (
    reconstruction_id UUID NOT NULL
        REFERENCES research.membership_reconstructions(reconstruction_id),
    source_symbol VARCHAR(32) NOT NULL,
    interval_from DATE NOT NULL,
    interval_to DATE,
    from_history_start BOOLEAN NOT NULL,
    period_from DATE NOT NULL,
    period_to DATE,
    cik VARCHAR(10) NOT NULL,
    cik_source VARCHAR(100) NOT NULL,
    identity_flags TEXT[] NOT NULL,
    reviewed_flags TEXT[] NOT NULL,
    sec_name TEXT NOT NULL,
    index_name TEXT,
    cusip VARCHAR(9),
    cusip_status VARCHAR(20) NOT NULL,
    cusip_timeline JSONB NOT NULL,
    cusip_flags TEXT[] NOT NULL,
    PRIMARY KEY (reconstruction_id, source_symbol, period_from),
    CONSTRAINT ck_research_membership_period_symbol
        CHECK (source_symbol ~ '^[A-Z0-9][A-Z0-9.\-]*$'),
    CONSTRAINT ck_research_membership_period_cik
        CHECK (cik ~ '^[0-9]{10}$'),
    CONSTRAINT ck_research_membership_period_ranges
        CHECK ((interval_to IS NULL OR interval_to > interval_from)
            AND (period_to IS NULL OR period_to > period_from)
            AND period_from >= interval_from
            AND (interval_to IS NULL OR (period_to IS NOT NULL AND period_to <= interval_to))),
    CONSTRAINT ck_research_membership_period_reviewed_flags
        CHECK (reviewed_flags <@ identity_flags),
    CONSTRAINT ck_research_membership_period_cusip
        CHECK (cusip IS NULL OR cusip ~ '^[0-9A-Z]{8}[0-9]$'),
    CONSTRAINT ck_research_membership_period_cusip_status
        CHECK (cusip_status IN ('SINGLE','SEQUENTIAL','CONCURRENT','SHARED_CIK','PROVIDER','NONE')
            AND (cusip_status NOT IN ('SINGLE','PROVIDER') OR cusip IS NOT NULL)
            AND (cusip_status NOT IN ('SEQUENTIAL','CONCURRENT','NONE') OR cusip IS NULL)),
    CONSTRAINT ck_research_membership_period_cusip_timeline
        CHECK (jsonb_typeof(cusip_timeline) = 'array')
);

CREATE INDEX idx_research_membership_periods_cik
    ON research.membership_periods (cik, period_from);

-- Immutable once imported. A reconstruction and its periods are written in one transaction; at
-- commit the stored periods must be exactly period_count, so a later insert is refused too.
CREATE FUNCTION research.guard_membership_reconstruction() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Membership reconstructions are immutable; import a new reconstruction';
END $$;

CREATE FUNCTION research.check_membership_reconstruction() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE expected INTEGER; stored INTEGER;
BEGIN
    SELECT r.period_count INTO expected FROM research.membership_reconstructions r
        WHERE r.reconstruction_id = NEW.reconstruction_id;
    SELECT count(*) INTO stored FROM research.membership_periods p
        WHERE p.reconstruction_id = NEW.reconstruction_id;
    IF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'Membership reconstruction % has % periods, expected %',
            NEW.reconstruction_id, stored, expected;
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER guard_membership_reconstructions
    BEFORE UPDATE OR DELETE ON research.membership_reconstructions
    FOR EACH ROW EXECUTE FUNCTION research.guard_membership_reconstruction();
CREATE TRIGGER guard_membership_periods
    BEFORE UPDATE OR DELETE ON research.membership_periods
    FOR EACH ROW EXECUTE FUNCTION research.guard_membership_reconstruction();
CREATE CONSTRAINT TRIGGER check_membership_reconstruction
    AFTER INSERT ON research.membership_reconstructions DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION research.check_membership_reconstruction();
CREATE CONSTRAINT TRIGGER check_membership_periods
    AFTER INSERT ON research.membership_periods DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION research.check_membership_reconstruction();

-- The importer writes as the Python publisher; research reads. The web backend does not use it,
-- and R__security_grants keeps it out after its schema-wide grant.
REVOKE ALL ON research.membership_reconstructions, research.membership_periods FROM PUBLIC;
GRANT SELECT, INSERT ON research.membership_reconstructions, research.membership_periods
    TO quant_scoring;
GRANT SELECT ON research.membership_reconstructions, research.membership_periods
    TO quant_research;
-- The trigger functions cannot be called directly; R__security_grants revokes PUBLIC execution
-- in the schema, as for the other guards.
