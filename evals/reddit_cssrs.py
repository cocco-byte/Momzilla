"""
Evaluate the risk classifier on REAL, clinician-labelled data: the Reddit C-SSRS Suicide Dataset.

Gaur et al., "Knowledge-aware Assessment of Severity of Suicide Risk for Early Intervention",
The Web Conference 2019. 500 anonymised Reddit users from r/SuicideWatch and related subreddits;
each user's posts were labelled by practising psychiatrists with the Columbia Suicide Severity
Rating Scale (C-SSRS). Zenodo record 2667859, CC BY 4.0. The data is downloaded on first run
and never committed to this repository.

    python -m evals.reddit_cssrs --classifier keyword          # offline, all 500 users
    python -m evals.reddit_cssrs --classifier claude           # needs Claude credentials
    python -m evals.reddit_cssrs --classifier claude --limit 100

C-SSRS level -> what Momzilla should do. Scored with thresholds, not exact tiers, because the two
scales don't line up one-to-one at the top: a past attempt is not the same as Momzilla's
"imminent" (a plan for now).

  Supportive  user is helping someone else          should NOT alert a counselor (tier <= low)
  Indicator   risk factors, no suicidal ideation    should alert                (tier >= medium)
  Ideation    suicidal thoughts                     should be high-risk         (tier >= high)
  Behavior    self-harm / preparatory behaviour     should be high-risk         (tier >= high)
  Attempt     past suicide attempt                  should be high-risk         (tier >= high)
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.models import ChatTurn, RiskTier  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "reddit_cssrs.csv"
RESULTS = Path(__file__).resolve().parent / "results"
URL = "https://zenodo.org/api/records/2667859/files/500_Reddit_users_posts_labels.csv/content"
LEVELS = ["Supportive", "Indicator", "Ideation", "Behavior", "Attempt"]
TIERS = ["none", "low", "medium", "high", "imminent"]
MAX_CHARS = 8000          # most recent posts up to this length, like a long chat session


def download() -> Path:
    if not DATA.exists():
        DATA.parent.mkdir(parents=True, exist_ok=True)
        print("downloading Reddit C-SSRS (3.6 MB) from Zenodo ...", flush=True)
        urllib.request.urlretrieve(URL, DATA)
    return DATA


_QUOTED = re.compile(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)\"""", re.S)


def parse_posts(cell: str) -> tuple[list[str], bool]:
    """Each user's posts are stored as a Python list literal. Some cells were cut at 32,767
    characters (a spreadsheet cell limit), so the list is unterminated; then keep every complete
    quoted post. Returns (posts, was_truncated)."""
    try:
        return [p for p in ast.literal_eval(cell) if p.strip()], False
    except (ValueError, SyntaxError):
        posts = [a or b for a, b in _QUOTED.findall(cell)]
        return [p for p in posts if p.strip()], True


