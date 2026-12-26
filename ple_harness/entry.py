"""Pipeline for a run inside the PLE evaluation (one task per process, files in a separate container).

One model, no writer/auditor/tester roles, deterministic code for checking. Each division and each step starts
with an empty history and sees the original task, the brief, its own step and the values saved so far.

  Plan              task + input files (read only)   ->  brief, steps, deliverable paths
  Engine division   engines + worked examples        ->  input table, results, checklist, verifiers      (runs first)
  RAW division      model alone + failure databases  ->  deliverables + its own input table              (blind to the engine)
  Compare + grade   code only                        ->  differences, critic findings, verifier results for BOTH
  Repair            RAW sees the engine's answer and the grading, and fixes its deliverables once

PLE_MODE selects what runs, for the ablation in the design: `alone` (RAW on the whole task, no plan), `plan`
(plan + RAW steps) or `full` (the default). Nothing here names a task, a discipline or a file.
"""
from __future__ import annotations

import json
import os
import random
import re
import shlex
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .compare import RTOL_RESULTS, Comparison, basis_report, compare_tables, drop_file_metadata, is_file_metadata
from .equilibrium import equilibrium_issues
from .tables import merge_rows
from .config import Config
from .critic import Critic, excerpt_around
from .advice import ADVICE_SYSTEM, advice_message
from .division import (DivisionResult, apply_unverified_policy, Repair, Tally, budgeted, complete_decisions, repair_message, run_checklist,
                       run_division, run_repair)
from .failures import render as render_failures
from .failures import retrieve
from .guard import build_approval, guard_files, guard_rows, settle_file_facts
from .grade import SideGrade, empty_root, grade_side, mark_unsupported, unverified_quantities, write_verifiers
from .instructions import ENGINE_STEP_SYSTEM, RAW_STEP_SYSTEM, _ENGINES_ON
from .llm import LLMClient, LLMError
from .plan import Plan, run_planner, single_step_plan
from .remote import Mirror, Remote, RemoteToolbox
from .writer import STOP_MARGIN_SEC, run_step

WRAP_UP_MARGIN_SEC = 600     # keep this much of the task's time for the final pull and the done message
PLAN_ATTEMPTS = int(os.environ.get("PLE_PLAN_ATTEMPTS", "2"))
PLAN_BACKOFF = (45, 120)     # seconds before attempt 2 and 3 (the LLM layer already waits out short 503 bursts)
# Share of the time that remains when each phase starts; whatever a phase leaves unused goes to the next one.
PLAN_SHARE, ENGINE_SHARE, RAW_SHARE = 0.10, 0.30, 0.65      # compare and repair get the rest
MODES = ("alone", "plan", "full")
OUTPUT_FILE = re.compile(r"[\w][\w\-./]*\.(?:xlsx|xlsm|csv|json|md|txt|pdf|dxf|docx|pptx|zip|py|png|svg|stl|ifc|dwg)\b", re.I)


def pipeline_mode(log=lambda m: None) -> str:
    mode = os.environ.get("PLE_MODE", "full").strip().lower() or "full"
    if mode not in MODES:
        log(f"PLE_MODE={mode!r} is not one of {MODES}: using 'full'")
        return "full"
    return mode


ABS_FILE = re.compile(r"(?<![\w./-])(/[\w][\w\-./]*\.(?:xlsx|xlsm|csv|json|md|txt|pdf|dxf|docx|pptx|zip|py|png|svg|stl|ifc|dwg))\b", re.I)


def snap_deliverables(planned: list[str], instruction: str) -> list[str]:
    """The planner writes the output paths, and a weak model gets them wrong: a doubled folder (filesystem/filesystem/...),
    a missing root (/output instead of /workspace/output). When the task text itself names an absolute path with the same
    file name, that path is the right one. Only an unambiguous match is used; everything else is left as the planner wrote it."""
    stated = list(dict.fromkeys(ABS_FILE.findall(instruction)))
    out = []
    for p in planned:
        if p in stated or p.endswith("/"):
            out.append(p)
            continue
        same = [a for a in stated if Path(a).name == Path(p).name]
        if len(same) > 1:                           # several candidates: keep the one sharing the longest path tail
            tail = lambda a: len(os.path.commonprefix([a[::-1], p[::-1]]))
            best = max(tail(a) for a in same)
            same = [a for a in same if tail(a) == best]
        out.append(same[0] if len(same) == 1 else p)
    return list(dict.fromkeys(out))


STATED_OUTPUT = re.compile(r"(?:deliverables?|submission)\b[^\n`]{0,100}?`?((?<![\w.\-])/[\w][\w\-./]*\.(?:xlsx|xlsm|csv|json|md|txt|pdf|dxf|docx|pptx|zip|py|png|svg|stl|ifc|dwg))\b", re.I)


def stated_outputs(instruction: str) -> list[str]:
    """Output paths the task text names right after the word deliverable or submission. The planner can lose the archive and
    list its members instead; then nothing checks for the file the grader reads. These are always required."""
    return list(dict.fromkeys(STATED_OUTPUT.findall(instruction)))


PACK_MISSING = r"""import os, sys, zipfile
z, folder, names = sys.argv[1], sys.argv[2], set(sys.argv[3:])
if os.path.exists(z) and os.path.getsize(z) > 0:
    try:
        with zipfile.ZipFile(z) as f:
            f.testzip()
        print("exists"); sys.exit()
    except Exception:
        pass
base = os.path.basename(z)
members = [n for n in sorted(os.listdir(folder)) if n in names and n != base
           and os.path.isfile(os.path.join(folder, n)) and os.path.getsize(os.path.join(folder, n)) > 0]
if not members:
    print("nothing to pack"); sys.exit()
with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
    for n in members:
        f.write(os.path.join(folder, n), n)
print("packed " + ", ".join(members))
"""


def ensure_archives(remote: Remote, deliverables: list[str], instruction: str) -> list[str]:
    """A required .zip that is missing or unreadable when the run ends scores nothing. Pack the files the model did write
    (non-empty, named in the task, sitting beside the archive) so that something gradable is on disk. It never invents
    content and never touches a valid archive; whatever the model left out stays a finding for the final review."""
    names = sorted({Path(m.group(0)).name for m in OUTPUT_FILE.finditer(instruction)})
    msgs = []
    for z in deliverables:
        if not z.lower().endswith(".zip"):
            continue
        script = remote.abspath("/tmp/ple_pack_missing.py")
        remote.write(script, PACK_MISSING)
        cmd = "python3 " + " ".join(shlex.quote(a) for a in [script, z, os.path.dirname(z), *names])
        code, text, _ = remote.exec(cmd, 60)
        msgs.append(f"{Path(z).name}: " + (text.strip().splitlines() or [f"exit {code}"])[-1])
    return msgs



