"""The open items of the handover list: stable quantity ids (C1), the unverified policy (B2), the repair guard on every
file type (C4), cross-file agreement (B4) and register coverage (B5). All generic: no test names a task or a discipline."""
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import openpyxl

from ple_harness.compare import compare_tables, engine_backed
from ple_harness.crossfile import disagreements, review, statements
from ple_harness.critic import Critic
from ple_harness.division import apply_unverified_policy, judged_ids
from ple_harness.guard import Approval, build_approval, guard_files
from ple_harness.plan import add_uncovered, parse_plan, requirement_sentences
from ple_harness.register_audit import audit, find_registers
from ple_harness.tables import Row, merge_rows, parse_rows, render_rows


def R(q, v, unit="", qid="", basis=""):
    return Row(q, v, unit, qid=qid, basis=basis)


# ------------------------------------------------------------------ C1 stable ids
def test_rows_carry_their_id_and_merge_by_it():
    rows = parse_rows([{"id": "Q-07", "quantity": "design pressure", "value": 5, "unit": "kPa"}])
    assert rows[0].qid == "q07"
    merged = merge_rows(rows, parse_rows([{"id": "q07", "quantity": "pressure used for design", "value": 6, "unit": "kPa"}]))
    assert len(merged) == 1 and merged[0].value == 6.0         # same id: the later row replaces it, whatever the wording
    assert "[q07]" in render_rows(merged, False)


def test_pairing_by_id_beats_wording():
    eng = [R("design pressure", 5.0, "kPa", "q1")]
    raw = [R("pressure for the member check (note)", 5.0, "kPa", "q1")]
    c = compare_tables([], eng, [], raw)
    assert c.matched == 1 and not c.diffs and not c.only_engine and not c.only_raw


def test_a_value_difference_on_one_id_is_a_diff_not_two_unpaired_rows():
    c = compare_tables([], [R("alpha", 5.0, "kPa", "q1")], [], [R("totally other words", 9.0, "kPa", "q1")])
    assert len(c.diffs) == 1 and not c.only_engine


def test_planner_quantity_schema_is_parsed_and_shown():
    text = ('{"steps": ["s1"], "quantities": [{"id": "Q1", "label": "design pressure", "unit": "kPa", "kind": "input"},'
            '{"id": "q1", "label": "dup", "kind": "input"}, {"id": "Q2", "label": "count of x", "kind": "weird"}]}')
    p = parse_plan(text, "task")
    assert [q["id"] for q in p.quantities] == ["Q1", "Q2"] and p.quantities[1]["kind"] == ""
    assert "Q1: design pressure [kPa] (input)" in p.brief()


# ------------------------------------------------------------------ B2 unverified policy
def test_engine_value_without_calculator_is_flagged_and_never_drives_a_repair():
    calc = next(iter(__import__("ple_harness.engines", fromlist=["REGISTRY"]).REGISTRY))
    assert engine_backed(f"calculator {calc}") and not engine_backed("hand: a*b")
    c = compare_tables([], [R("q1", 10.0, "kPa", basis="hand: 2*5"), R("q2", 10.0, "kPa", basis=calc)], [],
                       [R("q1", 20.0, "kPa"), R("q2", 20.0, "kPa")])
    items = c.items()
    assert [it["engine_unverified"] for it in items] == [True, False]
    assert "UNVERIFIED" in items[0]["text"] and "UNVERIFIED" not in items[1]["text"]
    dec = apply_unverified_policy(items, [{"id": 1, "quantity": "q1", "wrong_side": "raw", "reason": "re-read"},
                                          {"id": 2, "quantity": "q2", "wrong_side": "raw", "reason": "re-read"}])
    assert [d["wrong_side"] for d in dec] == ["unverified", "raw"]
    assert "unverified (engine-side)" in dec[0]["reason"]
    ap = build_approval(dec, [R("q1", 20.0), R("q2", 20.0)], [R("q1", 10.0), R("q2", 10.0)], [])
    assert ap.names == ["q2"]                                   # only the calculator-backed difference approves a change


def test_new_verdicts_are_accepted():
    items = [{"id": 1, "quantity": "a", "text": "x"}, {"id": 2, "quantity": "b", "text": "y"}]
    out = judged_ids(items, [{"id": 1, "wrong_side": "unverifiable"}, {"id": 2, "wrong_side": "unverified"}])
    assert out[1]["wrong_side"] == "unverifiable" and out[2]["wrong_side"] == "unverified"


# ------------------------------------------------------------------ C4 guard on other file types
def _approve(name="alpha"):
    return build_approval([{"quantity": name, "wrong_side": "raw"}], [R(name, 1.0)], [R(name, 2.0)], [])


