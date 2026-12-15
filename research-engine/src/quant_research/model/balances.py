"""Preparation v8 (P4, model 1.9.0): an omitted preferred-equity or minority-interest line.

A company without preferred shares or noncontrolling interests leaves the line out of its balance
sheet, and XBRL then carries no fact. Up to preparation v7 that counted as missing and disabled
EV, invested capital and, through common equity, book_market. v8 sets the balance to zero for a
GENERAL row, at the date of its total assets, in two cases:

* PROVEN: the reported figures of that date leave no room for it: parent equity equals total
  equity, or liabilities plus parent equity equal the balance-sheet total (minority interest);
  every reported count of preferred shares is zero (preferred equity);
* ASSUMED: nothing the company has reported, in all visible filings, shows one. The model marks
  it with a LIMITATION. Contrary evidence (an amount, shares, preferred dividends, income of
  noncontrolling interests, a balance sheet that does not close) keeps the balance missing.

Any reported balance for the date, ambiguous ones included, is left alone. With preferred equity
zero, common equity is the parent's equity. Only facts known at the cutoff are read.
"""

from __future__ import annotations

from .engine import timestamp

PREFERRED_ZERO_SHARES = "ZERO_PREFERRED_SHARES_REPORTED_V1"
PREFERRED_NEVER_REPORTED = "ASSUMED_ZERO_PREFERRED_NEVER_REPORTED_V1"
MINORITY_PARENT_IS_TOTAL = "ZERO_MINORITY_PARENT_EQUALS_TOTAL_EQUITY_V1"
MINORITY_BALANCE_CLOSES = "ZERO_MINORITY_LIABILITIES_PLUS_PARENT_EQUITY_CLOSE_V1"
MINORITY_NEVER_REPORTED = "ASSUMED_ZERO_MINORITY_NEVER_REPORTED_V1"
COMMON_IS_PARENT = "PARENT_EQUITY_WITH_ZERO_PREFERRED_V1"
ASSUMED = {PREFERRED_NEVER_REPORTED: "ASSUMED_ZERO_PREFERRED_EQUITY",
           MINORITY_NEVER_REPORTED: "ASSUMED_ZERO_MINORITY_INTEREST"}
PREFERRED_SHARES = ("PREFERRED_SHARES_ISSUED", "PREFERRED_SHARES_OUTSTANDING")
PREFERRED_EVIDENCE = ("PREFERRED_EQUITY", *PREFERRED_SHARES, "PREFERRED_DIVIDENDS")
MINORITY_EVIDENCE = ("MINORITY_INTEREST", "REDEEMABLE_MINORITY_INTEREST", "MINORITY_INCOME")


def _put(row: dict, key: str, value: float, facts: list[dict], derivation: str) -> None:
    from .periods import _result

    evidence = _result([(fact, 1) for fact in facts])
    evidence.pop("value")
    row["values"][key] = value
    row["provenance"][key] = {**evidence, "derivation": derivation}
    row["preparation_diagnostics"].pop(key, None)


def _preferred(facts: list[dict], at: dict, parent: dict, closes: bool | None
               ) -> tuple[list[dict], str] | None:
    shares = [at[m] for m in PREFERRED_SHARES if m in at]
    if shares:
        return None if any(f["value"] for f in shares) else (shares, PREFERRED_ZERO_SHARES)
    if closes is False or any(f["value"] for f in facts if f["metric"] in PREFERRED_EVIDENCE):
        return None
    return [parent], PREFERRED_NEVER_REPORTED


def _minority(facts: list[dict], at: dict, parent: dict, closes: bool | None
              ) -> tuple[list[dict], str] | None:
    if at.get("REDEEMABLE_MINORITY_INTEREST", {}).get("value"):
        return None
    total = at.get("TOTAL_EQUITY")
    if total is not None:
        return (([parent, total], MINORITY_PARENT_IS_TOTAL)
                if total["value"] == parent["value"] else None)
    if closes is not None:
        return (([parent, at["TOTAL_LIABILITIES"], at["LIABILITIES_AND_EQUITY"]],
                 MINORITY_BALANCE_CLOSES) if closes else None)
    if any(f["value"] for f in facts if f["metric"] in MINORITY_EVIDENCE):
        return None
    parents = {f["end"]: f["value"] for f in facts if f["metric"] == "STOCKHOLDERS_EQUITY"}
    if any(f["value"] != parents.get(f["end"]) for f in facts if f["metric"] == "TOTAL_EQUITY"):
        return None
    return [parent], MINORITY_NEVER_REPORTED


def enrich_zero_balances(row: dict, item: dict, cutoff: str) -> None:
    """Set the omitted balances of a GENERAL row that its filings prove or suggest to be zero."""
    if row["profile"] != "GENERAL":
        return
    limit = timestamp(cutoff)
    facts = [f for f in item["facts"]
             if f["value"] is not None and timestamp(f["availableAt"]) <= limit
             and timestamp(f["observedAt"]) <= limit and f["end"] <= row["score_date"]]
    for suffix in ("", "_PRIOR"):
        anchor = row["provenance"].get("TOTAL_ASSETS" + suffix)
        if not anchor:
            continue
        # The cross-section holds one fact per metric and period.
        at = {f["metric"]: f for f in facts
              if f["end"] == anchor["period_end"] and f.get("start") is None}
        parent = at.get("STOCKHOLDERS_EQUITY")
        if parent is None:
            continue
        closes = None  # unknown unless both totals are reported
        if "TOTAL_LIABILITIES" in at and "LIABILITIES_AND_EQUITY" in at:
            equity = at.get("TOTAL_EQUITY", parent)
            closes = (at["TOTAL_LIABILITIES"]["value"] + equity["value"]
                      == at["LIABILITIES_AND_EQUITY"]["value"])
        for metric, rule in (("PREFERRED_EQUITY", _preferred), ("MINORITY_INTEREST", _minority)):
            if metric in at or metric + suffix in row["values"]:
                continue
            found = rule(facts, at, parent, closes)
            if found:
                _put(row, metric + suffix, 0.0, *found)
        common = "COMMON_EQUITY" + suffix
        derived = row["provenance"].get("PREFERRED_EQUITY" + suffix, {}).get("derivation")
        if (common not in row["values"] and "COMMON_EQUITY" not in at
                and derived in (PREFERRED_ZERO_SHARES, PREFERRED_NEVER_REPORTED)):
            _put(row, common, parent["value"], [parent], COMMON_IS_PARENT)
