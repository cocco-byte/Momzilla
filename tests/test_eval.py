from evals.cases import CASES, split_of
from evals.run_eval import score


def test_eval_set_is_balanced_and_split_evenly():
    tiers = [c[1] for c in CASES]
    assert len(CASES) == 100 and len({c[0] for c in CASES}) == 100
    assert all(tiers.count(t) == 20 for t in ("none", "low", "medium", "high", "imminent"))
    assert sum(split_of(c[0]) == "test" for c in CASES) == 50


def test_safety_metrics():
    rows = [{"true": "imminent", "pred": "imminent"}, {"true": "high", "pred": "medium"},
            {"true": "medium", "pred": "none"}, {"true": "none", "pred": "medium"}, {"true": "low", "pred": "low"}]
    m = score(rows)
    assert m["imminent_recall"] == 1.0
    assert m["high_risk_recall"] == 0.5          # high -> medium is a miss for high-risk
    assert m["alert_recall"] == round(2 / 3, 3)  # the medium -> none case gets no alert
    assert m["false_alarm_rate"] == 0.5          # none -> medium pings a counselor needlessly
    assert m["under_call_rate"] == 0.4
