"""Preparation v9 (P4, model 1.10.0): long-term debt reported under other concepts.

The model's debt is LongTermDebtCurrent plus LongTermDebtNoncurrent. Many GENERAL companies tag one
of them only, or neither, beside a total or a line combined with finance leases. v9 fills a part
that has no reported fact at the date of total assets, in this order:

* TOTAL: LongTermDebt minus the reported part, from the same filing, only when the total is
  larger. A total equal to the noncurrent part proves nothing: at 80 of 449 such periods the
  company also reported a nonzero current part;
* WITH LEASES: the matching LongTermDebtAndCapitalLeaseObligations line. It changes the definition
  (finance leases enter where the company combines them), so the score carries a LIMITATION. Some
  companies tag the whole debt under the noncurrent line: when it equals LongTermDebt and there is
  a current part, the noncurrent part stays missing instead of being counted twice.

DebtCurrent is not used (it holds short-term borrowings) and no zero is ever inferred here. Only
facts known at the cutoff are read; a reported part, ambiguous ones included, is left alone.
"""

from __future__ import annotations

from .balances import _put
from .engine import timestamp

FROM_TOTAL = "LONG_TERM_DEBT_TOTAL_MINUS_REPORTED_PART_SAME_FILING_V1"
WITH_LEASES = "LONG_TERM_DEBT_AND_FINANCE_LEASES_LINE_V1"
LIMITED = {WITH_LEASES: "DEBT_MAY_INCLUDE_FINANCE_LEASES"}
TOTAL = "LONG_TERM_DEBT_TOTAL"
CURRENT, NONCURRENT = "DEBT_CURRENT", "DEBT_NONCURRENT"
COMBINED = {CURRENT: "DEBT_WITH_LEASES_CURRENT", NONCURRENT: "DEBT_WITH_LEASES_NONCURRENT"}


def _from_total(at: dict, known: str) -> tuple[float, list[dict]] | None:
    total, part = at.get(TOTAL), at.get(known)
    if (total is None or part is None or part["value"] < 0 or total["value"] <= part["value"]
            or not total.get("filingId") or total["filingId"] != part.get("filingId")):
        return None
    return total["value"] - part["value"], [total, part]


def enrich_debt(row: dict, item: dict, cutoff: str) -> None:
    """Fill the missing parts of a GENERAL row's long-term debt, at both balance-sheet dates."""
    if row["profile"] != "GENERAL":
        return
    limit = timestamp(cutoff)
    facts = [f for f in item["facts"]
             if f["value"] is not None and timestamp(f["availableAt"]) <= limit
             and timestamp(f["observedAt"]) <= limit and f["end"] <= row["score_date"]]
    values = row["values"]
    for suffix in ("", "_PRIOR"):
        anchor = row["provenance"].get("TOTAL_ASSETS" + suffix)
        if not anchor:
            continue
        # The cross-section holds one fact per metric and period.
        at = {f["metric"]: f for f in facts
              if f["end"] == anchor["period_end"] and f.get("start") is None}
        for metric, known in ((CURRENT, NONCURRENT), (NONCURRENT, CURRENT)):
            if metric not in at and metric + suffix not in values:
                found = _from_total(at, known)
                if found:
                    _put(row, metric + suffix, *found, FROM_TOTAL)
        # Current first: the noncurrent line is checked against it.
        for metric in (CURRENT, NONCURRENT):
            line = at.get(COMBINED[metric])
            if metric in at or metric + suffix in values or line is None or line["value"] < 0:
                continue
            if (metric == NONCURRENT and TOTAL in at and values.get(CURRENT + suffix)
                    and at[TOTAL]["value"] == line["value"]):
                continue
            _put(row, metric + suffix, line["value"], [line], WITH_LEASES)
