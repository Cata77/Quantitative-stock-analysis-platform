-- P3: explicit, versioned mapping from SEC SIC codes and issuers to accounting profiles.
-- A mapping version is a policy (like a model formula), not an observation: it is chosen by the
-- publication request and applied to the SIC of the latest accepted filing before the cutoff.
-- Requests without a mapping keep the historical rule (latest profile observation), so published
-- runs reproduce unchanged.

CREATE TABLE reference.profile_mapping_versions (
    profile_mapping_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    version VARCHAR(50) NOT NULL UNIQUE,
    description TEXT NOT NULL,
    rules_checksum CHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_reference_profile_mapping_checksum
        CHECK (rules_checksum IS NULL OR rules_checksum ~ '^[0-9a-f]{64}$')
);

-- One rule matches either one issuer (by CIK) or an inclusive SIC range. Resolution order:
-- issuer rule, then the narrowest SIC range. model_profile is what the model sees (only GENERAL
-- receives accounting formulas); business_profile is the finer, explanatory classification.
CREATE TABLE reference.profile_mapping_rules (
    profile_mapping_rule_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    profile_mapping_version_id UUID NOT NULL
        REFERENCES reference.profile_mapping_versions(profile_mapping_version_id),
    cik VARCHAR(10),
    sic_from SMALLINT,
    sic_to SMALLINT,
    model_profile VARCHAR(40) NOT NULL,
    business_profile VARCHAR(60) NOT NULL,
    unsupported_reason VARCHAR(80),
    rationale TEXT NOT NULL,
    CONSTRAINT ck_reference_profile_rule_target
        CHECK ((cik IS NOT NULL AND sic_from IS NULL AND sic_to IS NULL)
            OR (cik IS NULL AND sic_from IS NOT NULL AND sic_to IS NOT NULL
                AND sic_from BETWEEN 0 AND 9999 AND sic_to BETWEEN sic_from AND 9999)),
    CONSTRAINT ck_reference_profile_rule_cik CHECK (cik IS NULL OR cik ~ '^[0-9]{10}$'),
    CONSTRAINT ck_reference_profile_rule_model
        CHECK (model_profile IN ('GENERAL','FINANCIAL','INSURER','EQUITY_REIT')),
    CONSTRAINT ck_reference_profile_rule_reason
        CHECK ((model_profile = 'GENERAL') = (unsupported_reason IS NULL)),
    CONSTRAINT uq_reference_profile_rule_issuer UNIQUE (profile_mapping_version_id, cik),
    CONSTRAINT uq_reference_profile_rule_range UNIQUE (profile_mapping_version_id, sic_from, sic_to)
);

CREATE INDEX idx_reference_profile_rules_version
    ON reference.profile_mapping_rules (profile_mapping_version_id);

-- Version sec-sic-profiles-v1 (P3 audit on run bead056b, Documentation/evidence/p3/README.md).
-- Model treatment equals the former SIC ranges (6798 REIT, 63xx insurer, other 60-69 financial,
-- everything else general) with one correction: INVH is an equity REIT filed under SIC 6510.
-- Moving fee-based financials or managed care to GENERAL formulas is a model change (P5).
WITH v AS (
    INSERT INTO reference.profile_mapping_versions (version, description)
    VALUES ('sec-sic-profiles-v1',
        'Former SIC ranges made explicit, business profiles from the P3 audit, INVH as equity REIT')
    RETURNING profile_mapping_version_id
)
INSERT INTO reference.profile_mapping_rules
    (profile_mapping_version_id, cik, sic_from, sic_to, model_profile, business_profile,
     unsupported_reason, rationale)
SELECT v.profile_mapping_version_id, r.cik, r.sic_from, r.sic_to, r.model_profile,
       r.business_profile, r.unsupported_reason, r.rationale
