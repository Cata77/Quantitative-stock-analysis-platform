-- P4 history: SEC filings and facts of the reconstructed index members (V035), for historical
-- scores. They are parsed in Python with the collector's rules (quant_research.sec_canonical,
-- checked against the facts Java stored) from bundles downloaded by quant_research.sec_history.
-- User decision 2026-12-11: a separate research pipeline; the collector, the security master and
-- the fundamentals tables stay unchanged. Only quant_research.sec_history writes these tables.
--
-- Times: accepted_at is EDGAR's acceptance time of the filing (when SEC made it public);
-- retrieved_at is when this pipeline downloaded it. Historical scores read accepted_at under the
-- policy approved by the user on 2026-12-11; the import never makes a filing known earlier than
-- its acceptance, and the download time is kept separately.

CREATE TABLE research.sec_collections (
    collection_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mapping_version VARCHAR(40) NOT NULL,
    parser_version VARCHAR(40) NOT NULL,
    filed_from DATE NOT NULL,
    filed_through DATE NOT NULL,
    retrieved_from TIMESTAMPTZ NOT NULL,
    retrieved_to TIMESTAMPTZ NOT NULL,
    manifest JSONB NOT NULL,
    evidence_sha256 CHAR(64) NOT NULL,
    issuer_count INTEGER NOT NULL,
    filing_count INTEGER NOT NULL,
    fact_count INTEGER NOT NULL,
    issues JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_sec_collection_evidence UNIQUE (mapping_version, evidence_sha256),
    CONSTRAINT ck_research_sec_collection_mapping
        CHECK (mapping_version IN ('sec-us-gaap-v1','sec-us-gaap-v2','sec-us-gaap-v3')),
    CONSTRAINT ck_research_sec_collection_dates
        CHECK (filed_from <= filed_through AND retrieved_from <= retrieved_to
            AND filed_through <= (retrieved_to AT TIME ZONE 'UTC')::date
            AND retrieved_to <= imported_at),
    CONSTRAINT ck_research_sec_collection_evidence CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_research_sec_collection_documents
        CHECK (jsonb_typeof(manifest) = 'object' AND jsonb_typeof(issues) = 'object'),
    CONSTRAINT ck_research_sec_collection_counts
        CHECK (issuer_count > 0 AND filing_count >= 0 AND fact_count >= 0)
);

CREATE TABLE research.sec_filings (
    collection_id UUID NOT NULL REFERENCES research.sec_collections(collection_id),
    cik VARCHAR(10) NOT NULL,
    accession VARCHAR(20) NOT NULL,
    revision_hash CHAR(64) NOT NULL,
    form VARCHAR(20) NOT NULL,
    fiscal_period_end DATE NOT NULL,
    filed_date DATE NOT NULL,
    accepted_at TIMESTAMPTZ NOT NULL,
    amends_accession VARCHAR(20),
    primary_document TEXT NOT NULL,
    sic VARCHAR(10) NOT NULL,
    source_sha256 CHAR(64) NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (collection_id, cik, accession),
    CONSTRAINT ck_research_sec_filing_identity
        CHECK (cik ~ '^[0-9]{10}$' AND accession ~ '^[0-9]{10}-[0-9]{2}-[0-9]{6}$'
            AND revision_hash ~ '^[0-9a-f]{64}$' AND source_sha256 ~ '^[0-9a-f]{64}$'
            AND form IN ('10-K','10-Q','10-K/A','10-Q/A')),
    CONSTRAINT ck_research_sec_filing_times
        CHECK (fiscal_period_end <= filed_date AND accepted_at <= retrieved_at),
    CONSTRAINT ck_research_sec_filing_amendment
        CHECK (amends_accession IS NULL OR (amends_accession <> accession AND form LIKE '%/A'))
);

CREATE INDEX idx_research_sec_filings_acceptance
    ON research.sec_filings (collection_id, cik, accepted_at);

