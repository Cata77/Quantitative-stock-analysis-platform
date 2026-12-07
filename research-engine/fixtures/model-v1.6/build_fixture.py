"""Rebuild the 1.6.0 golden fixture from the frozen 1.5.0 prepared rows.

Twelve FINANCIAL rows become BANK rows prepared as canonical-preparation-v5 does: FR Y-9C
capital, risk-weighted assets and credit balances at the SEC balance date, the manifest CET1
minimum and a reported stress capital buffer, no peer group (banks use the BANK profile cohort,
minimum 10). Bank 8 reports no stock issuance (zero assumed by preparation v5,
LIMITATION:ASSUMED_ZERO_STOCK_ISSUANCE), bank 7 reports a negative issuance (floored at zero by
preparation v5, LIMITATION:NEGATIVE_STOCK_ISSUANCE_FLOORED), bank 9 has no intangibles
(tangible_book missing, still scored), bank 10 breaches its CET1 requirement (blocking) and
bank 11 has no CET1 capital (price momentum only).
All other rows are unchanged, so GENERAL results match 1.5.0.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'research-engine/src'))
from quant_research.model.bank import (  # noqa: E402
    ASSUMED_ZERO_ISSUANCE,
    POLICY,
    floor_negative_issuance,
)
from quant_research.model.flexible import score  # noqa: E402

prepared = json.loads((ROOT / 'research-engine/fixtures/model-v1.5/prepared.json').read_text())
rows = prepared['rows']
issuers = [r['issuer_id'] for r in rows]
banks = [r for r in rows if r['profile'] == 'FINANCIAL' and not r['blocking_reasons']
         and issuers.count(r['issuer_id']) == 1][:12]
assert len(banks) == 12


def evidence(key, unit, period, **extra):
    return {'unit': unit, 'source_ids': ['fixture-y9c:' + key], 'period_end': period,
            'available_at': '2026-08-20T00:00:00Z', 'observed_at': '2026-08-20T00:00:00Z',
            'availability_basis': 'FR_Y9C_REGULATORY_FACT', **extra}


for number, row in enumerate(banks):
    period = row['period_end']
    assets = row['values']['TOTAL_ASSETS']
    rwa = assets * (0.55 + 0.02 * number)
    ratio = 0.095 + 0.004 * number
    if number == 10:
        ratio = 0.06  # below 4.5% + 2.5% stress capital buffer
    loans = assets * (0.45 + 0.01 * number)
    # Different earnings and credit paths so every metric has dispersion.
    for key in ('NET_INCOME_TTM', 'NET_INCOME_COMMON_TTM'):
        row['values'][key] *= 0.8 + 0.05 * ((number * 5) % 9)
    regulatory = {
        'CET1_CAPITAL': rwa * ratio,
        'RISK_WEIGHTED_ASSETS': rwa,
        'NONACCRUAL_LOANS': loans * (0.002 + 0.0007 * ((number * 7) % 11)),
        'PAST_DUE_90_LOANS': loans * (0.0005 + 0.0002 * ((number * 3) % 5)),
        'GROSS_LOANS': loans,
    }
    if number == 11:
        del regulatory['CET1_CAPITAL']  # missing anchor
    if number == 8:
        # No issuance reported in the trailing year: preparation v5 records an assumed zero.
        payouts = [row['provenance'][k] for k in ('COMMON_DIVIDENDS_TTM', 'COMMON_REPURCHASES_TTM')]
        row['values']['STOCK_ISSUANCE_TTM'] = 0.0
        row['provenance']['STOCK_ISSUANCE_TTM'] = {
            'unit': 'USD', 'source_ids': sorted({s for p in payouts for s in p['source_ids']}),
            'available_at': max(p['available_at'] for p in payouts),
            'observed_at': max(p['observed_at'] for p in payouts),
            'period_end': period, 'derivation': ASSUMED_ZERO_ISSUANCE}
    if number == 7:
        # Issuance tagged net of withheld taxes: preparation v5 floors the negative TTM at zero.
        row['values']['STOCK_ISSUANCE_TTM'] = -abs(row['values']['STOCK_ISSUANCE_TTM'])
        floor_negative_issuance(row)
    if number == 9:
        # Unavailable tangible equity: tangible_book is missing, the bank stays scored.
        for key in ('INTANGIBLES', 'INTANGIBLES_PRIOR'):
            row['values'].pop(key, None)
            row['provenance'].pop(key, None)
    for key, value in regulatory.items():
        row['values'][key] = value
        row['provenance'][key] = evidence(key, 'USD', period)
    window = {'effective_from': period, 'effective_to': '2026-12-27'}
    row['values']['CET1_REQUIREMENT_MINIMUM'] = POLICY['cet1_minimum']
    row['provenance']['CET1_REQUIREMENT_MINIMUM'] = {
        **evidence('CET1_REQUIREMENT_MINIMUM', 'pure', period, **window),
        'source_ids': [POLICY['minimum_rule']], 'availability_basis': 'MODEL_MANIFEST_RULE'}
    row['values']['CET1_REQUIREMENT_STRESS_CAPITAL_BUFFER'] = 0.025 + 0.001 * (number % 3)
    row['provenance']['CET1_REQUIREMENT_STRESS_CAPITAL_BUFFER'] = evidence(
        'CET1_REQUIREMENT_STRESS_CAPITAL_BUFFER', 'pure', period, **window)
    row.update(profile='BANK', profile_supported=True, peer_group=None,
               regulatory_scope='PUBLIC_PARENT', capital_approach='STANDARDIZED',
               capital_requirement_components=['CET1_REQUIREMENT_MINIMUM',
                                               'CET1_REQUIREMENT_STRESS_CAPITAL_BUFFER'])
out = Path(__file__).resolve().parent
(out / 'prepared.json').write_text(json.dumps(prepared, indent=2) + '\n', newline='\n')
expected = score(copy.deepcopy(rows), as_of=prepared['as_of'], version='1.6.0')
(out / 'expected.json').write_text(json.dumps(expected, indent=2) + '\n', newline='\n')
