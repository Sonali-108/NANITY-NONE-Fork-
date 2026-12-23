"""Generic solvers: equations, ODEs, linear systems, optimisation, uncertainty, fitting. Standard library only."""
from __future__ import annotations

import ast
import math
import random

from ..core import I, R, calc, call, g6, need, positive
from ..examples import Example, _add
from .expr import compile_expr
from .solvers import _solve

D = "general"


def reg(name, title, text, inputs, unit, aliases, example, args, expect, hand):
    def deco(fn):
        calc(name, D, title, title + ".", text, inputs, unit, "Numerical methods", "a formula with no calculator of its own",
             "check the formula and units against the source document", tuple(aliases.split(", ")), tuple(aliases.split(", ")))(fn)
        got = call(name, args).get("unit", unit)      # solvers label results by the unit they were actually given
        _add(Example(name, example, args, expect, got, hand=hand))
        return fn
    return deco


def _bisect(f, lo, hi):
    flo, fhi = f(lo), f(hi)
    need(flo == 0 or fhi == 0 or flo * fhi < 0, "f has the same sign at both ends: widen or move the bracket")
    if flo == 0:
        return lo
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = f(mid)
        if fm == 0 or mid in (lo, hi):
            return mid
        if (fm < 0) == (flo < 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


@reg("solve_equation", "Solve f(x) = 0 inside a bracket", "bisection on lo..hi",
     [I("expression", "str", "-", "f(x), e.g. 'x^3 - 2*x - 5'"), I("lo", "num", "-", "lower bound"), I("hi", "num", "-", "upper bound")],
     "- (x)", "root, roots, solve, implicit, trial and error, iteration", "x^2 = 2", {"expression": "x^2 - 2", "lo": 0, "hi": 2},
     1.41421356, "sqrt 2")
def solve_equation(expression, lo, hi):
    f = compile_expr(expression)
    need(hi > lo, "hi must exceed lo")
    x = _bisect(lambda x: f({"x": x}), lo, hi)
    res = f({"x": x})
    need(abs(res) < 1e-6 * (1 + abs(f({"x": lo})) + abs(f({"x": hi}))), "sign change is a jump, not a root")
    return R(x, "-", [f"f({g6(x)}) = {g6(res)}"], residual=res)


@reg("solve_linear_system", "Solve a linear system A x = b", "Gaussian elimination with pivoting; condition estimate",
     [I("a", "list", "-", "square matrix [[..], ..]"), I("b", "list", "-", "right-hand side")], "- (largest |x|)",
     "linear system, matrix, simultaneous equations", "x+y=3, x-y=1", {"a": [[1, 1], [1, -1]], "b": [3, 1]}, 2.0, "x=2, y=1")
def solve_linear_system(a, b):
    n = len(b)
    need(n > 0 and len(a) == n and all(len(r) == n for r in a), "a must be square and match b")
    a = [[float(x) for x in r] for r in a]
    x = _solve(a, [float(v) for v in b], "the matrix is singular")
    norm = lambda m: max(sum(abs(v) for v in r) for r in m)
    cols = [_solve(a, [1.0 if i == j else 0.0 for i in range(n)], "singular") for j in range(n)]
    cond = norm(a) * norm([list(r) for r in zip(*cols)])
    warn = [f"ill-conditioned (condition {cond:.2g}): small input errors change x a lot"] if cond > 1e8 else []
    return R(max(map(abs, x)), "-", [f"x = {[float(g6(v)) for v in x]}"], warn, x=x, condition=cond)


@reg("solve_ode", "Initial value problem (fourth-order Runge-Kutta)", "dy/dt = f(t, y), RK4 from t0 to t_end",
     [I("derivative", "str", "-", "f(t, y), e.g. '-0.5*y'"), I("y0", "num", "-", "value at t0"), I("t0", "num", "-", "start"),
      I("t_end", "num", "-", "end"), I("steps", "int", "-", "number of steps", 200)], "- (y at t_end)",
     "ode, differential equation, initial value, runge kutta", "decay", {"derivative": "-y", "y0": 1, "t0": 0, "t_end": 1},
     0.36787944, "exp(-1)")
def solve_ode(derivative, y0, t0, t_end, steps):
    need(1 <= steps <= 100000, "steps must be 1 to 100000")
    need(t_end != t0, "t_end must differ from t0")
    f = compile_expr(derivative)
    F = lambda t, y: f({"t": t, "y": y})

    def run(n):
        h, t, y = (t_end - t0) / n, t0, y0
        for _ in range(n):
            k1 = F(t, y)
            k2 = F(t + h / 2, y + h * k1 / 2)
            k3 = F(t + h / 2, y + h * k2 / 2)
            k4 = F(t + h, y + h * k3)
            y, t = y + h * (k1 + 2 * k2 + 2 * k3 + k4) / 6, t + h
        return y

    y, fine = run(steps), run(2 * steps)
    err = abs(fine - y)
    warn = ["step size too coarse: increase steps"] if err > 1e-3 * (abs(fine) + 1e-9) else []
    return R(fine, "-", [f"y({g6(t_end)}) = {g6(fine)}; change on halving the step = {g6(err)}"], warn, error_estimate=err)


def _nelder_mead(f, x0, step, iters=600):
    n = len(x0)
    pts = [x0] + [[v + (step[i] if i == j else 0) for i, v in enumerate(x0)] for j in range(n)]
    vals = [f(p) for p in pts]
    for _ in range(iters):
        order = sorted(range(n + 1), key=vals.__getitem__)
        pts, vals = [pts[i] for i in order], [vals[i] for i in order]
        if max(abs(a - b) for p in pts[1:] for a, b in zip(p, pts[0])) < 1e-10:
            break
        c = [sum(p[i] for p in pts[:-1]) / n for i in range(n)]
        at = lambda k: [c[i] + k * (c[i] - pts[-1][i]) for i in range(n)]
        refl = at(1)
        fr = f(refl)
        if fr < vals[0]:
            exp = at(2)
            fe = f(exp)
            pts[-1], vals[-1] = (exp, fe) if fe < fr else (refl, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = refl, fr
        else:
            con = at(-0.5)
            fc = f(con)
            if fc < vals[-1]:
                pts[-1], vals[-1] = con, fc
            else:
                pts = [pts[0]] + [[(a + b) / 2 for a, b in zip(p, pts[0])] for p in pts[1:]]
                vals = [vals[0]] + [f(p) for p in pts[1:]]
    i = min(range(n + 1), key=vals.__getitem__)
    return pts[i], vals[i]


@reg("optimize_continuous", "Bounded, constrained minimisation", "Nelder-Mead with a penalty for violated constraints",
     [I("objective", "str", "-", "expression to minimise"), I("bounds", "list", "-", "[[name, lo, hi], ...]"),
      I("constraints", "list", "-", "expressions that must be >= 0", [])], "- (objective)",
     "optimise, optimize, minimise, minimize, optimum, best, objective, bounds, constrained", "min (x-3)^2 with x <= 2",
     {"objective": "(x-3)^2", "bounds": [["x", 0, 2]]}, 1.0, "boundary x=2")
def optimize_continuous(objective, bounds, constraints):
    f, cons = compile_expr(objective), [compile_expr(c) for c in constraints]
    need(1 <= len(bounds) <= 8, "1 to 8 variables")
    names = [b[0] for b in bounds]
    lo, hi = [float(b[1]) for b in bounds], [float(b[2]) for b in bounds]
    need(all(h > l for l, h in zip(lo, hi)), "each hi must exceed lo")
    clip = lambda p: [min(max(v, l), h) for v, l, h in zip(p, lo, hi)]

    def cost(p):
        v = dict(zip(names, clip(p)))
        out = sum(abs(a - b) for a, b in zip(p, clip(p)))
        return f(v) + 1e9 * (out + sum(max(0.0, -c(v)) for c in cons))

    rng = random.Random(1)
    starts = [[(l + h) / 2 for l, h in zip(lo, hi)]] + [[rng.uniform(l, h) for l, h in zip(lo, hi)] for _ in range(7)]
    best = min((_nelder_mead(cost, s, [(h - l) / 4 for l, h in zip(lo, hi)]) for s in starts), key=lambda r: r[1])
    x = dict(zip(names, clip(best[0])))
    need(all(c(x) >= -1e-6 for c in cons), "no feasible point found")
    return R(f(x), "-", [f"at {x}"], ["local search from 8 starts: not a proof of a global minimum"], x=x)


def _draw(rng, spec):
    name, dist, a, b = spec[0], spec[1], float(spec[2]), float(spec[3])
    if dist == "normal":
        return name, rng.gauss(a, b)
    if dist == "uniform":
        return name, rng.uniform(a, b)
    if dist == "lognormal":
        return name, rng.lognormvariate(a, b)
    raise ValueError("distribution must be normal (mean, sd), uniform (lo, hi) or lognormal (mu, sigma)")


@reg("monte_carlo", "Propagate input distributions through a formula", "random sampling with a fixed seed",
     [I("expression", "str", "-", "formula in the variable names"), I("variables", "list", "-", "[[name, normal|uniform|lognormal, a, b], ...]"),
      I("samples", "int", "-", "number of samples", 20000)], "- (mean)", "monte carlo, probability, uncertainty, simulation",
     "constant", {"expression": "a*2", "variables": [["a", "uniform", 5, 5]]}, 10.0, "2 x 5")
def monte_carlo(expression, variables, samples):
    need(100 <= samples <= 200000, "samples must be 100 to 200000")
    f, rng = compile_expr(expression), random.Random(1)
    out = sorted(f(dict(_draw(rng, v) for v in variables)) for _ in range(samples))
    mean = math.fsum(out) / samples
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in out) / (samples - 1))
    pct = lambda p: out[int(p * (samples - 1))]
    return R(mean, "-", [f"mean {g6(mean)}, sd {g6(sd)}"], std=sd, p05=pct(.05), p50=pct(.5), p95=pct(.95))


