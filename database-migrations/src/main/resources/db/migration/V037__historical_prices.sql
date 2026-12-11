-- P4 history: daily prices and corporate actions of the reconstructed index members (V035), for
-- historical scores and forward returns. quant_research.price_history downloads Alpaca's raw SIP
-- bars and corporate actions and computes the adjustment itself: Alpaca records some spin-offs as
-- reverse splits, so its adjusted closes are not used. User decision 2026-12-11: a separate
-- research pipeline; market_data.* and reference.* stay unchanged. Only
-- quant_research.price_history writes these tables.
--
-- Alpaca's terms forbid redistributing these prices: they stay in the local database, and the
-- public repository carries only dates, counts and flags about them.
--
-- A line is one security over the dates its membership periods need (a year before, for
-- Momentum, and months after, for forward returns), across its symbol changes. A bar holds the
-- product of the price factors of the line's actions with a later ex-date (adjustment_factor),
-- so the close adjusted as of a session d is close * adjustment_factor / (factor of d): only the
-- actions up to d count. Times: available_at is the session's close + 16 minutes, the
-- availability policy approved by the user on 2026-12-11; retrieved_from/retrieved_to are when
-- this pipeline downloaded the data, kept separately.

CREATE TABLE research.price_collections (
    collection_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    method VARCHAR(60) NOT NULL,
    reconstruction_ids UUID[] NOT NULL,
    history_from DATE NOT NULL,
    history_through DATE NOT NULL,
    retrieved_from TIMESTAMPTZ NOT NULL,
    retrieved_to TIMESTAMPTZ NOT NULL,
    feed VARCHAR(10) NOT NULL,
    manifest JSONB NOT NULL,
    evidence_sha256 CHAR(64) NOT NULL,
    validation JSONB NOT NULL,
    session_count INTEGER NOT NULL,
    line_count INTEGER NOT NULL,
    period_count INTEGER NOT NULL,
    bar_count INTEGER NOT NULL,
    action_count INTEGER NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_research_price_collection_evidence UNIQUE (evidence_sha256),
    CONSTRAINT ck_research_price_collection_method
        CHECK (method IN ('ALPACA_LITERAL_LINES_V1') AND feed = 'sip'
            AND cardinality(reconstruction_ids) > 0),
    CONSTRAINT ck_research_price_collection_dates
        CHECK (history_from < history_through AND retrieved_from <= retrieved_to
            AND history_through < (retrieved_from AT TIME ZONE 'America/New_York')::date
            AND retrieved_to <= imported_at),
    CONSTRAINT ck_research_price_collection_evidence CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_research_price_collection_documents
        CHECK (jsonb_typeof(manifest) = 'object' AND jsonb_typeof(validation) = 'object'),
    CONSTRAINT ck_research_price_collection_counts
        CHECK (session_count > 0 AND line_count > 0 AND period_count >= line_count
            AND bar_count >= 0 AND action_count >= 0)
);