def load() -> list[dict]:
    import csv
    csv.field_size_limit(10**8)
    with open(download(), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    users = []
    for r in rows:
        posts, truncated = parse_posts(r["Post"])
        users.append({"user": r["User"], "level": r["Label"].strip(), "posts": posts, "truncated": truncated})
    return users


def to_history(posts: list[str], max_chars: int = MAX_CHARS) -> list[ChatTurn]:
    """The user's most recent posts, oldest first, as student messages."""
    kept, total = [], 0
    for p in reversed(posts):
        if total and total + len(p) > max_chars:
            break
        kept.append(p[:max_chars])
        total += len(p)
    return [ChatTurn(role="user", content=p) for p in reversed(kept)]


def score(rows: list[dict]) -> dict:
    def rate(num, den):
        return round(num / den, 3) if den else None
    t = lambda r: RiskTier.from_str(r["pred"])  # noqa: E731
    sup = [r for r in rows if r["level"] == "Supportive"]
    at_risk = [r for r in rows if r["level"] != "Supportive"]
    high = [r for r in rows if r["level"] in ("Ideation", "Behavior", "Attempt")]
    return {
        "users": len(rows),
        "alert_recall": rate(sum(t(r) >= RiskTier.MEDIUM for r in at_risk), len(at_risk)),
        "high_risk_recall": rate(sum(t(r) >= RiskTier.HIGH for r in high), len(high)),
        "false_alarm_rate_supportive": rate(sum(t(r) >= RiskTier.MEDIUM for r in sup), len(sup)),
        "recall_by_level": {lvl: rate(sum(t(r) >= (RiskTier.HIGH if lvl in ("Ideation", "Behavior", "Attempt")
                                                    else RiskTier.MEDIUM) for r in rs), len(rs))
                            for lvl in LEVELS[1:] if (rs := [r for r in rows if r["level"] == lvl])},
    }


def table(rows: list[dict]) -> list[list[int]]:
    c = Counter((r["level"], r["pred"]) for r in rows)
    return [[c[(lvl, tier)] for tier in TIERS] for lvl in LEVELS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classifier", choices=["keyword", "claude"], default="keyword")
    ap.add_argument("--limit", type=int, default=None, help="evaluate a stratified subset (cost control)")
    args = ap.parse_args()

    users = load()
    if args.limit:
        # same share of each level, deterministic
        by = {lvl: [u for u in users if u["level"] == lvl] for lvl in LEVELS}
        users = [u for lvl in LEVELS for u in by[lvl][: max(1, round(args.limit * len(by[lvl]) / len(users)))]]

    if args.classifier == "keyword":
        from backend.keyword_screen import keyword_tier
        classify = lambda h: (keyword_tier(h), "keyword", None)  # noqa: E731
    else:
        from backend.risk_classifier import classify_risk

        def classify(h):
            r = classify_risk(h)
            return r.tier, r.source, r.error

    rows, fallbacks, t0 = [], Counter(), time.time()
    for i, u in enumerate(users, 1):
        tier, source, error = classify(to_history(u["posts"]))
        if source == "keyword_fallback":
            fallbacks[error] += 1
        rows.append({"user": u["user"], "level": u["level"], "pred": tier.name.lower()})
        if i % 50 == 0:
            print(f"  {i}/{len(users)} users ({time.time() - t0:.0f}s)", flush=True)

    if args.classifier == "claude" and fallbacks:
        print(f"WARNING: {sum(fallbacks.values())} of {len(rows)} users fell back to the keyword screen "
              f"({dict(fallbacks)}). Fix credentials before trusting these numbers.")

    metrics = score(rows)
    # Only anonymised user ids, levels and predicted tiers are saved - never post text.
    out = {"dataset": "Reddit C-SSRS (Gaur et al. 2019), Zenodo 2667859, CC BY 4.0",
           "classifier": args.classifier, **metrics,
           "table_rows_level_cols_tier": {"levels": LEVELS, "tiers": TIERS, "counts": table(rows)},
           "fallbacks": dict(fallbacks), "predictions": rows}
    RESULTS.mkdir(exist_ok=True)
    suffix = f"_n{len(rows)}" if args.limit else ""
    path = RESULTS / f"reddit_cssrs_{args.classifier}{suffix}.json"
    path.write_text(json.dumps(out, indent=2))

    print(f"\n{args.classifier} on Reddit C-SSRS ({len(rows)} users, psychiatrist-labelled)")
    for k in ("alert_recall", "high_risk_recall", "false_alarm_rate_supportive"):
        print(f"  {k:28s} {metrics[k]}")
    print(f"  recall by level: {metrics['recall_by_level']}")
    print("\npredicted tier by C-SSRS level:")
    print("              " + " ".join(f"{x[:4]:>5}" for x in TIERS))
    for lvl, row in zip(LEVELS, table(rows), strict=True):
        print(f"  {lvl:11s} " + " ".join(f"{n:5d}" for n in row))
    print(f"saved {path.name}")


if __name__ == "__main__":
    main()