@reg("sensitivity", "Rank inputs by their effect on a result", "each input moved by +/- delta percent, one at a time",
     [I("expression", "str", "-", "formula"), I("base", "list", "-", "[[name, value], ...]"), I("delta_percent", "num", "%", "change", 10.0)],
     "- (base result)", "sensitivity, tornado, which input matters", "a*b^2", {"expression": "a*b^2", "base": [["a", 2], ["b", 3]]},
     18.0, "2 x 9")
def sensitivity(expression, base, delta_percent):
    positive(delta_percent=delta_percent)
    f = compile_expr(expression)
    v = {n: float(x) for n, x in base}
    y = f(v)
    rows = []
    for n, x in v.items():
        d = abs(x) * delta_percent / 100
        lo, hi = f({**v, n: x - d}), f({**v, n: x + d})
        rows.append([n, lo, hi, abs(hi - lo)])
    rows.sort(key=lambda r: -r[3])
    return R(y, "-", [f"{r[0]}: {g6(r[1])} to {g6(r[2])}" for r in rows], ranking=rows)


@reg("unit_checked_expression", "Evaluate a formula with units carried through", "quantities as [name, value, unit]; pint checks dimensions",
     [I("expression", "str", "-", "formula in the variable names (+ - * / ^)"), I("variables", "list", "-", "[[name, value, unit], ...]"),
      I("to_unit", "str", "-", "unit of the answer")], "to_unit", "units, dimensional analysis, expression, formula with units",
     "force x distance", {"expression": "f*d", "variables": [["f", 2, "kN"], ["d", 3, "m"]], "to_unit": "kN*m"}, 6.0, "2 x 3")
