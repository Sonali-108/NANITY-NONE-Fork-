"""One "verify this" turn for findings code is not sure of. Shown once; changing nothing is a valid answer."""
from __future__ import annotations

# most certain first: a number recomputed from the files, then sentences matched by words
ADVISORY = ("equilibrium", "coverage")
MAX_ITEMS = 2 * len(ADVISORY)

ADVICE_SYSTEM = (
    "You wrote the deliverables. An automatic check noticed the points below. It is not sure of any of them and many such "
    "points are false alarms. Check each one once against the task's own documents and your files. Change a file only where "
    "the documents show it is wrong, and then keep every file that states the same value consistent. Never adjust a number "
    "just to make a point go away. Changing nothing is a normal, correct outcome. End with one short line per point: what "
    "you found, and whether you changed anything.")


def advice_message(issues: list) -> str:
    """At most one entry per category and file, so ten load cases are one point. Empty when there is nothing to show."""
    groups: dict = {}
    for i in issues:
        if i.severity == "minor" and i.category in ADVISORY:
            groups.setdefault((ADVISORY.index(i.category), i.where), []).append(i)
    points = []
    for _, group in sorted(groups.items())[:MAX_ITEMS]:
        first = group[0]
        lines = list(dict.fromkeys(i.problem for i in group))
        text = f"{first.where}: " + "; ".join(lines[:4]) + (f"; and {len(lines) - 4} more like this" if len(lines) > 4 else "")
        if first.category == "coverage":
            text += "\n   " + first.evidence[:1500]
        else:
            text += "\n   Before anything else, check that both sides use the same load case, load level (e.g. ASD or LRFD) and unit."
        points.append(f"{len(points) + 1}. {text}")
    return "VERIFY THESE\n" + "\n".join(points) if points else ""
