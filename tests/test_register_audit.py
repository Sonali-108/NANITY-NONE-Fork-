"""The register audit: every cited document must be in the data room, every clause in the document, and a superseded
document may only appear with a resolution that says it was set aside."""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import openpyxl

from ple_harness.register_audit import audit, clause_tokens, doc_ids, render

ROOT = Path(__file__).resolve().parent.parent


def _room(tmp_path):
    (tmp_path / "criteria").mkdir()
    (tmp_path / "owner" / "superseded").mkdir(parents=True)
    (tmp_path / "geotech").mkdir()
    (tmp_path / "criteria" / "UFC_3-220-01_Geotechnical.md").write_text(
        "UFC 3-220-01\nTable 3-2 Factors of safety\nSection 4.2.1 Bearing capacity\nEquation 4-7 settlement\n")
    (tmp_path / "criteria" / "ACI_318-19.md").write_text("ACI 318-19\nTable 19.3.1.1 Exposure categories\n")
    (tmp_path / "owner" / "basis_of_design_rev_B.md").write_text("Basis of Design Rev B\nSection 2 Loads\nSection 5 Frost\n")
    (tmp_path / "owner" / "superseded" / "basis_of_design_rev_A.md").write_text(
        "Basis of Design Rev A\nThis document has been superseded by Rev B.\nSection 2 Loads\n")
    with zipfile.ZipFile(tmp_path / "geotech" / "Geotechnical_Data_Report.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Geotechnical Data Report. Table 5 Laboratory summary</w:t></w:p>")
    return tmp_path


def _register(tmp_path, rows):
    out = tmp_path / "output"
    out.mkdir(exist_ok=True)
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Register"
    ws.append(["req_id", "document", "clause", "requirement", "value", "unit", "kind", "applies_to", "resolution"])
    for i, (doc, clause, res) in enumerate(rows, 1):
        ws.append([f"R{i}", doc, clause, "x", 1, "-", "HARD", "all", res])
    wb.save(out / "constraint_register.xlsx")
    return out / "constraint_register.xlsx"


def test_identifiers_and_clauses_are_read_from_citations():
    assert "ufc322001" in doc_ids("UFC 3-220-01 Geotechnical Engineering")
    assert "aci31819" in doc_ids("ACI 318-19, Chapter 19")
    assert ("table", "3-2") in clause_tokens("Table 3-2")
    assert any(n == "4.2.1" for _, n in clause_tokens("Section 4.2.1, para (b)"))


def test_audit_flags_missing_documents_bad_clauses_and_superseded_documents(tmp_path):
    room = _room(tmp_path)
    reg = _register(room, [
        ("UFC 3-220-01 Geotechnical", "Table 3-2", ""),                                  # clean
        ("ACI 318-19", "Table 19.3.1.1", ""),                                            # clean
        ("Geotechnical Data Report", "Table 5", ""),                                     # clean, inside a docx
        ("ASCE 7-22 Minimum Design Loads", "Section 12.8", ""),                          # not in the data room
        ("UFC 3-220-01", "Table 9-9", ""),                                               # clause does not exist
        ("Basis of Design Rev A", "Section 2", ""),                                      # superseded, used as live
        ("Basis of Design Rev A", "Section 2", "set aside: superseded by Rev B"),        # superseded but set aside: neutral
        ("Basis of Design Rev B", "Section 5", ""),                                      # clean
        ("UFC 3-220-01", "see manual", ""),                                              # no clause number
    ])
    res = audit(room, [reg])
    kinds = sorted((f["n"], f["kind"]) for f in res["findings"])
    assert kinds == [(4, "doc_missing"), (5, "clause_missing"), (6, "superseded_live"), (9, "clause_missing")], kinds
    assert res["stats"]["rows"] == 9 and res["stats"]["verified"] == 5
    text = render(res)
    assert "not in the data room" in text and "superseded" in text


def test_the_register_file_is_never_treated_as_a_source(tmp_path):
    room = _room(tmp_path)
    reg = _register(room, [("constraint register", "Table 1", "")])
    res = audit(room, [reg])
    assert [f["kind"] for f in res["findings"]] == ["doc_missing"]


def test_markdown_and_zip_registers_and_the_command_line(tmp_path):
    room = _room(tmp_path)
    xl = _register(room, [("ACI 318-19", "Table 19.3.1.1", "")])
    md = room / "output" / "register.md"
    md.write_text("| req_id | document | clause | resolution |\n|---|---|---|---|\n| 1 | ACI 318-19 | Table 19.3.1.1 | |\n"
                  "| 2 | ACI 318-14 | Table 19.3.1.1 | |\n")
    z = room / "output" / "submission.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(xl, "constraint_register.xlsx")
    res = audit(room, [md, z])
    assert res["stats"]["registers"] == 2 and res["stats"]["doc_missing"] == 1       # ACI 318-14 is not the revision in the room
    cli = subprocess.run([sys.executable, str(ROOT / "ple_harness" / "register_audit.py"), "--root", str(room), "--json"],
                         capture_output=True, text=True)
    data = json.loads(cli.stdout)
    assert data["stats"]["registers"] >= 2, cli.stderr


def test_a_deliverable_without_a_register_is_reported_as_such(tmp_path):
    room = _room(tmp_path)
    (room / "output").mkdir()
    (room / "output" / "notes.md").write_text("no table here")
    assert "no register table" in render(audit(room, [room / "output" / "notes.md"]))


class _Box:
    """A task container that is just a local folder."""
    fatal = ()

    def __init__(self, workdir):
        self.workdir = str(workdir)

    def exec(self, command, timeout=120):
        r = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout, cwd=self.workdir)
        return r.returncode, r.stdout + r.stderr, False


def test_the_harness_turns_findings_into_critic_issues_and_pushes_the_script(tmp_path):
    from ple_harness.critic import Critic
    from ple_harness.entry import REGISTER_AUDIT_PATH, push_register_audit, register_issues
    room = _room(tmp_path)
    reg = _register(room, [("UFC 3-220-01", "Table 3-2", ""), ("ASCE 7-22", "Section 12.8", ""),
                           ("Basis of Design Rev A", "Section 2", ""), ("UFC 3-220-01", "Table 9-9", "")])
    box = _Box(room)
    written = {}
    box.write = lambda path, data: written.update({path: data})
    assert "ple_register_audit.py" in push_register_audit(box) and REGISTER_AUDIT_PATH in written
    Path(REGISTER_AUDIT_PATH).write_text(written[REGISTER_AUDIT_PATH])
    issues = register_issues(box, [str(reg)])
    assert sorted((i.severity, i.category) for i in issues) == [("major", "citation"), ("major", "citation"), ("minor", "citation")]
    assert any("not among the task's files" in i.problem for i in issues) and all(i.fix for i in issues)
    critic = Critic(room / "output", "write the register", ["constraint_register.xlsx"], extra=lambda: register_issues(box, [str(reg)]))
    assert sum(i.category == "citation" for i in critic.review()) == 3
    boom = Critic(room / "output", "x", ["constraint_register.xlsx"], extra=lambda: 1 / 0)
    boom.review()                                                              # a failing extra reviewer never crashes the review