FROM v CROSS JOIN (VALUES
    (NULL, 0, 9999, 'GENERAL', 'OPERATING_COMPANY', NULL,
        'Default: operating companies receive the accounting formulas'),
    (NULL, 6000, 6999, 'FINANCIAL', 'FINANCIAL_OTHER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'SIC division H; formulas for financial balance sheets are not validated'),
    (NULL, 6020, 6029, 'FINANCIAL', 'BANK',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Commercial banks: deposit funding, EV/FCF/gross profit are not meaningful'),
    (NULL, 6199, 6199, 'FINANCIAL', 'CONSUMER_FINANCE',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Card issuers and consumer lenders with bank-like balance sheets'),
    (NULL, 6200, 6200, 'FINANCIAL', 'MARKET_INFRASTRUCTURE',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Exchanges: fee-based, but clearing margin deposits inflate assets and cash; candidate for GENERAL after validation'),
    (NULL, 6211, 6211, 'FINANCIAL', 'BROKER_DEALER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Broker-dealers and investment banks with bank-like balance sheets'),
    (NULL, 6282, 6282, 'FINANCIAL', 'ASSET_MANAGER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Fee-based asset managers; candidate for GENERAL after validation'),
    (NULL, 6411, 6411, 'FINANCIAL', 'INSURANCE_BROKER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Brokers take no underwriting risk; fiduciary cash inflates assets; candidate for GENERAL after validation'),
    (NULL, 6500, 6599, 'FINANCIAL', 'REAL_ESTATE_OPERATOR',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Real estate services and operators outside SIC 6798'),
    (NULL, 6792, 6792, 'FINANCIAL', 'ROYALTY_OWNER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR',
        'Oil and land royalty owners; candidate for GENERAL after validation'),
    (NULL, 6798, 6798, 'EQUITY_REIT', 'EQUITY_REIT', 'NO_VALIDATED_FFO_AFFO_RECONCILIATION',
        'REITs need FFO/AFFO, not EBIT/FCF'),
    (NULL, 6300, 6399, 'INSURER', 'INSURER_OTHER', 'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS',
        'Insurance carriers'),
    (NULL, 6310, 6329, 'INSURER', 'LIFE_HEALTH_INSURER', 'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS',
        'Life, accident and health insurers'),
    (NULL, 6324, 6324, 'INSURER', 'MANAGED_CARE', 'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS',
        'Hospital and medical service plans; operating businesses, candidate for GENERAL after validation'),
    (NULL, 6330, 6339, 'INSURER', 'PROPERTY_CASUALTY_INSURER', 'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS',
        'Fire, marine and casualty insurers'),
    ('0001687229', NULL, NULL, 'EQUITY_REIT', 'EQUITY_REIT', 'NO_VALIDATED_FFO_AFFO_RECONCILIATION',
        'INVH: single-family rental REIT filed under SIC 6510'),
    ('0002012383', NULL, NULL, 'FINANCIAL', 'ASSET_MANAGER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'BLK: asset manager filed under SIC 6211'),
    ('0001858681', NULL, NULL, 'FINANCIAL', 'ALTERNATIVE_ASSET_MANAGER_WITH_INSURER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'APO: consolidates the insurer Athene'),
    ('0001404912', NULL, NULL, 'FINANCIAL', 'ALTERNATIVE_ASSET_MANAGER_WITH_INSURER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'KKR: consolidates the insurer Global Atlantic'),
    ('0001393818', NULL, NULL, 'FINANCIAL', 'ALTERNATIVE_ASSET_MANAGER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'BX: consolidates investment funds'),
    ('0001176948', NULL, NULL, 'FINANCIAL', 'ALTERNATIVE_ASSET_MANAGER',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'ARES: consolidates investment funds'),
    ('0000820027', NULL, NULL, 'FINANCIAL', 'DIVERSIFIED_FINANCIAL',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'AMP: wealth management with a bank and annuities'),
    ('0001679788', NULL, NULL, 'FINANCIAL', 'CRYPTO_EXCHANGE',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'COIN: crypto exchange holding customer assets'),
    ('0001050446', NULL, NULL, 'FINANCIAL', 'DIGITAL_ASSET_TREASURY',
        'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR', 'MSTR: value dominated by bitcoin holdings'),
    ('0001067983', NULL, NULL, 'INSURER', 'INSURANCE_CONGLOMERATE',
        'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS', 'BRK: conglomerate with large insurance operations'),
    ('0000060086', NULL, NULL, 'INSURER', 'INSURANCE_CONGLOMERATE',
        'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS', 'L: holding company controlling the insurer CNA')
) AS r(cik, sic_from, sic_to, model_profile, business_profile, unsupported_reason, rationale);

UPDATE reference.profile_mapping_versions v
SET rules_checksum = (
    SELECT encode(sha256(convert_to(string_agg(concat_ws('|', coalesce(r.cik, ''),
        coalesce(r.sic_from::text, ''), coalesce(r.sic_to::text, ''), r.model_profile,
        r.business_profile, coalesce(r.unsupported_reason, '')), E'\n'
        ORDER BY coalesce(r.cik, ''), r.sic_from, r.sic_to), 'UTF8')), 'hex')
    FROM reference.profile_mapping_rules r
    WHERE r.profile_mapping_version_id = v.profile_mapping_version_id)
WHERE v.version = 'sec-sic-profiles-v1';

ALTER TABLE reference.profile_mapping_versions ALTER COLUMN rules_checksum SET NOT NULL;

-- Policies are reference data, versioned by migrations and readable by every service role.
GRANT SELECT ON reference.profile_mapping_versions, reference.profile_mapping_rules
    TO quant_ingestion, quant_scoring, quant_research, quant_web;
