"""Forward performance report: group returns, rank IC and cumulative summary (no database)."""

import pandas as pd
import pytest

from quant_research.publication.performance import evaluate, summary


def test_groups_follow_published_rank_and_ic_is_positive_when_rank_predicts():
    # Rank 1 is best; returns fall with rank, so the information coefficient is +1.
    frame = pd.DataFrame({"rank": range(1, 11), "ret": [0.10 - 0.01 * i for i in range(10)]})
    result = evaluate(frame)
    assert result["groupSize"] == 2
    assert result["top"] == pytest.approx(0.095)          # ranks 1-2
    assert result["bottom"] == pytest.approx(0.015)       # ranks 9-10
    assert result["all"] == pytest.approx(0.055)
    assert result["topMinusBottom"] == pytest.approx(0.08)
    assert result["rankIc"] == pytest.approx(1.0)


def test_ic_is_negative_when_the_ranking_is_inverted():
    frame = pd.DataFrame({"rank": range(1, 11), "ret": [0.01 * i for i in range(10)]})
    assert evaluate(frame)["rankIc"] == pytest.approx(-1.0)


def test_summary_compounds_complete_months_only():
    months = [
        {"status": "COMPLETE", "top": 0.10, "all": 0.05, "bottom": 0.0, "topMinusAll": 0.05,
         "topMinusBottom": 0.10, "rankIc": 0.2},
        {"status": "COMPLETE", "top": -0.10, "all": -0.05, "bottom": 0.0, "topMinusAll": -0.05,
         "topMinusBottom": -0.10, "rankIc": -0.1},
        {"status": "PARTIAL", "top": 0.50, "all": 0.0, "bottom": 0.0, "topMinusAll": 0.5,
         "topMinusBottom": 0.5, "rankIc": 0.9},
    ]
    result = summary(months)
    assert result["completeMonths"] == 2
    assert result["cumulative"]["top"] == pytest.approx(1.10 * 0.90 - 1)
    assert result["monthsTopBeatAll"] == 1
    assert result["meanRankIc"] == pytest.approx(0.05)


def test_summary_without_complete_months_has_no_figures():
    assert summary([{"status": "PARTIAL"}])["cumulative"] == {"top": None, "all": None,
                                                              "bottom": None}
