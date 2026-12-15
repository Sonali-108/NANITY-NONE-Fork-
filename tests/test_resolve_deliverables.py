"""Deliverable paths must land where the task container is graded, not where a planner or a task text for another layout puts them."""
import subprocess

from ple_harness.entry import (relocate_strays, resolve_deliverables, file_hashes, stated_outputs)


class FakeRemote:
    fatal = ()

    def __init__(self, root):
        self.workdir = str(root)

    def abspath(self, p):
        return p if p.startswith("/") else f"{self.workdir.rstrip('/')}/{p}"

    def exec(self, cmd, timeout=120):
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr, False


def _task(tmp_path):
    t = tmp_path / "app" / "files" / "task1"
    (t / "submission").mkdir(parents=True)
    (t / "submission" / "model.ifc").write_text("STUB")
    (t / "agent_view.json").write_text("{}")
    return t


def test_planner_workspace_path_lands_on_the_shipped_stub(tmp_path):
    t = _task(tmp_path)
    r = FakeRemote(t)
    got, moves = resolve_deliverables(r, ["/workspace/submission/model.ifc"])
    assert got == [str(t / "submission" / "model.ifc")]
    assert moves == {got[0]: ["/workspace/submission/model.ifc"]}


def test_relative_path_and_existing_path_are_untouched(tmp_path):
    t = _task(tmp_path)
    r = FakeRemote(t)
    real = str(t / "submission" / "model.ifc")
    assert resolve_deliverables(r, ["submission/model.ifc"]) == ([real], {})
    assert resolve_deliverables(r, [real]) == ([real], {})


def test_new_file_under_invented_workspace_goes_under_the_working_folder(tmp_path):
    t = _task(tmp_path)
    got, _ = resolve_deliverables(FakeRemote(t), ["/workspace/output/report.md"])
    assert got == [str(t / "output" / "report.md")]


def test_a_real_absolute_output_folder_is_kept(tmp_path):
    t = _task(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    got, moves = resolve_deliverables(FakeRemote(t), [str(out / "solution.py")])
    assert got == [str(out / "solution.py")] and moves == {}


def test_tail_of_a_relative_phrase_is_not_an_absolute_deliverable():
    assert stated_outputs("Write the deliverable to submission/model.ifc when done.") == []
    assert stated_outputs("Deliverable: `/workspace/output/a.xlsx`") == ["/workspace/output/a.xlsx"]


def test_stray_file_is_copied_onto_the_stub_but_real_work_is_kept(tmp_path):
    t = _task(tmp_path)
    r = FakeRemote(t)
    dest = str(t / "submission" / "model.ifc")
    stray = tmp_path / "stray.ifc"
    stray.write_text("MODEL")
    baseline = file_hashes(r, [dest])
    relocate_strays(r, {dest: [str(stray)]}, baseline)
    assert (t / "submission" / "model.ifc").read_text() == "MODEL"
    (t / "submission" / "model.ifc").write_text("OWN WORK")
    stray.write_text("OTHER")
    relocate_strays(r, {dest: [str(stray)]}, baseline)
    assert (t / "submission" / "model.ifc").read_text() == "OWN WORK"
