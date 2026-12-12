"""Tools the Writer can call. File tools are confined to the workdir and cannot touch `.ple/`
(the controller's own state: ledger, checklist, verifiers, snapshots).

`bash` is not a sandbox. The evaluation container is the sandbox; do not run this on a machine
you care about with a model you do not trust.
"""
from __future__ import annotations

import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from functools import lru_cache
from pathlib import Path

from .engines.tools import ENGINE_TOOL_NAMES, EngineTools
from .params import ParamStore

STATE_DIR = ".ple"


def _spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required}}


TOOL_SPECS = [
    _spec("bash", "Run a shell command in the workspace. Returns exit code and combined output.",
          {"command": {"type": "string", "description": "Shell command"}}, ["command"]),
    _spec("read_file", "Read a file from the workspace (optionally a 1-based inclusive line range). Text files as they are; "
          "PDF, xlsx, docx and pptx files come back as extracted text.",
          {"path": {"type": "string"}, "start": {"type": "integer"}, "end": {"type": "integer"}}, ["path"]),
    _spec("write_file", "Create or overwrite a file in the workspace.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _spec("set_param", "Set a design number in params.json (single source of truth). Use dotted names, "
          "e.g. beam.length. Pass the value as JSON text, e.g. \"2.5\" or \"[1,2]\" or \"\\\"steel\\\"\".",
          {"name": {"type": "string"}, "value_json": {"type": "string"}}, ["name", "value_json"]),
]


# ------------------------------------------------------------------ binary output and document readers
# Binary bytes shown as text (cat of a PDF, xlsx, zip, image ...) are thousands of characters of nothing that
# stay in the context and are paid for again on every later step. Every observation goes through guard_binary.
_CTRL = re.compile("[\x00-\x08\x0b\x0e-\x1a\x1c-\x1f\x7f]")     # not tab, newline, return, form feed, or ESC (colours)
BINARY_HINT = ("Read it with a reader for its type: read_file extracts PDF, xlsx, docx and pptx text itself; in bash use "
               "pdftotext -layout FILE - (PDF), python with openpyxl (xlsx), unzip -l (zip). Never cat a binary file.")
_MAGIC = ((b"%PDF-", "PDF"), (b"PK\x03\x04", "zip or Office file"), (b"\x89PNG", "PNG image"), (b"\xff\xd8\xff", "JPEG image"),
          (b"GIF8", "GIF image"), (b"\x1f\x8b", "gzip"), (b"\xd0\xcf\x11\xe0", "legacy Office file"),
          (b"AutoCAD Binary DXF", "binary DXF"), (b"SQLite format 3", "SQLite database"), (b"\x7fELF", "executable"))
XLSX_MAX_ROWS = 500


def sniff_type(raw: bytes) -> str:
    return next((name for magic, name in _MAGIC if raw.startswith(magic)), "unknown type")


def guard_binary(text: str) -> str:
    """The text itself, or a one-line note when it is binary bytes decoded as text (U+FFFD and control characters)."""
    bad = text.count("\ufffd") + len(_CTRL.findall(text))
    if bad < 8 or bad / max(len(text), 1) < 0.01:
        return text
    start = "".join(ch for ch in text[:120] if ch.isascii() and ch.isprintable())[:50].strip()
    return (f"[binary output suppressed: {len(text)} characters, {bad / len(text):.0%} unreadable (U+FFFD or control "
            f"characters). This is a binary file shown as text" + (f"; it starts with {start!r}" if start else "") + f". {BINARY_HINT}]")


@lru_cache(maxsize=8)
def _pdf_pages(raw: bytes) -> tuple[tuple[str, ...], str]:
    """(text of each page, extractor name); ((), "") when nothing here can read the PDF."""
    exe = shutil.which("pdftotext")
    if exe:
        try:
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / "in.pdf"
                f.write_bytes(raw)
                p = subprocess.run([exe, "-layout", str(f), "-"], capture_output=True, timeout=90)
            if p.returncode == 0:
                pages = p.stdout.decode("utf-8", "replace").split("\f")
                if pages and not pages[-1].strip():
                    pages.pop()
                return tuple(pages), "pdftotext"
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        from pypdf import PdfReader
        return tuple((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(raw)).pages), "pypdf"
    except Exception:
        return (), ""


