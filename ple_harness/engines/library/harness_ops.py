"""Operations that recur across tasks: limit tables, case envelopes, design search, dates, roll-ups, precedence."""
from __future__ import annotations

import datetime as dt
import itertools
import math
from collections import defaultdict

from ..core import I, R, calc, call, g6, need, nonneg, positive
from ..examples import Example, _add
from .expr import compile_expr


def reg(name, d, title, text, inputs, unit, aliases, example, args, expect, hand):
    def deco(fn):
        calc(name, d, title, title + ".", text, inputs, unit, "Standard method", "",
             "limits, factors and tables come from the task's documents", tuple(aliases.split(", ")), tuple(aliases.split(", ")))(fn)
        got = call(name, args).get("unit", unit)      # solvers label results by the unit they were actually given
        _add(Example(name, example, args, expect, got, hand=hand))
        return fn
    return deco


@reg("limit_check_table", "general", "Pass or fail many values against limits, with margins", "utilisation = value/limit (max) or limit/value (min)",
     [I("rows", "list", "-", "[[name, value, limit, 'max'|'min'], ...]")], "- (governing utilisation)",
     "limit, limits, pass fail, compliance, acceptance, margin table, governing", "two limits",
     {"rows": [["drift", 8, 10, "max"], ["strength", 120, 100, "min"]]}, 0.83333333, "max(8/10, 100/120)")
def limit_check_table(rows):
    need(len(rows) > 0, "no rows")
    out = []
    for name, value, limit, sense in rows:
        v, lim = float(value), float(limit)
        need(sense in ("max", "min"), "sense must be 'max' or 'min'")
        positive(limit=lim)
        need(v >= 0 and (sense == "max" or v > 0), f"{name}: value must be positive")
        u = v / lim if sense == "max" else lim / v
        out.append({"name": name, "utilisation": u, "margin": lim - v if sense == "max" else v - lim, "pass": u <= 1 + 1e-12})
    worst = max(out, key=lambda r: r["utilisation"])
    return R(worst["utilisation"], "-", [f"{r['name']}: {'PASS' if r['pass'] else 'FAIL'} u={g6(r['utilisation'])}" for r in out],
             governing=worst["name"], all_pass=all(r["pass"] for r in out), rows=out)


@reg("case_envelope", "general", "Evaluate an expression over cases: max, governing case, weighted total", "value_i = f(case i); total = sum(w_i value_i)",
     [I("expression", "str", "-", "formula in the column names"), I("columns", "list", "-", "names"), I("cases", "list", "-", "[[label, v1, v2, ...], ...]"),
      I("weights", "list", "-", "one per case (hours, probability)", [])], "- (maximum)", "envelope, load cases, bin, governing case, weighted sum",
     "two cases", {"expression": "a*b", "columns": ["a", "b"], "cases": [["c1", 2, 3], ["c2", 4, 5]], "weights": [10, 1]}, 20.0, "max(6, 20)")
def case_envelope(expression, columns, cases, weights):
    f = compile_expr(expression)
    need(cases and all(len(c) == len(columns) + 1 for c in cases), "each case is [label] plus one value per column")
    need(not weights or len(weights) == len(cases), "one weight per case")
    vals = [(c[0], f({k: float(v) for k, v in zip(columns, c[1:])})) for c in cases]
    hi, lo = max(vals, key=lambda x: x[1]), min(vals, key=lambda x: x[1])
    total = sum(float(w) * v for w, (_, v) in zip(weights, vals)) if weights else sum(v for _, v in vals)
    return R(hi[1], "-", [f"{k}: {g6(v)}" for k, v in vals], governing=hi[0], minimum=lo[1], minimum_case=lo[0],
             weighted_total=total, values=vals)


@reg("design_search", "general", "Cheapest feasible set from discrete options", "enumerate every combination; keep those meeting all constraints",
     [I("choices", "list", "-", "[[variable, [[option label, {property: value}], ...]], ...]; properties are named variable_property"),
      I("cost", "str", "-", "expression to minimise"), I("constraints", "list", "-", "[[name, expression that must be >= 0], ...]")],
     "- (cost)", "design search, select size, cheapest, optimum option, sizing from catalogue", "pick a pipe",
     {"choices": [["pipe", [["small", {"d": 1, "c": 10}], ["big", {"d": 2, "c": 25}]]]], "cost": "pipe_c",
      "constraints": [["diameter", "pipe_d - 1.5"]]}, 25.0, "only big is feasible")