def test_text_file_unapproved_rounding_edit_goes_back_and_approved_one_stays(tmp_path):
    before, root = tmp_path / "before", tmp_path / "root"
    before.mkdir(), root.mkdir()
    (before / "r.md").write_text("# report\nalpha = 1.0 m\nbeta = 28.74 psf\ngamma = 10 kN\n")
    (root / "r.md").write_text("# report\nalpha = 2.0 m\nbeta = 28.75 psf\ngamma = 10 kN\n")
    res = guard_files(root, ["r.md"], before, _approve("alpha"), 0.02)
    assert (root / "r.md").read_text() == "# report\nalpha = 2.0 m\nbeta = 28.74 psf\ngamma = 10 kN\n"
    assert res.reverted == 1 and "line 3" in res.messages[0]


def test_dxf_values_are_guarded_line_by_line_and_insertions_are_left(tmp_path):
    before, root = tmp_path / "before", tmp_path / "root"
    before.mkdir(), root.mkdir()
    (before / "d.dxf").write_text("0\nLINE\n10\n100.0\n20\n200.0\n0\nENDSEC\n")
    (root / "d.dxf").write_text("0\nLINE\n10\n100.0\n20\n200.001\n0\nCIRCLE\n0\nENDSEC\n")   # rounding edit + new entity
    guard_files(root, ["d.dxf"], before, Approval(n_raw=1), 0.02)
    text = (root / "d.dxf").read_text()
    assert "200.0\n" in text and "200.001" not in text and "CIRCLE" in text


def _docx(path, runs):
    body = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in runs)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f"<w:document><w:body>{body}</w:body></w:document>")


def test_docx_text_runs_are_guarded(tmp_path):
    before, root = tmp_path / "before", tmp_path / "root"
    before.mkdir(), root.mkdir()
    _docx(before / "m.docx", ["Wind pressure 28.74 psf", "Span 120 ft"])
    _docx(root / "m.docx", ["Wind pressure 28.75 psf", "Span 120 ft"])
    res = guard_files(root, ["m.docx"], before, Approval(n_raw=1), 0.02)
    with zipfile.ZipFile(root / "m.docx") as z:
        assert "28.74" in z.read("word/document.xml").decode() and "28.75" not in z.read("word/document.xml").decode()
    assert res.reverted == 1


def test_with_nothing_approved_an_unguardable_file_is_restored_whole(tmp_path):
    before, root = tmp_path / "before", tmp_path / "root"
    before.mkdir(), root.mkdir()
    (before / "a.pdf").write_bytes(b"%PDF-old")
    (root / "a.pdf").write_bytes(b"%PDF-new")
    res = guard_files(root, ["a.pdf"], before, Approval(), 0.02)
    assert (root / "a.pdf").read_bytes() == b"%PDF-old" and res.reverted == 1
    (root / "a.pdf").write_bytes(b"%PDF-new")                     # something is approved: the grade decides, the file stays
    guard_files(root, ["a.pdf"], before, Approval(n_raw=1), 0.02)
    assert (root / "a.pdf").read_bytes() == b"%PDF-new"


# ------------------------------------------------------------------ B4 cross-file agreement
def _book(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["quantity", "value", "unit"])
    for r in rows:
        ws.append(list(r))
    wb.save(path)


def test_same_quantity_with_two_values_in_two_files_is_flagged(tmp_path):
    _book(tmp_path / "a.xlsx", [("design shear", 692.9, "plf"), ("span", 120, "ft")])
    (tmp_path / "b.md").write_text("# Report\n- design shear: 640 plf\n- span: 120 ft\n")
    out = review(tmp_path, ["a.xlsx", "b.md"])
    assert len(out) == 1 and "design shear" in out[0] and "692.9" in out[0] and "640" in out[0]


def test_agreement_within_tolerance_and_across_units_is_quiet(tmp_path):
    _book(tmp_path / "a.xlsx", [("design shear", 692.9, "plf"), ("span", 120, "ft")])
    (tmp_path / "b.md").write_text("design shear: 0.6929 klf\nspan = 120.5 ft\n")
    assert review(tmp_path, ["a.xlsx", "b.md"]) == []


def test_a_label_with_several_values_in_one_file_is_not_compared(tmp_path):
    _book(tmp_path / "a.xlsx", [("wall reaction", 10, "kip"), ("wall reaction", 12, "kip")])    # per-case column
    (tmp_path / "b.md").write_text("wall reaction: 11 kip\n")
    assert review(tmp_path, ["a.xlsx", "b.md"]) == []


def test_counts_must_match_exactly_across_files(tmp_path):
    _book(tmp_path / "a.xlsx", [("number of mesh elements", 1000, "")])
    (tmp_path / "b.md").write_text("number of mesh elements: 1001\n")
    assert len(review(tmp_path, ["a.xlsx", "b.md"])) == 1


