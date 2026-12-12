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
    for hi in range(min(6, len(grid))):
        hm = _header_map(grid[hi])
        if hm:
            rows = []
            for ri, r in enumerate(grid[hi + 1:], start=1):
                if not any(c not in (None, "") for c in r):
                    continue
                get = lambda k: (str(r[hm[k]]).strip() if k in hm and hm[k] < len(r) and r[hm[k]] is not None else "")
                rows.append({"n": ri, "id": get("req_id") or get("id") or str(ri), "document": get("document"),
                             "clause": get("clause"), "resolution": get("resolution"), "requirement": get("requirement")})
            return rows
    return None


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
                    found.append((f"{path.name}:{ws.title}", rows))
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
    except Exception:
        return found
    return found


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
                          "unverifiable": 0, "registers": 0, "sources_indexed": 0}, "findings": [], "registers": []}
    sources = [s for s in index_sources(root, exclude) if s.path.resolve().parent not in out_dirs]
    findings: list[dict] = []
    stats = {"rows": 0, "verified": 0, "doc_missing": 0, "clause_missing": 0, "superseded_live": 0, "unverifiable": 0}
    for label, rows in registers:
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
            elif not toks:
                findings.append({"kind": "clause_missing", "where": where, "n": r["n"],
                                 "text": f"clause {clause!r} names no section, table, figure or equation number"})
                stats["clause_missing"] += 1
                ok = False
            if ok:
                stats["verified"] += 1
    stats["registers"] = len(registers)
    stats["sources_indexed"] = len(sources)
    return {"stats": stats, "findings": findings, "registers": [{"name": n, "rows": len(r)} for n, r in registers]}


def render(result: dict, limit: int = 40) -> str:
    s = result["stats"]
    if not s["registers"]:
        return "no register table (a 'document' and a 'clause' column) found in the deliverables"
    head = (f"{s['rows']} register rows over {s['sources_indexed']} task files: {s['verified']} clean, {s['doc_missing']} cite a document "
            f"that is not in the data room, {s['clause_missing']} cite a clause not found in the document, {s['superseded_live']} "
            f"use a superseded/cancelled document as live, {s['unverifiable']} could not be checked")
    lines = [f"- {f['where']}: {f['text']}" for f in result["findings"][:limit] if f["kind"] != "unverifiable"]
    more = len(result["findings"]) - limit
    return head + ("\n" + "\n".join(lines) if lines else "") + (f"\n(+{more} more)" if more > 0 else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", required=True, help="the task folder (the data room); deliverables inside it are excluded as sources")
    ap.add_argument("--deliverable", action="append", default=[], help="a file that holds a register (xlsx, csv, md, json, zip); "
                    "default: every file under <root>/output")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    dels = [Path(d) if Path(d).is_absolute() else root / d for d in a.deliverable]
    if not dels:
        dels = [p for p in (root / "output").rglob("*") if p.is_file()] if (root / "output").is_dir() else []
    result = audit(root, [d for d in dels if d.exists()])
    print(json.dumps(result) if a.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
