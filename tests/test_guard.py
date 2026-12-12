"""The repair guard puts back numbers no verdict approves; counts of things in files are counted by code."""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from ple_harness.compare import compare_tables
from ple_harness.entry import Outcome, compose_final
from ple_harness.guard import (Approval, build_approval, dxf_entity_count, file_fact, guard_files, guard_rows,
                               settle_file_facts, xlsx_cells)
from ple_harness.tables import Row, parse_rows


def schedule(path: Path, qh=28.74, shear=692.9, extra=False):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Loads"
    ws.append(["quantity", "value", "unit"])
    ws.append(["velocity pressure qh", qh, "psf"])
    ws.append(["unit shear", shear, "plf"])
    ws.append(["building length", 120.0, "ft"])
    if extra:
        ws.append(["new check row", 1.5, "-"])
    wb.save(path)


@pytest.fixture
def pair(tmp_path):
    """before/ and root/ copies of the same workbook."""
    before, root = tmp_path / "pre", tmp_path / "root"
    for d in (before, root):
        d.mkdir()
        schedule(d / "sched.xlsx")
    return before, root


def cell(root, ref):
    from openpyxl import load_workbook
    return load_workbook(root / "sched.xlsx")["Loads"][ref].value


# ------------------------------------------------------------------ the repair guard on files
def test_with_no_raw_verdict_every_overwritten_number_is_put_back(pair):
    before, root = pair
    schedule(root / "sched.xlsx", qh=28.75, shear=800.0, extra=True)       # a rounding edit, a big edit, and a new row
    res = guard_files(root, ["sched.xlsx"], before, Approval(), 0.02)
    assert res.reverted == 2
    assert cell(root, "B2") == 28.74 and cell(root, "B3") == 692.9
    assert cell(root, "B5") == 1.5                                        # new rows are never touched
    assert all("no verdict approves" in m for m in res.messages)


def test_a_raw_verdict_approves_its_own_quantity_by_value_and_by_label(pair):
    before, root = pair
    schedule(root / "sched.xlsx", qh=29.9, shear=800.0)
    ap = build_approval([{"id": 1, "quantity": "velocity pressure qh", "wrong_side": "raw"}],
                        [Row("velocity pressure qh", 28.74, "psf")], [Row("velocity pressure qh", 29.9, "psf")], [])
    res = guard_files(root, ["sched.xlsx"], before, ap, 0.02)
    assert cell(root, "B2") == 29.9                                      # approved by the verdict
    assert cell(root, "B3") == 800.0                                     # a real fix may ripple: large edits stay
    assert res.reverted == 0


def test_with_a_raw_verdict_only_within_tolerance_edits_elsewhere_are_put_back(pair):
    before, root = pair
    schedule(root / "sched.xlsx", qh=29.9, shear=693.0)                   # qh approved, shear changed by 0.01 percent
    ap = build_approval([{"id": 1, "quantity": "velocity pressure qh", "wrong_side": "raw"}],
                        [Row("velocity pressure qh", 28.74)], [Row("velocity pressure qh", 29.9)], [])
    guard_files(root, ["sched.xlsx"], before, ap, 0.02)
    assert cell(root, "B2") == 29.9 and cell(root, "B3") == 692.9


def test_a_blocking_finding_that_names_the_row_approves_the_edit(pair):
    before, root = pair
    schedule(root / "sched.xlsx", shear=750.0)
    ap = build_approval([], [], [], ["[blocker/consistency] lateral schedule: the unit shear is wrong"])
    assert guard_files(root, ["sched.xlsx"], before, ap, 0.02).reverted == 0 and cell(root, "B3") == 750.0
    ap2 = build_approval([], [], [], ["[blocker/format] report: title missing"])
    assert guard_files(root, ["sched.xlsx"], before, ap2, 0.02).reverted == 1 and cell(root, "B3") == 692.9


def test_formulas_and_text_replacing_numbers_are_not_overwrites(pair):
    before, root = pair
    from openpyxl import load_workbook
    wb = load_workbook(root / "sched.xlsx")
    wb["Loads"]["B2"] = "=B3/24"
    wb["Loads"]["B4"] = "n/a"
    wb.save(root / "sched.xlsx")
    assert guard_files(root, ["sched.xlsx"], before, Approval(), 0.02).reverted == 0


