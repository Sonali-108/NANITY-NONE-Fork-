"""Two guards that need no model.

1. The repair guard. RAW repairs once, after it has seen the engine's answer. A repair that "fixes" a difference that was only
   a different name or a rounding, or one that RAW itself judged "neither" or "engine", must not change a number that was
   valid. After the repair, code compares each spreadsheet with the copy from before it, cell by cell:
     - a number changed by an edit that no "raw" verdict approves is put back;
     - when at least one "raw" verdict exists (a real fix may ripple into other cells) only within-tolerance edits are put back;
     - new cells, new rows, new sheets and formulas are never touched.
   A change is approved when it matches a quantity that a "raw" verdict names, or the row label of the cell appears in a
   blocking finding the repair was asked to fix. The same rule restores rows of RAW's tables.

2. File facts. A count of something in a file the harness holds (entities in a DXF, sheets in a workbook, pages in a PDF) is
   not an engineering result: code counts it. A difference on such a quantity is settled, or annotated with the count.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .tables import Row, norm_name

GENERIC_LABELS = {"value", "values", "unit", "units", "total", "name", "item", "items", "quantity", "description", "note", "notes",
                  "check", "status", "result", "results", "basis", "id", "no", "remarks"}
XLSX_EXT = {".xlsx", ".xlsm"}


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same(a: float, b: float, rtol: float = 1e-6) -> bool:
    return math.isclose(float(a), float(b), rel_tol=rtol, abs_tol=1e-12)


# ------------------------------------------------------------------ what a verdict approves
@dataclass
class Approval:
    """What the repair is allowed to change."""
    names: list[str] = field(default_factory=list)       # normalised quantity names of the "raw" verdicts
    values: list[float] = field(default_factory=list)    # their values before and after the repair
    block: str = ""                                      # normalised text of the blocking findings the repair had to fix
    n_raw: int = 0                                       # how many "raw" verdicts there are

    def covers_label(self, label: str) -> bool:
        n = norm_name(label)
        if len(n) < 4 or n in GENERIC_LABELS:
            return False
        if any(n == a or (len(a) >= 4 and (n in a or a in n)) for a in self.names):
            return True
        return f" {n} " in f" {self.block} "

    def covers_value(self, *vals: Any) -> bool:
        return any(_is_num(v) and any(_same(v, a) for a in self.values) for v in vals)


def build_approval(decisions: list[dict], before: list[Row], after: list[Row], blocking: list[str]) -> Approval:
    """From the final verdicts: the quantities RAW itself judged wrong are the ones the repair may change."""
    ap = Approval(block=norm_name(" ".join(blocking)))
    raw_names = []
    for d in decisions:
        if str(d.get("wrong_side", "")).strip().lower() == "raw":
            ap.n_raw += 1
            n = norm_name(str(d.get("quantity", "")))
            if n:
                raw_names.append(n)
    ap.names = raw_names
    for rows in (before, after):
        for r in rows:
            if norm_name(r.quantity) in raw_names and _is_num(r.value):
                ap.values.append(float(r.value))
    return ap


# ------------------------------------------------------------------ spreadsheets, cell by cell
def xlsx_cells(path: Path) -> dict[tuple[str, str], Any]:
    from openpyxl import load_workbook
    wb = load_workbook(path)                 # formulas stay formulas
    out: dict[tuple[str, str], Any] = {}
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None and type(c).__name__ != "MergedCell":
                    out[(ws.title, c.coordinate)] = c.value
    wb.close()
    return out


def _labels(cells: dict[tuple[str, str], Any], sheet: str, coord: str) -> list[str]:
    """The text that names a cell: the first text to its left in the row, and the nearest text above it."""
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string, get_column_letter
    col_letters, row = coordinate_from_string(coord)
    col = column_index_from_string(col_letters)

    def text(v: Any) -> bool:
        return isinstance(v, str) and not v.startswith("=") and not re.fullmatch(r"[-+]?[\d.,]+", v.strip())

    out = []
    for c in range(1, col):
        v = cells.get((sheet, f"{get_column_letter(c)}{row}"))
        if text(v):
            out.append(v)
            break
    for r in range(row - 1, 0, -1):
        v = cells.get((sheet, f"{col_letters}{r}"))
        if text(v):
            out.append(v)
            break
    return out


@dataclass
class GuardResult:
    messages: list[str] = field(default_factory=list)
    reverted: int = 0


def guard_files(root: Path, rels: list[str], before_dir: Path, ap: Approval, rtol: float) -> GuardResult:
    """Put back the numbers that the repair changed without approval. Edits the files under `root` in place."""
    res = GuardResult()
    for rel in rels:
        if Path(rel).suffix.lower() not in XLSX_EXT:
            continue
        old_path, new_path = before_dir / rel, root / rel
        if not (old_path.is_file() and new_path.is_file()):
            continue
        try:
            before, after = xlsx_cells(old_path), xlsx_cells(new_path)
        except Exception as e:
            res.messages.append(f"{rel}: not guarded, could not be opened ({type(e).__name__})")
            continue
        undo: list[tuple[str, str, Any, Any]] = []
        for key, old in before.items():
            if not _is_num(old):
                continue
            new = after.get(key)
            if new == old:
                continue
            is_number, is_gone = _is_num(new), new is None
            if not (is_number or is_gone):           # a formula or text took its place: not an overwrite
                continue
            if ap.covers_value(old, new) or any(ap.covers_label(lab) for lab in _labels(before, *key)):
                continue
            noise = is_number and abs(float(new) - float(old)) <= rtol * max(abs(float(new)), abs(float(old)), 1e-12)
            if ap.n_raw and not noise:               # a real fix may ripple into other cells: leave those to the grader
                continue
            undo.append((key[0], key[1], old, new))
        if not undo:
            continue
        from openpyxl import load_workbook
        wb = load_workbook(new_path)
        if any(getattr(ws, "_charts", None) or getattr(ws, "_images", None) for ws in wb.worksheets):
            res.messages.append(f"{rel}: {len(undo)} unapproved number edits NOT undone (the workbook has charts or images that a "
                                "rewrite would lose)")
            wb.close()
            continue
        for sheet, coord, old, new in undo:
            wb[sheet][coord].value = old
            res.messages.append(f"{rel} {sheet}!{coord}: {new if new is not None else '(cleared)'} put back to {old} "
                                "(no verdict approves this edit)")
        wb.save(new_path)
        wb.close()
        res.reverted += len(undo)
    return res


# ------------------------------------------------------------------ RAW's own tables
def guard_rows(before: list[Row], after: list[Row], ap: Approval, rtol: float) -> tuple[list[Row], list[str]]:
    """RAW's tables after the repair, with unapproved changes to a number put back (same rule as the files)."""
    old = {norm_name(r.quantity): r for r in before}
    out, msgs = [], []
    for r in after:
        o = old.get(norm_name(r.quantity))
        if o is None or not (_is_num(o.value) and _is_num(r.value)) or _same(o.value, r.value, 1e-12):
            out.append(r)
            continue
        noise = abs(float(r.value) - float(o.value)) <= rtol * max(abs(float(r.value)), abs(float(o.value)), 1e-12)
        approved = ap.covers_value(o.value, r.value) or ap.covers_label(r.quantity) or norm_name(r.quantity) in ap.names
        if approved or (ap.n_raw and not noise):
            out.append(r)
            continue
        out.append(o)
        msgs.append(f"table row {r.quantity}: {r.value:g} put back to {o.value:g} (no verdict approves this change)")
    return out, msgs