def unit_checked_expression(expression, variables, to_unit):
    try:
        import pint
    except ImportError:
        raise ValueError("this calculator needs the pint package")
    from ..general import _ureg
    ureg = _ureg(pint)
    plain = {n: ureg.Quantity(float(x), u) for n, x, u in variables}
    tree = ast.parse(expression.replace("^", "**"), mode="eval")
    safe = compile(tree, "<expr>", "eval")
    for n in ast.walk(tree):
        need(isinstance(n, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Constant, ast.Load, ast.Add, ast.Sub,
                            ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd)), "use only + - * / ^ with units")
        need(not isinstance(n, ast.Name) or n.id in plain, f"unknown name {getattr(n, 'id', '')!r}")
        need(not (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow))
             or (isinstance(n.right, ast.Constant) and abs(n.right.value) <= 12), "exponents must be constants up to 12")
    try:
        out = eval(safe, {"__builtins__": {}}, plain)     # only the node types checked above can reach here
        mag = out.to(to_unit).magnitude
    except pint.errors.DimensionalityError as e:
        raise ValueError(f"units do not work out: {e}")
    return R(float(mag), to_unit, [f"{expression} = {g6(float(mag))} {to_unit}"])


@reg("fit_curve", "Nonlinear least-squares curve fit", "Levenberg-Marquardt on y = f(x, parameters)",
     [I("model", "str", "-", "f(x, ...), e.g. 'a*exp(b*x)'"), I("points", "list", "-", "[[x, y], ...]"),
      I("start", "list", "-", "[[parameter, first guess], ...]")], "- (rms residual)", "curve fit, regression, calibrate, coefficients",
     "y = 2x", {"model": "a*x", "points": [[1, 2], [2, 4]], "start": [["a", 1]]}, 0.0, "exact fit a = 2")
