"""Demand against capacity, read back from the delivered tables (xlsx, csv, md; also inside a zip).

Task-agnostic: it only uses column headings. A table is judged when it has exactly one demand column and one capacity
column in the same unit, or a demand/capacity ratio column. A row that is over its limit is a major finding, unless the
row itself says it fails or describes the existing condition, which is often the finding the task wants.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path

TOL = 0.0005
RATIO = re.compile(r"\b(dcr|d/c|demand\s*/\s*capacity|utili[sz]ation)\b", re.I)
NOT_VALUE = re.compile(r"\b(basis|source|ref|reference|clause|note|formula|case|type|status)\b", re.I)
STATUS = re.compile(r"\b(status|result|pass|ok|check|adequa\w*)\b", re.I)
SAYS_FAIL = re.compile(r"\b(fails?|failed|ng|n\.g\.?|no good|not ok|not adequate|inadequate|exceed\w*|over-?stress\w*)", re.I)
EXISTING = re.compile(r"\b(existing|as-?built|unretrofitted|before (retrofit|repair|strengthening))\b", re.I)
NUMBER = re.compile(r"^\s*([-+]?(?:\d[\d,]*\.?\d*|\.\d+))\s*(%?)")


def _num(v) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return abs(float(v))
    m = NUMBER.match(str(v))
    if not m:
        return None
    x = abs(float(m.group(1).replace(",", "")))
    return x / 100 if m.group(2) else x


def _unit(head: str) -> str:
    m = re.search(r"[(\[]([^)\]]+)[)\]]", head) or re.search(r"_(plf|klf|kip|kips|kn|psf|psi|ksi|kpa|mpa|in|mm)$", head, re.I)
    return m.group(1).strip().lower() if m else ""


def _columns(header: list[str]) -> tuple[int | None, int | None, int | None, int | None]:
    """(demand, capacity, ratio, status) column indexes; None when absent or ambiguous."""
    words = [re.sub(r"_", " ", h) for h in header]
    ratio = [i for i, h in enumerate(words) if RATIO.search(h)]
    value = [i for i, h in enumerate(words) if i not in ratio and not NOT_VALUE.search(h)]
    demand = [i for i in value if re.search(r"\bdemand\b", words[i], re.I)]
    cap = [i for i in value if re.search(r"\b(capacity|allowable)\b", words[i], re.I) and i not in demand]
    status = [i for i, h in enumerate(words) if STATUS.search(h) and i not in ratio]
    d = c = None
    if len(demand) == 1 and len(cap) == 1:
        ud, uc = _unit(header[demand[0]]), _unit(header[cap[0]])
        if not (ud and uc and ud != uc):
            d, c = demand[0], cap[0]
    return d, c, ratio[0] if len(ratio) == 1 else None, status[0] if len(status) == 1 else None


def _judge(grid: list[list], where: str) -> list[tuple[bool, str, str]]:
    """(acknowledged, where, problem) for every row over its limit."""
    out, cols = [], None
    for n, row in enumerate(grid, 1):
        cells = ["" if v is None else str(v).strip() for v in row]
        if not any(cells):
            cols = None                                   # a blank line ends the table
            continue
        found = _columns(cells)
        if (found[0] is not None or found[2] is not None) and not any(_num(v) is not None for v in cells):
            cols = found
            continue
        if cols is None:
            continue
        d, c, r, s = cols
        get = lambda i: row[i] if i is not None and i < len(row) else None
        demand, cap, ratio = _num(get(d)), _num(get(c)), _num(get(r))
        if demand is not None and cap is not None and demand > cap * (1 + TOL):
            what = f"demand {demand:g} exceeds capacity {cap:g}"
        elif ratio is not None and ratio > 1 + TOL:
            what = f"demand/capacity ratio {ratio:g} exceeds 1.0"
        else:
            continue
        status = str(get(s) or "")
        acknowledged = bool(SAYS_FAIL.search(status) or EXISTING.search(" ".join(cells))) or status.strip().lower() in ("no", "false")
        label = next((x for x in cells if x and _num(x) is None), "")
        out.append((acknowledged, f"{where} row {n}", f"{label}: {what}".lstrip(": ")))
    return out


def _md_grid(text: str) -> list[list]:
    grid = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            grid.append([])
        elif not re.fullmatch(r"[|\s:-]+", line):
            grid.append([c.strip() for c in line.strip("|").split("|")])
    return grid


def _scan(name: str, data: bytes, depth: int = 0) -> list[tuple[bool, str, str]]:
    ext = Path(name).suffix.lower()
    if ext == ".zip" and depth < 2:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return [f for m in z.namelist()[:200] for f in _scan(f"{name}/{m}", z.read(m), depth + 1)]
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        return [f for ws in wb.worksheets
                for f in _judge([list(r) for r in ws.iter_rows(max_row=5000, values_only=True)], f"{name}:{ws.title}")]
    if ext == ".csv":
        return _judge(list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace")))), name)
    if ext == ".md":
        return _judge(_md_grid(data.decode("utf-8", "replace")), name)
    return []


def review(workdir: Path, rels: list[str]) -> list[tuple[bool, str, str]]:
    out: list[tuple[bool, str, str]] = []
    for rel in rels:
        p = Path(workdir) / rel
        if p.is_file():
            try:
                out += _scan(rel, p.read_bytes())
            except Exception:                             # unreadable files are the inspection's finding, not ours
                pass
    return out