def test_a_workbook_with_a_chart_is_reported_not_rewritten(pair):
    before, root = pair
    from openpyxl import load_workbook
    from openpyxl.chart import BarChart, Reference
    wb = load_workbook(root / "sched.xlsx")
    ws = wb["Loads"]
    ws["B2"] = 99.0
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=2, min_row=2, max_row=4))
    ws.add_chart(ch, "E2")
    wb.save(root / "sched.xlsx")
    res = guard_files(root, ["sched.xlsx"], before, Approval(), 0.02)
    assert res.reverted == 0 and "NOT undone" in res.messages[0] and cell(root, "B2") == 99.0


def test_labels_and_cells_are_read_from_the_workbook(pair):
    _, root = pair
    assert xlsx_cells(root / "sched.xlsx")[("Loads", "B2")] == 28.74


# ------------------------------------------------------------------ RAW's tables
def test_table_rows_get_the_same_rule():
    old = [Row("qh", 28.74, "psf"), Row("shear", 692.9, "plf"), Row("code", "ASCE 7-22")]
    new = [Row("qh", 28.75, "psf"), Row("shear", 800.0, "plf"), Row("code", "ASCE 7-16"), Row("extra", 3.0)]
    rows, msgs = guard_rows(old, new, Approval(), 0.02)
    assert [r.value for r in rows] == [28.74, 692.9, "ASCE 7-16", 3.0] and len(msgs) == 2
    ap = build_approval([{"quantity": "shear", "wrong_side": "raw"}], old, new, [])
    rows, msgs = guard_rows(old, new, ap, 0.02)
    assert rows[1].value == 800.0 and rows[0].value == 28.74                # shear approved; qh noise put back


# ------------------------------------------------------------------ file facts
def dxf_text(n_lines: int, polyline=False) -> str:
    body = "".join(f"0\nLINE\n8\nWALL\n10\n{i}\n20\n0\n11\n{i + 1}\n21\n0\n" for i in range(n_lines))
    if polyline:
        body += "0\nPOLYLINE\n8\nWALL\n66\n1\n0\nVERTEX\n8\nWALL\n10\n0\n20\n0\n0\nVERTEX\n8\nWALL\n10\n1\n20\n1\n0\nSEQEND\n"
    return "0\nSECTION\n2\nENTITIES\n" + body + "0\nENDSEC\n0\nEOF\n"


def test_dxf_entity_count_matches_a_cad_library():
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for i in range(5):
        msp.add_line((i, 0), (i + 1, 0))
    msp.add_lwpolyline([(0, 0), (1, 1), (2, 0)])
    msp.add_polyline2d([(0, 0), (1, 0), (1, 1)])
    msp.add_circle((0, 0), 1)
    msp.add_text("label")
    blk = doc.blocks.new("TAG")
    blk.add_attdef("ID", (0, 0))
    msp.add_blockref("TAG", (5, 5)).add_auto_attribs({"ID": "A1"})
    import io
    buf = io.StringIO()
    doc.write(buf)
    assert dxf_entity_count(buf.getvalue()) == len(msp)
    assert dxf_entity_count(dxf_text(3, polyline=True)) == 4


def _compare(e, r):
    return compare_tables([], parse_rows(e), [], parse_rows(r))


def test_a_count_difference_is_settled_by_the_file(tmp_path):
    (tmp_path / "plan.dxf").write_text(dxf_text(167))
    cmp = _compare([{"quantity": "DXF entity count", "value": 166}], [{"quantity": "DXF entity count", "value": 167}])
    assert len(cmp.items()) == 1
    settle_file_facts(cmp, tmp_path, ["plan.dxf"])
    assert cmp.items() == [] and cmp.agree and "engine's number is wrong" in cmp.settled[0] and "167" in cmp.settled[0]
    assert "Settled by code" in cmp.render()


def test_when_raw_is_wrong_the_count_is_added_to_the_difference(tmp_path):
    (tmp_path / "plan.dxf").write_text(dxf_text(167))
    cmp = _compare([{"quantity": "DXF entity count", "value": 167}], [{"quantity": "DXF entity count", "value": 150}])
    settle_file_facts(cmp, tmp_path, ["plan.dxf"])
    assert len(cmp.items()) == 1 and "RAW's table is wrong" in cmp.items()[0]["text"] and cmp.settled == []