def design_search(choices, cost, constraints):
    f, cons = compile_expr(cost), [(n, compile_expr(e)) for n, e in constraints]
    total = math.prod(len(o) for _, o in choices)
    need(0 < total <= 200000, f"{total} combinations: reduce the options (limit 200000)")
    feasible = []
    for combo in itertools.product(*[o for _, o in choices]):
        v = {f"{var}_{k}": float(x) for (var, _), (_, props) in zip(choices, combo) for k, x in props.items()}
        margins = {n: e(v) for n, e in cons}
        if all(m >= -1e-12 for m in margins.values()):
            feasible.append((f(v), [label for label, _ in combo], margins))
    need(feasible, "no combination meets every constraint")
    feasible.sort(key=lambda x: x[0])
    best, labels, margins = feasible[0]
    binding = min(margins, key=margins.get) if margins else ""
    return R(best, "-", [f"{labels} at cost {g6(best)}; {len(feasible)} of {total} feasible"],
             selected={var: l for (var, _), l in zip(choices, labels)}, margins=margins, binding=binding,
             next_best=[[c, l] for c, l, _ in feasible[1:4]])


def _interp1(x, xs, i_name):
    need(all(b > a for a, b in zip(xs, xs[1:])), f"{i_name} axis must increase")
    i = 0
    while i < len(xs) - 2 and x > xs[i + 1]:
        i += 1
    return i, (x - xs[i]) / (xs[i + 1] - xs[i])


@reg("table_interp_nd", "general", "Linear interpolation in a 2D or 3D table", "multilinear between the surrounding grid points",
     [I("axes", "list", "-", "[[x values], [y values], (z values)]"), I("table", "list", "-", "nested list, table[ix][iy][iz]"),
      I("point", "list", "-", "[x, y, (z)]"), I("allow_extrapolation", "bool", "-", "extend beyond the table", False)],
     "- (value)", "interpolate, double interpolation, bilinear, lookup table, 2d table", "centre of a square",
     {"axes": [[0, 1], [0, 1]], "table": [[0, 2], [4, 6]], "point": [0.5, 0.5]}, 3.0, "mean of 0,2,4,6")
def table_interp_nd(axes, table, point, allow_extrapolation):
    need(len(axes) == len(point) and 1 <= len(axes) <= 3, "one point coordinate per axis (1 to 3)")
    out_of_range = []
    cells = []
    for n, (xs, x) in enumerate(zip(axes, point)):
        need(len(xs) >= 2, "each axis needs two or more values")
        if not xs[0] <= x <= xs[-1]:
            out_of_range.append(n)
        cells.append(_interp1(float(x), xs, f"axis {n}"))
    need(allow_extrapolation or not out_of_range, f"point outside the table on axis {out_of_range}")
    total = 0.0
    for corner in itertools.product((0, 1), repeat=len(axes)):
        node, w = table, 1.0
        for bit, (i, t) in zip(corner, cells):
            node, w = node[i + bit], w * (t if bit else 1 - t)
        total += w * float(node)
    return R(total, "-", [f"at {point}: {g6(total)}"], ["extrapolated"] if out_of_range else [])


def _date(s):
    try:
        return dt.date.fromisoformat(str(s).strip())
    except ValueError:
        raise ValueError(f"date {s!r} must be YYYY-MM-DD")


@reg("date_calc", "general", "Calendar and working-day arithmetic", "add days to a date, or count days between two dates",
     [I("start", "str", "-", "YYYY-MM-DD"), I("end", "str", "-", "YYYY-MM-DD to count to", ""), I("add_days", "int", "-", "days to add when no end", 0),
      I("working", "bool", "-", "count working days only", False), I("holidays", "list", "-", "dates to skip", []),
      I("weekend", "list", "-", "weekend weekdays, Monday=0", [5, 6])], "days or date",
     "date, days between dates, business days, working days, deadline, due date, calendar", "10 working days",
     {"start": "2026-12-23", "end": "2026-12-31"}, 8, "31 - 23")
