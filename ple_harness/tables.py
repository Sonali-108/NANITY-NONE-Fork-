"""Input and result tables: what each division records, in a form code can compare.

Both divisions record the same two tables:
  inputs   every key number taken from the task or its files: quantity, value, unit, source file, location
  results  every number the answer rests on: quantity, value, unit, and the basis (calculator or hand formula)

A division ends each step with one JSON object {"inputs": [...], "results": [...], "note": "..."}. This module
parses that tolerantly, merges it into the values saved so far (the next step starts with a fresh context and
only these saved values), and renders it back as compact text.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from typing import Any

from .tester import parse_json_block

MAX_RENDER_ROWS = 80


@dataclass
class Row:
    quantity: str
    value: Any
    unit: str = ""
    source_file: str = ""
    location: str = ""
    basis: str = ""
    quote: str = ""          # short verbatim text from the cited file that shows the value
    qid: str = ""            # stable quantity id from the plan's quantity schema ("" when the quantity is not in it)

    def as_dict(self) -> dict:
        return asdict(self)


def norm_name(text: str) -> str:
    """Quantity names are compared in this form: lower case, words only, single spaces."""
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def norm_qid(v: Any) -> str:
    """Quantity ids compare case-blind and without punctuation: "Q-07", "q07" and "Q 07" are one id."""
    return re.sub(r"[^a-z0-9]+", "", str(v or "").lower())


def row_key(r: Row) -> str:
    """What identifies a row when tables are merged: its stable id when it has one, else its normalised name."""
    return f"#{r.qid}" if r.qid else norm_name(r.quantity)


def _coerce_value(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        try:
            return float(s.replace(",", "")) if re.fullmatch(r"[-+]?[\d,]*\.?\d+(?:[eE][-+]?\d+)?", s) else s
        except ValueError:
            return s
    return v


def _first(d: dict, *keys: str) -> Any:
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return ""


def parse_rows(raw: Any) -> list[Row]:
    """Tolerant: accepts the key spellings models tend to use; drops rows with no name or no value."""
    rows: list[Row] = []
    for it in raw if isinstance(raw, list) else []:
        if not isinstance(it, dict):
            continue
        name = str(_first(it, "quantity", "name", "item")).strip()
        val = _first(it, "value", "result", "val")
        if not name or val == "":
            continue
        rows.append(Row(name, _coerce_value(val), str(_first(it, "unit", "units")).strip(),
                        str(_first(it, "source_file", "file", "source")).strip(),
                        str(_first(it, "location", "loc", "where")).strip(),
                        str(_first(it, "basis", "method", "calculator")).strip(),
                        str(_first(it, "quote", "verbatim", "excerpt")).strip(),
                        norm_qid(_first(it, "qid", "quantity_id", "id"))))
    return rows


def parse_step_reply(text: str) -> tuple[list[Row], list[Row], str]:
    """(inputs, results, note) from a step's final reply. ValueError when there is no usable JSON object."""
    data = parse_json_block(text)
    if not isinstance(data, dict) or not ({"inputs", "results"} & set(data)):
        raise ValueError("the reply has no JSON object with 'inputs' and 'results'")
    return parse_rows(data.get("inputs")), parse_rows(data.get("results")), str(data.get("note", "")).strip()


FORCE_UNITS = {"kip", "kips", "k", "lbf", "lb", "lbs", "kn", "n"}
LINE_UNITS = {"plf", "klf", "lb/ft", "lbs/ft", "lbf/ft", "lb/lf", "lbf/lf", "kip/ft", "kips/ft", "k/ft", "kn/m", "n/m"}
KIND_SUFFIX = {"force": " (total force)", "line": " (line load)"}


def load_kind(unit: str) -> str:
    """'force' or 'line' (force per length) for the two units a model most often files under one name, else ''."""
    u = str(unit or "").strip().lower().rstrip(".")
    return "force" if u in FORCE_UNITS else "line" if u in LINE_UNITS else ""


def merge_rows(old: list[Row], new: list[Row]) -> list[Row]:
    """Rows saved so far plus a step's rows; a later row for the same quantity replaces the earlier one.
    A total force and a line load under one name are two quantities: both are kept, under different names."""
    def base(r: Row) -> str:
        name = r.quantity
        for s in KIND_SUFFIX.values():
            name = name.removesuffix(s)
        return f"#{r.qid}" if r.qid else norm_name(name)

    out: dict[str, dict[str, Row]] = {}
    for r in [*old, *new]:
        slot, kind = out.setdefault(base(r), {}), load_kind(r.unit)
        if not kind or "" in slot:              # no unit either way: the same quantity, restated
            slot.clear()
        slot[kind] = r
    rows = []
    for slot in out.values():
        for kind, r in slot.items():
            if len(slot) > 1 and not r.quantity.endswith(KIND_SUFFIX[kind]):
                r = replace(r, quantity=r.quantity + KIND_SUFFIX[kind])
            rows.append(r)
    return rows


def _fmt(v: Any) -> str:
    return f"{v:.6g}" if isinstance(v, float) and not isinstance(v, bool) else str(v)


def render_rows(rows: list[Row], inputs: bool) -> str:
    """One line per row. Inputs show where they came from; results show how they were obtained."""
    if not rows:
        return "(none yet)"
    lines = []
    for r in rows[:MAX_RENDER_ROWS]:
        tail = (f" [{r.source_file}{' @ ' + r.location if r.location else ''}]" if inputs and r.source_file
                else f" (basis: {r.basis})" if not inputs and r.basis else "")
        lines.append(f"- {'[' + r.qid + '] ' if r.qid else ''}{r.quantity} = {_fmt(r.value)} {r.unit}".rstrip() + tail)
    if len(rows) > MAX_RENDER_ROWS:
        lines.append(f"- ... {len(rows) - MAX_RENDER_ROWS} more rows")
    return "\n".join(lines)


def results_json(rows: list[Row]) -> dict:
    """What a verifier reads from $PLE_RESULTS: {quantity: {"value", "unit"}}, keyed by the model's own names."""
    return {r.quantity: {"value": r.value, "unit": r.unit} for r in rows}
