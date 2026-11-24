-- P3 banks: profile mapping sec-sic-profiles-v2 makes BANK a model profile (model 1.6.0).
-- v1 stays unchanged and reproducible. v2 copies every v1 rule and changes only the bank rules:
-- commercial banks (SIC 6020-6029) and the card-issuing bank holding companies AXP and SYF, all
-- of which file FR Y-9C (P3 decision, 2026-11-24). Whether a BANK row is scored still depends on
-- its regulatory anchor (FR Y-9C facts of the listed holding company) at the cutoff.

ALTER TABLE reference.profile_mapping_rules DROP CONSTRAINT ck_reference_profile_rule_model;
ALTER TABLE reference.profile_mapping_rules ADD CONSTRAINT ck_reference_profile_rule_model
    CHECK (model_profile IN ('GENERAL','BANK','FINANCIAL','INSURER','EQUITY_REIT'));
-- Profiles with model formulas carry no unsupported reason; all others must explain why.
ALTER TABLE reference.profile_mapping_rules DROP CONSTRAINT ck_reference_profile_rule_reason;
ALTER TABLE reference.profile_mapping_rules ADD CONSTRAINT ck_reference_profile_rule_reason
    CHECK ((model_profile IN ('GENERAL','BANK')) = (unsupported_reason IS NULL));

WITH v AS (
    -- The checksum covers the rules inserted below; it is replaced at the end of this migration.
    INSERT INTO reference.profile_mapping_versions (version, description, rules_checksum)
    VALUES ('sec-sic-profiles-v2',
        'v1 with BANK as a model profile for commercial banks (SIC 6020-6029), AXP and SYF',
        repeat('0', 64))
    RETURNING profile_mapping_version_id
), v1 AS (
    SELECT profile_mapping_version_id FROM reference.profile_mapping_versions
    WHERE version = 'sec-sic-profiles-v1'
)
INSERT INTO reference.profile_mapping_rules
    (profile_mapping_version_id, cik, sic_from, sic_to, model_profile, business_profile,
     unsupported_reason, rationale)
SELECT v.profile_mapping_version_id, r.cik, r.sic_from, r.sic_to,
    CASE WHEN r.sic_from = 6020 AND r.sic_to = 6029 THEN 'BANK' ELSE r.model_profile END,
    r.business_profile,
    CASE WHEN r.sic_from = 6020 AND r.sic_to = 6029 THEN NULL ELSE r.unsupported_reason END,
    CASE WHEN r.sic_from = 6020 AND r.sic_to = 6029
        THEN 'Commercial banks: BANK formulas with the FR Y-9C capital anchor (model 1.6.0)'
        ELSE r.rationale END
FROM reference.profile_mapping_rules r CROSS JOIN v CROSS JOIN v1
WHERE r.profile_mapping_version_id = v1.profile_mapping_version_id
UNION ALL
SELECT v.profile_mapping_version_id, x.cik, NULL, NULL, 'BANK', 'CARD_ISSUER_BANK', NULL, x.rationale
FROM v CROSS JOIN (VALUES
    ('0000004962', 'AXP: bank holding company filing FR Y-9C; card issuer'),
    ('0001601712', 'SYF: savings and loan holding company filing FR Y-9C; card issuer')
) AS x(cik, rationale);

UPDATE reference.profile_mapping_versions v
SET rules_checksum = (
    SELECT encode(sha256(convert_to(string_agg(concat_ws('|', coalesce(r.cik, ''),
        coalesce(r.sic_from::text, ''), coalesce(r.sic_to::text, ''), r.model_profile,
        r.business_profile, coalesce(r.unsupported_reason, '')), E'\n'
        ORDER BY coalesce(r.cik, ''), r.sic_from, r.sic_to), 'UTF8')), 'hex')
    FROM reference.profile_mapping_rules r
    WHERE r.profile_mapping_version_id = v.profile_mapping_version_id)
WHERE v.version = 'sec-sic-profiles-v2';
