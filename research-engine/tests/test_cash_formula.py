"""P5 cash formula: twelve-month flows, scores inside the sector and the declared test."""

from __future__ import annotations

import gzip
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from quant_research import cash_formula as cf
from quant_research.historical_scores import uuid_of

Q1, Q2, Q3, Q4 = (("2019-01-01", "2019-03-31"), ("2019-04-01", "2019-06-30"),
                  ("2019-07-01", "2019-09-30"), ("2019-10-01", "2019-12-31"))
YEAR_2018, HALF_2018 = ("2018-01-01", "2018-12-31"), ("2018-01-01", "2018-06-30")
HALF_2019 = ("2019-01-01", "2019-06-30")


def filed(values, on="2019-08-01"):
    return {period: (on, value) for period, value in values.items()}


def rows(values, on="2019-08-01"):
    return [(start, end, value, on) for (start, end), value in values.items()]


def company(ocf=20, cfi=-5, income=12, assets=100, end="2019-12-31", on="2020-02-10"):
    """One annual report; a None leaves the number out."""
    year = ("2019-01-01", end)
    flows = {name: rows({year: value} if value is not None else {}, on)
             for name, value in (("ocf", ocf), ("cfi", cfi), ("income", income))}
    return {"ocf": [flows["ocf"], []], "cfi": [flows["cfi"], []],
            "income": [[], flows["income"], []], "assets": [[(None, end, assets, on)]]}


def test_twelve_months_come_from_a_year_four_quarters_or_the_year_to_date():
    assert cf.twelve_months(filed({YEAR_2018: 100}), "2018-12-31") == 100
    assert cf.twelve_months(filed({Q1: 1, Q2: 2, Q3: 3, Q4: 4}), "2019-12-31") == 10
    to_date = {YEAR_2018: 100, HALF_2018: 45, HALF_2019: 60}
    assert cf.twelve_months(filed(to_date), "2019-06-30") == 115
    assert cf.twelve_months(filed({YEAR_2018: 100, HALF_2019: 60}), "2019-06-30") is None
    assert cf.twelve_months(filed({Q1: 1, Q2: 2, Q4: 4}), "2019-12-31") is None


def test_a_restatement_counts_only_from_its_own_filing_date():
    facts = [*rows({YEAR_2018: 100}, "2019-02-01"), *rows({YEAR_2018: 90}, "2019-05-01")]
    assert cf.known(facts, "2019-01-31") == {}
    assert cf.known(facts, "2019-04-30")[YEAR_2018] == ("2019-02-01", 100)
    assert cf.known(facts, "2019-05-01")[YEAR_2018] == ("2019-05-01", 90)


def test_a_company_that_changed_concepts_keeps_its_twelve_months():
    old, new = rows({YEAR_2018: 100, HALF_2018: 45}), rows({HALF_2019: 60})
    assert cf.flow((old, new), "2019-08-31", "2019-06-30") == 115
    complete = rows({YEAR_2018: 100, HALF_2018: 45, HALF_2019: 70})
    assert cf.flow((complete, new), "2019-08-31", "2019-06-30") == 125   # one concept first


def test_the_two_indicators_and_the_reasons_for_no_score():
    assert cf.indicators(company(), "2020-02-28") == (.2, -.03)          # (12 - 20 + 5) / 100
    assert cf.indicators(company(), "2020-02-09") == "NO_BALANCE_SHEET"  # not filed yet
    assert cf.indicators(company(assets=0), "2020-02-28") == "NO_BALANCE_SHEET"
    assert cf.indicators(company(), "2020-08-31") == "OLD_FILING"
    assert cf.indicators(company(cfi=None), "2020-02-28") == "NO_TWELVE_MONTHS_CFI"


def test_companies_are_ranked_inside_their_sector_and_a_missing_number_gives_no_score():
    # A: more cash is better and, for the same cash, less capital tied up is better.
    facts = {"a1": company(ocf=30, cfi=0, income=10), "a2": company(ocf=25, cfi=0, income=10),
             "a3": company(ocf=20, cfi=0, income=20), "a4": company(ocf=10, cfi=0, income=20),
             "a5": company(ocf=5, cfi=-20, income=5), "a6": company(income=None)}
    facts |= {f"b{i}": company(ocf=i) for i in range(1, 5)}              # four are too few
    members = [{"issuerId": key, "instrumentId": key, "sector": key[0].upper()} for key in facts]
    month, reasons = cf.score_month(members, facts, "2020-02-28")
    assert month["score"] == {"a1": .9, "a2": .7, "a3": .5, "a4": .3, "a5": .1}
    assert reasons == {"NO_TWELVE_MONTHS_INCOME": 1, "SMALL_SECTOR": 4}


def test_companies_with_equal_means_share_their_rank():
    # Cash ranks 1 to 5 and low-growth ranks 4, 3, 2, 1, 5: four companies with the same sum,
    # whose floating point means are not all equal.
    facts = {f"a{ocf}": company(ocf=ocf, cfi=0, income=ocf + growth)
             for ocf, growth in ((1, 2), (2, 3), (3, 4), (4, 5), (5, 1))}
    members = [{"issuerId": key, "instrumentId": key, "sector": "A"} for key in facts]
    month, _ = cf.score_month(members, facts, "2020-02-28")
    assert list(month["growth"].values()) == [.7, .5, .3, .1, .9]
    assert month["score"] == {"a1": .4, "a2": .4, "a3": .4, "a4": .4, "a5": .9}