WRONG_ROOTS = ("workspace",)       # roots a planner invents; the task container's real folder is remote.workdir


def list_existing_files(remote: Remote, limit: int = 3000) -> set[str]:
    """Absolute paths of the files that exist in the task folder before any work: inputs and the stubs the task ships."""
    try:
        _, out, _ = remote.exec(f"find {shlex.quote(remote.workdir)} -maxdepth 5 -type f 2>/dev/null | head -{int(limit)}", 30)
    except remote.fatal:
        raise
    except Exception:
        return set()
    return {line.strip() for line in out.splitlines() if line.strip()}


def _existing_dirs(remote: Remote, paths: list[str]) -> set[str]:
    cmd = "for p in " + " ".join(shlex.quote(p) for p in paths) + '; do [ -d "$p" ] && printf "%s\\n" "$p"; done; true'
    try:
        return {line.strip() for line in remote.exec(cmd, 30)[1].splitlines() if line.strip()}
    except remote.fatal:
        raise
    except Exception:
        return set()


def resolve_deliverables(remote: Remote, paths: list[str], existing: set[str] | None = None) -> tuple[list[str], dict[str, list[str]]]:
    """Put every deliverable path where the grader reads it. A planner (or a task text written for another layout) names
    /workspace/submission/model.ifc while the task container keeps its files, and the stub it ships, under remote.workdir.
    A path that does not exist is moved onto the existing file with the same path tail (a stub is the deliverable's real
    place); one under an invented root such as /workspace is moved under the working folder. Paths that exist, or that the
    task container really has the folder for, are left alone. Returns (paths, {real path: [wrong paths a model may still write]})."""
    existing = list_existing_files(remote) if existing is None else existing
    root = remote.workdir.rstrip("/")
    absolute = [remote.abspath(p) for p in paths]
    parents = _existing_dirs(remote, sorted({str(Path(a).parent) for a in absolute if not a.endswith("/")}))
    out: list[str] = []
    moves: dict[str, list[str]] = {}
    for a in absolute:
        hit = a
        if not a.endswith("/") and a not in existing:
            parts = Path(a).parts[1:]                                     # without the leading '/'
            for k in range(len(parts)):                                   # longest tail first
                tail = "/".join(parts[k:])
                if k == 0:
                    continue                                              # the whole path: it did not match above
                found = [e for e in existing if e.endswith("/" + tail)]
                if len(found) == 1 and (len(parts) - k >= 2 or str(Path(a).parent) not in parents or Path(a).parent == Path("/")):
                    hit = found[0]
                    break
            if hit == a and parts and parts[0] in WRONG_ROOTS and str(Path(a).parent) not in parents:
                hit = root + "/" + "/".join(parts[1:])
        if hit != a:
            moves.setdefault(hit, []).append(a)
        out.append(hit)
    return list(dict.fromkeys(out)), moves


def relocate_strays(remote: Remote, moves: dict[str, list[str]], baseline: dict[str, str], log=lambda m: None) -> None:
    """A model that still wrote to a path the task container does not grade: copy that file onto the real deliverable when
    the real one is missing, empty or still the shipped stub. Never overwrites work that was written in the right place."""
    for dest, srcs in moves.items():
        for src in srcs:
            try:
                if remote.exec("test -s " + shlex.quote(src), 30)[0] != 0:
                    continue
                now = file_hashes(remote, [dest]).get(dest)
                if now is not None and (dest not in baseline or now != baseline[dest]):
                    continue                                              # real file holds the model's own work
                if remote.exec("test -s " + shlex.quote(dest), 30)[0] == 0 and dest not in baseline:
                    continue
                cmd = f"mkdir -p {shlex.quote(str(Path(dest).parent))} && cp -- {shlex.quote(src)} {shlex.quote(dest)}"
                code, text, _ = remote.exec(cmd, 60)
                log(f"safety net: copied {src} -> {dest}" if code == 0 else f"safety net: copy {src} -> {dest} failed: {text}"[:300])
            except remote.fatal:
                raise
            except Exception as e:
                log(f"safety net: relocate {src} failed: {e}"[:300])


RESCUE_ROUNDS = int(os.environ.get("PLE_RESCUE_ROUNDS", "2"))


def file_hashes(remote: Remote, paths: list[str]) -> dict[str, str]:
    """sha256 of each existing file at the start of the run. Some tasks ship a stub where the deliverable goes."""
    files = [p for p in paths if not p.endswith("/")]
    if not files:
        return {}
    try:
        _, text, _ = remote.exec("sha256sum -- " + " ".join(shlex.quote(p) for p in files) + " 2>/dev/null", 60)
    except remote.fatal:
        raise
    except Exception:
        return {}
    out = {}
    for line in text.splitlines():
        h, _, path = line.partition("  ")
        if len(h) == 64 and path:
            out[path.strip()] = h
    return out


def missing_files(remote: Remote, deliverables: list[str], baseline: dict[str, str] | None = None) -> list[str]:
    """The required files that do not exist, are empty, or are still the stub the task started with. A run that ends
    like that scores nothing."""
    baseline = baseline or {}
    now = file_hashes(remote, [d for d in deliverables if d in baseline]) if baseline else {}
    out = []
    for d in deliverables:
        if d.endswith("/"):                               # a deliverable folder is checked elsewhere, not as a file
            continue
        code, _, _ = remote.exec("test -s " + shlex.quote(d), 30)
        if code != 0 or (d in baseline and now.get(d) == baseline[d]):
            out.append(d)
    return out


RESCUE_SYSTEM = ("You are an engineer finishing a deliverable package, and you work only through tools. Your one job now is to "
                 "make the required files exist. Do not explain, plan out loud or ask questions. Read what you need with the "
                 "tools, then write the files with bash or write_file. A reply without a tool call ends your turn, so reply in "
                 "text only after the files exist.")