def _pdf_document(raw: bytes) -> tuple[str, str]:
    pages, how = _pdf_pages(raw)
    if not how:
        n = len(re.findall(rb"/Type\s*/Page(?![s\w])", raw))
        return (f"[PDF, {len(raw)} bytes, about {n} pages: no text could be extracted here (no extractor installed, "
                f"encrypted or damaged). In bash try: pdftotext -layout FILE - | head -200]"), ""
    if sum(len(p.strip()) for p in pages) < 20 * max(len(pages), 1):
        return (f"[PDF, {len(pages)} pages, no text layer (scanned or image-only). Render pages with pdftoppm -r 100 -png "
                f"and look at them, or OCR with tesseract if it is installed.]"), ""
    body = "\n".join(f"--- page {i} ---\n{p.rstrip()}" for i, p in enumerate(pages, 1))
    return f"[PDF, {len(pages)} pages, {body.count(chr(10)) + 1} lines, extracted with {how}; use start/end to read a line range]", body


def _xlsx_document(raw: bytes) -> tuple[str, str]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out: list[str] = []
    for ws in wb.worksheets:
        out.append(f"## Sheet: {ws.title}")
        for n, row in enumerate(ws.iter_rows(min_row=1, values_only=True), 1):
            cells = ["" if c is None else str(c) for c in row]
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                out.append(f"{n}: " + " | ".join(cells))
            if n >= XLSX_MAX_ROWS:
                out.append(f"... (stopped at row {n})")
                break
    wb.close()
    return "[xlsx: stored values, formulas are not shown; use start/end to read a line range]", "\n".join(out)


def _office_xml(z: zipfile.ZipFile, name: str) -> str:
    xml = z.read(name).decode("utf-8", "replace")
    xml = re.sub(r"</w:p>|</a:p>|<w:br\s*/>|<a:br\s*/>", "\n", xml)
    xml = re.sub(r"<w:tab\s*/>", "\t", xml)
    xml = re.sub(r"</w:tc>|</a:tc>", " | ", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def extract_document(raw: bytes, name: str = "") -> tuple[str, str] | None:
    """(header, text) for a PDF, xlsx, docx, pptx or zip; None for anything else (plain text or unknown binary)."""
    try:
        if raw.startswith(b"%PDF-"):
            return _pdf_document(raw)
        if raw.startswith(b"PK\x03\x04"):
            z = zipfile.ZipFile(io.BytesIO(raw))
            names = z.namelist()
            if "xl/workbook.xml" in names:
                return _xlsx_document(raw)
            if "word/document.xml" in names:
                return "[docx text; use start/end to read a line range]", _office_xml(z, "word/document.xml")
            slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                            key=lambda n: int(re.findall(r"\d+", n)[0]))
            if slides:
                return "[pptx text]", "\n".join(f"## Slide {i}\n{_office_xml(z, n)}" for i, n in enumerate(slides, 1))
            info = z.infolist()
            return (f"[zip archive, {len(info)} files; contents not extracted]",
                    "\n".join(f"{i.filename} ({i.file_size} bytes)" for i in info[:200]))
    except Exception as e:
        return f"[{sniff_type(raw)} could not be read here: {type(e).__name__}: {e}]", ""
    return None


def read_as_text(raw: bytes, name: str, start: int | None = None, end: int | None = None) -> str:
    """What read_file returns: text as it is, extracted text for PDF/xlsx/docx/pptx, a one-line note for other binaries."""
    doc = extract_document(raw, name)
    if doc is not None:
        header, body = doc
    else:
        try:
            header, body = "", raw.decode("utf-8")
        except UnicodeDecodeError:
            return f"[binary file, {len(raw)} bytes, {sniff_type(raw)}; not text. {BINARY_HINT}]"
    if start or end:
        body = "\n".join(body.splitlines()[max((start or 1) - 1, 0):end])
    return f"{header}\n{body}" if header and body else (header or body)


def _clip(text: str, limit: int = 6000) -> str:
    text = guard_binary(text)
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + f"\n... [{len(text) - limit} chars omitted] ...\n" + text[-half:]


