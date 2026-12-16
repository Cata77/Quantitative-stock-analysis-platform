"""P5 tracking: how often formulas with and without value would meet the t of the rule.

No data is read. The monthly differences are normal, with the deviation measured by the single
test: a standard error of 0.23% per month over 72 months. Run from the repository root:
  python Documentation/evidence/p5/tracking_rule.py
"""
import json

import numpy as np

CHECKS, ENOUGH, DEVIATION = (24, 36, 48, 60), 2.1, .23 * 72 ** .5
NOISE = np.random.default_rng(20261216).normal(0, DEVIATION, (400_000, CHECKS[-1]))


def plain(x):
    return x.mean(1) / (x.std(1, ddof=1) / x.shape[1] ** .5)


def hac(x, lags=6):
    """The t of the historical test (Bartlett weights), too generous on few months."""
    rest = x - x.mean(1, keepdims=True)
    variance = (rest ** 2).sum(1)
    for k in range(1, lags + 1):
        variance += 2 * (1 - k / (lags + 1)) * (rest[:, k:] * rest[:, :-k]).sum(1)
    return x.mean(1) / (variance ** .5 / x.shape[1])


def met_by(effect, statistic=plain, limit=ENOUGH):
    """Percent of the formulas that met the limit at a check, by the month of the check."""
    met, found = np.zeros(len(NOISE), bool), {}
    for n in CHECKS:
        met |= statistic(NOISE[:, :n] + effect) >= limit
        found[n] = round(100 * float(met.mean()), 1)
    return found


print(json.dumps({
    "percentThatMeetTheRuleByMonth": {"noEffect": met_by(0), "effect0.15": met_by(.15),
                                      "effect0.31": met_by(.31)},
    "noEffectWithTheHistoricalTAndLimit2": met_by(0, hac, 2),
    "noEffect95PercentIntervalOfTheMean": {
        n: round(1.96 * DEVIATION / n ** .5, 2) for n in (3, 6, 12, 24)}}, indent=2))
