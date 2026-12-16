"""P5 cash formula: how reliable a six-year test is. Random signals only.

Run from the repository root:
  python Documentation/evidence/p5/noise_check.py <panel.csv>
Reads returns, but never the two indicators of the cash formula. Every random score is the mean
of two slowly changing random numbers ranked inside the sector, with the monthly persistence
measured for the real score by cash_signals.py. The share of random scores that reach t >= 2 is
the real false positive rate of each statistic. The odds of finding a true effect use the noise
of the current formula's own top-minus-bottom returns, which were already evaluated.
"""
import json
import sys

import numpy as np
import pandas as pd
from quant_research.validation import hac_mean
from scipy.stats import norm, rankdata

DRAWS, SEED = 1000, 20261216
PERSISTENCE = (.975, .92)
EFFECTS = (.15, .31, .40)      # percent per month: half of 2005-2016, 2005-2016, larger

panel = pd.read_csv(sys.argv[1])
panel = panel[(panel.profile == "GENERAL") & (panel.score_date <= "2022-12-31")]
boundary = panel.exit_at.max()
position = {key: i for i, key in enumerate(sorted(panel.instrument_id.unique()))}
months = [(np.array([position[k] for k in g.instrument_id]), g.sector.to_numpy(),
           g.total_return.to_numpy(), rankdata(g.forward_6m), g.score.to_numpy(),
           (g.forward_end <= boundary).all()) for _, g in panel.groupby("score_date")]


def in_sector(values, sectors):
    out = np.empty(len(values))
    for sector in np.unique(sectors):
        chosen = sectors == sector
        out[chosen] = (rankdata(values[chosen]) - .5) / chosen.sum()
    return out


def spread(score, returns):
    return returns[score >= .8].mean() - returns[score < .2].mean()


def persistent(rng, rho):
    noise = rng.standard_normal((len(months), len(position)))
    for t in range(1, len(months)):
        noise[t] = rho * noise[t - 1] + (1 - rho ** 2) ** .5 * noise[t]
    return noise


rng = np.random.default_rng(SEED)
t_values = {"sixMonthRankIc": [], "monthlyTopMinusBottom": []}
for _ in range(DRAWS):
    first, second = (persistent(rng, rho) for rho in PERSISTENCE)
    ic, spreads = [], []
    for t, (who, sectors, returns, later, _, complete) in enumerate(months):
        score = in_sector(in_sector(first[t, who], sectors)
                          + in_sector(second[t, who], sectors), sectors)
        spreads.append(spread(score, returns))
        if complete:             # outcomes that end after 2022 stay closed
            ic.append(np.corrcoef(rankdata(score), later)[0, 1])
    t_values["sixMonthRankIc"].append(hac_mean(ic)["t"])
    t_values["monthlyTopMinusBottom"].append(hac_mean(spreads)["t"])

current = np.array([spread(in_sector(score, sectors), returns)
                    for _, sectors, returns, _, score, _ in months])
error = 100 * float(current.std(ddof=1)) / len(months) ** .5
deviation = float(np.std(t_values["monthlyTopMinusBottom"], ddof=1))
print(json.dumps({
    "months": len(months), "monthsWithCompleteSixMonths": int(sum(m[5] for m in months)),
    "randomScores": DRAWS,
    "randomScoresThatReach2": {name: {
        "tAtLeast2": round(float(np.mean(np.array(t) >= 2)), 3),
        "tBeyond2EitherWay": round(float(np.mean(np.abs(t) >= 2)), 3),
        "standardDeviationOfT": round(float(np.std(t, ddof=1)), 2)}
        for name, t in t_values.items()},
    "currentFormulaSpread": {
        "volatilityPercentPerYear": round(100 * float(current.std(ddof=1)) * 12 ** .5, 1),
        "standardErrorPercentPerMonth": round(error, 2)},
    "oddsOfTAtLeast2": {f"{effect:.2f}% per month": {
        f"{years} years": round(float(norm.sf(
            (2 - effect / error * (years / 6) ** .5) / deviation)), 2)
        for years in (6, 18, 24)} for effect in EFFECTS}}, indent=2))
