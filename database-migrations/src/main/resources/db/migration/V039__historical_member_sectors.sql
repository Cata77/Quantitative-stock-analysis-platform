-- P4 history, pilot step 3: the GICS sector of every index member at every month-end, from the
-- Wikipedia list revisions live at that month-end (quant_research.sector_history). Production takes
-- the sector of an S&P 500 member from the S&P list and a reviewed sector for a Nasdaq-100 member
-- outside it; the history applies the same rule to the list of each month.
--
-- A row from a list keeps the revision and its timestamp: available_at, before the end of the
-- month-end day in New York. list_month names an earlier month-end list, used when the member is
-- missing from the month's own (removed before the effective date, a Nasdaq table without GICS).
-- A LOCAL_REVIEW row (infrastructure/reference-data/sector-history-reviews.json, kept with the
-- collection) is knowledge of today, not of the month: it has no revision and no available_at,
-- and its sector is NULL where no GICS source was found. Sector names are those of the GICS
-- structure of the time: Telecommunication Services until 2018-09, Real Estate from 2016-09.

CREATE TABLE research.sector_collections (
    collection_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sp500_reconstruction_id UUID NOT NULL
        REFERENCES research.membership_reconstructions(reconstruction_id),
    nasdaq100_reconstruction_id UUID NOT NULL
        REFERENCES research.membership_reconstructions(reconstruction_id),
    months_from DATE NOT NULL,
    months_through DATE NOT NULL,
    retrieved_from TIMESTAMPTZ NOT NULL,
    retrieved_to TIMESTAMPTZ NOT NULL,
    license TEXT NOT NULL,
    manifest JSONB NOT NULL,
    reviews JSONB NOT NULL,
    evidence_sha256 CHAR(64) NOT NULL,
    member_month_count INTEGER NOT NULL,
    validation JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_sector_collection_evidence UNIQUE (evidence_sha256),
    CONSTRAINT ck_research_sector_collection_dates
        CHECK (months_from <= months_through AND retrieved_from <= retrieved_to
            AND retrieved_to <= imported_at),
    CONSTRAINT ck_research_sector_collection_evidence CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_research_sector_collection_documents
        CHECK (jsonb_typeof(manifest) = 'object' AND jsonb_typeof(reviews) = 'object'
            AND jsonb_typeof(validation) = 'object'),
    CONSTRAINT ck_research_sector_collection_counts CHECK (member_month_count > 0)
);

CREATE TABLE research.member_sectors (
    collection_id UUID NOT NULL REFERENCES research.sector_collections(collection_id),
    month_end DATE NOT NULL,
    cik VARCHAR(10) NOT NULL,
    sector VARCHAR(40),
    listed_sector TEXT,
    source VARCHAR(20) NOT NULL,
    match VARCHAR(20) NOT NULL,
    revid BIGINT,
    available_at TIMESTAMPTZ,
    list_month DATE,
    PRIMARY KEY (collection_id, month_end, cik),
    CONSTRAINT ck_research_member_sector_cik CHECK (cik ~ '^[0-9]{10}$'),
    CONSTRAINT ck_research_member_sector_name CHECK (sector IS NULL OR sector IN (
        'Communication Services','Consumer Discretionary','Consumer Staples','Energy',
        'Financials','Health Care','Industrials','Information Technology','Materials',
        'Real Estate','Utilities','Telecommunication Services')),
    CONSTRAINT ck_research_member_sector_source CHECK (
        (source IN ('SP500','NASDAQ100_LIST','NASDAQ100_ARTICLE') AND match IN ('CIK','SYMBOL')
            AND sector IS NOT NULL AND listed_sector IS NOT NULL AND revid IS NOT NULL
            AND available_at IS NOT NULL
            AND available_at < ((month_end + 1)::timestamp AT TIME ZONE 'America/New_York')
            AND (list_month IS NULL OR list_month < month_end))
        OR (source = 'LOCAL_REVIEW' AND match IN ('REVIEW','CORRECTION') AND listed_sector IS NULL
            AND revid IS NULL AND available_at IS NULL AND list_month IS NULL
            AND (sector IS NOT NULL OR match = 'REVIEW')))
);

CREATE FUNCTION research.guard_sector_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Sector collections are immutable; import a new collection';
END $$;

-- At commit, a collection holds exactly one row for every member CIK at every month-end of its
-- range, in either of its two membership reconstructions (V035), and no other row.
CREATE FUNCTION research.check_sector_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE declared RECORD; stored INTEGER; missing INTEGER; extra INTEGER;
BEGIN
    SELECT * INTO declared FROM research.sector_collections c
        WHERE c.collection_id = NEW.collection_id;
    WITH expected AS (
        SELECT DISTINCT m.month_end, p.cik
        FROM (SELECT (date_trunc('month', d) + interval '1 month - 1 day')::date month_end
              FROM generate_series(declared.months_from, declared.months_through,
                                   interval '1 month') d) m
        JOIN research.membership_periods p
            ON p.reconstruction_id IN (declared.sp500_reconstruction_id,
                                       declared.nasdaq100_reconstruction_id)
           AND p.period_from <= m.month_end AND (p.period_to IS NULL OR m.month_end < p.period_to)
    ), stored_rows AS (
        SELECT s.month_end, s.cik FROM research.member_sectors s
        WHERE s.collection_id = NEW.collection_id
    )
    SELECT count(r.cik), count(*) FILTER (WHERE r.cik IS NULL),
           count(*) FILTER (WHERE e.cik IS NULL)
        INTO stored, missing, extra
        FROM expected e FULL JOIN stored_rows r ON r.month_end = e.month_end AND r.cik = e.cik;
    IF stored IS DISTINCT FROM declared.member_month_count OR missing <> 0 OR extra <> 0 THEN
        RAISE EXCEPTION 'Sector collection % has % rows (% member-months missing, % not members), expected %',
            NEW.collection_id, stored, missing, extra, declared.member_month_count;
    END IF;
    RETURN NULL;
END $$;

-- Rows join only a collection created by the same transaction: a committed one cannot grow.
CREATE FUNCTION research.check_sector_collection_open() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (SELECT DISTINCT collection_id FROM inserted) i
        LEFT JOIN research.sector_collections c USING (collection_id)
        WHERE c.collection_id IS NULL
           OR c.xmin::text <> (pg_current_xact_id()::text::bigint % 4294967296)::text) THEN
        RAISE EXCEPTION 'Member sectors are inserted with their collection, in one transaction';
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER guard_sector_collections
    BEFORE UPDATE OR DELETE ON research.sector_collections
    FOR EACH ROW EXECUTE FUNCTION research.guard_sector_collection();
CREATE TRIGGER guard_member_sectors
    BEFORE UPDATE OR DELETE ON research.member_sectors
    FOR EACH ROW EXECUTE FUNCTION research.guard_sector_collection();
CREATE TRIGGER guard_sector_collections_truncate
    BEFORE TRUNCATE ON research.sector_collections
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sector_collection();
CREATE TRIGGER guard_member_sectors_truncate
    BEFORE TRUNCATE ON research.member_sectors
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_sector_collection();
CREATE TRIGGER check_member_sectors_open
    AFTER INSERT ON research.member_sectors REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_sector_collection_open();
CREATE CONSTRAINT TRIGGER check_sector_collection
    AFTER INSERT ON research.sector_collections DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION research.check_sector_collection();

REVOKE ALL ON research.sector_collections, research.member_sectors FROM PUBLIC;
GRANT SELECT, INSERT ON research.sector_collections, research.member_sectors TO quant_scoring;
GRANT SELECT ON research.sector_collections, research.member_sectors TO quant_research;