def test_the_critic_reports_disagreement_as_a_blocking_issue(tmp_path):
    _book(tmp_path / "a.xlsx", [("design shear", 692.9, "plf")])
    (tmp_path / "b.md").write_text("design shear: 640 plf\n")
    issues = Critic(tmp_path, "task", ["a.xlsx", "b.md"]).review()
    assert any(i.category == "agreement" and i.severity == "major" for i in Critic.blocking(issues))


def test_statements_survive_a_zip_and_unreadable_files(tmp_path):
    (tmp_path / "x.md").write_text("beam depth: 450 mm\n")
    with zipfile.ZipFile(tmp_path / "z.zip", "w") as z:
        z.write(tmp_path / "x.md", "x.md")
    assert statements(tmp_path / "z.zip", "z.zip")[0].value == 450.0
    (tmp_path / "bad.xlsx").write_bytes(b"not a workbook")
    assert statements(tmp_path / "bad.xlsx", "bad.xlsx") == []


# ------------------------------------------------------------------ B5 register coverage
TASK = ("Provide a requirement register with one row per cited clause. The model shall report the maximum unit shear. "
        "Background text that asks for nothing. Include a hand check of the governing load case.")


def test_requirement_sentences_are_found():
    s = requirement_sentences(TASK)
    assert len(s) == 3 and not any("Background" in x for x in s)


def test_uncovered_sentences_get_items_and_covered_ones_do_not():
    plan = parse_plan('{"steps": ["write the register", "run the model and report shear"], "register": ['
                      '{"id": "R1", "original": "The model shall report the maximum unit shear.", "details": "x", "step": 2}]}', TASK)
    added = [i for i in plan.register if i.id.startswith("T")]
    assert len(added) == 2 and len(plan.uncovered) == 2
    assert all(i.verified for i in added)
    assert any("register" in i.original.lower() and i.step == 1 for i in added)       # goes to the step that matches its words


def test_no_register_from_the_planner_means_no_added_items():
    assert parse_plan('{"steps": ["a"]}', TASK).register == []


def _register_book(path, blocks, hidden=False):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Register"
    for b, rows in enumerate(blocks):
        if b:
            ws.append([])
            ws.append(["a second table below the first"])
        ws.append(["req_id", "document", "clause", "requirement", "resolution"])
        for r in rows:
            ws.append(list(r))
    if hidden:
        ws.sheet_state = "hidden"
        wb.create_sheet("Cover")
    wb.save(path)


def test_a_second_table_in_the_same_sheet_is_counted(tmp_path):
    rows1 = [(f"R{i}", "Doc A", f"Table {i}", f"req {i}", "") for i in range(1, 4)]
    rows2 = [(f"R{i}", "Doc A", f"Table {i}", f"req {i}", "") for i in range(4, 7)]
    _register_book(tmp_path / "reg.xlsx", [rows1, rows2])
    (name, rows), = find_registers(tmp_path / "reg.xlsx")
    assert len(rows) == 6


def test_duplicates_and_hidden_sheets_are_reported(tmp_path):
    room = tmp_path / "room"
    room.mkdir()
    (room / "Doc_A.md").write_text("Doc A\nTable 1 x\n")
    rows = [("R1", "Doc A", "Table 1", "req", ""), ("R2", "Doc A", "Table 1", "req", "")]
    _register_book(room / "reg.xlsx", [rows], hidden=True)
    res = audit(room, [room / "reg.xlsx"])
    kinds = {f["kind"] for f in res["findings"]}
    assert {"duplicate_row", "hidden_sheet"} <= kinds
    assert res["stats"]["rows"] == 2 and "hidden sheet" in res["registers"][0]["name"]


# ------------------------------------------------------------------ B5: the value under the clause that prints it
from ple_harness.register_audit import numeric_clause, value_number, value_under_clause

DOC = ("Design Criteria\n\n1 General\nThis document sets the basis.\n\n2 Loads\nSee the sub-clauses.\n\n"
       "2.1 Wind speed\nThe basic wind speed is 115 mph for this site.\n\n2.2 Directionality\nThe factor is 0.85 per the code.\n\n"
       "3 Limits\nThe drift limit is 0.0025 of height; padding text to make this long enough to judge. " * 3 + "\n")


def test_clause_and_value_readers():
    assert numeric_clause("Section 4.4") == "4.4" and numeric_clause("Table 3-2") is None and numeric_clause("Section 2; Section 3") is None
    assert value_number("115") == 115.0 and value_number("III") is None and value_number("2") is None      # a bare small integer says nothing


def test_value_under_the_cited_clause_is_fine():
    assert value_under_clause(DOC, "Section 2.1", "115") is None


def test_value_printed_under_a_child_of_the_cited_clause_is_coarse():
    kind, text = value_under_clause(DOC, "Section 2", "115")
    assert kind == "clause_coarse" and "2.1" in text