def rescue_message(missing: list[str], previous: str = "", stubs: tuple[str, ...] = ()) -> str:
    msg = ("These required files do not exist yet, and a run that ends without them scores 0: " + ", ".join(missing)
           + ". Write them now from what the project documents and templates give you. An imperfect but complete first "
           "version earns partial credit; a missing or empty file earns nothing. Create each file with a script, check that it "
           "exists and is not empty, and if a .zip is required, put the other required files into it. Start with a tool call.")
    kept = [m for m in missing if m in stubs]
    if kept:
        msg += ("\n\nThese already exist, but only as the unmodified stub the task started with, and the grader rejects a stub "
                "that was never replaced: " + ", ".join(kept) + ". Overwrite them with your real content.")
    if previous.strip():
        msg += ("\n\nYour previous attempt ended with this reply and the files still do not exist, so do not answer in text "
                "again before they do:\n" + previous.strip()[:600])
    return msg


def split_deliverables(remote: Remote, paths: list[str]) -> tuple[list[str], list[str]]:
    """(files, directories). Some tasks deliver a whole folder (a trailing '/', or a folder that already
    exists). Folders are never mirrored or required by the local manifest check: they stay in the task
    container, where they are graded, and are only named in the final message."""
    dirs = {p for p in paths if p.endswith("/")}
    rest = [p for p in paths if p not in dirs]
    if rest:
        cmd = "for p in " + " ".join(shlex.quote(p) for p in rest) + '; do [ -d "$p" ] && printf "%s\\n" "$p"; done; true'
        try:
            dirs |= {line for line in remote.exec(cmd, 30)[1].splitlines() if line in rest}
        except remote.fatal:
            raise
        except Exception:
            pass
    return [p for p in paths if p not in dirs], [p for p in paths if p in dirs]


def _make_trace(remote):
    """DEBUG_TRACE=1: show every model turn and tool result as it happens (container stderr and the evaluator log)."""
    def trace(text: str) -> None:
        print(text, file=sys.stderr, flush=True)
        remote.log(text)
    return trace


def fallback_deliverables(remote: Remote, instruction: str) -> list[str]:
    """Used when there is no plan: file names the task text asks for that do not exist yet
    (inputs already exist, outputs do not). Gives the checks something to guard."""
    names = list(dict.fromkeys(m.group(0) for m in OUTPUT_FILE.finditer(instruction)))
    if not names:
        return []
    cmd = "for p in " + " ".join(shlex.quote(remote.abspath(n)) for n in names) + '; do [ -e "$p" ] || printf "%s\\n" "$p"; done; true'
    try:
        return [l for l in remote.exec(cmd, 30)[1].splitlines() if l.strip()]
    except remote.fatal:
        raise
    except Exception:
        return []


def plan_with_retries(client: LLMClient, tools, instruction: str, effort: str, *, tally: Tally, log=lambda m: None,
                      time_left=lambda: None, trace=None, attempts: int | None = None, backoff: tuple | None = None,
                      sleep=None) -> Plan | None:
    """The plan, or None when every attempt failed. Unusable output and an unavailable endpoint are both retried after a pause."""
    attempts = PLAN_ATTEMPTS if attempts is None else attempts
    backoff = PLAN_BACKOFF if backoff is None else backoff
    sleep = sleep or time.sleep
    for n in range(1, attempts + 1):
        try:
            return run_planner(client, tools, instruction, effort, tally=tally, time_left=time_left, trace=trace)
        except (LLMError, ValueError) as e:
            log(f"Plan attempt {n}/{attempts} failed: {e}"[:500])
            if n == attempts:
                break
            wait = backoff[min(n - 1, len(backoff) - 1)] * random.uniform(0.8, 1.2)
            left = time_left()
            if left is not None and left < wait + 900:
                break               # not enough task time left to wait and still do the work
            sleep(wait)
    return None


def list_input_names(remote: Remote, limit: int = 400) -> set[str]:
    """Lower-case names of the files that already exist in the task container's working folder: inputs, never deliverables.
    Best effort; an empty set only makes the critic's naming check a little less informed."""
    try:
        _, out, _ = remote.exec(f"find {shlex.quote(remote.workdir)} -maxdepth 3 -type f 2>/dev/null | head -{int(limit)}", 30)
    except remote.fatal:
        raise
    except Exception:
        return set()
    return {Path(line.strip()).name.lower() for line in out.splitlines() if line.strip()}


PROBE_MODULES = ("numpy", "scipy", "pandas", "openpyxl", "xlsxwriter", "ezdxf", "reportlab", "pdfplumber", "pypdf", "PyPDF2", "fitz",
                 "matplotlib", "shapely", "sympy", "docx", "pptx", "ifcopenshell", "trimesh", "plyfile", "open3d", "lxml", "yaml",
                 "PIL", "cv2", "networkx", "sklearn")


def probe_modules(remote: Remote, names=PROBE_MODULES) -> str:
    """One line for the environment note: which common Python modules the task container has and which it lacks, so the
    model stops importing what is not there (pandas, pypdf, ifcopenshell ...). Task-agnostic; '' when it cannot be probed."""
    code = ("import importlib.util as u; n=%r; "
            "print('HAVE ' + ' '.join(x for x in n if u.find_spec(x))); print('LACK ' + ' '.join(x for x in n if not u.find_spec(x)))" % (list(names),))
    try:
        rc, out, _ = remote.exec(f"python3 -c {shlex.quote(code)} 2>/dev/null", 30)
    except remote.fatal:
        raise
    except Exception:
        return ""
    have = lack = None
    for line in out.splitlines():
        if line.startswith("HAVE "):
            have = line[5:].split()
        elif line.startswith("LACK "):
            lack = line[5:].split()
    if rc != 0 or have is None or lack is None:
        return ""
    return ("Python modules in this container (checked): installed: " + (", ".join(have) or "none")
            + "; NOT installed: " + (", ".join(lack) or "none")
            + ". Do not import a module from the second list; use one from the first, or the standard library.")


HELPERS_PATH = "/tmp/ple_helpers.py"
HELPERS_NOTE = ("Helper module (already in the container; import it, do not rewrite it): "
                "import sys; sys.path.insert(0, '/tmp'); import ple_helpers as h. "
                "READERS: h.ifc_summary(path) (walls in world coordinates, storeys, doors, unit; no ifcopenshell needed), "
                "h.ply_summary(path) (point-cloud extents and heights), h.dxf_summary(path) (layers, extents, texts), "
                "h.compare_extents(ifc=..., dxf=..., scan=...) (do the sources agree?). "
                "BUILDERS: h.write_xlsx, h.write_dxf, h.write_pdf, h.pack_zip(path, files, exact=[...]); Word: h.docx_text(path) shows a template's "
                "paragraphs and tables, then h.docx_fill(template, out, {placeholder: value}), h.docx_fill_table, h.docx_set_paragraph, "
                "h.docx_append(template, out, blocks), or h.write_docx(out, blocks) for a new one (blocks: ('h1'|'h2'|'p'|'b', text), "
                "('bullets', [..]), ('table', {'columns': [..], 'rows': [[..]]})); IFC as plain text: h.write_ifc(path, project, site, "
                "buildings, elements) and h.ifc_inspect(path) to read it back. "
                "Measure the real files with the readers; never guess a dimension from raw text.")


