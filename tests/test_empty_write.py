"""A write_file call that arrives with empty content must not wipe a file or report success."""
from pathlib import Path

from ple_harness.remote import RemoteToolbox
from test_bugfixes import LocalRemote


class _Writable(LocalRemote):
    def write(self, path, data):
        p = Path(self.abspath(path))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data if isinstance(data, str) else data.decode())
        return p.stat().st_size


def test_empty_content_is_refused_and_the_old_file_survives(tmp_path):
    (tmp_path / "lateral_schedule.xlsx").write_text("good content")
    tb = RemoteToolbox(_Writable(tmp_path), None)
    msg = tb.run("write_file", {"path": "lateral_schedule.xlsx", "content": ""})
    assert msg.startswith("ERROR: refused") and "not written" in msg
    assert (tmp_path / "lateral_schedule.xlsx").read_text() == "good content"


def test_normal_and_intentionally_empty_files_still_work(tmp_path):
    tb = RemoteToolbox(_Writable(tmp_path), None)
    assert "wrote 5 bytes" in tb.run("write_file", {"path": "a.txt", "content": "hello"})
    assert "wrote 0 bytes" in tb.run("write_file", {"path": "pkg/__init__.py", "content": ""})
