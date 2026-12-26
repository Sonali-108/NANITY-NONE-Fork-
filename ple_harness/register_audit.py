#!/usr/bin/env python3
"""Audit the citations in a requirement register against the files that are really in the task folder.

Graders of register deliverables score the document and clause of each row. A row that cites a document that is not in the data
room, a clause that is not in the document, or a superseded/cancelled document as if it were live, costs credit. This script
finds those rows before the grader does. Task-agnostic: stdlib only (openpyxl / pypdf / pdftotext are used when present).

    python3 register_audit.py --root /path/to/task [--deliverable out/register.xlsx ...] [--json]

A register is any table (xlsx sheet, csv, markdown table, or those inside a zip) whose header has a 'document' and a 'clause'
column; a 'resolution' column, when present, is read for "set aside" statements. Exit code 0 always: this reports, the caller decides.
The module imports nothing from the harness so it can be copied alone into the task container.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

TEXT_EXT = {".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".html", ".htm", ".xml", ".toml", ".rst", ".tex"}
DOC_EXT = TEXT_EXT | {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}
MAX_FILES = 6000
MAX_TEXT = 8_000_000          # characters kept per document
HEADER_CHARS = 3000
BUDGET_SEC = 90               # whole audit; what is not reached is reported as unverifiable

STATUS_WORDS = {"superseded", "cancelled", "canceled", "withdrawn", "obsolete", "outdated", "archive", "archived", "rescinded",
                "historical", "predecessor", "retired"}
STATUS_TEXT = re.compile(
    r"\b(?:this|the)\b[^.\n]{0,80}\b(?:is|was|has\s+been|are|were)\s+(?:hereby\s+)?(?:superseded|cancel+ed|withdrawn|rescinded|obsolete)\b"
    r"|\bsuperseded\s+by\b|\bcancel+ed\b|\bno\s+longer\s+(?:valid|in\s+force|current)\b|\bwithdrawn\b|\bobsolete\b", re.I)
SET_ASIDE = re.compile(r"set\s+aside|supersed|cancel+ed|withdrawn|rescinded|obsolete|not\s+(?:used|applied|adopted|live|governing)|"
                       r"reject|disregard|does\s+not\s+govern|replaced|historic|ignored|excluded", re.I)
STOP = {"the", "and", "of", "for", "to", "a", "an", "in", "on", "rev", "revision", "document", "doc", "section", "part", "volume",
        "vol", "no", "number", "dated", "version", "ed", "edition", "criteria", "standard", "specification", "specifications"}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+|\d+", s.lower()) if w not in STOP and (len(w) > 2 or w.isdigit())]


ID_PATTERNS = [
    re.compile(r"\b[A-Z]{2,}[A-Z0-9]*[ \-]?[A-Z]?\d[\w.\-/]*\d\b"),          # UFC 3-220-01, ASTM D1557, ACI 318-19, FA4610-26-R-0031
    re.compile(r"\b\d{2}[ ]\d{2}[ ]\d{2}(?:\.\d+)?\b"),                       # specification section 31 20 00
    re.compile(r"\b[A-Z]{1,5}[ \-]\d{1,4}[A-Za-z]?\b"),                        # EM 1110, TM 5-818, C-101
]


def doc_ids(citation: str) -> list[str]:
    found: list[str] = []
    for pat in ID_PATTERNS:
        for m in pat.finditer(citation):
            n = norm(m.group(0))
            if len(n) >= 4 and n not in found:
                found.append(n)
    return [i for i in found if not any(i != j and i in j for j in found)]       # "aci318" is dropped when "aci31814" is cited


# ------------------------------------------------------------------------------------------------ text extraction
def _read_pdf(path: Path, first_pages: int | None) -> str:
    try:
        from pypdf import PdfReader
        r = PdfReader(str(path))
        pages = r.pages if first_pages is None else r.pages[:first_pages]
        return "\n".join((p.extract_text() or "") for p in pages)
    except Exception:
        pass
    try:
        cmd = ["pdftotext", "-layout"] + (["-l", str(first_pages)] if first_pages else []) + [str(path), "-"]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return ""


def _read_docx_like(path: Path) -> str:
    parts = []
    try:
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.endswith(".xml") and (n.startswith("word/") or n.startswith("ppt/slides/")):
                    parts.append(re.sub(r"<[^>]+>", " ", z.read(n).decode("utf-8", "ignore")))
    except Exception:
        return ""
    return "\n".join(parts)


def _read_xlsx(path: Path) -> str:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        out, size = [], 0
        for ws in wb.worksheets:
            out.append(f"[{ws.title}]")
            for row in ws.iter_rows(values_only=True):
                line = " | ".join(str(c) for c in row if c is not None)
                if line:
                    out.append(line)
                    size += len(line)
                if size > MAX_TEXT:
                    break
        wb.close()
        return "\n".join(out)
    except Exception:
        return ""


def read_text(path: Path, header_only: bool = False) -> str:
    ext = path.suffix.lower()
    try:
        if ext in TEXT_EXT:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read(HEADER_CHARS if header_only else MAX_TEXT)
        if ext == ".pdf":
            t = _read_pdf(path, 2 if header_only else None)
        elif ext in (".docx", ".pptx"):
            t = _read_docx_like(path)
        elif ext in (".xlsx", ".xlsm"):
            t = _read_xlsx(path)
        else:
            return ""
    except Exception:
        return ""
    return t[:HEADER_CHARS] if header_only else t[:MAX_TEXT]


# ------------------------------------------------------------------------------------------------ the data room
class Source:
    def __init__(self, path: Path, root: Path):
        self.path, self.rel = path, str(path.relative_to(root))
        self.stem_norm = norm(path.stem)
        parts = {w for w in re.split(r"[^a-z]+", self.rel.lower()) if w}
        self.name_status = bool(parts & STATUS_WORDS)
        self._header: str | None = None
        self._text: str | None = None

    @property
    def header(self) -> str:
        if self._header is None:
            self._header = read_text(self.path, header_only=True)
        return self._header

    @property
    def text(self) -> str:
        if self._text is None:
            self._text = read_text(self.path)
        return self._text

    @property
    def superseded(self) -> bool:
        return self.name_status or bool(STATUS_TEXT.search(self.header[:1500]))


def index_sources(root: Path, exclude: set[Path]) -> list[Source]:
    out: list[Source] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix.lower() in DOC_EXT and p.resolve() not in exclude:
                out.append(Source(p, root))
                if len(out) >= MAX_FILES:
                    return out
    return out


def match_sources(citation: str, sources: list[Source], deadline: float) -> list[tuple[int, Source]]:
    """Files the citation can mean, best first. Matches on document identifiers, then file-name words, then the title text."""
    cit_n, ids, cwords = norm(citation), doc_ids(citation), set(words(citation))
    scored: list[tuple[int, Source]] = []
    for s in sources:
        score = 0
        for i in ids:
            if i in s.stem_norm or i in norm(s.rel):
                score += 6
        if len(s.stem_norm) >= 6 and s.stem_norm in cit_n:
            score += 5
        sw = set(words(s.path.stem))
        if sw and cwords:
            hit = len(sw & cwords)
            digits_ok = all(w in cwords for w in sw if w.isdigit())          # a different revision number is a different document
            if digits_ok and hit >= min(2, len(sw)) and hit / len(sw) >= 0.6:
                score += hit
        if score:
            scored.append((score, s))
    if not scored and time.time() < deadline:                       # the title may live only inside the document
        for s in sources:
            if time.time() > deadline:
                break
            head = norm(s.header)
            if any(i in head for i in ids) or (len(cit_n) >= 12 and cit_n in head):
                scored.append((3, s))
    rev = re.search(r"\brev(?:ision)?\.?\s*([a-z0-9]{1,2})\b", citation, re.I)
    for k, (sc, s) in enumerate(scored):
        if rev and re.search(rf"rev(?:ision)?[ _\-.]*{re.escape(rev.group(1).lower())}\b", s.rel.lower()):
            scored[k] = (sc + 3, s)
    scored.sort(key=lambda t: (-t[0], t[1].superseded, len(t[1].rel)))
    return scored


# ------------------------------------------------------------------------------------------------ clauses
CLAUSE_LABEL = re.compile(r"\b(table|figure|fig\.?|eq(?:uation)?\.?|equation|section|sec\.?|clause|article|art\.?|paragraph|para\.?|"
                          r"appendix|chapter|part|annex|item|note)\s*([A-Z]?[\dA-Z][\w.\-()/]*)", re.I)
CLAUSE_NUM = re.compile(r"(?<![\w.])(\d+(?:[.\-]\d+)+[a-z]?(?:\([\w]+\))*|\d{2}\s\d{2}\s\d{2})(?![\w])")


def clause_tokens(clause: str) -> list[tuple[str, str]]:
    """(label, number) pairs the clause names; a bare number counts as ('', number)."""
    out: list[tuple[str, str]] = []
    for m in CLAUSE_LABEL.finditer(clause):
        num = m.group(2).rstrip(".,;:)")
        if num and (any(ch.isdigit() for ch in num)):
            out.append((m.group(1).lower().rstrip("."), num))
    for m in CLAUSE_NUM.finditer(clause):
        if not any(m.group(1) == n for _, n in out):
            out.append(("", m.group(1)))
    return out


def _variants(num: str) -> list[str]:
    base = {num, num.replace("-", "."), num.replace(".", "-"), num.replace("(", " (")}
    return [v for v in base if v]


def clause_in_text(label: str, num: str, text: str) -> bool:
    low = text.lower()
    for v in _variants(num.lower()):
        pat = re.escape(v)
        if label:
            stem = {"fig": "figure", "eq": "equation", "sec": "section", "art": "article", "para": "paragraph"}.get(label, label)
            if re.search(rf"\b{re.escape(stem[:4])}\w*\.?\s*{pat}(?![\w])", low):
                return True
        if re.search(rf"(?<![\w.]){pat}(?![\w])", low):
            return True
    return False


# ------------------------------------------------------------------------------------------------ the value under its clause
HEADING = re.compile(r"^[ \t]*(?:(?:section|sec\.?|clause|article|paragraph|para\.?)[ \t]+|\u00a7[ \t]*)?(\d+(?:\.\d+)*)[.)]?[ \t]+(?=[A-Za-z(])", re.I | re.M)
PLAIN_CLAUSE_LABELS = {"", "section", "sec", "clause", "article", "art", "paragraph", "para"}
NUMBER_CELL = re.compile(r"[-+]?\d[\d,]*\.?\d*")


def numeric_clause(clause: str) -> str | None:
    """The one dotted/plain section number a clause cell names ("Section 4.4" -> "4.4"), or None for tables, notes, several clauses."""
    toks = [n for lb, n in clause_tokens(clause) if lb in PLAIN_CLAUSE_LABELS and re.fullmatch(r"\d+(?:\.\d+)*", n)]
    return toks[0] if len(toks) == 1 and len(clause_tokens(clause)) == 1 else None


def value_number(value: str) -> float | None:
    v = str(value or "").strip()
    if not NUMBER_CELL.fullmatch(v):
        return None
    try:
        x = float(v.replace(",", ""))
    except ValueError:
        return None
    return None if (abs(x) < 10 and float(x).is_integer()) else x          # "1", "2" print everywhere: no evidence either way


def headings(text: str) -> list[tuple[int, str]]:
    out = []
    for m in HEADING.finditer(text):
        num = m.group(1)
        first = num.split(".")[0]
        if first.startswith("0") or len(first) > 2 or num.count(".") > 3:   # "0.50 ..." is a table value, not a section
            continue
        if "." in num or text[m.end():m.end() + 1].isupper():              # a plain integer heading is followed by a capital
            out.append((m.start(), num))
    return out


def value_under_clause(text: str, clause: str, value: str) -> tuple[str, str] | None:
    """Where is a row's number printed, and does it sit under the clause the row cites? (kind, text) or None when fine or not judgeable.
      clause_coarse    printed under a sub-clause of the cited one (cite the sub-clause: a parent citation does not name the clause)
      clause_mismatch  printed only under other clauses
      value_missing    printed nowhere in the document
    Only numeric section clauses and numeric values are judged, and only when the cited clause is a heading found in the text."""
    c, x = numeric_clause(clause), value_number(value)
    heads = headings(text)
    if c is None or x is None or len(text) < 200 or c not in {h for _, h in heads}:
        return None
    forms = {f"{x:g}", str(value).strip().replace(",", ""), f"{x:,.0f}" if float(x).is_integer() else ""} - {""}
    pat = re.compile(r"(?<![\d.,])(?:" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")(?![\d]|\.\d)")
    pos = [m.start() for m in pat.finditer(text)][:300]
    if not pos:
        return "value_missing", f"the value {value!r} is not printed anywhere in the cited document: check that it was read correctly"
    import bisect
    starts = [p for p, _ in heads]
    under = set()
    for p in pos:
        i = bisect.bisect_right(starts, p) - 1
        if i >= 0:
            under.add(heads[i][1])
    if c in under:
        return None
    kids = sorted((h for h in under if h.startswith(c + ".")), key=lambda h: (h.count("."), h))
    if kids:
        return "clause_coarse", (f"the value {value!r} is printed under clause {', '.join(kids[:3])}, not under {c}: cite the clause "
                                 "that prints it (a parent clause does not name it)")
    if 0 < len(under) <= 2:                       # a number printed under many clauses is a common number: no evidence
        return "clause_mismatch", (f"the value {value!r} is printed under clause {', '.join(sorted(under)[:3])}, not under {c}: "
                                   "cite the clause where the number is printed")
    return None


# ------------------------------------------------------------------------------------------------ registers
HEADER_KEYS = ("document", "clause")


def _header_map(cells: list) -> dict[str, int] | None:
    low = [str(c).strip().lower() if c is not None else "" for c in cells]
    if not all(any(k == c or c.startswith(k) for c in low) for k in HEADER_KEYS):
        return None
    m: dict[str, int] = {}
    for i, c in enumerate(low):
        for key in ("req_id", "id", "document", "clause", "requirement", "value", "resolution", "applies_to"):
            if (c == key or c.startswith(key)) and key not in m:
                m[key] = i
    return m if "document" in m and "clause" in m else None


def _rows_from_grid(grid: list[list]) -> list[dict] | None:
    """Every register block in a grid: the first header sits in the first rows, further header rows (a second table lower in the
    same sheet) start new blocks. Rows before the first header are not register rows."""
    hm, rows, start = None, [], 0
    for gi, r in enumerate(grid):
        cand = _header_map(r) if (hm is not None or gi < 6) else None
        if hm is None and gi >= 6:
            break
        if cand:
            hm, start = cand, gi
            continue
        if hm is None or sum(c not in (None, "") for c in r) < 2:       # blank rows and one-cell title lines are not register rows
            continue
        get = lambda k: (str(r[hm[k]]).strip() if k in hm and hm[k] < len(r) and r[hm[k]] is not None else "")
        n = len(rows) + 1
        rows.append({"n": n, "id": get("req_id") or get("id") or str(n), "document": get("document"),
                     "clause": get("clause"), "resolution": get("resolution"), "requirement": get("requirement"),
                     "value": get("value"), "line": gi + 1})
    return rows if hm is not None else None


def _md_grid(text: str) -> list[list]:
    grid = []
    for line in text.splitlines():
        if line.count("|") >= 3 and not re.match(r"^\s*\|?\s*:?-{2,}", line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            grid.append(cells)
    return grid


def find_registers(path: Path) -> list[tuple[str, list[dict]]]:
    ext, found = path.suffix.lower(), []
    try:
        if ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            for ws in wb.worksheets:
                rows = _rows_from_grid([list(r) for r in ws.iter_rows(values_only=True, max_row=3000)])
                if rows:
                    label = f"{path.name}:{ws.title}"
                    if getattr(ws, "sheet_state", "visible") != "visible":
                        label += " [hidden sheet]"
                    found.append((label, rows))
            wb.close()
        elif ext in (".csv", ".tsv"):
            text = path.read_text("utf-8", "ignore")
            rows = _rows_from_grid(list(csv.reader(io.StringIO(text), delimiter="\t" if ext == ".tsv" else ",")))
            if rows:
                found.append((path.name, rows))
        elif ext == ".md":
            rows = _rows_from_grid(_md_grid(path.read_text("utf-8", "ignore")))
            if rows:
                found.append((path.name, rows))
        elif ext == ".json":
            data = json.loads(path.read_text("utf-8", "ignore"))
            lst = data if isinstance(data, list) else next((v for v in data.values() if isinstance(v, list)), []) if isinstance(data, dict) else []
            if lst and isinstance(lst[0], dict):
                keys = list(lst[0])
                rows = _rows_from_grid([keys] + [[d.get(k) for k in keys] for d in lst if isinstance(d, dict)])
                if rows:
                    found.append((path.name, rows))
        elif ext == ".zip":
            with zipfile.ZipFile(path) as z:
                import tempfile
                with tempfile.TemporaryDirectory() as tmp:
                    for i in z.infolist():
                        if not i.is_dir() and Path(i.filename).suffix.lower() in (".xlsx", ".xlsm", ".csv", ".tsv", ".md", ".json"):
                            t = Path(tmp) / Path(i.filename).name
                            t.write_bytes(z.read(i))
                            for label, rows in find_registers(t):
                                found.append((f"{path.name}/{label}", rows))
    except Exception as e:
        READ_ERRORS.append(f"{path.name}: {type(e).__name__}: {e}")        # shown by the command line when nothing is found
        return found
    return found


READ_ERRORS: list[str] = []


# ------------------------------------------------------------------------------------------------ coverage sweep
MANDATORY = re.compile(r"\b(?:shall|must|minimum|maximum|required|not\s+permitted|not\s+allowed|prohibited|do\s+not|may\s+not)\b", re.I)
LIMIT_HEAD = re.compile(r"\b(?:min|max|minimum|maximum|limit|required|requirement|allowable|permitted)\b", re.I)
# published codes and standards: swept after the project's own documents
LIBRARY_DIR = {"standards", "codes", "library", "reference", "references", "manuals"}
LIBRARY_NAME = re.compile(r"^(?:aci|aisc|aisi|asce|ashrae|asme|astm|aws|ibc|iec|ieee|iso|nds|nec|nfpa|sdpws|tms|ufc|ufgs)(?![a-z])", re.I)
SENTENCE_END = re.compile(r"\n[ \t]*\n|(?<=[.;])\s+(?=[A-Z0-9(\u2022])|\n(?=[ \t]*(?:[-*\u2022]|\(?[a-z0-9]{1,2}\)|\d+(?:\.\d+)+)[ \t])")
MODAL_STOP = {"shall", "must", "not", "with", "that", "this", "all", "any", "are", "each", "from", "than"}


def mandatory_sentences(text: str) -> list[str]:
    out = []
    for part in SENTENCE_END.split(text):
        s = " ".join(part.split())
        if MANDATORY.search(s) and 25 <= len(s) <= 600:
            out.append(s)
    return list(dict.fromkeys(out + _table_requirements(text)))


def _table_requirements(text: str) -> list[str]:
    """Rows with a number in a markdown table whose header names a limit, as one "column: cell" statement each."""
    out, head = [], None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            head = None
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if head is None:
            head = cells
        elif LIMIT_HEAD.search(" ".join(head)) and any(ch.isdigit() for c in cells for ch in c):
            s = "; ".join(f"{h}: {c}" for h, c in zip(head, cells) if c)
            if len(s) <= 600:
                out.append(s)
    return out


CITATION_NUM = re.compile(r"\b(?:table|figure|fig\.?|eq(?:uation)?\.?|section|sec\.?|clause|article|chapter|appendix|item)\s*[A-Z]?\d[\w.\-()]*"
                          r"|(?-i:\b[A-Z]{2,}[ \-]?[A-Z]?\d[\w.\-/]*)|^\s*\(?\d+(?:\.\d+)*[.)]?\s", re.I)


def _stated_numbers(s: str) -> set[float]:
    """The values a sentence states: section, table and standard numbers are not values."""
    s = CITATION_NUM.sub(" ", s)
    return {float(n.replace(",", "")) for n in re.findall(r"(?<![A-Za-z\d.])\d[\d,]*(?:\.\d+)?", s)}


def _tokens(s: str) -> set[str]:
    return {w.rstrip("s") for w in words(s)} - MODAL_STOP


def _row_covers(row: dict, sentence: str, toks: set[str]) -> bool:
    have = _tokens(f"{row['requirement']} {row['value']} {row['resolution']}")
    shared = toks & have
    overlap = len(shared) >= 2 and len(shared) / max(1, min(len(toks), len(have))) >= 0.4
    stated = _stated_numbers(sentence)
    if stated:                                        # a sentence with a value is covered only by a row that carries it
        return bool(shared) and bool(stated & {float(n.replace(",", "")) for n in re.findall(
            r"\d[\d,]*(?:\.\d+)?", f"{row['value']} ; {row['requirement']} ; {row['resolution']}")})
    if overlap:
        return True
    x = value_number(row["value"])
    return bool(shared) and x is not None and any(
        float(n.replace(",", "")) == x for n in NUMBER_CELL.findall(sentence) if any(c.isdigit() for c in n))


def _is_library(s: Source) -> bool:
    folders = {p.lower() for p in Path(s.rel).parts[:-1]}
    return bool(folders & LIBRARY_DIR) or bool(LIBRARY_NAME.match(s.path.stem))


TASK_FILES = {"task", "instruction", "instructions", "readme"}


def uncovered_requirements(registers: list, sources: list[Source], deadline: float) -> tuple[list[dict], int]:
    """"shall"/"must" sentences of the live documents that no register row covers, taken in turn from each document so that
    one large standard does not fill the list. Returns (the sentences, how many documents were not read in time)."""
    rows_of: dict[str, list[dict]] = {}
    for _, rows in registers:
        for r in rows:
            cands = match_sources(r["document"], sources, deadline) if r["document"] else []
            if cands:
                rows_of.setdefault(cands[0][1].rel, []).append(r)
    per_doc, unread = ([], []), 0               # project documents, then library standards
    for s in sorted(sources, key=lambda s: (_is_library(s), s.rel)):
        if time.time() > deadline:
            unread += 1
            continue
        if s.superseded or _is_library(s) or s.path.stem.lower() in TASK_FILES:
            continue                      # standards are looked up when needed; the task text is not a source of rows
        miss = []
        for sentence in mandatory_sentences(s.text):
            toks = _tokens(sentence)
            if not any(_row_covers(r, sentence, toks) for r in rows_of.get(s.rel, [])):
                miss.append({"document": s.rel, "text": sentence})
        if miss:
            per_doc[_is_library(s)].append(miss)
    out = []
    for group in per_doc:
        for i in range(max(map(len, group), default=0)):
            out += [m[i] for m in group if i < len(m)]
    return out, unread


# ------------------------------------------------------------------------------------------------ the audit
def audit(root: Path, deliverables: list[Path], budget: float = BUDGET_SEC) -> dict:
    deadline = time.time() + budget
    exclude = {d.resolve() for d in deliverables}
    out_dirs = {d.resolve().parent for d in deliverables}
    registers = []
    for d in deliverables:
        registers += find_registers(d)
    if not registers:                                                   # nothing to audit: skip walking the data room
        return {"stats": {"rows": 0, "verified": 0, "doc_missing": 0, "clause_missing": 0, "superseded_live": 0,
                          "unverifiable": 0, "registers": 0, "sources_indexed": 0, "duplicate_row": 0, "incomplete_row": 0,
                          "hidden_sheet": 0, "clause_coarse": 0, "clause_mismatch": 0, "value_missing": 0}, "findings": [], "registers": [],
                "uncovered": [], "unread_documents": 0}
    sources = [s for s in index_sources(root, exclude) if s.path.resolve().parent not in out_dirs]
    findings: list[dict] = []
    stats = {"rows": 0, "verified": 0, "doc_missing": 0, "clause_missing": 0, "superseded_live": 0, "unverifiable": 0}
    stats.update({"duplicate_row": 0, "incomplete_row": 0, "hidden_sheet": 0, "clause_coarse": 0, "clause_mismatch": 0, "value_missing": 0})
    for label, rows in registers:
        if "[hidden sheet]" in label:
            stats["hidden_sheet"] += len(rows)
            findings.append({"kind": "hidden_sheet", "where": label, "n": 0,
                             "text": f"the register is on a hidden sheet ({len(rows)} rows): a reader that skips hidden sheets "
                                     "will not count them; make the sheet visible"})
        seen: dict[tuple, int] = {}
        for r in rows:
            key = (norm(r["document"]), norm(r["clause"]), norm(r["requirement"]), norm(r["resolution"]))
            if all(key[:3]) and key in seen:
                stats["duplicate_row"] += 1
                findings.append({"kind": "duplicate_row", "where": f"{label} row {r['n']} ({r['id']})", "n": r["n"],
                                 "text": f"repeats row {seen[key]} (same document, clause, requirement and resolution): a duplicate adds no "
                                         "requirement, only a row that may be counted as wrong"})
            seen.setdefault(key, r["n"])
            if not r["requirement"] and r["document"]:
                stats["incomplete_row"] += 1
                findings.append({"kind": "incomplete_row", "where": f"{label} row {r['n']} ({r['id']})", "n": r["n"],
                                 "text": "has a citation but no requirement text"})
        for r in rows:
            stats["rows"] += 1
            where = f"{label} row {r['n']} ({r['id']})"
            doc, clause = r["document"], r["clause"]
            if not doc:
                findings.append({"kind": "doc_missing", "where": where, "n": r["n"], "text": "no document cited"})
                stats["doc_missing"] += 1
                continue
            cands = match_sources(doc, sources, deadline)
            if not cands:
                findings.append({"kind": "doc_missing", "where": where, "n": r["n"],
                                 "text": f"cites {doc!r}, which is not among the task's files; cite only documents in the data room, "
                                         "or drop the row"})
                stats["doc_missing"] += 1
                continue
            best = cands[0][1]
            ok = True
            if best.superseded and not SET_ASIDE.search(r["resolution"]):
                findings.append({"kind": "superseded_live", "where": where, "n": r["n"],
                                 "text": f"cites {doc!r} = {best.rel}, which is superseded/cancelled, without saying in the resolution "
                                         "column that it was set aside (or cite the live document)"})
                stats["superseded_live"] += 1
                ok = False
            target = best
            toks = clause_tokens(clause)
            if toks and time.time() < deadline:
                text = target.text
                if not text.strip():
                    stats["unverifiable"] += 1
                    findings.append({"kind": "unverifiable", "where": where, "n": r["n"],
                                     "text": f"could not read the text of {target.rel}, clause {clause!r} not checked"})
                elif not any(clause_in_text(lb, num, text) for lb, num in toks):
                    findings.append({"kind": "clause_missing", "where": where, "n": r["n"],
                                     "text": f"clause {clause!r} was not found in {target.rel}: use the real section, table or "
                                             "equation number as printed there"})
                    stats["clause_missing"] += 1
                    ok = False
            if ok and toks and text.strip() and time.time() < deadline:
                vc = value_under_clause(text, clause, r["value"])
                if vc:
                    findings.append({"kind": vc[0], "where": where, "n": r["n"], "text": vc[1]})
                    stats[vc[0]] += 1
                    ok = vc[0] == "value_missing" and ok
            elif not toks:
                findings.append({"kind": "clause_missing", "where": where, "n": r["n"],
                                 "text": f"clause {clause!r} names no section, table, figure or equation number"})
                stats["clause_missing"] += 1
                ok = False
            if ok:
                stats["verified"] += 1
    stats["registers"] = len(registers)
    stats["sources_indexed"] = len(sources)
    uncovered, unread = uncovered_requirements(registers, sources, deadline) if stats["rows"] else ([], 0)
    return {"stats": stats, "findings": findings, "registers": [{"name": n, "rows": len(r)} for n, r in registers],
            "uncovered": uncovered, "unread_documents": unread}


def render(result: dict, limit: int = 40) -> str:
    s = result["stats"]
    if not s["registers"]:
        return "no register table (a 'document' and a 'clause' column) found in the deliverables"
    head = (f"{s['rows']} register rows over {s['sources_indexed']} task files: {s['verified']} clean, {s['doc_missing']} cite a document "
            f"that is not in the data room, {s['clause_missing']} cite a clause not found in the document, {s['superseded_live']} "
            f"use a superseded/cancelled document as live, {s['unverifiable']} could not be checked"
            + (f"; {s['duplicate_row']} duplicate rows" if s.get("duplicate_row") else "")
            + (f"; {s['hidden_sheet']} rows on hidden sheets" if s.get("hidden_sheet") else "")
            + (f"; {s['clause_coarse']} cite a parent of the clause that prints the value" if s.get("clause_coarse") else "")
            + (f"; {s['clause_mismatch']} cite a clause that does not print the value" if s.get("clause_mismatch") else "")
            + (f"; {s['value_missing']} values not found in the document" if s.get("value_missing") else ""))
    lines = [f"- {f['where']}: {f['text']}" for f in result["findings"][:limit] if f["kind"] != "unverifiable"]
    more = len(result["findings"]) - limit
    text = head + ("\n" + "\n".join(lines) if lines else "") + (f"\n(+{more} more)" if more > 0 else "")
    miss = result.get("uncovered") or []
    if miss:
        text += f"\n{len(miss)} requirement statements in the documents have no register row:\n"
        text += "\n".join(f"- {u['document']}: {u['text'][:200]}" for u in miss[:limit])
    else:
        text += "\n0 uncovered requirement statements."
    if result.get("unread_documents"):
        text += f"\n{result['unread_documents']} documents were not swept (time limit)."
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", required=True, help="the task folder (the data room); deliverables inside it are excluded as sources")
    ap.add_argument("--deliverable", action="append", default=[], help="a file that holds a register (xlsx, csv, md, json, zip); "
                    "default: every file under <root>/output")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    def locate(d: str) -> Path:                       # as given (from the current folder), else inside the task folder
        p = Path(d)
        return p.resolve() if p.is_absolute() or p.exists() else root / d

    dels = [locate(d) for d in a.deliverable]
    if not dels:
        dels = [p for p in (root / "output").rglob("*") if p.is_file()] if (root / "output").is_dir() else []
    missing = [str(d) for d in dels if not d.exists()]
    if missing:
        print("deliverable not found: " + "; ".join(missing), file=sys.stderr)
        return 2
    result = audit(root, dels)
    if not result["registers"] and READ_ERRORS:
        print("could not read: " + "; ".join(READ_ERRORS), file=sys.stderr)
    print(json.dumps(result) if a.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