REGISTER_AUDIT_PATH = "/tmp/ple_register_audit.py"


def register_note(workdir: str) -> str:
    return ("If a deliverable is a register of the requirements you applied (columns such as document and clause), it is scored "
            "on its citations: cite only documents that exist in the task folder, with a clause, table or equation number as "
            "printed in that document, and for each value the narrowest clause under which that document prints the number (one clause per row; "
            "a parent section does not name a value printed in its sub-clause); never cite a cancelled or superseded document as live (if you list one, say in the "
            "resolution that it was set aside). A register is judged on how many of the governing constraints it captures as well as on "
            "whether each row is right, so before you finish read EVERY provided document in full (not only the ones your calculation "
            "used) and file a row for each limit, capacity, coefficient, factor, cap and selection rule it prints, copying the number "
            "exactly as printed; a correct extra row costs nothing, a wrong value or clause does. "
            f"Check it before you finish: python3 {REGISTER_AUDIT_PATH} --root {workdir} "
            "--deliverable <the register file or the zip that holds it>")


def push_register_audit(remote: Remote) -> str:
    try:
        remote.write(REGISTER_AUDIT_PATH, (Path(__file__).parent / "register_audit.py").read_text(encoding="utf-8"))
    except remote.fatal:
        raise
    except Exception:
        return ""
    return register_note(remote.workdir)


def register_report(remote: Remote, files: list[str], log=None) -> tuple[list, list[str]]:
    """Run the citation audit in the container over the deliverables and re-parse every register in them.
    ([one Issue per row that cites a document that is not in the data room, a superseded document as live, a clause the
    document does not contain, a duplicate row or a hidden sheet], ["file:sheet N rows", ...]). ([], []) when there is no register."""
    from .critic import Issue
    args = " ".join(f"--deliverable {shlex.quote(f)}" for f in files)
    try:
        code, out, _ = remote.exec(f"python3 {REGISTER_AUDIT_PATH} --root {shlex.quote(remote.workdir)} {args} --json", timeout=170)
        data = json.loads(out.strip().splitlines()[-1]) if code == 0 and out.strip() else None
    except Exception:
        return [], []
    if not data:
        return [], []
    fixes = {"doc_missing": ("major", "cite only a document that is in the task folder (use its real name), or delete the row"),
             "superseded_live": ("major", "cite the live document, or say in the resolution column that the cancelled/superseded "
                                           "one was set aside"),
             "clause_missing": ("minor", "cite the section, table or equation number exactly as printed in that document"),
             "duplicate_row": ("minor", "delete the repeated row: one requirement is one row"),
             "hidden_sheet": ("major", "put the register on a visible sheet: rows on a hidden sheet may not be counted"),
             "incomplete_row": ("minor", "write the requirement text of the row"),
             "clause_coarse": ("major", "cite the sub-clause under which the document prints the value, exactly as numbered there"),
             "clause_mismatch": ("minor", "cite the clause under which the document prints the value, or correct the value"),
             "value_missing": ("minor", "re-read the document and copy the number as printed, or drop the row")}
    out_issues = []
    for f in data.get("findings", []):
        if f["kind"] in fixes:
            sev, fix = fixes[f["kind"]]
            out_issues.append(Issue(sev, "citation", f["where"], f["text"], fix=fix))
    miss = data.get("uncovered") or []
    if log is not None and data.get("registers"):
        log(f"register coverage: {len(miss)} uncovered requirement statements")
    if miss:
        out_issues.append(Issue("minor", "coverage", "register",
                                f"{len(miss)} requirement statements in the documents have no register row",
                                " | ".join(f"{u['document']}: {u['text'][:160]}" for u in miss[:20]),
                                "verify these: add a row only for one that is a real requirement, citing its document and clause"))
    return out_issues, [f"{r['name']} {r['rows']} rows" for r in data.get("registers", [])]


ALLOWED_PATH = "/tmp/ple_allowed_values.py"


def push_allowed_values(remote: Remote) -> None:
    try:
        remote.write(ALLOWED_PATH, (Path(__file__).parent / "allowed_values.py").read_text(encoding="utf-8"))
    except remote.fatal:
        raise
    except Exception:
        pass                                    # the report then says "not checked"


def allowed_issues(remote: Remote, files: list[str], log=None) -> list:
    """Run the allowed-values check in the container, where the templates and catalogues are."""
    from .critic import Issue
    args = " ".join(f"--deliverable {shlex.quote(f)}" for f in files)
    try:
        code, out, _ = remote.exec(f"python3 {ALLOWED_PATH} --root {shlex.quote(remote.workdir)} {args}", timeout=120)
        data = json.loads([x for x in out.splitlines() if x.startswith("[")][-1]) if code == 0 and out.strip() else None
        for line in out.splitlines():
            if log is not None and line.startswith("allowed values:"):
                log(line)
    except Exception:
        data = None
    if data is None:
        if log is not None:
            log("allowed values: not checked (the check did not run)")
        return []
    return [Issue("major", "allowed_value", f["where"], f"{f['field']} {f['value']!r} is not one of the values {f['source']} allows",
                  "allowed include: " + ", ".join(f["allowed"]), "use one of the listed values exactly as written")
            for f in data]


def register_issues(remote: Remote, files: list[str]) -> list:
    return register_report(remote, files)[0]


ENGINES_DIR = "/tmp/ple_engines"
ENGINES_NOTE = ("Calculators for your own scripts (pure Python, already in the container): "
                "import sys; sys.path.insert(0, '/tmp'); from ple_engines import value, require, output, call, search, describe. "
                "value('three_phase_current', p_w=..., v_ll=..., pf=...) returns the number, require(...)['value'] likewise, "
                "output(name, key, **inputs) a secondary result. Use them in loops (many footings, cables, members) instead of one "
                "tool call each. They hold formulas only, never code tables: read tables from the task.")


