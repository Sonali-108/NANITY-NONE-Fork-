"""Try-it search: run the candidates whose inputs are satisfied and show each result against a stated range."""
from __future__ import annotations

import re

from .chain import QUANTITIES
from .core import REGISTRY, call, g6, rank

MAX_CANDIDATES = 5
MAX_ATTEMPTS = 12
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_WITH_UNIT = re.compile(rf"\s*({_NUMBER})\s*(.*?)\s*")
_RANGE = re.compile(rf"\s*({_NUMBER})\s*(?:-|to|\.\.)\s*({_NUMBER})\s*(.*?)\s*")
_UNIT_SPELLING = {"m2": "m^2", "m3": "m^3", "m4": "m^4", "mm2": "mm^2", "mm4": "mm^4", "m3/s": "m^3/s",
                  "kg/m3": "kg/m^3", "kN/m3": "kN/m^3", "m/s2": "m/s^2", "Pa s": "Pa*s", "N m": "N*m", "kN m": "kN*m",
                  "length": "m", "force": "N", "force/length": "N/m", "C": "degC"}
_SUFFIX_UNITS = (("_m3s", "m3/s"), ("_m4", "m4"), ("_pa", "Pa"), ("_mm", "mm"), ("_kw", "kW"), ("_m", "m"),
                 ("_n", "N"), ("_w", "W"), ("_a", "A"), ("_v", "V"), ("_s", "s"), ("_percent", "%"))


def _convert(value: float, from_unit: str, to_unit: str):
    f, t = (_UNIT_SPELLING.get(u, u) for u in (from_unit, to_unit))
    if f == t:
        return value
    res = call("unit_convert", {"value": value, "from_unit": f, "to_unit": t})
    return None if "error" in res else res["value"]


def _targets(unit: str) -> list[str]:
    """The units an input may be in. 'N/m for udl cases, N for point cases' gives both; they differ in dimension."""
    if " for " in unit:
        return [part.split(" for ")[0].strip() for part in unit.split(",")]
    return [unit]


def _fit_input(spec, raw):
    """(value in the calculator's unit, None) or (None, reason)."""
    if spec.type not in ("num", "int"):
        return raw, None
    unitless = spec.unit.strip() in ("-", "")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return (raw, None) if unitless else (None, f"{spec.name} needs a unit ({spec.unit})")
    m = _WITH_UNIT.fullmatch(str(raw))
    if not m:
        return None, f"{spec.name}: cannot read {raw!r}"
    number, unit = float(m.group(1)), m.group(2)
    if not unit:
        return (number, None) if unitless else (None, f"{spec.name} needs a unit ({spec.unit})")
    if unitless:
        return (number / 100, None) if unit == "%" else (None, f"{spec.name} takes no unit, got {unit}")
    if " or " in spec.unit:
        return None, f"{spec.name}: its unit ({spec.unit}) depends on another input; use engine_call"
    for target in _targets(spec.unit):
        out = _convert(number, unit, target)
        if out is not None:
            return out, None
    return None, f"{spec.name}: cannot convert {unit} to {spec.unit}"


def _variants(calc, values: dict):
    """One argument set per unsupplied 'a|b|c' option input (so every case of a calculator is tried)."""
    declared = QUANTITIES.get(calc.name)
    base, problems, choice = {}, [], None
    for spec in calc.inputs:
        key = spec.name if spec.name in values else (declared.inputs.get(spec.name) if declared else None)
        if key in values:
            fitted, why = _fit_input(spec, values[key])
            if why:
                problems.append(why)
            else:
                base[spec.name] = fitted
        elif spec.required:
            if spec.type == "str" and "|" in spec.unit and choice is None:
                choice = spec
            else:
                problems.append(f"missing {spec.name}")
    if choice is None:
        return [("", base)], problems
    return [(o, {**base, choice.name: o}) for o in choice.unit.split("|")], problems


def _wanted(res: dict, want: str):
    """The result the query asks for: a named output if a word matches it, else the main value."""
    words = set(re.findall(r"[a-z]+", want.lower()))
    for key, val in res.get("outputs", {}).items():
        if isinstance(val, (int, float)) and key.split("_")[0] in words:
            unit = next((u for s, u in _SUFFIX_UNITS if key.endswith(s)), "")
            return val, unit
    return res["value"], res["unit"]


def try_search(want: str, values: dict, expect: str) -> tuple[str, list[dict]]:
    m = _RANGE.fullmatch(expect or "")
    if not m:
        return "ERROR: state the expected range first, e.g. expect='5-20 mm'", []
    lo, hi, unit = float(m.group(1)), float(m.group(2)), m.group(3)
    ranked, _, _ = rank(want)
    lines, trials, used, attempts = [], [], 0, 0
    for _, name, _ in ranked:
        calc = REGISTRY.get(name)
        if calc is None or used >= MAX_CANDIDATES:
            continue
        variants, problems = _variants(calc, values)
        if problems:
            if len(lines) < 12:
                lines.append(f"  {name}: not run ({'; '.join(problems[:3])})")
            trials.append({"calculator": name, "ran": False, "why": problems})
            used += 1
            continue
        used += 1
        for label, args in variants:
            if attempts >= MAX_ATTEMPTS:
                break
            attempts += 1
            res = call(name, args)
            title = f"{name} ({label})" if label else name
            if "error" in res:
                trials.append({"calculator": title, "ran": False, "why": [res["error"]]})
                continue
            val, got_unit = _wanted(res, want)
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                continue
            shown = _convert(val, got_unit, unit) if unit and got_unit else (val if not unit else None)
            if shown is None:
                flag, text = "unit does not match the expected range", f"{g6(val)} {got_unit}"
            else:
                flag = "within expected" if lo <= shown <= hi else ("below expected" if shown < lo else "above expected")
                text = f"{g6(shown)} {unit}".strip()
            extra = [i.name + "=" + repr(i.default) for i in calc.inputs if not i.required and i.name not in args]
            lines.append(f"  {title}: {text}  [{flag}]" + (f" (defaults: {', '.join(extra)})" if extra else ""))
            lines += [f"    WARNING: {w}" for w in res.get("warnings", [])]
            trials.append({"calculator": title, "ran": True, "value": val, "unit": got_unit, "flag": flag, "args": args})
    if not lines:
        return f"no calculator for {want!r}", trials
    head = [f"tried for {want!r}, expected {lo:g} to {hi:g} {unit}".rstrip() + ":"]
    tail = ["Choose by whether the method applies, not by which number looks right. Check inputs and units first. "
            "Agreement between two results is not proof: they may share a wrong input."]
    return "\n".join(head + lines + tail), trials