CREATE TABLE research.sec_facts (
    collection_id UUID NOT NULL,
    cik VARCHAR(10) NOT NULL,
    accession VARCHAR(20) NOT NULL,
    source_fact_hash CHAR(64) NOT NULL,
    metric_code VARCHAR(80) REFERENCES fundamentals.metric_definitions(metric_code),
    taxonomy VARCHAR(40) NOT NULL,
    source_concept VARCHAR(160) NOT NULL,
    period_start DATE,
    period_end DATE NOT NULL,
    source_value NUMERIC NOT NULL,
    numeric_value NUMERIC,
    unit VARCHAR(20) NOT NULL,
    dimensions JSONB NOT NULL,
    source_context JSONB NOT NULL,
    priority INTEGER NOT NULL,
    quality_state VARCHAR(40) NOT NULL,
    PRIMARY KEY (collection_id, cik, accession, source_fact_hash),
    FOREIGN KEY (collection_id, cik, accession)
        REFERENCES research.sec_filings(collection_id, cik, accession),
    CONSTRAINT ck_research_sec_fact_quality
        CHECK (quality_state IN ('VALID','UNMAPPED','INVALID_UNIT','INVALID_PERIOD',
                'UNSUPPORTED_DIMENSIONS','INVALID_SIGN')
            AND (quality_state = 'VALID') = (numeric_value IS NOT NULL)
            AND (quality_state <> 'VALID' OR metric_code IS NOT NULL)),
    CONSTRAINT ck_research_sec_fact_period
        CHECK (period_start IS NULL OR period_start <= period_end),
    CONSTRAINT ck_research_sec_fact_documents
        CHECK (jsonb_typeof(dimensions) = 'object' AND jsonb_typeof(source_context) = 'object'
            AND source_fact_hash ~ '^[0-9a-f]{64}$')
);

CREATE INDEX idx_research_sec_facts_metric
    ON research.sec_facts (collection_id, cik, metric_code, period_end);

CREATE FUNCTION research.guard_sec_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'SEC collections are immutable; import a new collection';
END $$;

-- At commit, a collection holds exactly the filings and facts it declares.
CREATE FUNCTION research.check_sec_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE declared RECORD; filings INTEGER; facts INTEGER;
BEGIN
    SELECT c.filing_count, c.fact_count INTO declared FROM research.sec_collections c
        WHERE c.collection_id = NEW.collection_id;
    SELECT count(*) INTO filings FROM research.sec_filings f
        WHERE f.collection_id = NEW.collection_id;
    SELECT count(*) INTO facts FROM research.sec_facts f
        WHERE f.collection_id = NEW.collection_id;
    IF declared IS NULL OR filings IS DISTINCT FROM declared.filing_count
            OR facts IS DISTINCT FROM declared.fact_count THEN
        RAISE EXCEPTION 'SEC collection % has % filings and % facts, expected %',
            NEW.collection_id, filings, facts, declared;
    END IF;
    RETURN NULL;
END $$;

-- Filings and facts join only a collection created by the same transaction (its row version):
-- a committed collection cannot grow. One check per statement (a COPY of millions of facts),
-- not one per row; the count is then checked once, at commit, by the collection's trigger.
CREATE FUNCTION research.check_sec_collection_open() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (SELECT DISTINCT collection_id FROM inserted) i
        LEFT JOIN research.sec_collections c USING (collection_id)
        WHERE c.collection_id IS NULL
           OR c.xmin::text <> (pg_current_xact_id()::text::bigint % 4294967296)::text) THEN
        RAISE EXCEPTION 'SEC filings and facts are inserted with their collection, in one transaction';
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER guard_sec_collections
    BEFORE UPDATE OR DELETE ON research.sec_collections
    FOR EACH ROW EXECUTE FUNCTION research.guard_sec_collection();
CREATE TRIGGER guard_sec_filings
    BEFORE UPDATE OR DELETE ON research.sec_filings
    FOR EACH ROW EXECUTE FUNCTION research.guard_sec_collection();
CREATE TRIGGER guard_sec_facts
    BEFORE UPDATE OR DELETE ON research.sec_facts
    FOR EACH ROW EXECUTE FUNCTION research.guard_sec_collection();
CREATE TRIGGER guard_sec_collections_truncate
    BEFORE TRUNCATE ON research.sec_collections
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sec_collection();
CREATE TRIGGER guard_sec_filings_truncate
    BEFORE TRUNCATE ON research.sec_filings
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sec_collection();
CREATE TRIGGER guard_sec_facts_truncate
    BEFORE TRUNCATE ON research.sec_facts
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sec_collection();
CREATE TRIGGER check_sec_filings_open
    AFTER INSERT ON research.sec_filings REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_sec_collection_open();
CREATE TRIGGER check_sec_facts_open
    AFTER INSERT ON research.sec_facts REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_sec_collection_open();
CREATE CONSTRAINT TRIGGER check_sec_collection
    AFTER INSERT ON research.sec_collections DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION research.check_sec_collection();

REVOKE ALL ON research.sec_collections, research.sec_filings, research.sec_facts FROM PUBLIC;
GRANT SELECT, INSERT ON research.sec_collections, research.sec_filings, research.sec_facts
    TO quant_scoring;
GRANT SELECT ON research.sec_collections, research.sec_filings, research.sec_facts
    TO quant_research;