def date_calc(start, end, add_days, working, holidays, weekend):
    a, off, hol = _date(start), {int(x) for x in weekend}, {_date(h) for h in holidays}
    need(len(off) < 7, "every day is a weekend")
    is_work = lambda d: d.weekday() not in off and d not in hol
    one = dt.timedelta(days=1)
    if end:
        b = _date(end)
        need(abs((b - a).days) <= 36600, "span over 100 years")
        n = (b - a).days
        if working:       # days after start up to and including end
            step = one if b >= a else -one
            d, n = a, 0
            while d != b:
                d += step
                n += step.days if is_work(d) else 0
        return R(n, "days", [f"{a} to {b}: {n} {'working ' if working else ''}days (start excluded, end included)"])
    need(abs(add_days) <= 36600, "too many days")
    d = a
    if working:
        left, step = abs(add_days), one if add_days >= 0 else -one
        while left:
            d += step
            left -= is_work(d)
    else:
        d = a + dt.timedelta(days=add_days)
    return R(d.isoformat(), "", [f"{a} {add_days:+d} -> {d} ({d.strftime('%A')})"], weekday=d.strftime("%A"))


@reg("rollup_group", "general", "Join, group and sum rows", "sum, count, min, max per group; optional unit-rate join",
     [I("rows", "list", "-", "[[key, quantity], ...]"), I("rates", "list", "-", "[[key, rate], ...] to multiply by", [])], "- (grand total)",
     "rollup, group by, subtotal, totals, takeoff summary, join", "two keys",
     {"rows": [["a", 2], ["b", 5], ["a", 3]], "rates": [["a", 10], ["b", 2]]}, 60.0, "5x10 + 5x2")
def rollup_group(rows, rates):
    g = defaultdict(list)
    for k, q in rows:
        g[str(k)].append(float(q))
    rate = {}
    for k, r in rates:
        need(str(k) not in rate, f"two rates for {k!r}")
        rate[str(k)] = float(r)
    missing = sorted(k for k in g if rates and k not in rate)
    need(not missing, f"no rate for {missing}")
    out = {k: {"sum": math.fsum(v), "count": len(v), "min": min(v), "max": max(v),
               "amount": math.fsum(v) * rate.get(k, 1.0)} for k, v in sorted(g.items())}
    total = math.fsum(r["amount"] for r in out.values())
    return R(total, "-", [f"{k}: {g6(r['sum'])}" for k, r in out.items()], groups=out,
             unused_rates=sorted(set(rate) - set(g)))


@reg("doc_precedence", "general", "Pick the governing source by status, revision and date", "highest status rank, then latest date, then highest revision",
     [I("documents", "list", "-", "[[name, status, date YYYY-MM-DD, revision], ...]"),
      I("status_order", "list", "-", "statuses from highest to lowest authority, from the project's rules")], "document name",
     "precedence, governing document, latest revision, superseded, which document", "IFC beats a newer draft",
     {"documents": [["A", "IFC", "2026-01-01", "1"], ["B", "draft", "2026-06-01", "2"]], "status_order": ["IFC", "draft"]}, "A", "status first")
def doc_precedence(documents, status_order):
    order = [str(s).lower() for s in status_order]
    need(documents, "no documents")

    def key(d):
        need(str(d[1]).lower() in order, f"status {d[1]!r} is not in status_order")
        rev = str(d[3]).strip().upper()
        return -order.index(str(d[1]).lower()), _date(d[2]), (len(rev), rev)

    ranked = sorted(documents, key=key, reverse=True)
    tie = len(ranked) > 1 and key(ranked[0]) == key(ranked[1])
    return R(ranked[0][0], "", [f"order: {[d[0] for d in ranked]}"], ["two documents tie: read their content"] if tie else [],
             ranking=[d[0] for d in ranked])


@reg("threshold_crossing", "general", "First time a series crosses a limit", "linear interpolation between samples",
     [I("points", "list", "-", "[[t, y], ...]"), I("limit", "num", "-", "threshold"), I("direction", "str", "above|below", "crossing direction", "above")],
     "- (t)", "threshold, first exceedance, time to reach, limit crossing", "ramp", {"points": [[0, 0], [10, 100]], "limit": 25}, 2.5, "25/100 x 10")
def threshold_crossing(points, limit, direction):
    need(direction in ("above", "below"), "direction is above or below")
    s = 1 if direction == "above" else -1
    p = [(float(t), s * (float(y) - limit)) for t, y in points]
    need(p, "no points")
    if p[0][1] >= 0:
        return R(p[0][0], "-", ["already at or past the limit at the first sample"], ["crossed at or before the first sample"])
    for (t0, a), (t1, b) in zip(p, p[1:]):
        if b >= 0:
            t = t0 + (t1 - t0) * (-a) / (b - a)
            return R(t, "-", [f"crosses at {g6(t)} between {g6(t0)} and {g6(t1)}"])
    raise ValueError("the series never crosses the limit")


