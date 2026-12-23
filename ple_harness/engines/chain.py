"""Dependency-aware search: which calculators produce a quantity, and what still has to be read from documents.

Only calculators declared in QUANTITIES take part. A declaration names the quantity each input holds and the
quantities each result holds; `inputs` left out keep their own name, and are then always a document value.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .core import REGISTRY

MAX_DEPTH = 4


@dataclass(frozen=True)
class Q:
    inputs: dict                                  # input name -> quantity name
    outputs: dict = field(default_factory=dict)   # "value" or an output key -> (quantity name, unit)


QUANTITIES: dict[str, Q] = {
    "pipe_pressure_drop": Q({"flow_m3s": "flow.design", "d_m": "pipe.diameter", "length_m": "pipe.length",
                             "roughness_m": "pipe.roughness", "rho": "fluid.density", "mu": "fluid.viscosity",
                             "dz_m": "head.static"}, {"value": ("pressure.drop", "Pa")}),
    "head_from_pressure": Q({"pressure_pa": "pressure.drop", "rho": "fluid.density"}, {"value": ("head.total", "m")}),
    "pump_power": Q({"flow_m3s": "flow.design", "head_m": "head.total", "eff": "pump.efficiency",
                     "rho": "fluid.density"}, {"value": ("pump.power", "W")}),
    "water_properties": Q({"temp_c": "fluid.temperature"}, {"value": ("fluid.density", "kg/m3")}),
    "flow_for_heat": Q({"q_w": "heat.load", "dt_k": "temperature.difference", "rho": "fluid.density"},
                       {"value": ("flow.design", "m3/s")}),
    "sensible_heat_flow": Q({"flow_m3s": "flow.design", "dt_k": "temperature.difference", "rho": "fluid.density"},
                            {"value": ("heat.load", "W")}),
    "fan_power": Q({"flow_m3s": "flow.design", "dp_pa": "pressure.drop", "eff": "fan.efficiency"},
                   {"value": ("fan.power", "W")}),
    "three_phase_current": Q({"p_w": "load.power", "v_ll": "voltage.line", "pf": "power.factor",
                              "eff": "motor.efficiency"}, {"value": ("load.current", "A")}),
    "min_ampacity_continuous": Q({"i_continuous": "load.current"}, {"value": ("ampacity.required", "A")}),
    "required_table_ampacity": Q({"i_required": "ampacity.required"}, {"value": ("ampacity.table", "A")}),
    "voltage_drop_impedance": Q({"current_a": "load.current", "length_m": "cable.length", "v_nominal": "voltage.line",
                                 "pf": "power.factor", "r_ohm_per_km": "cable.resistance",
                                 "x_ohm_per_km": "cable.reactance"}, {"value": ("voltage.drop", "V")}),
    "kva_required": Q({"p_kw": "load.power_kw", "pf": "power.factor"}, {"value": ("load.kva", "kVA")}),
    "transformer_full_load_current": Q({"kva": "load.kva", "v": "voltage.line"}, {"value": ("load.current", "A")}),
    "beam_formulas": Q({"load": "load.beam", "length_m": "span", "e_pa": "material.modulus",
                        "i_m4": "section.inertia"},
                       {"value": ("beam.moment", "N m"), "deflection_m": ("beam.deflection", "m"),
                        "v_max_n": ("beam.shear", "N")}),
}


def _producers(quantity: str) -> list[str]:
    return [n for n, q in QUANTITIES.items() if n in REGISTRY and any(o == quantity for o, _ in q.outputs.values())]


def _resolve(quantity: str, have: set, seen: tuple, depth: int):
    """(steps in run order, quantities to read from documents) using the shortest branch."""
    if quantity in have:
        return [], []
    if quantity in seen or depth >= MAX_DEPTH:
        return [], [quantity]
    best = None
    for name in _producers(quantity):
        calc, decl = REGISTRY[name], QUANTITIES[name]
        steps, missing = [], []
        for i in calc.inputs:
            q = decl.inputs.get(i.name)
            if q is None or q == "head.static":
                if i.required:
                    missing.append(q or f"{name}.{i.name}")
                continue
            sub_steps, sub_missing = _resolve(q, have, seen + (quantity,), depth + 1)
            if not i.required and q not in have and (sub_missing or not sub_steps):
                continue        # optional and not derivable: the default applies, and is listed by render()
            steps += [s for s in sub_steps if s not in steps]
            missing += [m for m in sub_missing if m not in missing]
        steps.append((name, quantity))
        if best is None or (len(missing), len(steps)) < (len(best[1]), len(best[0])):
            best = (steps, missing)
    return best if best else ([], [quantity])


def find_chain(want: str, have=()) -> dict:
    steps, missing = _resolve(want, set(have), (), 0)
    return {"want": want, "steps": steps, "missing": missing,
            "alternatives": [n for n in _producers(want) if not steps or n != steps[-1][0]]}


def quantities() -> list[str]:
    return sorted({o for q in QUANTITIES.values() for o, _ in q.outputs.values()})


def render(want: str, have=()) -> str:
    if not _producers(want):
        return f"no declared calculator produces {want!r}. Quantities: {', '.join(quantities())}"
    r = find_chain(want, have)
    lines = [f"chain for {want}:"]
    for n, (name, q) in enumerate(r["steps"], 1):
        calc = REGISTRY[name]
        lines.append(f"  {n}. {name} -> {q}" + (f"   (applies: {calc.applies})" if calc.applies else ""))
        used = QUANTITIES[name].inputs
        defaults = [f"{i.name} = {i.default!r}" for i in calc.inputs
                    if not i.required and used.get(i.name) not in set(have) | {s[1] for s in r["steps"]}]
        if defaults:
            lines.append("     defaults unless you pass them: " + ", ".join(defaults))
    if r["missing"]:
        lines.append("get from documents: " + ", ".join(r["missing"]))
    if r["alternatives"]:
        lines.append("other calculators for the same quantity: " + ", ".join(r["alternatives"]))
    return "\n".join(lines)
