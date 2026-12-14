-- Run as the existing owner/DB administrator only for an installation whose
-- repeatable migrations were originally applied by that administrator after V014.
-- Then rerun central Flyway as quant_migrator. Fresh installations do not need this.
-- Deliberately exclude flyway_schema_history: Flyway uses concurrent connections
-- and retains the history owner's grants established by V014.
BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER VIEW market_data.latest_daily_bars OWNER TO quant_migrator;
ALTER VIEW market_data.consolidated_raw_liquidity OWNER TO quant_migrator;
ALTER VIEW market_data.latest_corporate_actions OWNER TO quant_migrator;
ALTER VIEW fundamentals.statements OWNER TO quant_migrator;

ALTER FUNCTION market_data.daily_bars_as_of(UUID,TEXT,DATE,TIMESTAMPTZ) OWNER TO quant_migrator;
ALTER FUNCTION fundamentals.facts_as_of(UUID,TIMESTAMPTZ,TEXT) OWNER TO quant_migrator;
ALTER FUNCTION fundamentals.regulatory_facts_as_of(UUID,TIMESTAMPTZ) OWNER TO quant_migrator;
ALTER FUNCTION fundamentals.regulatory_facts_as_of(UUID,TIMESTAMPTZ,TEXT) OWNER TO quant_migrator;
ALTER FUNCTION research.monthly_performance() OWNER TO quant_migrator;
ALTER FUNCTION operations.reconcile_ingestion_coverage(TEXT) OWNER TO quant_migrator;

-- V020 may also have been applied by the administrator. Keep this repair
-- compatible with older installations that do not yet have audited reviews.
DO $$
BEGIN
    IF to_regclass('operations.input_reviews') IS NOT NULL THEN
        ALTER TABLE operations.input_reviews OWNER TO quant_migrator;
    END IF;
    IF to_regprocedure('operations.validate_input_review()') IS NOT NULL THEN
        ALTER FUNCTION operations.validate_input_review() OWNER TO quant_migrator;
    END IF;
    -- V027 (P3 profile mapping) likewise, when applied by the administrator.
    IF to_regclass('reference.profile_mapping_versions') IS NOT NULL THEN
        ALTER TABLE reference.profile_mapping_versions OWNER TO quant_migrator;
    END IF;
    IF to_regclass('reference.profile_mapping_rules') IS NOT NULL THEN
        ALTER TABLE reference.profile_mapping_rules OWNER TO quant_migrator;
    END IF;
    -- V035 (P4 reconstructed membership): R__security_grants revokes on the tables by name and
    -- on the functions with the schema.
    IF to_regclass('research.membership_reconstructions') IS NOT NULL THEN
        ALTER TABLE research.membership_reconstructions OWNER TO quant_migrator;
    END IF;
    IF to_regclass('research.membership_periods') IS NOT NULL THEN
        ALTER TABLE research.membership_periods OWNER TO quant_migrator;
    END IF;
    IF to_regprocedure('research.guard_membership_reconstruction()') IS NOT NULL THEN
        ALTER FUNCTION research.guard_membership_reconstruction() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_membership_reconstruction() OWNER TO quant_migrator;
    END IF;
    -- V036 (P4 historical SEC filings), revoked by name like V035.
    IF to_regclass('research.sec_collections') IS NOT NULL THEN
        ALTER TABLE research.sec_collections OWNER TO quant_migrator;
        ALTER TABLE research.sec_filings OWNER TO quant_migrator;
        ALTER TABLE research.sec_facts OWNER TO quant_migrator;
    END IF;
    IF to_regprocedure('research.guard_sec_collection()') IS NOT NULL THEN
        ALTER FUNCTION research.guard_sec_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_sec_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_sec_collection_open() OWNER TO quant_migrator;
    END IF;
    -- V037 (P4 historical prices), revoked by name like V035.
    IF to_regclass('research.price_collections') IS NOT NULL THEN
        ALTER TABLE research.price_collections OWNER TO quant_migrator;
        ALTER TABLE research.price_sessions OWNER TO quant_migrator;
        ALTER TABLE research.price_lines OWNER TO quant_migrator;
        ALTER TABLE research.price_line_periods OWNER TO quant_migrator;
        ALTER TABLE research.price_bars OWNER TO quant_migrator;
        ALTER TABLE research.price_actions OWNER TO quant_migrator;
    END IF;
    IF to_regprocedure('research.guard_price_collection()') IS NOT NULL THEN
        ALTER FUNCTION research.guard_price_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_price_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_price_collection_open() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_price_bars_open() OWNER TO quant_migrator;
    END IF;
    -- V038 (P4 EDGAR headers of the historical SEC filings), revoked by name like V035.
    IF to_regclass('research.sec_header_collections') IS NOT NULL THEN
        ALTER TABLE research.sec_header_collections OWNER TO quant_migrator;
        ALTER TABLE research.sec_filing_headers OWNER TO quant_migrator;
    END IF;
    IF to_regprocedure('research.guard_sec_header_collection()') IS NOT NULL THEN
        ALTER FUNCTION research.guard_sec_header_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_sec_header_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_sec_header_collection_open() OWNER TO quant_migrator;
    END IF;
    -- V039 (P4 historical GICS sectors of the members), revoked by name like V035.
    IF to_regclass('research.sector_collections') IS NOT NULL THEN
        ALTER TABLE research.sector_collections OWNER TO quant_migrator;
        ALTER TABLE research.member_sectors OWNER TO quant_migrator;
    END IF;
    IF to_regprocedure('research.guard_sector_collection()') IS NOT NULL THEN
        ALTER FUNCTION research.guard_sector_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_sector_collection() OWNER TO quant_migrator;
        ALTER FUNCTION research.check_sector_collection_open() OWNER TO quant_migrator;
    END IF;
END $$;

COMMIT;
