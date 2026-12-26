#!/usr/bin/env python3
"""Where a template or catalogue lists the allowed values of a field, a deliverable must use one of them exactly.

Lists are read from: spreadsheet drop-down validations, "enum" / "allowed_values" entries in JSON, and files with
"catalog" (or "catalogue") in their name. A JSON template's "<... key of the ... system ...>" placeholder ties its field
to the catalogue's list of systems. Stdlib plus openpyxl; runs alone inside the task container.

    python3 allowed_values.py --root /path/to/task --deliverable out/design.json [...]     (prints JSON)
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path

LIST_KEYS = {"enum", "allowed", "allowed values", "permitted values", "valid values"}
TOO_GENERIC = {"", "name", "id", "type", "description", "status", "value", "unit", "note", "notes", "item", "source"}
UNREAD: set = set()               # template fields whose list could not be read
MAX_FILES = 3000
MAX_BYTES = 20_000_000


def field(s) -> str:
    f = re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()
    return re.sub(r" (name|id)$", "", f)


def _grids(name: str, data: bytes):
    """(sheet, rows, worksheet or None)."""
    ext = Path(name).suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        for ws in wb.worksheets:
            yield ws.title, [list(r) for r in ws.iter_rows(values_only=True, max_row=3000)], ws
    elif ext == ".csv":
        yield "", list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace")))), None


def _nodes(node):
    if isinstance(node, dict):
        yield node
        node = list(node.values())
    if isinstance(node, list):
        for v in node:
            yield from _nodes(v)


def _add(out: dict, name: str, values, source: str) -> None:
    f = field(name)
    values = {v.strip() for v in values if isinstance(v, str) and v.strip()}
    if f not in TOO_GENERIC and values:
        out.setdefault(f, {}).update({v: source for v in values})


def lists_in(path: Path, rel: str, out: dict) -> None:
    data = path.read_bytes()
    catalogue = "catalog" in path.name.lower()
    ext = path.suffix.lower()
    if ext == ".json":
        for node in _nodes(json.loads(data.decode("utf-8-sig"))):
            for key, v in node.items():
                if isinstance(v, dict):
                    for k, allowed in v.items():
                        if k.replace("_", " ").lower() in LIST_KEYS and isinstance(allowed, list):
                            _add(out, key, allowed, rel)
                m = re.fullmatch(r"(?:allowed|permitted|valid)[_ ](.+?)s", key, re.I)
                if m and isinstance(v, list):
                    _add(out, m.group(1), v, rel)
                if catalogue and isinstance(v, dict) and key.lower().endswith("s") and all(isinstance(x, dict) for x in v.values()):
                    _add(out, key[:-1], list(v), rel)
                if catalogue and isinstance(v, list) and key.lower().endswith("s"):
                    single = key[:-1]
                    for item in v:
                        if isinstance(item, str):
                            _add(out, single, [item], rel)
                        elif isinstance(item, dict):           # an entry may be named by its name or by its id
                            _add(out, single, [x for k, x in item.items() if field(k) in ("name", "id", "", field(single))
                                               or k.lower() in ("name", "id")], rel)
        return
    for _, rows, ws in _grids(path.name, data):
        if not rows:
            continue
        if catalogue:
            for i, head in enumerate(rows[0]):
                if head:
                    _add(out, head, [r[i] for r in rows[1:] if i < len(r)], rel)
        for dv in (ws.data_validations.dataValidation if ws is not None else []):
            f1 = str(dv.formula1 or "")
            if dv.type != "list":
                continue
            if f1.startswith('"'):
                allowed = f1.strip('"').split(",")
            else:                                              # a cell range, on this or another sheet
                sheet, _, ref = f1.lstrip("=").rpartition("!")
                source = ws.parent[sheet.strip("'")] if sheet else ws
                cells = source[ref.replace("$", "")]
                cells = cells if isinstance(cells, tuple) else ((cells,),)
                allowed = [c.value for row in cells for c in (row if isinstance(row, tuple) else (row,))]
            for rng in dv.sqref.ranges:
                head = next((rows[n][rng.min_col - 1] for n in range(min(rng.min_row - 1, len(rows)) - 1, -1, -1)
                             if rng.min_col - 1 < len(rows[n]) and rows[n][rng.min_col - 1]), None)
                if head:
                    _add(out, head, allowed, rel)


PLACEHOLDER = re.compile(r"^<.*>$", re.S)


def link_templates(path: Path, lists: dict) -> None:
    """A template field whose placeholder asks for a key/name/mark of a catalogued thing takes that catalogue's list."""
    for node in _nodes(json.loads(path.read_text("utf-8-sig"))):
        for key, v in node.items():
            if not (isinstance(v, str) and PLACEHOLDER.match(v.strip())) or field(key) in lists:
                continue
            words = set(field(v).split())
            wanted = [f for f in lists if f == field(key)
                      or (words & {"key", "mark", "name"} and set(f.split()) <= words | set(field(key).split()))]
            if not wanted:
                if words & {"key", "mark"}:
                    UNREAD.add(key)
                continue
            best = max(wanted, key=lambda f: (len(f.split()), len(f)))
            allowed = dict(lists[best])
            for code in re.findall(r"\b([A-Z]+\d+) for\b", v):        # "<mark, or X0 for none>"
                allowed[code] = next(iter(allowed.values()))
            lists[field(key)] = allowed