def fit_curve(model, points, start):
    f = compile_expr(model)
    names, p = [s[0] for s in start], [float(s[1]) for s in start]
    need(len(points) >= len(p) >= 1, "need at least as many points as parameters")
    res = lambda p: [y - f({**dict(zip(names, p)), "x": float(x)}) for x, y in points]
    r, lam = res(p), 1e-3
    for _ in range(200):
        J = []
        for k in range(len(p)):
            h = 1e-6 * (abs(p[k]) + 1e-3)
            q = p[:]
            q[k] += h
            J.append([(a - b) / h for a, b in zip(r, res(q))])
        A = [[sum(a * b for a, b in zip(J[i], J[j])) + (lam * (sum(a * a for a in J[i]) or 1) if i == j else 0)
              for j in range(len(p))] for i in range(len(p))]
        step = _solve(A, [sum(a * b for a, b in zip(J[i], r)) for i in range(len(p))], "a parameter has no effect on the fit")
        q = [a + b for a, b in zip(p, step)]
        rq = res(q)
        if sum(v * v for v in rq) < sum(v * v for v in r):
            done = max(abs(s) for s in step) < 1e-10
            p, r, lam = q, rq, lam / 3
            if done:
                break
        else:
            lam *= 4
            if lam > 1e10:
                break
    rms = math.sqrt(sum(v * v for v in r) / len(r))
    rms = 0.0 if rms < 1e-6 else rms
    return R(rms, "-", [f"parameters {dict(zip(names, p))}"], parameters=dict(zip(names, p)), residuals=r)


@reg("integrate_series", "Area, mean and RMS of sampled data", "trapezoidal rule on [t, y] samples",
     [I("points", "list", "-", "[[t, y], ...] with t increasing")], "- (area)", "integral, integrate, area under curve, rms, average of series",
     "triangle", {"points": [[0, 0], [1, 2], [2, 0]]}, 2.0, "two halves of 1")
def integrate_series(points):
    need(len(points) >= 2, "need two or more points")
    p = [(float(t), float(y)) for t, y in points]
    need(all(b[0] > a[0] for a, b in zip(p, p[1:])), "t must increase")
    area = sq = 0.0
    for (t0, y0), (t1, y1) in zip(p, p[1:]):
        h = t1 - t0
        area += h * (y0 + y1) / 2
        sq += h * (y0 * y0 + y0 * y1 + y1 * y1) / 3
    span = p[-1][0] - p[0][0]
    return R(area, "-", [f"area {g6(area)} over {g6(span)}"], mean=area / span, rms=math.sqrt(sq / span))
