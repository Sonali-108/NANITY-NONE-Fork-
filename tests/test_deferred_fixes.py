"""Wall equilibrium, register coverage sweep, judge noise, and force / line load naming."""
from pathlib import Path

import openpyxl

from ple_harness.compare import compare_tables, drop_file_metadata
from ple_harness.equilibrium import equilibrium_issues
from ple_harness.register_audit import audit, render
from ple_harness.tables import Row, merge_rows


def walls(n, s, v=100.0, case="LC1"):
    return [Row("base shear V", v, "kip"), Row(f"north wall shear force {case}", n, "kip"),
            Row(f"south wall shear force {case}", s, "kip")]


def test_wall_shortfall_is_reported_with_the_wall_names():
    [issue] = equilibrium_issues(walls(34, 34))
    assert "68 kip" in issue.problem and "100 kip" in issue.problem and "north wall" in issue.evidence


def test_balanced_and_torsion_enveloped_walls_pass():
    assert equilibrium_issues(walls(50, 50)) == []
    assert equilibrium_issues(walls(55, 54)) == []          # torsion only adds to the sum of magnitudes


def test_nothing_is_judged_without_a_base_shear_or_with_one_wall():
    assert equilibrium_issues(walls(34, 34)[1:]) == []
    assert equilibrium_issues(walls(34, 34)[:2]) == []


def test_each_direction_uses_its_own_base_shear():
    rows = [Row("base shear E-W", 100, "kip"), Row("base shear N-S", 60, "kip"),
            Row("east wall shear", 30, "kip"), Row("west wall shear", 30, "kip"),
            Row("north wall shear", 50, "kip"), Row("south wall shear", 50, "kip")]
    assert equilibrium_issues(rows) == []


def test_component_and_unit_shear_rows_are_not_wall_totals():
    rows = walls(50, 50) + [Row("north wall unit shear force", 900, "plf"), Row("south wall direct shear force", 1, "kip")]
    assert equilibrium_issues(rows) == []


def test_wall_table_in_a_workbook(tmp_path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Case", "Wall", "Shear force (kips)"])
    for row in (["A1", "N", 40], ["A1", "S", 40], ["A2", "N", 52], ["A2", "S", 50]):
        ws.append(row)
    wb.save(tmp_path / "out.xlsx")
    [issue] = equilibrium_issues([Row("base shear", 100, "kip")], tmp_path, ["out.xlsx"])
    assert "load case A1" in issue.problem and issue.where == "out.xlsx"


def test_weight_and_line_load_under_one_name_are_both_kept():
    rows = merge_rows([Row("w", 500, "kip")], [Row("w", 900, "plf")])
    assert sorted(r.quantity for r in rows) == ["w (line load)", "w (total force)"]
    again = merge_rows(rows, [Row("w", 950, "plf")])
    assert sorted((r.quantity, r.value) for r in again) == [("w (line load)", 950), ("w (total force)", 500)]
    assert len(merge_rows([Row("w", 500, "kip")], [Row("w", 510, "kips")])) == 1


def test_weight_is_never_paired_with_line_load():
    c = compare_tables([], [Row("w", 500, "kip")], [], [Row("w", 900, "plf")])
    assert c.matched == 0 and not c.diffs


def test_same_number_under_another_name_is_paired():
    c = compare_tables([], [Row("seismic base shear", 487.6, "kip")], [], [Row("V", 487.6, "kips")])
    assert c.matched == 1 and c.items() == []
    c = compare_tables([], [Row("dead load", 487.6, "kip")], [], [Row("snow drift", 487.6, "kip")])
    assert c.matched == 0


def test_file_counts_and_sizes_do_not_reach_the_judge():
    c = compare_tables([], [Row("number of files", 30, ""), Row("plan file size", 1200, "bytes")], [],
                       [Row("number of files", 31, "")])
    drop_file_metadata(c)
    assert c.items() == [] and len(c.metadata) == 2
    c = compare_tables([], [Row("number of bolts", 8, ""), Row("number of sheet piles", 40, "")], [], [])
    drop_file_metadata(c)
    assert len(c.items()) == 2


def test_register_sweep_lists_uncovered_shall_statements(tmp_path: Path):
    (tmp_path / "criteria.md").write_text(
        "# 1 Loads\n\n1.1 The importance factor shall be 1.25 for this building.\n\n"
        "1.2 Collectors must be designed for the overstrength load combinations.\n")
    out = tmp_path / "output"
    out.mkdir()
    (out / "register.csv").write_text("document,clause,requirement,value\ncriteria.md,1.1,importance factor,1.25\n")
    result = audit(tmp_path, [out / "register.csv"])
    assert [u["text"] for u in result["uncovered"]] == ["1.2 Collectors must be designed for the overstrength load combinations."]
    assert "no register row" in render(result)


def test_each_blocking_finding_is_logged_with_its_category():
    from ple_harness.entry import log_findings
    lines = []
    log_findings(lines.append, "final", equilibrium_issues(walls(34, 34)))
    assert lines[0] == "findings final: 1" and "[equilibrium]" in lines[1]
    lines.clear()
    log_findings(lines.append, "final", [])
    assert lines == ["findings final: 0"]