def used_in(name: str, data: bytes, depth: int = 0):
    """(where, field, value) for every text a deliverable puts in a named field."""
    ext = Path(name).suffix.lower()
    if ext == ".zip" and depth < 2:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for m in z.namelist()[:200]:
                yield from used_in(f"{name}/{m}", z.read(m), depth + 1)
    elif ext == ".json":
        for node in _nodes(json.loads(data.decode("utf-8-sig"))):
            for k, v in node.items():
                if isinstance(v, str):
                    yield name, field(k), v.strip()
    else:
        for sheet, rows, _ in _grids(name, data):
            head = [field(c) if c else "" for c in rows[0]] if rows else []
            for n, row in enumerate(rows[1:], 2):
                for h, v in zip(head, row):
                    if isinstance(v, str):
                        yield f"{name}{':' + sheet if sheet else ''} row {n}", h, v.strip()


def check(root: Path, deliverables: list[Path]) -> list[dict]:
    UNREAD.clear()
    skip = {d.resolve() for d in deliverables}
    out_dirs = {d.resolve().parent for d in deliverables} - {root.resolve()}
    lists: dict = {}
    seen, templates = 0, []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", "node_modules", ".venv"}]
        for fn in files:
            p = Path(dirpath) / fn
            if p.suffix.lower() not in (".json", ".csv", ".xlsx", ".xlsm") or p.resolve() in skip or p.resolve().parent in out_dirs:
                continue
            seen += 1
            if seen > MAX_FILES:
                break
            try:
                if p.stat().st_size <= MAX_BYTES:
                    if p.suffix.lower() == ".json":
                        templates.append(p)
                    lists_in(p, str(p.relative_to(root)), lists)
            except Exception:
                continue
    for p in templates:
        try:
            link_templates(p, lists)
        except Exception:
            continue
    for key in sorted(UNREAD):
        print(f"allowed values: {key} not checked (no readable list for it)", file=sys.stderr)
    found = {}
    for d in deliverables:
        try:
            for where, f, v in used_in(d.name, d.read_bytes()):
                allowed = lists.get(f, {})
                if len(allowed) >= 2 and v and v not in allowed:
                    found.setdefault((f, v), {"where": where, "field": f, "value": v,
                                              "allowed": sorted(allowed)[:12], "source": sorted(set(allowed.values()))[0]})
        except Exception:
            continue
    return list(found.values())[:20]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", required=True)
    ap.add_argument("--deliverable", action="append", default=[])
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    dels = [Path(d) if Path(d).is_absolute() else root / d for d in a.deliverable]
    print(json.dumps(check(root, dels)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
