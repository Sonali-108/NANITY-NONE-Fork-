"""JSON wall equilibrium, register coverage sweep, allowed values, governing check and cost totals."""
import json
import zipfile

import openpyxl
from openpyxl.worksheet.datavalidation import DataValidation

from ple_harness import allowed_values, arithmetic
from ple_harness.equilibrium import equilibrium_issues
from ple_harness.register_audit import _row_covers, _tokens, mandatory_sentences
from ple_harness.tables import Row


def _zip(path, **members):
    with zipfile.ZipFile(path, "w") as z:
        for name, doc in members.items():
            z.writestr(name.replace("__", "."), json.dumps(doc) if not isinstance(doc, str) else doc)


def test_json_in_a_zip_is_checked_for_wall_shortfall(tmp_path):
    record = {"base_shear_kip": {"x": 100, "y": 100},
              "walls": {"north": {"shear_force_kip": 30}, "south": {"shear_force_kip": 30}},
              "lines": [{"wall": "E", "direction": "N-S", "shear_kip": 60}, {"wall": "W", "direction": "N-S", "shear_kip": 60}]}
    _zip(tmp_path / "s.zip", design_record__json=record)
    [issue] = equilibrium_issues([], tmp_path, ["s.zip"])
    assert "X loading" in issue.problem and "60 kip" in issue.problem


def test_a_list_of_wall_records_with_units(tmp_path):
    record = {"base_shear": {"value": 1}, "V": 0, "base_shear_kn": 400,
              "wall_forces": [{"wall": "N", "force": 100, "unit": "kN"}, {"wall": "S", "force": 0, "unit": "kN"}]}
    (tmp_path / "r.json").write_text(json.dumps(record))
    assert len(equilibrium_issues([], tmp_path, ["r.json"])) == 1


def test_not_checked_is_logged():
    lines = []
    assert equilibrium_issues([Row("base shear", 10, "kip")], log=lines.append) == []
    assert lines and "not checked" in lines[0]


def test_a_stated_number_needs_that_number_in_the_row():
    s = "The anchor bolt edge distance shall be at least 45 mm from the timber edge."
    row = {"requirement": "anchor bolt edge distance from timber edge", "value": "", "resolution": ""}
    assert not _row_covers(row, s, _tokens(s))
    assert _row_covers({**row, "value": "45"}, s, _tokens(s))


def test_limit_words_and_requirement_tables_are_swept():
    text = "Maximum spacing of hold-down anchors is 1200 mm.\n\n| Item | Minimum |\n|---|---|\n| sill plate thickness | 38 mm |\n"
    found = mandatory_sentences(text)
    assert any(s.startswith("Maximum spacing") for s in found) and any("sill plate" in s for s in found)


def test_allowed_values_from_a_catalogue_and_a_dropdown(tmp_path):
    (tmp_path / "system_catalog.json").write_text(json.dumps({"systems": [{"name": "Frame A"}, {"name": "Wall B"}]}))
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(["Grade"])
    dv = DataValidation(type="list", formula1='"G1,G2"'); dv.add("A2:A9"); ws.add_data_validation(dv)
    wb.save(tmp_path / "template.xlsx")
    (tmp_path / "out").mkdir()
    out = tmp_path / "out" / "r.json"
    out.write_text(json.dumps({"system_name": "wall b", "grade": "G2"}))
    [f] = allowed_values.check(tmp_path, [out])
    assert f["field"] == "system" and f["value"] == "wall b"


def test_governing_must_be_the_highest_ratio(tmp_path):
    (tmp_path / "c.csv").write_text("element,check,DCR,governing\nW1,shear,0.5,yes\nW1,overturning,0.9,no\n")
    [(kind, _, problem)] = arithmetic.review(tmp_path, ["c.csv"])
    assert kind == "governing" and "overturning" in problem


