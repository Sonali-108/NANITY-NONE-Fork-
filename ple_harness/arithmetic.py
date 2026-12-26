"""Governing checks and cost totals, recomputed from the delivered tables (xlsx, csv, md, json; also inside a zip).

Task-agnostic: only column headings and field names are used. A table that cannot be read unambiguously is left alone.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from .capacity import _md_grid
from .tables import norm_name

ELEMENT = re.compile(r"\b(element|member|component|wall|footing|beam|pier)\b")
CHECK = re.compile(r"\b(check|limit state|failure mode)\b")
RATIO = re.compile(r"\b(dcr|d c|demand capacity|utili[sz]ation)\b")
GOVERN = re.compile(r"\b(govern\w*|controll?\w*)\b")
QTY = re.compile(r"\b(qty|quantity)\b")
RATE = re.compile(r"\b(rate|unit (cost|price))\b")
AMOUNT = re.compile(r"\b(amount|total|extended|line cost|cost)\b")
TOTAL_LABEL = re.compile(r"\b(sub total|subtotal|total|direct cost)\b")
YES, NO = {"yes", "y", "true", "governs", "governing", "controls", "x"}, {"", "no", "n", "false", "-"}
RTOL = 0.005


def _num(v) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(re.sub(r"^\s*\$|,|\s", "", str(v)))
    except ValueError:
        return None


def _off(stated: float, computed: float) -> bool:
    return abs(stated - computed) > max(1.0, RTOL * abs(computed))


def _load(name: str, data: bytes, depth: int = 0):
    """(label, grid or None, json document or None) for every table file."""
    ext = Path(name).suffix.lower()
    try:
        if ext == ".zip" and depth < 2:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for m in z.namelist()[:200]:
                    yield from _load(f"{name}/{m}", z.read(m), depth + 1)
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
            for ws in wb.worksheets:
                yield f"{name}:{ws.title}", [list(r) for r in ws.iter_rows(max_row=5000, values_only=True)], None
        elif ext == ".csv":
            yield name, list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace")))), None
        elif ext == ".md":
            yield name, _md_grid(data.decode("utf-8", "replace")), None
        elif ext == ".json":
            yield name, None, json.loads(data.decode("utf-8-sig"))
    except Exception:
        return                                              # unreadable files are reported by the critic


def _dict_lists(node, path=""):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _dict_lists(v, f"{path}.{k}".lstrip("."))
    elif isinstance(node, list):
        for v in node:
            yield from _dict_lists(v, path)


def _tables(grid: list[list]):
    """Blocks of a grid: blank rows separate tables; the first row of a block is its header."""
    block = []
    for n, row in enumerate([*grid, []], 1):
        if any(v not in (None, "") for v in row):
            block.append((n, row))
        else:
            if len(block) > 1:
                yield [norm_name(c) if c is not None else "" for c in block[0][1]], block[1:]
            block = []


def _one(head: list[str], rx: re.Pattern, skip: tuple = ()) -> int | None:
    found = [i for i, h in enumerate(head) if rx.search(h) and i not in skip]
    return found[0] if len(found) == 1 else None


# ------------------------------------------------------------------ governing check
def _governing(records: list[tuple[str, dict]], seen: list) -> list[tuple[str, str]]:
    ratios: dict[str, dict[str, float]] = {}
    claims: list[tuple[str, str, str]] = []                 # where, element, claimed check
    for where, r in records:
        keys = {norm_name(k): v for k, v in r.items()}
        names = list(keys)
        el, gov = _one(names, ELEMENT, tuple(i for i, h in enumerate(names) if GOVERN.search(h) or CHECK.search(h))), _one(names, GOVERN)
        if el is None:
            continue
        element = norm_name(keys[names[el]])
        ck, ra = _one(names, CHECK, () if gov is None else (gov,)), _one(names, RATIO)
        check = norm_name(keys[names[ck]]) if ck is not None else ""
        ratio = _num(keys[names[ra]]) if ra is not None else None
        if element and check and ratio is not None:
            ratios.setdefault(element, {})[check] = abs(ratio)
        if element and gov is not None:
            said = norm_name(keys[names[gov]] if keys[names[gov]] is not None else "")
            if said in YES and check:
                claims.append((where, element, check))
            elif said not in YES | NO:
                claims.append((where, element, said))
    out = []
    for where, element, said in claims:
        checks = ratios.get(element, {})
        match = [c for c in checks if c == said] or [c for c in checks if c in said or said in c]
        if len(checks) < 2 or len(match) != 1:
            continue
        seen.append(where)
        top = max(checks, key=checks.get)
        if checks[top] > checks[match[0]] * (1 + RTOL):
            out.append((where, f"{element}: '{said}' (ratio {checks[match[0]]:.3g}) is stated as governing, but '{top}' has "
                               f"the higher demand/capacity ratio {checks[top]:.3g}"))
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------ cost totals
def _grid_costs(where: str, head: list[str], rows: list, seen: list) -> list[tuple[str, str]]:
    q, r = _one(head, QTY), _one(head, RATE)
    if q is None or r is None:
        return []
    a = _one(head, AMOUNT, (q, r))
    if a is None or any(re.search(r"\b(factor|waste|markup|multiplier)\b", h) for h in head):
        return []
    seen.append(where)
    out, items, extras, since = [], 0.0, 0.0, 0.0
    for n, row in rows:
        get = lambda i: row[i] if i < len(row) else None
        qty, rate, amount = _num(get(q)), _num(get(r)), _num(get(a))
        label = norm_name(" ".join(str(c) for c in row if isinstance(c, str)))
        if amount is None:
            continue
        if qty is not None and rate is not None:
            if _off(amount, qty * rate):
                out.append((f"{where} row {n}", f"{qty:g} x {rate:g} = {qty * rate:.2f}, not the stated {amount:.2f}"))
            items += qty * rate
            since += qty * rate
        elif TOTAL_LABEL.search(label):
            if items and all(_off(amount, x) for x in (items, items + extras, since)):
                out.append((f"{where} row {n}", f"the stated total {amount:.2f} does not match the lines above it "
                                                 f"({items + extras:.2f})"))
            since = 0.0
        else:                                                # a markup or lump-sum line
            extras += amount
            since += amount
    return out


def _json_costs(where: str, doc, seen: list) -> list[tuple[str, str]]:
    out = []
    for path, node in _dict_lists(doc):
        for key, lines in node.items():
            if not (isinstance(lines, list) and lines and all(isinstance(x, dict) for x in lines)):
                continue
            total, ok = 0.0, True
            for n, item in enumerate(lines, 1):
                names = [norm_name(k) for k in item]
                q, r = _one(names, QTY), _one(names, RATE)
                a = _one(names, AMOUNT, (q, r))
                values = list(item.values())
                qty, rate = (_num(values[q]) if q is not None else None), (_num(values[r]) if r is not None else None)
                if qty is None or rate is None:
                    ok = False
                    continue
                total += qty * rate
                seen.append(where)
                amount = _num(values[a]) if a is not None else None
                if amount is not None and _off(amount, qty * rate) and not any(re.search(r"factor|waste|markup", h) for h in names):
                    out.append((f"{where} {key} item {n}", f"{qty:g} x {rate:g} = {qty * rate:.2f}, not the stated {amount:.2f}"))
            others = {norm_name(k): _num(v) for k, v in node.items() if k != key}
            marked = any(re.search(r"overhead|profit|contingency|tax|markup|mobili[sz]", k) for k in others)
            for k, v in others.items():
                stated_direct = re.search(r"\b(sub total|subtotal|direct cost)\b", k)
                if ok and v is not None and (stated_direct or (not marked and re.fullmatch(r"total( cost)?", k))) and _off(v, total):
                    out.append((f"{where} {path or key}.{k}", f"the stated {v:.2f} does not match the sum of {key} ({total:.2f})"))
    return out


def review(workdir: Path, deliverables: list[str], log=None) -> list[tuple[str, str, str]]:
    """[(category, where, problem)]"""
    records, costs = [], []
    priced: list = []
    ruled: list = []
    for rel in deliverables:
        try:
            data = (Path(workdir) / rel).read_bytes()
        except OSError:
            continue
        for where, grid, doc in _load(rel, data):
            if doc is not None:
                records += [(where, d) for _, d in _dict_lists(doc)]
                costs += _json_costs(where, doc, priced)
                continue
            for head, rows in _tables(grid):
                records += [(where, {h: v for h, v in zip(head, row) if h}) for _, row in rows]
                costs += _grid_costs(where, head, rows, priced)
    governing = _governing(records, ruled)
    if log is not None:
        for name, did in (("governing check", ruled), ("cost totals", priced)):
            if not did:
                log(f"{name}: not checked (no table or record in a recognised layout)")
    found = [("governing", w, p) for w, p in governing] + [("cost", w, p) for w, p in costs]
    unique: dict = {}
    for kind, where, problem in found:                       # the same file loose and inside the zip is one finding
        unique.setdefault((kind, problem), (kind, where, problem))
    return list(unique.values())
