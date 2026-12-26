"""Wall force equilibrium, checked by code: in each load direction the wall line forces must add up to at least the base shear.

Direct shears add up to V and torsional shears in the walls along the load cancel, so the sum of magnitudes can exceed V
(torsion, enveloped eccentricities) but can never be less than it. Only a shortfall is reported. Reads the results table,
spreadsheet/CSV tables with a wall column and JSON records (also inside a zip); anything it cannot read unambiguously is
left alone, and when nothing at all could be compared that is logged.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from .compare import convert
from .critic import Issue
from .tables import Row, norm_name

RTOL = 0.02
OTHER_LOAD = 0.5      # a case under half of an unlabelled base shear carries some other load: not comparable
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


def _grids(name: str, data: bytes):
    ext = Path(name).suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        for ws in wb.worksheets:
            yield ws.title, [list(r) for r in ws.iter_rows(values_only=True, max_row=2000)]
        wb.close()
    elif ext == ".csv":
        yield Path(name).stem, list(csv.reader(data.decode("utf-8-sig", "ignore").splitlines()))


def _files(name: str, data: bytes):
    """(name, bytes) of a deliverable, or of each readable member when it is a zip."""
    if Path(name).suffix.lower() != ".zip":
        yield name, data
        return
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for m in z.namelist()[:200]:
            if Path(m).suffix.lower() in (".json", ".xlsx", ".xlsm", ".csv"):
                yield f"{name}/{m}", z.read(m)


# ------------------------------------------------------------------ JSON records
ASD_SEISMIC = 0.7                                  # allowable-stress wall forces against a strength-level base shear
UNIT_SUFFIX = re.compile(r"(?:^| )(kips?|kn|lbf|lbs?)$")
NAME_FIELDS = ("wall", "wall id", "wall line", "wall name", "side", "name", "id", "label", "element", "quantity")
CASE_FIELDS = ("case", "load case", "lc")
DIR_FIELDS = ("direction", "load direction", "loading", "dir")
AXIS = {"x": "x", "y": "y", "ew": "x", "e w": "x", "east west": "x", "ns": "y", "n s": "y", "north south": "y"}
NOT_BASE = re.compile(r"\b(unit|wall|per|level|story|storey|floor|roof|diaphragm|ratio|coefficient|weight|capacity)\b")


def _walk(node, path=(), ctx=None, skip=frozenset()):
    """(key path, number, context) for every number; the context is what the enclosing objects say about it."""
    ctx = ctx or {"case": "", "dir": "", "unit": "", "names": ()}
    if id(node) in skip:
        return
    if isinstance(node, dict):
        ctx = dict(ctx)
        for k, v in node.items():
            key = norm_name(k)
            if not isinstance(v, str):
                continue
            if key in CASE_FIELDS:
                ctx["case"] = norm_name(v).replace("load case ", "").replace(" ", "")
            elif key in DIR_FIELDS:
                ctx["dir"] = AXIS.get(norm_name(v)) or _direction(norm_name(v))
            elif key in ("unit", "units", "force unit"):
                ctx["unit"] = v.strip()
            elif key in NAME_FIELDS:
                ctx["names"] = ctx["names"] + ((key, norm_name(v)),)
        for k, v in node.items():
            yield from _walk(v, path + (norm_name(k),), ctx, skip)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v, path, ctx, skip)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield path, node, ctx


def _loaded_pair(by_side: dict, direction: str) -> dict:
    """One case states all four walls: keep the walls along its load (the others only carry torsion)."""
    totals = {d: sum(v for s, v in by_side.items() if SIDES[s] == d) for d in ("x", "y")}
    d = direction or max(totals, key=totals.get)
    return {s: v for s, v in by_side.items() if SIDES[s] == d}


def _case_tables(node, path=(), taken=None):
    """(case, direction, {side: kips}) for objects keyed by wall side under a wall-force key."""
    if isinstance(node, list):
        for v in node:
            yield from _case_tables(v, path, taken)
        return
    if not isinstance(node, dict):
        return
    sides = {SHORT.get(norm_name(k), norm_name(k)): v for k, v in node.items()}
    sides = {s: v for s, v in sides.items() if s in SIDES and isinstance(v, (int, float)) and not isinstance(v, bool)}
    names = [norm_name(p) for p in path]
    at = next((i for i, p in enumerate(names) if re.search(r"\bwalls?\b", p) and FORCE.search(p.replace("walls", "wall"))
               and not NOT_TOTAL.search(p)), None)
    if len(sides) >= 2 and at is not None and len(path) > at + 1:
        m = UNIT_SUFFIX.search(names[at])
        kips = {s: _kips(v, {"kips": "kip", "lbs": "lbf"}.get(m.group(1), m.group(1))) if m else None for s, v in sides.items()}
        if m and all(k is not None for k in kips.values()):
            taken.add(id(node))
            label = str(path[-1])
            yield norm_name(label).replace(" ", ""), _direction(norm_name(label)), kips
    for k, v in node.items():
        yield from _case_tables(v, path + (k,), taken)


def _from_json(where: str, doc) -> tuple[list, list]:
    walls, shears, taken = [], [], set()
    text = json.dumps(doc).lower()
    scale = ASD_SEISMIC if re.search(r'"(design_?format|design_?method)": "asd', text) else 1.0
    for case, direction, by_side in _case_tables(doc, (), taken):
        for side, k in _loaded_pair(by_side, direction).items():
            walls.append((case, SIDES[side], side, k, f"{side} wall force (case {case})"))
    for path, value, ctx in _walk(doc, skip=taken):
        parts = list(path)
        m = next((m for p in reversed(parts) if (m := UNIT_SUFFIX.search(p))), None)
        unit = m.group(1) if m else ctx["unit"]
        k = _kips(value, {"kips": "kip", "lbs": "lbf"}.get(unit.lower(), unit))
        if k is None:
            continue
        parts = [UNIT_SUFFIX.sub("", p).strip() for p in parts]
        text = " ".join(p for p in parts if p)
        case = ctx["case"] or _case(text)
        direction = ctx["dir"] or next((AXIS[p] for p in reversed(parts) if p in AXIS), "") or _direction(text)
        if (re.search(r"\bbase shear\b", text) or (parts[-1:] == ["v"] and "seismic" in text)) and not NOT_BASE.search(text):
            shears.append((case, direction, k * scale))
            continue
        start = next((i for i, p in enumerate(parts) if re.search(r"\bwalls?\b", p)), None)
        named = [v for key, v in ctx["names"] if key.startswith("wall") or key == "side"]
        if start is None and not named:
            if not any("wall" in v for _, v in ctx["names"]):
                continue
            start = len(parts)
        scope = " ".join(parts[start:] if start is not None else parts[-1:])
        if not FORCE.search(text.replace("walls", "wall")) or NOT_TOTAL.search(scope):
            continue
        labels = named or [v for _, v in ctx["names"]]
        sides = {_side(v, True) for v in labels} | {SHORT.get(p, _side(p, False)) for p in parts[start or 0:]}
        sides.discard("")
        if len(sides) != 1:
            continue
        side = sides.pop()
        walls.append((case, direction or SIDES[side], side, k, f"{side} wall force ({'.'.join(path)})"))
    return walls, shears


def _number(v):
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None if isinstance(v, bool) else v


def _from_grid(title: str, grid: list[list]) -> list:
    """Wall forces from a table with a 'wall' column and exactly one total force column that states its unit."""
    walls, head, wide = [], None, None
    for row in grid:
        cells = [str(c).strip() if c is not None else "" for c in row]
        names = [norm_name(c) for c in cells]
        cols = {}
        for i, c in enumerate(names):
            m = re.fullmatch(r"([nsew]|north|south|east|west)(?: wall)? (kips?|kn|lbf?|lbs)", c)
            if m:
                cols[SHORT.get(m.group(1), m.group(1))] = (i, {"kips": "kip", "lbs": "lbf"}.get(m.group(2), m.group(2)))
        ci = next((i for i, c in enumerate(names) if c in ("case", "load case", "lc")), None)
        if len(cols) >= 2 and ci is not None and "wall" in norm_name(title):
            wide = (ci, next((i for i, c in enumerate(names) if c in ("dir", "direction")), None), cols)
            continue
        if wide is not None:
            ci, di, cols = wide
            found = {s: _kips(_number(row[i]), u) for s, (i, u) in cols.items() if i < len(row)}
            found = {s: k for s, k in found.items() if k is not None}
            direction = AXIS.get(norm_name(cells[di])) or _direction(norm_name(cells[di])) if di is not None and di < len(cells) else ""
            case = norm_name(cells[ci]).replace(" ", "") if ci < len(cells) else ""
            if case and found:
                walls += [(case, SIDES[s], s, k, f"{s} wall force ({title})") for s, k in _loaded_pair(found, direction).items()]
            continue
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


def equilibrium_issues(results: list[Row], root: Path | None = None, deliverables: list[str] = (), log=None) -> list[Issue]:
    walls, shears = _from_rows(results)
    sets = [("results table", walls, shears)]
    for rel in deliverables:
        try:
            members = list(_files(rel, (Path(root) / rel).read_bytes()))
        except Exception:                      # an unreadable file is reported by the critic
            continue
        for name, data in members:
            try:
                found, own = [], []
                if name.lower().endswith(".json"):
                    found, own = _from_json(name, json.loads(data.decode("utf-8-sig")))
                else:
                    for title, grid in _grids(name, data):
                        found += _from_grid(title, grid)
                sets.append((name, found, own))
            except Exception:
                continue
    out, compared, seen, skipped = [], 0, set(), set()
    for where, found, own in sets:
        groups: dict = {}
        for case, direction, side, k, label in found:
            g = groups.setdefault((case, direction), {})
            if k >= g.get(side, (0.0, ""))[0]:
                g[side] = (k, label)
        for (case, direction), g in sorted(groups.items()):
            v = _shear_for(shears, case, direction)
            if v is None:                      # no base shear in the results table: the file's own
                v = _shear_for(own, case, direction)
            own_case = bool(case) and any(c == case for c, _, _ in shears + own)
            if "erect" in case and not own_case:
                skipped.add(case)              # an erection case has its own loads: only its own base shear applies
                continue
            if v is None or len(g) < 2:
                continue
            total = sum(k for k, _ in g.values())
            if case and not own_case and total < v * OTHER_LOAD:
                skipped.add(case)
                continue
            compared += 1
            key = (case, direction, round(total, 1), round(v, 1))
            if key in seen or total >= v * (1 - RTOL):     # the same file loose and inside the zip is one finding
                continue
            seen.add(key)
            sure = own_case or not case                    # a base shear shared by several cases may not be this case's load
            parts = ", ".join(f"{label} = {k:.4g}" for k, label in g.values())
            out.append(Issue(
                "major" if sure else "minor", "equilibrium", where,
                f"{'load case ' + case.upper() + ', ' if case else ''}{direction.upper()} loading: the wall forces add to "
                f"{total:.4g} kip but the base shear is {v:.4g} kip", parts,
                ("" if sure else "verify this first, the base shear is not stated for this case: ") +
                "every part of the base shear must reach the wall bases: check for a missing load (such as the walls' own "
                "inertia) or a diaphragm-only force used in place of the base shear, then recompute the wall forces"))
    if log is not None and skipped:
        log(f"equilibrium: not checked for cases {', '.join(sorted(skipped))} (no base shear for their load)")
    if log is not None and not compared:
        log("equilibrium: not checked (no wall forces and base shear that could be compared)")
    return out
