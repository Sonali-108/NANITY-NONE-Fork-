"""Compact calculator declaration. Inputs: 'KIND name unit [=default]; ...' with KIND P (>0), Z (>=0), A (any), L (list).
Each call registers the calculator, its aliases and a hand-worked example."""
from __future__ import annotations

import math

from ._spec import A, L, P, Z, formula

KINDS = {"P": P, "Z": Z, "A": A, "L": L}
G = 9.80665
PI = math.pi
NAMES: list[str] = []      # everything declared through k(), for the tests


def _inputs(text):
    out = []
    for part in text.split(";"):
        part, _, default = part.strip().partition(" =")
        kind, name, unit = part.split(" ", 2)
        desc = name.replace("_", " ")
        if default:
            value = [] if default == "[]" else float(default)
            out.append(KINDS[kind](name, unit, desc, value))
        else:
            out.append(KINDS[kind](name, unit, desc))
    return out


def k(name, discipline, title, text, inputs, unit, aliases, fn, args, expect, hand, caveats=""):
    NAMES.append(name)
    formula(name, discipline, title, text, _inputs(inputs), unit, "Standard method", aliases, fn,
            (hand, args, expect, hand), caveats, aliases)


def solve(a, b, what="singular system"):
    from .solvers import _solve
    return _solve([list(map(float, r)) for r in a], list(map(float, b)), what)


def root(f, lo, hi, what="no solution in range"):
    from ..core import need
    flo, fhi = f(lo), f(hi)
    need(flo * fhi <= 0, what)
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2
