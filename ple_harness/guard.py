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

import difflib
import math
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .tables import Row, load_kind, norm_name, row_key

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

    @property
    def any(self) -> bool:
        """Does anything approve a change at all: a "raw" verdict, or a blocking finding the repair had to fix."""
        return bool(self.n_raw or self.block.strip())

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
        ext = Path(rel).suffix.lower()
        old_path, new_path = before_dir / rel, root / rel
        if not (old_path.is_file() and new_path.is_file()):
            continue
        if ext in TEXT_GUARD_EXT:
            _guard_text(rel, old_path, new_path, ap, rtol, res)
            continue
        if ext == ".docx":
            _guard_docx(rel, old_path, new_path, ap, rtol, res)
            continue
        if ext not in XLSX_EXT:                      # pdf, ifc, images...: no value-level undo is possible
            if not ap.any and old_path.read_bytes() != new_path.read_bytes():
                shutil.copy2(old_path, new_path)     # nothing approves a change, so none may stand
                res.messages.append(f"{rel}: restored whole (the repair changed it, and no verdict or blocking finding approves any change)")
                res.reverted += 1
            else:
                res.messages.append(f"{rel}: edits not guarded at value level (file type {ext or 'none'}); the before/after grade still applies")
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


# ------------------------------------------------------------------ text-like files and docx, line by line
TEXT_GUARD_EXT = {".csv", ".tsv", ".md", ".txt", ".json", ".dxf", ".yaml", ".yml", ".xml", ".html", ".htm", ".tex"}
_NUM = re.compile(r"[-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _numbers(text: str) -> list[float]:
    out = []
    for m in _NUM.findall(text):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _line_change_ok(old: str, new: str, ap: Approval, rtol: float) -> bool:
    """May this replaced line stay? Same rule as the spreadsheet guard: the same numbers (only the format changed) stay; a
    number a verdict covers stays; a rounding-size change that nothing approves goes back; a larger change stays only when
    some "raw" verdict exists (a real fix may ripple), and is left to the grade."""
    a, b = _numbers(old), _numbers(new)
    if a == b:
        return True
    if any(ap.covers_value(x, y) for x, y in zip(a, b)) or ap.covers_label(re.sub(_NUM, " ", old)):
        return True
    noise = len(a) == len(b) and all(abs(x - y) <= rtol * max(abs(x), abs(y), 1e-12) for x, y in zip(a, b))
    return bool(ap.n_raw) and not noise


def _revert_lines(old_lines: list[str], new_lines: list[str], ap: Approval, rtol: float) -> tuple[list[str], list[tuple[int, str, str]]]:
    """new_lines with unapproved replacements put back (one for one; inside a block of uneven length, line for line where the
    text around the numbers is the same). Insertions and deletions are left alone: undoing them could break the structure
    of the file (a DXF section, a JSON bracket)."""
    out, undone = list(new_lines), []
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace":
            continue
        even = i2 - i1 == j2 - j1
        for k in range(min(i2 - i1, j2 - j1)):
            o, n = old_lines[i1 + k], new_lines[j1 + k]
            if not even and re.sub(_NUM, "#", o).strip() != re.sub(_NUM, "#", n).strip():
                continue                              # in an uneven block only lines that differ in their numbers alone are paired
            if not _line_change_ok(o, n, ap, rtol):
                out[j1 + k] = o
                undone.append((j1 + k + 1, n, o))
    return out, undone


def _guard_text(rel: str, old_path: Path, new_path: Path, ap: Approval, rtol: float, res: GuardResult) -> None:
    try:
        old = old_path.read_text("utf-8")
        new = new_path.read_text("utf-8")
    except (OSError, UnicodeDecodeError):
        res.messages.append(f"{rel}: not guarded, could not be read as text")
        return
    if old == new:
        return
    old_lines, new_lines = old.splitlines(keepends=True), new.splitlines(keepends=True)
    fixed, undone = _revert_lines(old_lines, new_lines, ap, rtol)
    if not undone:
        return
    new_path.write_text("".join(fixed), "utf-8")
    res.reverted += len(undone)
    for ln, n, o in undone:
        res.messages.append(f"{rel} line {ln}: {n.strip()[:60]!r} put back to {o.strip()[:60]!r} (no verdict approves this edit)")


_W_T = re.compile(r"(<w:t(?:\s[^>]*)?>)([^<]*)(</w:t>)")


def _guard_docx(rel: str, old_path: Path, new_path: Path, ap: Approval, rtol: float, res: GuardResult) -> None:
    """Word text runs, one by one: a run whose numbers changed without approval is put back. Needs the same number of runs
    before and after (a rewritten document cannot be matched run by run: then it is left to the grade)."""
    try:
        with zipfile.ZipFile(old_path) as zo, zipfile.ZipFile(new_path) as zn:
            if "word/document.xml" not in zo.namelist() or "word/document.xml" not in zn.namelist():
                return
            old_xml, new_xml = zo.read("word/document.xml").decode("utf-8"), zn.read("word/document.xml").decode("utf-8")
            members = [(i, zn.read(i.filename)) for i in zn.infolist()]
    except Exception as e:
        res.messages.append(f"{rel}: not guarded, could not be opened ({type(e).__name__})")
        return
    old_runs, new_runs = [m.group(2) for m in _W_T.finditer(old_xml)], [m.group(2) for m in _W_T.finditer(new_xml)]
    if len(old_runs) != len(new_runs):
        res.messages.append(f"{rel}: text runs were added or removed; value-level guard skipped")
        return
    undone: list[tuple[int, str, str]] = []
    it = iter(range(len(new_runs)))

    def fix(m: re.Match) -> str:
        i = next(it)
        o, n = old_runs[i], new_runs[i]
        if o != n and not _line_change_ok(o, n, ap, rtol):
            undone.append((i + 1, n, o))
            return m.group(1) + o + m.group(3)
        return m.group(0)

    fixed_xml = _W_T.sub(fix, new_xml)
    if not undone:
        return
    tmp = new_path.with_suffix(new_path.suffix + ".guard")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for info, data in members:
            zout.writestr(info, fixed_xml.encode("utf-8") if info.filename == "word/document.xml" else data)
    shutil.move(str(tmp), str(new_path))
    res.reverted += len(undone)
    for i, n, o in undone:
        res.messages.append(f"{rel} text run {i}: {n[:60]!r} put back to {o[:60]!r} (no verdict approves this edit)")


# ------------------------------------------------------------------ RAW's own tables
def guard_rows(before: list[Row], after: list[Row], ap: Approval, rtol: float) -> tuple[list[Row], list[str]]:
    """RAW's tables after the repair, with unapproved changes to a number put back (same rule as the files)."""
    old = {row_key(r): r for r in before}
    old.update({norm_name(r.quantity): r for r in before if norm_name(r.quantity) not in old})
    out, msgs = [], []
    for r in after:
        o = old.get(row_key(r)) or old.get(norm_name(r.quantity))
        if o is not None and load_kind(o.unit) != load_kind(r.unit) and load_kind(o.unit) and load_kind(r.unit):
            o = None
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