def test_only_counts_with_one_clear_file_are_taken(tmp_path):
    (tmp_path / "a.dxf").write_text(dxf_text(3))
    (tmp_path / "b.dxf").write_text(dxf_text(4))
    assert file_fact("DXF entity count", tmp_path, ["a.dxf", "b.dxf"]) is None          # two drawings: no guessing
    assert file_fact("entity count in b", tmp_path, ["a.dxf", "b.dxf"])[0] == 4         # the name picks the file
    assert file_fact("velocity pressure", tmp_path, ["a.dxf"]) is None                  # not a count
    assert file_fact("DXF entity count", tmp_path, ["missing.dxf"]) is None
    schedule(tmp_path / "s.xlsx")
    assert file_fact("number of sheets", tmp_path, ["s.xlsx"])[0] == 1


def test_the_final_message_reports_both_guards():
    o = Outcome(mode="full")
    o.guarded = ["sched.xlsx Loads!B2: 28.75 put back to 28.74 (no verdict approves this edit)"]
    cmp = _compare([{"quantity": "DXF entity count", "value": 166}], [{"quantity": "DXF entity count", "value": 167}])
    cmp.settled.append("DXF entity count: engine 166, RAW 167; counted by code: 167")
    o.comparison = cmp
    text = compose_final("done", ["/out/a.xlsx"], o)
    assert "repair guard put back 1 edits" in text and "settled by code from the files themselves" in text


# ------------------------------------------------------------------ wired into the real repair step
def test_repair_step_undoes_overwrites_that_no_verdict_approves(tmp_path, monkeypatch):
    """RAW judges every difference 'neither' (as in the diagnostic run) but still rewrites the schedule: the numbers come back."""
    from types import SimpleNamespace

    from ple_harness import entry
    from ple_harness.division import Repair, Tally
    from ple_harness.grade import SideGrade

    root, state = tmp_path / "root", tmp_path / "state"
    root.mkdir()
    state.mkdir()
    schedule(root / "sched.xlsx")
    raw_in, raw_res = [Row("code edition", "ASCE 7-22")], [Row("velocity pressure qh", 28.74, "psf"), Row("unit shear", 692.9, "plf")]
    out = Outcome(mode="full")
    out.raw = SimpleNamespace(inputs=raw_in, results=raw_res)
    cmp = compare_tables([], parse_rows([{"quantity": "qh", "value": 28.5, "unit": "psf"}]), [], parse_rows([{"quantity": "qh", "value": 28.74, "unit": "psf"}]))

    def fake_repair(*a, **k):                                   # RAW "repairs": rounds one value, overwrites another
        schedule(root / "sched.xlsx", qh=28.75, shear=800.0, extra=True)
        return Repair(raw_in, [Row("velocity pressure qh", 28.75, "psf"), Row("unit shear", 800.0, "plf")],
                      [{"id": 1, "quantity": "qh", "wrong_side": "neither", "reason": "naming"}])

    class FakeMirror:
        pushed = 0
        def pull(self, files): pass
        def push(self, files): FakeMirror.pushed += 1

    monkeypatch.setattr(entry, "run_repair", fake_repair)
    monkeypatch.setattr(entry, "complete_decisions", lambda client, items, decisions, *a, **k: (decisions, []))
    monkeypatch.setattr(entry, "grade_side", lambda *a, **k: SideGrade("raw"))
    monkeypatch.setattr(entry, "Critic", lambda *a, **k: None)
    cfg = SimpleNamespace(effort_for=lambda kind: "low", verifier_timeout=10)
    grade = entry._repair(SimpleNamespace(read=lambda p: b""), None, None, cfg, "task", "", ["/out/sched.xlsx"], ["/out/sched.xlsx"], ["sched.xlsx"],
                          FakeMirror(), root, state, out, [], {}, SideGrade("raw"), None, Tally(), None, lambda m: None, lambda: None,
                          cmp=cmp, round_no=1, input_names=set(), extra=None)
    assert grade is not None
    assert cell(root, "B2") == 28.74 and cell(root, "B3") == 692.9 and cell(root, "B5") == 1.5     # numbers back, new row kept
    assert FakeMirror.pushed == 1
    assert [r.value for r in out.raw.results] == [28.74, 692.9]
    assert len(out.guarded) == 4 and "no verdict approves" in out.guarded[0]