def test_cost_lines_and_totals_are_recomputed(tmp_path):
    (tmp_path / "c.md").write_text("| item | qty | unit cost | amount |\n|---|---|---|---|\n| a | 10 | 5 | 50 |\n"
                                   "| b | 2 | 100 | 200 |\n| overhead 10% | | | 25 |\n| total | | | 300 |\n")
    (tmp_path / "c.json").write_text(json.dumps({"items": [{"qty": 3, "unit_cost": 7, "amount": 25}], "subtotal": 21}))
    found = arithmetic.review(tmp_path, ["c.md", "c.json"])
    assert len(found) == 2


def test_correct_costs_with_markups_pass(tmp_path):
    (tmp_path / "c.csv").write_text("item,qty,rate,amount\na,10,5,50\nsubtotal,,,50\nprofit,,,5\ntotal,,,55\n")
    assert arithmetic.review(tmp_path, ["c.csv"]) == []


def test_case_keyed_wall_forces_judge_only_the_loaded_walls(tmp_path):
    good = {"S": 5, "N": 5, "W": 52, "E": 50}                  # Y loading: S/N carry torsion only
    bad = {"S": 60, "N": 0, "W": 3, "E": 3}
    record = {"seismic_basis": {"V_kips": 100, "W_kips": 900},
              "reported": {"wall_force_kips": {"C1": good, "C2": bad, "erection": {"N": 1, "S": 0}}}}
    (tmp_path / "design_record.json").write_text(json.dumps(record))
    [issue] = equilibrium_issues([], tmp_path, ["design_record.json"])
    assert "C2" in issue.problem and "60 kip" in issue.problem


def test_wide_wall_table(tmp_path):
    (tmp_path / "wall_forces.csv").write_text("CASE,DIR,S (kips),N (kips),W (kips),E (kips)\nC1,X,30,30,4,4\nC2,Y,4,4,50,50\n")
    [issue] = equilibrium_issues([Row("base shear", 100, "kip")], tmp_path, ["wall_forces.csv"])
    assert "C1" in issue.problem


def test_template_placeholder_ties_a_field_to_the_catalogue(tmp_path):
    (tmp_path / "parts_catalog.json").write_text(json.dumps({"systems": {"SYS-A": {}, "SYS-B": {}}}))
    (tmp_path / "record_template.json").write_text(json.dumps({"sfrs": "<key of the wall system you select>"}))
    (tmp_path / "out").mkdir()
    out = tmp_path / "out" / "r.json"
    out.write_text(json.dumps({"sfrs": "special shear wall"}))
    assert [f["field"] for f in allowed_values.check(tmp_path, [out])] == ["sfrs"]
    out.write_text(json.dumps({"sfrs": "SYS-B"}))
    assert allowed_values.check(tmp_path, [out]) == []


def test_other_load_cases_and_zip_copies_are_not_reported_twice_or_as_certain(tmp_path):
    record = {"seismic_basis": {"V_kips": 300}, "reported": {"wall_force_kips": {
        "S01": {"N": 106, "S": 102}, "S11": {"N": 32, "S": 35}}}}
    (tmp_path / "design_record.json").write_text(json.dumps(record))
    _zip(tmp_path / "s.zip", design_record__json=record)
    lines = []
    [issue] = equilibrium_issues([], tmp_path, ["design_record.json", "s.zip"], log=lines.append)
    assert issue.severity == "minor" and "S01" in issue.problem
    assert any("s11" in line for line in lines)


def test_silent_arithmetic_checks_say_not_checked(tmp_path):
    (tmp_path / "a.csv").write_text("x,y\n1,2\n")
    lines = []
    assert arithmetic.review(tmp_path, ["a.csv"], log=lines.append) == []
    assert len(lines) == 2


def test_advice_groups_unsure_findings_and_leaves_certain_ones_out():
    from ple_harness.advice import advice_message
    from ple_harness.critic import Issue
    unsure = [Issue("minor", "equilibrium", "r.json", f"case {n} is short") for n in range(10)]
    message = advice_message(unsure + [Issue("major", "cost", "c.csv", "total is wrong"), Issue("minor", "format", "z", "subfolder")])
    assert message.count("\n1. ") == 1 and "\n2. " not in message and "6 more" in message
    assert "total is wrong" not in message and "subfolder" not in message
    assert advice_message([]) == ""
