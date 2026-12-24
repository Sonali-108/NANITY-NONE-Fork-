import io
import zipfile

import openpyxl

from ple_harness.capacity import review
from ple_harness.critic import Critic


def _zip_with_sheet(path, rows):
    wb = openpyxl.Workbook()
    for row in rows:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("checks.xlsx", buf.getvalue())


def test_over_capacity_inside_a_zip_is_major(tmp_path):
    _zip_with_sheet(tmp_path / "s.zip", [["Zone", "Demand (plf)", "Capacity (plf)", "Status"],
                                         ["Z3", 484, 474, "OK"], ["Z11", 666, 663, ""], ["Z4", 400, 474, "OK"]])
    issues = [i for i in Critic(tmp_path, "", ["s.zip"]).review() if "exceeds" in i.problem]
    assert [i.severity for i in issues] == ["major", "major"]
    assert "Z3" in issues[0].problem and "Z11" in issues[1].problem


def test_reported_failure_and_existing_condition_are_not_blocking(tmp_path):
    (tmp_path / "a.csv").write_text("item,demand_plf,capacity_plf,status\nZ1,500,400,FAIL\nexisting Z2,500,400,\n")
    assert [f[0] for f in review(tmp_path, ["a.csv"])] == [True, True]


def test_ratio_column_and_mismatched_units(tmp_path):
    (tmp_path / "a.md").write_text("| Item | DCR | Result |\n|---|---|---|\n| C1 | 1.12 | PASS |\n\n"
                                   "| Item | Demand (kN) | Capacity (kip) |\n|---|---|---|\n| C2 | 50 | 20 |\n")
    assert [(f[0], "1.12" in f[2]) for f in review(tmp_path, ["a.md"])] == [(False, True)]