@reg("dominant_period", "general", "Period from a time history", "mean spacing of upward crossings of the mean value",
     [I("points", "list", "-", "[[t, y], ...]")], "- (period, units of t)", "period, frequency of oscillation, time history, cycles",
     "square-ish wave", {"points": [[0, -1], [1, 1], [2, -1], [3, 1], [4, -1], [5, 1]]}, 2.0, "crosses at 0.5, 2.5, 4.5")
def dominant_period(points):
    need(len(points) >= 4, "too few samples")
    mean = math.fsum(float(y) for _, y in points) / len(points)
    # hysteresis of 10 % of the range so noise does not count as cycles
    band = 0.1 * (max(y for _, y in points) - min(y for _, y in points))
    ups, armed, prev = [], False, None
    for t, y in points:
        d = float(y) - mean
        if d < -band / 2:
            armed = True
        if armed and d >= 0:
            t0, d0 = prev
            ups.append(t0 + (float(t) - t0) * (-d0) / (d - d0))
            armed = False
        prev = (float(t), d)
    need(len(ups) >= 2, "fewer than two full cycles in the record")
    gaps = [b - a for a, b in zip(ups, ups[1:])]
    T = sum(gaps) / len(gaps)
    warn = ["cycle lengths vary by over 20 %"] if max(gaps) - min(gaps) > 0.2 * T else []
    return R(T, "-", [f"{len(gaps)} cycles"], warn, frequency=1 / T)


@reg("reference_closure", "coordination", "Sheets affected through references", "breadth-first walk of who references a changed item",
     [I("references", "list", "-", "[[referrer, referred], ...]"), I("changed", "list", "-", "changed items"),
      I("max_depth", "int", "-", "steps to follow", 20)], "items", "reference, cross reference, affected sheets, ripple, dependency closure",
     "chain", {"references": [["B", "A"], ["C", "B"]], "changed": ["A"]}, 3, "A, B, C")
def reference_closure(references, changed, max_depth):
    back = defaultdict(set)
    for a, b in references:
        back[b].add(a)
    depth = {c: 0 for c in changed}
    frontier = list(changed)
    for d in range(1, max_depth + 1):
        frontier = [a for x in frontier for a in sorted(back[x]) if a not in depth and not depth.__setitem__(a, d)]
        if not frontier:
            break
    return R(len(depth), "items", [f"{k}: depth {v}" for k, v in depth.items()], affected=sorted(depth), depth=depth)


@reg("pack_bundles", "coordination", "Group files under a size cap", "first-fit decreasing",
     [I("files", "list", "-", "[[name, size], ...]"), I("cap", "num", "-", "size limit per bundle")], "bundles",
     "bundle, pack files, attachment size limit, split upload", "three files", {"files": [["a", 6], ["b", 5], ["c", 4]], "cap": 10}, 2, "6+4, 5")
def pack_bundles(files, cap):
    positive(cap=cap)
    bins = []
    for name, size in sorted(files, key=lambda f: (-float(f[1]), str(f[0]))):
        size = float(size)
        need(size <= cap, f"{name} alone exceeds the cap")
        for b in bins:
            if b["size"] + size <= cap:
                break
        else:
            b = {"size": 0.0, "files": []}
            bins.append(b)
        b["size"] += size
        b["files"].append(name)
    return R(len(bins), "bundles", [f"{g6(b['size'])}: {b['files']}" for b in bins], ["heuristic: may not be the fewest possible"], bundles=bins)


@reg("text_overlap_check", "coordination", "Longest run of words copied verbatim", "longest common contiguous word sequence",
     [I("text", "str", "-", "your text"), I("source", "str", "-", "source text")], "words",
     "verbatim, copied text, overlap, plagiarism, quote length", "four shared words",
     {"text": "we say the quick brown fox here", "source": "The quick brown fox jumps"}, 4, "the quick brown fox")
def text_overlap_check(text, source):
    words = lambda s: "".join(c.lower() if c.isalnum() else " " for c in s).split()
    a, b = words(text), words(source)
    need(len(a) * len(b) <= 25_000_000, "texts too long: compare in parts")
    best, end, prev = 0, 0, [0] * (len(b) + 1)
    for i, w in enumerate(a, 1):
        cur = [0] * (len(b) + 1)
        for j, x in enumerate(b, 1):
            if w == x:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, end = cur[j], i
        prev = cur
    return R(best, "words", [f"longest run: {' '.join(a[end - best:end])!r}"], run=" ".join(a[end - best:end]))