def arg_error(name: str, specs: list[dict], args, err: Exception) -> str:
    """The error for a call with the wrong arguments: the expected names and one example, so the model fixes it at once.
    A TypeError raised INSIDE a tool (not by the call itself) keeps its own text."""
    spec = next((x for x in specs if x["name"] == name), None)
    if spec is None or not isinstance(args, dict):
        return f"ERROR: bad arguments for {name}: {err}"
    props, required = spec["parameters"].get("properties", {}), spec["parameters"].get("required", [])
    got = set(args)
    if not (set(required) - got) and not (got - set(props)):
        return f"ERROR: {name} failed: {err}"
    example = {k: ("<" + str(v.get("type", "value")) + ">") for k, v in props.items() if k in required}
    missing, extra = sorted(set(required) - got), sorted(got - set(props))
    return (f"ERROR: bad arguments for {name}. " + (f"Missing: {', '.join(missing)}. " if missing else "")
            + (f"Not accepted: {', '.join(extra)}. " if extra else "")
            + f"Arguments are: {', '.join(f'{k} (required)' if k in required else k for k in props)}. "
            + f"Example: {json.dumps(example)}")


class Toolbox:
    def __init__(self, workdir: str | Path, params: ParamStore, bash_timeout: int = 300):
        self.workdir = Path(workdir).resolve()
        self.params = params
        self.bash_timeout = bash_timeout
        self.engines = EngineTools(fetch=self._safe)

    def specs(self) -> list[dict]:
        return TOOL_SPECS + self.engines.specs()

    # ------------------------------------------------------------------ helpers
    def _safe(self, rel: str) -> Path:
        p = (self.workdir / rel).resolve()
        if p != self.workdir and self.workdir not in p.parents:
            raise ValueError(f"path outside workspace: {rel}")
        if p == self.workdir / STATE_DIR or (self.workdir / STATE_DIR) in p.parents:
            raise ValueError(f"{STATE_DIR}/ is reserved for the harness")
        return p

    def _sync_params(self) -> str:
        return "" if self.params.reload() else "\nWARNING: params.json is not valid JSON; fix it."

    # ------------------------------------------------------------------ dispatch
    def run(self, name: str, args: dict) -> str:
        if isinstance(args, dict) and "_raw" in args:   # llm.py could not parse the arguments (usually truncated)
            return ("ERROR: your tool call was cut off or was not valid JSON (output limit). "
                    "Retry with a much shorter call; write big files in several smaller pieces.")
        try:
            if name in ENGINE_TOOL_NAMES:
                return self.engines.run(name, args)
            fn = {"bash": self._bash, "read_file": self._read, "write_file": self._write,
                  "set_param": self._set_param}.get(name)
            if fn is None:
                return f"ERROR: unknown tool {name!r}"
            return fn(**args)
        except TypeError as e:
            return arg_error(name, self.specs(), args, e)
        except Exception as e:  # tool errors go back to the model, they never crash the run
            return f"ERROR: {e}"

    # ------------------------------------------------------------------ tools
    def _bash(self, command: str) -> str:
        env = {**os.environ, "PLE_PARAMS": str(self.params.path)}
        try:
            p = subprocess.run(["bash", "-c", command], cwd=self.workdir, env=env, capture_output=True,
                               text=True, timeout=self.bash_timeout, errors="replace")
            out, code = guard_binary((p.stdout or "") + (p.stderr or "")), p.returncode
        except subprocess.TimeoutExpired as e:
            partial = (e.stdout or b"")
            partial = partial.decode("utf-8", "replace") if isinstance(partial, bytes) else partial
            return f"[timed out after {self.bash_timeout}s]\n{_clip(partial)}"
        return f"exit {code}\n{_clip(out)}" + self._sync_params()

    def _read(self, path: str, start: int | None = None, end: int | None = None) -> str:
        p = self._safe(path)
        if not p.exists():
            return f"ERROR: {path} does not exist"
        return _clip(read_as_text(p.read_bytes(), path, start, end), 20000)

    def _write(self, path: str, content: str) -> str:
        p = self._safe(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return f"wrote {path} ({len(content)} chars)" + self._sync_params()

    def _set_param(self, name: str, value_json: str) -> str:
        try:
            value = json.loads(value_json)
        except json.JSONDecodeError:
            value = value_json   # bare words are taken as strings
        changed = self.params.set(name, value)
        return f"{name} = {json.dumps(value)} ({'changed' if changed else 'unchanged'})"