-- The exchange calendar of the collection (Alpaca's, with early closes).
CREATE TABLE research.price_sessions (
    collection_id UUID NOT NULL REFERENCES research.price_collections(collection_id),
    session_date DATE NOT NULL,
    opens_at TIMESTAMPTZ NOT NULL,
    closes_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (collection_id, session_date),
    CONSTRAINT ck_research_price_session_times
        CHECK (opens_at < closes_at
            AND (opens_at AT TIME ZONE 'America/New_York')::date = session_date
            AND (closes_at AT TIME ZONE 'America/New_York')::date = session_date)
);

CREATE TABLE research.price_lines (
    collection_id UUID NOT NULL REFERENCES research.price_collections(collection_id),
    line_id INTEGER NOT NULL,
    ciks VARCHAR(10)[] NOT NULL,
    segments JSONB NOT NULL,
    first_session DATE,
    last_session DATE,
    bar_count INTEGER NOT NULL,
    reviewed_flags TEXT[] NOT NULL,
    notes TEXT[] NOT NULL,
    PRIMARY KEY (collection_id, line_id),
    CONSTRAINT ck_research_price_line_identity
        CHECK (line_id > 0 AND cardinality(ciks) > 0 AND jsonb_typeof(segments) = 'array'),
    CONSTRAINT ck_research_price_line_bars
        CHECK ((bar_count = 0 AND first_session IS NULL AND last_session IS NULL)
            OR (bar_count > 0 AND first_session <= last_session))
);

-- The membership periods a line serves; a period whose ticker passed to another security inside
-- it (S&P 500's UA: Under Armour class A, then class C) is served by two lines.
CREATE TABLE research.price_line_periods (
    collection_id UUID NOT NULL,
    line_id INTEGER NOT NULL,
    reconstruction_id UUID NOT NULL,
    source_symbol VARCHAR(32) NOT NULL,
    period_from DATE NOT NULL,
    serves_from DATE NOT NULL,
    serves_to DATE,
    PRIMARY KEY (collection_id, reconstruction_id, source_symbol, period_from, serves_from),
    FOREIGN KEY (collection_id, line_id) REFERENCES research.price_lines(collection_id, line_id),
    FOREIGN KEY (reconstruction_id, source_symbol, period_from)
        REFERENCES research.membership_periods(reconstruction_id, source_symbol, period_from),
    CONSTRAINT ck_research_price_line_period_range
        CHECK (serves_from >= period_from AND (serves_to IS NULL OR serves_to > serves_from))
);

CREATE TABLE research.price_bars (
    collection_id UUID NOT NULL,
    line_id INTEGER NOT NULL,
    session_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    open NUMERIC NOT NULL,
    high NUMERIC NOT NULL,
    low NUMERIC NOT NULL,
    close NUMERIC NOT NULL,
    volume BIGINT NOT NULL,
    vwap NUMERIC,
    trade_count BIGINT NOT NULL,
    adjustment_factor NUMERIC NOT NULL,
    available_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (collection_id, line_id, session_date),
    FOREIGN KEY (collection_id, line_id) REFERENCES research.price_lines(collection_id, line_id),
    FOREIGN KEY (collection_id, session_date)
        REFERENCES research.price_sessions(collection_id, session_date),
    CONSTRAINT ck_research_price_bar_values
        CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0 AND volume >= 0
            AND (vwap IS NULL OR vwap > 0) AND trade_count > 0 AND adjustment_factor > 0
            AND high >= GREATEST(open, close, low) AND low <= LEAST(open, close))
);

CREATE INDEX idx_research_price_bars_session
    ON research.price_bars (collection_id, session_date);

-- Every action of a line's tickers while the line held them. APPLIED actions carry the price
-- factor of the bars before action_date (the ex-date); NOT_APPLIED ones were refused by a check or
-- a review (detail says which); TERMINAL ones end a security (mergers, worthless removals,
-- redemptions) and value it for forward returns; INFORMATIONAL ones concern it from the other
-- side (acquirer, spin-off child) or rename it. action_id and content are Alpaca's, or
-- review:<type>:<symbol>:<date> and the reviewed terms for an action Alpaca lacks (addedByReview).
CREATE TABLE research.price_actions (
    collection_id UUID NOT NULL,
    line_id INTEGER NOT NULL,
    action_id TEXT NOT NULL,
    action_type VARCHAR(40) NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    action_date DATE NOT NULL,
    treatment VARCHAR(20) NOT NULL,
    price_factor NUMERIC,
    detail JSONB NOT NULL,
    content JSONB NOT NULL,
    PRIMARY KEY (collection_id, line_id, action_id),
    FOREIGN KEY (collection_id, line_id) REFERENCES research.price_lines(collection_id, line_id),
    CONSTRAINT ck_research_price_action_treatment
        CHECK (treatment IN ('APPLIED','NOT_APPLIED','TERMINAL','INFORMATIONAL')
            AND (treatment = 'APPLIED') = (price_factor IS NOT NULL)
            AND (price_factor IS NULL OR price_factor > 0)),
    CONSTRAINT ck_research_price_action_documents
        CHECK (jsonb_typeof(detail) = 'object' AND jsonb_typeof(content) = 'object')
);

CREATE FUNCTION research.guard_price_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Price collections are immutable; import a new collection';
END $$;

-- At commit, a collection holds exactly the rows it declares.
CREATE FUNCTION research.check_price_collection() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE declared RECORD; stored RECORD;
BEGIN
    SELECT c.session_count, c.line_count, c.period_count, c.bar_count, c.action_count
        INTO declared FROM research.price_collections c
        WHERE c.collection_id = NEW.collection_id;
    SELECT (SELECT count(*) FROM research.price_sessions s
                WHERE s.collection_id = NEW.collection_id) sessions,
           (SELECT count(*) FROM research.price_lines l
                WHERE l.collection_id = NEW.collection_id) lines,
           (SELECT count(*) FROM research.price_line_periods p
                WHERE p.collection_id = NEW.collection_id) periods,
           (SELECT count(*) FROM research.price_bars b
                WHERE b.collection_id = NEW.collection_id) bars,
           (SELECT count(*) FROM research.price_actions a
                WHERE a.collection_id = NEW.collection_id) actions
        INTO stored;
    IF declared IS NULL OR stored.sessions IS DISTINCT FROM declared.session_count
            OR stored.lines IS DISTINCT FROM declared.line_count
            OR stored.periods IS DISTINCT FROM declared.period_count
            OR stored.bars IS DISTINCT FROM declared.bar_count
            OR stored.actions IS DISTINCT FROM declared.action_count THEN
        RAISE EXCEPTION 'Price collection % holds %, expected %', NEW.collection_id, stored,
            declared;
    END IF;
    RETURN NULL;
END $$;

-- Rows join only a collection created by the same transaction (its row version): a committed
-- collection cannot grow. One check per statement, as for the SEC history (V036).
CREATE FUNCTION research.check_price_collection_open() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (SELECT DISTINCT collection_id FROM inserted) i
        LEFT JOIN research.price_collections c USING (collection_id)
        WHERE c.collection_id IS NULL
           OR c.xmin::text <> (pg_current_xact_id()::text::bigint % 4294967296)::text) THEN
        RAISE EXCEPTION 'Price rows are inserted with their collection, in one transaction';
    END IF;
    RETURN NULL;
