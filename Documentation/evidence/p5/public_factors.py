"""P5 cash formula: what public US factor returns said before 2017.

Run from the repository root:
  python Documentation/evidence/p5/public_factors.py <directory with the downloaded files>
The files (kept outside Git) and their names in the directory:
  jkp_factors_{vw,vw_cap}.zip   https://jkpfactors-data.s3.amazonaws.com/public/
                                [usa]_[all_factors]_[monthly]_[vw|vw_cap].zip
  jkp_{ocf_at,noa_gr1a}_{vw,vw_cap}.zip   the same folder, portfolios/
  french_{market,op,inv,ni}.zip   Ken French's data library: F-F_Research_Data_Factors and
                                25_Portfolios_ME_{OP,INV,NI}_5x5
Jensen, Kelly and Pedersen publish their returns under CC BY-NC 4.0; only statistics are stored.
Rows from 2017 on are dropped while reading: that period belongs to the test.
Returns are monthly, before costs. "hedged" removes the exposure to the market.
"""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from quant_research.validation import hac_mean

FIRST, LIMIT = "1972-01", "2017-01"
PERIODS = {"1990-2004": ("1990-01", "2004-12"), "2005-2016": ("2005-01", "2016-12")}
WEIGHTS = {"valueWeight": "vw", "cappedValueWeight": "vw_cap"}
CASH = "ocf_at"
# Second indicators that the project has not tested, then five parts of the current formula.
NEW = ("noa_gr1a", "noa_at", "capx_gr1", "netis_at", "at_gr1", "eqnetis_at", "chcsho_12m",
       "ret_12_7", "tax_gr1a", "niq_su", "saleq_su", "sale_gr1", "taccruals_at", "rmax1_21d",
       "ivol_capm_21d", "ivol_capm_252d", "prc_highprc_252d")
OLD = ("fcf_me", "ebitda_mev", "ebit_bev", "gp_at", "ret_12_1")
CURRENT = {"be_me": .5 / 3, "ebitda_mev": .5 / 3, "fcf_me": .5 / 3, "gp_at": .1, "ebit_bev": .1,
           "oaccruals_at": .1, "ret_12_1": .2}
COMBINATIONS = {
    "cash + low growth of net operating assets": {CASH: .5, "noa_gr1a": .5},
    "cash alone": {CASH: 1},
    "cash + low external financing": {CASH: .5, "netis_at": .5},
    "cash + free cash flow yield": {CASH: .5, "fcf_me": .5},
    "current formula, approximate": CURRENT}

directory = Path(sys.argv[1])


def table(name):
    with zipfile.ZipFile(directory / name) as archive:
        return archive.read(archive.namelist()[0]).decode("latin-1")


def published(name, column):
    """Monthly returns of a Jensen-Kelly-Pedersen file, one column per factor or portfolio."""
    with zipfile.ZipFile(directory / name) as archive, archive.open(
            archive.namelist()[0]) as handle:
        frame = pd.read_csv(handle, usecols=[column, "date", "ret"])
    frame["month"] = frame.date.str[:7]
    return frame[frame.month < LIMIT].pivot(index="month", columns=column, values="ret")


def french(name, title=None):
    """The first monthly table of a Ken French file, or the first one after the title."""
    lines = table(name).splitlines()
    start = next(i for i, line in enumerate(lines) if title is None or title in line)
    rows, header = {}, None
    for line in lines[start:]:
        cells = [cell.strip() for cell in line.split(",")]
        if header is None and cells[0] == "" and len(cells) > 3:
            header = cells[1:]
        elif header and len(cells[0]) == 6 and cells[0].isdigit():
            rows[f"{cells[0][:4]}-{cells[0][4:]}"] = [float(x) for x in cells[1:]]
        elif rows:
            break
    frame = pd.DataFrame.from_dict(rows, orient="index", columns=header)
    return frame[frame.index < LIMIT] / 100


market = french("french_market.zip")["Mkt-RF"]


def sharpe(x):
    return round(float(x.mean() / x.std() * 12 ** .5), 2)


def hedged(x):
    m = market.reindex(x.index)
    return x - np.cov(x, m)[0, 1] / m.var() * m


def describe(x):
    return {name: {"meanPercentPerMonth": round(100 * float(x[a:b].mean()), 2),
                   "t": round(hac_mean(x[a:b].tolist())["t"], 2),
                   "sharpe": sharpe(x[a:b]), "sharpeHedged": sharpe(hedged(x[a:b]))}
            for name, (a, b) in PERIODS.items()}


factors = {label: published(f"jkp_factors_{weight}.zip", "name")
           for label, weight in WEIGHTS.items()}


def combine(label, weights):
    return (factors[label][list(weights)].dropna() * pd.Series(weights)).sum(axis=1)


pairs = {}
for second in NEW + OLD:
    cells = [cell for label in WEIGHTS
             for cell in describe(combine(label, {CASH: .5, second: .5})).values()]
    pairs[second] = {"worstSharpe": min(c["sharpe"] for c in cells),
                     "worstSharpeHedged": min(c["sharpeHedged"] for c in cells),
                     "inCurrentFormula": second in OLD}

combinations = {}
for label in WEIGHTS:
    combinations[label] = {}
    for name, weights in COMBINATIONS.items():
        x = combine(label, weights)
        since = x[FIRST:]
        windows = [since.iloc[i:i + 72] for i in range(len(since) - 71)]
        combinations[label][name] = describe(x) | {"sixYearWindows": {
            "count": len(windows),
            "positive": round(float(np.mean([w.mean() > 0 for w in windows])), 2),
            "tAtLeast2": round(float(np.mean([hac_mean(w.tolist())["t"] >= 2
                                              for w in windows])), 2)}}

sides = {}
for label, weight in WEIGHTS.items():
    cash, growth = (published(f"jkp_{name}_{weight}.zip", "pf") for name in (CASH, "noa_gr1a"))
    sides[label] = {}
    for side, a, b in (("bestThird", cash.columns.max(), growth.columns.min()),
                       ("worstThird", cash.columns.min(), growth.columns.max())):
        x = ((cash[a] + growth[b]) / 2).dropna()
        x = x - market.reindex(x.index)
        sides[label][side] = {
            name: {"percentPerYearOverMarket": round(1200 * float(x[c:d].mean()), 1),
                   "trackingPercentPerYear": round(100 * float(x[c:d].std()) * 12 ** .5, 1)}
            for name, (c, d) in ({"1972-1989": (FIRST, "1989-12")} | PERIODS).items()}

largest = {}
for name, file, good, bad in (("operating profitability", "op", -1, 0),
                              ("asset growth", "inv", 0, -1), ("net share issues", "ni", 0, -1)):
    for weighting in ("Value", "Equal"):
        frame = french(f"french_{file}.zip", f"Average {weighting} Weighted Returns -- Monthly")
        big = frame.iloc[:, -(frame.shape[1] // 5):]
        largest[f"{name}, {weighting.lower()} weight"] = describe(
            big.iloc[:, good] - big.iloc[:, bad])["2005-2016"]

print(json.dumps({
    "lastMonth": max(factors["valueWeight"].index), "factors": factors["valueWeight"].shape[1],
    "secondIndicatorNextToCash": dict(sorted(
        pairs.items(), key=lambda item: -item[1]["worstSharpeHedged"])),
    "combinations": combinations, "againstTheMarket": sides,
    "largestFifthOfCompanies2005to2016": largest,
    "files": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(directory.glob("*.zip"))}}, indent=2))
