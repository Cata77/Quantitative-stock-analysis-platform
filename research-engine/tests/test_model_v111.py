"""P5: model 1.11.0 = 1.10.0 without redistributing the weight of missing components."""

import copy
import json
from pathlib import Path

import pytest

from quant_research.model.flexible import FAMILIES, effective_weights, manifest, score
from quant_research.publication.certification import certify

FIXTURES = Path(__file__).parents[1] / "fixtures"
WEIGHTS = {"value": .5, "quality": .3, "momentum": .2}
FACTORS = {1: .5, 2: .8, 3: 1.0}


def prepared():
    return json.loads((FIXTURES / "model-v1.11/prepared.json").read_text(encoding="utf-8"))


def scored(version, rows=None):
    document = prepared()
    report = score(copy.deepcopy(rows or document["rows"]), as_of=document["as_of"],
                   version=version)
    return {r["instrument_id"]: r for r in report["rows"]}


def available(row, family):
    return [m for m in row["metrics"].values()
            if m["family"] == family and m["clipped_z"] is not None]


def test_only_the_combination_of_the_metrics_changes_in_the_manifest():
    new, old = manifest("1.11.0"), manifest("1.10.0")
    assert {k for k in new if new[k] != old.get(k)} == {
        "version", "preprocessing", "flexible_policy", "missing_component_policy"}
    assert {k for k in new["preprocessing"]
            if new["preprocessing"][k] != old["preprocessing"][k]} == {"missing"}
    assert new["preparation_version"] == "canonical-preparation-v9"
    policy = new["missing_component_policy"]
    r = policy["within_family_correlation"]
    expected = {str(k): pytest.approx(k * (1 + 2 * r) / (3 * (1 + (k - 1) * r)))
                for k in (1, 2, 3)}
    assert policy["family_factors"] == {"value": expected, "quality": expected,
                                        "momentum": {"1": 1}}


@pytest.mark.parametrize("value,quality,momentum", [
    (3, 3, 1), (2, 3, 1), (1, 2, 1), (0, 3, 1), (2, 0, 1), (0, 0, 1), (1, 0, 0), (3, 3, 0)])
def test_a_missing_component_never_moves_its_weight(value, quality, momentum):
    counts = {"value": value, "quality": quality, "momentum": momentum}
    weights = effective_weights(manifest("1.11.0"), {f: [{}] * n for f, n in counts.items()})
    for family, n in counts.items():
        factor = 0 if n == 0 else 1 if family == "momentum" else FACTORS[n]
        assert weights[family] == WEIGHTS[family] * factor
    old = effective_weights(manifest("1.10.0"), {f: [{}] * n for f, n in counts.items()})
    assert sum(old.values()) == pytest.approx(1)
    assert all(weights[f] <= old[f] + 1e-15 for f in FAMILIES)


def test_complete_scores_are_those_of_1_10_and_partial_ones_shrink():
    old, new = scored("1.10.0"), scored("1.11.0")
    assert {k for k, r in old.items() if r["eligible"]} == {
        k for k, r in new.items() if r["eligible"]}
    kinds = set()
    for key, row in new.items():
        before = old[key]
        # Everything up to the normalized metrics is the same.
        for name, metric in row["metrics"].items():
            for field in ("raw", "directed", "clipped_z", "cohort", "reason"):
                assert metric[field] == before["metrics"][name][field]
        assert (row["families"], row["coverage"], row["reasons"], row["warnings"],
                row["score_status"]) == (before["families"], before["coverage"],
                                         before["reasons"], before["warnings"],
                                         before["score_status"])
        if not row["eligible"]:
            assert row["composite"] is None
            continue
        kinds.add(tuple(len(available(row, f)) for f in FAMILIES))
        if row["score_status"] == "COMPLETE":
            assert row["composite"] == before["composite"]
        contributions = [m["contribution"] for m in row["metrics"].values()
                         if m["contribution"] is not None]
        assert sum(contributions) == pytest.approx(row["composite"])
        expected = sum(WEIGHTS[f] * (1 if f == "momentum" else FACTORS[len(available(row, f))])
                       * row["families"][f] for f in FAMILIES if available(row, f))
        assert row["composite"] == pytest.approx(expected)
    assert kinds == {(3, 3, 1), (2, 3, 1), (0, 3, 1), (0, 0, 1)}


def test_a_momentum_only_score_keeps_a_fifth_of_its_old_size():
    old, new = scored("1.10.0"), scored("1.11.0")
    only = [k for k, r in new.items() if r["eligible"] and r["coverage"]["normalized_metrics"] == 1]
    assert only
    for key in only:
        assert new[key]["effective_weights"] == {"value": 0, "quality": 0, "momentum": .2}
        assert new[key]["composite"] == pytest.approx(.2 * old[key]["composite"])
        # The missing families stay missing: no zero is written for them.
        assert new[key]["families"]["value"] is None
        assert new[key]["contributions"]["quality"] is None


def test_the_fixture_certifies():
    assert certify("1.11.0").implementation_version == "python-flexible-1.11.0"