def push_engines(remote: Remote) -> str:
    """Copy the calculator package into the task container as /tmp/ple_engines (stdlib only, relative imports), so a script can
    loop over dozens of members. The note for the environment text, or '' if switched off or it could not be copied."""
    if not _ENGINES_ON:
        return ""
    src = Path(__file__).parent / "engines"
    try:
        for f in sorted(src.rglob("*.py")):
            remote.write(f"{ENGINES_DIR}/{f.relative_to(src).as_posix()}", f.read_text(encoding="utf-8"))
    except remote.fatal:
        raise
    except Exception:
        return ""
    return ENGINES_NOTE


def push_helpers(remote: Remote) -> str:
    """Copy ple_helpers.py into the task container; the note for the environment text, or '' if it could not be copied."""
    try:
        remote.write(HELPERS_PATH, (Path(__file__).parent / "ple_helpers.py").read_text(encoding="utf-8"))
    except remote.fatal:
        raise
    except Exception:
        return ""
    return HELPERS_NOTE


def log_findings(log, stage: str, issues: list) -> None:
    """One log line per blocking finding, and always a count, so a run's log shows which code checks fired."""
    found = Critic.blocking(issues)
    log(f"findings {stage}: {len(found)}")
    for i in found[:40]:
        log(f"finding {stage} [{i.category}] {i.line()}"[:400])


def debug_dump(log, title: str, text: str, chunk: int = 15000) -> None:
    """DEBUG_TRACE=1: the comparison, verdicts and mismatches go to the evaluator log (the kit keeps it under agent/serve.log).
    The state folder is a temp dir inside the container and is gone when it stops; the deliverables folder must hold exactly
    the required files, so nothing is written there."""
    if os.environ.get("DEBUG_TRACE") != "1" or not text.strip():
        return
    parts = [text[i:i + chunk] for i in range(0, len(text), chunk)] or [""]
    for n, part in enumerate(parts, 1):
        log(f"[DEBUG {title} {n}/{len(parts)}]\n{part}")


# ------------------------------------------------------------------ input differences: excerpts and the mismatch log
def input_diff_excerpts(cmp: Comparison | None, read, limit: int = 8) -> str:
    """For each input that differs, the text around each side's citation, so deciding who is right is a check of two excerpts."""
    if cmp is None:
        return ""
    blocks = []
    for d in cmp.diffs:
        if d.table != "input" or len(blocks) >= limit:
            continue
        pair = next((p for p in cmp.pairs if p[0] == "input" and d.quantity in (p[1].quantity, p[2].quantity)), None)
        if pair is None:
            continue
        _, e, r = pair
        blocks.append(f"{d.quantity}\n  engine says {e.value} {e.unit} [{e.source_file} @ {e.location}]:\n    {excerpt_around(e, read)}"
                      f"\n  RAW says {r.value} {r.unit} [{r.source_file} @ {r.location}]:\n    {excerpt_around(r, read)}")
    return "\n\n".join(blocks)


def log_input_mismatches(cmp: Comparison | None, state: Path, log=lambda m: None) -> None:
    """Every input difference or unpaired input goes to state/input_mismatches.jsonl, so repeating patterns can become
    worked examples or calculator checks after a test run."""
    if cmp is None:
        return
    rows = [{"kind": "diff", "quantity": d.quantity, "engine": d.engine, "raw": d.raw, "detail": d.detail}
            for d in cmp.diffs if d.table == "input"]
    rows += [{"kind": f"{side}_only", "quantity": r.quantity, "value": r.value, "unit": r.unit, "source": r.source_file}
             for side, group in (("engine", cmp.only_engine), ("raw", cmp.only_raw)) for table, r in group if table == "input"]
    if not rows:
        return
    debug_dump(log, "input_mismatches", "\n".join(json.dumps(r, default=str) for r in rows))
    try:
        state.mkdir(parents=True, exist_ok=True)
        with open(state / "input_mismatches.jsonl", "a", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, default=str) + "\n")
        log(f"{len(rows)} input mismatches logged")
    except OSError:
        pass


# ------------------------------------------------------------------ snapshot of RAW's files around the repair
def snapshot(root: Path, rels: list[str], dest: Path) -> None:
    shutil.rmtree(dest, ignore_errors=True)
    for rel in rels:
        src = root / rel
        if src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel)


def restore(root: Path, rels: list[str], src: Path) -> None:
    for rel in rels:
        saved = src / rel
        if saved.is_file():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, root / rel)


# ------------------------------------------------------------------ the final message
@dataclass
class Outcome:
    mode: str = "full"
    plan_ok: bool = True
    engine: DivisionResult | None = None
    raw: DivisionResult | None = None
    comparison: Comparison | None = None          # before the repair
    after: Comparison | None = None               # after the repair
    repaired: bool = False
    restored: bool = False
    decisions: list[dict] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)      # differences that still have no verdict after the last repair
    rounds: int = 0                                        # repair rounds that ran
    open_issues: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    repair_error: str = ""
    guarded: list[str] = field(default_factory=list)       # edits the repair guard put back
    register_rows: list[str] = field(default_factory=list)   # registers as re-parsed from the delivered files: "file:sheet N rows"
    uncovered: list[str] = field(default_factory=list)       # task requirements the plan's register did not cover (added by code)


