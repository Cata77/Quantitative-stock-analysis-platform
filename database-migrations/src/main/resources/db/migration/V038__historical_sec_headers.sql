-- P4 history, pilot step 4: the EDGAR header of every filing of an SEC collection (V036), for the
-- SIC of the filer on the day the filing was accepted. research.sec_filings.sic is the SIC that the
-- submissions API gave at download time, as the collector does for a current publication; for an
-- earlier date it is information from the future (a company that became a REIT later). The header
-- EDGAR disseminated at acceptance assigns the SIC of that day. Only quant_research.sec_profiles
-- writes these tables, after checking that every header belongs to its filing (accession, form,
-- acceptance time, the filer among the header's filers).
--
-- A member's profile at a date is the profile mapping (sec-sic-profiles-v2 in the pilot) applied
-- to the SIC of its latest filing accepted by then, as scoring-inputs.sql does in production.
-- assigned_sic is NULL when the header assigns none; no rule then maps the filing.

CREATE TABLE research.sec_header_collections (
    collection_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sec_collection_id UUID NOT NULL REFERENCES research.sec_collections(collection_id),
    profile_mapping VARCHAR(40) NOT NULL,
    retrieved_from TIMESTAMPTZ NOT NULL,
    retrieved_to TIMESTAMPTZ NOT NULL,
    manifest JSONB NOT NULL,
    evidence_sha256 CHAR(64) NOT NULL,
    filing_count INTEGER NOT NULL,
    validation JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_sec_header_collection_evidence UNIQUE (evidence_sha256),
    CONSTRAINT ck_research_sec_header_collection_mapping
        CHECK (profile_mapping IN ('sec-sic-profiles-v1','sec-sic-profiles-v2')),
    CONSTRAINT ck_research_sec_header_collection_dates
        CHECK (retrieved_from <= retrieved_to AND retrieved_to <= imported_at),
    CONSTRAINT ck_research_sec_header_collection_evidence CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_research_sec_header_collection_documents
        CHECK (jsonb_typeof(manifest) = 'object' AND jsonb_typeof(validation) = 'object'),
    CONSTRAINT ck_research_sec_header_collection_counts CHECK (filing_count > 0)
);

CREATE TABLE research.sec_filing_headers (
    collection_id UUID NOT NULL REFERENCES research.sec_header_collections(collection_id),
    sec_collection_id UUID NOT NULL,
    cik VARCHAR(10) NOT NULL,
    accession VARCHAR(20) NOT NULL,
    assigned_sic VARCHAR(4),
    conformed_name TEXT NOT NULL,
    header_sha256 CHAR(64) NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (collection_id, cik, accession),
    FOREIGN KEY (sec_collection_id, cik, accession)
        REFERENCES research.sec_filings(collection_id, cik, accession),
    CONSTRAINT ck_research_sec_filing_header_identity
        CHECK (header_sha256 ~ '^[0-9a-f]{64}$'
            AND (assigned_sic IS NULL OR assigned_sic ~ '^[0-9]{4}$'))
);

CREATE FUNCTION research.guard_sec_header_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'SEC header collections are immutable; import a new collection';
END $$;

-- At commit, a collection holds one header for every filing of its SEC collection, no more.
CREATE FUNCTION research.check_sec_header_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE declared RECORD; headers INTEGER; foreign_headers INTEGER; filings INTEGER;
BEGIN
    SELECT c.sec_collection_id, c.filing_count INTO declared
        FROM research.sec_header_collections c WHERE c.collection_id = NEW.collection_id;
    SELECT count(*), count(*) FILTER (WHERE h.sec_collection_id <> declared.sec_collection_id)
        INTO headers, foreign_headers
        FROM research.sec_filing_headers h WHERE h.collection_id = NEW.collection_id;
    SELECT count(*) INTO filings FROM research.sec_filings f
        WHERE f.collection_id = declared.sec_collection_id;
    IF headers IS DISTINCT FROM declared.filing_count OR filings IS DISTINCT FROM headers
            OR foreign_headers <> 0 THEN
        RAISE EXCEPTION 'SEC header collection % has % headers (% of another SEC collection), expected % for % filings',
            NEW.collection_id, headers, foreign_headers, declared.filing_count, filings;
    END IF;
    RETURN NULL;
END $$;

-- Headers join only a collection created by the same transaction: a committed one cannot grow.
CREATE FUNCTION research.check_sec_header_collection_open() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (SELECT DISTINCT collection_id FROM inserted) i
        LEFT JOIN research.sec_header_collections c USING (collection_id)
        WHERE c.collection_id IS NULL
           OR c.xmin::text <> (pg_current_xact_id()::text::bigint % 4294967296)::text) THEN
        RAISE EXCEPTION 'SEC headers are inserted with their collection, in one transaction';
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER guard_sec_header_collections
    BEFORE UPDATE OR DELETE ON research.sec_header_collections
    FOR EACH ROW EXECUTE FUNCTION research.guard_sec_header_collection();
CREATE TRIGGER guard_sec_filing_headers
    BEFORE UPDATE OR DELETE ON research.sec_filing_headers
    FOR EACH ROW EXECUTE FUNCTION research.guard_sec_header_collection();
CREATE TRIGGER guard_sec_header_collections_truncate
    BEFORE TRUNCATE ON research.sec_header_collections
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sec_header_collection();
CREATE TRIGGER guard_sec_filing_headers_truncate
    BEFORE TRUNCATE ON research.sec_filing_headers
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sec_header_collection();
CREATE TRIGGER check_sec_filing_headers_open
    AFTER INSERT ON research.sec_filing_headers REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_sec_header_collection_open();
CREATE CONSTRAINT TRIGGER check_sec_header_collection
    AFTER INSERT ON research.sec_header_collections DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION research.check_sec_header_collection();

REVOKE ALL ON research.sec_header_collections, research.sec_filing_headers FROM PUBLIC;
GRANT SELECT, INSERT ON research.sec_header_collections, research.sec_filing_headers
    TO quant_scoring;
GRANT SELECT ON research.sec_header_collections, research.sec_filing_headers TO quant_research;