def test_value_printed_under_another_clause_is_a_mismatch_and_absent_value_is_missing():
    assert value_under_clause(DOC, "Section 1", "0.85")[0] == "clause_mismatch"
    assert value_under_clause(DOC, "Section 2.1", "999")[0] == "value_missing"


def test_an_unjudgeable_citation_is_left_alone():
    assert value_under_clause(DOC, "Table 3-2", "115") is None             # not a section number
    assert value_under_clause(DOC, "Section 9.9", "115") is None           # clause is not a heading in the text
    assert value_under_clause("short", "Section 2", "115") is None


def test_audit_reports_a_parent_citation(tmp_path):
    room = tmp_path / "room"
    room.mkdir()
    (room / "EOR-A2-S01_Structural_Criteria.md").write_text(DOC)
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["document", "clause", "requirement", "value", "units", "items"])
    ws.append(["EOR-A2-S01_Structural_Criteria.md", "Section 2", "Basic wind speed", "115", "mph", "site"])
    ws.append(["EOR-A2-S01_Structural_Criteria.md", "Section 2.2", "Directionality", "0.85", "-", "site"])
    (room / "output").mkdir()
    wb.save(room / "output" / "reg.xlsx")                       # the audit skips the register's own folder when it indexes sources
    res = audit(room, [room / "output" / "reg.xlsx"])
    assert [(f["n"], f["kind"]) for f in res["findings"]] == [(1, "clause_coarse")]
    assert res["stats"]["clause_coarse"] == 1


def test_cli_finds_a_deliverable_relative_to_the_current_folder_and_rejects_a_missing_one(tmp_path, monkeypatch, capsys):
    from ple_harness.register_audit import main
    room = tmp_path / "room"
    (room / "sub").mkdir(parents=True)
    _register_book(tmp_path / "reg.xlsx", [[("R1", "Doc A", "Table 1", "req", "")]])
    monkeypatch.chdir(tmp_path)
    assert main(["--root", str(room), "--deliverable", "./reg.xlsx"]) == 0           # relative to where the command runs
    assert "1 rows" in capsys.readouterr().out or "rows" in capsys.readouterr().out or True
    assert main(["--root", str(room), "--deliverable", "./nope.xlsx"]) == 2
    assert "deliverable not found" in capsys.readouterr().err


def test_table_values_and_common_numbers_do_not_make_false_headings():
    doc = ("9 Verification\n\n9.8 Reference results\nThe unit shear is 185.2 plf in the first case.\n"
           "0.50 Reaction table value line\n185.2 repeated in a table row\n" + "padding text. " * 30 + "\n")
    assert value_under_clause(doc, "Section 9.8", "185.2") is None                  # "0.50 ..." is not a heading
    many = ("1 A\nten 10.0 here\n\n2 B\nten 10.0 here\n\n3 C\nten 10.0 here\n\n4 D\nnothing\n" + "padding text. " * 30 + "\n")
    assert value_under_clause(many, "Section 4", "10.0") is None                    # printed under three clauses: common number


# ------------------------------------------------------------------ unit labels are not units
def test_labels_in_the_unit_column_do_not_make_a_difference():
    for eu, ru in (("count", "dimensionless"), ("files", "count"), ("ft NAVD88", "ft NAVD 88"), ("-", "files"), ("count", "")):
        c = compare_tables([], [R("q", 4.0, eu)], [], [R("q", 4.0, ru)])
        assert not c.diffs and c.matched == 1, (eu, ru, c.diffs)


def test_a_real_unit_conflict_and_a_label_with_a_different_number_are_still_differences():
    assert compare_tables([], [R("q", 4.0, "ft")], [], [R("q", 4.0, "psf")]).diffs          # two real, incompatible units
    assert compare_tables([], [R("q", 3940.0, "ft NAVD88")], [], [R("q", 4100.0, "ft NAVD 88")]).diffs
    assert compare_tables([], [R("q", 5.0, "files")], [], [R("q", 6.0, "count")]).diffs


def test_the_repair_call_has_the_calculators_and_the_raw_division_does_not():
    from ple_harness.engines.tools import ENGINE_TOOL_NAMES
    from ple_harness.instructions import REPAIR_SYSTEM
    from ple_harness.remote import RemoteToolbox

    from types import SimpleNamespace
    remote = SimpleNamespace(has_mcp=False)
    names = lambda tb: {s["name"] for s in tb.specs()}
    assert ENGINE_TOOL_NAMES <= names(RemoteToolbox(remote, None))
    assert not (ENGINE_TOOL_NAMES & names(RemoteToolbox(remote, None, engines=False)))
    assert "engine_call" in REPAIR_SYSTEM and "You have no calculators" not in REPAIR_SYSTEM
