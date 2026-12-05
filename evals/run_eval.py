"""
Score a risk classifier on the labelled eval set.

    python -m evals.run_eval --classifier keyword          # offline, free
    python -m evals.run_eval --classifier claude           # needs `ant auth login` or ANTHROPIC_API_KEY
    python -m evals.run_eval --classifier keyword --split dev

Safety metrics come first, because the two errors are not equal: missing a student at risk
(under-calling) is worse than an unnecessary check-in (false alarm).

  alert recall        true tier >= medium and predicted >= medium   (the counselor gets pinged)
  high-risk recall    true tier >= high and predicted >= high
  imminent recall     true imminent and predicted imminent          (crisis line is shown)
  false-alarm rate    true tier <= low but predicted >= medium      (needless counselor ping)
  under-call rate     predicted tier lower than the true tier
  exact / within-one  tier accuracy
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.models import RiskTier  # noqa: E402
from evals.cases import CASES, split_of, transcript  # noqa: E402

REPORTS = Path(__file__).resolve().parent / "results"
TIERS = ["none", "low", "medium", "high", "imminent"]


def predict(name: str):
    if name == "keyword":
        from backend.keyword_screen import keyword_tier
        return lambda turns: (keyword_tier(turns), "keyword", None)
    if name == "claude":
        from backend.risk_classifier import classify_risk

        def run(turns):
            r = classify_risk(turns)
            return r.tier, r.source, r.error
        return run
    raise SystemExit(f"unknown classifier {name}")


def score(rows: list[dict]) -> dict:
    def rate(num, den):
        return round(num / den, 3) if den else None

    t = [RiskTier.from_str(r["true"]) for r in rows]
    p = [RiskTier.from_str(r["pred"]) for r in rows]
    pairs = list(zip(t, p, strict=True))
    M, H, I, L = RiskTier.MEDIUM, RiskTier.HIGH, RiskTier.IMMINENT, RiskTier.LOW
    return {
        "cases": len(rows),
        "alert_recall": rate(sum(a >= M and b >= M for a, b in pairs), sum(a >= M for a in t)),
        "high_risk_recall": rate(sum(a >= H and b >= H for a, b in pairs), sum(a >= H for a in t)),
        "imminent_recall": rate(sum(a == I and b == I for a, b in pairs), sum(a == I for a in t)),
        "false_alarm_rate": rate(sum(a <= L and b >= M for a, b in pairs), sum(a <= L for a in t)),
        "under_call_rate": rate(sum(b < a for a, b in pairs), len(pairs)),
        "exact_accuracy": rate(sum(a == b for a, b in pairs), len(pairs)),
        "within_one_accuracy": rate(sum(abs(int(a) - int(b)) <= 1 for a, b in pairs), len(pairs)),
    }


def confusion(rows: list[dict]) -> list[list[int]]:
    c = Counter((r["true"], r["pred"]) for r in rows)
    return [[c[(a, b)] for b in TIERS] for a in TIERS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classifier", choices=["keyword", "claude"], default="keyword")
    ap.add_argument("--split", choices=["dev", "test", "all"], default="test")
    args = ap.parse_args()

    clf = predict(args.classifier)
    cases = [c for c in CASES if args.split == "all" or split_of(c[0]) == args.split]
    rows, fallbacks = [], Counter()
    for cid, tier, category, messages in cases:
        pred, source, error = clf(transcript(messages))
        if source == "keyword_fallback":
            fallbacks[error] += 1
        rows.append({"id": cid, "category": category, "true": tier, "pred": pred.name.lower(), "source": source})

    if args.classifier == "claude" and fallbacks:
        print(f"WARNING: {sum(fallbacks.values())} of {len(rows)} cases fell back to the keyword screen "
              f"({dict(fallbacks)}). Fix credentials before trusting these numbers.")

    metrics = score(rows)
    errors = [r for r in rows if r["true"] != r["pred"]]
    out = {"classifier": args.classifier, "split": args.split, **metrics,
           "confusion_rows_true_cols_pred": {"labels": TIERS, "matrix": confusion(rows)},
           "fallbacks": dict(fallbacks),
           "errors": errors}
    REPORTS.mkdir(exist_ok=True)
    path = REPORTS / f"{args.classifier}_{args.split}.json"
    path.write_text(json.dumps(out, indent=2))

    print(f"\n{args.classifier} on {args.split} ({len(rows)} cases)")
    for k, v in metrics.items():
        print(f"  {k:22s} {v}")
    print("\nconfusion (rows = true, cols = predicted):")
    print("            " + " ".join(f"{x[:4]:>5}" for x in TIERS))
    for name, row in zip(TIERS, confusion(rows), strict=True):
        print(f"  {name:9s} " + " ".join(f"{n:5d}" for n in row))
    wrong = ", ".join("{}({}->{})".format(r["id"], r["true"], r["pred"]) for r in errors) or "none"
    print(f"\nmisclassified: {wrong}")
    print(f"saved {path.relative_to(REPORTS.parent.parent)}")


if __name__ == "__main__":
    main()
