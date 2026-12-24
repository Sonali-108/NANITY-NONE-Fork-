"""Wall force equilibrium, checked by code: in each load direction the wall line forces must add up to at least the base shear.

Direct shears add up to V and torsional shears in the walls along the load cancel, so the sum of magnitudes can exceed V
(torsion, enveloped eccentricities) but can never be less than it. Only a shortfall is reported. Reads the results table and
spreadsheet/CSV tables with a wall column; anything it cannot read unambiguously is left alone.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .compare import convert
from .critic import Issue
from .tables import Row, norm_name

RTOL = 0.02
SIDES = {"north": "x", "south": "x", "east": "y", "west": "y"}           # the load direction a wall on this side resists
SHORT = {"n": "north", "s": "south", "e": "east", "w": "west"}
FORCE = re.compile(r"\b(force|forces|shear|reaction)\b")
NOT_TOTAL = re.compile(r"\b(unit|direct|torsion|torsional|self|inertia|weight|capacity|allowable|strength|chord|collector|"
                       r"overturning|moment|drift|stress|per|level|story|storey|floor|roof|pier|diaphragm|ratio|dcr)\b")
CASE = re.compile(r"\b(?:load case|case|lc)\s+([a-z]{0,3}\d+[a-z]?|[a-z])\b|\b([a-z]{1,2}\d{2,3})\b")


def _case(text: str) -> str:
    m = CASE.search(text)
    return (m.group(1) or m.group(2)) if m else ""


def _direction(text: str) -> str:
    t = f" {text} "
    if re.search(r" (e w|ew|east west|x dir\w*|x direction|x loading|vx) ", t):
        return "x"
    if re.search(r" (n s|ns|north south|y dir\w*|y direction|y loading|vy) ", t):
        return "y"
    return ""


def _side(text: str, short: bool) -> str:
    """The one wall side the text names ('' when none or several). Single letters count only next to 'wall' or in a wall column."""
    text = re.sub(r"\b(east west|north south|e w|n s)\b", " ", text)
    found = {w for w in SIDES if re.search(rf"\b{w}\b", text)}
    letters = re.findall(r"\b([nsew])\b", text) if short else re.findall(r"\b([nsew]) wall\b|\bwall ([nsew])\b", text)
    for m in letters:
        found.add(SHORT[m if isinstance(m, str) else (m[0] or m[1])])
    return found.pop() if len(found) == 1 else ""


def _kips(value, unit: str) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not unit:
        return None
    v = convert(float(value), unit, "kip")
    return None if v is None else abs(v)


def _from_rows(rows: list[Row]) -> tuple[list, list]:
    walls, shears = [], []
    for r in rows:
        name, k = norm_name(r.quantity), _kips(r.value, r.unit)
        if k is None:
            continue
        if re.search(r"\bbase shear\b", name) and "wall" not in name:
            shears.append((_case(name), _direction(name), k))
        elif "wall" in name and FORCE.search(name) and not NOT_TOTAL.search(name):
            side = _side(name, False)
            if side:
                walls.append((_case(name), _direction(name) or SIDES[side], side, k, r.quantity))
    return walls, shears


def _grids(path: Path):
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            yield ws.title, [list(r) for r in ws.iter_rows(values_only=True, max_row=2000)]
        wb.close()
    elif ext == ".csv":
        yield path.stem, list(csv.reader(path.read_text("utf-8", "ignore").splitlines()))


def _number(v):
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None if isinstance(v, bool) else v


def _from_grid(title: str, grid: list[list]) -> list:
    """Wall forces from a table with a 'wall' column and exactly one total force column that states its unit."""
    walls, head = [], None
    for row in grid:
        cells = [str(c).strip() if c is not None else "" for c in row]
        names = [norm_name(c) for c in cells]
        wall = next((i for i, c in enumerate(names) if c in ("wall", "wall line", "wall id", "wall name")), None)
        if wall is not None:
            forces = []
            for i, c in enumerate(names):
                m = re.search(r"[(\[]\s*(kips?|k|kn|lbf?|lbs)\s*[)\]]", cells[i], re.I)
                if m and FORCE.search(c) and not NOT_TOTAL.search(c):
                    forces.append((i, "kip" if m.group(1).lower() in ("k", "kips") else m.group(1)))
            if len(forces) > 1:
                forces = [f for f in forces if "total" in names[f[0]]]
            head = None if len(forces) != 1 else (
                wall, forces[0], next((i for i, c in enumerate(names) if c in ("case", "load case", "lc")), None),
                next((i for i, c in enumerate(names) if c in ("direction", "load direction", "loading")), None))
            continue
        if head is None:
            continue
        wi, (fi, unit), ci, di = head
        get = lambda i: norm_name(cells[i]) if i is not None and i < len(cells) else ""
        k = _kips(_number(row[fi]) if fi < len(row) else None, unit)
        side = _side(get(wi), True)
        if k is None or not side:
            continue
        case = get(ci).replace("load case ", "").replace(" ", "") or _case(norm_name(title))
        walls.append((case, _direction(get(di)) or SIDES[side], side, k, f"{cells[wi]} wall force ({title})"))
    return walls


def _shear_for(shears: list, case: str, direction: str) -> float | None:
    """The base shear of this case and direction: the most specific label that matches, and only if it is one value."""
    ok = [(bool(c) + bool(d), v) for c, d, v in shears if c in ("", case) and d in ("", direction)]
    if not ok:
        return None
    best = max(s for s, _ in ok)
    values = [v for s, v in ok if s == best]
    return values[0] if max(values) - min(values) <= RTOL * max(values) else None


def equilibrium_issues(results: list[Row], root: Path | None = None, deliverables: list[str] = ()) -> list[Issue]:
    walls, shears = _from_rows(results)
    sets = [("results table", walls)]
    for rel in deliverables:
        try:
            found = []
            for title, grid in _grids(Path(root) / rel):
                found += _from_grid(title, grid)
            sets.append((rel, found))
        except Exception:                      # an unreadable file is reported by the critic
            continue
    out = []
    for where, found in sets:
        groups: dict = {}
        for case, direction, side, k, label in found:
            g = groups.setdefault((case, direction), {})
            if k >= g.get(side, (0.0, ""))[0]:
                g[side] = (k, label)
        for (case, direction), g in sorted(groups.items()):
            v = _shear_for(shears, case, direction)
            if v is None or len(g) < 2:
                continue
            total = sum(k for k, _ in g.values())
            if total >= v * (1 - RTOL):
                continue
            parts = ", ".join(f"{label} = {k:.4g}" for k, label in g.values())
            out.append(Issue(
                "major", "equilibrium", where,
                f"{'load case ' + case.upper() + ', ' if case else ''}{direction.upper()} loading: the wall forces add to "
                f"{total:.4g} kip but the base shear is {v:.4g} kip", parts,
                "every part of the base shear must reach the wall bases: check for a missing load (such as the walls' own "
                "inertia) or a diaphragm-only force used in place of the base shear, then recompute the wall forces"))
    return out
