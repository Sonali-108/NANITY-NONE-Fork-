#!/usr/bin/env python3
"""Top-1, top-5 and false-match rate of engine_search over tests/data/search_queries.tsv."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ple_harness.engines.core import rank  # noqa: E402


def cases():
    for line in (ROOT / "tests" / "data" / "search_queries.tsv").read_text().splitlines():
        if line and not line.startswith("#"):
            query, expected = line.split("\t")
            yield query, set() if expected == "-" else set(expected.split(","))


def evaluate():
    top1 = top5 = positives = negatives = false = 0
    misses = []
    for query, expected in cases():
        names = [n for _, n, _ in rank(query)[0][:5]]
        if expected:
            positives += 1
            top1 += bool(names[:1] and names[0] in expected)
            hit = bool(expected & set(names))
            top5 += hit
            if not hit:
                misses.append((query, names))
        else:
            negatives += 1
            if names:
                false += 1
                misses.append((query, names))
    return {"queries": positives + negatives, "top1": top1 / positives, "top5": top5 / positives,
            "false_match": false / negatives, "misses": misses}


if __name__ == "__main__":
    r = evaluate()
    print(f"{r['queries']} queries: top-1 {r['top1']:.1%}, top-5 {r['top5']:.1%}, false match {r['false_match']:.1%}")
    for q, names in r["misses"]:
        print(f"  miss: {q!r} -> {names}")