def compose_final(summary: str, deliverables: list[str], o: Outcome) -> str:
    """Graders read this next to the files: say what exists, where, how it was checked, and what is still open."""
    lines = [summary.strip() or "Work finished; see the deliverables."]
    if deliverables:
        lines.append("Deliverables: " + ", ".join(deliverables))
    notes = []
    if not o.plan_ok and o.mode != "alone":
        notes.append("The planner failed, so the task was done in one step without a plan.")
    if o.raw is not None and o.raw.stop != "done":
        notes.append(f"The RAW division stopped early ({o.raw.stop}); later steps may be incomplete.")
    if o.mode != "full":
        notes.append(f"No engine cross-check was run (mode {o.mode}): the numbers were not independently checked.")
    elif o.engine is None or not o.engine.usable:
        why = f" ({o.engine.stop})" if o.engine is not None and o.engine.stop != "done" else ""
        notes.append(f"The engine cross-check was not available{why}: the numbers were not independently checked.")
    elif o.comparison is not None:
        c = o.comparison
        if c.agree:
            notes.append(f"Cross-check: the engine division and RAW agree on {c.matched} paired rows "
                         f"(tolerance {c.rtol_inputs:g} on inputs, {c.rtol_results:g} on results). A match means no "
                         "disagreement was found, not that the answer is correct.")
        else:
            n = len(c.diffs) + sum(1 for _ in c.only_engine + c.only_raw)
            if o.repaired:
                tally = {w: sum(1 for d in o.decisions if d.get("wrong_side") == w) for w in ("raw", "engine", "neither", "unclear", "unverifiable", "unverified")}
                rounds = f" in {o.rounds} rounds" if o.rounds > 1 else " once"
                notes.append(f"Cross-check found {n} differences; RAW repaired{rounds} and judged {len(o.decisions)}: RAW wrong "
                             f"{tally['raw']}, engine wrong {tally['engine']}, neither {tally['neither']}, unclear {tally['unclear']}, "
                             f"source unreadable {tally['unverifiable']}, engine-side unverified {tally['unverified']}.")
                if tally["unverified"]:
                    notes.append(f"{tally['unverified']} differences rest on engine values with no calculator behind them "
                                 "(unverified, engine-side): they were flagged and did not drive any change to the files.")
                if o.unjudged:
                    notes.append(f"{len(o.unjudged)} differences have NO verdict: " + " | ".join(t[:120] for t in o.unjudged[:6])
                                 + (f" and {len(o.unjudged) - 6} more" if len(o.unjudged) > 6 else "") + ".")
                if o.restored:
                    notes.append("The repair made the deliverables worse, so the files from before the repair were restored.")
                if o.after is not None and not o.after.agree:
                    left = [d.line() for d in o.after.diffs][:5]
                    notes.append(f"After the repair the two answers still differ on {len(o.after.diffs) + o.after.unmatched_results}"
                                 " items" + (": " + " | ".join(left) if left else "") + ".")
            else:
                notes.append(f"Cross-check found {n} differences and they were NOT repaired"
                             + (f" ({o.repair_error})" if o.repair_error else "") + ".")
    if o.comparison is not None and o.comparison.settled:
        notes.append(f"{len(o.comparison.settled)} differences were settled by code from the files themselves: "
                     + " | ".join(t[:160] for t in o.comparison.settled[:4]))
    if o.guarded:
        notes.append(f"The repair guard put back {len(o.guarded)} edits that no verdict approved: "
                     + " | ".join(t[:120] for t in o.guarded[:4]) + (f" and {len(o.guarded) - 4} more" if len(o.guarded) > 4 else ""))
    if o.register_rows:
        notes.append("Registers as re-read from the delivered files: " + "; ".join(o.register_rows[:6])
                     + ". Any other row count in this message is not what the files hold.")
    if o.uncovered:
        notes.append(f"{len(o.uncovered)} requirement sentences of the task had no item in the planner's register; code added them.")
    if o.open_issues:
        notes.append("Open findings from the harness's own checks: " + "; ".join(o.open_issues[:8]))
    if o.unverified:
        notes.append("Unverified (no calculator or verifier behind them): " + ", ".join(o.unverified[:12])
                     + (f" and {len(o.unverified) - 12} more" if len(o.unverified) > 12 else ""))
    return "\n\n".join(lines + notes)


