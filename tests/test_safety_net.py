"""ensure_archives: a missing or unreadable required zip is built from the real files beside it, and nothing else."""
import zipfile
from pathlib import Path

from ple_harness.entry import ensure_archives
from test_empty_write import _Writable

TASK = ("write your deliverable to `/OUT/submission.zip`. Write these files, then zip them: "
        "`a.xlsx`, `b.xlsx`, `c.pdf`, `d.md`. Read task.md first.")


def _setup(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    return out, TASK.replace("/OUT", str(out)), str(out / "submission.zip")


def test_missing_zip_is_built_from_the_non_empty_named_files(tmp_path):
    out, task, z = _setup(tmp_path)
    (out / "a.xlsx").write_bytes(b"real")
    (out / "b.xlsx").write_bytes(b"")                       # empty: not packed
    (out / "stray.txt").write_text("not named by the task")  # not named: not packed
    (out / "d.md").write_text("notes")
    msgs = ensure_archives(_Writable(tmp_path), [z], task)
    assert msgs == ["submission.zip: packed a.xlsx, d.md"]
    assert sorted(zipfile.ZipFile(z).namelist()) == ["a.xlsx", "d.md"]


def test_a_valid_zip_is_left_alone(tmp_path):
    out, task, z = _setup(tmp_path)
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("kept.txt", "x")
    (out / "a.xlsx").write_bytes(b"real")
    assert ensure_archives(_Writable(tmp_path), [z], task) == ["submission.zip: exists"]
    assert zipfile.ZipFile(z).namelist() == ["kept.txt"]


def test_an_unreadable_zip_is_rebuilt(tmp_path):
    out, task, z = _setup(tmp_path)
    Path(z).write_bytes(b"not a zip")
    (out / "c.pdf").write_bytes(b"pdf")
    assert ensure_archives(_Writable(tmp_path), [z], task) == ["submission.zip: packed c.pdf"]


def test_nothing_is_invented_and_other_deliverables_are_ignored(tmp_path):
    out, task, z = _setup(tmp_path)
    assert ensure_archives(_Writable(tmp_path), [z, str(out / "solution.py")], task) == ["submission.zip: nothing to pack"]
    assert not Path(z).exists()