# ------------------------------------------------------------------ facts about a file, counted by code
def dxf_entity_count(text: str) -> int:
    """Entities in the ENTITIES section as a CAD program counts them: a polyline with its vertices is one entity, and the
    attributes of an insert belong to the insert."""
    from .engines.cad import parse_dxf
    n, prev = 0, ""
    for e in parse_dxf(text)["entities"]:
        if e["type"] == "ATTRIB" and prev in ("INSERT", "ATTRIB"):
            prev = "ATTRIB"
            continue
        n += 1
        prev = e["type"]
    return n


def _count_word(name: str) -> bool:
    return bool(re.search(r"\b(count|number|no|qty|total|entities|sheets|pages)\b", name))


def _candidates(exts: set[str], name: str, root: Path, rels: list[str]) -> Path | None:
    files = [root / r for r in rels if Path(r).suffix.lower() in exts and (root / r).is_file()]
    if len(files) == 1:
        return files[0]
    tokens = set(name.split())
    named = [f for f in files if set(norm_name(f.stem).split()) and set(norm_name(f.stem).split()) <= tokens]
    return named[0] if len(named) == 1 else None


def file_fact(quantity: str, root: Path, rels: list[str]) -> tuple[int, str] | None:
    """(count, what it is) when `quantity` names a count of something in one of the deliverables; None otherwise."""
    name = norm_name(quantity)
    if not _count_word(name):
        return None
    try:
        if re.search(r"\b(entity|entities)\b", name):
            f = _candidates({".dxf"}, name, root, rels)
            if f is not None:
                return dxf_entity_count(f.read_text(errors="replace")), f"{f.name} has this many entities in its ENTITIES section"
        if re.search(r"\b(sheet|sheets|worksheet|worksheets|tab|tabs)\b", name):
            f = _candidates(XLSX_EXT, name, root, rels)
            if f is not None:
                from openpyxl import load_workbook
                wb = load_workbook(f, read_only=True)
                n = len(wb.sheetnames)
                wb.close()
                return n, f"{f.name} has this many sheets"
        if re.search(r"\b(page|pages)\b", name):
            f = _candidates({".pdf"}, name, root, rels)
            if f is not None:
                from .tools import _pdf_pages
                pages, how = _pdf_pages(f.read_bytes())
                if how:
                    return len(pages), f"{f.name} has this many pages"
    except Exception:
        return None
    return None


def settle_file_facts(cmp: Any, root: Path, rels: list[str]) -> None:
    """For each result difference that is a count of something in a deliverable, let the file decide. When RAW's number is
    the file's, the engine's is wrong and the difference is removed (and listed in `cmp.settled`); otherwise the count is
    added to the difference so RAW corrects its table."""
    if cmp is None:
        return
    from .compare import _num_unit
    keep = []
    for d in cmp.diffs:
        pair = next((p for p in cmp.pairs if p[0] == "result" and p[1].quantity == d.quantity), None) if d.table == "result" else None
        fact = file_fact(d.quantity, root, rels) if pair is not None else None
        ev, rv = (_num_unit(pair[1])[0], _num_unit(pair[2])[0]) if pair is not None else (None, None)
        if fact is None or ev is None or rv is None:
            keep.append(d)
            continue
        n, what = fact
        if rv == n and ev != n:
            cmp.settled.append(f"{d.quantity}: engine {ev:g}, RAW {rv:g}; counted by code, {what}: {n}. The engine's number is wrong.")
            continue
        who = "the engine's number is right and RAW's table is wrong" if ev == n else "neither side's number matches"
        d.detail = (d.detail + f" Counted by code: {what}: {n}; {who}.").strip()
        keep.append(d)
    cmp.diffs = keep
