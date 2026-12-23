"""A small safe evaluator for the formulas a model passes to the generic solvers. No attributes, no indexing,
no names beyond the variables given and the maths functions below."""
from __future__ import annotations

import ast
import math
import operator

FUNCS = {n: getattr(math, n) for n in ("sqrt", "exp", "log", "log10", "sin", "cos", "tan", "asin", "acos", "atan",
                                         "atan2", "sinh", "cosh", "tanh", "radians", "degrees", "floor", "ceil")}
FUNCS.update(abs=abs, min=min, max=max)
CONSTS = {"pi": math.pi, "e": math.e}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod, ast.Pow: math.pow}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Eq: operator.eq,
        ast.NotEq: operator.ne}


def compile_expr(text: str):
    """Return f(variables) for `text`; raises ValueError on anything outside plain arithmetic."""
    text = str(text).replace("^", "**")
    if len(text) > 1000:
        raise ValueError("expression too long")
    try:
        tree = ast.parse(text, mode="eval").body
    except SyntaxError:
        raise ValueError(f"cannot read expression {text!r}")

    def ev(n, v):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id in v:
                return v[n.id]
            if n.id in CONSTS:
                return CONSTS[n.id]
            raise ValueError(f"unknown name {n.id!r} in {text!r}")
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            return _BIN[type(n.op)](ev(n.left, v), ev(n.right, v))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd, ast.Not)):
            x = ev(n.operand, v)
            return -x if isinstance(n.op, ast.USub) else (not x if isinstance(n.op, ast.Not) else x)
        if isinstance(n, ast.Compare) and all(type(o) in _CMP for o in n.ops):
            left = ev(n.left, v)
            for op, right in zip(n.ops, n.comparators):
                r = ev(right, v)
                if not _CMP[type(op)](left, r):
                    return False
                left = r
            return True
        if isinstance(n, ast.BoolOp):
            vals = [ev(x, v) for x in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return FUNCS[n.func.id](*[ev(a, v) for a in n.args])
        raise ValueError(f"not allowed in an expression: {ast.dump(n)[:60]}")

    return lambda variables=None: ev(tree, variables or {})
