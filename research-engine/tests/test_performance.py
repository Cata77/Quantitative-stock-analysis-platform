"""Forward performance report: summary over the rows of research.monthly_performance()."""

import pytest

from quant_research.publication.performance import summary, table


def month(status, top, everything, bottom, ic, cumulative=None):
    row = {"status": status, "top": top, "all": everything, "bottom": bottom, "rankIc": ic,
           "scoreDate": "2026-01-30", "model": "1.0.0", "entry": "2026-02-02",
           "exit": "2026-02-27", "evaluatedExit": "2026-02-27"}
    if top is not None:
        row["topMinusAll"] = top - everything
        row["topMinusBottom"] = top - bottom
    row.update(cumulative or {})
    return row


def test_summary_counts_complete_months_and_takes_cumulative_from_the_last():
    months = [
        month("COMPLETE", 0.10, 0.05, 0.0, 0.2,
              {"cumulativeTop": 0.10, "cumulativeAll": 0.05, "cumulativeBottom": 0.0}),
        month("COMPLETE", -0.10, -0.05, 0.0, -0.1,
              {"cumulativeTop": -0.01, "cumulativeAll": -0.0025, "cumulativeBottom": 0.0}),
        month("PARTIAL", 0.50, 0.0, 0.0, 0.9),
    ]
    result = summary(months)
    assert result["completeMonths"] == 2
    assert result["cumulative"]["top"] == pytest.approx(-0.01)
    assert result["monthsTopBeatAll"] == 1
    assert result["monthsTopBeatBottom"] == 1
    assert result["meanRankIc"] == pytest.approx(0.05)


def test_summary_without_complete_months_has_no_figures():
    result = summary([month("NOT_STARTED", None, None, None, None)])
    assert result["cumulative"] == {"top": None, "all": None, "bottom": None}
    assert result["meanRankIc"] is None


def test_table_is_plain_ascii_for_windows_consoles():
    months = [month("NOT_STARTED", None, None, None, None)]
    text = table({"months": months, "summary": summary(months)})
    text.encode("ascii")
    assert "NOT_STARTED" in text