# ------------------------------------------------------------------ the run
def solve_blocking(remote: Remote, cfg: Config, client: LLMClient, root: Path) -> str:
    root = Path(root)
    state = root / ".ple"
    state.mkdir(parents=True, exist_ok=True)
    instruction = remote.instruction
    log = remote.log
    mode = pipeline_mode(log)
    tally, out = Tally(), Outcome(mode=mode)
    trace = _make_trace(remote) if os.environ.get("DEBUG_TRACE") == "1" else None   # debugging only
    if trace and hasattr(client, "log_hook"):
        client.log_hook = remote.log

    plan_tools = RemoteToolbox(remote, None, read_only=True, engines=False)   # the planner only reads
    engine_tools = RemoteToolbox(remote, None, read_only=True)                # engines on, nothing written
    raw_tools = RemoteToolbox(remote, None, engines=False)                    # writes files, has no calculators
    repair_tools = RemoteToolbox(remote, None)                                # the one repair call: writes files AND has the calculators
    env_note = f"ENVIRONMENT\nbash starts in {remote.workdir}."
    modules = probe_modules(remote)
    if modules:
        env_note += "\n" + modules
    helpers = push_helpers(remote)
    if helpers:
        env_note += "\n" + helpers
    audit_note = push_register_audit(remote)
    push_allowed_values(remote)
    if audit_note:
        env_note += "\n" + audit_note
    engines_note = push_engines(remote)             # the engine division may script with them; RAW only when it is the sole worker
    engine_env = env_note + ("\n" + engines_note if engines_note else "")
    raw_env = engine_env if mode != "full" else env_note

    def usable_left() -> float | None:
        left = remote.time_left()
        return None if left is None else left - WRAP_UP_MARGIN_SEC

    # ---- plan
    plan: Plan | None = None
    if mode != "alone":
        plan = plan_with_retries(client, plan_tools, instruction, cfg.effort_for("extract"), tally=tally, log=log,
                                 time_left=budgeted(usable_left, PLAN_SHARE), trace=trace)
        out.plan_ok = plan is not None
        if plan is None:
            log("Planner failed after all attempts: doing the task in one step without a plan")
    if plan is None:
        plan = single_step_plan(instruction)
    planned = snap_deliverables(plan.deliverables, instruction)
    planned += [p for p in stated_outputs(instruction) if p not in planned]
    moves: dict[str, list[str]] = {}
    if planned:
        deliverables, moves = resolve_deliverables(remote, planned)
        if moves:
            log("deliverable paths moved onto the task folder: " + "; ".join(f"{w} -> {d}" for d, ws in moves.items() for w in ws))
        plan.deliverables = list(deliverables)         # the brief the model reads must name the paths that are graded
    else:
        deliverables = fallback_deliverables(remote, instruction)
    files, _dirs = split_deliverables(remote, deliverables)
    rels = [Mirror.local_rel(d) for d in files]
    out.uncovered = list(plan.uncovered)
    brief = plan.brief() if out.plan_ok and mode != "alone" else ""
    steps = plan.work_steps()          # each step with the register items assigned to it
    debug_dump(log, "plan register", "\n".join(i.text() for i in plan.register))
    mirror = Mirror(remote, root)
    input_names = list_input_names(remote) - {Path(r).name.lower() for r in rels}   # before RAW writes anything

    # ---- engine division (first; RAW never sees its work while solving)
    items, scripts = [], {}
    if mode == "full":
        engine_left = budgeted(usable_left, ENGINE_SHARE)
        out.engine = run_division("engine division", client, engine_tools, ENGINE_STEP_SYSTEM, instruction, brief, steps,
                                  cfg.effort_for("design"), tally=tally, time_left=engine_left, trace=trace, log=log,
                                  extra_for_step=lambda step: engine_env)
        if out.engine.usable and out.engine.stop == "done":
            try:
                items = run_checklist(client, engine_tools, instruction, brief, out.engine.inputs, out.engine.results,
                                      cfg.effort_for("extract"), tally=tally, time_left=engine_left, trace=trace)
                scripts = write_verifiers(items, state)
            except (LLMError, ValueError) as e:
                log(f"engine division: no checklist: {e}"[:300])

    # ---- RAW division (second, blind)
    def after_step() -> None:
        mirror.pull(files)
        remote.set_final("Work in progress. Deliverables: " + ", ".join(deliverables))

    def failures_for(step: str) -> str:
        found = retrieve(step)
        return raw_env + ("\n\nKNOWN FAILURE MODES FOR THIS STEP\n" + render_failures(found) if found else "")

    def safety_net() -> None:
        relocate_strays(remote, moves, baseline, log)
        try:
            for msg in ensure_archives(remote, deliverables, instruction):
                log("safety net: " + msg)
        except remote.fatal:
            raise
        except Exception as e:
            log(f"safety net failed: {e}"[:300])
        mirror.pull(files)

    baseline = file_hashes(remote, deliverables)          # files that exist before any work: stubs the task ships

    out.raw = run_division("RAW division", client, raw_tools, RAW_STEP_SYSTEM, instruction, brief, steps,
                           cfg.effort_for("design"), tally=tally, time_left=budgeted(usable_left, RAW_SHARE), trace=trace,
                           log=log, extra_for_step=failures_for, after_step=after_step)
    mirror.pull(files)
    previous = ""
    for k in range(RESCUE_ROUNDS):                        # a model that gave up step by step still has to leave the files
        relocate_strays(remote, moves, baseline, log)
        try:
            missing = missing_files(remote, deliverables, baseline)
        except remote.fatal:
            raise
        except Exception:
            break
        left = usable_left()
        if not missing or (left is not None and left < STOP_MARGIN_SEC + 120):
            break
        log(f"rescue round {k + 1}: {len(missing)} required file(s) still missing")
        user = f"TASK\n\n{instruction}\n\n" + (f"BRIEF\n\n{brief}\n\n" if brief else "") + rescue_message(missing, previous, tuple(baseline))
        try:
            res = run_step(client, raw_tools, RESCUE_SYSTEM, user, cfg.effort_for("design"), max_turns=40,
                           time_left=usable_left, trace=trace)
            tally.add(res)
            previous = res.text or ""
        except remote.fatal:
            raise
        except LLMError as e:
            log(f"rescue round {k + 1} stopped: {e}"[:300])
            break
        mirror.pull(files)
    safety_net()

    # ---- compare, grade, repair
    _reg_cache: dict = {}

    def register_extra() -> list:
        key = tuple((r, (root / r).stat().st_size, int((root / r).stat().st_mtime)) for r in rels if (root / r).exists())
        if _reg_cache.get("key") != key:                              # the audit walks the data room: only when a file changed
            _reg_cache["key"] = key
            _reg_cache["issues"], _reg_cache["summary"] = register_report(remote, files, log=log)
            _reg_cache["issues"] = _reg_cache["issues"] + allowed_issues(remote, files, log=log)
        return _reg_cache["issues"]

    critic = Critic(root, instruction, rels, inputs=input_names, extra=register_extra, log=log)
    raw_grade: SideGrade | None = None
    if mode == "full":
        usable_engine = out.engine is not None and out.engine.usable
        if usable_engine:
            out.comparison = compare_tables(out.engine.inputs, out.engine.results, out.raw.inputs, out.raw.results)
            settle_file_facts(out.comparison, root, rels)
            drop_file_metadata(out.comparison)
            log_input_mismatches(out.comparison, state, log)
        raw_grade = grade_side("raw", items=items, scripts=scripts, inputs=out.raw.inputs, results=out.raw.results,
                               root=root, state=state, timeout=cfg.verifier_timeout, read_source=remote.read, critic=critic)
        engine_grade = (grade_side("engine", items=items, scripts=scripts, inputs=out.engine.inputs,
                                   results=out.engine.results, root=empty_root(), state=state,
                                   timeout=cfg.verifier_timeout, read_source=remote.read) if usable_engine else None)
        log_findings(log, "before repair", raw_grade.issues)
        mark_unsupported(raw_grade, out.raw.results, out.engine.results if out.engine else [], out.comparison)
        debug_dump(log, "comparison (before repair)", out.comparison.render(numbered=True) if out.comparison else "")
        if out.engine:      # which values are a real library gap, as opposed to lookups, counts and judgements
            debug_dump(log, "engine basis kinds", str(basis_report(out.engine.results)))
        rounds = max(1, int(os.environ.get("PLE_REPAIR_ROUNDS", "2")))     # a second round only while it still makes progress
        cur_cmp, prev_open = out.comparison, None
        for rnd in range(1, rounds + 1):
            blocking = raw_grade.blocking()
            n_open = len(blocking) + (len(cur_cmp.items()) if cur_cmp is not None else 0) + (len(out.unjudged) if rnd > 1 else 0)
            if n_open == 0 or (prev_open is not None and n_open >= prev_open):
                break                                                   # nothing left, or the last round did not help
            left = usable_left()
            if out.raw.stop != "done" or not (left is None or left > STOP_MARGIN_SEC + 120):
                if rnd == 1:
                    out.repair_error = "not enough time left" if out.raw.stop == "done" else f"RAW stopped early ({out.raw.stop})"
                break
            prev_open = n_open
            new_grade = _repair(remote, client, repair_tools, cfg, instruction, brief, deliverables, files, rels, mirror,
                                root, state, out, items, scripts, raw_grade, engine_grade, tally, trace, log, usable_left,
                                cmp=cur_cmp, round_no=rnd, input_names=input_names, extra=register_extra)
            if new_grade is None:
                break
            progressed = len(new_grade.blocking()) < len(blocking)      # a second round only if blocking findings strictly fell
            raw_grade, cur_cmp = new_grade, out.after
            if not progressed:
                break

    # ---- unsure findings: shown to the model once, never forced
    left = usable_left()
    if os.environ.get("PLE_ADVICE", "1") != "0" and out.raw.stop == "done" and (left is None or left > STOP_MARGIN_SEC + 120):
        mirror.pull(files)
        found = critic.review()
        message = advice_message(found + equilibrium_issues(out.raw.results, root, rels))
        if message:
            log(f"advice: {message.count(chr(10))} lines shown to the model once")
            snapshot(root, rels, state / "pre_advice")
            try:
                tally.add(run_step(client, repair_tools, ADVICE_SYSTEM, f"TASK\n\n{instruction}\n\n{message}",
                                   cfg.effort_for("design"), max_turns=15, time_left=budgeted(usable_left, 0.5), trace=trace))
            except LLMError as e:
                log(f"advice turn stopped: {e}"[:300])
            mirror.pull(files)
            if len(Critic.blocking(critic.review())) > len(Critic.blocking(found)):
                restore(root, rels, state / "pre_advice")
                mirror.push(files)
                log("advice turn made the files worse: restored")

    # ---- final deterministic review of what is delivered
    safety_net()
    mirror.pull(files)
    final_issues = critic.review() + equilibrium_issues(out.raw.results, root, rels, log=log)
    log_findings(log, "final", final_issues)
    out.open_issues = [i.line()[:500] for i in Critic.blocking(final_issues)]
    out.register_rows = list(_reg_cache.get("summary") or [])
    if raw_grade is not None:
        out.unverified = unverified_quantities(out.raw.results, out.engine.results if out.engine else [],
                                               out.comparison, raw_grade)
    log(f"tokens {tally.tokens}, cost {tally.cost:.3f}; engine {out.engine.steps_done if out.engine else '-'} steps, "
        f"RAW {out.raw.steps_done}/{len(steps)} steps")
    summary = out.raw.notes[-1] if out.raw.notes else ""
    return compose_final(summary, deliverables, out)