DAYS = [str(day.date()) for day in pd.date_range("2017-01-31", "2022-12-31", freq="ME")]
COMPANIES = [f"{sector}{i}" for sector in "AB" for i in range(10)]


def scores():
    """The same order in every month: the companies 8 and 9 are best, 0 and 1 are worst."""
    return pd.DataFrame([{"score_date": day, "instrument_id": key, "sector": key[0],
                          **dict.fromkeys(cf.RANKS, (int(key[1]) + .5) / 10)}
                         for day in DAYS for key in COMPANIES])


def panel(effect, days=DAYS):
    """Every company earns the month's return, the best two of a sector also the effect."""
    starts = pd.date_range(days[0], periods=len(days) + 7, freq="MS", tz="UTC")
    out = []
    for i, day in enumerate(days):
        signal = pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=20)
        for key in COMPANIES:
            monthly = .01 * (-1) ** i + (effect[i] if int(key[1]) >= 8 else 0)
            out.append({"signal_at": signal, "knowledge_at": signal, "execution_at": starts[i],
                        "next_session_open": starts[i], "exit_at": starts[i + 1],
                        "forward_end": starts[i + 6], "score_date": day, "instrument_id": key,
                        "sector": key[0], "profile": "GENERAL", "score": 0, "market_cap": None,
                        "expected_count": 20, "total_return": monthly, "forward_6m": monthly})
    return pd.DataFrame(out)


EFFECT = [.01 + .004 * (-1) ** (i // 2) for i in range(len(DAYS))]      # 1% on average


def test_the_measure_is_the_best_minus_the_worst_fifth_after_both_costs():
    months, size = cf.by_month(cf.linked(scores(), panel(EFFECT)))
    best, best_cost, worst, worst_cost = cf.fifths(months, size)
    assert (best - worst).tolist() == pytest.approx(EFFECT)
    # Every fifth is bought once and, with equal returns inside it, never traded again.
    assert best_cost.tolist() == pytest.approx([.001] + [0] * 71, abs=1e-15)
    assert cf.spread(months, size).sum() == pytest.approx(sum(EFFECT) - .002)
    assert worst_cost.sum() == pytest.approx(.001)


def test_costs_follow_the_value_of_the_trades():
    def month(chosen, returns):
        ranks = np.where(np.isin(np.arange(4), chosen), .9, .1)
        return cf.Month("2017-01-31", np.arange(4), np.array(["A"] * 4), np.array(returns),
                        {"score": ranks})
    months = [month([0, 1], [.5, 0, 0, 0]), month([0, 1], [0, 0, 0, 0]),
              month([2, 3], [0, 0, 0, 0])]
    gross, cost = cf.portfolio(months, 4, lambda m: m.ranks["score"] >= .8)
    assert gross.tolist() == pytest.approx([.25, 0, 0])
    # Bought whole; then 0.6 and 0.4 go back to halves; then everything is replaced.
    assert cost.tolist() == pytest.approx([.001, .0002, .002])


@pytest.mark.parametrize(("mean", "t", "parts", "over_scored", "expected"), [
    (.003, 2.0, (.001, .005), .001, "PASSED"),
    (.003, 1.9999, (.001, .005), .001, "UNDECIDED"),
    (.003, 3.0, (-.001, .007), .001, "UNDECIDED"),
    (.003, 3.0, (.001, .005), 0, "UNDECIDED"),
    (0, 0, (.001, -.001), .001, "REJECTED"),
    (-.001, -3.0, (-.001, -.001), .001, "REJECTED")])
def test_the_three_outcomes_of_the_protocol(mean, t, parts, over_scored, expected):
    assert cf.outcome(mean, t, parts, over_scored) == expected


def test_shuffled_scores_lose_only_the_link_to_the_company():
    original = scores()
    mixed = cf.shuffled(original, 7)
    assert mixed[["score_date", "instrument_id", "sector"]].values.tolist() == original[
        ["score_date", "instrument_id", "sector"]].values.tolist()
    both = original.merge(mixed, on=["score_date", "instrument_id", "sector"])
    assert (both.score_x != both.score_y).all()
    for _, group in both.groupby(["score_date", "sector"]):
        assert sorted(group.score_x) == sorted(group.score_y)
    # With the same companies, everyone keeps its donor for the whole period.
    assert mixed.groupby("instrument_id").score.nunique().max() == 1
    assert not mixed.score.equals(cf.shuffled(original, 8).score)


def test_the_report_finds_a_planted_effect_and_not_a_shuffled_one():
    frame = cf.linked(scores(), panel(EFFECT))
    found = cf.report(frame, draws=20)
    assert found["outcome"] == "PASSED"
    main = found["bestMinusWorstFifthAfterCosts"]
    assert main["meanPercentPerMonth"] == pytest.approx(100 * (np.mean(EFFECT) - .002 / 72),
                                                        abs=1e-4)
    assert main["parts"]["2020-2022"] == pytest.approx(100 * np.mean(EFFECT[36:]), abs=1e-4)
    # The best fifth is two companies in ten, so it beats the average by 80% of the effect.
    assert found["bestFifthAfterCostsMinus"]["scoredCompanies"][
        "meanPercentPerMonth"] == pytest.approx(100 * (.8 * np.mean(EFFECT) - .001 / 72), abs=1e-4)
    assert found["months"] == 72 and found["companiesPerMonth"] == 20
    assert found["shuffledScores"]["shareAtLeastAsGood"] == 0
    against = cf.report(cf.linked(scores(), panel([-x for x in EFFECT])), draws=2)
    assert against["outcome"] == "REJECTED"


def test_only_the_development_months_are_read():
    later = [str(day.date()) for day in pd.date_range("2022-12-31", periods=3, freq="ME")]
    frame = scores()[lambda x: x.score_date == DAYS[0]]
    with pytest.raises(ValueError, match="same development months"):
        cf.linked(frame.assign(score_date=later[1]), panel(EFFECT, later))
    with pytest.raises(ValueError, match="same development months"):
        cf.linked(frame, panel(EFFECT))


def test_a_score_without_a_return_row_is_left_out():
    returns = panel(EFFECT)
    returns = returns[~((returns.score_date == DAYS[3]) & (returns.instrument_id == "A9"))]
    frame = cf.linked(scores(), returns)
    assert len(frame) == 72 * 20 - 1
    months, _ = cf.by_month(frame)
    assert (months[3].ranks["score"] >= cf.BEST).sum() == 3


def test_the_market_return_is_the_one_of_the_month_after_the_score(tmp_path):
    path = tmp_path / "market.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("factors.csv", "\n".join((
            "text", "", ",Mkt-RF,SMB,HML,RF", "201702,   3.57,0,0,   0.04",
            "202301,   6.65,0,0,   0.35", "", " Annual", "2017, 21.50,0,0,1")))
    months = [cf.Month(day, *[None] * 4) for day in ("2017-01-31", "2022-12-30")]
    assert cf.market_returns(path, months).tolist() == pytest.approx([.0361, .07])