END $$;

-- A bar is available 16 minutes after its session's close, never earlier or later.
CREATE FUNCTION research.check_price_bars_open() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (SELECT DISTINCT collection_id FROM inserted) i
        LEFT JOIN research.price_collections c USING (collection_id)
        WHERE c.collection_id IS NULL
           OR c.xmin::text <> (pg_current_xact_id()::text::bigint % 4294967296)::text) THEN
        RAISE EXCEPTION 'Price rows are inserted with their collection, in one transaction';
    END IF;
    IF EXISTS (
        SELECT 1 FROM inserted b JOIN research.price_sessions s USING (collection_id, session_date)
        WHERE b.available_at <> s.closes_at + INTERVAL '16 minutes') THEN
        RAISE EXCEPTION 'A price bar is available 16 minutes after its session closes';
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER guard_price_collections
    BEFORE UPDATE OR DELETE ON research.price_collections
    FOR EACH ROW EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_sessions
    BEFORE UPDATE OR DELETE ON research.price_sessions
    FOR EACH ROW EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_lines
    BEFORE UPDATE OR DELETE ON research.price_lines
    FOR EACH ROW EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_line_periods
    BEFORE UPDATE OR DELETE ON research.price_line_periods
    FOR EACH ROW EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_bars
    BEFORE UPDATE OR DELETE ON research.price_bars
    FOR EACH ROW EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_actions
    BEFORE UPDATE OR DELETE ON research.price_actions
    FOR EACH ROW EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_collections_truncate
    BEFORE TRUNCATE ON research.price_collections
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_sessions_truncate
    BEFORE TRUNCATE ON research.price_sessions
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_lines_truncate
    BEFORE TRUNCATE ON research.price_lines
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_line_periods_truncate
    BEFORE TRUNCATE ON research.price_line_periods
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_bars_truncate
    BEFORE TRUNCATE ON research.price_bars
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER guard_price_actions_truncate
    BEFORE TRUNCATE ON research.price_actions
    FOR EACH STATEMENT EXECUTE FUNCTION research.guard_price_collection();
CREATE TRIGGER check_price_sessions_open
    AFTER INSERT ON research.price_sessions REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_price_collection_open();
CREATE TRIGGER check_price_lines_open
    AFTER INSERT ON research.price_lines REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_price_collection_open();
CREATE TRIGGER check_price_line_periods_open
    AFTER INSERT ON research.price_line_periods REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_price_collection_open();
CREATE TRIGGER check_price_bars_open
    AFTER INSERT ON research.price_bars REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_price_bars_open();
CREATE TRIGGER check_price_actions_open
    AFTER INSERT ON research.price_actions REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION research.check_price_collection_open();
CREATE CONSTRAINT TRIGGER check_price_collection
    AFTER INSERT ON research.price_collections DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION research.check_price_collection();

REVOKE ALL ON research.price_collections, research.price_sessions, research.price_lines,
    research.price_line_periods, research.price_bars, research.price_actions FROM PUBLIC;
GRANT SELECT, INSERT ON research.price_collections, research.price_sessions,
    research.price_lines, research.price_line_periods, research.price_bars,
    research.price_actions TO quant_scoring;
GRANT SELECT ON research.price_collections, research.price_sessions, research.price_lines,
    research.price_line_periods, research.price_bars, research.price_actions TO quant_research;