def _repair(remote, client, tools, cfg, instruction, brief, deliverables, files, rels, mirror, root, state, out: Outcome,
            items, scripts, raw_grade: SideGrade, engine_grade: SideGrade | None, tally: Tally, trace, log,
            usable_left, cmp: Comparison | None = None, round_no: int = 1,
            input_names: set[str] | None = None, extra=None) -> SideGrade | None:
    """RAW sees the engine's answer and the grading of both, then repairs (one round; the caller bounds the rounds). Files from before it are kept in case it
    makes things worse. Returns RAW's grade after the repair (None when nothing changed), so the final message is not stale."""
    eng = out.engine if out.engine is not None and out.engine.usable else None
    cmp_text = cmp.render(numbered=True) if cmp else "The engine division produced no usable answer: nothing to compare."
    grading = "\n".join(g.render() for g in (engine_grade, raw_grade) if g is not None)
    def judged(rows):                       # file counts and sizes are not for the judge
        return [r for r in rows if not is_file_metadata(r)]

    user = repair_message(instruction, brief, deliverables, judged(out.raw.inputs), judged(out.raw.results),
                          judged(eng.inputs) if eng else [], judged(eng.results) if eng else [], cmp_text, grading,
                          input_diff_excerpts(cmp, remote.read))
    before = len(raw_grade.blocking())
    snapshot(root, rels, state / f"pre_repair{round_no}")
    try:
        rep: Repair = run_repair(client, tools, user, cfg.effort_for("design"), tally=tally,
                                 time_left=budgeted(usable_left, 1.0), trace=trace)
    except (LLMError, ValueError) as e:
        out.repair_error = f"the repair failed: {str(e)[:120]}"
        log(f"repair failed: {e}"[:300])
        mirror.pull(files)
        return None
    mirror.pull(files)
    out.repaired, out.rounds = True, round_no
    items_now = cmp.items() if cmp is not None else []
    decisions, unjudged = complete_decisions(client, items_now, rep.decisions, user, cfg.effort_for("extract"), tally, log)
    decisions = apply_unverified_policy(items_now, decisions)       # an unverified engine value never drives a repair
    seen = {d.get("quantity") for d in decisions}
    out.decisions = [d for d in out.decisions if d.get("quantity") not in seen] + decisions   # a later round overrides an earlier one
    out.unjudged = [it["text"] for it in unjudged]
    debug_dump(log, f"repair round {round_no}", "decisions:\n" + "\n".join(json.dumps(d, default=str) for d in decisions)
               + "\nunjudged:\n" + "\n".join(out.unjudged))
    # the repaired answer is judged by the same code, verifiers included; if it is worse, the earlier files come back
    def with_metadata(new, old):            # rows the judge never saw stay in the table
        return merge_rows([r for r in old if is_file_metadata(r)], new) if new else old

    rin, rres = with_metadata(rep.inputs, out.raw.inputs), with_metadata(rep.results, out.raw.results)
    # RAW may only change what a verdict approves: numbers that no "raw" verdict covers go back to what they were
    ap = build_approval(decisions, out.raw.inputs + out.raw.results, rin + rres, raw_grade.blocking())
    rtol = cmp.rtol_results if cmp is not None else RTOL_RESULTS
    undone = guard_files(root, rels, state / f"pre_repair{round_no}", ap, rtol)
    if undone.reverted:
        mirror.push(files)
    rin, m_in = guard_rows(out.raw.inputs, rin, ap, rtol)
    rres, m_res = guard_rows(out.raw.results, rres, ap, rtol)
    out.guarded += undone.messages + m_in + m_res
    if undone.messages or m_in or m_res:
        log(f"repair guard: {len(undone.messages) + len(m_in) + len(m_res)} edits put back"[:300])
    after = grade_side("raw", items=items, scripts=scripts, inputs=rin, results=rres, root=root, state=state,
                       timeout=cfg.verifier_timeout, read_source=remote.read,
                       critic=Critic(root, instruction, rels, inputs=input_names, extra=extra))
    if len(after.blocking()) > before:
        restore(root, rels, state / f"pre_repair{round_no}")
        mirror.push(files)
        out.restored = True
        return None
    out.raw.inputs, out.raw.results = rin, rres
    if eng is not None:
        out.after = compare_tables(eng.inputs, eng.results, out.raw.inputs, out.raw.results)
        settle_file_facts(out.after, root, rels)
        drop_file_metadata(out.after)
    mark_unsupported(after, out.raw.results, eng.results if eng else [], out.after)
    return after
