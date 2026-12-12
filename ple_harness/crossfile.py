"""Do the deliverables agree with each other?

The comparison of the two divisions says nothing about this: the submission is a set of files, and a number that appears in
a workbook, in a report and in a drawing note can have three different values. Code parses every deliverable back, collects
"label = number unit" statements, groups them by label and flags a label whose files give different values.

Generic on purpose: no task, discipline or file name is known here. To stay quiet where the evidence is weak:
  - only labels that occur in two or more different files are compared;
  - within one file a label must have ONE value (a column of per-case values is not a statement of a single quantity);
  - units are converted when both are known; values in units that cannot be converted are not compared;
  - counts must match exactly, other numbers within `rtol` (the results tolerance of the comparison).
"""
from __future__ import annotations

import csv
import io
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .compare import RTOL_RESULTS, close, convert
from .tables import norm_name

MAX_ROWS = 4000
_GENERIC = {"value", "values", "unit", "units", "total", "name", "item", "items", "quantity", "description", "note", "notes",
            "check", "status", "result", "results", "basis", "id", "no", "remarks", "page", "sheet", "rev", "date", "scale",
            "sum", "average", "minimum", "maximum", "min", "max", "yes", "none", "case", "type", "number", "count"}
_NUM = re.compile(r"[-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_LINE = re.compile(r"^[\s|*\-•#>]*([A-Za-z][A-Za-z0-9 ()/_.,\-%']{2,70}?)\s*(?::|=|\|)\s*\**\s*"
                   r"([-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z°%µ][A-Za-z°%µ0-9/^*.\-]{0,14})?\s*[|*]*\s*$")
_UNIT_SHAPE = re.compile(r"^[A-Za-z°%µ][A-Za-z°%µ0-9/^*.\- ]{0,14}$")


@dataclass
class Stated:
    label: str
    value: float
    unit: str
    file: str
    where: str


def _is_label(v) -> bool:
    return isinstance(v, str) and 3 <= len(v.strip()) <= 80 and bool(re.search(r"[A-Za-z]{3}", v)) \
        and not v.strip().startswith("=") and not _NUM.fullmatch(v.strip())


def _num(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and _NUM.fullmatch(v.strip()):
        try:
            return float(v.strip().replace(",", ""))
        except ValueError:
            return None
    return None


def _from_grid(grid: list[list], file: str, sheet: str) -> list[Stated]:
    """Row by row: the first text cell is the label, the first number after it the value, a short text cell right after the
    number (or the column headed 'unit') its unit."""
    out: list[Stated] = []
    unit_col = None
    for ri, row in enumerate(grid[:MAX_ROWS], 1):
        cells = list(row)
        low = [str(c).strip().lower() if c is not None else "" for c in cells]
        if any(c in ("unit", "units") for c in low):
            unit_col = next(i for i, c in enumerate(low) if c in ("unit", "units"))
            continue
        li = next((i for i, c in enumerate(cells) if _is_label(c)), None)
        if li is None:
            continue
        vi = next((i for i in range(li + 1, len(cells)) if _num(cells[i]) is not None), None)
        if vi is None:
            continue
        unit = ""
        if unit_col is not None and unit_col < len(cells) and isinstance(cells[unit_col], str):
            unit = cells[unit_col].strip()
        elif vi + 1 < len(cells) and isinstance(cells[vi + 1], str) and _UNIT_SHAPE.match(cells[vi + 1].strip() or "#"):
            unit = cells[vi + 1].strip()
        out.append(Stated(str(cells[li]).strip(), _num(cells[vi]), unit, file, f"{sheet} row {ri}"))
    return out


def _from_text(text: str, file: str) -> list[Stated]:
    out = []
    for ln, line in enumerate(text.splitlines(), 1):
        m = _LINE.match(line)
        if m:
            out.append(Stated(m.group(1).strip(), float(m.group(2).replace(",", "")), (m.group(3) or "").strip(), file, f"line {ln}"))
    return out


def statements(path: Path, name: str, depth: int = 0) -> list[Stated]:
    """Every 'label = number unit' that a deliverable states, read back with its own parser. [] when it cannot be read."""
    ext = path.suffix.lower()
    try:
        if ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            out = []
            for ws in wb.worksheets:
                out += _from_grid([list(r) for r in ws.iter_rows(values_only=True, max_row=MAX_ROWS)], name, ws.title)
            wb.close()
            return out
        if ext in (".csv", ".tsv"):
            text = path.read_text("utf-8", "ignore")
            return _from_grid(list(csv.reader(io.StringIO(text), delimiter="\t" if ext == ".tsv" else ",")), name, "csv")
        if ext == ".zip" and depth == 0:
            out = []
            with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
                for i in z.infolist()[:200]:
                    if i.is_dir() or i.file_size > 30_000_000:
                        continue
                    t = Path(tmp) / f"m{len(out)}_{Path(i.filename).name}"
                    t.write_bytes(z.read(i))
                    out += statements(t, f"{name}/{i.filename}", 1)
            return out
        from .critic import file_text
        text = file_text(path) if ext in (".md", ".txt", ".docx", ".pdf", ".pptx", ".json", ".dxf") else None
        return _from_text(text, name) if text else []
    except Exception:
        return []


def _key(label: str) -> str:
    n = norm_name(re.sub(r"\([^)]*\)", " ", label))
    return n


def disagreements(items: list[Stated], rtol: float = RTOL_RESULTS) -> list[str]:
    """One line per label whose files disagree. A label is compared only when each file states it with a single value."""
    by: dict[str, dict[str, list[Stated]]] = {}
    for s in items:
        k = _key(s.label)
        if len(k) < 4 or k in _GENERIC:
            continue
        by.setdefault(k, {}).setdefault(s.file, []).append(s)
    out = []
    for k, files in sorted(by.items()):
        if len(files) < 2:
            continue
        single = {}
        for f, rows in files.items():
            vals = {(round(r.value, 9), r.unit) for r in rows}
            if len(vals) == 1:
                single[f] = rows[0]
        if len(single) < 2:
            continue
        ref_file, ref = next(iter(single.items()))
        for f, r in list(single.items())[1:]:
            conv = convert(r.value, r.unit, ref.unit) if (r.unit or ref.unit) else r.value
            if conv is None:
                continue
            counts = not (r.unit or ref.unit) and float(ref.value).is_integer() and float(conv).is_integer()
            same = (ref.value == conv) if counts else close(ref.value, conv, rtol)
            if not same:
                out.append(f"'{ref.label}' is {ref.value:g} {ref.unit} in {ref_file} ({ref.where}) but {r.value:g} {r.unit} in {f} ({r.where})"
                           .replace("  ", " "))
    return out


def review(workdir: Path, rels: list[str], rtol: float = RTOL_RESULTS) -> list[str]:
    items: list[Stated] = []
    for rel in rels:
        p = Path(workdir) / rel
        if p.is_file():
            items += statements(p, rel)
    return disagreements(items, rtol)
