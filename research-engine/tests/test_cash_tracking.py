"""P5 tracking of the cash formula: what is read, how the months compare and the rule."""

from __future__ import annotations

import gzip
import json
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant_research import cash_formula as cf
from quant_research import cash_tracking as ct
from quant_research.historical_scores import source_sha256

EVIDENCE = Path(__file__).resolve().parents[2] / "Documentation/evidence/p5"


def test_the_followed_formula_is_the_tested_one():
    tested = json.loads((EVIDENCE / "cash-formula-test-20261216.json").read_text("utf-8"))
    assert source_sha256(Path(cf.__file__)) == tested["report"]["inputs"]["sourceSha256"]


def test_a_stored_package_gives_the_facts_of_the_tested_files(tmp_path):
    def fact(end, filed, form="10-K", start=None):
        return {"end": end, "val": 5, "filed": filed, "form": form} | ({"start": start} if start
                                                                       else {})
    gaap = {"Assets": {"units": {"USD": [fact("2013-12-31", "2014-02-10"),
                                         fact("2021-12-31", "2022-02-10"),
                                         fact("2022-09-30", "2022-11-01", "8-K"),
                                         fact("2022-12-31", "2023-02-10")]}},
            "NetIncomeLoss": {"units": {"USD": [fact("2021-12-31", "2022-02-10",
                                                     start="2021-01-01")]}}}
    path = tmp_path / "CIK0000000001.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"cik": "0000000001", "documents": [
            {"url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json",
             "status": 200, "body": json.dumps({"facts": {"us-gaap": gaap}})}]}, handle)
    assert ct.company_facts(gaap, cf.LAST_DAY) == cf.facts_of(path)[1]
    assert [f[1] for f in ct.company_facts(gaap, cf.LAST_DAY)["assets"][0]] == ["2021-12-31"]
    # Later months read later filings, each from its filing date.
    assert len(ct.company_facts(gaap, "2023-02-09")["assets"][0]) == 1
    assert len(ct.company_facts(gaap, "2023-02-10")["assets"][0]) == 2


def test_the_market_is_measured_from_close_to_close(tmp_path):
    path = tmp_path / "daily.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("daily.csv", "\n".join((
            "text", ",Mkt-RF,SMB,HML,RF", "20270104,    9.00,0,0,    0.00",
            "20270105,    1.00,0,0,    0.01", "20270129,   -2.00,0,0,    0.01",
            "20270201,    5.00,0,0,    0.01", "", "Copyright")))
    january = (date(2027, 1, 4), date(2027, 1, 29))         # the day of the purchase is not held
    assert ct.market_returns(path, [january, (date(2027, 2, 1), date(2027, 2, 26))]) == [
        pytest.approx(1.0101 * .9801 - 1), None]


def test_both_formulas_are_measured_on_the_same_companies_after_costs():
    # The two formulas order ten companies in opposite ways; the last two earn 5% each month.
    frame = pd.DataFrame([{"score_date": day, "instrument_id": f"c{i}", "sector": "A",
                           "total_return": .05 if i >= 8 else .01, "score": (i + .5) / 10,
                           "cash": .5, "growth": .5, "published": 1 - (i + .5) / 10}
                          for day in ("2026-12-31", "2027-01-29") for i in range(10)])
    result = ct.compare(frame, [.02, None])
    assert result.companies.tolist() == [10, 10]
    assert result["mean"].tolist() == pytest.approx([.018, .018])
    # Bought once; inside a fifth all returns are equal, so nothing is traded afterwards.
    assert result.cashBest.tolist() == pytest.approx([.05 - .001, .05])
    assert result.publishedBest.tolist() == pytest.approx([.01 - .001, .01])
    assert result.cashSpread.tolist() == pytest.approx([.04 - .002, .04])
    assert result.publishedSpread.tolist() == pytest.approx([-.04 - .002, -.04])
    assert result.market[0] == .02 and np.isnan(result.market[1])


def months(n, mean, deviation=.02, over_published=.001, over_market=.001):
    """Monthly results with an exact mean and standard deviation of the main difference."""
    noise = np.resize([1., -1.], n)
    spread = mean + deviation * (noise - noise.mean()) / noise.std(ddof=1)
    return pd.DataFrame({"cashSpread": spread, "cashBest": .01,
                         "publishedBest": .01 - over_published, "market": .01 - over_market})


def test_the_rule_is_applied_only_at_the_checks_fixed_in_advance():
    enough = 2.11 * .02 / 24 ** .5
    assert ct.checks(months(23, 1)) == []
    assert [c["months"] for c in ct.checks(months(59, enough))] == [24, 36, 48]
    first = ct.checks(months(24, enough))[0]
    assert first == {"months": 24, "t": 2.11, "bestMinusWorst": cf.percent(enough),
                     "overPublishedBest": .1, "overMarket": .1, "met": True}
    assert not ct.checks(months(24, 2.09 * .02 / 24 ** .5))[0]["met"]
    # A clear difference is not enough if the best fifth trails the published one or the market.
    assert not ct.checks(months(24, enough, over_published=-.001))[0]["met"]
    assert not ct.checks(months(24, enough, over_market=-.001))[0]["met"]


def test_a_check_waits_for_the_market_of_all_its_months():
    results = months(24, .02)
    results.loc[23, "market"] = np.nan
    check = ct.checks(results)[0]
    assert check["met"] is None and check["overMarket"] is None
    json.dumps(check, allow_nan=False)


def test_the_text_is_plain_ascii_for_windows_consoles():
    empty = {"months": [], "completeMonths": 0, "results": [], "soFar": None, "checks": []}
    assert "No month is followed yet" in ct.text(empty)
    row = {"scoreDate": "2026-12-31", "companies": 380, "mean": 1.0, "market": None,
           "cashBest": 1.25, "cashSpread": -.5, "publishedBest": 1.0, "publishedSpread": .25}
    shown = ct.text({"months": [{"scoreDate": "2026-12-31", "ranking": "SAVED",
                                 "returns": "COMPLETE"}], "completeMonths": 1, "results": [row],
                     "soFar": ct.rounded(ct.averages(months(2, .02))),
                     "checks": ct.checks(months(24, .02))})
    shown.encode("ascii")
    assert "| 2026-12-31 | 380 | +1.25% | +1.00% | +1.00% | - | -0.50% | +0.25% |" in shown
    assert '"bestMinusWorst": 2.0, "overPublishedBest": 0.1' in shown
    assert "After 24 months: MET" in shown