def test_the_commands_write_each_file_once(tmp_path):
    bundles, inputs = tmp_path / "bundles", tmp_path / "inputs"
    bundles.mkdir()
    inputs.mkdir()
    members = []
    for i in range(5):
        cik = f"{i + 1:010d}"
        facts = {name: {"units": {"USD": [
            {"start": "2019-01-01", "end": "2019-12-31", "val": value, "filed": "2020-02-10",
             "form": "10-K"}]}} for name, value in (
                 ("NetCashProvidedByUsedInOperatingActivities", 10 + i),
                 ("NetCashProvidedByUsedInInvestingActivities", -5), ("NetIncomeLoss", 8))}
        facts["Assets"] = {"units": {"USD": [{"end": "2019-12-31", "val": 100,
                                              "filed": "2020-02-10", "form": "10-K"}]}}
        with gzip.open(bundles / f"CIK{cik}.json.gz", "wt", encoding="utf-8") as handle:
            json.dump({"cik": cik, "documents": [{
                "url": f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", "status": 200,
                "body": json.dumps({"facts": {"us-gaap": facts}})}]}, handle)
        members.append({"issuerId": uuid_of(f"research-cik:{cik}"), "instrumentId": f"id-{i}",
                        "sector": "Energy", "profile": "GENERAL", "primaryClass": True})
    members += [{**members[0], "instrumentId": "bank", "profile": "BANK"},
                {**members[0], "instrumentId": "second class", "primaryClass": False}]
    with gzip.open(inputs / "2020-02-28.json.gz", "wt", encoding="utf-8") as handle:
        json.dump({"canonical": {"inputs": members}}, handle)
    output = tmp_path / "scores.csv"
    command = ["scores", "--bundles", str(bundles), "--inputs", str(inputs), "--output",
               str(output)]
    assert cf.main(command) == 0
    written = pd.read_csv(output)
    assert written.instrument_id.tolist() == [f"id-{i}" for i in range(5)]
    assert written.score.tolist() == pytest.approx([.1, .3, .5, .7, .9])
    with pytest.raises(SystemExit, match="never replaced"):
        cf.main(command)

    scores().to_csv(tmp_path / "all.csv", index=False)
    panel(EFFECT).to_csv(tmp_path / "panel.csv", index=False)
    assert cf.main(["shuffle", "--scores", str(tmp_path / "all.csv"), "--seed", "1", "--output",
                    str(tmp_path / "mixed.csv")]) == 0
    test = ["test", "--scores", str(tmp_path / "all.csv"), "--panel", str(tmp_path / "panel.csv"),
            "--draws", "2", "--output", str(tmp_path / "report.json")]
    assert cf.main(test) == 0
    assert json.loads((tmp_path / "report.json").read_text())["outcome"] == "PASSED"
    with pytest.raises(SystemExit, match="never replaced"):
        cf.main(test)
